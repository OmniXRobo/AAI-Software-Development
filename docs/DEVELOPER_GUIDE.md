# Developer guide

## Set up

Python 3.12. `python -m pip install -r requirements-dev.txt`, `python -m aai --home /tmp/aai init`, `create-admin`, `serve`. The interface has no build step: plain JavaScript in
`aai/web/static`.

## Where things go

[ENTERPRISE_ARCHITECTURE.md](ENTERPRISE_ARCHITECTURE.md) has layers and modules. Rules that tests enforce:

* An import goes to the same or a lower layer (`test_architecture.py`).
* Every address needs a permission and refuses other projects (`test_route_security.py`, `tools/attack_check.py`).
* Every text exists in English and Arabic; every page passes accessibility rules (`tools/ui_check.py`).
* Generated files are the same for the same blueprint, and all back ends have the same API (`test_generators.py`).

## Common changes

| Change | Where |
|---|---|
| Table or column | A new entry at the end of `MIGRATIONS` in `aai/storage/db.py`. Never change an old one. Only add, so that an undo works |
| Address | `aai/web/routes_*.py` with `need("permission")` and `check_project` |
| Page | `PAGES.name` in a script, an entry in `MENU` (`app.js`), texts in `i18n.js` |
| Tool for agents | `ToolRegistry` in `aai/harness/tools.py`, with its mode (read, write, execute). It is recorded automatically |
| Agent | `aai/agents/catalog.py` and a contract; then `python tools/agent_document.py` |
| Blueprint part | `blueprint_schema.json`, a check in `blueprint.py`, `definition.py`, then **all three** back ends and a black-box check |
| Back end | [CODE_GENERATORS.md](CODE_GENERATORS.md) |
| Setting | `DEFAULTS` in `aai/config.py`. The settings page shows it by itself |

## Tests

```
python -m pytest -q -n 4 --dist loadfile                      # all
AAI_REAL_APPS=1 python -m pytest tests/test_generators.py -k running   # nine real applications
python tools/ui_check.py --out ui                             # every page
python tools/attack_check.py                                  # hostile requests to every address
```

GitHub runs them on Windows and Linux, with PostgreSQL, MySQL, Firefox, WebKit and Edge, builds the installers and tries installation, upgrade and undo.

## Release

`installer/build_installer.py` (complete) and `installer/upgrade/build_upgrade.py` (upgrade), then `tools/installer_check.py`. The version is in `aai/__init__.py`, `pyproject.toml`, `README.md`,
`aai/harness/prereq_gate.py` and `installer/upgrade/`.
