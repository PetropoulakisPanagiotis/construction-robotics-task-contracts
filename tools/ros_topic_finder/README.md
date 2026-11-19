# ROS Topic Finder v0.2.0 — ROS 2 Humble + optional local CPU/CUDA LLM

A **read-only** ROS 2 topic and message-field explorer. Discover actual advertised
`ros2 topic list -t` types, recursively inspect installed standard/custom ROS message
schemas, and search nested paths such as `twist.twist.linear.x` and `pose.covariance`.
The terminal CLI and a local HTML page use the same search backend. No ROS messages
are published and no actuator commands are executed.

**Important:** topic field names are structural capabilities, not proof of recent
or valid data. A custom message definition must be installed and sourced locally
for recursive introspection; unresolved message types are shown as unresolved.

## Why v0.2.0 fixes packaging

- Metadata (name, version, console script, extras) resides in `setup.cfg`; both
  modern `pyproject.toml`/PEP 660 and the small `setup.py` compatibility shim
  resolve the **same** metadata. It must build as `ros-topic-finder`, not `UNKNOWN`.
- `pip install -e .` installs the pure-Python ROS discovery/search app **without
  compiling llama.cpp**. Optional Hugging Face libraries use `.[llm]`.
- A separate `backend install` subcommand selects a **CPU or NVIDIA CUDA wheel**
  from the upstream llama-cpp-python wheel indexes, checks that a binary wheel
  exists before replacing any installed backend, and does not accidentally pick
  a CPU-only source build for a GPU request.
- Explicit source builds are available if a compatible binary wheel is absent.
  A CUDA source build requires `nvcc` and a working CUDA toolkit (not merely a
  sufficiently recent driver).

## 1. Prerequisites

Ubuntu 22.04, ROS 2 Humble, Python 3.10. Other platforms can use the pure-Python
part if their ROS 2 Python interfaces and CLI are available; the CUDA helper
is specifically for NVIDIA CUDA-capable hosts.

```bash
source /opt/ros/humble/setup.bash
# If you have custom messages or a robot workspace, source it too:
source ~/Desktop/husky-main/ros2_ws/install/setup.bash

python3 -m venv --system-site-packages .venv
source .venv/bin/activate
python3 -m pip install --upgrade pip 'packaging>=24' 'setuptools>=68' wheel
```

`--system-site-packages` is used here so the venv can import ROS 2's apt-managed
`rclpy`/`rosidl_runtime_py` bindings on Humble. Keep a separate venv from any
control/safety-critical robot process. Do **not** use `sudo pip`.

## 2. Install the app and verify packaging

From the directory containing `setup.cfg` and `pyproject.toml`:

```bash
python3 -m pip uninstall -y UNKNOWN  # only removes the old bogus install, if present
python3 -m pip install -e .
python3 -m pip show ros-topic-finder
ros-topic-finder --help
ros-topic-finder backend status
```

The `pip show` name should be **ros-topic-finder**, version **0.2.0**.
If editable installation is unavailable with old pip, run:

```bash
python3 -m pip install .
```

As an installation-independent fallback, you can run from the project root:

```bash
python3 -m ros_topic_finder scan
```

## 3. Optional LLM — CPU or NVIDIA GPU

The app works without any model. LLM use is optional and affects only how a
natural-language query is classified into **allowlisted** search concepts.
Actual matching topics, message types and field paths always originate from
ROS introspection, never from model-generated facts.

Install the Hugging Face model downloader:

```bash
python3 -m pip install -e '.[llm]'
```

`.[llm]` intentionally **does not** install a native `llama-cpp-python` backend:
ordinary pip extras cannot reliably select a CUDA architecture/index. Choose
one explicitly below, from the same activated venv.

### CPU backend (precompiled wheel preferred)

```bash
ros-topic-finder backend install --device cpu
ros-topic-finder backend status
ros-topic-finder search 'odometry velocity' --engine llm --device cpu --model small
```

### NVIDIA CUDA GPU backend (precompiled wheel preferred)

```bash
nvidia-smi
ros-topic-finder backend install --device gpu --cuda auto
ros-topic-finder backend status
ros-topic-finder search 'pose covariance' --engine llm --device gpu --model better
```

`--cuda auto` reads the **maximum CUDA driver API compatibility** printed by
`nvidia-smi`; this is **not** evidence that `nvcc` or CUDA toolkit is installed.
It selects the highest *documented* supported wheel label at or below that
version and attempts that exact binary. Wheel availability varies by Python,
architecture and release. Explicit override examples: `--cuda cu130`,
`--cuda cu124`. If no matching precompiled wheel is available, no source
build is started implicitly. No automatic CPU fallback is claimed as GPU.

For an **RTX 4500 Ada / driver reporting CUDA 13.0 / Python 3.10**, begin with:

```bash
ros-topic-finder backend install --device gpu --cuda cu130
```

This machine has **24 GB installed GPU VRAM**, not 4 GB. Runtime free VRAM
still depends on your desktop and other processes. To check the actual backend:

```bash
ros-topic-finder backend status
```

The line `gpu_offload: supported` means the native backend reports offload
support. A subsequent **real LLM GPU query** is required to confirm that the
model can load and run with the available CUDA runtime and memory.

### Source fallback (only if needed)

On Ubuntu:

```bash
sudo apt update
sudo apt install -y build-essential python3-dev cmake ninja-build
```

For CPU:

```bash
ros-topic-finder backend install --device cpu --source
```

For GPU, first verify **`nvcc --version`**. You must have a compatible NVIDIA
CUDA toolkit and compiler on PATH; installing the driver alone is insufficient.
Then:

```bash
ros-topic-finder backend install --device gpu --source
```

The source mode preinstalls current `packaging`, `scikit-build-core`, CMake,
Ninja and native Python dependencies and uses `--no-build-isolation` to avoid
Ubuntu 22.04 environments that expose an older `packaging.utils` while
building `llama-cpp-python`. It builds `-DGGML_CUDA=on` explicitly for GPU.
This fallback has not been hardware-tested on your workstation.

Use `--dry-run` to inspect every installation command without modifying files:

```bash
ros-topic-finder backend install --device gpu --cuda cu130 --dry-run
```

### The pip commands behind the GPU installer

A correct CUDA install must select the exact upstream CUDA index. For example:

```bash
python3 -m pip download --no-deps --only-binary=:all: \
  --index-url https://abetlen.github.io/llama-cpp-python/whl/cu130 \
  --dest /tmp/llama-gpu-wheel llama-cpp-python
python3 -m pip install --force-reinstall --no-deps /tmp/llama-gpu-wheel/*.whl
python3 -m pip install diskcache jinja2 typing-extensions 'numpy>=1.20'
```

Downloading from a specific backend index avoids mixing PyPI source packages
with CUDA wheels. The built-in installer uses a unique temporary directory
rather than `/tmp/llama-gpu-wheel` and does not replace an existing backend
until the wheel download succeeds. When switching to CPU, rerun the installer
with `--device cpu` to replace the native library.

### Available Hugging Face GGUF models

| `--model` | Repository | Approximate download | Typical use |
|---|---|---:|---|
| `small` | bartowski/Qwen2.5-0.5B-Instruct-GGUF (Q4_K_M) | ~0.4 GB | CPU and small GPUs |
| `better` | bartowski/Qwen2.5-1.5B-Instruct-GGUF (Q4_K_M) | ~1 GB | Stronger, still lightweight |
| `large` | bartowski/Qwen2.5-7B-Instruct-GGUF (Q4_K_M) | ~4.68 GB | Optional for larger GPUs, e.g. 24 GB |

The first LLM request downloads the selected model to the Hugging Face cache;
it is then reused. A downloaded model is not included in this source archive.
Model file size is not total inference RAM/VRAM use. Larger is not necessarily
better for a small fixed intent allowlist; start with `better` on your GPU.

## 4. CLI and local HTML UI

```bash
ros-topic-finder scan
ros-topic-finder search 'odometry linear velocity'
ros-topic-finder search 'pose covariance'
ros-topic-finder search 'angular velocity' --engine llm --device gpu --model better
ros-topic-finder search 'odometry velocity' --json
ros-topic-finder serve
```

Open **http://127.0.0.1:8765**. The UI shows the full count of graph topics,
matching topic count, message types, relevant field paths, expandable complete
message schemas, and the installed LLM backend/GPU-offload status. LLM errors
are shown, not disguised as keyword search. The server binds only to loopback.

## 5. Custom ROS messages

If a topic advertises `my_msgs/msg/RobotState`, source the workspace that
contains its generated Python message class:

```bash
ros2 interface show my_msgs/msg/RobotState
ros2 pkg prefix my_msgs
python3 -c 'from rosidl_runtime_py.utilities import get_message; print(get_message("my_msgs/msg/RobotState").get_fields_and_field_types())'
```

Nested messages/arrays are recursively expanded. If only the remote robot has
the interface installed, ROS discovery can show the type but local field
introspection remains **UNKNOWN** and is labeled unresolved. Restart the tool
after sourcing newly generated interfaces.

## 6. Troubleshooting

- **`UNKNOWN-0.0.0`**: you're still installing a previous package version.
  Verify `setup.cfg` exists and run `python3 -m pip install -e .` in the new
  project root. Use `python3 -m pip show ros-topic-finder`.
- **`build_editable` missing**: use `python3 -m pip install --upgrade pip
  'setuptools>=68' wheel` and retry; the `setup.py` shim and `setup.cfg` also
  support `python3 -m pip install .` on older builds.
- **`canonicalize_name(validate=...)`**: outdated `packaging` was imported
  during a native source build. Prefer `backend install` (binary wheel); for
  source builds use `backend install --device ... --source`.
- **GPU offload unavailable**: a CPU-only backend was installed. Run
  `ros-topic-finder backend install --device gpu` then `backend status`.
- **CUDA GPU load fails despite CUDA wheel**: check CUDA libraries/runtime
  compatibility and other GPU processes; the `nvidia-smi` compatibility number
  alone cannot establish successful CUDA runtime loading.
- **Only `/rosout` and `/parameter_events`**: the ROS graph has only these
  topics visible in this terminal. Test with `ros2 topic list -t`, source the
  intended ROS workspace, and check ROS_DOMAIN_ID and DDS/network discovery.
- **Topic exists but fields unresolved**: install and source its custom ROS
  interface package in the local environment.

## 7. Offline tests (no ROS or GPU required)

```bash
python3 -m unittest discover -s tests -v
python3 -m ros_topic_finder serve --fixture tests/demo_catalog.json
```

The fixture is explicitly **not** a live robot graph. The tests mock ROS
message introspection and backend detection/installer choices; no real CUDA
wheel installation, robot or LLM inference is performed in CI here.

## Project layout

```text
ros_topic_finder/
  pyproject.toml         PEP 517/660 build backend
  setup.cfg              canonical metadata, extras, console script
  setup.py               compatibility shim
  MANIFEST.in            package UI assets
  ros_topic_finder/
    discovery.py          ROS CLI topic/type discovery
    introspection.py      nested message field traversal
    search.py             deterministic field ranking
    llm.py                optional local HF GGUF query normalization
    backend.py            diagnostics, exact CPU/CUDA wheel installs
    app.py                local HTTP API + shared search service
    cli.py                CLI, including backend subcommands
    static/               HTML + JS + CSS
  tests/                  offline tests + JSON fixture
```

**No model can command the robot.** Topic discovery and type introspection do
not prove runtime data health, localization quality, or valid task outcomes.
