# Contributing

## Setup

```bash
uv sync --dev
```

## Local workflow

1. Copy `config.example.yaml` to `config.yaml`.
2. Fill in local-only credentials and keep that file uncommitted.
3. Start with `verify`, then narrow dry runs with `--album`.

## Quality checks

```bash
uv run immich-shared-album-merge --help
uv run ruff check .
uv run mypy
```

## Contribution guidelines

- Keep API and workflow boundaries explicit between config loading, discovery, planning, apply, and cleanup.
- Preserve exact-name matching unless the project explicitly grows a new matching mode.
- Do not commit real API keys, local config files, or server-specific data.
- Prefer small, reviewable changes with clear operator-facing behavior.
- When changing workflow semantics, update `README.md`, `PLAN.md`, and `config.example.yaml` in the same change.
