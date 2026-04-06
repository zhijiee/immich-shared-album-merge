# immich-shared-album-merge

`immich-shared-album-merge` is a `uv`-managed Python CLI for repairing split albums in Immich after a multi-user import with Photo Migrator.

Photo Migrator can preserve album names for each imported user, but the result in Immich is often one separate album per user rather than one shared album. This tool reconciles those split albums back into a single shared album.

The current workflow:
- keeps one existing album as the shared target
- prefers an existing sharer as the canonical owner when one already exists
- otherwise falls back to the first matching configured user
- shares the target album to the other matched users as editors
- adds the other users' assets into that shared target
- renames the non-canonical source albums with a configurable prefix
- later deletes only those prefixed albums during cleanup

The project is usable now, but it is still early-stage software. Start with `verify`, narrow `--album` dry runs, and small real executions before broad rollout.

## Install

```bash
uv sync --dev
```

Run the tool with:

```bash
uv run immich-shared-album-merge --help
```

## When To Use It

Use this tool after a Photo Migrator import when:
- several users now have albums with the same name
- one album should become the long-term shared album
- the other users should contribute their assets into that shared album
- the old per-user source albums should be retired and cleaned up later

## How It Chooses The Owner

For each exact-name album group:
- if one of the albums is already shared to the other matched users, that album owner stays the canonical owner
- otherwise the first matching user in the configured `users` list becomes the canonical owner

The canonical owner's existing album stays in place as the shared target album.

## Configuration

Start from `config.example.yaml`:

```yaml
server_url: "https://immich.example.com/api"

users:
  - name: "Main User"
    email: "main@example.com"
    api_key: "replace-with-api-key"

  - name: "Second User"
    email: "second@example.com"
    api_key: "replace-with-api-key"

matching:
  album_name_match_policy: "exact"

merge:
  canonical_album_policy: "config_order"
  old_album_prefix: "__old_zkqvtx__-"

safety:
  dry_run: true
  continue_on_error: false
```

Notes:
- all users must belong to the same Immich instance
- matching is exact-name only
- `old_album_prefix` should be something unlikely to collide with a real album name
- `config.yaml` is local-only and should never be committed

## Recommended Workflow

1. Copy `config.example.yaml` to `config.yaml`.
2. Fill in your Immich server URL, user identities, and API keys.
3. Verify connectivity and identity resolution:

```bash
uv run immich-shared-album-merge verify --config config.yaml
```

4. Narrow to one album and inspect the dry-run plan:

```bash
uv run immich-shared-album-merge verify --config config.yaml --album 'Trip to Japan' --verbose
uv run immich-shared-album-merge apply --config config.yaml --album 'Trip to Japan' --verbose
```

5. Execute one small merge only after the dry-run output looks correct:

```bash
uv run immich-shared-album-merge apply --config config.yaml --album 'Trip to Japan' --execute --verbose
```

6. Confirm in Immich that:
- the canonical owner still has the shared target album
- the other matched users can access that shared album
- the merged assets appear there
- the non-canonical users' old albums were renamed with the configured prefix

7. After you are satisfied, remove the prefixed albums:

```bash
uv run immich-shared-album-merge cleanup --config config.yaml --execute --verbose
```

## Command Summary

```bash
uv run immich-shared-album-merge verify --config config.yaml
uv run immich-shared-album-merge plan --config config.yaml
uv run immich-shared-album-merge apply --config config.yaml
uv run immich-shared-album-merge apply --config config.yaml --execute
uv run immich-shared-album-merge cleanup --config config.yaml
uv run immich-shared-album-merge cleanup --config config.yaml --execute
uv run ruff check .
uv run mypy
```

`verify`, `plan`, and `apply` support `--album` for one exact logical album name and `--verbose` for live progress output. `cleanup` supports `--verbose` and only targets owned albums whose names start with the configured old-source prefix.

## Safety Notes

- The tool assumes all configured users belong to the same Immich instance.
- Matching is exact-name only. There is no fuzzy matching.
- Cleanup removes only albums whose names start with the configured old-source prefix.
- The tool is designed for post-migration album reconciliation, not general-purpose album management.

## Current Limitations

- No fuzzy album matching
- No automatic ownership transfer of assets
- No cross-server merge flow
- No automated tests yet

`config.yaml` is intended to stay local and is ignored by Git.
