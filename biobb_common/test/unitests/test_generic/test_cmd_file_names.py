# type: ignore
"""BiobbObject.execute_command(): the command line runs through a shell, so a block whose command has
the name of an input or output file that the shell would interpret (ie: "in$(touch pwned)") fails with
ValueError before running it."""
from pathlib import Path

import pytest

from biobb_common.generic.folder_test import FolderTest
from biobb_common.tools import file_utils as fu


class ListingFolderTest(FolderTest):
    """FolderTest whose command lists the input folder in the output folder, with the paths of stage_io_dict."""
    __doc__ = FolderTest.__doc__

    def run(self) -> None:
        output_folder, input_folder = self.stage_io_dict["out"]["output_folder"], self.stage_io_dict["in"]["input_folder"]
        self.cmd = ["mkdir", output_folder, "&&", "ls", input_folder, ">", f"{output_folder}/listing.txt"]
        self.run_biobb()


class StagedPathFolderTest(FolderTest):
    """FolderTest whose command uses staged_path(): relative to the current directory without sandbox."""
    __doc__ = FolderTest.__doc__

    def run(self) -> None:
        output_folder = self.staged_path(self.sandbox_file("output_folder"))
        input_folder = self.staged_path(self.sandbox_file("input_folder"))
        self.cmd = ["mkdir", output_folder, "&&", "ls", input_folder, ">", f"{output_folder}/listing.txt"]
        self.run_biobb()


class OutputOnlyFolderTest(FolderTest):
    """FolderTest whose command only has the output folder: the input folder is not in the command line."""
    __doc__ = FolderTest.__doc__

    def run(self) -> None:
        self.cmd = ["mkdir", self.stage_io_dict["out"]["output_folder"]]
        self.run_biobb()


INJECTED_NAMES = ["in$(touch pwned)", "in`touch pwned`", "in;touch pwned;", "in|touch pwned", "in&&touch pwned",
                  "in>pwned", "my input", "input (1)", "in'put", 'in"put', "in\\put", "in*", "in\nput"]


def make_input(parent: Path, name: str) -> str:
    folder = parent / name
    folder.mkdir(parents=True)
    (folder / "file1.txt").write_text("1")
    return str(folder)


def properties(tmp_path: Path, **extra) -> dict:
    return {"n": 1, "file_prefix": "new", "remove_tmp": False, "path": str(tmp_path / "step"),
            "sandbox_path": str(tmp_path / "sandboxes"), **extra}


def pwned(tmp_path: Path) -> list:
    return [path for path in tmp_path.rglob("*") if path.name == "pwned"]


@pytest.mark.parametrize("text", ["topol.top", "md_1.part0001.gro", "a+b=c,d@e%f:g.pdb", "dir/sub-dir/traj.xtc",
                                  "proteína.pdb", "分子.pdb"])
def test_is_shell_safe(text):
    assert fu.is_shell_safe(text)


@pytest.mark.parametrize("text", ["", "a$(id).gro", "a`id`.gro", "a;id.gro", "a|b", "a&b", "a>b", "a<b", "a(1).pdb",
                                  "a b.pdb", "a\tb", "a\nb", "a'b", 'a"b', "a\\b", "a*b", "a?b", "a[1]", "a{b,c}",
                                  "~a", "#a", "a!b"])
def test_is_not_shell_safe(text):
    assert not fu.is_shell_safe(text)


@pytest.mark.parametrize("name", INJECTED_NAMES)
def test_input_name(tmp_path, name):
    block = ListingFolderTest(properties=properties(tmp_path), input_folder=make_input(tmp_path, name),
                              output_folder=str(tmp_path / "output_folder"))
    with pytest.raises(ValueError, match="(?s)in the path of input_folder .* has characters that the shell interprets"):
        block.launch()
    assert not pwned(tmp_path) and not (tmp_path / "output_folder").exists()


@pytest.mark.parametrize("name", ["out;touch pwned", "out$(touch pwned)", "my output"])
def test_output_name(tmp_path, name):
    block = ListingFolderTest(properties=properties(tmp_path), input_folder=make_input(tmp_path, "input_folder"),
                              output_folder=str(tmp_path / name))
    with pytest.raises(ValueError, match="in the path of output_folder"):
        block.launch()
    assert not pwned(tmp_path) and not (tmp_path / name).exists()


def test_name_not_in_the_command(tmp_path):
    """The input folder is read by Python, not by the command: its name is not checked."""
    block = OutputOnlyFolderTest(properties=properties(tmp_path), input_folder=make_input(tmp_path, "in$(touch pwned)"),
                                 output_folder=str(tmp_path / "output_folder"))
    assert block.launch() == 0
    assert (tmp_path / "output_folder").is_dir() and not pwned(tmp_path)


@pytest.mark.parametrize("name", ["proteína_分子", "input_1.part+2", "a=b,c@d%e:f"])
def test_safe_names(tmp_path, name):
    block = ListingFolderTest(properties=properties(tmp_path), input_folder=make_input(tmp_path, name),
                              output_folder=str(tmp_path / "output_folder"))
    assert block.launch() == 0
    assert (tmp_path / "output_folder" / "listing.txt").read_text().split() == ["file1.txt"]


def test_host_folder_with_sandbox(tmp_path):
    """With sandbox the command has the names of the staged files, not the host folders that hold them."""
    (tmp_path / "my results").mkdir()
    block = ListingFolderTest(properties=properties(tmp_path), input_folder=make_input(tmp_path / "my data (copy)", "input_folder"),
                              output_folder=str(tmp_path / "my results" / "output_folder"))
    assert block.launch() == 0
    assert (tmp_path / "my results" / "output_folder" / "listing.txt").read_text().split() == ["file1.txt"]


@pytest.mark.parametrize("block_class", [ListingFolderTest, StagedPathFolderTest])
def test_without_sandbox(tmp_path, monkeypatch, block_class):
    """Without sandbox the command has the host paths, as given or relative to the current directory:
    a folder that holds the file is checked too."""
    monkeypatch.chdir(tmp_path)
    block = block_class(properties=properties(tmp_path, disable_sandbox=True),
                        input_folder=make_input(tmp_path / "a$(touch pwned)", "input_folder"),
                        output_folder=str(tmp_path / "output_folder"))
    with pytest.raises(ValueError, match=r"The name 'a\$\(touch pwned\)' in the path of input_folder"):
        block.launch()
    assert not pwned(tmp_path)


def test_without_sandbox_safe_names(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    block = StagedPathFolderTest(properties=properties(tmp_path, disable_sandbox=True),
                                 input_folder=make_input(tmp_path / "data", "input_folder"),
                                 output_folder=str(tmp_path / "output_folder"))
    assert block.launch() == 0
    assert (tmp_path / "output_folder" / "listing.txt").read_text().split() == ["file1.txt"]


@pytest.mark.parametrize("container_path", ["docker", "singularity", "pcocc"])
def test_container(tmp_path, monkeypatch, container_path):
    """In a container the command line also runs through the shell of the host: checked before running it."""
    monkeypatch.setattr(fu, "get_singularity_image", lambda container_image, **kwargs: container_image)
    block = ListingFolderTest(properties=properties(tmp_path, container_path=container_path, container_image="image"),
                              input_folder=make_input(tmp_path, "in$(touch pwned)"),
                              output_folder=str(tmp_path / "output_folder"))
    with pytest.raises(ValueError, match="in the path of input_folder"):
        block.launch()
    assert not pwned(tmp_path)


def test_the_error_is_logged(tmp_path):
    block = ListingFolderTest(properties=properties(tmp_path), input_folder=make_input(tmp_path, "in;touch pwned"),
                              output_folder=str(tmp_path / "output_folder"))
    with pytest.raises(ValueError):
        block.launch()
    log = "".join(path.read_text() for path in (tmp_path / "step").glob("*log*.out"))
    assert "The name 'in;touch pwned' in the path of input_folder" in log
