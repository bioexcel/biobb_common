# type: ignore
"""Tests of the execution of the blocks: BiobbObject.launch(), inside open_logs() and tracker.track():
check_properties() -> check_arguments() -> check_restart() -> prepare() -> stage_files() -> run() ->
copy_to_host() -> remove_tmp_files() -> check_arguments(output_files_created=True)."""
import os
import shutil
import subprocess
import sys
import zipfile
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

    def run(self) -> None:
        raise RuntimeError("Something went wrong")


class NestedLogsFolderTest(FolderTest):
    """FolderTest whose run() calls a method that opens the logs again."""
    __doc__ = FolderTest.__doc__

    def helper(self) -> None:
        with self.open_logs():
            self.helper_log = self.out_log

    def run(self) -> None:
        self.run_log = self.out_log
        self.helper()
        # The nested context did not close the logs of launch()
        self.handlers_after_helper = len(self.run_log.handlers)
        super().run()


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

    def run(self) -> None:
        self.steps.append("run")
        self.staged_in_run = os.path.isdir(self.sandbox_file("input_folder"))
        super().run()

    def copy_to_host(self) -> None:
        self.steps.append("copy_to_host")
        super().copy_to_host()

    def remove_tmp_files(self) -> None:
        self.steps.append("remove_tmp_files")
        super().remove_tmp_files()

    def check_arguments(self, output_files_created: bool = False, raise_exception: bool = True) -> None:
        if output_files_created:
            self.steps.append("check_outputs")
            self.output_check_raises = raise_exception
        super().check_arguments(output_files_created=output_files_created, raise_exception=raise_exception)


class StdinFolderTest(FolderTest):
    """FolderTest that stages a file created by the block, like the blocks that use a stdin file."""
    __doc__ = FolderTest.__doc__

    def stage_files(self) -> None:
        self.io_dict["in"]["stdin_file_path"] = fu.create_stdin_file("System")
        super().stage_files()

    def run(self) -> None:
        self.staged_stdin = Path(self.sandbox_file("stdin_file_path")).read_text()
        self.tmp_files.append(self.io_dict["in"]["stdin_file_path"])
        super().run()


class NoSandboxFolderTest(FolderTest):
    """FolderTest that does not use the sandbox."""
    __doc__ = FolderTest.__doc__

    def stage_files(self) -> None:
        """The block does not use the sandbox: there are no files to stage."""

    def run(self) -> None:
        self.stage_io_dict_in_run = dict(self.stage_io_dict)
        os.makedirs(self.io_dict["out"]["output_folder"], exist_ok=True)


class ExitCodeFolderTest(StepsFolderTest):
    """FolderTest whose command fails: run() sets self.return_code."""
    __doc__ = FolderTest.__doc__

    def run(self) -> None:
        super().run()
        self.return_code = 2


class EarlyReturnFolderTest(StepsFolderTest):
    """FolderTest that ends run() with an early return."""
    __doc__ = FolderTest.__doc__

    def run(self) -> None:
        self.steps.append("run")
        os.makedirs(self.sandbox_file("output_folder"))
        if self.n:
            return
        raise AssertionError("not reached")


class CommandFolderTest(FolderTest):
    """FolderTest that runs a command on the staged files: it lists the input folder in the output folder."""
    __doc__ = FolderTest.__doc__

    def run(self) -> None:
        output_folder, input_folder = self.stage_io_dict["out"]["output_folder"], self.stage_io_dict["in"]["input_folder"]
        self.cmd = ["mkdir", output_folder, "&&", "ls", input_folder, ">", f"{output_folder}/listing.txt"]
        self.run_biobb()


class ZipFolderTest(FolderTest):
    """FolderTest whose output folder is a zip file, like the workflow data of biobb_haddock."""
    __doc__ = FolderTest.__doc__

    def run(self) -> None:
        folder = self.create_tmp_dir()
        Path(folder, "file_1.txt").write_text("1")
        shutil.make_archive(self.sandbox_file("output_folder")[:-4], "zip", folder)


class FailingCopyFolderTest(FolderTest):
    __doc__ = FolderTest.__doc__

    def copy_to_host(self) -> None:
        raise RuntimeError("Can not copy the outputs")


def set_return_code_7(self) -> None:
    self.return_code = 7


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

    def test_tracker_gets_the_return_code(self, monkeypatch, tmp_path):
        seen = []
        original = tracker.track

        @contextmanager
        def spy(obj):
            with original(obj) as execution:
                yield execution
            seen.append(execution.return_value)
        monkeypatch.setattr(tracker, "track", spy)
        block = type("Seven", (BiobbObject,), {"__doc__": FolderTest.__doc__, "run": set_return_code_7})(
            properties={"disable_logs": True, "sandbox_path": str(tmp_path)})
        assert block.launch() == 7 and seen == [7]

    def test_launch_steps(self, tmp_path):
        properties = {**self.properties, "remove_tmp": True, "sandbox_path": str(tmp_path)}
        block = StepsFolderTest(properties=properties, input_folder=self.paths["input_folder"], output_folder=str(tmp_path / "output_folder"))
        assert block.launch() == 0
        assert block.steps == ["check_restart", "prepare", "stage_files", "run", "copy_to_host", "remove_tmp_files", "check_outputs"]
        assert block.prepared_with_logs and block.staged_in_run
        assert (tmp_path / "output_folder" / "new_1.txt").is_file() and not list(tmp_path.glob("sandbox_*"))
        # The outputs are checked without raising
        assert block.output_check_raises is False

    def test_launch_returns_the_return_code(self, tmp_path):
        """The command failed: the outputs are copied and the temporary files removed, as when it succeeds."""
        properties = {**self.properties, "remove_tmp": True, "sandbox_path": str(tmp_path)}
        block = ExitCodeFolderTest(properties=properties, input_folder=self.paths["input_folder"], output_folder=str(tmp_path / "output_folder"))
        assert block.launch() == 2
        assert block.steps[-3:] == ["copy_to_host", "remove_tmp_files", "check_outputs"]
        assert not list(tmp_path.glob("sandbox_*"))

    def test_early_return(self, tmp_path):
        """An early return of run() gets the same end as the normal one."""
        properties = {**self.properties, "remove_tmp": True, "sandbox_path": str(tmp_path)}
        block = EarlyReturnFolderTest(properties=properties, input_folder=self.paths["input_folder"], output_folder=str(tmp_path / "output_folder"))
        assert block.launch() == 0
        assert block.steps == ["check_restart", "prepare", "stage_files", "run", "copy_to_host", "remove_tmp_files", "check_outputs"]
        assert (tmp_path / "output_folder").is_dir() and not list(tmp_path.glob("sandbox_*"))

    @pytest.mark.parametrize("block_class, error", [(FailingFolderTest, "Something went wrong"),
                                                    (FailingCopyFolderTest, "Can not copy the outputs")])
    def test_failure_keeps_the_temporary_files(self, tmp_path, block_class, error):
        """The exception is raised again, the temporary files are kept and listed in the log and the outputs of a failed run() are not copied."""
        properties = {**self.properties, "remove_tmp": True, "path": str(tmp_path / "step"), "sandbox_path": str(tmp_path)}
        block = block_class(properties=properties, input_folder=self.paths["input_folder"], output_folder=str(tmp_path / "output_folder"))
        with pytest.raises(RuntimeError, match=error):
            block.launch()
        sandbox, = tmp_path.glob("sandbox_*")
        assert f"Temporary files kept after the error: {sandbox}" in "".join(p.read_text() for p in (tmp_path / "step").glob("*log*.out"))
        assert not (tmp_path / "output_folder").exists()

    @pytest.mark.parametrize("properties", [{}, {"container_path": "docker"}])
    def test_stage_files(self, tmp_path, properties):
        """The inputs are copied to the sandbox and the command uses the files by name, locally and in containers."""
        block = FolderTest(properties={**self.properties, **properties, "sandbox_path": str(tmp_path)},
                           input_folder=self.paths["input_folder"], output_folder=str(tmp_path / "output_folder"))
        block.stage_files()
        sandbox = Path(block.stage_io_dict["unique_dir"])
        assert block.stage_io_dict["in"] == {"input_folder": "input_folder"} and block.stage_io_dict["out"] == {"output_folder": "output_folder"}
        assert (sandbox / "input_folder" / "file2.txt").is_file()

    def test_command_runs_in_the_sandbox(self, tmp_path):
        """The command runs in the sandbox, where it finds the staged files, and the current directory does not change."""
        cwd = os.getcwd()
        block = CommandFolderTest(properties={**self.properties, "remove_tmp": False, "path": str(tmp_path / "step"), "sandbox_path": str(tmp_path)},
                                  input_folder=self.paths["input_folder"], output_folder=str(tmp_path / "output_folder"))
        assert block.launch() == 0
        assert os.getcwd() == cwd
        assert (tmp_path / "output_folder" / "listing.txt").read_text().split() == sorted(os.listdir(self.paths["input_folder"]))
        sandbox = block.stage_io_dict["unique_dir"]
        assert f"Launching command in {sandbox} (it may take a while): mkdir output_folder" in "".join(p.read_text() for p in (tmp_path / "step").glob("*log*.out"))

    @pytest.mark.parametrize("container_path, expected", [("docker", ["-w", "/data", "-v", "{sandbox}:/data"]),
                                                          ("singularity", ["--pwd", "/data", "--bind", "{sandbox}:/data"]),
                                                          ("pcocc", ["--cwd", "/data", "--mount", "{sandbox}:/data"])])
    def test_container_runs_in_the_sandbox(self, tmp_path, monkeypatch, container_path, expected):
        """The container mounts the sandbox in container_volume_path and runs the command there."""
        monkeypatch.setattr(fu, "get_singularity_image", lambda container_image, **kwargs: container_image)
        block = FolderTest(properties={**self.properties, "container_path": container_path, "container_image": "image",
                                       "sandbox_path": str(tmp_path)}, output_folder=str(tmp_path / "output_folder"))
        block.stage_files()
        block.cmd = ["ls", block.stage_io_dict["out"]["output_folder"]]
        block.create_cmd_line()
        sandbox = block.stage_io_dict["unique_dir"]
        expected = [item.format(sandbox=sandbox) for item in expected]
        start = block.cmd.index(expected[0])
        assert block.cmd[start:start + 4] == expected
        assert block.cmd[-1].strip('\\"') == "ls output_folder"

    def test_command_runs_in_a_sandbox_folder(self, tmp_path):
        """run_biobb(cwd=) runs the command in a folder of the sandbox, and in the same folder of the container volume."""
        block = FolderTest(properties={**self.properties, "sandbox_path": str(tmp_path)}, output_folder=str(tmp_path / "output_folder"))
        block.stage_files()
        run_dir = block.create_tmp_dir()
        block.cmd = ["pwd", ">", "here.txt"]
        block.run_biobb(cwd=run_dir)
        assert block.return_code == 0 and (Path(run_dir) / "here.txt").read_text().strip() == str(Path(run_dir).resolve())
        with pytest.raises(ValueError, match="is not in the sandbox"):
            block.run_biobb(cwd=str(tmp_path))
        block.container_path, block.container_image, block.cmd = "docker", "image", ["pwd"]
        block.create_cmd_line(cwd=run_dir)
        assert block.cmd[block.cmd.index("-w") + 1] == f"/data/{Path(run_dir).name}"

    @pytest.mark.parametrize("properties", [{}, {"container_path": "docker"}])
    def test_sandbox_file(self, tmp_path, properties):
        """The path on the host of a staged file, whatever path the command uses."""
        block = FolderTest(properties={**self.properties, **properties, "sandbox_path": str(tmp_path)},
                           input_folder=self.paths["input_folder"], output_folder=str(tmp_path / "output_folder"))
        block.stage_files()
        sandbox = Path(block.stage_io_dict["unique_dir"])
        assert block.sandbox_file("output_folder") == str(sandbox / "output_folder")
        assert block.sandbox_file("input_folder") == str(sandbox / Path(self.paths["input_folder"]).name)
        assert Path(block.sandbox_file("input_folder")).is_dir()

    @pytest.mark.parametrize("properties", [{}, {"container_path": "docker"}])
    def test_staged_path(self, tmp_path, properties):
        """create_tmp_file() and create_tmp_dir() in the sandbox, removed by remove_tmp_files(), and their path for the command."""
        block = FolderTest(properties={**self.properties, **properties, "remove_tmp": True, "sandbox_path": str(tmp_path)},
                           input_folder=self.paths["input_folder"], output_folder=str(tmp_path / "output_folder"))
        block.stage_files()
        sandbox = block.stage_io_dict["unique_dir"]
        tmp_dir = block.create_tmp_dir()
        tmp_file = block.create_tmp_file(".in")
        assert Path(tmp_dir).parent == Path(sandbox) and Path(tmp_file).parent == Path(sandbox) and Path(tmp_dir).is_dir()
        name = f"{Path(tmp_dir).name}/leap.in"
        assert block.staged_path(Path(tmp_dir) / "leap.in") == name
        assert block.staged_path(block.sandbox_file("output_folder")) == "output_folder"
        with pytest.raises(ValueError, match="is not in the sandbox"):
            block.staged_path(tmp_path / "elsewhere.in")
        block.remove_tmp_files()
        assert not Path(sandbox).exists()

    def test_create_tmp_dir_log(self, tmp_path):
        """The creation of a temporary folder is written in the out_log only with log=True."""
        block = FolderTest(properties={**self.properties, "path": str(tmp_path / "step"), "sandbox_path": str(tmp_path)},
                           input_folder=self.paths["input_folder"], output_folder=str(tmp_path / "output_folder"))
        with block.open_logs():
            block.stage_files()
            silent = block.create_tmp_dir()
            logged = block.create_tmp_dir(log=True)
        log = "".join(p.read_text() for p in (tmp_path / "step").glob("*log*.out"))
        assert f"Creating {logged} temporary folder" in log and silent not in log

    def test_tmp_files_without_sandbox(self, tmp_path):
        """Blocks without sandbox create their temporary files in sandbox_path, and the command sees them there."""
        block = NoSandboxFolderTest(properties={**self.properties, "remove_tmp": True, "sandbox_path": str(tmp_path), "container_path": "docker"},
                                    input_folder=self.paths["input_folder"], output_folder=str(tmp_path / "output_folder"))
        block.stage_files()
        tmp_dir = block.create_tmp_dir()
        tmp_file = block.create_tmp_file(".txt")
        assert Path(tmp_dir).parent == tmp_path and Path(tmp_dir).is_dir() and Path(tmp_file).parent == tmp_path
        assert block.staged_path(tmp_file) == tmp_file
        block.remove_tmp_files()
        assert not Path(tmp_dir).exists()

    def test_staged_path_disable_sandbox(self, tmp_path, monkeypatch):
        """With disable_sandbox the command runs in the current directory, mounted in a container: its files
        by their path relative to it, the other host paths as they are."""
        monkeypatch.chdir(tmp_path)
        block = FolderTest(properties={**self.properties, "disable_sandbox": True, "container_path": "docker"},
                           input_folder=self.paths["input_folder"], output_folder=str(tmp_path / "output_folder"))
        block.stage_files()
        tmp_file = block.create_tmp_file(".gro")
        assert Path(tmp_file).parent == tmp_path and block.staged_path(tmp_file) == Path(tmp_file).name
        assert block.staged_path(self.paths["input_folder"]) == self.paths["input_folder"]

    def test_sandbox_file_without_sandbox(self, tmp_path):
        """The paths of io_dict: sandbox disabled, block without sandbox, optional files not given and unknown files."""
        paths = {"input_folder": self.paths["input_folder"], "output_folder": str(tmp_path / "output_folder")}
        block = FolderTest(properties={**self.properties, "disable_sandbox": True}, **paths)
        block.stage_files()
        assert block.sandbox_file("output_folder") == paths["output_folder"]
        block = NoSandboxFolderTest(properties=self.properties, **paths)
        block.stage_files()
        assert block.sandbox_file("input_folder") == paths["input_folder"]
        block = FolderTest(properties={**self.properties, "sandbox_path": str(tmp_path)}, output_folder=paths["output_folder"])
        block.stage_files()
        assert block.sandbox_file("input_folder") is None
        with pytest.raises(KeyError, match="output_file is not an input or output file of FolderTest"):
            block.sandbox_file("output_file")

    def test_copy_zip_output_folder(self, tmp_path):
        """A dir output named .zip is copied to the host as a file."""
        block = ZipFolderTest(properties={**self.properties, "path": str(tmp_path / "step"), "sandbox_path": str(tmp_path)},
                              output_folder=str(tmp_path / "output_folder.zip"))
        assert block.launch() == 0
        assert zipfile.ZipFile(tmp_path / "output_folder.zip").namelist() == ["file_1.txt"]

    def test_copy_to_host_without_sandbox(self, tmp_path, monkeypatch):
        """With disable_sandbox the command writes the outputs at their paths: copy_to_host() neither logs them
        as missing nor copies over them a file of the current directory with their name."""
        monkeypatch.chdir(tmp_path)
        output = tmp_path / "outputs" / "output_folder.zip"
        output.parent.mkdir()
        properties = {**self.properties, "disable_sandbox": True, "path": str(tmp_path / "step")}
        assert ZipFolderTest(properties=properties, output_folder=str(output)).launch() == 0
        assert "missing in the sandbox" not in "".join(p.read_text() for p in (tmp_path / "step").glob("*log*.out"))
        Path("output_folder.zip").write_text("stale")
        assert ZipFolderTest(properties=properties, output_folder=str(output)).launch() == 0
        assert zipfile.ZipFile(output).namelist() == ["file_1.txt"] and Path("output_folder.zip").read_text() == "stale"

    def test_missing_outputs_warn(self, tmp_path):
        properties = {**self.properties, "sandbox_path": str(tmp_path / "sandboxes")}
        block = type("NoOutput", (NoSandboxFolderTest,), {"__doc__": FolderTest.__doc__, "run": lambda self: None})(
            properties=properties, input_folder=self.paths["input_folder"], output_folder=str(tmp_path / "output_folder"))
        with pytest.warns(UserWarning, match="Unexisting output_folder file"):
            assert block.launch() == 0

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

    def test_run_not_implemented(self, tmp_path):
        block = type("EmptyBlock", (BiobbObject,), {"__doc__": FolderTest.__doc__})(properties={"disable_logs": True, "sandbox_path": str(tmp_path)})
        with pytest.raises(NotImplementedError, match="EmptyBlock must implement run"):
            block.launch()

    def test_restart_does_not_skip_blocks_without_outputs(self, tmp_path):
        """launch() checks the restart of every block: a block without output files is always executed."""
        block = type("NoOutputs", (BiobbObject,), {"__doc__": FolderTest.__doc__, "run": set_return_code_7})(
            properties={"disable_logs": True, "restart": True, "sandbox_path": str(tmp_path)})
        assert not block.restart_skips()
        assert block.launch() == 7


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

        # Copy files to host
        self.copy_to_host()

        # Remove temporary file(s)
        self.tmp_files.append(self.tmp_folder)
        self.remove_tmp_files()

        self.check_arguments(output_files_created=True, raise_exception=False)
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

    def run(self) -> None:
        """Execute the block."""

        # Run Biobb block
        self.run_biobb()

        # Remove temporary file(s)
        self.tmp_files.append(self.tmp_folder)
'''

EMPTY_STAGE_FILES = '''    def stage_files(self) -> None:
        """The block does not use the sandbox: there are no files to stage."""

    def run(self) -> None:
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
    assert "launchlogger" not in migrated and "    def run(self) -> None:" in migrated
    assert "if self.check_restart():" in migrated and STDIN + "        self.stage_files()\n" in migrated
    assert "self.check_data_params(self.out_log, self.err_log)" in migrated
    # Statements before check_restart()
    before = OLD_BLOCK.replace("        # Setup Biobb\n", STDIN + "        # Setup Biobb\n")
    migrated, manual = migrate_source(before)
    assert len(manual) == 1 and "before check_restart()" in manual[0] and "self.stage_files()" in migrated
    # Other decorated methods are reported and the import kept
    helper = OLD_BLOCK + "\n    @launchlogger\n    def helper(self):\n        pass\n"
    migrated, manual = migrate_source(helper)
    assert len(manual) == 1 and "helper()" in manual[0] and "import launchlogger" in migrated and "    def run(self) -> None:" in migrated
    # Files that can not be parsed are only reported if they may contain a block
    assert migrate_source(OLD_BLOCK + "(")[1] and migrate_source("setup(a=1 b=2)") == ("setup(a=1 b=2)", [])


def test_migrate_skips_hidden_and_build_directories(tmp_path):
    for directory in ("package", ".claude/worktrees/copy/package", "build/lib/package", "package/__pycache__"):
        (tmp_path / directory).mkdir(parents=True)
        (tmp_path / directory / "block.py").write_text(OLD_BLOCK)
    assert python_files(tmp_path) == [tmp_path / "package" / "block.py"]
    assert python_files(tmp_path / "package" / "block.py") == [tmp_path / "package" / "block.py"]


RUN_BLOCK = '''class Block(BiobbObject):
    def run(self) -> int:
        """Execute the block."""
        if not self.io_dict["in"]:
            fu.log("Nothing to do")
            return self.return_code
{body}'''

TAIL = '''        # Copy files to host
        self.copy_to_host()

        # Remove temporary file(s)
        if self.container_path:
            self.tmp_files.extend([self.tmp_folder, "tool.log"])
        else:
            for name in ("a", "b"):
                self.tmp_files.append(name)
        self.remove_tmp_files()

        # Check output arguments
        self.check_arguments(output_files_created=True, raise_exception=False)

        return self.return_code
'''

MIGRATED_RUN_BLOCK = '''class Block(BiobbObject):
    def run(self) -> None:
        """Execute the block."""
        if not self.io_dict["in"]:
            fu.log("Nothing to do")
            return
{body}'''

KEPT_TMP_FILES = '''
        # Remove temporary file(s)
        if self.container_path:
            self.tmp_files.extend([self.tmp_folder, "tool.log"])
        else:
            for name in ("a", "b"):
                self.tmp_files.append(name)
'''


def test_migrate_source_end_of_run():
    """The end of run() executed by BiobbObject.launch() is removed, with its comments: the temporary
    files added to the list are kept, the early returns of the exit code return nothing and run() returns None."""
    command = "        self.run_biobb()\n"
    migrated = MIGRATED_RUN_BLOCK.format(body=command + KEPT_TMP_FILES)
    assert migrate_source(RUN_BLOCK.format(body=command + "\n" + TAIL)) == (migrated, [])
    assert migrate_source(migrated) == (migrated, [])
    # The end of the method is followed by another method and by a function
    following = "\n    def helper(self):\n        pass\n\n\ndef block():\n    pass\n"
    assert migrate_source(RUN_BLOCK.format(body=command + "\n" + TAIL) + following) == (migrated + following, [])
    # Blocks that execute no command and return 0: the exit code is still 0
    python = "        self.io_dict['out']['output_path'].write_text('done')\n"
    old = RUN_BLOCK.format(body=python + TAIL.replace("return self.return_code", "return 0")).replace("return self.return_code", "return 0")
    assert migrate_source(old) == (MIGRATED_RUN_BLOCK.format(body=python + KEPT_TMP_FILES), [])
    # Only the end of the method: nothing is left after the docstring
    only_tail = 'class Block(BiobbObject):\n    def run(self):\n        """Execute the block."""\n' + TAIL + "\n\nx = 1\n"
    assert migrate_source(only_tail) == ('class Block(BiobbObject):\n    def run(self):\n        """Execute the block."""\n'
                                         + KEPT_TMP_FILES + "\n\nx = 1\n", [])


def test_migrate_source_end_of_run_reports_what_it_can_not_migrate():
    command = "        self.run_biobb()\n"
    # Work on the outputs after the copy: the end of run() is not changed
    work = RUN_BLOCK.format(body=command + TAIL.replace("        # Remove temporary file(s)\n", "        zip_top(self.io_dict['out']['output_top_zip_path'])\n"))
    migrated, manual = migrate_source(work)
    assert migrated == work and len(manual) == 1 and "statements after copy_to_host(): do that work in the sandbox before copy_to_host()" in manual[0]
    # And after the removal of the temporary files
    work = RUN_BLOCK.format(body=command + TAIL.replace("        # Check output arguments\n", "        process_summary(self.io_dict['out'])\n"))
    assert migrate_source(work) == (work, [manual[0]])
    # copy_to_host() inside an if
    nested = RUN_BLOCK.format(body=command + TAIL.replace("        self.copy_to_host()\n", "        if self.zip:\n            zip_output()\n        else:\n            self.copy_to_host()\n"))
    migrated, manual = migrate_source(nested)
    assert migrated == nested and len(manual) == 1 and "inside an if, a loop or another statement" in manual[0]
    # copy_to_host() after remove_tmp_files()
    swapped = RUN_BLOCK.format(body=command + "        self.remove_tmp_files()\n        self.copy_to_host()\n        return self.return_code\n")
    migrated, manual = migrate_source(swapped)
    assert migrated == swapped and len(manual) == 1 and "in another order" in manual[0]
    # Other returned values, and return 0 after a command
    for value in ("mdrun_return_code", "0"):
        returning = RUN_BLOCK.format(body=command + TAIL.replace("return self.return_code", f"return {value}"))
        migrated, manual = migrate_source(returning)
        assert migrated == returning and len(manual) == 1 and f"run() returns {value}: set self.return_code instead" in manual[0]
    # Early returns of other values: the end of the method is migrated
    early = RUN_BLOCK.format(body=command + "        if self.return_code:\n            return 1\n" + TAIL)
    migrated, manual = migrate_source(early)
    assert len(manual) == 1 and "Block.run() returns 1: set self.return_code and return without a value" in manual[0]
    assert "            return 1\n" in migrated and "self.copy_to_host()" not in migrated and "    def run(self) -> int:" in migrated


def test_migrate_source_end_of_run_without_copy():
    """Blocks whose run() did not call copy_to_host() are reported, unless they define stage_files()."""
    no_copy = RUN_BLOCK.format(body="        write_output()\n" + TAIL.replace("        # Copy files to host\n        self.copy_to_host()\n\n", ""))
    migrated, manual = migrate_source(no_copy)
    assert "self.remove_tmp_files()" not in migrated and "return self.return_code" not in migrated
    assert len(manual) == 1 and "did not call copy_to_host()" in manual[0] and "empty stage_files()" in manual[0]
    own_stage = no_copy.replace("    def run(self)", "    def stage_files(self):\n        pass\n\n    def run(self)")
    assert migrate_source(own_stage)[1] == []


def test_migrate_source_other_run_methods():
    """The run() methods of other classes are not changed, and the restart check left in run() keeps its return."""
    thread = "class Worker(Thread):\n    def run(self) -> int:\n        if not self.queue:\n            return 0\n        work()\n        return 0\n"
    assert migrate_source(thread) == (thread, [])
    restart = "class Block(BiobbObject):\n    def run(self):\n        if self.check_restart():\n            return 0\n" + STDIN + "        self.stage_files()\n        self.run_biobb()\n" + TAIL
    migrated, manual = migrate_source(restart)
    assert len(manual) == 1 and "between check_restart() and stage_files()" in manual[0]
    assert "        if self.check_restart():\n            return 0\n" in migrated and "copy_to_host" not in migrated
