# type: ignore
"""Tests of migrate_launcher() and migrate_entry_points() of migrate_launch: the launcher functions become
launcher(ToolName) and the console scripts ToolName.main."""
from biobb_common.tools.migrate_launch import main, migrate_entry_points, migrate_launcher

OLD_MODULE = '''"""Module containing the Tool class and the command line interface."""
from typing import Optional
from biobb_common.generic.biobb_object import BiobbObject


class Tool(BiobbObject):
    """
    | biobb_test Tool
    | Title of the tool.
    | Description of the tool.
    """

    def __init__(self, input_path, output_path, input_extra_path=None, properties=None, **kwargs) -> None:
        super().__init__(**locals())

    def run(self) -> None:
        self.run_biobb()


def tool(input_path: str, output_path: str, input_extra_path: Optional[str] = None,
         properties: Optional[dict] = None, **kwargs) -> int:
    """Create :class:`Tool <tool.Tool>` class and
    execute the :meth:`launch() <tool.Tool.launch>` method."""

    return Tool(**dict(locals())).launch()


tool.__doc__ = Tool.__doc__
main = Tool.get_main(tool, "Title of the tool.")

if __name__ == "__main__":
    main()
'''

MIGRATED_MODULE = '''"""Module containing the Tool class and the command line interface."""
from typing import Optional
from biobb_common.generic.biobb_object import BiobbObject, launcher


class Tool(BiobbObject):
    """
    | biobb_test Tool
    | Title of the tool.
    | Description of the tool.
    """

    def __init__(self, input_path: str, output_path: str, input_extra_path: Optional[str] = None, properties: Optional[dict] = None, **kwargs) -> None:
        super().__init__(**locals())

    def run(self) -> None:
        self.run_biobb()


tool = launcher(Tool)

if __name__ == "__main__":
    Tool.main()
'''

# A subclass of another block, a constructor that requires properties, a launcher before other code and
# a launcher that names each argument
OLD_SUBCLASS = '''from biobb_test.common import ToolBase


class SubTool(ToolBase):
    \"\"\"
    | biobb_test SubTool
    | Title.
    | Description.
    \"\"\"

    def __init__(self, input_path,
                 output_path, properties, **kwargs) -> None:
        super().__init__(**locals())


def sub_tool(input_path: str, output_path: str = None, properties: dict = None, **kwargs) -> int:
    return SubTool(input_path=input_path, output_path=output_path, properties=properties, **kwargs).launch()


sub_tool.__doc__ = SubTool.__doc__
main = SubTool.get_main(sub_tool, "Title.", custom_flags={"output_path": "-x"})


def helper():
    pass


if __name__ == '__main__':
    main()
'''

MIGRATED_SUBCLASS = '''from biobb_test.common import ToolBase
from biobb_common.generic.biobb_object import launcher


class SubTool(ToolBase):
    \"\"\"
    | biobb_test SubTool
    | Title.
    | Description.
    \"\"\"

    def __init__(self, input_path: str,
                 output_path: str, properties: dict | None = None, **kwargs) -> None:
        super().__init__(**locals())


sub_tool = launcher(SubTool)


def helper():
    pass


if __name__ == '__main__':
    SubTool.main()
'''


def test_migrate_launcher():
    migrated, manual = migrate_launcher(OLD_MODULE)
    assert manual == []
    assert migrated == MIGRATED_MODULE
    # Migrated modules do not change
    assert migrate_launcher(migrated) == (migrated, [])


def test_migrate_launcher_of_a_subclass():
    migrated, manual = migrate_launcher(OLD_SUBCLASS)
    # The launcher only had the None default of output_path: the constructor requires it
    assert migrated == MIGRATED_SUBCLASS
    assert manual == ['line 21: add custom_flags = {"output_path": "-x"} to the SubTool class']


def test_migrate_launcher_reports():
    # A launcher of a class without constructor gets the arguments of BiobbObject: not migrated
    source = OLD_MODULE.replace("    def __init__(self, input_path, output_path, input_extra_path=None, properties=None, **kwargs) -> None:\n"
                                "        super().__init__(**locals())\n\n", "")
    migrated, manual = migrate_launcher(source)
    assert "tool = launcher(Tool)" not in migrated
    assert manual[0].startswith("tool(): Tool is not a class of the module with a constructor")
    # An argument of the launcher that the constructor does not have
    migrated, manual = migrate_launcher(OLD_MODULE.replace("input_extra_path=None, properties", "properties"))
    assert manual == ["tool(): argument input_extra_path is not an argument of the constructor, the launcher gets the ones of the class"]
    # Another command line
    migrated, manual = migrate_launcher(OLD_MODULE.replace("    main()\n", "    print(main())\n"))
    assert manual == ['line 31: call Tool.main() instead of main() in if __name__ == "__main__"']
    # Not blocks
    assert migrate_launcher("def f():\n    return 1\n") == ("def f():\n    return 1\n", [])


def test_migrate_entry_points(tmp_path):
    package = tmp_path / "biobb_test" / "tools"
    package.mkdir(parents=True)
    (package / "tool.py").write_text(MIGRATED_MODULE)
    (package / "old_tool.py").write_text(OLD_MODULE)
    (package / "cli.py").write_text("def main():\n    pass\n")
    setup = '''entry_points={"console_scripts": [
            "tool = biobb_test.tools.tool:main",
            'old_tool=biobb_test.tools.old_tool:main',
            "test_cli = biobb_test.tools.cli:main",
            "missing = biobb_test.tools.missing:main",
        ]}
'''
    migrated, manual = migrate_entry_points(setup, tmp_path)
    assert '"tool = biobb_test.tools.tool:Tool.main",' in migrated
    # Modules not migrated yet too
    assert "'old_tool=biobb_test.tools.old_tool:Tool.main'," in migrated
    # Not blocks
    assert '"test_cli = biobb_test.tools.cli:main",' in migrated
    assert manual == [f"biobb_test.tools.missing:main: module not found in {tmp_path}"]


def test_migrate_main_migrates_the_modules_and_setup(tmp_path, capsys):
    package = tmp_path / "biobb_test"
    package.mkdir()
    (package / "tool.py").write_text(OLD_MODULE)
    (tmp_path / "setup.py").write_text('entry_points={"console_scripts": ["tool = biobb_test.tool:main"]}\n')
    assert main([str(tmp_path)]) == 0
    assert (package / "tool.py").read_text() == MIGRATED_MODULE
    assert (tmp_path / "setup.py").read_text() == 'entry_points={"console_scripts": ["tool = biobb_test.tool:Tool.main"]}\n'
    assert "2 files migrated, 0 to review by hand" in capsys.readouterr().out
