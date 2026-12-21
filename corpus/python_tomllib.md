# Python 3.13 Standard Library tomllib Notes
Publisher: python-stdlib-notes

Python 3.13 includes the `tomllib` module in the standard library (introduced
in Python 3.11 via PEP 680).

- `tomllib` provides read-only parsing of TOML files (`load` and `loads`).
- `tomllib` does NOT include functionality to write or serialize TOML files.
- Writing TOML in Python requires a third-party package such as `tomli-w` or `tomlkit`.
- `tomllib.load()` requires a binary file object opened with mode `"rb"`.
