# Biobb_common ChangeLog

## What's new in version [5.4.1](https://github.com/bioexcel/biobb_common/releases/tag/v5.4.1)?

* [FIX] Security: file names could run shell commands ([#21](https://github.com/bioexcel/biobb_common/issues/21)). The command of a block runs through a shell, and the names of its files reached it unquoted: a topology zip with a member named `topol$(sh posre.itp).top` ran `posre.itp` in `grompp`, `solvate`, `genion` and `trjcat`, and an input or output file named like `a$(id).gro` did the same in any block that runs a command. Unzipping a topology or trajectory zip now fails if a member name has characters other than letters, digits and `_ . + -`, and a block fails before running its command if the name of one of its files in the command line has characters that the shell interprets. Rename such files using letters, digits and `_ @ % + = : , . -` (accented letters are fine).
* [FIX] Galaxy: the properties that Galaxy passes to `--config`, an escaped JSON, were taken for a file name, so the blocks failed with `FileNotFoundError` since 5.0.0.
* [FIX] The environment variables that a block adds for its tool (ie: `CP2K_DATA_DIR` in biobb_cp2k, `GMXLIB` in biobb_pmx) no longer end up in the `env_vars_dict` property, which workflow steps and the global properties can share.
* [FIX] With `disable_sandbox`, the outputs that a tool writes with another name (ie: `md.part0001.gro` of GROMACS `mdrun -noappend`) are moved to the requested paths.
* [UPDATE] Provenance: namelist parameter files are described after the software of the block ("GOdMD namelist", "AmberTools Sander namelist", or "Fortran namelist" if the block documents none) instead of always "AMBER namelist".
* [UPDATE] The JSON schema names the conda package of xxhash, `python-xxhash`.
* [UPDATE] `file_utils.create_cmd_line()`, `copy_to_container()` and `copy_to_host()` are removed: unused since 5.4.0, where the `BiobbObject` methods do this work.

## What's new in version [5.4.0](https://github.com/bioexcel/biobb_common/releases/tag/v5.4.0)?

This release moves the work that every building block used to repeat into `BiobbObject`: checking the inputs, the restart, copying the files to the sandbox and the outputs back, cleaning up and logging. Each block keeps only what is specific to its tool, so blocks are shorter, they all behave the same way, and a fix in biobb_common now reaches all of them. Workflows that create blocks and call `launch()` or the launcher functions need no changes. Blocks written for earlier versions do.

* [BREAKING] Writing a block is simpler: a docstring that documents the arguments and properties, a constructor that calls `super().__init__(**locals())`, a `run()` method with the logic of the tool, and `tool_name = launcher(ToolName)` at the end of the module. `BiobbObject` builds the attributes from the docstring and does everything around `run()`. The `launchlogger` decorator, `check_init()`, `check_data_params()` (now `prepare()`, for files created before staging), `get_main()` and `locals_var_dict` are gone. The [template block](https://github.com/bioexcel/biobb_template/blob/master/biobb_template/template/template.py) of biobb_template shows the new layout.
* [UPDATE] To migrate a block: rename its `launch()` method to `run()` and remove the `@launchlogger` decorator and the steps that `launch()` now does for it (`check_restart()`, `stage_files()`, `copy_to_host()`, `remove_tmp_files()` and the final `return self.return_code`). Work on the outputs, such as zipping them, goes at the end of `run()`, on the paths given by `sandbox_file()`. In the constructor, call `super().__init__(**locals())` first and remove the `io_dict`, the checks (`check_init()`, `check_properties()`, `check_arguments()`) and the `properties.get()` lines of the documented properties, after making their documented defaults match the code. At the end of the module, replace the launcher function and `get_main()` with `tool_name = launcher(ToolName)` and `ToolName.main()`, and point the console scripts of `setup.py` to `<module>:ToolName.main`.
* [UPDATE] Errors show up in the log of the block: the inputs and properties are checked when the block runs, not when it is created, so a missing input file, a missing output folder or an unknown property is written to the log of the step.
* [UPDATE] The defaults in the documentation of a block are the ones it uses, as the properties are read from it, so the documentation and the code can no longer disagree. Global properties (`biobb_global_properties`) now apply to every property of a block, as documented, and not only to the common ones.
* [UPDATE] When a block fails, its outputs are not copied, and its sandbox and temporary files are kept and listed in the log so you can see what went wrong. When it succeeds, it always cleans up, even if it stops early (some blocks used to leave their sandbox behind).
* [UPDATE] `restart` works the same way in every block and only skips a step whose outputs exist.
* [UPDATE] A block run from the command line exits with its error code, so shell scripts and job schedulers notice the failure. It used to exit with 0 when the tool failed without raising an exception.
* [BREAKING] The command of every block runs inside its sandbox, locally and in containers (where the sandbox is mounted in `container_volume_path`), and `stage_io_dict` gives the staged files by name. Blocks no longer change directory or strip the paths of their files, and files that a tool writes in its working directory end up in the sandbox instead of the folder of the workflow. The `container_working_dir` and `chdir_sandbox` properties are gone: remove them from your configuration files (an unknown property only gives a warning).
* [FEATURE] For the Python code of a block, `sandbox_file()` gives the host path of a staged file and `staged_path()` the path the command uses for a file created in the sandbox, locally and in containers.
* [FEATURE] `run_biobb(cwd=...)` runs the command in a folder inside the sandbox, for tools that resolve their paths from the folder they run in (ie: the configuration of HADDOCK3). `CmdWrapper` takes the directory where the command runs (`cwd`), written in the log.
* [FIX] `create_tmp_dir()` failed on every call.
* [FIX] With `disable_sandbox`, the outputs stay where the command writes them: a file of the current folder with the name of an output was copied over it, and the outputs outside the current folder were logged as missing.
* [UPDATE] Blocks with a list property that can also be given as a string (`"A, B"` or `"A B"`) read it with one shared function, `file_utils.str_to_list()`, instead of a copy in each package, so all of them read these strings the same way.
* [FEATURE] Provenance crates record a quick hash of each file next to its sha256, so `biobb_provenance verify` can check large trajectories without reading them whole (`--strict` compares the sha256 too). New dependency: `xxhash`.
* [FEATURE] Workflow provenance connects steps that are linked through the workflow script itself, such as a zip file built from the outputs of a step or a file edited between two steps. These links are inferred and marked as such.
* [FIX] Singularity/Apptainer images given as a URL or registry reference failed to pull because of the name of the local file. They are now named after the full reference.
* [FEATURE] Singularity/Apptainer images are pulled once into `$BIOBB_SINGULARITY_DIR` (default `~/.biobb/singularity`) and reused by every step and every run, including steps running in parallel, instead of being pulled into the working folder.
* [UPDATE] Python 3.11 to 3.13: Python 3.10 is no longer supported.

## What's new in version [5.3.3](https://github.com/bioexcel/biobb_common/releases/tag/v5.3.3)?

* [FEATURE] Provenance of workflows run on several machines (ie: setup on a laptop, MD on a cluster): one execution environment per machine, `biobb_provenance merge --path-map OLD=NEW` and checksum linking of the steps run elsewhere. Graphs, preview and README color the steps by machine.
* [FEATURE] Provenance reads the md.log of GROMACS mdrun: the GROMACS build (version, precision, SIMD, FFT and GPU libraries, compilers), how it ran (GPU tasks, ranks, threads, domain decomposition, final nstlist) and the seed really used when the mdp says `ld-seed = -1`.
* [FEATURE] The execution environment of the provenance records the CPUs and memory the job could use (SLURM allocation, cgroup limits) next to the ones of the node, ie: "4 of 64 CPUs".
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