"""Module containing the function that records the provenance of a building block execution."""
import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator, Optional

from biobb_common.tools import file_utils as fu

# BiobbObject.launch (generic/biobb_object.py) executes every block inside a track() context: checks, staging and run().
# This module must not import biobb_object, which imports it.

# Lists where the paths of the written block crates are appended, one per active collect() context.
# A ContextVar, so blocks running in other threads are not collected (see collect).
_collectors: ContextVar[tuple[list[Path], ...]] = ContextVar("biobb_provenance_collectors", default=())
# Directory of the block crates without provenance_path property, set by the innermost collect() context
_default_dir: ContextVar[Optional[Path]] = ContextVar("biobb_provenance_dir", default=None)


@contextmanager
def collect(directory: Optional[Path] = None) -> Iterator[list[Path]]:
    """Enable the provenance of all the building blocks executed inside the
    context and collect the paths of their ro-crate-metadata.json files.

    Nested contexts collect the blocks of the inner contexts too. Blocks running
    in other threads are only collected if the thread runs in a copy of the
    context, ie: ``executor.submit(contextvars.copy_context().run, block, ...)``.

    Args:
        directory (Path): (None) Directory of the block crates of the blocks
            without provenance_path property, by default <path or cwd>/provenance.
    """
    collected: list[Path] = []
    token = _collectors.set(_collectors.get() + (collected,))
    dir_token = _default_dir.set(Path(directory).resolve()) if directory else None
    try:
        yield collected
    finally:
        if dir_token:
            _default_dir.reset(dir_token)
        _collectors.reset(token)


class Execution:
    """Execution of a building block inside a track() context."""

    def __init__(self) -> None:
        #: Value returned by the block, set by BiobbObject.launch: 0 if it is skipped by the restart property
        self.return_value: Any = 0


@contextmanager
def track(obj) -> Iterator[Execution]:
    """Context of the execution of a building block. If the **obj** has provenance enabled or runs
    inside a collect() context, the RO-Crate of the execution is written on exit: with the
    return_value of the yielded Execution, or with the exception raised inside the context, which
    is raised again. Errors writing the provenance are logged and never stop the building block.

    If the execution is skipped by the restart property, the latest crate of a
    previous execution of the same block with the same outputs is reused. If
    there is none, a crate of the skipped execution is written.

    Args:
        obj (BiobbObject): Building block being executed.
    """
    execution = Execution()
    if not is_enabled(obj):
        yield execution
        return

    # Asked before the execution, which writes the outputs
    skipped = obj.restart_skips()
    start_time = _now()
    try:
        yield execution
    except Exception as error:
        _write(obj, start_time, error=error)
        raise
    _write(obj, start_time, return_value=execution.return_value, skipped=skipped)


def is_enabled(obj) -> bool:
    """Return True if the provenance of **obj** is recorded: provenance property or inside a collect() context."""
    return bool(getattr(obj, "provenance", False) or _collectors.get())


def provenance_dir(obj) -> Path:
    """Return the directory of the block RO-Crates: the provenance_path property, the
    directory of the active workflow_provenance context or <path or cwd>/provenance."""
    if getattr(obj, "provenance_path", None):
        return Path(obj.provenance_path).resolve()
    return _default_dir.get() or (Path(obj.path) if getattr(obj, "path", "") else Path.cwd()) / "provenance"


def step_name(obj) -> Optional[str]:
    """Return the step name of the configuration file preceded by the prefix of the step, if any,
    ie: A:Gly4Lys/step3_mutate for the steps run in a loop with ConfReader.get_prop_dic(prefix="A:Gly4Lys"),
    so each iteration of the loop has its own name. None if the block has no step name nor prefix."""
    prefix = str(getattr(obj, "prefix", "") or "")
    parts = (Path(prefix).as_posix().strip("/") if prefix else "", str(getattr(obj, "step", "") or ""))
    return "/".join(p for p in parts if p) or None


def crate_name(obj, prefix: bool = True) -> str:
    """Return the prefix of the block crate directories: <prefix>_<step>_<ClassName>, <step>_<ClassName>
    or <ClassName>. Without **prefix**, the name of the crates written by biobb_common 5.3.3 and older."""
    name = step_name(obj) if prefix else getattr(obj, "step", "")
    step = re.sub(r"[^A-Za-z0-9.-]+", "_", str(name or "")).strip("_")
    return f"{step}_{type(obj).__name__}" if step else type(obj).__name__


def crate_dir(obj, start_time: datetime) -> Path:
    """Return the directory of the block RO-Crate: <provenance_dir>/<crate_name>_<timestamp>"""
    return provenance_dir(obj) / f"{crate_name(obj)}_{start_time.strftime('%Y%m%d-%H%M%S-%f')}"


def previous_crate(obj) -> Optional[Path]:
    """Return the latest completed crate of the same block with the same outputs, if any."""
    # Imported here so rocrate is only loaded when provenance is enabled
    from biobb_common.provenance.crate import COMPLETED, as_list
    from biobb_common.provenance.record import output_uris

    outputs = output_uris(obj)
    # Also the crates of previous versions, named without the prefix of the step: the outputs tell the iterations apart
    names = dict.fromkeys((crate_name(obj), crate_name(obj, prefix=False)))
    crates = {path for name in names for path in provenance_dir(obj).glob(f"{name}_*/ro-crate-metadata.json")}
    for metadata_path in sorted(crates, key=lambda path: path.parent.name.rsplit("_", 1)[-1], reverse=True):
        try:
            graph = json.loads(metadata_path.read_text())["@graph"]
        except (OSError, ValueError, KeyError):
            continue
        for action in (e for e in graph if e.get("@type") == "CreateAction"):
            if action.get("actionStatus") == COMPLETED and {r["@id"] for r in as_list(action.get("result"))} == outputs:
                return metadata_path
    return None


def _write(obj, start_time: datetime, return_value: Any = None, error: Optional[BaseException] = None, skipped: bool = False) -> None:
    try:
        # Imported here so rocrate is only loaded when provenance is enabled
        from biobb_common.provenance.crate import write_block_crate
        from biobb_common.provenance.preview import write_preview
        from biobb_common.provenance.record import BlockRecord

        metadata_path = previous_crate(obj) if skipped else None
        if metadata_path:
            fu.log(f"Restart: reusing the provenance RO-Crate of the previous execution: {metadata_path}", obj.out_log, obj.global_log)
        else:
            record = BlockRecord.from_biobb_object(obj, start_time, _now(), return_value=return_value, error=error, skipped=skipped)
            metadata_path = write_block_crate(record, crate_dir(obj, start_time))
            write_preview(metadata_path.parent)
            fu.log(f"Provenance RO-Crate written to: {metadata_path}", obj.out_log, obj.global_log)
        for collected in _collectors.get():
            collected.append(metadata_path)
    except Exception as provenance_error:
        fu.log(f"WARNING: Provenance could not be written: {provenance_error}", obj.out_log, obj.global_log)


def _now() -> datetime:
    return datetime.now().astimezone()
