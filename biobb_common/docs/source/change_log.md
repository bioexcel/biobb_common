# Biobb_common ChangeLog

## What's new in the next version (unreleased)?

* [BREAKING] The `launchlogger` decorator is removed. Building blocks implement `run()` instead of a decorated `launch()`, and `BiobbObject.launch()`, which blocks do not override, opens the logs, calls `check_restart()`, `prepare()`, `stage_files()` and `run()`, records the provenance of the execution and closes the logs. Blocks are still executed with `launch()`, so workflows need no changes.
* [BREAKING] `run()` no longer checks the restart nor stages the files: `if self.check_restart(): return 0` and `self.stage_files()` are executed by `BiobbObject.launch()`. A block that still calls `stage_files()` in `run()` stages its files twice. Blocks that do not use the sandbox define an empty `stage_files()`.
* [BREAKING] New `BiobbObject.prepare()` method, called by `launch()` after the restart check and before the files are staged. It replaces the `check_data_params(out_log, err_log)` method of the blocks (now `prepare()`, without arguments), and it is where a block creates the files that are staged with its inputs, ie: a stdin file. It does nothing by default.
* [BREAKING] `run()` no longer copies the outputs nor removes the temporary files: after `run()`, `BiobbObject.launch()` calls `copy_to_host()`, `remove_tmp_files()` and `check_arguments(output_files_created=True, raise_exception=False)`, also after an early `return` (which before left the sandbox). The blocks add their temporary files to `self.tmp_files`. Blocks that work on their outputs (ie: zip the topology, fix an output) do it in the sandbox at the end of `run()`, so the result is copied to the host.
* [FEATURE] New `BiobbObject.sandbox_file(file_ref)`: it goes from an argument name (ie: `"output_x"`) to the host path of the staged file, for the Python code of `run()`. The paths of `stage_io_dict` are the ones of the command: inside the container (`/data/<name>`), or file names with `chdir_sandbox`. It is the path of `io_dict` if the sandbox is disabled or the block does not stage its files.
* [FEATURE] New `BiobbObject.staged_path(host_path)`, the inverse of `sandbox_file()`: it goes from a host path inside the sandbox to the path the command uses (inside the container, or relative to the sandbox with `chdir_sandbox`), ie: for an instructions file written with `create_tmp_file()`.
* [UPDATE] `create_tmp_file()` and `create_tmp_dir()` work before the staging (ie: in `prepare()`) and in blocks without sandbox: the file or folder is created in `sandbox_path` (the cwd by default) and removed by `remove_tmp_files()`.
* [FIX] `create_tmp_dir()` passed the logger as the number of attempts of `create_unique_dir()` and always failed. New `log` argument: `create_tmp_dir(log=True)` writes the creation of the folder in the out_log.
* [BREAKING] `run()` returns nothing and `BiobbObject.launch()` returns `self.return_code`: a block sets it for an exit code other than 0 (`run_biobb()` sets the one of the command).
* [UPDATE] When the block raises an exception, the outputs are not copied and the sandbox and the temporary files are kept for debugging, as before: `launch()` lists them in the log.
* [UPDATE] Migrate a package to these changes with `python -m biobb_common.tools.migrate_launch <package_dir>` (`--dry-run` to list the files): it removes the decorator and its import, renames the method, removes the three calls from the beginning of `run()` and the end of `run()` (`copy_to_host()`, `remove_tmp_files()`, the check of the outputs and `return self.return_code`), turns the early returns of the exit code into `return` and renames `check_data_params()`. What it can not migrate is reported, ie: statements after `copy_to_host()`, which work on the files of the sandbox before the copy.
* [UPDATE] The `restart` property is checked for every block, and it never skips a block without output files.
* [BREAKING] The properties and the arguments of a block are checked when it is launched and not when it is created: `BiobbObject.launch()` calls `check_properties()` and `check_arguments()` with the logs open, so a missing input file is written in the log of the block. The constructors of the blocks no longer call `check_init(properties)`, or `check_properties(properties)` and `check_arguments()` (`migrate_launch` removes the calls).
* [BREAKING] `BiobbObject.check_init()` is removed, and `check_properties()` has no `properties` argument: it checks the properties the block was created with.
* [BREAKING] `BiobbObject.__init__` builds the attributes of a block from its docstring: the `io_dict` with the documented input and output arguments, and one attribute per documented property with its given value or the default of the docstring. The default is read as a Python literal (`("gmx")`, `(None)`, `([1, 2])`): one that is not (ie: `(gmx)`) raises a `ValueError` when the block is created. The constructors of the blocks keep their signature, call `super().__init__(**locals())` as their first statement and keep only what is specific to the block: `properties = properties or {}`, `self.locals_var_dict = locals().copy()`, the `io_dict` literal, one `self.x = properties.get("x", default)` per property and `self.properties = properties` are gone. A block that keeps an argument out of the `io_dict` (ie: a zip file it unzips) removes it after `super().__init__()`.
* [UPDATE] The properties of `BiobbObject` (container, sandbox, logs, restart...) keep the defaults of `BiobbObject`, whatever the docstring of the block says. `binary_path` takes the default documented by each block.
* [BREAKING] `locals_var_dict` is removed: `check_arguments()` checks the arguments as they were given, kept in `_init_arguments`, also the ones the block removed from the `io_dict`.
* [UPDATE] `self.properties` is set by `BiobbObject`: the given properties with the global properties.
* [FIX] The global properties (`biobb_global_properties`) reach the properties of the blocks, not only the ones of `BiobbObject`, as the documentation says (ie: `binary_path` of the GROMACS blocks).
* [UPDATE] `migrate_launch` also migrates the constructors: it calls `super().__init__(**locals())` first and removes the boilerplate and the properties read with the documented default. It reports and keeps the properties whose default in the code is not the one of the docstring (make them equal: the docstring default is the one used), the undocumented properties (kept as `self.properties.get()`), the docstring defaults that are not Python literals and an `io_dict` that is not the documented arguments.
* [BREAKING] `BiobbObject.get_main(launcher, description, custom_flags)` is replaced by the `BiobbObject.main()` class method: the command line of a block is `ToolName.main()`, its description is the title and description lines of the docstring and the short flags of the arguments are the `custom_flags` class attribute (ie: `{"output_trj_path": "-t"}`). Console scripts are `<module>:ToolName.main`; the `main` function of the block modules is gone.
* [UPDATE] The command line exits with the exit code of the block: before it always exited with 0 when the block failed without raising an exception.
* [FEATURE] New `launcher(ToolName)` function, the end of every block module: `tool_name = launcher(ToolName)` is the launcher function, with the signature and the docstring of the class, that creates the block and returns the exit code of `launch()`. The `def tool_name(...)` functions, `tool_name.__doc__ = ToolName.__doc__` and `main = ToolName.get_main(...)` are gone. Extra keyword arguments now reach the `**kwargs` of the constructor (`**dict(locals())` passed them as one `kwargs` key).
* [UPDATE] `migrate_launch` also migrates the end of the modules and the console scripts of `setup.py`: the launcher function becomes `launcher(ToolName)` (its annotations, and the `None` default of `properties`, move to the constructor when it lacks them), the `__doc__` and `get_main()` lines are removed and `if __name__ == "__main__":` calls `ToolName.main()`. It reports `custom_flags`.
* [FEATURE] `check_arguments()` raises a `FileNotFoundError` if the directory of an output file does not exist.
* [UPDATE] The input and output paths need no check in the blocks: `check_arguments()` checks that the input files and the directories of the output files exist and warns about the extensions that are not in the documentation of the block.
* [FEATURE] New `BiobbObject.open_logs()` context manager for the methods that need the logs outside `run()` (ie: called by `__init__`), and `BiobbObject.restart_skips()` method.
* [FEATURE] Provenance records a `quickhash` of the input and output files next to their `sha256` (with `provenance_checksum`): a sampled XXH64 (three 32 MiB samples, files under 96 MiB hashed whole) that checks a file is the recorded one without reading it whole (an identity check, the sha256 stays the integrity digest). New `biobb_provenance verify` command to check the files of a crate (`--strict` also compares the sha256).
* [UPDATE] New dependency: `xxhash`.
* [FEATURE] Workflow provenance links the steps through the operations of the workflow script (or notebook) with inferred steps, marked as such: the extraction and creation of zip files (from the content of their members) and the changes of a file between the step that writes it and the step that reads it (from its sha256 or size).
* [FIX] Singularity/Apptainer: a `container_image` given as a URL or registry reference (ie: `https://depot.galaxyproject.org/singularity/biobb_godmd:5.3.1--pyhdfd78af_0`) is pulled to a file named after the full reference (`biobb_godmd_5.3.1--pyhdfd78af_0.sif`). The previous name dropped part of the version and kept the `:` (`biobb_godmd:5.3.sif`): the pull failed and two versions of the same image could share the file.
* [FEATURE] Pulled Singularity/Apptainer images are kept in `$BIOBB_SINGULARITY_DIR` (default `~/.biobb/singularity`) and reused by every step and every later execution instead of being pulled into the current folder. Pulls are atomic, so parallel steps can request the same image.

## What's new in version [5.3.3](https://github.com/bioexcel/biobb_common/releases/tag/v5.3.3)?

* [FEATURE] Provenance of workflows run on several machines (ie: setup on a laptop, MD on a cluster): one execution environment per machine, `biobb_provenance merge --path-map OLD=NEW` and checksum linking of the steps run elsewhere. Graphs, preview and README color the steps by machine.
* [FEATURE] New `provenance_user_host` property (default `True`): record the hostname, the username and the SLURM node list in the execution environment. Disable it or review the crate before publishing it.
* [FEATURE] Provenance records the parameters of GROMACS mdp and AMBER namelist files (input files, or the ones generated by the block, ie: `grompp.mdp`).
* [FEATURE] Steps skipped by the `restart` property without a previous crate are recorded without start time (end time = last modification of the outputs), so the provenance of a workflow re-run only to record it does not claim the simulations ran instantly.
* [FIX] Provenance records the documented file arguments that blocks keep outside `io_dict` (ie: the topology zip of `grompp`, `genion` and `solvate`).
* [FIX] `workflow_provenance` no longer fails when the workflow script is read from stdin (`python - < workflow.py`).
* [UPDATE] Provenance documentation: GROMACS MD setup workflow example.

## What's new in version [5.3.2](https://github.com/bioexcel/biobb_common/releases/tag/v5.3.2)?

* [FEATURE] Block and workflow [provenance](https://biobb-common.readthedocs.io/en/latest/provenance.html) as RO-Crates: `provenance` and `provenance_path` properties, `workflow_provenance` context manager and `biobb_provenance` command line tool to merge, draw and validate the crates.
* [UPDATE] New dependency: `rocrate`. Optional: `graphviz` (`pip install biobb_common[graph]` or `conda install python-graphviz`) to draw the provenance graphs as images.
* [FEATURE] New `raise_error` property: raise a `subprocess.CalledProcessError` if the command exits with a non-zero code instead of only setting `return_code`.
* [FIX] `launchlogger` closes the step log files also when the block raises an exception.
* [FEATURE] The `equal` test fixture compares CSV and TSV files.
* [FEATURE] New `raises` test fixture to assert that a block raises an exception.
* [FEATURE] `ConfReader` checks the configuration file structure and reports invalid first-level keys.
* [UPDATE] Improved log messages.

## What's new in version [5.3.1](https://github.com/bioexcel/biobb_common/releases/tag/v5.3.1)?

* [FEATURE] Update to apptainer execution.

## What's new in version [5.2.2](https://github.com/bioexcel/biobb_common/releases/tag/v5.2.2)?

* [FEATURE] Minor bug fixes.

## What's new in version [5.2.1](https://github.com/bioexcel/biobb_common/releases/tag/v5.2.1)?

* [FEATURE] Minor bug fixes.

## What's new in version [5.2.0](https://github.com/bioexcel/biobb_common/releases/tag/v5.2.0)?

* [UPDATE] Update to Python 3.10
* [FEATURE] Add methods `create_tmp_dir`
* [UPDATE] Logs only create a file if there is something to write.
* [FEATURE] Add custom flags argument to `get_main`.


## What's new in version [5.1.1](https://github.com/bioexcel/biobb_common/releases/tag/v5.1.1)?
* [FEATURE] Add [global properties](https://biobb-common.readthedocs.io/en/latest/global_properties.html) shared by all the blocks.
* [FEATURE] Automatic block argument parser from docstring.
* [FEATURE] Automatic short flags -i/-o for blocks with only one input/output argument.
* [FEATURE] Folder as inputs and outputs.
* [FEATURE] Add new test fixture to check if a folder is not empty.
* [FEATURE] Enable deleting temporal files while sandbox is disabled. Use BiobbObject.create_tmp_file to safely create temporary files.
* [FEATURE] Add can_write_file_log property to toggle logging of file writes.

## What's new in version [5.1.0](https://github.com/bioexcel/biobb_common/releases/tag/v5.1.0)?

* [FEATURE] Add '#' to the list of lines considered as comments for xvg comparasion.
* [FEATURE] Improve not_empty fixture to consider zips without files as empty.

## What's new in version [5.0.1](https://github.com/bioexcel/biobb_common/releases/tag/v5.0.1)?

* [FEATURE] Add '#' to the list of lines considered as comments for xvg comparasion.
* [FEATURE] Improve not_empty fixture to consider zips without files as empty.

## What's new in version [5.0.0](https://github.com/bioexcel/biobb_common/releases/tag/v5.0.0)?

### Changes
* [UPDATE] Update to Python 3.9
* [FEATURE] Adding disable_logs property
* [FEATURE] Adding log_path property
* [FEATURE] Adding ConfReader Global Properties
* [CI/CD] Adding new TestFixtures
* [FEATURE] Adding timeout to CommandWrapper
* [FEATURE] Refactor ConfigReader


## What's new in version [4.2.0](https://github.com/bioexcel/biobb_common/releases/tag/v4.2.0)?

### Changes

* [FIX] Typing annotation Errors
* [FEATURE] Adding typing annotations
* [FIX] Fixing Read the Docs
* [FEATURE] Disabled closing inactive issues
* [FIX] Fixed JSON schema
* [FIX] Modify python version in .readthedocs.yaml