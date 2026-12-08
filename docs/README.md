# Construction Robotics Task Contracts — project documentation

A compact, **static GitHub Pages site** for the repository `construction-robotics-task-contracts` and the paper *Modular Information Contracts for Robotic Construction Tasks*.

The website is intentionally separate from the large `PetropoulakisPanagiotis.github.io` Jekyll personal-homepage template. It uses only HTML, CSS, JavaScript, SVG and examples; **no Node build, Jekyll plugins, Python server, or external libraries are required**.

## Local preview

Open `index.html` directly in a browser, or serve the directory locally:

```bash
python3 -m http.server 8000
```

Then open `http://localhost:8000/`.

## Publish using GitHub Pages

1. Keep this `docs/` folder at the root of `PetropoulakisPanagiotis/construction-robotics-task-contracts`.
2. Commit and push the files to the chosen publishing branch (commonly `main`).
3. On GitHub open **Settings → Pages → Build and deployment → Deploy from a branch**; choose the publishing branch and **`/docs`** (not `/(root)`), then save.
4. After GitHub Pages deploys, check the URL displayed in Pages settings and verify that assets, links, and example files work.

The site uses relative asset links and can be previewed locally. For GitHub Pages at `/docs`, no Python or ROS 2 runtime is needed. If you publish its contents at the repository root instead, choose `/(root)` in Pages settings.

The public project/site name is **Construction Robotics Task Contracts**, matching the GitHub repository `construction-robotics-task-contracts` and the paper's modular, task-centric framing. No separate project branding is used. The internal Python import name (`backbone_contracts`) and versioned schema identifiers remain unchanged.

## Edit content (no HTML work necessary for most updates)

| Want to change | Edit |
|---|---|
| Interactive workbench button | `data/examples.js` → `config.workbench_url` (your Render HTTPS URL) |
| Paper link | `data/examples.js` → `config.paper_url` |
| Embedded experiment video | `assets/video_experiments.mp4` (source in `index.html`) |
| Contract cards, order and JSON excerpts | `data/examples.js` → `contracts` |
| Verification Rules / Policies / Issue Policies | `data/examples.js` → `verification` |
| Resolution code examples / modes | `data/examples.js` → `resolution` and `assets/site.js` → `modeDescriptions` |
| Offline mathematical-check YAML | `data/examples.js` → `validation_yaml` |
| Paper title, abstract, authors, affiliations, acknowledgments, experimental results and CQ summary | `index.html` |
| BibTeX citation | `index.html` → `cite-code` (empty until supplied; copy button enables automatically) |
| Colors, spacing, mobile layout | `assets/styles.css` |
| CQ result exports | `data/competency_questions.json`, `data/competency_questions.csv` |
| Figures | `assets/architecture-framework.png` (paper Fig. 1) and `assets/information-verification-flow.png` (paper Fig. 2) |

The homepage's primary button opens the interactive Python workbench in a new tab when `config.workbench_url` contains its deployed Render HTTPS URL. Until then, it says **Explore examples** and links to the existing on-page contract viewer (which is not the Python validator). Example:

```js
"workbench_url": "https://YOUR-SERVICE.onrender.com/"
```

Replace `YOUR-SERVICE` with the **actual** address shown in your Render dashboard. The static GitHub Pages website remains separate from the hosted GUI; deployments of the GUI are controlled by Render.

The site enables the paper link when a valid HTTP(S) URL is supplied. The experiment video is served directly from `assets/video_experiments.mp4` using the browser’s native player. Keep the file inside `docs/` so GitHub Pages publishes it; no external video service is required.

Examples in the interactive viewer are deliberately **short excerpts**, not guaranteed to be valid standalone contract documents. The corresponding full example JSON files in `examples/` are copied from the accompanying contract library. Their null fields, revisions, and assumptions are not silently replaced. Example values are not proof of hardware limits or live robot capability.

## Competency-question results (RQ1)

The **Experiments & resources** section displays five competency questions (CQ1--CQ5)
underneath the existing robot-video and E1--E4 evaluation grid. Each question shows its
recorded expected-answer match and expands to a short observed result and limitation.

- `data/competency_questions.json` is an unchanged copy of the generated CQ1--CQ5 report.
- `data/competency_questions.csv` provides the original question list.
- The static HTML summary in `index.html` mirrors the report and uses native
  `<details>` elements, so it functions without JavaScript or a backend.
- The source tests and their reproducibility instructions remain in
  `experimental_evaluation/competency_questions/` in the contract library.

The **5/5** result concerns predefined answers for illustrative contract instances,
not physical execution, spatial registration, general model completeness, or
plug-and-play new-robot compatibility. It is **not part of the 250 E1--E4 cases**.
If a new evaluation changes the results, regenerate the two report files and
update the displayed HTML accordingly.

## Project boundaries

- The robot base and mobile-manipulator profiles are **illustrative** until physically verified.
- YAML validation checks are **offline data-consistency checks**, not safe speed or force limits.
- Static screening does **not** constitute runtime admission, safety authorization, or physical-success verification.
- Verification policy decisions are distinct from independently enforced robot-local safety.
- The publication link remains unset until a verified URL is available.

## File structure

```text
index.html
.nojekyll
assets/
  styles.css
  site.js
  architecture-framework.png
  information-verification-flow.png
  video_experiments.mp4
  favicon.svg
data/
  examples.js
  competency_questions.json
  competency_questions.csv
examples/
  ... copied example contracts and selected YAML configuration ...
README.md
```

## Project repository

https://github.com/PetropoulakisPanagiotis/construction-robotics-task-contracts/

## Research and evaluation scope

The site reflects the accompanying manuscript and its **250 controlled offline assessment cases**: E1 100, E2 50, E3 50, and E4 50. These are deliberately constructed synthetic inputs, not real-world robot performance metrics. E4 positive cases demonstrate verification-gate assessment with simulated trust/evidence, not physical delivery. The physical platform application mentions the Husky A200-based mobile manipulator and autonomous crane without inventing unreported success rates.

The experiment video is embedded locally; the public paper URL remains unset until a verified link is available.

## Crane subsystem and lifting contracts (offline examples)

The library includes an optional `subsystems.crane` profile, `subsystems.cranes`
robot-state observations, and a dedicated `capability_profiles.lifting`. The crane
profile declares individual joint type, functional role, actuation, units and an
optional command interface. Passive joints cannot claim a command interface.

The `lifting` task defines the load unit, source and destination, lifting interface,
verification policy and exactly **one** motion target: `cartesian_load_pose`,
`cartesian_hook_pose`, `joint_position` or `joint_positions`. Revolute positions
use radians; prismatic positions use metres. **Joint trajectories, time-indexed
waypoints, actuator efforts and controller commands are not supported by the
lifting task.** Motion planning remains the responsibility of a separately
verified crane-local executor. Cartesian capability must not be declared until
its frame registration, conversion and local interface are verified.

The illustrative crane profile and lifting tasks are in `examples/robot_profiles/`,
`examples/capabilities/`, `examples/robot_states/`, `examples/tasks/`,
`examples/verification_rules/` and `examples/verification_policies/`. The demo
workbench exposes the same linked documents through `demo/manifest.json` and the
read-only sample registry. The website displays copies of the complete examples.

**Execution boundary:** lifting-capacity, load mass, rigging, swing and clearance
limits in these examples are UNKNOWN. Static validation may identify missing or
conflicting information but does not authorize a physical lift. The outcome
evaluator conservatively returns `REVIEW_REQUIRED` for lifting until a trusted
crane-specific physical-evidence evaluator is implemented. The paper’s 250 offline cases and five competency questions are separate from physical robot experiments.

## Execution lifecycle examples

The contract explorer offers **Robot State · task READY**, **Command acknowledgment**, **Execution transition**, **Task rejection**, and **Inspection · IFC targets**. These are illustrative and do not establish physical execution, verified IFC identity, or task completion. The workbench demo templates offer corresponding valid JSON; incomplete sensor/IFC evidence remains unresolved.

## Acknowledgments

We gratefully acknowledge the support of the German Research Foundation (DFG) for funding the project under grant FOR 5672, subproject A “Generic framework for simulating and executing robotized construction”, grant number 517965147.

## Cite

```bibtex

```
