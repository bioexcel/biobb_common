# type: ignore
"""Tests of BiobbObject.__init__: io_dict from the documented arguments and one attribute per documented
property with the default of the docstring; and of migrate_constructors(), which migrates the constructors."""
from pathlib import Path
from typing import Optional

import pytest

from biobb_common import biobb_global_properties
from biobb_common.generic.biobb_object import BiobbObject
from biobb_common.tools.migrate_launch import main, migrate_constructors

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


def block(input_path: str, output_path: str, input_zip_path: Optional[str] = None, properties: Optional[dict] = None, **kwargs) -> int:
    return Block(**dict(locals())).launch()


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


OLD_CONSTRUCTOR = '''from typing import Optional


class Block(BiobbObject):
    """{docstring}"""

    def __init__(self, input_path: str, output_path: str, input_zip_path: Optional[str] = None,
                 properties: Optional[dict] = None, **kwargs) -> None:
        properties = properties or {{}}

        # Call parent class constructor
        super().__init__(properties)
        self.locals_var_dict = locals().copy()

        # Input/Output files
        self.io_dict = {{
            "in": {{"input_path": input_path, "input_zip_path": input_zip_path}},
            "out": {{"output_path": output_path}}
        }}

        # Properties specific for BB
        self.n = properties.get("n", 4)
        self.names = list(properties.get('names', ['a', 'b']))
        self.options = {{k: str(v) for k, v in properties.get("options", dict(x=1)).items()}}
        self.label = properties.get("label")
        self.binary_path = properties.get("binary_path", "tool")
        self.properties = properties

        # Specific
        if input_zip_path:
            self.unzipped = unzip(input_zip_path)
        # Comment of a removed statement
        self.locals_var_dict = locals()

    def run(self) -> None:
        pass
'''

MIGRATED_CONSTRUCTOR = '''from typing import Optional


class Block(BiobbObject):
    """{docstring}"""

    def __init__(self, input_path: str, output_path: str, input_zip_path: Optional[str] = None,
                 properties: Optional[dict] = None, **kwargs) -> None:
        super().__init__(**locals())

        # Properties specific for BB
        self.names = list(self.names)
        self.options = {{k: str(v) for k, v in self.options.items()}}

        # Specific
        if input_zip_path:
            self.unzipped = unzip(input_zip_path)

    def run(self) -> None:
        pass
'''


def test_migrate_constructors():
    source = OLD_CONSTRUCTOR.format(docstring=DOCSTRING)
    migrated = MIGRATED_CONSTRUCTOR.format(docstring=DOCSTRING)
    assert migrate_constructors(source) == (migrated, [])
    # Migrated sources are not changed
    assert migrate_constructors(migrated) == (migrated, [])
    # super(Class, self) and properties=properties
    for call in ("super(Block, self).__init__(properties)", "super().__init__(properties=properties)"):
        assert migrate_constructors(source.replace("super().__init__(properties)", call)) == (migrated, [])
    # A group without files can be missing
    no_inputs = source.replace('"in": {"input_path": input_path, "input_zip_path": input_zip_path},\n', "")
    documented_outputs = DOCSTRING.replace("        input_path (str): Input file. File type: input. Accepted formats: txt (edam:format_2330).\n", "").replace(
        "        input_zip_path (str) (Optional): Input zip file. File type: input. Accepted formats: zip (edam:format_3987).\n", "")
    assert "self.io_dict" not in migrate_constructors(no_inputs.replace(DOCSTRING, documented_outputs))[0]
    # Only boilerplate
    only = source[:source.index("        # Properties specific for BB")].rstrip() + "\n\n    def run(self) -> None:\n        pass\n"
    assert migrate_constructors(only)[0].endswith("**kwargs) -> None:\n        super().__init__(**locals())\n\n    def run(self) -> None:\n        pass\n")


def test_migrate_constructors_keeps_and_reports():
    source = OLD_CONSTRUCTOR.format(docstring=DOCSTRING)
    # Default of the code that is not the one of the docstring: kept
    changed = source.replace('properties.get("n", 4)', 'properties.get("n", 5)')
    migrated, manual = migrate_constructors(changed)
    assert '        self.n = self.properties.get("n", 5)\n' in migrated
    assert len(manual) == 1 and "Block property n: the default of the code (5) is not the one of the docstring (4)" in manual[0]
    # Same value of another type
    assert "not the one of the docstring" in migrate_constructors(source.replace('properties.get("n", 4)', 'properties.get("n", 4.0)'))[1][0]
    # Not documented, and properties of BiobbObject: kept as self.properties.get()
    extra = source.replace("        self.properties = properties\n",
                           "        self.internal = properties.get('internal', 'x')\n        self.keep = properties.get('remove_tmp', True)\n")
    migrated, manual = migrate_constructors(extra)
    assert "        self.internal = self.properties.get('internal', 'x')\n        self.keep = self.properties.get('remove_tmp', True)\n" in migrated
    assert len(manual) == 2 and "internal is not documented" in manual[0] and "remove_tmp, a property of BiobbObject" in manual[1]
    # Other uses of properties
    uses = source.replace("        self.properties = properties\n", "        configure(self, properties)\n")
    assert "        configure(self, self.properties)\n" in migrate_constructors(uses)[0]
    # A property read after the block changed its attribute is not the attribute
    after = source.replace("        self.properties = properties\n", "        self.n = 7\n        self.m = properties.get('n', 4)\n")
    assert "        self.n = 7\n        self.m = self.properties.get('n', 4)\n" in migrate_constructors(after)[0]
    # Also inside an if or a loop that assigns the attribute
    branch = source.replace("        self.properties = properties\n", "        if x:\n            self.n = 7\n            self.m = properties.get('n', 4)\n")
    assert "            self.n = 7\n            self.m = self.properties.get('n', 4)\n" in migrate_constructors(branch)[0]
    # Docstring default that is not a literal
    unquoted = source.replace('("tool")', "(tool)")
    migrated, manual = migrate_constructors(unquoted)
    assert '        self.binary_path = self.properties.get("binary_path", "tool")\n' in migrated
    assert len(manual) == 1 and "binary_path property in the docstring of Block is not a Python literal: (tool)" in manual[0]
    # io_dict that is not the documented arguments: kept
    io_dict = source.replace('"input_zip_path": input_zip_path', '"input_zip_path": input_zip_path, "extra": "x"')
    migrated, manual = migrate_constructors(io_dict)
    assert '"extra": "x"' in migrated and "super().__init__(**locals())" in migrated
    assert len(manual) == 1 and "Block.io_dict is not the documented input and output arguments" in manual[0]


def test_migrate_constructors_that_can_not_be_migrated():
    source = OLD_CONSTRUCTOR.format(docstring=DOCSTRING)
    # Statements before super().__init__()
    before = source.replace("        properties = properties or {}\n", "        properties = properties or {}\n        self.x = 1\n")
    migrated, manual = migrate_constructors(before)
    assert migrated == before and len(manual) == 1
    assert "Block.__init__(): statements before super().__init__(properties): BiobbObject.__init__ must be the first statement" in manual[0]
    # A docstring that BiobbObject can not read: ie: an intermediate class
    base = 'class Base(BiobbObject):\n    """Base class."""\n\n    def __init__(self, properties=None, **kwargs):\n' \
           '        super().__init__(properties)\n        self.binary_path = properties.get("binary_path", "tool")\n'
    migrated, manual = migrate_constructors(base)
    assert migrated == base and len(manual) == 1 and "the docstring of Base has no Args" in manual[0]
    # Other classes and files that can not be parsed
    other = "class Thread:\n    def __init__(self, target):\n        super().__init__()\n        self.target = target\n"
    assert migrate_constructors(other) == (other, [])
    assert migrate_constructors("x = (") == ("x = (", [])


def test_migrate_main_runs_both_passes(tmp_path, capsys):
    source = OLD_CONSTRUCTOR.format(docstring=DOCSTRING).replace("    def run(self) -> None:\n        pass\n", (
        "    @launchlogger\n    def launch(self) -> int:\n        if self.check_restart():\n            return 0\n"
        "        self.stage_files()\n        self.run_biobb()\n        self.copy_to_host()\n        self.remove_tmp_files()\n"
        "        return self.return_code\n"))
    (tmp_path / "block.py").write_text(source)
    assert main([str(tmp_path)]) == 0
    migrated = (tmp_path / "block.py").read_text()
    assert "super().__init__(**locals())" in migrated and "    def run(self) -> None:\n        self.run_biobb()\n" in migrated
    assert "1 files migrated, 0 to review by hand" in capsys.readouterr().out
