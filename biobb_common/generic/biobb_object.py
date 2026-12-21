"""Module containing the BiobbObject generic parent class."""
import ast
import difflib
import importlib
import inspect
import logging
import os
import re
import shutil
import subprocess
import sys
import warnings
import argparse
from logging import Logger
from pathlib import Path, PurePosixPath
from pydoc import locate
from sys import platform
from contextlib import contextmanager
from typing import Any, Callable, ClassVar, Iterator, Optional, ParamSpec, Union, final
from biobb_common.configuration import settings
from biobb_common.command_wrapper import cmd_wrapper
from biobb_common.tools import file_utils as fu
from biobb_common import biobb_global_properties
from biobb_common.provenance import parameters, tracker


class BiobbObject:
    """
    | biobb_common BiobbObject
    | Generic parent class for the rest of the Biobb clases.
    | The BiobbOject class contains all the properties and methods that are common to all the biobb blocks.

    Args:
        properties (dict - Python dictionary object containing the tool parameters, not input/output files):

            * **io_dict** (*dict*) - ({}) Input/Output files dictionary, built from the documented arguments, NOT read from the dictionary.
            * **container_path** (*str*) - (None)  Path to the binary executable of your container.
            * **container_image** (*str*) - (None) Container Image identifier. For Singularity/Apptainer, a local image file or a URL/registry reference; references are pulled once to $BIOBB_SINGULARITY_DIR (default ~/.biobb/singularity) and reused.
            * **container_volume_path** (*str*) - ("/data") Path to an internal directory in the container: the sandbox is mounted there and the command runs in it.
            * **container_user_id** (*str*) - (None) User number id to be mapped inside the container.
            * **container_shell_path** (*str*) - ("/bin/bash -c") Path to the binary executable of the container shell.
            * **container_generic_command** (*str*) - ("run") Which command typically run or exec will be used to execute your image.
            * **stage_io_dict** (*dict*) - ({}) Stage Input/Output files dictionary.
            * **sandbox_path** (*str*) - ("./") [WF property] Parent path to the sandbox directory.
            * **disable_sandbox** (*bool*) - (False) Disable the use of temporal unique directories aka sandbox. Only for local execution.
            * **global_properties_list** (*list*) - ([]) list of global properties.
            * **binary_path** (*str*) - ('') Path to the binary executable.
            * **disable_logs** (*bool*) - (False) Disable the logs.
            * **global_log** (*Logger object*) - (None) Log from the main workflow.
            * **out_log** (*Logger object*) - (None) Log from the step.
            * **err_log** (*Logger object*) - (None) Error log from the step.
            * **out_log_path** (*str*) - (None) Path to the log file.
            * **err_log_path** (*str*) - (None) Path to the error log file.
            * **can_write_console_log** (*bool*) - (True) Can write console log.
            * **can_write_file_log** (*bool*) - (True) Can write file log.
            * **prefix** (*str*) - (None) Prefix if provided.
            * **step** (*str*) - (None) Name of the step.
            * **path** (*str*) - ('') Absolute path to the step working dir.
            * **remove_tmp** (*bool*) - (True) [WF property] Remove temporal files.
            * **restart** (*bool*) - (False) [WF property] Do not execute if output files exist.
            * **cmd** (*list*) - ([]) Command line list, NOT read from the dictionary.
            * **return_code** (*int*) - (0) Return code of the command execution, NOT read from the dictionary.
            * **raise_error** (*bool*) - (False) Raise an exception if the command execution fails.
            * **timeout** (*int*) - (None) Timeout for the execution of the command.
            * **tmp_files** (*list*) - ([]) list of temporal files, NOT read from the dictionary.
            * **env_vars_dict** (*dict*) - ({}) Environment Variables dictionary.
            * **shell_path** (*str*) - ("/bin/bash") Path to the binary executable of the shell.
            * **dev** (*str*) - (None) Development options.
            * **check_extensions** (*bool*) - (True) Check extensions of the input/output files.
            * **check_var_typing** (*bool*) - (True) Check typing of the input/output files.
            * **properties** (*dict*) - ({}) The properties of the block with the global properties, NOT read from the dictionary.
            * **doc_arguments_dict** (*dict*) - ({}) Documentation arguments dictionary.
            * **doc_properties_dict** (*dict*) - ({}) Documentation properties dictionary.
            * **provenance** (*bool*) - (False) [WF property] Write an RO-Crate with the provenance of the execution.
            * **provenance_author** (*dict*) - (None) [WF property] Author of the provenance RO-Crate: {"name": str, "orcid": str, "affiliation": str, "affiliation_url": str}, only name is required.
            * **provenance_checksum** (*bool*) - (True) [WF property] Add the sha256 checksum of the input and output files to the provenance RO-Crate.
            * **provenance_license** (*str*) - (None) [WF property] License of the workflow script in the workflow provenance RO-Crate: SPDX id (ie: "MIT") or URL.
            * **provenance_path** (*str*) - (None) [WF property] Directory of the provenance RO-Crates, by default <path>/provenance (<workflow path>/provenance inside workflow_provenance).
            * **provenance_user_host** (*bool*) - (True) [WF property] Record the hostname and the username in the execution environment of the provenance RO-Crate.


    """

    # Short command line flags of the arguments, ie: {"output_trj_path": "-t"}. By default -i and -o for a block with
    # one input or one output argument
    custom_flags: ClassVar[dict[str, str]] = {}

    def __init__(self, /, properties: Optional[dict] = None, **kwargs) -> None:
        """Go from the arguments and the properties of a block to its attributes: ``io_dict`` with the
        documented arguments and one attribute per documented property (default from the docstring).
        Blocks call ``super().__init__(**locals())`` as the first statement of their constructor."""
        # Properties of the block as they were given, checked by check_properties when the block is launched
        self._init_properties: dict = dict(properties or {})
        # Merge global properties, priorizating local ones
        properties = biobb_global_properties.dict() | self._init_properties
        self.properties: dict = properties
        self.doc_arguments_dict, self.doc_properties_dict = fu.get_doc_dicts(self.__doc__)

        # Input/Output files: the documented arguments, as they were given, checked by check_arguments when the block is launched
        self._init_arguments: dict = {argument: kwargs.get(argument) for argument in self.doc_arguments_dict}
        self.io_dict: dict[str, dict[str, str]] = {"in": {}, "out": {}}
        for argument, value in self._init_arguments.items():
            input_output = self.doc_arguments_dict[argument].get("input_output", "").lower().strip()
            # Neither input nor output: check_arguments reports it
            if input_output.startswith("in"):
                self.io_dict["in"][argument] = value
            elif input_output.startswith("out"):
                self.io_dict["out"][argument] = value

        # container Specific
        self.container_path: Optional[str] = properties.get("container_path")
        self.container_image: str = properties.get("container_image", '')
        self.container_volume_path: str = properties.get("container_volume_path", "/data")
        self.container_user_id: Optional[str] = properties.get("container_user_id")
        self.container_shell_path: str = properties.get("container_shell_path", "/bin/bash -c")
        self.container_generic_command: str = properties.get("container_generic_command", "run")

        # stage
        self.stage_io_dict: dict[str, dict[str, str]] = {"in": {}, "out": {}}
        self.sandbox_path: Union[str, Path] = properties.get("sandbox_path", Path().cwd())
        self.disable_sandbox: bool = properties.get("disable_sandbox", False)

        # Properties common in all BB
        self.global_properties_list: list[str] = properties.get("global_properties_list", [])
        # The binary of each block, documented in its docstring
        self.binary_path: str = properties.get("binary_path", self._doc_default("binary_path") if "binary_path" in self.doc_properties_dict else '')
        self.disable_logs: bool = properties.get("disable_logs", False)
        self.global_log: Optional[Logger] = properties.get("global_log", None)
        self.out_log: Optional[Logger] = None
        self.err_log: Optional[Logger] = None
        self.out_log_path: Optional[Union[Path, str]] = properties.get("out_log_path", None)
        self.err_log_path: Optional[Union[Path, str]] = properties.get("err_log_path", None)
        self.can_write_console_log: bool = properties.get("can_write_console_log", True)
        self.can_write_file_log: bool = properties.get("can_write_file_log", True)
        self.prefix: Optional[str] = properties.get("prefix", None)
        self.step: Optional[str] = properties.get("step", None)
        self.path: str = properties.get("path", "")
        self.remove_tmp: bool = properties.get("remove_tmp", True)
        self.restart: bool = properties.get("restart", False)
        self.raise_error: bool = properties.get("raise_error", False)
        self.cmd: list[str] = []
        self.return_code: int = 0
        self.timeout: Optional[int] = properties.get("timeout", None)
        self.tmp_files: list[Union[str, Path]] = []
        # A copy: blocks add variables to it (ie: GMXLIB) and the dict of the properties can be shared with other steps
        self.env_vars_dict: dict = dict(properties.get("env_vars_dict") or {})
        self.shell_path: Union[str, Path] = properties.get("shell_path", os.getenv("SHELL", "/bin/bash"))
        self.dev: Optional[str] = properties.get("dev", None)
        self.check_extensions: bool = properties.get("check_extensions", True)
        self.check_var_typing: bool = properties.get("check_var_typing", True)
        self.provenance: bool = properties.get("provenance", False)
        self.provenance_author: Optional[dict] = properties.get("provenance_author", None)
        self.provenance_checksum: bool = properties.get("provenance_checksum", True)
        self.provenance_license: Optional[str] = properties.get("provenance_license", None)
        self.provenance_path: Optional[str] = properties.get("provenance_path", None)
        self.provenance_user_host: bool = properties.get("provenance_user_host", True)

        # Properties of the block: one attribute per documented property with the default of the docstring.
        # The properties of BiobbObject, set above, keep their defaults (the docstrings of the blocks may differ)
        for name in self.doc_properties_dict:
            if name not in self.__dict__:
                setattr(self, name, properties.get(name, self._doc_default(name)))

        try:
            self.version = importlib.import_module(
                self.__module__.split(".")[0]
            ).__version__
        except Exception:
            self.version = None

    def _doc_default(self, name: str) -> Any:
        """Go from a documented property to its default value: the docstring text between the
        parentheses as a Python literal (ie: ``("gmx")``, ``(None)``, ``([1, 2])``)."""
        text = self.doc_properties_dict[name].get("default_value") or ""
        try:
            return ast.literal_eval(text.strip())
        except (ValueError, SyntaxError):
            raise ValueError(f"{type(self).__name__}: the default of the {name} property in the docstring is not a "
                             f"Python literal: ({text}). Quote the strings, ie: (\"{text}\")") from None

    @contextmanager
    def open_logs(self) -> Iterator[None]:
        """Create the step directory and the out_log and err_log (no logs with the disable_logs
        property) and close the logs on exit, also on errors. Nested contexts reuse the open logs.
        Used by :meth:`launch`, and by any other method that needs the logs outside :meth:`run`::

            with self.open_logs():
                fu.log("Message", self.out_log, self.global_log)
        """
        if self.out_log is not None and self.out_log.handlers:
            # Nested context: the logs are open, reuse them and let the outer context close them
            yield
            return
        fu.create_dir(fu.create_name(path=self.path))
        if self.disable_logs:
            yield
            return
        self.out_log, self.err_log = fu.get_logs(
            path=self.path,
            prefix=self.prefix,
            step=self.step,
            can_write_console=self.can_write_console_log,
            can_write_file=self.can_write_file_log,
            out_log_path=self.out_log_path,
            err_log_path=self.err_log_path
        )
        try:
            yield
        finally:
            # Close and remove the handlers of the out_log and err_log
            for log in filter(None, [self.out_log, self.err_log]):
                # Copy [:] of the handler list to modify it while iterating
                for handler in log.handlers[:]:
                    handler.close()
                    log.removeHandler(handler)

    def check_arguments(
            self,
            output_files_created: bool = False,
            raise_exception: bool = True
    ):
        for argument, argument_dict in self.doc_arguments_dict.items():
            fu.check_argument(
                path=Path(self._init_arguments[argument])
                if self._init_arguments.get(argument)
                else None,
                argument=argument,
                optional=argument_dict.get("optional", False),
                module_name=self.__module__,
                input_output=argument_dict.get(
                    "input_output", "").lower().strip(),
                output_files_created=output_files_created,
                type=argument_dict.get("type", None),
                extension_list=list(argument_dict.get("formats")),
                check_extensions=self.check_extensions,
                raise_exception=raise_exception,
                out_log=self.out_log,
            )
        if output_files_created:
            fu.log("", self.out_log, self.global_log)

    def check_properties(self, check_var_typing: bool = False):
        """Warn about the properties the block was created with that it does not have.
        Called by :meth:`launch`."""
        properties = self._init_properties
        reserved_properties = {"system", "working_dir_path", "tool"}.union(self.global_properties_list)
        error_properties = set([prop for prop in properties.keys() if prop not in self.__dict__.keys()])

        # Check types
        if check_var_typing and self.doc_properties_dict:
            for prop, value in properties.items():
                if self.doc_properties_dict.get(prop):
                    property_type = self.doc_properties_dict[prop].get("type")
                    classinfo: object = locate(property_type).__class__
                    if classinfo == type:
                        classinfo = locate(property_type)
                    if not isinstance(value, classinfo):  # type: ignore
                        warnings.warn(
                            f"Warning: {prop} property type not recognized. Got {type(value)} Expected {locate(property_type)}"
                        )

        error_properties = set(
            [prop for prop in properties.keys() if prop not in self.__dict__.keys()]
        )
        error_properties -= reserved_properties
        for error_property in error_properties:
            close_property = difflib.get_close_matches(
                error_property, self.__dict__.keys(), n=1, cutoff=0.01
            )
            close_property = close_property[0] if close_property else ""  # type: ignore
            warnings.warn(
                "Warning: %s is not a recognized property. The most similar property is: %s"
                % (error_property, close_property)
            )

    def prepare(self) -> None:
        """Prepare the execution of the block: check the values of its properties, or anything else
        that :meth:`check_properties` and :meth:`check_arguments` do not check, and create the
        files that have to be staged with its inputs, adding them to the io_dict (ie: a stdin file).
        Called by :meth:`launch` after the restart check and before :meth:`stage_files`. By default
        it does nothing: blocks override it when needed."""

    def restart_skips(self) -> bool:
        """Return True if the execution is skipped by the restart property: the block has output
        files and all of them exist. Used by :meth:`check_restart` and by the provenance
        (:func:`provenance.tracker.track`), which asks before the execution writes the outputs."""
        outputs = [path for path in self.io_dict.get("out", {}).values() if path]
        return bool(self.restart and outputs and fu.check_complete_files(outputs))  # type: ignore

    def check_restart(self) -> bool:
        """Log the version of the module and return True if the execution is skipped by the
        restart property, see :meth:`restart_skips`. Called by :meth:`launch`."""
        if self.version:
            fu.log(
                f"Module: {self.__module__} Version: {self.version}",
                self.out_log, self.global_log
            )

        if self.restart_skips():
            fu.log("Restart is enabled, this step: %s will the skipped" % self.step, self.out_log, self.global_log)
            return True
        return False

    def stage_files(self):
        """Stage the input/output files in a temporal unique directory aka sandbox. Called by
        :meth:`launch` after :meth:`prepare` and before :meth:`run`. Blocks that do not use the
        sandbox override it with an empty method.
        ``stage_io_dict`` gets the file names relative to the sandbox, where the command runs (in a
        container, in ``container_volume_path``), and ``unique_dir``, the absolute host path of the
        sandbox. Without sandbox (disable_sandbox): the paths of ``io_dict`` and the absolute cwd."""
        if self.disable_sandbox:
            # A copy of the inner dicts too: blocks change the staged paths (ie: gromacs -noappend renaming)
            self.stage_io_dict = {io: dict(self.io_dict.get(io, {})) for io in ["in", "out"]}
            # If we are not using a sandbox, we use the current working directory as the unique directory
            self.stage_io_dict["unique_dir"] = os.getcwd()
            return
        # Create a unique directory for the sandbox
        unique_dir = str(Path(fu.create_unique_dir(path=str(self.sandbox_path), prefix="sandbox_", out_log=self.out_log)).resolve())
        self.stage_io_dict = {"in": {}, "out": {}, "unique_dir": unique_dir}

        # Only remove unique_dir if using sandbox
        self.tmp_files.append(unique_dir)

        for io in ["in", "out"]:
            for file_ref, file_path in self.io_dict.get(io, {}).items():
                if not file_path:
                    # Skip optional files not set
                    continue
                file_path = Path(file_path)
                if io == "in" and file_path.exists():
                    fu.log(f"Copy to stage: {file_path} --> {unique_dir.split('/')[-1]}", self.out_log)
                    doc = self.doc_arguments_dict.get(file_ref)
                    if doc and doc['type'] == 'dir' and file_path.suffix != '.zip':
                        shutil.copytree(file_path, os.path.join(unique_dir, file_path.name))
                    else:
                        shutil.copy2(file_path, unique_dir)
                # The command runs in the sandbox (the container volume in containers): the files by name.
                # Also the inputs that do not exist, ie: spc216.gro of GMXLIB in gmx_solvate
                self.stage_io_dict[io][file_ref] = file_path.name

    def run(self) -> None:
        """Execute the tool wrapped by the building block. Implemented by every block and called by
        :meth:`launch` with the logs open and the files staged. It returns nothing: an exit code
        other than 0 is set in ``self.return_code`` (:meth:`run_biobb` sets it to the exit code of
        the command), which :meth:`launch` returns. :meth:`launch` also copies the outputs to the
        host, removes the temporary files and checks the outputs after it, also after an early
        ``return``: the work on the outputs (ie: zip a topology, fix an output) is done in the
        sandbox, on the paths given by :meth:`sandbox_file`."""
        raise NotImplementedError(f"{type(self).__name__} must implement run()")

    @final
    def launch(self) -> int:
        """Execute the building block. Blocks implement :meth:`run` and do not override this method.
        With the logs open (:meth:`open_logs`) and inside :func:`provenance.tracker.track`, which
        writes the RO-Crate of the execution if the provenance is enabled (provenance property or
        workflow_provenance):

        1. :meth:`check_properties` warns about the properties that the block does not have.
        2. :meth:`check_arguments`: the input files and the directories of the output files must
           exist, a FileNotFoundError is raised otherwise. The extensions that are not in the
           documentation of the block give a warning.
        3. :meth:`check_restart`: with the restart property, the block is not executed if its
           output files exist and 0 is returned.
        4. :meth:`prepare` checks the values of the properties and creates the files that the
           block stages with its inputs.
        5. :meth:`stage_files` copies the input files to the sandbox.
        6. :meth:`run` executes the tool wrapped by the block.
        7. :meth:`copy_to_host` copies the output files from the sandbox to the host (nothing to
           copy with disable_sandbox).
        8. :meth:`remove_tmp_files` removes the sandbox and the temporary files.
        9. :meth:`check_arguments` warns about the output files that do not exist.

        If one of the steps 4 to 7 raises an exception, the outputs are not copied and the
        temporary files are kept for debugging: they are listed in the log and the exception is
        raised again. The logs are closed at the end, also if any of the steps raises an exception.

        Returns:
            int: ``self.return_code``, the exit code of the block. 0 if the execution is skipped by
            the restart property.
        """
        with self.open_logs(), tracker.track(self) as execution:
            self.check_properties()
            self.check_arguments()
            if not self.check_restart():
                try:
                    self.prepare()
                    self.stage_files()
                    self.run()
                    self.copy_to_host()
                except BaseException:
                    kept = [str(path) for path in self.tmp_files if path and Path(path).exists()]
                    if kept:
                        fu.log(f"Temporary files kept after the error: {', '.join(kept)}", self.out_log, self.global_log)
                    raise
                self.remove_tmp_files()
                self.check_arguments(output_files_created=True, raise_exception=False)
                # The provenance records the exit code of the block
                execution.return_value = self.return_code
            return execution.return_value

    def create_cmd_line(self, cwd: Optional[Union[str, Path]] = None) -> None:
        """ The method modifies the `self.cmd` attribute in-place to contain the final
        command line that will be executed based on the container type. In a container the
        command runs in container_volume_path (the sandbox), or in its subfolder **cwd**. """
        # Not documented and not listed option, only for devs
        if self.dev:
            fu.log(f"Adding development options: {self.dev}",
                   self.out_log, self.global_log)
            self.cmd += self.dev.split()

        # Containers
        host_volume: str = str(self.stage_io_dict.get("unique_dir", ''))
        working_dir = str(PurePosixPath(self.container_volume_path, self.staged_path(cwd))) if cwd else self.container_volume_path
        self.container_path = self.container_path or ""
        # Singularity
        if self.container_path.endswith("singularity") or self.container_path.endswith("apptainer"):

            # runtime = "apptainer" if self.container_path.endswith("apptainer") else "singularity"
            fu.log(
                "Using %s image %s" % (self.container_path, self.container_image),
                self.out_log,
                self.global_log,
            )
            # a URL / registry reference is pulled once into
            # fu.singularity_images_dir() and reused; a local path is used as is
            self.container_image = fu.get_singularity_image(
                container_image=self.container_image,
                container_path=self.container_path,
                shell_path=self.shell_path,
                out_log=self.out_log,
                global_log=self.global_log,
            )
            singularity_cmd = [
                self.container_path,
                self.container_generic_command,
                "-e",
            ]

            # The command runs in the sandbox
            singularity_cmd.append("--pwd")
            singularity_cmd.append(working_dir)

            if self.env_vars_dict:
                singularity_cmd.append("--env")
                singularity_cmd.append(
                    ",".join(
                        f"{env_var_name}='{env_var_value}'"
                        for env_var_name, env_var_value in self.env_vars_dict.items()
                    )
                )

            singularity_cmd.extend(
                [
                    "--bind",
                    host_volume + ":" + self.container_volume_path,
                    self.container_image,
                ]
            )

            # If we are working on a mac remove -e option because is still no available
            if platform == "darwin":
                if "-e" in singularity_cmd:
                    singularity_cmd.remove("-e")

            if not self.cmd and not self.container_shell_path:
                fu.log(
                    "WARNING: The command-line is empty your container should know what to do automatically.",
                    self.out_log,
                    self.global_log,
                )
            else:
                cmd = ['"' + " ".join(self.cmd) + '"']
                singularity_cmd.append(self.container_shell_path)
                singularity_cmd.extend(cmd)
            self.cmd = singularity_cmd
        # Docker
        elif self.container_path.endswith("docker"):
            fu.log("Using Docker image %s" % self.container_image,
                   self.out_log, self.global_log)
            docker_cmd = [self.container_path, self.container_generic_command]
            if self.env_vars_dict:
                for env_var_name, env_var_value in self.env_vars_dict.items():
                    docker_cmd.append("-e")
                    docker_cmd.append(f"{env_var_name}='{env_var_value}'")
            if self.container_volume_path:
                # The command runs in the sandbox
                docker_cmd.append("-w")
                docker_cmd.append(working_dir)
                docker_cmd.append("-v")
                docker_cmd.append(host_volume + ":" + self.container_volume_path)
            if self.container_user_id:
                docker_cmd.append("--user")
                docker_cmd.append(self.container_user_id)

            docker_cmd.append(self.container_image)

            if not self.cmd and not self.container_shell_path:
                fu.log(
                    "WARNING: The command-line is empty your container should know what to do automatically.",
                    self.out_log, self.global_log
                )
            else:
                cmd = ['"' + " ".join(self.cmd) + '"']
                docker_cmd.append(self.container_shell_path)
                docker_cmd.extend(cmd)
            self.cmd = docker_cmd
        # Pcocc
        elif self.container_path.endswith("pcocc"):
            # pcocc run -I racov56:pmx cli.py mutate -h
            fu.log(
                "Using pcocc image %s" % self.container_image,
                self.out_log,
                self.global_log,
            )
            pcocc_cmd = [
                self.container_path,
                self.container_generic_command,
                "-I",
                self.container_image,
            ]
            if self.container_volume_path:
                # The command runs in the sandbox
                pcocc_cmd.append("--cwd")
                pcocc_cmd.append(working_dir)
                pcocc_cmd.append("--mount")
                pcocc_cmd.append(host_volume + ":" + self.container_volume_path)
            if self.container_user_id:
                pcocc_cmd.append("--user")
                pcocc_cmd.append(self.container_user_id)

            if not self.cmd and not self.container_shell_path:
                fu.log(
                    "WARNING: The command-line is empty your container should know what to do automatically.",
                    self.out_log,
                    self.global_log,
                )
            else:
                cmd = ['\\"' + " ".join(self.cmd) + '\\"']
                pcocc_cmd.append(self.container_shell_path)
                pcocc_cmd.extend(cmd)
            self.cmd = pcocc_cmd
        # Local execution
        else:
            pass
            # fu.log('Not using any container', self.out_log, self.global_log)

    def _check_cmd_file_names(self) -> None:
        """ValueError if a folder or file name of an input or output path that the shell would interpret
        (ie: ``a$(id).gro`` or ``my file.pdb``) is in ``self.cmd``: CmdWrapper runs it through a shell,
        which would run the command in the name or split it. Names that are not in the command line are
        not checked, nor the files inside an input folder."""
        cmd_line = " ".join(str(item) for item in self.cmd)
        # The staged paths, and the host paths for the blocks that do not stage their files
        for paths in (self.stage_io_dict, self.io_dict):
            for io in ("in", "out"):
                for file_ref, file_path in paths.get(io, {}).items():
                    if not isinstance(file_path, (str, os.PathLike)):
                        continue
                    for name in Path(file_path).parts:
                        if name in cmd_line and not fu.is_shell_safe(name):
                            message = (f"The name {name!r} in the path of {file_ref} ({file_path}) has characters that the "
                                       "shell interprets, and the command line runs through a shell: rename it using only "
                                       "letters, digits and _ @ % + = : , . -")
                            fu.log(message, self.out_log, self.global_log, level=logging.ERROR)
                            raise ValueError(message)

    def execute_command(self, cwd: Optional[Union[str, Path]] = None):
        """Run ``self.cmd`` in the sandbox (the current directory without sandbox), or in **cwd**, a
        folder inside it, and set ``self.return_code`` to its exit code. ValueError, before running it,
        if the name of an input or output file in it has characters that the shell interprets."""
        if cwd:
            # ValueError if it is not in the sandbox
            self.staged_path(cwd)
        self._check_cmd_file_names()
        self.return_code = cmd_wrapper.CmdWrapper(
            cmd=self.cmd,
            shell_path=self.shell_path,
            out_log=self.out_log,
            err_log=self.err_log,
            global_log=self.global_log,
            env=self.env_vars_dict,
            timeout=self.timeout,
            disable_logs=self.disable_logs,
            cwd=str(cwd) if cwd else self.stage_io_dict.get("unique_dir"),
        ).launch()

        if self.raise_error and self.return_code != 0:
            fu.log(f"Command failed with exit code {self.return_code}, raising an exception (raise_error is enabled)",
                   self.out_log, self.global_log, level=logging.ERROR)
            raise subprocess.CalledProcessError(self.return_code, " ".join(self.cmd))

    def run_biobb(self, cwd: Optional[Union[str, Path]] = None) -> None:
        """Run ``self.cmd``, locally or in the container, in the sandbox or in **cwd**: the host path
        of a folder inside the sandbox, for tools that resolve their paths from the folder they run in."""
        self.create_cmd_line(cwd)
        self.execute_command(cwd)

    def copy_to_host(self):
        """Copy output files from the sandbox to the host system (from stage to out). A dir output
        named .zip is a file, as for the inputs in :meth:`stage_files`. Without sandbox
        (disable_sandbox) the command writes the outputs at their paths: only the outputs that the
        block renamed in ``stage_io_dict`` (ie: gromacs -noappend, md.part0001.gro) are moved to them.
        Called by :meth:`launch` after :meth:`run`: blocks do not call it."""
        if self.disable_sandbox:
            for file_ref, file_path in self.stage_io_dict.get("out", {}).items():
                dest_path = self.io_dict["out"].get(file_ref)
                if file_path and dest_path and Path(file_path) != Path(dest_path) and Path(file_path).exists():
                    fu.log(f"Moving file to its output path: {file_path} --> {dest_path}", self.out_log, self.global_log)
                    shutil.move(file_path, dest_path)
            return
        for file_ref, file_path in self.stage_io_dict["out"].items():
            dest_path = Path(self.io_dict["out"][file_ref])

            # For directories, we need to ensure the directory exists in the sandbox
            if self.doc_arguments_dict.get(file_ref, {}).get('type') == 'dir' and Path(file_path).suffix != '.zip':
                # If the output is a directory, ensure it exists in the sandbox
                sandbox_dir_path = Path(self.stage_io_dict["unique_dir"]).joinpath(file_path)
                fu.log(f"Copying directory to host: {sandbox_dir_path} --> {dest_path}", self.out_log, self.global_log)
                fu.copytree_new_files_only(sandbox_dir_path, dest_path)
            else:
                if not file_path:
                    continue
                sandbox_file_path = Path(self.stage_io_dict["unique_dir"]).joinpath(Path(file_path).name)
                # Ensure file exists in the sandbox
                if not sandbox_file_path.exists():
                    fu.log(f"Expected output file {sandbox_file_path} is missing in the sandbox, cannot copy to host",
                           self.out_log, self.global_log, level=logging.ERROR)
                    continue
                # Only copy if destination doesn't exist or is different from source
                if not dest_path.exists() or not sandbox_file_path.samefile(dest_path):
                    fu.log(f"Coping file to host: {sandbox_file_path} --> {dest_path}", self.out_log, self.global_log)
                    shutil.copy2(sandbox_file_path, dest_path)

    def sandbox_file(self, file_ref: str) -> Optional[str]:
        """Go from an argument name (ie: ``"output_x"``) to the absolute host path of the staged
        file, for Python code. Without sandbox it is the ``io_dict`` path as given (absolute or
        relative to the cwd); None for an optional file not given."""
        if file_ref not in self.io_dict.get("in", {}) and file_ref not in self.io_dict.get("out", {}):
            raise KeyError(f"{file_ref} is not an input or output file of {type(self).__name__}")
        io = "out" if file_ref in self.io_dict.get("out", {}) else "in"
        staged = self.stage_io_dict.get(io, {}).get(file_ref)
        unique_dir = self.stage_io_dict.get("unique_dir")
        if not staged or self.disable_sandbox or not unique_dir:
            # Not staged: optional file not given or block without sandbox
            path = staged or self.io_dict[io][file_ref]
            return str(path) if path else None
        return str(Path(unique_dir).joinpath(Path(staged).name))

    def _tmp_parent(self) -> str:
        """The sandbox, or ``sandbox_path`` (the cwd by default) when there is none (before the
        staging, or in a block without sandbox)."""
        return str(self.stage_io_dict.get("unique_dir") or self.sandbox_path)

    def create_tmp_file(self, extension: str) -> str:
        """Return a unique path ending with **extension** (the file is not created) in the sandbox,
        or in ``sandbox_path`` when there is none. It is removed by :meth:`remove_tmp_files`. The
        path is absolute, unless there is no sandbox and ``sandbox_path`` is relative."""
        tmp_file = fu.create_unique_file_path(self._tmp_parent(), extension)
        self.tmp_files.append(tmp_file)
        return tmp_file

    def create_tmp_dir(self, log: bool = False) -> str:
        """Create a folder with a unique name in the sandbox, or in ``sandbox_path`` when there is
        none, and return its path. It is removed by :meth:`remove_tmp_files`. With **log**, its
        creation is written in the out_log. The path is absolute, unless there is no sandbox and
        ``sandbox_path`` is relative."""
        tmp_dir = fu.create_unique_dir(self._tmp_parent(), "tmpdir_")
        if log:
            fu.log(f"Creating {tmp_dir} temporary folder", self.out_log)
        self.tmp_files.append(tmp_dir)
        return tmp_dir

    def staged_path(self, host_path: Union[str, Path]) -> str:
        """Go from a host path inside the sandbox (absolute or relative to the cwd) to the path the
        command uses: relative to the sandbox, locally and in containers. ValueError if it is not in
        the sandbox. With disable_sandbox: relative to the cwd, or unchanged if it is outside the cwd;
        unchanged in a block that does not stage its files."""
        unique_dir = self.stage_io_dict.get("unique_dir")
        if not unique_dir:
            return str(host_path)
        try:
            return str(Path(host_path).resolve().relative_to(Path(unique_dir).resolve()))
        except ValueError:
            # Without sandbox the command runs in the current directory: locally it sees the other host paths
            if self.disable_sandbox:
                return str(host_path)
            raise ValueError(f"{host_path} is not in the sandbox {unique_dir}: the command can not see it") from None

    def remove_tmp_files(self):
        """Remove the files of self.tmp_files (the sandbox and the temporary files of the block)
        unless the remove_tmp property is False. Called by :meth:`launch` after
        :meth:`copy_to_host`: blocks add their temporary files to self.tmp_files and do not call it."""
        # Make sure current directory is not in the tmp_files list
        if str(os.getcwd()) in self.tmp_files:
            self.tmp_files.remove(str(os.getcwd()))

        if self.remove_tmp:
            # Provenance: read the parameter files generated by the block (ie: grompp.mdp) before they are removed
            parameters.capture_parameters(self)
            fu.rm_file_list(self.tmp_files, self.out_log)

    def write_parameter_files(self, directory: str) -> list[str]:
        """Write the parameter files that the block generates from its properties (ie: the grompp.mdp
        of grompp) to **directory**, without executing the block, and return their paths. Used by the
        provenance of the executions skipped by the restart property, whose files were not generated.
        Blocks that generate parameter files override it, by default there are none."""
        return []

    @classmethod
    def main(cls) -> None:
        """Go from the command line (one flag per documented argument and ``-c/--config`` with the
        properties) to an execution of the block, and exit with its exit code."""
        # Get the arguments and properties from the class docstring
        doc_arguments_dict, _ = fu.get_doc_dicts(cls.__doc__)
        # Title and description lines of the docstring, with the RST links reduced to their text
        header = [line.strip().lstrip("|").strip() for line in (cls.__doc__ or "").strip().splitlines()[1:3]]
        description = "\n".join(re.sub(r"`([^`<]+?)\s*<[^>]+>`_", r"\1", line) for line in header)
        # Create the argument parser
        parser = argparse.ArgumentParser(description=description,
                                         formatter_class=lambda prog: argparse.RawTextHelpFormatter(prog, width=99999))
        parser.add_argument(
            "-c", "--config", required=False,
            help="This file can be a YAML file, JSON file or JSON string",
        )
        required_args = parser.add_argument_group("required arguments")
        optional_args = parser.add_argument_group("optional arguments")
        # Use the doc_arguments_dict to add arguments to the parser
        # If we have only one input or output argument, we can use shorthand flags -i/-o
        input_args = [arg for arg, arg_dict in doc_arguments_dict.items() if arg_dict.get("input_output", "").lower().startswith("input")]
        output_args = [arg for arg, arg_dict in doc_arguments_dict.items() if arg_dict.get("input_output", "").lower().startswith("output")]

        for argument, argument_dict in doc_arguments_dict.items():
            # Determine if we should add shorthand flags
            shorthand_flags = [f'--{argument}']

            # Check if custom flags are provided for this argument
            if argument in cls.custom_flags:
                shorthand_flags.insert(0, cls.custom_flags[argument])
            elif len(input_args) == 1 and argument in input_args:
                shorthand_flags.insert(0, '-i')
            elif len(output_args) == 1 and argument in output_args:
                shorthand_flags.insert(0, '-o')
            help_str = argument_dict.get("description", "") + f". Accepted formats: {', '.join(argument_dict.get('formats', {}).keys())}."
            if argument_dict["optional"]:
                optional_args.add_argument(*shorthand_flags, required=False, help=help_str)
            else:
                required_args.add_argument(*shorthand_flags, required=True, help=help_str)
        # Parse the arguments from the command line
        args = parser.parse_args()
        args.config = args.config or "{}"
        # Get the properties from the configuration yaml
        properties = settings.ConfReader(config=args.config).get_prop_dic()
        args_dict = vars(args)
        args_dict.pop('config', None)
        # Remove keys with None values from args_dict
        args_dict = {k: v for k, v in args_dict.items() if v is not None}
        sys.exit(cls(**args_dict, properties=properties).launch())


P = ParamSpec("P")


def launcher(block_class: Callable[P, BiobbObject]) -> Callable[P, int]:
    """Go from a block class to its launcher function: same arguments as the class, it creates the
    block and returns the exit code of its ``launch()``. Usage, at the end of the module of the block:
    ``tool_name = launcher(ToolName)``."""
    def launch_block(*args: P.args, **kwargs: P.kwargs) -> int:
        return block_class(*args, **kwargs).launch()

    # Named after the module of the block (ie: biobb_pdb_tools.pdb_tools.biobb_pdb_selchain), where it is defined
    module = block_class.__module__
    launch_block.__name__ = launch_block.__qualname__ = module.rsplit(".", 1)[-1]
    launch_block.__module__ = module
    launch_block.__doc__ = block_class.__doc__
    # The signature and annotations of the class for help(), Jupyter and Sphinx
    signature = inspect.signature(block_class).replace(return_annotation=int)
    launch_block.__signature__ = signature  # type: ignore[attr-defined]
    launch_block.__annotations__ = {name: parameter.annotation for name, parameter in signature.parameters.items()
                                    if parameter.annotation is not parameter.empty} | {"return": int}
    return launch_block
