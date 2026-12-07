# Offline Contract Workbench: local and hosted modes

The same `gui/server.py` and `gui/static/` serve both modes. The workbench does
not command robots, authenticate uploaded evidence, or grant runtime admission.
The server uses the `backbone_contracts` Python APIs. The local and hosted interfaces both link to the [project repository](https://github.com/PetropoulakisPanagiotis/construction-robotics-task-contracts/) and its README.

## Local

From the **repository root**:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python gui/server.py --port 8766
```

Open <http://127.0.0.1:8766/>. **Rules** lists the registered
resolution rule modules, policy modes and per-field selections; **Checks**
lists mathematical-check bindings and validation companion configurations.
Selecting a YAML opens a raw-text draft in the YAML editor. **Validate YAML**
invokes the existing policy/rule/companion/check loaders, including mandatory
mathematical-check bindings. The GUI cannot introduce executable Python checks,
activate policies, override safety requirements, or command a robot.

By default, packaged YAML is read-only on the server. If you deliberately want
to let the local workbench overwrite **only the allowlisted YAML files in this
checkout**, launch it as follows:

```bash
python gui/server.py --port 8766 --allow-config-overwrite
```

This adds an explicit **Overwrite local package YAML** choice to the save
dialog. The backend revalidates edits, compares the SHA-256 of the originally
opened file, and atomically replaces the allowlisted original only after an
explicit user confirmation. A stale file or invalid rules are rejected.
Restart Python services after changing packaged YAML; active processes can
cache configuration and are never modified by the editor. The workbench does
not register the revised file as a verified production configuration.

Without this option, **Download copy** works in all browsers and **Save As…**
uses the browser's user-selected file picker if available. **Overwrite selected
file** is only available after a successful Save As and always requires another
confirmation. An imported browser file is not automatically writable.

Without `--hosted`, the server binds to
`127.0.0.1` and rejects non-local Host values.

### Optional local offline registry

To browse and register immutable contract revisions on the **local machine**,
explicitly configure a server-owned registry directory:

```bash
python gui/server.py --port 8766 --registry-root ~/backbone_registry
```

The GUI shows the configured path read-only in the **Registry** sidebar; the
browser cannot choose arbitrary server directories. The **Files** sidebar
groups imported paths as a tree and filters JSON or YAML-source documents
(imported YAML resolution files are edited as JSON). The **Assets** sidebar
lists asset URIs declared by imported environment-resource contracts;
**Check asset ZIP** is a separate temporary availability check.

**Registry** always includes 12 illustrative, read-only revisions from
`src/transport_schema/demo/registry_catalog/`, generated using the existing
`ContractCatalog` API. With `--registry-root`, locally registered revisions
also appear. **Open draft** copies one exact registry revision to the browser
workspace; **Export** downloads JSON. You can import JSON/ZIP into the
workspace as drafts, edit and validate, then explicitly **Register selected
revision**. Registration requires a `VALID` selected-document offline report,
refuses duplicate revisions and cannot overwrite existing records.
`REVIEW_REQUIRED` and `REJECTED` block registration. Registered does **not**
mean active, authoritative, admitted or physically verified.

Registry writing is disabled in hosted mode, including Render;
`--hosted --registry-root` and `--hosted --allow-config-overwrite` are rejected at startup. For hosted visitors, use
**Export**, **Save JSON…**, or **Download copy** from the YAML editor to retain edits outside the page. The hosted YAML save dialog disables overwrite options and Save As. The Python service never persists visitors' configuration edits.

## Render (public HTTPS reverse proxy)

1. Commit `gui/` and `render.yaml` to the GitHub repository. Keep the same
   repository root as `pyproject.toml` and `src/transport_schema/`.
2. Visit <https://dashboard.render.com/>, connect your GitHub account, and
   choose **New > Blueprint**. Select this repository and the publishing
   branch. Render reads the root-level `render.yaml`.
3. Confirm the **Free** plan (subject to Render's current limits) and deploy.
   The service's URL is shown in Render after deployment.
4. The Blueprint runs `python -m pip install -e .` to install the library,
   then `python gui/server.py --hosted --port $PORT`. Render automatically sets
   `RENDER_EXTERNAL_HOSTNAME`; the application listens on `0.0.0.0` only when
   `--hosted` is explicitly provided.
5. Open the Render HTTPS URL. Link to it from your GitHub Pages documentation
   with an ordinary link (the GUI does not support embedding in an iframe).

Alternatively, create **New > Web Service** manually and use the same build
and start commands, branch, and Free instance type. You don't need both.

### Updates

When **Auto-Deploy** is enabled, each push to the linked branch triggers a
fresh build and redeployment. Changes to `gui/static/`, `gui/server.py`,
`gui/services.py`, and the `backbone_contracts` library are deployed from
that same commit. The `docs/` GitHub Pages website deploys independently.
Changes only on another branch are not published until merged or until
Render's linked branch is changed.

### Access and safety

For a private reviewer demo, set `GUI_WORKBENCH_PASSWORD` under the service's
**Environment** settings in Render. Browsers then prompt for HTTP Basic
credentials: username `demo`, password set by that variable. Do not put the
password into Git, `render.yaml`, or the frontend JavaScript. Without this
variable the demo is publicly accessible to anyone with its URL.

- Only use non-sensitive, illustrative JSON. Anyone allowed to access a
  hosted demo can submit data for validation; do **not** connect this public
  service to a robot, real Backbone, privileged registry or trusted records.
- The service enforces its existing upload/document size limits, same-origin
  POST requests, an explicit expected public hostname, and four concurrent
  processing slots. This is a small research workbench, **not a hardened
  multi-user service**; use additional gateway rate limiting/authentication
  for significant public traffic.
- Files imported into the GUI are edited in the browser, but import, formatting,
  validation, and resolution may transmit their contents to the hosted Python
  service. Hosted mode displays a privacy notice and asks for confirmation
  before the first document-processing request in each page session.
- Hosted YAML configurations are read-only package samples. YAML validation transmits the edited text to the service but never writes it there. Hosted visitors can download their own local file copies.
- The service does not implement persistent user project storage. Validation
  reports can be downloaded as JSON; the five most recent completed reports
  appear in this browser session. Persistent report history uses IndexedDB
  only on the visitor's device (opt-in in hosted mode), never Render's disk.
  Report findings may include identifiers or values; clearing browser site
  data or using another device removes access to locally stored history. This
  is not a data-protection guarantee: the hosting provider and application
  access logs may still process technical metadata. Do not use the public demo
  for confidential construction-site information, credentials, or personal data.
- Render terminates idle Free instances and may restart them. Reopening the
  URL after inactivity can require a cold start.
- If you use a **custom domain**, set `GUI_PUBLIC_HOSTNAME` to that domain
  (without `https://` or `/`), and use HTTPS. Otherwise the built-in
  `RENDER_EXTERNAL_HOSTNAME` is used.

### Quick check

`https://<your-render-hostname>/healthz` should return `{"ok": true}`.
The browser GUI should display metadata from `/api/meta`, load the bundled
demo, and validate JSON without contacting a robot.
