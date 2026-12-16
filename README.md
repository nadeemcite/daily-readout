# Daily Readout — "Roz ka Akhbaar"

Daily kids-newspaper-style reading edition. See `Plan.md` and `docs/workflow.md`.

```bash
~/.local/bin/uv sync                 # deps into .venv
.venv/bin/python -m pytest -q        # tests
.venv/bin/python -m readout migrate  # DB migrations (SQLite in data/ until READOUT_DB_URL is set)
.venv/bin/python -m readout secrets  # where each secret resolves from (never prints values)
.venv/bin/python -m readout render   # content/editions/*.json -> site/e/<date>/
.venv/bin/python -m readout serve    # http://127.0.0.1:13400/
```
