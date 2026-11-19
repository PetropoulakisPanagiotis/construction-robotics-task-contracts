# ROS Topic Finder — ROS 2 Humble

A compact, **read-only** tool to discover ROS 2 topics and inspect the **actual nested fields** inside their message definitions. One search backend supports both the terminal and a localhost HTML application. Optional, locally hosted Hugging Face GGUF models normalize natural-language questions into controlled search concepts.

## What it does

1. Runs `ros2 topic list -t` (optional `--include-hidden-topics`) without a shell and parses the real ROS graph topic/type pairs.
2. Resolves message classes using `rosidl_runtime_py.utilities.get_message` and recursively traverses `get_fields_and_field_types()`. It handles nested messages, bounded/array fields, and custom installed/sourced message packages.
3. Indexes actual field paths, e.g. `pose.pose.position.x`, `pose.covariance`, `twist.twist.linear.x`, `twist.covariance`.
4. Ranks real topics and fields deterministically by semantic aliases + query words; optionally lets a local LLM infer controlled categories first.
5. Exposes total topics, filtered topic count, message type, matching field paths, and complete expandable fields in a browser or CLI. Results are snapshots until refreshed.

**No subscriptions, publishing, actuation, or arbitrary command execution.** Message schemas reveal what a topic *can* contain, not whether any message is being published, its frequency, quality, provenance, or whether a pose/velocity is in the right reference frame. `cmd_vel` usually carries commanded motion; `odometry.twist` may carry estimated motion. Check the producer, header frame, timestamps and QoS before relying on data.

## Install (Ubuntu 22.04 / ROS 2 Humble / Python 3.10)

Open a terminal configured to use the same ROS domain/RMW as the robot:

```bash
source /opt/ros/humble/setup.bash
# If needed, source your robot/custom-message workspace too:
source ~/ros2_ws/install/setup.bash
# Ensure: ros2 topic list -t

cd ros_topic_finder
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
python3 -m pip install -e .
```

Use `--system-site-packages` because Humble's `rosidl_runtime_py` and generated custom interfaces are installed into the system/ROS Python environment; avoid using a separate Conda interpreter for this tool. Source your workspace **before launching the application**. If your workspace was built after the app started, restart the app. You do **not** need a ROS node or a colcon package to use this utility.

## CLI examples

```bash
ros-topic-finder scan
ros-topic-finder scan --hidden
ros-topic-finder search "pose covariance"
ros-topic-finder search "odometry velocity"
ros-topic-finder search "velocity" --json
ros-topic-finder search "angular velocity" --limit 100
```

**Example of a field path** (these are standard message schema examples, not claims about your robot):

```text
/nav/odom
  nav_msgs/msg/Odometry
    twist.twist.linear.x: double
    twist.twist.linear.y: double
    twist.twist.angular.z: double
```

The actual names in the output depend on your ROS graph. If a topic is present but its custom message type cannot be imported, it is marked **UNRESOLVED**, and its fields are never guessed.

## Local browser

```bash
ros-topic-finder serve --port 8765
```

Open **http://127.0.0.1:8765** in a browser **on the same computer**. This service binds to localhost only. The UI starts in keyword mode, which works entirely offline with no model dependencies. Press **Refresh graph** when topics are added or removed.

## Optional Hugging Face model (CPU and GPU)

This uses **llama.cpp GGUF inference**, avoiding a multi-GB PyTorch installation. The model runs locally after the *first* download from Hugging Face. Initial download needs network access; subsequent searches use the cached model. No message data is sent to a remote LLM.

| UI model | Hugging Face repo | GGUF file | Published approximate weight size |
| --- | --- | --- | --- |
| Small (default) | `bartowski/Qwen2.5-0.5B-Instruct-GGUF` | `Qwen2.5-0.5B-Instruct-Q4_K_M.gguf` | 0.40 GB |
| Better | `bartowski/Qwen2.5-1.5B-Instruct-GGUF` | `Qwen2.5-1.5B-Instruct-Q4_K_M.gguf` | 0.99 GB |

For **CPU**:

```bash
python3 -m pip install -e '.[llm]'
ros-topic-finder search "how fast is my robot rotating from odometry" \
  --engine llm --device cpu --model small
```

For **NVIDIA CUDA GPU**, use a CUDA-capable build of `llama-cpp-python` that matches your installed CUDA toolkit and driver. For builds from source, one common setup is:

```bash
sudo apt install build-essential cmake
CMAKE_ARGS='-DGGML_CUDA=on' FORCE_CMAKE=1 \
  python3 -m pip install --force-reinstall --no-cache-dir llama-cpp-python
python3 -m pip install huggingface-hub
ros-topic-finder search "odometry angular velocity" \
  --engine llm --device gpu --model small
```

CUDA compiler/toolkit must be installed separately. Prebuilt CUDA wheels are also offered by `llama-cpp-python` for selected CUDA/Python combinations (see its README). **Setting `--device gpu` is not sufficient by itself**: the code checks GPU-offload support and reports an error if absent. On ~4 GB VRAM, start with the 0.5B Q4 model and 1024-token context; 1.5B Q4 may fit depending on other GPU allocations. The model's file size is not its total runtime memory requirement. The software does not claim benchmarked speed/accuracy on your hardware.

The model **only classifies the question** into an allowlist (pose / covariance / velocity / odometry / IMU / TF / etc.). All displayed topics and paths still come from the real ROS interface catalog; small-model mistakes can still affect recall and ranking. If LLM inference fails, the browser reports the error and you can select keyword mode.

## Custom messages

If the graph announces `my_robot_msgs/msg/RobotState`, your workstation must have that interface package built and sourced:

```bash
ros2 interface show my_robot_msgs/msg/RobotState
ros2 pkg prefix my_robot_msgs
python3 -c 'from rosidl_runtime_py.utilities import get_message; print(get_message("my_robot_msgs/msg/RobotState").get_fields_and_field_types())'
```

Nested fields such as `robot.pose.pose.position.x` are traversed just as with standard message types, including contained messages from other packages. A publisher in a remote machine can advertise a type without the local host having its generated Python definition; in that case this tool shows the type name but **does not invent field names**. Restart the tool after installing/sourcing newly built interfaces. Cyclic definitions, excessive nesting, and field explosions are bounded and flagged.

## Self-contained tests (no ROS install needed)

```bash
python3 -m unittest discover -s tests -v
```

The tests mock ROS-generated message definitions, including deep `Odometry` fields, custom-message nesting, arrays and unresolved interfaces. To test the browser *without* ROS, use an explicitly labeled **offline demo fixture**:

```bash
ros-topic-finder serve --fixture tests/demo_catalog.json
```

The fixture is not live robot evidence. To test against a real robot, run without `--fixture`, compare results with `ros2 topic list -t`, `ros2 interface show <type>`, and verify your relevant custom messages are sourced. Test names and type lists across several different ROS graph states; field indexing is structural, not empirical validation of sensor observations.

## Structure

```text
ros_topic_finder/
  pyproject.toml
  ros_topic_finder/
    discovery.py      ROS CLI topic/type discovery
    introspection.py  recursive typed field traversal
    search.py         deterministic field-level ranking
    llm.py            optional HF GGUF intent classifier
    app.py            shared service + localhost HTTP API
    cli.py            terminal commands
    static/           HTML, CSS, vanilla JavaScript
  tests/              mocks and demo catalog
```

**Endpoint overview:** `GET /api/scan` refreshes the graph; `POST /api/search` searches the cached graph with JSON `{ "query": "pose covariance", "engine": "keyword" }`. The browser is bound to loopback and deliberately has no remote connection or topic actuation endpoint. This is a diagnostic tool, not an authorized source for task admission, robot-state verification, or safety decisions.
