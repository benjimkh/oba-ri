# oba-ri

`oba-ri` is the Python reference implementation for the Organizational Brain
Architecture ecosystem.

Current scope in this repository includes:

- Brain bootstrap and verification
- Workspace and approval primitives
- Filmnet-oriented knowledge acquisition components
- OAE-oriented database and code extraction modules

## Local Usage

Run commands with the source tree on `PYTHONPATH`:

```bash
PYTHONPATH=src python3 -m oba.cli verify --level fast --brain /path/to/brain
```

## Status

This repository is the implementation track that follows the standards in
`mae-standards`.
