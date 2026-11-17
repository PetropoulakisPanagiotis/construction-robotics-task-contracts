# Construction Robotics Task Contracts — project documentation

A compact, **static GitHub Pages site** for the repository `construction-robotics-task-contracts` and the paper *Grounding Construction Information in Robotic Tasks: A Task-Centric Framework for Context-Aware Validation and Evidence-Based Verification*.

The website is intentionally separate from the large `PetropoulakisPanagiotis.github.io` Jekyll personal-homepage template. It uses only HTML, CSS, JavaScript, SVG and examples; **no Node build, Jekyll plugins, Python server, or external libraries are required**.

## Local preview

Open `index.html` directly in a browser, or serve the directory locally:

```bash
python3 -m http.server 8000
```

Then open `http://localhost:8000/`.

## Publish using GitHub Pages

1. Create the repository `PetropoulakisPanagiotis/construction-robotics-task-contracts` and put this `docs/` folder at the **repository root**, alongside any Python package, schemas, tests, and top-level README. The repository URL is a planned destination until the repository is actually created/published.
2. Commit and push the files to the chosen publishing branch (commonly `main`).
3. On GitHub open **Settings → Pages → Build and deployment → Deploy from a branch**; choose the publishing branch and **`/docs`** (not `/(root)`), then save.
4. After GitHub Pages deploys, check the URL displayed in Pages settings and verify that assets, links, and example files work.

The site uses relative asset links and can be previewed locally. If you publish its contents at the repository root instead, choose `/(root)` in Pages settings.

The site display name **C-TRACE** is retained as a research/project label; the searchable GitHub repository name is **construction-robotics-task-contracts**. The internal Python package (`backbone_contracts`) and schema identifiers need not be renamed.

## Edit content (no HTML work necessary for most updates)

| Want to change | Edit |
|---|---|
| Paper link, experiment video link | `data/examples.js` → `config.paper_url` and `config.video_url` |
| Contract cards, order and JSON excerpts | `data/examples.js` → `contracts` |
| Verification Rules / Policies / Issue Policies | `data/examples.js` → `verification` |
| Resolution code examples / modes | `data/examples.js` → `resolution` and `assets/site.js` → `modeDescriptions` |
| Offline mathematical-check YAML | `data/examples.js` → `validation_yaml` |
| Hero description, abstract, authors, section prose | `index.html` |
| Colors, spacing, mobile layout | `assets/styles.css` |
| Figures | `assets/overview.svg` and `assets/spatial-grounding.png` |

The site automatically enables the paper/video links when non-empty valid HTTP(S) URLs are added. Empty values display **Coming soon** rather than dead links or a fabricated publication.

Examples in the interactive viewer are deliberately **short excerpts**, not guaranteed to be valid standalone contract documents. The corresponding full example JSON files are copied into `examples/` from `backbone_contracts` v3.23.0. Their null fields, revisions, and assumptions are not silently replaced. Example values are not proof of hardware limits or live robot capability.

## Project boundaries

- The robot base and mobile-manipulator profiles are **illustrative** until physically verified.
- YAML validation checks are **offline data-consistency checks**, not safe speed or force limits.
- Static screening does **not** constitute runtime admission, safety authorization, or physical-success verification.
- Verification policy decisions are distinct from independently enforced robot-local safety.
- The displayed paper and video are placeholders until real links are supplied.

## File structure

```text
index.html
.nojekyll
assets/
  styles.css
  site.js
  overview.svg
  favicon.svg
  spatial-grounding.png
data/
  examples.js
examples/
  ... copied example contracts and selected YAML configuration ...
README.md
```

## Project repository

https://github.com/PetropoulakisPanagiotis/construction-robotics-task-contracts/
