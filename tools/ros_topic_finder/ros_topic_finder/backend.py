"""Diagnostics and explicit CPU/CUDA backend installation for optional inference.

ROS topic discovery works without any of these dependencies. This module never
publishes to ROS. GPU wheels are selected from llama-cpp-python's published
platform-specific indexes, never inferred from generic PyPI resolution.
"""

import importlib.metadata
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


# Documented wheel families. The wheel may not exist for every Python/OS/arch.
CUDA_WHEELS = ("cu118", "cu121", "cu122", "cu123", "cu124", "cu125", "cu130", "cu132")
WHEEL_ROOT = "https://abetlen.github.io/llama-cpp-python/whl"


class BackendError(RuntimeError):
    """Selected inference backend cannot be installed or inspected."""


def driver_cuda_version():
    """Return driver-advertised maximum CUDA API version, NOT toolkit/nvcc."""
    if not shutil.which("nvidia-smi"):
        return None
    try:
        result = subprocess.run(["nvidia-smi"], capture_output=True, text=True, timeout=6, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode:
        return None
    match = re.search(r"CUDA Version:\s*(\d+)\.(\d+)", result.stdout)
    return (int(match[1]), int(match[2])) if match else None


def wheel_choice(device, cuda="auto"):
    """Return official wheel index name, or explain why auto-selection is unavailable."""
    if device == "cpu":
        return "cpu"
    if device != "gpu":
        raise BackendError("--device must be cpu or gpu")
    if cuda != "auto":
        if cuda not in CUDA_WHEELS:
            raise BackendError(f"Unsupported CUDA wheel label: {cuda}")
        return cuda
    version = driver_cuda_version()
    if not version:
        raise BackendError("Cannot read driver CUDA compatibility with nvidia-smi; specify --cuda cuXXX explicitly")
    candidates = [name for name in CUDA_WHEELS if (int(name[2:-1]), int(name[-1])) <= version]
    if not candidates:
        raise BackendError(f"No published CUDA wheel family matches driver CUDA {version[0]}.{version[1]}")
    return candidates[-1]


def package_version(package):
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return None


def gpu_offload_status():
    """Inspect the installed native library; a driver alone is insufficient."""
    if importlib.util.find_spec("llama_cpp") is None:
        return "not installed"
    try:
        import llama_cpp
        supported = getattr(llama_cpp, "llama_supports_gpu_offload", None)
        if not callable(supported):
            return "not reported by this llama-cpp-python version"
        return "supported" if supported() else "unavailable (CPU-only library)"
    except (ImportError, OSError, RuntimeError) as exc:
        return f"backend import failed: {exc}"


def status():
    v = driver_cuda_version()
    return {
        "python": sys.version.split()[0],
        "interpreter": sys.executable,
        "ros_distro": os.environ.get("ROS_DISTRO", "not sourced"),
        "ros_domain_id": os.environ.get("ROS_DOMAIN_ID", "default"),
        "topic_finder": package_version("ros-topic-finder") or "source only / not installed",
        "huggingface_hub": package_version("huggingface-hub") or "not installed",
        "llama_cpp_python": package_version("llama-cpp-python") or "not installed",
        "packaging": package_version("packaging") or "not installed",
        "nvidia_driver_cuda_compatibility": f"{v[0]}.{v[1]}" if v else "unavailable",
        "nvcc_compiler": shutil.which("nvcc") or "not found (not needed for wheels)",
        "gpu_offload": gpu_offload_status(),
    }


def _run(command, *, env=None, dry_run=False):
    print("+", " ".join(str(value) for value in command), flush=True)
    if dry_run:
        return
    result = subprocess.run(command, env=env, check=False)
    if result.returncode:
        raise BackendError(f"Command failed (exit {result.returncode}): {' '.join(str(x) for x in command)}")


def install_backend(device="cpu", cuda="auto", source=False, dry_run=False):
    """Install selected native backend into the *current interpreter*.

    Preferred: download only binary llama-cpp-python wheel from the exact
    selected index into a temporary directory, then install that wheel with
    dependencies from normal PyPI. Never silently substitute a CPU backend.
    Optional source mode is explicit and checks for a CUDA compiler.
    """
    if device not in ("cpu", "gpu"):
        raise BackendError("--device must be cpu or gpu")
    if source and device == "gpu" and shutil.which("nvcc") is None and not dry_run:
        raise BackendError(
            "CUDA source build requested, but nvcc is not installed or on PATH. "
            "nvidia-smi reports driver support, not the CUDA compiler. "
            "Try the prebuilt GPU wheel (omit --source), or install a supported CUDA toolkit."
        )
    py = [sys.executable, "-m", "pip"]
    # Ensures this interpreter, rather than an unrelated system pip, is used.
    _run([*py, "install", "--upgrade", "pip", "packaging>=24", "setuptools>=68", "wheel"], dry_run=dry_run)
    _run([*py, "install", "huggingface-hub>=0.23,<2"], dry_run=dry_run)
    if source:
        _run([*py, "install", "scikit-build-core>=0.10", "cmake>=3.26", "ninja",
              "diskcache", "jinja2", "typing-extensions", "numpy>=1.20"], dry_run=dry_run)
        env = os.environ.copy()
        if device == "gpu":
            env["CMAKE_ARGS"] = env.get("CMAKE_ARGS", "") + " -DGGML_CUDA=on"
        else:
            env["CMAKE_ARGS"] = env.get("CMAKE_ARGS", "") + " -DGGML_CUDA=off"
        _run([*py, "install", "--no-build-isolation", "--no-binary=llama-cpp-python",
              "--no-cache-dir", "--force-reinstall", "--no-deps", "llama-cpp-python"],
             env=env, dry_run=dry_run)
        return
    selected = wheel_choice(device, cuda)
    index = f"{WHEEL_ROOT}/{selected}"
    print(f"Selected {device.upper()} wheel family: {selected} ({index})", flush=True)
    if device == "gpu":
        print("Note: nvidia-smi shows the driver's supported CUDA version, not nvcc/toolkit.\n"
              "A compatible wheel must also have loadable CUDA runtime libraries.", flush=True)
    # A dry-run does not need to create files or access network.
    if dry_run:
        _run([*py, "download", "--no-deps", "--only-binary=:all:",
              "--index-url", index, "--dest", "<temporary-dir>", "llama-cpp-python"], dry_run=True)
        _run([*py, "install", "<downloaded-backend-wheel.whl>"], dry_run=True)
        return
    with tempfile.TemporaryDirectory(prefix="ros-topic-finder-llm-") as directory:
        try:
            _run([*py, "download", "--no-deps", "--only-binary=:all:",
                  "--index-url", index, "--dest", directory, "llama-cpp-python"])
        except BackendError as exc:
            raise BackendError(
                f"No compatible {selected} binary wheel could be downloaded for this Python/OS/architecture. "
                "The existing backend was left untouched. Use --source only if you have build prerequisites."
            ) from exc
        wheels = list(Path(directory).glob("*.whl"))
        if len(wheels) != 1:
            raise BackendError(f"Expected one llama-cpp-python wheel; found {len(wheels)}")
        _run([*py, "install", "--force-reinstall", "--no-deps", str(wheels[0])])
        # Install the pure Python dependencies (without forcing native rebuilds).
        _run([*py, "install", "diskcache", "jinja2", "typing-extensions", "numpy>=1.20"])


def print_status():
    for key, value in status().items():
        print(f"{key:35s} {value}")
