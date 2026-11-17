# Backbone contract regression tests

These tests cover contract schemas, validation, resolution, verification,
storage, and CLI behavior. Historical regression cases remain useful when
they prevent outdated or unsafe inputs from becoming acceptable again.
Test modules are named by behavior, not by the release that introduced them.

The library tests in this directory have **no GUI imports**. Browser-workbench
and adapter integration tests live under `gui/tests/`; controlled E1--E4
research comparisons remain under `experimental_evaluation/`.

Run from the repository root with the dependencies installed:

```bash
# Library tests only (also works without the gui/ directory)
PYTHONPATH=.:src/transport_schema python -m pytest -q src/transport_schema/tests

# Fast-selection: exclude explicitly marked cross-component integration tests
PYTHONPATH=.:src/transport_schema python -m pytest -q \
    src/transport_schema/tests gui/tests -m 'not integration'

# Integration tests, including the browser-workbench adapter
PYTHONPATH=.:src/transport_schema python -m pytest -q \
    src/transport_schema/tests gui/tests -m integration

# Full regression suite (may take longer)
PYTHONPATH=.:src/transport_schema python -m pytest -q \
    src/transport_schema/tests gui/tests
```

The shared `contract_example` and `workspace_entry` pytest fixtures are
provided by the root `conftest.py`. They return independent example objects
and browser-workspace entries. Add an integration marker to any newly added
test that crosses multiple components or is slow enough to be unsuitable for
the quick selection; do not delete unique regression scenarios just to reduce
the case count. See `pytest.ini` for registered marker names.

Do not commit generated `__pycache__/` or `.pytest_cache/` directories.
