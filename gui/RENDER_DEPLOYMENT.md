# Offline Contract Workbench: local and hosted modes

The same `gui/server.py` and `gui/static/` serve both modes. The workbench does
not command robots, authenticate uploaded evidence, or grant runtime admission.
The server uses the original `backbone_contracts` Python APIs.

## Local (unchanged)

From the **repository root**:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python gui/server.py --port 8766
```

Open <http://127.0.0.1:8766/>. Without `--hosted`, the server binds to
`127.0.0.1` and rejects non-local Host values.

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
- The service does not implement persistent user project storage. This is not
  a data-protection guarantee: the hosting provider and application access
  logs may still process technical metadata. Do not use the public demo for
  confidential construction-site information, credentials, or personal data.
- Render terminates idle Free instances and may restart them. Reopening the
  URL after inactivity can require a cold start.
- If you use a **custom domain**, set `GUI_PUBLIC_HOSTNAME` to that domain
  (without `https://` or `/`), and use HTTPS. Otherwise the built-in
  `RENDER_EXTERNAL_HOSTNAME` is used.

### Quick check

`https://<your-render-hostname>/healthz` should return `{"ok": true}`.
The browser GUI should display metadata from `/api/meta`, load the bundled
demo, and validate JSON without contacting a robot.
