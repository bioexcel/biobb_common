"""Migrate building blocks written for biobb_common 5.3 and older, where every block had a
``launch()`` method decorated with ``@launchlogger`` that started by checking the restart and
staging the files. Blocks now implement ``run()`` and ``BiobbObject.launch()`` opens the logs,
calls ``check_restart()``, ``prepare()``, ``stage_files()`` and ``run()`` and records
the provenance of the execution.

Usage::

    python -m biobb_common.tools.migrate_launch <package_dir> [--dry-run]

In every Python file:

* The ``@launchlogger`` decorator of the ``launch()`` method and its import are removed and the
  method is renamed to ``run()``.
* The steps executed by ``BiobbObject.launch()`` are removed from the beginning of ``run()``:
  ``self.check_data_params(self.out_log, self.err_log)``, ``if self.check_restart(): return 0``
  and ``self.stage_files()``.
* ``check_data_params(self, out_log, err_log)`` is renamed to ``prepare(self)``, which
  ``BiobbObject.launch()`` calls after the restart check: its arguments become ``self.out_log``
  and ``self.err_log``.
* Blocks that never called ``stage_files()`` get an empty ``stage_files()`` method, so their
  files are still not staged.
* The checks of the constructor are removed: ``self.check_init(properties)``, or
  ``self.check_properties(properties)`` and ``self.check_arguments()``. ``BiobbObject.launch()``
  calls ``check_properties()`` and ``check_arguments()`` with the logs open.

Hidden directories and ``build`` directories are skipped. What can not be migrated is reported
and not changed:

* Other methods decorated with ``@launchlogger``: remove the decorator and wrap their body in
  ``with self.open_logs():`` if they need the logs.
* Statements between ``check_restart()`` and ``stage_files()``, ie: the creation of a stdin
  file: move them to a ``prepare()`` method.
* Statements before ``check_restart()``: move them to ``prepare()``, or leave them in
  ``run()`` if they can be executed after the files are staged.
"""
import argparse
import ast
import re
import sys
import warnings
from pathlib import Path
from typing import Optional

IMPORT = re.compile(r"^from biobb_common\.tools\.file_utils import (?P<names>[^(\n]+)\n", re.MULTILINE)
SKIPPED_DIRECTORIES = {"build", "dist", "__pycache__"}
EMPTY_STAGE_FILES = ('{indent}def stage_files(self) -> None:\n'
                     '{indent}    """The block does not use the sandbox: there are no files to stage."""\n'
                     '\n')


def _self_call(node: ast.AST, name: str) -> bool:
    """Return True if **node** is the call self.<name>(...)"""
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == name
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "self")


def _calls(node: ast.AST, name: str) -> int:
    """Return the number of calls to self.<name>(...) inside **node**"""
    return sum(_self_call(child, name) for child in ast.walk(node))


def _is_launchlogger(decorator: ast.expr) -> bool:
    return getattr(decorator, "id", getattr(decorator, "attr", None)) == "launchlogger"


def _is_check_data_params(statement: ast.stmt) -> bool:
    """self.check_data_params(self.out_log, self.err_log)"""
    return (isinstance(statement, ast.Expr) and _self_call(statement.value, "check_data_params")
            and [ast.unparse(arg) for arg in statement.value.args] == ["self.out_log", "self.err_log"]  # type: ignore
            and not statement.value.keywords)  # type: ignore


def _is_check_restart(statement: ast.stmt) -> bool:
    """if self.check_restart(): return 0"""
    return (isinstance(statement, ast.If) and _self_call(statement.test, "check_restart") and not statement.orelse
            and len(statement.body) == 1 and isinstance(statement.body[0], ast.Return))


def _is_stage_files(statement: ast.stmt) -> bool:
    """self.stage_files()"""
    return isinstance(statement, ast.Expr) and _self_call(statement.value, "stage_files")


def _is_constructor_check(statement: ast.stmt) -> bool:
    """self.check_init(properties), self.check_properties(properties) or self.check_arguments()"""
    if not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Call) or statement.value.keywords:
        return False
    arguments = [ast.unparse(arg) for arg in statement.value.args]
    return ((_self_call(statement.value, "check_init") or _self_call(statement.value, "check_properties")) and arguments == ["properties"]
            or _self_call(statement.value, "check_arguments") and not arguments)


def _setup_statements(method: ast.FunctionDef) -> tuple[list[ast.stmt], Optional[ast.stmt], Optional[ast.stmt]]:
    """Return the statements at the beginning of **method** executed by BiobbObject.launch(),
    the check_restart() one and the stage_files() one, if they are among them."""
    body = method.body[1:] if ast.get_docstring(method, clean=False) is not None else method.body
    setup: list[ast.stmt] = []
    restart = stage = None
    if body[len(setup):] and _is_check_data_params(body[len(setup)]):
        setup.append(body[len(setup)])
    if body[len(setup):] and _is_check_restart(body[len(setup)]):
        restart = body[len(setup)]
        setup.append(restart)
    if body[len(setup):] and _is_stage_files(body[len(setup)]):
        stage = body[len(setup)]
        setup.append(stage)
    return setup, restart, stage


def migrate_source(source: str) -> tuple[str, list[str]]:
    """Return the migrated **source** and the list of what has to be migrated by hand."""
    try:
        with warnings.catch_warnings():
            # ie: invalid escape sequences in the docstrings
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(source)
    except SyntaxError as error:
        # Only the files that may contain a block are reported
        return source, [f"line {error.lineno}: can not be parsed: {error.msg}"] if "launchlogger" in source or "check_restart" in source else []
    lines = source.splitlines(keepends=True)
    # Replacements of lines[start:end], with the indexes of the original source
    edits: list[tuple[int, int, list[str]]] = []
    manual: list[str] = []
    other_decorated = False

    for cls in (node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)):
        for method in (node for node in cls.body if isinstance(node, ast.FunctionDef)):
            decorators = [decorator for decorator in method.decorator_list if _is_launchlogger(decorator)]
            if decorators and method.name != "launch":
                other_decorated = True
                manual.append(f"line {method.lineno}: {method.name}() is decorated with @launchlogger: "
                              "remove it and use 'with self.open_logs():'")
                continue
            old_launch = bool(decorators) and method.name == "launch"
            if method.name == "check_data_params" and len(method.args.args) == 3:
                # prepare(self): the loggers are the attributes of the block
                edits.append((method.lineno - 1, method.lineno, [re.sub(r"def check_data_params\(self, \w+, \w+\)", "def prepare(self)", lines[method.lineno - 1])]))
                logs = {method.args.args[1].arg: "self.out_log", method.args.args[2].arg: "self.err_log"}
                names = [node for node in ast.walk(method) if isinstance(node, ast.Name) and node.id in logs]
                for line in {node.lineno for node in names}:
                    text = lines[line - 1]
                    for node in sorted((n for n in names if n.lineno == line), key=lambda n: -n.col_offset):
                        text = text[:node.col_offset] + logs[node.id] + text[node.end_col_offset:]
                    edits.append((line - 1, line, [text]))
                continue
            if method.name == "__init__":
                # The checks of the constructor, with the comments that precede them
                checks = [s for s in method.body if _is_constructor_check(s)]
                for index, statement in enumerate(checks):
                    start = statement.lineno - 1
                    while lines[start - 1].lstrip().startswith("#"):
                        start -= 1
                    end = statement.end_lineno or statement.lineno
                    # One blank line is enough between what is left before and after the checks
                    followed = index + 1 < len(checks) and all(not line.strip() or line.lstrip().startswith("#")
                                                               for line in lines[end:checks[index + 1].lineno - 1])
                    if not lines[start - 1].strip() and (followed or end >= len(lines) or not lines[end].strip()):
                        while not lines[start - 1].strip():
                            start -= 1
                    edits.append((start, end, []))
                continue
            if not old_launch and method.name != "run":
                continue
            where = f"line {method.lineno}: {cls.name}.{method.name}()"
            first_line = min([method.lineno] + [decorator.lineno for decorator in method.decorator_list]) - 1
            method_edits: list[tuple[int, int, list[str]]] = []
            if old_launch:
                # Remove the decorator and rename the method
                method_edits += [(decorator.lineno - 1, decorator.end_lineno or decorator.lineno, []) for decorator in decorators]
                method_edits.append((method.lineno - 1, method.lineno, [lines[method.lineno - 1].replace("def launch(", "def run(", 1)]))

            setup, restart, stage = _setup_statements(method)
            # Calls in the method and in the other methods of the class
            stage_calls = _calls(method, "stage_files")
            other_stage_calls = _calls(cls, "stage_files") - stage_calls
            add_empty_stage = False
            if _calls(method, "check_restart") > (1 if restart else 0) or (not restart and stage_calls and not stage):
                # check_restart() or stage_files() are called, but not at the beginning of the method
                manual.append(f"{where}: statements before check_restart() or stage_files(): move them to "
                              "a prepare() method, then remove both calls")
                setup = []
            elif restart and not stage and stage_calls:
                manual.append(f"{where}: statements between check_restart() and stage_files(): move them to a prepare() "
                              "method, then remove both calls")
                setup = []
            elif stage_calls > (1 if stage else 0) or ((restart or stage or old_launch) and other_stage_calls):
                manual.append(f"{where}: stage_files() is called more than once or by another method of {cls.name}: "
                              "BiobbObject.launch() calls it before run()")
                setup = []
            elif (restart or old_launch) and not stage_calls:
                # The block never staged its files
                add_empty_stage = not any(isinstance(node, ast.FunctionDef) and node.name == "stage_files" for node in cls.body)

            if setup:
                # Remove from the first comment that precedes the setup statements to the last of
                # them: they are the first statements of the method, with only comments in between
                start = setup[0].lineno - 1
                while not lines[start - 1].strip() or lines[start - 1].lstrip().startswith("#"):
                    start -= 1
                while not lines[start].strip():
                    start += 1
                end = setup[-1].end_lineno or setup[-1].lineno
                # And the blank lines that follow them, if the method continues
                body_indent = len(lines[setup[0].lineno - 1]) - len(lines[setup[0].lineno - 1].lstrip())
                following = end
                while following < len(lines) and not lines[following].strip():
                    following += 1
                if following < len(lines) and len(lines[following]) - len(lines[following].lstrip()) >= body_indent:
                    end = following
                method_edits.append((start, end, []))
            if add_empty_stage:
                indent = lines[first_line][:len(lines[first_line]) - len(lines[first_line].lstrip())]
                method_edits.append((first_line, first_line, [EMPTY_STAGE_FILES.format(indent=indent)]))
            edits += method_edits

    for start, end, new_lines in sorted(edits, reverse=True):
        lines[start:end] = new_lines
    migrated = "".join(lines)
    if edits:
        try:
            ast.parse(migrated)
        except SyntaxError:
            # ie: a method with nothing else than the removed statements
            return source, manual + ["the migrated file can not be parsed: migrate it by hand"]

    def fix_import(match: re.Match) -> str:
        names = [n.strip() for n in match.group("names").split("#")[0].split(",")]
        if "launchlogger" not in names or other_decorated:
            return match.group(0)
        names.remove("launchlogger")
        return f"from biobb_common.tools.file_utils import {', '.join(names)}\n" if names else ""
    return IMPORT.sub(fix_import, migrated), manual


def python_files(path: Path) -> list[Path]:
    """Return **path** if it is a file, or the Python files inside it, skipping hidden and build directories."""
    if not path.is_dir():
        return [path]
    return sorted(file for file in path.rglob("*.py")
                  if not any(part.startswith(".") or part in SKIPPED_DIRECTORIES for part in file.relative_to(path).parts[:-1]))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Migrate building blocks: @launchlogger launch() -> run(), "
                                                 "without the restart check and the staging done by BiobbObject.launch().")
    parser.add_argument("paths", nargs="+", help="Python files or directories to migrate.")
    parser.add_argument("--dry-run", action="store_true", help="Only print the files that would change.")
    args = parser.parse_args(argv)

    changed = 0
    pending = 0
    for file in (file for path in args.paths for file in python_files(Path(path))):
        source = file.read_text()
        migrated, manual = migrate_source(source)
        for message in manual:
            print(f"MANUAL {file}: {message}", file=sys.stderr)
        if migrated != source:
            changed += 1
            print(f"{'Would migrate' if args.dry_run else 'Migrated'}: {file}")
            if not args.dry_run:
                file.write_text(migrated)
        # Anything else that still names the decorator: comments, other import styles
        if manual or "launchlogger" in migrated:
            pending += 1
            if not manual:
                print(f"CHECK {file}: still mentions launchlogger", file=sys.stderr)
    print(f"{changed} files {'to migrate' if args.dry_run else 'migrated'}, {pending} to review by hand")
    return 0


if __name__ == "__main__":
    sys.exit(main())
