# type: ignore
"""Tests of BiobbObject.__init__: io_dict from the documented arguments and one attribute per documented
property with the default of the docstring."""
from pathlib import Path
from typing import Optional

import pytest

from biobb_common import biobb_global_properties
from biobb_common.generic.biobb_object import BiobbObject, launcher

DOCSTRING = '''
    | biobb_common Block
    | Block to test the constructor.

    Args:
        input_path (str): Input file. File type: input. Accepted formats: txt (edam:format_2330).
        input_zip_path (str) (Optional): Input zip file. File type: input. Accepted formats: zip (edam:format_3987).
        output_path (str): Output file. File type: output. Accepted formats: txt (edam:format_2330).
        properties (dict - Python dictionary object containing the tool parameters, not input/output files):
            * **n** (*int*) - (4) Number of things.
            * **names** (*list*) - (["a", "b"]) Names.
            * **options** (*dict*) - ({"x": 1}) Options.
            * **label** (*str*) - (None) Label.
            * **binary_path** (*str*) - ("tool") Path to the tool.
            * **container_shell_path** (*str*) - ("/bin/bash") Not the default of BiobbObject.
            * **remove_tmp** (*bool*) - (True) [WF property] Remove temporal files.

    Examples:
        Block(input_path="in.txt", output_path="out.txt", properties={"n": 2})
    '''


class Block(BiobbObject):
    __doc__ = DOCSTRING

    def __init__(self, input_path: str, output_path: str, input_zip_path: Optional[str] = None,
                 properties: Optional[dict] = None, **kwargs) -> None:
        super().__init__(**locals())
        # Not staged
        self.input_zip_path = self.io_dict["in"].pop("input_zip_path")
        self.double = self.n * 2

    def stage_files(self) -> None:
        """No sandbox."""

    def run(self) -> None:
        Path(self.io_dict["out"]["output_path"]).write_text(Path(self.io_dict["in"]["input_path"]).read_text())


class NoConstructorBlock(BiobbObject):
    __doc__ = DOCSTRING

    def run(self) -> None:
        pass


block = launcher(Block)


@pytest.fixture
def global_properties():
    yield biobb_global_properties
    biobb_global_properties.clear()


class TestBiobbObjectInit:
    def test_io_dict_from_the_documented_arguments(self):
        obj = Block(input_path="in.txt", output_path="out.txt", input_zip_path="in.zip", properties={"n": 2})
        assert obj.io_dict == {"in": {"input_path": "in.txt"}, "out": {"output_path": "out.txt"}}
        assert obj.input_zip_path == "in.zip"
        # The arguments as given, for check_arguments()
        assert obj._init_arguments == {"input_path": "in.txt", "input_zip_path": "in.zip", "output_path": "out.txt"}
        # Optional arguments not given are None
        assert NoConstructorBlock(input_path="in.txt", output_path="out.txt").io_dict == {
            "in": {"input_path": "in.txt", "input_zip_path": None}, "out": {"output_path": "out.txt"}}

    def test_a_block_without_constructor_gets_the_arguments_of_the_launcher(self):
        obj = NoConstructorBlock(input_path="in.txt", output_path="out.txt", properties={"n": 2}, kwargs={})
        assert obj.io_dict["in"]["input_path"] == "in.txt" and obj.n == 2

    def test_missing_required_argument(self):
        with pytest.raises(TypeError, match="output_path"):
            Block(input_path="in.txt")

    def test_properties_with_the_default_of_the_docstring(self):
        obj = Block(input_path="in.txt", output_path="out.txt")
        assert (obj.n, obj.names, obj.options, obj.label, obj.double) == (4, ["a", "b"], {"x": 1}, None, 8)
        # The mutable defaults are not shared
        obj.names.append("c")
        assert Block(input_path="in.txt", output_path="out.txt").names == ["a", "b"]
        given = {"n": 1, "names": ["z"], "label": "x"}
        obj = Block(input_path="in.txt", output_path="out.txt", properties=given)
        assert (obj.n, obj.names, obj.label, obj.double) == (1, ["z"], "x", 2)
        assert obj.properties == given

    def test_binary_path_from_the_docstring(self):
        assert Block(input_path="i", output_path="o").binary_path == "tool"
        assert Block(input_path="i", output_path="o", properties={"binary_path": "/opt/tool"}).binary_path == "/opt/tool"

        class Undocumented(Block):
            __doc__ = DOCSTRING.replace('            * **binary_path** (*str*) - ("tool") Path to the tool.\n', "")
        assert Undocumented(input_path="i", output_path="o").binary_path == ""

    def test_properties_of_biobb_object_keep_their_defaults(self):
        """The docstring of a block can document them with another default: BiobbObject's one is used."""
        obj = Block(input_path="i", output_path="o")
        assert obj.container_shell_path == "/bin/bash -c" and obj.remove_tmp is True
        assert Block(input_path="i", output_path="o", properties={"container_shell_path": "/bin/sh -c"}).container_shell_path == "/bin/sh -c"

    def test_global_properties(self, global_properties):
        global_properties.update({"n": 3, "binary_path": "/global/tool", "label": "global"})
        obj = Block(input_path="i", output_path="o", properties={"label": "local"})
        assert (obj.n, obj.binary_path, obj.label) == (3, "/global/tool", "local")
        assert obj.properties == {"n": 3, "binary_path": "/global/tool", "label": "local"}
        # check_properties() only checks the given properties
        assert obj._init_properties == {"label": "local"}

    def test_env_vars_dict_is_a_copy(self, global_properties):
        """Blocks add variables to env_vars_dict (ie: GMXLIB): the dict of the properties, which other steps
        can share, does not get them."""
        global_properties["env_vars_dict"] = {"A": "1"}
        properties = {"env_vars_dict": {"B": "2"}}
        for obj in Block(input_path="i", output_path="o"), Block(input_path="i", output_path="o", properties=properties):
            obj.env_vars_dict["GMXLIB"] = "/gmxlib"
        assert global_properties["env_vars_dict"] == {"A": "1"} and properties["env_vars_dict"] == {"B": "2"}
        assert Block(input_path="i", output_path="o", properties={"env_vars_dict": None}).env_vars_dict == {}

    def test_docstring_default_that_is_not_a_literal(self):
        class Unquoted(Block):
            __doc__ = DOCSTRING.replace('("tool")', "(tool)")
        with pytest.raises(ValueError, match=r"Unquoted: the default of the binary_path property in the docstring is not a Python literal: \(tool\)"):
            Unquoted(input_path="i", output_path="o")

    def test_launch_checks_the_given_arguments(self, tmp_path):
        """check_arguments() checks the arguments as given, also the ones the block removed from io_dict."""
        (tmp_path / "in.txt").write_text("content")
        properties = {"path": str(tmp_path), "disable_logs": True}
        output = tmp_path / "out.txt"
        assert block(input_path=str(tmp_path / "in.txt"), output_path=str(output), properties=properties) == 0
        assert output.read_text() == "content"
        with pytest.raises(FileNotFoundError, match="input_zip_path"):
            block(input_path=str(tmp_path / "in.txt"), output_path=str(output), input_zip_path=str(tmp_path / "missing.zip"), properties=properties)
