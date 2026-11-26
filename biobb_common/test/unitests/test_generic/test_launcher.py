# type: ignore
"""Tests of launcher(), the launcher function of a block, and of BiobbObject.main(), its command line."""
import inspect
import pickle
import sys
from pathlib import Path
from typing import Optional

import pytest

from biobb_common.generic.biobb_object import BiobbObject, launcher
from biobb_common.generic.folder_test import FolderTest, folder_test

DOCSTRING = '''
    | biobb_common Block
    | Copy a file, see the `Example tool <https://example.org/tool>`_.
    | Block to test the launcher and the command line.

    Args:
        input_path (str): Input file. File type: input. Accepted formats: txt (edam:format_2330).
        output_path (str): Output file. File type: output. Accepted formats: txt (edam:format_2330).
        output_log_path (str) (Optional): Output log. File type: output. Accepted formats: log (edam:format_2330).
        properties (dict - Python dictionary object containing the tool parameters, not input/output files):
            * **exit_code** (*int*) - (0) Exit code of the block.

    Examples:
        block(input_path="in.txt", output_path="out.txt", properties={"exit_code": 0})
    '''


class Block(BiobbObject):
    __doc__ = DOCSTRING

    def __init__(self, input_path: str, output_path: str, output_log_path: Optional[str] = None,
                 properties: Optional[dict] = None, **kwargs) -> None:
        super().__init__(**locals())
        self.extra = kwargs

    def stage_files(self) -> None:
        """No sandbox."""

    def run(self) -> None:
        Path(self.io_dict["out"]["output_path"]).write_text(Path(self.io_dict["in"]["input_path"]).read_text())
        self.return_code = self.exit_code


class FlagsBlock(Block):
    __doc__ = DOCSTRING
    custom_flags = {"output_log_path": "-l"}


block = launcher(Block)


@pytest.fixture
def input_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("in.txt").write_text("content")
    return tmp_path


def run_main(cls, monkeypatch, *args):
    """Run cls.main() with **args** as the command line, return its exit code."""
    monkeypatch.setattr(sys, "argv", ["block", *args])
    with pytest.raises(SystemExit) as exit_info:
        cls.main()
    return exit_info.value.code


class TestLauncher:
    def test_signature_name_and_docstring_of_the_class(self):
        assert str(inspect.signature(block)) == ("(input_path: str, output_path: str, output_log_path: Optional[str] = None, "
                                                 "properties: Optional[dict] = None, **kwargs) -> int")
        assert block.__doc__ == Block.__doc__
        assert block.__annotations__ == {"input_path": str, "output_path": str, "output_log_path": Optional[str],
                                         "properties": Optional[dict], "return": int}
        # Named after the module where it is defined, as the launchers of the blocks
        assert (block.__name__, block.__module__) == ("test_launcher", __name__)
        assert (folder_test.__name__, folder_test.__module__) == ("folder_test", "biobb_common.generic.folder_test")
        assert pickle.loads(pickle.dumps(folder_test)) is folder_test

    def test_returns_the_exit_code(self, input_file):
        assert block(input_path="in.txt", output_path="out.txt") == 0
        assert Path("out.txt").read_text() == "content"
        assert block(input_path="in.txt", output_path="out2.txt", properties={"exit_code": 3}) == 3

    def test_arguments_reach_the_class(self, monkeypatch):
        created = []
        monkeypatch.setattr(Block, "launch", lambda self: created.append(self) or 0)
        block("in.txt", "out.txt", properties={"exit_code": 2}, other="x")
        assert created[0].io_dict["in"]["input_path"] == "in.txt" and created[0].exit_code == 2
        # Extra keyword arguments reach the **kwargs of the class
        assert created[0].extra == {"other": "x"}

    def test_missing_argument(self):
        with pytest.raises(TypeError, match="output_path"):
            block(input_path="in.txt")


class TestMain:
    def test_help_with_the_title_and_description_of_the_docstring(self, monkeypatch, capsys):
        assert run_main(Block, monkeypatch, "-h") == 0
        help_text = capsys.readouterr().out
        assert "Copy a file, see the Example tool.\nBlock to test the launcher and the command line.\n" in help_text
        # -i and -o only when there is one input or one output
        assert "-i INPUT_PATH, --input_path INPUT_PATH" in help_text
        assert "--output_path OUTPUT_PATH" in help_text and "-o OUTPUT_PATH" not in help_text

    def test_custom_flags(self, monkeypatch, capsys):
        run_main(FlagsBlock, monkeypatch, "-h")
        assert "-l OUTPUT_LOG_PATH, --output_log_path OUTPUT_LOG_PATH" in capsys.readouterr().out

    def test_exits_with_the_exit_code(self, input_file, monkeypatch):
        assert run_main(Block, monkeypatch, "-i", "in.txt", "--output_path", "out.txt") == 0
        assert Path("out.txt").read_text() == "content"
        assert run_main(Block, monkeypatch, "-i", "in.txt", "--output_path", "out2.txt", "-c", '{"properties": {"exit_code": 3}}') == 3

    def test_missing_required_argument(self, monkeypatch, capsys):
        assert run_main(Block, monkeypatch, "-i", "in.txt") == 2
        assert "the following arguments are required: --output_path" in capsys.readouterr().err

    def test_folder_test(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        assert run_main(FolderTest, monkeypatch, "-o", "out", "-c", '{"properties": {"n": 2}}') == 0
        assert sorted(path.name for path in (tmp_path / "out").iterdir()) == ["file_1.txt", "file_2.txt"]
