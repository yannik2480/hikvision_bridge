# AGENTS.md: Hikvision Bridge

Guidance for AI coding agents and contributors working on this repository.
`CLAUDE.md` imports this file.

## Checks

Run what CI runs (`.github/workflows/tests.yml`), with the same paths and versions,
before calling a change done, and again after merging `main` into a branch: a merge
can bring back an import or a test the branch had changed.

```bash
pip install ruff==0.15.0
ruff check custom_components tests scripts
ruff format --check custom_components tests scripts
pip install pytest-homeassistant-custom-component==0.13.373 PyTurboJPEG \
  $(jq -r '.requirements[]' custom_components/hikvision_bridge/manifest.json)
python -m pytest -q
```

- Lint exactly `custom_components tests scripts`: `ruff check .` reads other
  folders and other settings, and is not what CI checks.
- The tests install the requirements of `manifest.json`, not a local copy of
  aiohikvision: an import the pinned release lacks fails only there.
- CI also runs the tests against the previous Home Assistant
  (`pytest-homeassistant-custom-component==0.13.367`): run them in a second
  environment when a change touches Home Assistant APIs.
