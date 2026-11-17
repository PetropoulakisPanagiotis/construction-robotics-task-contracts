# Backbone GUI demonstration workspace

This folder is the **only source** for GUI **Load demo** and **New JSON** examples.
`gui/server.py` uses this folder by a fixed relative path; the editable example list is
`manifest.json`. Modify `load_demo` to control the imported sample set, and `templates`
to change the categorized New JSON choices. File paths are relative to this folder.

- `tasks/` contains separate, predefined **navigation**, **transport**, **inspection**
  and **composite** task contracts. Each becomes a copy in the browser, never a new
  official task revision.
- Robot, capabilities, operating context, zones, environment resources, policies,
  verification rules, commands, feedback, evidence and composite bindings are
  reused from the existing `examples/` fixtures.
- `robot_state/husky_01.json` is an **illustrative draft**, not measured state.
  It uses the example Husky profile revision for graph demonstration, is marked
  `UNKNOWN`, and intentionally omits a claimed battery reading.
- `advanced/review.json` is **unauthenticated and rejected** for demonstration;
  a review document alone never approves verification or grants authority.
- `advanced/evidence_binding.json` is an **embedded fragment**, not a standalone
  contract root; therefore it appears as an Advanced template but is excluded
  from **Load demo**.
- **Capacity-screening example:** Under **New JSON**, copy the matching
  `Capacity screening` transport task and robot-profile test fixtures from
  `screening/`. Their deliberately fictional masses are 30 kg and 20 kg;
  validating both produces `TASK.PAYLOAD_CAPACITY_EXCEEDED`. Other companion
  documents may remain unresolved. Do not use these values for any real robot.
- All documents are offline fixtures. No hardware, maps, mass limits, evidence,
  review authority, or execution admission is verified by loading them.

The demo covers the **top-level document kinds supported by this GUI**. JSON
Schema definitions for nested objects (e.g., carriers, geometry, poses, subsystems)
are not standalone JSON contract documents and should not be imported as such.

If the entire demo folder is missing, the local GUI server creates it with an
`_empty.json` containing `{}` as a visibly **invalid blank draft**. This fallback
never claims to be a valid schema instance.
