# Contributing to PlotLint

Thank you for helping improve **PlotLint** (`G4GApps/plotlint`). This repository is open-source under the **MIT License**.

## Local Development

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
```

All tests use zero external dependencies beyond Python's standard library (plus `pytest` and `jsonschema` in `[dev]`).

## Guidelines

1. **Zero Personal or Third-Party IP:** Keep all tests, examples, and fixture manuscripts strictly original and free of personal manuscripts or trademarked third-party story frameworks.
2. **Preserve Determinism:** Core structural linters, timeline validators, and craft scrubs must remain deterministic without network calls or paid API requirements.
3. **Pull Requests:** Run `pytest -q` before submitting and keep changes scoped and cleanly documented.
