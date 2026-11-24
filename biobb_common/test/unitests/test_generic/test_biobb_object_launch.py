# type: ignore
"""Tests of the execution of the blocks: BiobbObject.launch(), inside open_logs() and tracker.track():
check_properties() -> check_arguments() -> check_restart() -> prepare() -> stage_files() -> run()."""
import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

import biobb_common
from biobb_common.generic.biobb_object import BiobbObject
from biobb_common.generic.folder_test import FolderTest, folder_test
from biobb_common.provenance import tracker
from biobb_common.tools import file_utils as fu
from biobb_common.tools import test_fixtures as fx
from biobb_common.tools.migrate_launch import migrate_source, python_files


class FailingFolderTest(FolderTest):
    __doc__ = FolderTest.__doc__

    def run(self) -> int:
        raise RuntimeError("Something went wrong")


class NestedLogsFolderTest(FolderTest):
    """FolderTest whose run() calls a method that opens the logs again."""
    __doc__ = FolderTest.__doc__

    def helper(self) -> None:
        with self.open_logs():
            self.helper_log = self.out_log

    def run(self) -> int:
        self.run_log = self.out_log
        self.helper()
        # The nested context did not close the logs of launch()
        self.handlers_after_helper = len(self.run_log.handlers)
        return super().run()


class StepsFolderTest(FolderTest):
    """FolderTest that records the steps executed by launch()."""
    __doc__ = FolderTest.__doc__

    def check_restart(self) -> bool:
        self.steps = ["check_restart"]
        return super().check_restart()

    def prepare(self) -> None:
        self.steps.append("prepare")
        # Called with the logs of the block open
        self.prepared_with_logs = bool(self.out_log.handlers and self.err_log.handlers)

    def stage_files(self) -> None:
        self.steps.append("stage_files")
        super().stage_files()

    def run(self) -> int:
        self.steps.append("run")
        self.staged_in_run = os.path.isdir(self.stage_io_dict["in"]["input_folder"])
        return super().run()


class StdinFolderTest(FolderTest):
    """FolderTest that stages a file created by the block, like the blocks that use a stdin file."""
    __doc__ = FolderTest.__doc__

    def stage_files(self) -> None:
        self.io_dict["in"]["stdin_file_path"] = fu.create_stdin_file("System")
        super().stage_files()

    def run(self) -> int:
        self.staged_stdin = Path(self.stage_io_dict["in"]["stdin_file_path"]).read_text()
        self.tmp_files.append(self.io_dict["in"]["stdin_file_path"])
        return super().run()


class NoSandboxFolderTest(FolderTest):
    """FolderTest that does not use the sandbox."""
    __doc__ = FolderTest.__doc__

    def stage_files(self) -> None:
        """The block does not use the sandbox: there are no files to stage."""

    def run(self) -> int:
        self.stage_io_dict_in_run = dict(self.stage_io_dict)
        os.makedirs(self.io_dict["out"]["output_folder"], exist_ok=True)
        return 0


class TestBiobbObjectLaunch():
    def setup_class(self):
        fx.test_setup(self, 'folder_test')

    def teardown_class(self):
        fx.test_teardown(self)

    def test_launch_runs_inside_the_tracker_with_the_logs_open(self, monkeypatch):
        calls = []
        original = tracker.track

        @contextmanager
        def spy(obj):
            calls.append(("enter", bool(obj.out_log.handlers), bool(obj.err_log.handlers)))
            with original(obj) as execution:
                yield execution
            calls.append(("exit", execution.return_value, bool(obj.out_log.handlers)))
        monkeypatch.setattr(tracker, "track", spy)
        block = FolderTest(properties=self.properties, **self.paths)
        assert block.launch() == 0
        assert calls == [("enter", True, True), ("exit", 0, True)]
        assert block.out_log.handlers == [] and block.err_log.handlers == []

    def test_tracker_gets_the_value_returned_by_run(self, monkeypatch, tmp_path):
        seen = []
        original = tracker.track

        @contextmanager
        def spy(obj):
            with original(obj) as execution:
                yield execution
            seen.append(execution.return_value)
        monkeypatch.setattr(tracker, "track", spy)
        block = type("Seven", (BiobbObject,), {"__doc__": FolderTest.__doc__, "run": lambda self: 7})(
            properties={"disable_logs": True, "sandbox_path": str(tmp_path)})
        assert block.launch() == 7 and seen == [7]

    def test_launch_steps(self, tmp_path):
        block = StepsFolderTest(properties=self.properties, input_folder=self.paths["input_folder"], output_folder=str(tmp_path / "output_folder"))
        assert block.launch() == 0
        assert block.steps == ["check_restart", "prepare", "stage_files", "run"]
        assert block.prepared_with_logs and block.staged_in_run

    def test_launch_restart_skips_staging_and_run(self, tmp_path):
        paths = {"input_folder": self.paths["input_folder"], "output_folder": str(tmp_path / "output_folder")}
        properties = {**self.properties, "restart": True, "sandbox_path": str(tmp_path)}
        assert StepsFolderTest(properties=properties, **paths).launch() == 0
        sandboxes = set(tmp_path.glob("sandbox_*"))
        block = StepsFolderTest(properties=properties, **paths)
        assert block.launch() == 0
        assert block.steps == ["check_restart"]
        # No new sandbox
        assert set(tmp_path.glob("sandbox_*")) == sandboxes

    def test_stage_files_override_stages_new_inputs(self, tmp_path):
        block = StdinFolderTest(properties=self.properties, input_folder=self.paths["input_folder"], output_folder=str(tmp_path / "output_folder"))
        assert block.launch() == 0
        assert block.staged_stdin == "System"

    def test_empty_stage_files(self, tmp_path):
        properties = {**self.properties, "sandbox_path": str(tmp_path / "sandboxes")}
        block = NoSandboxFolderTest(properties=properties, input_folder=self.paths["input_folder"], output_folder=str(tmp_path / "output_folder"))
        assert block.launch() == 0
        assert block.stage_io_dict_in_run == {"in": {}, "out": {}}
        assert not (tmp_path / "sandboxes").exists()

    def test_launch_checks_the_arguments(self, tmp_path):
        """The properties and the arguments are checked by launch(), not by the constructor: the errors are in the log of the block."""
        missing = str(tmp_path / "missing_input")
        block = StepsFolderTest(properties={**self.properties, "path": str(tmp_path / "step"), "unknown_property": 1},
                                input_folder=missing, output_folder=str(tmp_path / "output_folder"))
        block.steps = []
        with pytest.warns(UserWarning, match="unknown_property is not a recognized property"):
            with pytest.raises(FileNotFoundError, match="Unexisting input_folder"):
                block.launch()
        assert block.steps == []
        assert "Unexisting input_folder" in "".join(p.read_text() for p in (tmp_path / "step").glob("*log*.out"))

    def test_launch_checks_the_directories_of_the_outputs(self, tmp_path):
        """Before the restart check, prepare() and the staging. Not checked by __init__."""
        paths = {"input_folder": self.paths["input_folder"], "output_folder": str(tmp_path / "missing" / "output_folder")}
        block = StepsFolderTest(properties={**self.properties, "sandbox_path": str(tmp_path)}, **paths)
        block.steps = []
        with pytest.raises(FileNotFoundError, match="Unexisting output_folder directory"):
            block.launch()
        assert block.steps == [] and not list(tmp_path.glob("sandbox_*"))
        assert block.out_log.handlers == []

    def test_launcher_function(self):
        assert folder_test(properties=self.properties, **self.paths) == 0
        assert fx.not_empty(self.paths['output_folder'])

    def test_logs_closed_on_error(self):
        block = FailingFolderTest(properties=self.properties, **self.paths)
        with pytest.raises(RuntimeError):
            block.launch()
        assert block.out_log.handlers == [] and block.err_log.handlers == []
        # The logs can be opened again
        with block.open_logs():
            assert block.out_log.handlers
        assert block.out_log.handlers == []

    def test_nested_open_logs(self):
        block = NestedLogsFolderTest(properties=self.properties, **self.paths)
        assert block.launch() == 0
        assert block.helper_log is block.run_log
        assert block.handlers_after_helper > 0
        assert block.run_log.handlers == []

    def test_nested_open_logs_without_handlers(self, tmp_path):
        """No console nor file logs: the loggers have no handlers and the nested context opens the same ones."""
        properties = {**self.properties, "can_write_console_log": False, "can_write_file_log": False, "path": str(tmp_path)}
        block = NestedLogsFolderTest(properties=properties, **self.paths)
        assert block.launch() == 0
        assert block.helper_log is block.run_log and block.handlers_after_helper == 0
        assert not list(tmp_path.glob("log*"))

    def test_open_logs_outside_launch(self):
        """Methods that need the logs outside run(), ie: called by __init__"""
        block = FolderTest(properties=self.properties, **self.paths)
        assert block.out_log is None
        with block.open_logs():
            assert block.out_log.handlers and block.err_log.handlers
        assert block.out_log.handlers == [] and block.err_log.handlers == []

    def test_disable_logs(self, tmp_path):
        properties = {**self.properties, "disable_logs": True, "path": str(tmp_path / "step")}
        block = FolderTest(properties=properties, **self.paths)
        assert block.launch() == 0
        assert block.out_log is None and block.err_log is None
        assert (tmp_path / "step").is_dir()

    def test_restart_skips(self, tmp_path):
        block = FolderTest(properties={**self.properties, "restart": True},
                           input_folder=self.paths["input_folder"], output_folder=str(tmp_path / "output_folder"))
        assert not block.restart_skips()
        assert block.launch() == 0
        assert block.restart_skips() and block.check_restart()
        block.restart = False
        assert not block.restart_skips() and not block.check_restart()

    def test_launch_can_not_be_overridden(self):
        with pytest.raises(TypeError, match="rename it to run"):
            type("OldBlock", (BiobbObject,), {"launch": lambda self: 0})
        # Also the blocks that inherit from another block
        with pytest.raises(TypeError, match="OldFolderTest overrides launch"):
            type("OldFolderTest", (FolderTest,), {"launch": lambda self: 0})

    def test_run_not_implemented(self, tmp_path):
        block = type("EmptyBlock", (BiobbObject,), {"__doc__": FolderTest.__doc__})(properties={"disable_logs": True, "sandbox_path": str(tmp_path)})
        with pytest.raises(NotImplementedError, match="EmptyBlock must implement run"):
            block.launch()

    def test_restart_does_not_skip_blocks_without_outputs(self, tmp_path):
        """launch() checks the restart of every block: a block without output files is always executed."""
        block = type("NoOutputs", (BiobbObject,), {"__doc__": FolderTest.__doc__, "run": lambda self: 7})(
            properties={"disable_logs": True, "restart": True, "sandbox_path": str(tmp_path)})
        assert not block.restart_skips()
        assert block.launch() == 7

    def test_launchlogger_removed(self):
        with pytest.raises(ImportError, match="rename the launch"):
            from biobb_common.tools.file_utils import launchlogger  # noqa: F401
        from biobb_common.tools import file_utils
        with pytest.raises(AttributeError):
            file_utils.not_an_attribute


def test_import_direction():
    """file_utils does not depend on the provenance, BiobbObject imports the tracker and rocrate is not loaded."""
    code = ("import sys; import biobb_common.tools.file_utils; "
            "assert not [m for m in sys.modules if m.startswith('biobb_common.provenance')]; "
            "import biobb_common.generic.biobb_object; "
            "assert 'biobb_common.provenance.tracker' in sys.modules; "
            "assert 'rocrate' not in sys.modules")
    # Run from the directory of the tested package, first in the path of python -c
    subprocess.run([sys.executable, "-c", code], check=True, cwd=Path(biobb_common.__file__).parents[1])


OLD_BLOCK = '''from biobb_common.generic.biobb_object import BiobbObject
from biobb_common.tools.file_utils import launchlogger


class Block(BiobbObject):
    def __init__(self, properties=None, **kwargs) -> None:
        super().__init__(properties)
        self.binary_path = properties.get("binary_path", "tool")

        # Check the properties
        self.check_properties(properties)
        self.check_arguments()

    def check_data_params(self, out_log, out_err):
        fu.log('Checking', out_log)
        self.checked = out_err

    @launchlogger
    def launch(self) -> int:
        """Execute the block."""

        # check input/output paths and parameters
        self.check_data_params(self.out_log, self.err_log)

        # Setup Biobb
        if self.check_restart():
            return 0
        self.stage_files()

        # Run Biobb block
        self.run_biobb()
        return self.return_code
'''

MIGRATED_BLOCK = '''from biobb_common.generic.biobb_object import BiobbObject


class Block(BiobbObject):
    def __init__(self, properties=None, **kwargs) -> None:
        super().__init__(properties)
        self.binary_path = properties.get("binary_path", "tool")

    def prepare(self):
        fu.log('Checking', self.out_log)
        self.checked = self.err_log

    def run(self) -> int:
        """Execute the block."""

        # Run Biobb block
        self.run_biobb()
        return self.return_code
'''

EMPTY_STAGE_FILES = '''    def stage_files(self) -> None:
        """The block does not use the sandbox: there are no files to stage."""

    def run(self) -> int:
'''

STDIN = "        self.io_dict['in']['stdin_file_path'] = fu.create_stdin_file('System')\n"


def test_migrate_source():
    assert migrate_source(OLD_BLOCK) == (MIGRATED_BLOCK, [])
    # Migrated sources are not changed
    assert migrate_source(MIGRATED_BLOCK) == (MIGRATED_BLOCK, [])
    # check_init(properties) in the constructor
    assert migrate_source(OLD_BLOCK.replace("        self.check_properties(properties)\n        self.check_arguments()\n", "        self.check_init(properties)\n")) == (MIGRATED_BLOCK, [])
    # Blocks migrated to run() by a previous version of the tool, that still check the restart and stage the files
    renamed = OLD_BLOCK.replace("    @launchlogger\n    def launch", "    def run").replace("from biobb_common.tools.file_utils import launchlogger\n", "")
    assert migrate_source(renamed) == (MIGRATED_BLOCK, [])
    # Without return annotation, without docstring and without the check of the parameters
    plain = OLD_BLOCK.replace(" -> int", "").replace('        """Execute the block."""\n\n', "").replace(
        "        # check input/output paths and parameters\n        self.check_data_params(self.out_log, self.err_log)\n\n", "")
    assert "    def run(self):\n        # Run Biobb block\n        self.run_biobb()" in migrate_source(plain)[0]
    # Other names of the import are kept
    assert migrate_source(OLD_BLOCK.replace("import launchlogger", "import launchlogger, log"))[0].count("import log\n") == 1


def test_migrate_source_blocks_that_do_not_stage_files():
    """Blocks that did not call stage_files() get an empty stage_files(), with and without restart check."""
    no_stage = OLD_BLOCK.replace("        self.stage_files()\n", "")
    migrated, manual = migrate_source(no_stage)
    assert manual == [] and EMPTY_STAGE_FILES in migrated and "check_restart" not in migrated
    assert migrate_source(migrated) == (migrated, [])
    no_setup = no_stage.replace("        # Setup Biobb\n        if self.check_restart():\n            return 0\n", "")
    migrated, manual = migrate_source(no_setup)
    assert manual == [] and EMPTY_STAGE_FILES in migrated
    # The existing stage_files() of the block is kept
    own_stage = no_stage.replace("    @launchlogger", "    def stage_files(self):\n        pass\n\n    @launchlogger")
    migrated, manual = migrate_source(own_stage)
    assert manual == [] and migrated.count("def stage_files") == 1 and "check_restart" not in migrated


def test_migrate_source_reports_what_it_can_not_migrate():
    # Statements between check_restart() and stage_files(): the method is renamed, the calls are kept
    between = OLD_BLOCK.replace("        self.stage_files()\n", STDIN + "        self.stage_files()\n")
    migrated, manual = migrate_source(between)
    assert len(manual) == 1 and "Block.launch()" in manual[0] and "between check_restart() and stage_files()" in manual[0]
    assert "launchlogger" not in migrated and "    def run(self) -> int:" in migrated
    assert "if self.check_restart():" in migrated and STDIN + "        self.stage_files()\n" in migrated
    assert "self.check_data_params(self.out_log, self.err_log)" in migrated
    # Statements before check_restart()
    before = OLD_BLOCK.replace("        # Setup Biobb\n", STDIN + "        # Setup Biobb\n")
    migrated, manual = migrate_source(before)
    assert len(manual) == 1 and "before check_restart()" in manual[0] and "self.stage_files()" in migrated
    # Other decorated methods are reported and the import kept
    helper = OLD_BLOCK + "\n    @launchlogger\n    def helper(self):\n        pass\n"
    migrated, manual = migrate_source(helper)
    assert len(manual) == 1 and "helper()" in manual[0] and "import launchlogger" in migrated and "    def run(self) -> int:" in migrated
    # Files that can not be parsed are only reported if they may contain a block
    assert migrate_source(OLD_BLOCK + "(")[1] and migrate_source("setup(a=1 b=2)") == ("setup(a=1 b=2)", [])


def test_migrate_skips_hidden_and_build_directories(tmp_path):
    for directory in ("package", ".claude/worktrees/copy/package", "build/lib/package", "package/__pycache__"):
        (tmp_path / directory).mkdir(parents=True)
        (tmp_path / directory / "block.py").write_text(OLD_BLOCK)
    assert python_files(tmp_path) == [tmp_path / "package" / "block.py"]
    assert python_files(tmp_path / "package" / "block.py") == [tmp_path / "package" / "block.py"]
