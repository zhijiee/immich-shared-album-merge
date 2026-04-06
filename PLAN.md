# immich-shared-album-merge Plan

Last updated: 2026-04-06
Status: Implemented, validating and hardening

## Goal

Build a Python project managed by `uv` that fixes split albums across multiple Immich users after migration.

Given several users on the same Immich instance:

1. Find albums that represent the same logical album by name.
2. Pick one user as the canonical owner, preferring an existing shared-album owner when present and otherwise falling back to configured user order within that matched group.
3. Use the canonical owner's existing album as the shared target album.
4. Share that target album to the other matched users with editor access.
5. For each non-canonical matched user, add the assets from their source album into the shared target album.
6. Rename those non-canonical source albums to `old-<album-name>` so they can be cleaned up later.
7. Make the process safe to rerun so it can reconcile existing partial work.
8. Provide a separate cleanup workflow that can delete owned `old-` albums after operators confirm the merge is complete.

## Why this is needed

Photo Migrator preserved album names, but each user now owns their own separate album. Immich did not automatically turn same-named albums across different users into one shared album, so the album history is fragmented by owner.

## What we know so far

- Immich supports shared albums between users on the same instance.
- Shared users can add their own photos and videos to a shared album when they have editor access.
- Immich mobile album sync is user-specific and does not merge albums across different users.
- If a shared album already exists, later mobile-sync additions into that album remain shared.

These points strongly suggest the repair flow is viable: share one canonical album, then have the other participants add their own assets into it.

## Working assumptions

- All users are on the same Immich server.
- Each participating user can provide an API key.
- The target Immich version exposes API operations for:
  - listing albums for the authenticated user
  - listing album assets
  - sharing an album with another local user
  - adding assets to an album
- A user can add their own assets into an album shared to them with editor permission.
- Album matching should use exact album names only.

## Decisions

- Use Python with `uv` for environment and dependency management.
- Start as a CLI tool, not a web app.
- Default to a two-phase workflow:
  - `plan` / dry-run: discover matches and print intended actions
  - `apply`: perform sharing and asset merge operations
- Use a YAML config file for server URL, user API keys, and merge policy.
- Use exact album-name matching only.
- Do not use fuzzy matching or normalization-based matching.
- Do not delete source albums in the first version.
- Do not move asset ownership between users. The first version only merges album membership.
- Treat idempotency as a core requirement. Re-running should not duplicate work or break a partially merged album.
- Treat the configured `users` list as a priority order, not a single global owner.
- For any given album group, keep an existing shared-album owner as the canonical sharer when present; otherwise use the first configured user who actually has that album.
- Rename existing source albums with a configured old-source prefix, using `__old_zkqvtx__-` as the example, so they can be audited and deleted later if needed.
- Keep old-album cleanup as a separate CLI workflow from merge apply.
- Do not assume the first user must be a true Immich server admin for the merge flow itself, but prefer that when available because user lookup may be easier.

## Open decisions

- Whether to add structured result logs beyond console output
- Whether to add an album include/exclude list in config in addition to the current `--album` CLI limiter

## Surprises / risks

- The key API constraint is likely identity-scoped access: each user's API key will see and modify that user's library context, so the tool must switch user context correctly for every step.
- Sharing requires the recipient user's Immich identity, not just an API key. We need a reliable way to map configured users to Immich user IDs.
- We likely need each user's stable Immich identifier in the config, or enough information to discover it reliably from the API. The safest human-entered field is probably email/username plus API key.
- Duplicate album names within one user's own library will create ambiguity and must be surfaced instead of guessed.
- Some albums may already be shared, partially merged, or contain overlapping assets.
- Asset deduplication and album-membership deduplication are separate concerns. Even if Immich deduplicates uploads, we still need to avoid redundant add-to-album calls.
- Permissions may matter:
  - recipients likely need editor access, not viewer access
  - API key scopes may differ by Immich version
- Large libraries may require pagination, retries for transient failures, and rate-limit awareness.

## What must exist for this to work

- One Immich base URL
- One API key per participating user
- One human-recognizable identifier per participating user, preferably email or exact Immich username
- A way to resolve each configured user to their Immich user ID
- API support for album listing, album sharing, and adding assets to albums
- A merge policy for choosing the canonical album owner from the matched participants
- A dry-run report that lets us verify decisions before writing changes
- Logging or a result file so merges are auditable and rerunnable

## Proposed architecture

### 1. Configuration

One local config file, likely `config.yaml`, with:

- Immich server URL
- users:
  - display name
  - email or username
  - API key
  - optional explicit Immich user ID if discovery is unreliable
- matching rules:
  - exact album-name matching only
- merge rules:
  - canonical owner selection by configured user order
  - configured old-source album name prefix for retired source albums
- safety flags:
  - dry run default
  - stop on first error vs continue

The `users` list is an ordered priority list. For any matched album group, an existing shared-album owner wins; otherwise the first listed user present in that group becomes the canonical owner and main sharer.

### 2. Immich API layer

Small typed client wrapper around the required endpoints:

- current user lookup
- user lookup / directory lookup if available
- album list
- album details with asset IDs
- share album to users with permission level
- add assets to album

### 3. Discovery layer

- Fetch all albums for each configured user
- Group albums by exact name
- Keep only groups that appear in more than one user
- Skip fuzzy or approximate matches
- Flag ambiguous cases:
  - same user has multiple albums with the same exact name
  - missing user identity mapping

### 4. Planning layer

For each matching group:

- choose canonical owner, preferring an existing shared-album owner
- identify the canonical owner's target album
- identify source albums for all non-canonical participants
- identify recipient users
- determine whether the target album is already shared to each recipient
- determine which source assets are missing from the target album
- derive target `<old-prefix>` names for the retired source albums
- emit a merge plan

### 5. Apply layer

For each merge plan:

1. Ensure the canonical owner's existing album is shared to each recipient as editor.
2. Using each non-canonical source owner's API key, add that user's album assets to the target shared album.
3. Rename recipient-side source albums to the configured old-source prefix convention.
4. Record result, skipped items, and failures.

## To-do list

- [x] Initialize the project with `uv`
- [x] Choose Python version and base tooling
- [x] Create `pyproject.toml`
- [x] Add a CLI entry point
- [x] Define YAML config schema and validation
- [x] Implement minimal Immich API client
- [x] Implement per-user authentication test command
- [x] Implement current-user identity lookup from API key
- [x] Implement album discovery across configured users
- [x] Implement exact-name grouping
- [x] Implement ambiguity detection and reporting
- [x] Implement canonical owner selection with existing-sharer precedence and configured-order fallback
- [x] Implement old source album rename step
- [x] Implement album-sharing step
- [x] Implement add-assets step from each source-owner context
- [x] Implement dry-run output
- [x] Implement apply mode
- [x] Implement idempotency checks
- [x] Implement old-album cleanup mode
- [ ] Add structured logging and summary report
- [ ] Add tests with mocked API responses
- [ ] Test against a small real dataset before broad rollout
- [ ] Document operational runbook and rollback limits

## Execution order

### Phase 1: Scaffold

- Create the `uv` project
- Add dependencies only after deciding whether we want:
  - standard library + `httpx`
  - `pydantic` for config and API models
  - `rich` or plain text output

### Phase 2: Read-only discovery

- Prove API connectivity for each user
- List albums for each user
- Produce a report of same-named albums
- Resolve user IDs needed for sharing

### Phase 3: Safe merge engine

- Implement canonical owner selection with existing-sharer precedence
- Implement share checks and share action
- Implement source-owner add-assets action
- Make the run idempotent

### Phase 4: Hardening

- Add logging
- Add retry strategy for transient failures
- Add tests
- Add operator docs

## Acceptance criteria

The first usable version is done when:

- The tool can read config for multiple users.
- The tool treats configured user order as the fallback priority list, but keeps an existing shared-album owner when one is already present.
- The tool can print a dry-run report of album groups that exist across users.
- The tool can pick one canonical owner per group.
- The tool can plan renaming retired source albums to `<old-prefix><album-name>`.
- The tool can share that target album to the other users as editor.
- The tool can add each non-canonical participant's source album assets into the shared album.
- Re-running the tool does not create broken state or obvious duplication.
- The tool clearly reports ambiguous groups and skips them without guessing.

## Not in the first version

- Fuzzy album matching
- Automatic deletion of source albums
- Ownership transfer of assets
- Cross-server merges
- UI beyond the CLI

## Immediate next step

Run one narrow real merge with `--album` and `--execute`, inspect the resulting shared album plus renamed `old-` source albums, then decide whether to add structured logs before broader rollout.

## Required operator inputs

For the first version, the intended input file should contain:

- `server_url`
- ordered `users` list
- merge naming policy
- for each user:
  - `name`
  - `email` or `username`
  - `api_key`

Passwords should not be required if API-key authentication is sufficient for all needed endpoints. The tool should verify this early by calling the authenticated-user endpoint with each API key.

## Reference notes

The current Immich documentation indicates:

- local shared albums support adding users on the same instance
- shared users can add their own photos and videos to shared albums
- mobile album sync is user-specific and does not merge albums across users

That combination is the main reason this project should be feasible.
