"""Module containing the function to describe the machine where a building block is executed."""
import getpass
import math
import os
import platform
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional


@lru_cache(maxsize=None)
def execution_environment(user_host: bool = False) -> dict[str, Any]:
    """Return a description of the machine running the building blocks.
    Keys with unknown values are omitted.

    Args:
        user_host (bool): (False) Include the hostname, the username and the SLURM node list.
    """
    uname = platform.uname()
    cpu_count = os.cpu_count()
    memory_bytes = _memory_bytes()
    allocated_cpus = _allocated_cpu_count()
    allocated_memory = _allocated_memory_bytes()
    environment = {
        **(_user_host() if user_host else {}),
        "operating_system": f"{uname.system} {uname.release}",
        "architecture": uname.machine,
        "cpu_model": _cpu_model(),
        "cpu_count": cpu_count,
        # Resources of the job, only when they are less than the ones of the node
        "allocated_cpu_count": allocated_cpus if allocated_cpus and (not cpu_count or allocated_cpus < cpu_count) else None,
        "memory_bytes": memory_bytes,
        "allocated_memory_bytes": allocated_memory if allocated_memory and (not memory_bytes or allocated_memory < memory_bytes) else None,
        "python_version": platform.python_version(),
        **_nvidia_gpus(),
        "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
        "conda_environment": os.environ.get("CONDA_DEFAULT_ENV"),
        "slurm_job_id": os.environ.get("SLURM_JOB_ID"),
        "slurm_cluster_name": os.environ.get("SLURM_CLUSTER_NAME"),
    }
    return {key: value for key, value in environment.items() if value}


def _user_host() -> dict[str, Optional[str]]:
    try:
        username: Optional[str] = getpass.getuser()
    except (OSError, KeyError, ImportError):
        # No user name in the environment variables nor in the password database, ie: some containers
        username = None
    return {"hostname": platform.node() or None, "username": username, "slurm_job_nodelist": os.environ.get("SLURM_JOB_NODELIST")}


def _cpu_model() -> Optional[str]:
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.exists():
        for line in cpuinfo.read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    return platform.processor() or None


def _memory_bytes() -> Optional[int]:
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        return None


def _allocated_cpu_count() -> Optional[int]:
    """Return the CPUs the process can use: its CPU affinity (SLURM and cgroup cpusets) limited by the
    cgroup CPU quota (ie: docker --cpus). None if unknown."""
    counts = []
    if hasattr(os, "sched_getaffinity"):
        try:
            counts.append(len(os.sched_getaffinity(0)))
        except OSError:
            pass
    for directory in _cgroup_directories(""):
        try:
            quota, period = (directory / "cpu.max").read_text().split()[:2]
        except (OSError, ValueError):
            continue
        if quota.isdigit() and period.isdigit() and int(period):
            counts.append(math.ceil(int(quota) / int(period)))
    return min(counts) if counts else None


def _allocated_memory_bytes() -> Optional[int]:
    """Return the memory limit of the process: the lowest cgroup limit of its cgroup and its parents (ie: the
    SLURM job cgroup), or the memory SLURM allocated if there is no cgroup limit. None if unknown or unlimited."""
    limits = []
    for directory in _cgroup_directories("memory"):
        for name in ("memory.max", "memory.limit_in_bytes"):
            try:
                value = (directory / name).read_text().strip()
            except OSError:
                continue
            if value.isdigit():
                limits.append(int(value))
    if limits:
        return min(limits)
    megabytes = os.environ.get("SLURM_MEM_PER_NODE")
    if megabytes and megabytes.isdigit():
        return int(megabytes) * 1024 * 1024
    per_cpu, cpus = os.environ.get("SLURM_MEM_PER_CPU"), os.environ.get("SLURM_CPUS_ON_NODE")
    if per_cpu and cpus and per_cpu.isdigit() and cpus.isdigit():
        return int(per_cpu) * int(cpus) * 1024 * 1024
    return None


def _cgroup_directories(v1_controller: str, root: Path = Path("/sys/fs/cgroup"), proc_cgroup: Path = Path("/proc/self/cgroup")) -> list[Path]:
    """Return the cgroup directories of the process and its parents, up to the cgroup root.
    cgroup v2 (unified hierarchy, line "0::/path") or the v1 hierarchy of the given controller ("4:memory:/path")."""
    try:
        lines = proc_cgroup.read_text().splitlines()
    except OSError:
        return []
    for line in lines:
        parts = line.split(":", 2)
        if len(parts) != 3:
            continue
        if parts[0] == "0" and not parts[1]:
            base = root
        elif v1_controller and v1_controller in parts[1].split(","):
            base = root / parts[1]
            if not base.is_dir():
                base = root / v1_controller
        else:
            continue
        directory = base / parts[2].lstrip("/")
        directories = [directory, *directory.parents]
        return [d for d in directories if d == base or base in d.parents]
    return []


def _nvidia_gpus() -> dict[str, Any]:
    """Return the model, count, memory and driver version of the NVIDIA GPUs reported by nvidia-smi."""
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        return {}
    try:
        output = subprocess.run([nvidia_smi, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
                                capture_output=True, text=True, timeout=30, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    gpus = [[value.strip() for value in line.split(",")] for line in output.strip().splitlines() if line.count(",") == 2]
    if not gpus:
        return {}
    return {
        "gpu_model": ", ".join(dict.fromkeys(name for name, _, _ in gpus)),
        "gpu_count": len(gpus),
        "gpu_memory_bytes": int(gpus[0][1]) * 1024 * 1024 if gpus[0][1].isdigit() else None,
        "gpu_driver_version": gpus[0][2],
    }
