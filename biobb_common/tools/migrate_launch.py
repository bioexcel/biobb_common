"""Migrate building blocks written for biobb_common 5.3 and older, where every block had a
``launch()`` method decorated with ``@launchlogger`` that started by checking the restart and
staging the files and ended by copying the outputs to the host and removing the temporary files.
Blocks now implement ``run()`` and ``BiobbObject.launch()`` opens the logs, calls
``check_restart()``, ``prepare()``, ``stage_files()``, ``run()``, ``copy_to_host()`` and
``remove_tmp_files()``, checks the outputs, returns
``self.return_code`` and records the provenance of the execution.

Usage::

    python -m biobb_common.tools.migrate_launch <package_dir> [--dry-run]

In every Python file:

* The ``@launchlogger`` decorator of the ``launch()`` method and its import are removed and the
  method is renamed to ``run()``.
* The steps executed by ``BiobbObject.launch()`` are removed from the beginning of ``run()``:
  ``self.check_data_params(self.out_log, self.err_log)``, ``if self.check_restart(): return 0``
  and ``self.stage_files()``.
* And from the end of ``run()``, with the comments right above them: ``self.copy_to_host()``,
  ``self.remove_tmp_files()``, ``self.check_arguments(output_files_created=True,
  raise_exception=False)`` and ``return self.return_code`` (or ``return 0`` if the method executes
  no command). The temporary files added to ``self.tmp_files`` between them stay in ``run()``.
* ``run()`` returns nothing: the early returns of ``self.return_code`` (or ``0``) become ``return``,
  and ``-> int`` becomes ``-> None``.
* ``check_data_params(self, out_log, err_log)`` is renamed to ``prepare(self)``, which
  ``BiobbObject.launch()`` calls after the restart check: its arguments become ``self.out_log``
  and ``self.err_log``.
* Blocks that never called ``stage_files()`` get an empty ``stage_files()`` method, so their
  files are still not staged.
* The checks of the constructor are removed: ``self.check_init(properties)``, or
  ``self.check_properties(properties)`` and ``self.check_arguments()``. ``BiobbObject.launch()``
  calls ``check_properties()`` and ``check_arguments()`` with the logs open.

And the constructors (``migrate_constructors()``), where ``BiobbObject.__init__`` builds the
``io_dict`` from the documented arguments and sets one attribute per documented property, with the
default of the docstring:

* ``super().__init__(properties)`` becomes ``super().__init__(**locals())``, the first statement.
* ``properties = properties or {}``, ``self.locals_var_dict = locals().copy()``,
  ``self.properties = properties`` and the ``self.io_dict`` literal of the documented arguments are
  removed, with the comments of their lines.
* ``self.x = properties.get("x", default)`` is removed if ``x`` is documented with that default, and
  ``properties.get("x", default)`` inside other statements becomes ``self.x``. The other uses of
  ``properties`` become ``self.properties`` (the given properties with the global ones).

And the end of the modules (``migrate_launcher()``), where ``launcher(ToolName)`` makes the launcher
function and ``ToolName.main()`` is the command line, both from the class:

* ``def tool_name(...): return ToolName(**dict(locals())).launch()`` becomes
  ``tool_name = launcher(ToolName)``, which has the signature of the constructor: the annotations of the
  launcher that the constructor lacks move to the constructor, with the ``None`` default of ``properties``.
* ``tool_name.__doc__ = ToolName.__doc__`` and ``main = ToolName.get_main(tool_name, "...")`` are removed
  and ``if __name__ == "__main__": main()`` calls ``ToolName.main()``.
* The console scripts of ``setup.py``, ``<module>:main``, become ``<module>:ToolName.main``.

Hidden directories and ``build`` directories are skipped. What can not be migrated is reported
and not changed:

* Other methods decorated with ``@launchlogger``: remove the decorator and wrap their body in
  ``with self.open_logs():`` if they need the logs.
* Statements between ``check_restart()`` and ``stage_files()``, ie: the creation of a stdin
  file: move them to a ``prepare()`` method.
* Statements before ``check_restart()``: move them to ``prepare()``, or leave them in
  ``run()`` if they can be executed after the files are staged.
* Statements after ``copy_to_host()`` that work on the outputs (ie: zip the topology): do that
  work in the sandbox before the end of ``run()``, on the paths given by
  ``self.sandbox_file(<file_ref>)``, so ``BiobbObject.launch()`` copies the result to the host.
  The end of ``run()`` is not changed.
* ``copy_to_host()`` or ``remove_tmp_files()`` called inside an ``if``, a loop or another statement,
  more than once or in another order.
* Other values returned by ``run()``: set ``self.return_code`` and return without a value.
* ``run()`` methods that did not call ``copy_to_host()``, if their class does not define
  ``stage_files()``: ``BiobbObject.launch()`` calls it now, so a block that writes its outputs on
  the host needs an empty ``stage_files()``.
* Properties whose default in the code is not the one of the docstring (the line is kept: make
  them equal), properties that are not documented or are properties of ``BiobbObject`` (kept as
  ``self.properties.get()``), docstring defaults that are not Python literals (``(gmx)`` instead
  of ``("gmx")``), an ``io_dict`` that is not the documented arguments (kept: leave only the
  changes after ``super().__init__()``), statements before ``super().__init__(properties)`` and
  classes whose docstring BiobbObject can not read (an intermediate class: remove its constructor).
* ``get_main()`` with ``custom_flags`` (add them to the class: ``custom_flags = {...}``), launchers of a
  class without constructor, launcher arguments the constructor does not have and other uses of ``main()``.
"""
import argparse
import ast
import re
import sys
import warnings
from pathlib import Path
from typing import Iterator, Optional

IMPORT = re.compile(r"^from biobb_common\.tools\.file_utils import (?P<names>[^(\n]+)\n", re.MULTILINE)
SKIPPED_DIRECTORIES = {"build", "dist", "__pycache__"}
# Attributes and methods of BiobbObject that tell a run() method of a building block
BLOCK_ATTRIBUTES = {"copy_to_host", "remove_tmp_files", "run_biobb", "execute_command", "return_code", "stage_io_dict", "io_dict"}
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


def _walk(node: ast.AST) -> Iterator[ast.AST]:
    """ast.walk of the nodes inside **node** that are not inside a nested function, lambda or class."""
    stack = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop()
        yield child
        if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            stack.extend(ast.iter_child_nodes(child))


def _is_tmp_files(statement: ast.stmt) -> bool:
    """self.tmp_files.append(...), self.tmp_files.extend(...), self.tmp_files += ..., or an if or a for
    that only contains them: they stay in run(), BiobbObject.launch() removes the files after it."""
    if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call) and isinstance(statement.value.func, ast.Attribute):
        return statement.value.func.attr in ("append", "extend") and ast.unparse(statement.value.func.value) == "self.tmp_files"
    if isinstance(statement, ast.AugAssign):
        return ast.unparse(statement.target) == "self.tmp_files"
    if isinstance(statement, (ast.If, ast.For)):
        return all(_is_tmp_files(child) for child in statement.body + statement.orelse)
    return False


def _is_output_check(statement: ast.stmt) -> bool:
    """self.check_arguments(output_files_created=True, raise_exception=False)"""
    if not (isinstance(statement, ast.Expr) and _self_call(statement.value, "check_arguments")) or statement.value.args:  # type: ignore
        return False
    keywords = {keyword.arg: keyword.value for keyword in statement.value.keywords}  # type: ignore
    return (set(keywords) == {"output_files_created", "raise_exception"}
            and all(isinstance(value, ast.Constant) for value in keywords.values())
            and keywords["output_files_created"].value is True and keywords["raise_exception"].value is False)  # type: ignore


def _returns_exit_code(statement: ast.Return, method: ast.FunctionDef) -> bool:
    """return, return self.return_code, or return 0 in a method that executes no command: the
    value that BiobbObject.launch() returns (self.return_code)."""
    value = statement.value
    if value is None or isinstance(value, ast.Constant) and value.value is None:
        return True
    if ast.unparse(value) == "self.return_code":
        return True
    return (isinstance(value, ast.Constant) and value.value == 0 and type(value.value) is int
            and not _calls(method, "run_biobb") and not _calls(method, "execute_command"))


def _is_block_run(cls: ast.ClassDef, method: ast.FunctionDef) -> bool:
    """Return True if **method** is the run() of a building block: its class inherits from BiobbObject,
    or the method uses the attributes or methods of BiobbObject that a block uses in run()."""
    if any(ast.unparse(base).endswith("BiobbObject") for base in cls.bases):
        return True
    return any(isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self"
               and node.attr in BLOCK_ATTRIBUTES for node in _walk(method))


def _tail_edits(method: ast.FunctionDef, lines: list[str], start: int, where: str) -> tuple[list[tuple[int, int, list[str]]], list[str], bool]:
    """Return the edits that remove the end of **method** executed by BiobbObject.launch()
    (copy_to_host(), remove_tmp_files(), the check of the outputs and the return of the exit code),
    the list of what has to be migrated by hand, and whether copy_to_host() was removed. **start** is
    the first line (index) that the edits can change."""
    body = method.body[1:] if ast.get_docstring(method, clean=False) is not None else method.body
    # The statements at the end of the method that BiobbObject.launch() executes now, and the
    # temporary files added to the list between them
    suffix_start = len(body)
    while suffix_start and (_self_call(getattr(body[suffix_start - 1], "value", None), "copy_to_host")  # type: ignore
                            or _self_call(getattr(body[suffix_start - 1], "value", None), "remove_tmp_files")  # type: ignore
                            or _is_output_check(body[suffix_start - 1]) or _is_tmp_files(body[suffix_start - 1])
                            or (suffix_start == len(body) and isinstance(body[-1], ast.Return))):
        suffix_start -= 1
    suffix = body[suffix_start:]
    removed = [statement for statement in suffix if not _is_tmp_files(statement)]
    copies = [statement for statement in suffix if isinstance(statement, ast.Expr) and _self_call(statement.value, "copy_to_host")]
    removals = [statement for statement in suffix if isinstance(statement, ast.Expr) and _self_call(statement.value, "remove_tmp_files")]
    others = _calls(method, "copy_to_host") + _calls(method, "remove_tmp_files") - len(copies) - len(removals)
    if others:
        if any(isinstance(statement, ast.Expr) and (_self_call(statement.value, "copy_to_host") or _self_call(statement.value, "remove_tmp_files"))
               for statement in body[:suffix_start]):
            return [], [f"{where}: statements after copy_to_host(): do that work in the sandbox before copy_to_host(), on the "
                        "paths given by self.sandbox_file(<file_ref>), so BiobbObject.launch() copies the result to the host, then "
                        "remove the end of the method (copy_to_host(), remove_tmp_files(), check_arguments() and return)"], False
        return [], [f"{where}: copy_to_host() or remove_tmp_files() is called inside an if, a loop or another statement: "
                    "BiobbObject.launch() calls them after run(). Do what is done after the copy in the sandbox, on the paths "
                    "given by self.sandbox_file(<file_ref>), or override copy_to_host()"], False
    if not removed:
        return [], [], False
    if len(copies) > 1 or len(removals) > 1 or (copies and removals and suffix.index(removals[0]) < suffix.index(copies[0])):
        return [], [f"{where}: copy_to_host() and remove_tmp_files() are called more than once or in another order: "
                    "BiobbObject.launch() calls them after run(), in this order"], False
    if isinstance(body[-1], ast.Return) and not _returns_exit_code(body[-1], method):
        return [], [f"{where}: run() returns {ast.unparse(body[-1].value)}: set self.return_code instead, which "  # type: ignore
                    "BiobbObject.launch() returns, then remove the end of the method (copy_to_host(), remove_tmp_files(), "
                    "check_arguments() and return)"], False

    # Region from the end of the statement before the removed ones to the end of the method
    previous = [statement for statement in body[:suffix_start] if (statement.end_lineno or statement.lineno) > start]
    region_start = max(start, (previous[-1].end_lineno or previous[-1].lineno) if previous else start)
    region_end = body[-1].end_lineno or body[-1].lineno
    # Lines removed: the statements and the comments right above them
    deleted: set[int] = set()
    for statement in removed:
        first = statement.lineno - 1
        while first - 1 >= region_start and lines[first - 1].lstrip().startswith("#"):
            first -= 1
        deleted.update(range(first, statement.end_lineno or statement.lineno))
    kept: list[str] = []
    for index in range(region_start, region_end):
        if index in deleted or (not lines[index].strip() and kept and not kept[-1].strip()):
            continue
        kept.append(lines[index] if lines[index].strip() else "\n")
    while kept and not kept[-1].strip():
        kept.pop()
    if not any(line.strip() for line in kept):
        kept = []
    return [(region_start, region_end, kept)], [], bool(copies)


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
            # Lines of the method changed in place: the definition and the early returns
            changed_lines: dict[int, str] = {}
            if old_launch:
                # Remove the decorator and rename the method
                method_edits += [(decorator.lineno - 1, decorator.end_lineno or decorator.lineno, []) for decorator in decorators]
                changed_lines[method.lineno - 1] = lines[method.lineno - 1].replace("def launch(", "def run(", 1)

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

            # First line of the body that the edits of its end can change
            docstring = method.body[0] if ast.get_docstring(method, clean=False) is not None else None
            body_start = (docstring.end_lineno or docstring.lineno) if docstring else (method.body[0].lineno - 1)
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
                body_start = max(body_start, end)

            if old_launch or _is_block_run(cls, method):
                # The end of the method: copy_to_host(), remove_tmp_files(), the check of the outputs and the return
                tail_edits, tail_manual, copied = _tail_edits(method, lines, body_start, where)
                method_edits += tail_edits
                manual += tail_manual
                if tail_edits and not copied and not add_empty_stage and not any(
                        isinstance(node, ast.FunctionDef) and node.name == "stage_files" for node in cls.body):
                    manual.append(f"{where}: run() did not call copy_to_host() and BiobbObject.launch() calls it now: if "
                                  "the block writes its outputs on the host, define an empty stage_files() method")
                if not tail_manual:
                    # Early returns of the exit code: return without a value, BiobbObject.launch() returns self.return_code
                    restart_returns = {id(node) for statement in ast.walk(method) if isinstance(statement, ast.If)
                                       and _self_call(statement.test, "check_restart") for node in ast.walk(statement)}
                    returns = [node for node in _walk(method) if isinstance(node, ast.Return) and node.value is not None
                               and id(node) not in restart_returns and not (tail_edits and node is method.body[-1])]
                    for node in sorted(returns, key=lambda node: node.lineno):
                        if _returns_exit_code(node, method) and node.lineno == node.end_lineno and node.lineno - 1 not in changed_lines:
                            text = lines[node.lineno - 1]
                            changed_lines[node.lineno - 1] = text[:node.col_offset] + "return" + text[node.end_col_offset:]
                        else:
                            tail_manual.append(f"line {node.lineno}: {cls.name}.{method.name}() returns {ast.unparse(node.value)}"  # type: ignore
                                               ": set self.return_code and return without a value")
                    manual += tail_manual
                if not tail_manual and isinstance(method.returns, ast.Name) and method.returns.id == "int" \
                        and method.returns.lineno == method.returns.end_lineno:
                    # run() returns nothing
                    index = method.returns.lineno - 1
                    text = changed_lines.get(index, lines[index])
                    offset = len(text) - len(lines[index]) if method.returns.lineno == method.lineno else 0
                    changed_lines[index] = (text[:method.returns.col_offset + offset] + "None"
                                            + text[method.returns.end_col_offset + offset:])

            method_edits += [(index, index + 1, [text]) for index, text in changed_lines.items()]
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


MISSING = object()
# BiobbObject.__init__ is the first statement of the migrated constructors
SUPER_INIT = "super().__init__(**locals())"
# Boilerplate of the constructors done by BiobbObject.__init__
CONSTRUCTOR_BOILERPLATE = {"properties = properties or {}", "properties = properties or dict()",
                           "self.locals_var_dict = locals().copy()", "self.locals_var_dict = locals()",
                           "self.locals_var_dict = dict(locals())", "self.properties = properties"}


def _biobb_object_properties() -> set[str]:
    """The properties that BiobbObject.__init__ reads with its own default (its properties.get("name", ...)
    calls), without binary_path: the default of binary_path is the one documented by each block."""
    tree = ast.parse((Path(__file__).parents[1] / "generic" / "biobb_object.py").read_text())
    init = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "__init__")
    names = {read[0] for node in ast.walk(init) if (read := _properties_get(node))}
    return names - {"binary_path"}


def _properties_get(node: ast.AST, name: str = "properties") -> Optional[tuple[str, Optional[ast.expr]]]:
    """Go from the call <name>.get("key"[, default]) to ("key", default node or None); None for other nodes."""
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get"
            and isinstance(node.func.value, ast.Name) and node.func.value.id == name and not node.keywords
            and 1 <= len(node.args) <= 2 and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
        return node.args[0].value, (node.args[1] if len(node.args) == 2 else None)
    return None


def _literal(node: Optional[ast.expr]) -> object:
    """Go from a default of the code (a literal, dict(a=1), list()...) to its value; MISSING if it is not a literal."""
    if node is None:
        return None
    try:
        return ast.literal_eval(node)
    except (ValueError, SyntaxError, TypeError):
        pass
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("dict", "list", "tuple", "set"):
        try:
            args = [ast.literal_eval(arg) for arg in node.args]
            keywords = {keyword.arg: ast.literal_eval(keyword.value) for keyword in node.keywords if keyword.arg}
        except (ValueError, SyntaxError, TypeError):
            return MISSING
        if len(keywords) == len(node.keywords) and len(args) <= 1:
            return {"dict": dict, "list": list, "tuple": tuple, "set": set}[node.func.id](*args, **keywords)
    return MISSING


def _same(a: object, b: object) -> bool:
    """Same value and same types, also inside lists and dicts (1 is not 1.0, "True" is not True)."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same(a[key], b[key]) for key in a)  # type: ignore
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))  # type: ignore
    return a == b


def _is_super_properties(statement: ast.stmt) -> bool:
    """super().__init__(properties), super(Class, self).__init__(properties) or ...(properties=properties)"""
    if not (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)):
        return False
    call = statement.value
    if not (isinstance(call.func, ast.Attribute) and call.func.attr == "__init__" and isinstance(call.func.value, ast.Call)
            and isinstance(call.func.value.func, ast.Name) and call.func.value.func.id == "super"):
        return False
    arguments = [ast.unparse(arg) for arg in call.args] + [ast.unparse(keyword) for keyword in call.keywords]
    return arguments in (["properties"], ["properties=properties"])


def _char_offset(line: str, byte_offset: int) -> int:
    """Go from the byte offset of the AST to the character offset in **line**."""
    return len(line.encode()[:byte_offset].decode(errors="ignore"))


def _assigned_attributes(statement: ast.stmt) -> set[str]:
    """The self.<name> attributes that **statement** assigns."""
    targets: list[ast.expr] = []
    for node in ast.walk(statement):
        if isinstance(node, ast.Assign):
            targets += node.targets
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets.append(node.target)
    return {node.attr for target in targets for node in ast.walk(target)
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self"}


def _migrate_constructor(cls: ast.ClassDef, init: ast.FunctionDef, lines: list[str], own_properties: set[str]
                         ) -> tuple[Optional[tuple[int, int, list[str]]], list[str]]:
    """Return the edit of the body of the constructor **init** (start and end line indexes and the new
    lines) and the list of what has to be migrated by hand."""
    # Deferred import: the launch() migration does not need file_utils
    from biobb_common.tools import file_utils as fu
    has_docstring = ast.get_docstring(init, clean=False) is not None
    body = init.body[1:] if has_docstring else init.body
    position = next((index for index, statement in enumerate(body) if _is_super_properties(statement)), None)
    if position is None:
        return None, []
    where = f"line {init.lineno}: {cls.name}.__init__()"
    if any(ast.unparse(statement) not in CONSTRUCTOR_BOILERPLATE for statement in body[:position]):
        return None, [f"{where}: statements before super().__init__(properties): BiobbObject.__init__ must be the first "
                      f"statement, called with {SUPER_INIT}"]
    try:
        doc_arguments, doc_properties = fu.get_doc_dicts(ast.get_docstring(cls, clean=False))
    except Exception:
        return None, [f"{where}: the docstring of {cls.name} has no Args, properties and Examples sections that "
                      "BiobbObject can read: migrate the constructor by hand (an intermediate class without them: remove "
                      "its constructor, BiobbObject builds the attributes from the docstring of each block)"]
    # Lines shared by two statements (a = 1; b = 2) can not be removed one by one
    statement_lines = [line for statement in body for line in range(statement.lineno, (statement.end_lineno or statement.lineno) + 1)]
    if len(statement_lines) != len(set(statement_lines)):
        return None, [f"{where}: several statements in one line: migrate the constructor by hand"]

    manual: list[str] = []
    inputs = {name for name, doc in doc_arguments.items() if str(doc.get("input_output", "")).lower().strip().startswith("in")}
    outputs = {name for name, doc in doc_arguments.items() if str(doc.get("input_output", "")).lower().strip().startswith("out")}

    def doc_default(name: str) -> object:
        try:
            return ast.literal_eval(str(doc_properties[name].get("default_value") or "").strip())
        except (ValueError, SyntaxError, TypeError):
            return MISSING

    def documented(name: str) -> bool:
        """A property whose attribute BiobbObject sets from the docstring of the block"""
        return name in doc_properties and name not in own_properties

    removed: set[int] = set()
    # New text of the kept statements, by index in body
    new_text: dict[int, list[str]] = {}
    assigned: set[str] = set()
    for index, statement in enumerate(body):
        text = ast.unparse(statement)
        if index < position or text in CONSTRUCTOR_BOILERPLATE:
            removed.add(index)
            continue
        if index == position:
            first = lines[statement.lineno - 1]
            new_text[index] = [first[:len(first) - len(first.lstrip())] + SUPER_INIT + "\n"]
            continue
        target = statement.targets[0] if isinstance(statement, ast.Assign) and len(statement.targets) == 1 else (
            statement.target if isinstance(statement, ast.AnnAssign) else None)
        attribute = target.attr if (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                                    and target.value.id == "self") else None
        value = getattr(statement, "value", None)
        if attribute == "io_dict" and isinstance(value, ast.Dict):
            # The literal io_dict with the documented arguments: built by BiobbObject
            literal = {ast.unparse(key): {ast.unparse(k): ast.unparse(v) for k, v in zip(group.keys, group.values) if k}
                       for key, group in zip(value.keys, value.values) if key and isinstance(group, ast.Dict)}
            expected = {repr(io): {repr(name): name for name in names} for io, names in (("in", inputs), ("out", outputs))}
            # A group without files can be missing
            if len(literal) == len(value.keys) and set(literal) <= set(expected) and \
                    all(literal.get(io, {}) == files for io, files in expected.items()):
                removed.add(index)
                continue
            manual.append(f"line {statement.lineno}: {cls.name}.io_dict is not the documented input and output arguments: "
                          "BiobbObject builds it from the docstring, keep only the changes after super().__init__()")
        read = _properties_get(value) if value is not None else None
        if attribute and read and read[0] == attribute and documented(attribute) and attribute not in assigned \
                and _same(_literal(read[1]), doc_default(attribute)) and doc_default(attribute) is not MISSING:
            # self.x = properties.get("x", <documented default>): set by BiobbObject
            removed.add(index)
            continue
        # Kept statement: properties.get("documented", <documented default>) -> self.<name>, other uses of
        # properties -> self.properties (BiobbObject merges the global properties)
        replacements: list[tuple[ast.AST, str]] = []
        # The value of an assignment is read before the attribute changes, but inside an if or a loop a read
        # can follow an assignment of the same attribute: those reads are not replaced
        changed = assigned if isinstance(statement, (ast.Assign, ast.AnnAssign)) else assigned | _assigned_attributes(statement)
        for node in ast.walk(statement):
            key = _properties_get(node)
            if not key:
                continue
            name, default = key
            if documented(name):
                code, doc = _literal(default), doc_default(name)
                if doc is MISSING:
                    manual.append(f"line {node.lineno}: the default of the {name} property in the docstring of {cls.name} "  # type: ignore
                                  f"is not a Python literal: ({doc_properties[name].get('default_value')})")
                elif code is MISSING:
                    manual.append(f"line {node.lineno}: {cls.name} property {name}: the default of the code is not a "  # type: ignore
                                  f"literal ({ast.unparse(default)}): if it is the documented one "  # type: ignore
                                  f"({doc_properties[name].get('default_value')}), use self.{name}")
                elif not _same(code, doc):
                    manual.append(f"line {node.lineno}: {cls.name} property {name}: the default of the code "  # type: ignore
                                  f"({ast.unparse(default) if default else None}) is not the one of the docstring "
                                  f"({doc_properties[name].get('default_value')}), which BiobbObject uses: make them equal")
                elif name not in changed:
                    replacements.append((node, f"self.{name}"))
            elif name in own_properties:
                manual.append(f"line {node.lineno}: {cls.name} reads {name}, a property of BiobbObject, which sets "  # type: ignore
                              f"self.{name} with its own default: use it if the default is the same")
            else:
                manual.append(f"line {node.lineno}: {cls.name} property {name} is not documented: kept as "  # type: ignore
                              "self.properties.get(), document it if it is a property of the block")
        inside = {id(child) for node, _ in replacements for child in ast.walk(node)}
        replacements += [(node, "self.properties") for node in ast.walk(statement) if isinstance(node, ast.Name)
                         and node.id == "properties" and isinstance(node.ctx, ast.Load) and id(node) not in inside]
        if replacements:
            new_text[index] = _replace(statement, lines, replacements)
        assigned |= _assigned_attributes(statement)

    # Lines of the body, from the comments that precede its first statement
    start = body[0].lineno - 1
    while start > 0 and (not lines[start - 1].strip() or lines[start - 1].lstrip().startswith("#")) and \
            (not has_docstring or start - 1 >= (init.body[0].end_lineno or 0)):
        start -= 1
    end = body[-1].end_lineno or body[-1].lineno
    owner: dict[int, int] = {line - 1: index for index, statement in enumerate(body)
                             for line in range(statement.lineno, (statement.end_lineno or statement.lineno) + 1)}
    # Comments right above super().__init__() (ie: "# Call parent class constructor") go with the old call
    line = body[position].lineno - 2
    dropped_comments: set[int] = set()
    while line >= start and lines[line].lstrip().startswith("#"):
        dropped_comments.add(line)
        line -= 1
    # Groups of lines without blank lines: the comments of a group whose statements are all removed are removed
    # Lines of the new body, None for the blank lines between groups
    new_lines: list[Optional[str]] = []
    group: list[int] = []

    def flush() -> None:
        # A comment goes with the statements that follow it, up to the next comment or the end of the group:
        # it is removed if all of them are removed (ie: "# Properties specific for BB" above removed reads)
        dropped = set(dropped_comments)
        comments: list[int] = []
        statements: set[int] = set()
        for line in group + [-1]:
            if line == -1 or (line not in owner and comments and statements):
                if statements and statements <= removed:
                    dropped.update(comments)
                comments, statements = [], set()
            if line in owner:
                statements.add(owner[line])
            elif line != -1:
                comments.append(line)
        emitted: set[int] = set()
        for line in group:
            if line in owner:
                index = owner[line]
                if index in removed or index in emitted:
                    continue
                emitted.add(index)
                new_lines.extend(new_text.get(index, lines[body[index].lineno - 1:body[index].end_lineno]))
            elif line not in dropped:
                new_lines.append(lines[line])
        group.clear()

    for line in range(start, end):
        if lines[line].strip() or line in owner:
            group.append(line)
        else:
            flush()
            new_lines.append(None)
    flush()
    # One blank line at most between groups, none at the beginning and at the end
    tidy: list[str] = []
    for text in new_lines:
        if text is not None:
            tidy.append(text)
        elif tidy and tidy[-1] != "\n":
            tidy.append("\n")
    while tidy and tidy[-1] == "\n":
        tidy.pop()
    return (start, end, tidy), manual


def _replace(statement: ast.stmt, lines: list[str], replacements: list[tuple[ast.AST, str]]) -> list[str]:
    """Return the lines of **statement** with the text of each node replaced."""
    first = statement.lineno - 1
    block = lines[first:statement.end_lineno]
    for node, text in sorted(replacements, key=lambda item: (item[0].lineno, item[0].col_offset), reverse=True):  # type: ignore
        start_line, end_line = node.lineno - 1 - first, node.end_lineno - 1 - first  # type: ignore
        start = _char_offset(block[start_line], node.col_offset)  # type: ignore
        end = _char_offset(block[end_line], node.end_col_offset)  # type: ignore
        joined = block[start_line][:start] + text + block[end_line][end:]
        block[start_line:end_line + 1] = [joined]
    return block


def migrate_constructors(source: str) -> tuple[str, list[str]]:
    """Return **source** with the constructors of the blocks migrated, and the list of what has to be
    migrated by hand: BiobbObject.__init__ builds the io_dict, the attributes of the documented properties and
    self.properties, so the constructors only keep their signature, super().__init__(**locals()) and what is
    specific to the block."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(source)
    except SyntaxError as error:
        return source, [f"line {error.lineno}: can not be parsed: {error.msg}"] if "__init__(properties)" in source else []
    lines = source.splitlines(keepends=True)
    own_properties = _biobb_object_properties()
    edits: list[tuple[int, int, list[str]]] = []
    manual: list[str] = []
    for cls in (node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)):
        for init in (node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "__init__"):
            edit, messages = _migrate_constructor(cls, init, lines, own_properties)
            manual += messages
            if edit:
                edits.append(edit)
    for start, end, new_lines in sorted(edits, reverse=True):
        lines[start:end] = new_lines
    migrated = "".join(lines)
    if edits:
        try:
            ast.parse(migrated)
        except SyntaxError:
            return source, manual + ["the migrated constructors can not be parsed: migrate them by hand"]
    return migrated, manual


REMOVED = "\0removed\n"
LAUNCHER_IMPORT = "from biobb_common.generic.biobb_object import launcher\n"
BIOBB_OBJECT_IMPORT = re.compile(r"^from biobb_common\.generic\.biobb_object import BiobbObject$", re.MULTILINE)
ENTRY_POINT = re.compile(r"""(?P<head>["']\s*[\w.-]+\s*=\s*)(?P<module>[\w.]+):main(?P<tail>\s*["'])""")


def _launched_class(function: ast.FunctionDef) -> Optional[str]:
    """Go from a module function to the name of the block class it launches, if it only does
    ``return ToolName(**dict(locals())).launch()`` or passes each of its arguments by name."""
    body = [statement for statement in function.body
            if not (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant) and isinstance(statement.value.value, str))]
    if len(body) != 1 or not isinstance(body[0], ast.Return):
        return None
    call = body[0].value
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "launch"
            and not call.args and not call.keywords and isinstance(call.func.value, ast.Call)
            and isinstance(call.func.value.func, ast.Name)):
        return None
    create = call.func.value
    if create.args:
        return None
    if ast.unparse(create).endswith(("(**dict(locals()))", "(**locals())")):
        return create.func.id  # type: ignore[attr-defined]
    arguments = {argument.arg for argument in function.args.posonlyargs + function.args.args + function.args.kwonlyargs}
    kwarg = function.args.kwarg.arg if function.args.kwarg else None
    by_name = {keyword.arg for keyword in create.keywords if keyword.arg and isinstance(keyword.value, ast.Name) and keyword.value.id == keyword.arg}
    rest = [keyword for keyword in create.keywords if keyword.arg is None]
    if by_name == arguments and len(by_name) + len(rest) == len(create.keywords) and all(
            isinstance(keyword.value, ast.Name) and keyword.value.id == kwarg for keyword in rest):
        return create.func.id  # type: ignore[attr-defined]
    return None


def _parameters(function: ast.FunctionDef) -> list[tuple[ast.arg, Optional[ast.expr]]]:
    """Return the parameters of **function** with their defaults, without ``*args`` and ``**kwargs``."""
    positional = function.args.posonlyargs + function.args.args
    defaults: list[Optional[ast.expr]] = [None] * (len(positional) - len(function.args.defaults)) + list(function.args.defaults)
    return list(zip(positional, defaults)) + list(zip(function.args.kwonlyargs, function.args.kw_defaults))


def _accepts_none(annotation: str) -> bool:
    return "Optional[" in annotation or "None" in annotation or annotation == "Any"


def _signature_replacements(source: str, init: ast.FunctionDef, function: ast.FunctionDef,
                            optional_imported: bool) -> tuple[list[tuple[object, str]], list[str]]:
    """Go from the constructor of a block and its launcher to the replacements of the constructor parameters that
    keep what the launcher had: the annotations the constructor lacks and the ``None`` default of ``properties``."""
    launcher_parameters = {argument.arg: (argument, default) for argument, default in _parameters(function)}
    init_parameters = _parameters(init)[1:]  # self
    replacements: list[tuple[object, str]] = []
    manual = [f"{function.name}(): argument {name} is not an argument of the constructor, the launcher gets the ones of the class"
              for name in launcher_parameters if name not in {argument.arg for argument, _ in init_parameters}]
    for index, (argument, default) in enumerate(init_parameters):
        if argument.arg not in launcher_parameters:
            continue
        launcher_argument, launcher_default = launcher_parameters[argument.arg]
        new_annotation = ast.get_source_segment(source, launcher_argument.annotation) if (
            argument.annotation is None and launcher_argument.annotation is not None) else None
        new_default = ast.get_source_segment(source, launcher_default) if (
            argument.arg == "properties" and default is None and launcher_default is not None) else None
        if new_annotation is None and new_default is None:
            continue
        if new_default is not None and any(later_default is None for _, later_default in init_parameters[index + 1:]):
            manual.append(f"{function.name}(): properties has no default in the constructor and the arguments after it are required")
            new_default = None
            if new_annotation is None:
                continue
        annotation = new_annotation or (ast.get_source_segment(source, argument.annotation) if argument.annotation else None)
        default_text = new_default or (ast.get_source_segment(source, default) if default is not None else None)
        if new_annotation and default_text == "None" and not _accepts_none(new_annotation):
            annotation = f"Optional[{new_annotation}]" if optional_imported else f"{new_annotation} | None"
        text = argument.arg + (f": {annotation}" if annotation else "")
        if default_text is not None:
            text += f" = {default_text}" if annotation else f"={default_text}"
        end = default if default is not None else argument
        span = type("Span", (), {"lineno": argument.lineno, "col_offset": argument.col_offset,
                                 "end_lineno": end.end_lineno, "end_col_offset": end.end_col_offset})
        if span.lineno != span.end_lineno:
            manual.append(f"{function.name}(): parameter {argument.arg} of the constructor spans several lines, give it the annotation of the launcher by hand")
            continue
        replacements.append((span, text))
    return replacements, manual


def _is_main_block(node: ast.stmt) -> bool:
    """``if __name__ == "__main__":``"""
    return (isinstance(node, ast.If) and isinstance(node.test, ast.Compare) and isinstance(node.test.left, ast.Name)
            and node.test.left.id == "__name__" and len(node.test.comparators) == 1
            and isinstance(node.test.comparators[0], ast.Constant) and node.test.comparators[0].value == "__main__")


def _unused_typing_names(original: str, migrated: str) -> set[str]:
    """Names imported from typing that the migrated code no longer uses."""
    tree = ast.parse(migrated)
    imported = {alias.asname or alias.name for node in tree.body if isinstance(node, ast.ImportFrom) and node.module == "typing"
                for alias in node.names}

    def used(text: str, name: str) -> bool:
        code = [line for line in text.splitlines() if not line.startswith("from typing import")]
        return any(re.search(rf"\b{name}\b", line) for line in code)
    return {name for name in imported if used(original, name) and not used(migrated, name)}


def _tidy_removed(lines: list[str]) -> list[str]:
    """Remove the REMOVED lines with the blank lines above them, or the ones below them if there are none above."""
    result: list[str] = []
    index = 0
    while index < len(lines):
        if lines[index] != REMOVED and lines[index].strip():
            result.append(lines[index])
            index += 1
            continue
        run = []
        while index < len(lines) and (lines[index] == REMOVED or not lines[index].strip()):
            run.append(lines[index])
            index += 1
        if REMOVED in run:
            last = len(run) - run[::-1].index(REMOVED)
            run = run[last:] or run[:run.index(REMOVED)][:2]
        result += run
    return result


def migrate_launcher(source: str) -> tuple[str, list[str]]:
    """Return **source** with the end of the module of the blocks migrated, and the list of what has to be migrated
    by hand: the launcher function becomes ``tool_name = launcher(ToolName)`` (its annotations, and the ``None``
    default of ``properties``, move to the constructor), ``tool_name.__doc__ = ToolName.__doc__`` and
    ``main = ToolName.get_main(...)`` are removed and ``if __name__ == "__main__":`` calls ``ToolName.main()``."""
    if ".get_main(" not in source and "(**dict(locals())).launch()" not in source:
        return source, []
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(source)
    except SyntaxError as error:
        return source, [f"line {error.lineno}: can not be parsed: {error.msg}"]
    lines = source.splitlines(keepends=True)
    classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
    optional_imported = any(isinstance(node, ast.ImportFrom) and node.module == "typing" and "Optional" in {alias.name for alias in node.names}
                            for node in tree.body)
    edits: list[tuple[int, int, list[str]]] = []
    manual: list[str] = []
    launched: dict[str, str] = {}
    for function in (node for node in tree.body if isinstance(node, ast.FunctionDef)):
        class_name = _launched_class(function)
        if class_name is None:
            continue
        cls = classes.get(class_name)
        init = next((node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "__init__"), None) if cls else None
        if init is None:
            manual.append(f"{function.name}(): {class_name} is not a class of the module with a constructor, the launcher would not get its arguments")
            continue
        replacements, messages = _signature_replacements(source, init, function, optional_imported)
        manual += messages
        if replacements:
            header = type("Header", (), {"lineno": init.lineno, "end_lineno": max(span.end_lineno for span, _ in replacements)})  # type: ignore[attr-defined]
            edits.append((init.lineno - 1, header.end_lineno, _replace(header, lines, replacements)))  # type: ignore[arg-type]
        start = (function.decorator_list[0].lineno if function.decorator_list else function.lineno) - 1
        edits.append((start, function.end_lineno, [f"{function.name} = launcher({class_name})\n"]))  # type: ignore[arg-type]
        launched[function.name] = class_name

    main_class: Optional[str] = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
            if (isinstance(target, ast.Attribute) and target.attr == "__doc__" and isinstance(target.value, ast.Name)
                    and target.value.id in launched and ast.unparse(value) == f"{launched[target.value.id]}.__doc__"):
                edits.append((node.lineno - 1, node.end_lineno, [REMOVED]))  # type: ignore[arg-type]
            elif (isinstance(target, ast.Name) and target.id == "main" and isinstance(value, ast.Call)
                    and isinstance(value.func, ast.Attribute) and value.func.attr == "get_main" and isinstance(value.func.value, ast.Name)):
                if not value.args or ast.unparse(value.args[0]) not in launched:
                    manual.append(f"line {node.lineno}: main = get_main() of a function that is not a launcher")
                    continue
                main_class = value.func.value.id
                flags = [keyword for keyword in value.keywords if keyword.arg == "custom_flags"] + value.args[2:3]
                if flags:
                    manual.append(f"line {node.lineno}: add custom_flags = {ast.get_source_segment(source, flags[0].value if isinstance(flags[0], ast.keyword) else flags[0])} "
                                  f"to the {main_class} class")
                edits.append((node.lineno - 1, node.end_lineno, [REMOVED]))  # type: ignore[arg-type]
    if not launched:
        return source, manual + (["get_main() without a launcher function: migrate by hand"] if ".get_main(" in source else [])
    main_class = main_class or next(iter(launched.values()))
    for node in (node for node in tree.body if _is_main_block(node)):
        statement = node.body[0]  # type: ignore[attr-defined]
        if len(node.body) == 1 and ast.unparse(statement) == "main()":  # type: ignore[attr-defined]
            indent = lines[statement.lineno - 1][:len(lines[statement.lineno - 1]) - len(lines[statement.lineno - 1].lstrip())]
            edits.append((statement.lineno - 1, statement.end_lineno, [f"{indent}{main_class}.main()\n"]))
        elif any(isinstance(call, ast.Name) and call.id == "main" for call in ast.walk(node)):
            manual.append(f"line {node.lineno}: call {main_class}.main() instead of main() in if __name__ == \"__main__\"")

    for start, end, new_lines in sorted(edits, reverse=True):
        lines[start:end] = new_lines
    migrated = "".join(_tidy_removed(lines))
    # Imports: launcher, and the typing names only the launcher used
    if BIOBB_OBJECT_IMPORT.search(migrated):
        migrated = BIOBB_OBJECT_IMPORT.sub("from biobb_common.generic.biobb_object import BiobbObject, launcher", migrated, count=1)
    else:
        last_import = max(node.end_lineno for node in ast.parse(migrated).body if isinstance(node, (ast.Import, ast.ImportFrom)))  # type: ignore[type-var]
        migrated_lines = migrated.splitlines(keepends=True)
        migrated_lines.insert(last_import, LAUNCHER_IMPORT)  # type: ignore[arg-type]
        migrated = "".join(migrated_lines)
    for name in _unused_typing_names(source, migrated):
        import_line = re.search(r"^from typing import (.+)\n", migrated, re.MULTILINE)
        if not import_line or "(" in import_line.group(1):
            manual.append(f"remove the unused {name} import")
            continue
        names = [imported.strip() for imported in import_line.group(1).split(",") if imported.strip() != name]
        migrated = migrated.replace(import_line.group(0), f"from typing import {', '.join(names)}\n" if names else "", 1)
    try:
        ast.parse(migrated)
    except SyntaxError:
        return source, manual + ["the migrated module can not be parsed: migrate it by hand"]
    return migrated, manual


def migrate_entry_points(source: str, root: Path) -> tuple[str, list[str]]:
    """Return the **source** of a setup.py with the console scripts of the blocks migrated, ``<module>:main`` ->
    ``<module>:ToolName.main``, and the list of the entry points that could not be migrated. The modules are
    looked up in **root**, the folder of the setup.py."""
    manual: list[str] = []

    def migrate(match: re.Match) -> str:
        module = root.joinpath(*match.group("module").split(".")).with_suffix(".py")
        class_name = None
        if module.exists():
            # The class of ToolName.main() in a migrated module, or of main = ToolName.get_main(...)
            for node in ast.parse(module.read_text()).body:
                text = ast.unparse(node.body[0]) if _is_main_block(node) and len(node.body) == 1 else ast.unparse(node)  # type: ignore[attr-defined]
                found = re.fullmatch(r"(\w+)\.main\(\)", text) or re.match(r"main = (\w+)\.get_main\(", text)
                if found:
                    class_name = found.group(1)
        if class_name is None:
            # Not a block, ie: the command line of the provenance
            if not module.exists():
                manual.append(f"{match.group('module')}:main: module not found in {root}")
            return match.group(0)
        return f"{match.group('head')}{match.group('module')}:{class_name}.main{match.group('tail')}"
    return ENTRY_POINT.sub(migrate, source), manual


def python_files(path: Path) -> list[Path]:
    """Return **path** if it is a file, or the Python files inside it, skipping hidden and build directories."""
    if not path.is_dir():
        return [path]
    return sorted(file for file in path.rglob("*.py")
                  if not any(part.startswith(".") or part in SKIPPED_DIRECTORIES for part in file.relative_to(path).parts[:-1]))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Migrate building blocks: @launchlogger launch() -> run(), without the "
                                                 "restart check, the staging, the copy of the outputs, the removal of the "
                                                 "temporary files and the return of the exit code done by BiobbObject.launch(); "
                                                 "constructors without the io_dict and the properties built by BiobbObject.__init__; "
                                                 "launcher functions made by launcher(ToolName) and console scripts ToolName.main.")
    parser.add_argument("paths", nargs="+", help="Python files or directories to migrate.")
    parser.add_argument("--dry-run", action="store_true", help="Only print the files that would change.")
    args = parser.parse_args(argv)

    changed = 0
    pending = 0
    for file in (file for path in args.paths for file in python_files(Path(path))):
        source = file.read_text()
        migrated, manual = migrate_source(source)
        migrated, constructor_manual = migrate_constructors(migrated)
        manual += constructor_manual
        migrated, launcher_manual = migrate_launcher(migrated)
        manual += launcher_manual
        if file.name == "setup.py":
            migrated, entry_point_manual = migrate_entry_points(migrated, file.parent)
            manual += entry_point_manual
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
