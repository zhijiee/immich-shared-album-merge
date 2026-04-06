"""YAML config loading and validation for the album-reconciliation scaffold."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

import yaml

from immich_albums_share.models import (
    AlbumNameMatchPolicy,
    AppConfig,
    CanonicalAlbumPolicy,
    ConfiguredUser,
    MatchingRules,
    MergeRules,
    SafetyRules,
)

_DEFAULT_MATCHING = MatchingRules(album_name_match_policy=AlbumNameMatchPolicy.EXACT)
_DEFAULT_MERGE = MergeRules(
    canonical_album_policy=CanonicalAlbumPolicy.CONFIG_ORDER,
    old_album_prefix="old-",
)
_DEFAULT_SAFETY = SafetyRules(
    dry_run=True,
    continue_on_error=False,
)


def load_config(config_path: Path) -> AppConfig:
    """Load, parse, and validate the operator-provided YAML config."""

    raw_config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    root = _require_mapping(raw_config, "config")
    config = AppConfig(
        config_path=config_path,
        server_url=_require_non_empty_string(root.get("server_url"), field_name="server_url"),
        users=_parse_users(root.get("users")),
        matching=_parse_matching(root.get("matching")),
        merge=_parse_merge(root.get("merge")),
        safety=_parse_safety(root.get("safety")),
    )
    validate_config(config)
    return config


def validate_config(config: AppConfig) -> None:
    """Validate cross-field assumptions after loading the YAML config."""

    if len(config.users) < 2:
        raise ValueError("Config must contain at least two users to reconcile albums.")

    if config.matching.album_name_match_policy is not AlbumNameMatchPolicy.EXACT:
        raise ValueError("Only exact album-name matching is supported by this scaffold.")

    if config.merge.canonical_album_policy is not CanonicalAlbumPolicy.CONFIG_ORDER:
        raise ValueError("Canonical album selection must follow configured user order.")

    seen_names: set[str] = set()
    seen_identifiers: set[tuple[str, str]] = set()
    for user in config.users:
        if user.name in seen_names:
            raise ValueError(f"Configured user name '{user.name}' is duplicated.")
        seen_names.add(user.name)

        identifier = _configured_user_identifier(user)
        identifier_key = (identifier[0], identifier[1].casefold())
        if identifier_key in seen_identifiers:
            raise ValueError(
                "Configured user identifiers must be unique. "
                f"Duplicate value for {identifier[0]!r}: {identifier[1]!r}."
            )
        seen_identifiers.add(identifier_key)


def _parse_users(raw_users: object) -> tuple[ConfiguredUser, ...]:
    user_items = _require_sequence(raw_users, field_name="users")
    users: list[ConfiguredUser] = []
    for index, raw_user in enumerate(user_items):
        user_mapping = _require_mapping(raw_user, f"users[{index}]")
        users.append(
            ConfiguredUser(
                name=_require_non_empty_string(
                    user_mapping.get("name"),
                    field_name=f"users[{index}].name",
                ),
                email=_optional_string(
                    user_mapping.get("email"),
                    field_name=f"users[{index}].email",
                ),
                username=_optional_string(
                    user_mapping.get("username"),
                    field_name=f"users[{index}].username",
                ),
                api_key=_require_non_empty_string(
                    user_mapping.get("api_key"),
                    field_name=f"users[{index}].api_key",
                ),
                immich_user_id=_optional_string(
                    user_mapping.get("immich_user_id"),
                    field_name=f"users[{index}].immich_user_id",
                ),
            )
        )
    return tuple(users)


def _parse_matching(raw_matching: object) -> MatchingRules:
    if raw_matching is None:
        return _DEFAULT_MATCHING

    matching_mapping = _require_mapping(raw_matching, "matching")
    return MatchingRules(
        album_name_match_policy=AlbumNameMatchPolicy(
            _require_non_empty_string(
                matching_mapping.get("album_name_match_policy"),
                field_name="matching.album_name_match_policy",
            )
        )
    )


def _parse_merge(raw_merge: object) -> MergeRules:
    if raw_merge is None:
        return _DEFAULT_MERGE

    merge_mapping = _require_mapping(raw_merge, "merge")
    return MergeRules(
        canonical_album_policy=CanonicalAlbumPolicy(
            _require_non_empty_string(
                merge_mapping.get("canonical_album_policy"),
                field_name="merge.canonical_album_policy",
            )
        ),
        old_album_prefix=_require_non_empty_string(
            merge_mapping.get(
                "old_album_prefix",
                merge_mapping.get("merged_album_prefix"),
            ),
            field_name="merge.old_album_prefix",
        ),
    )


def _parse_safety(raw_safety: object) -> SafetyRules:
    if raw_safety is None:
        return _DEFAULT_SAFETY

    safety_mapping = _require_mapping(raw_safety, "safety")
    return SafetyRules(
        dry_run=_require_bool(safety_mapping.get("dry_run"), field_name="safety.dry_run"),
        continue_on_error=_require_bool(
            safety_mapping.get("continue_on_error"),
            field_name="safety.continue_on_error",
        ),
    )


def _configured_user_identifier(user: ConfiguredUser) -> tuple[str, str]:
    if user.immich_user_id is not None:
        return ("immich_user_id", user.immich_user_id)
    if user.email is not None:
        return ("email", user.email)
    if user.username is not None:
        return ("username", user.username)
    raise ValueError(
        f"Configured user '{user.name}' must provide one of: immich_user_id, email, username."
    )


def _require_mapping(value: object, field_name: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ValueError(f"Expected {field_name} to be a mapping.")
    return value


def _require_sequence(value: object, field_name: str) -> Sequence[object]:
    if not isinstance(value, Sequence) or isinstance(value, str | bytes):
        raise ValueError(f"Expected {field_name} to be a sequence.")
    return value


def _require_non_empty_string(value: object, *, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"Expected {field_name} to be a string.")
    trimmed_value = value.strip()
    if not trimmed_value:
        raise ValueError(f"Expected {field_name} to be a non-empty string.")
    return trimmed_value


def _optional_string(value: object, *, field_name: str) -> str | None:
    if value is None:
        return None
    return _require_non_empty_string(value, field_name=field_name)


def _require_bool(value: object, *, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"Expected {field_name} to be a boolean.")
    return value
