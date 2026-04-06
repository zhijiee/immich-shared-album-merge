"""Domain models for the planned Immich album-reconciliation workflow."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path


class CommandName(StrEnum):
    """Supported top-level CLI commands."""

    PLAN = "plan"
    APPLY = "apply"
    CLEANUP = "cleanup"
    VERIFY = "verify"


class SharingRole(StrEnum):
    """Target role to grant when sharing an album."""

    VIEWER = "viewer"
    EDITOR = "editor"


class CanonicalAlbumPolicy(StrEnum):
    """How to choose the canonical sharer inside one matched album group."""

    CONFIG_ORDER = "config_order"


class AlbumNameMatchPolicy(StrEnum):
    """How album names are compared across users."""

    EXACT = "exact"


@dataclass(frozen=True, slots=True)
class MatchingRules:
    """Rules that control album-name matching."""

    album_name_match_policy: AlbumNameMatchPolicy


@dataclass(frozen=True, slots=True)
class MergeRules:
    """Policy that controls canonical selection and old-source naming."""

    canonical_album_policy: CanonicalAlbumPolicy
    old_album_prefix: str


@dataclass(frozen=True, slots=True)
class SafetyRules:
    """Flags that shape dry-run and error handling behavior."""

    dry_run: bool
    continue_on_error: bool


@dataclass(frozen=True, slots=True)
class ConfiguredUser:
    """Operator-provided identity and authentication details."""

    name: str
    email: str | None
    username: str | None
    api_key: str
    immich_user_id: str | None = None


@dataclass(frozen=True, slots=True)
class AppConfig:
    """Top-level configuration loaded from YAML."""

    config_path: Path
    server_url: str
    users: tuple[ConfiguredUser, ...]
    matching: MatchingRules
    merge: MergeRules
    safety: SafetyRules


@dataclass(frozen=True, slots=True)
class CommandOptions:
    """Common CLI options shared by all commands."""

    command_name: CommandName
    config_path: Path
    dry_run_override: bool | None
    target_album_name: str | None
    verbose: bool


@dataclass(frozen=True, slots=True)
class ResolvedUser:
    """Configured user after verifying the API key against Immich."""

    configured_user: ConfiguredUser
    resolved_user_id: str
    resolved_email: str | None
    resolved_username: str | None
    config_order_index: int


@dataclass(frozen=True, slots=True)
class AlbumSummary:
    """Minimal album metadata needed for grouping and selection."""

    album_id: str
    album_name: str
    owner_user_id: str
    asset_count: int
    is_shared: bool
    shared_with_users: tuple[SharedAlbumUser, ...] = ()


@dataclass(frozen=True, slots=True)
class SharedAlbumUser:
    """Shared-user access currently granted on an album."""

    user_id: str
    role: SharingRole


@dataclass(frozen=True, slots=True)
class UserAlbumCatalog:
    """Album inventory discovered for a single resolved user."""

    user: ResolvedUser
    albums: tuple[AlbumSummary, ...]


@dataclass(frozen=True, slots=True)
class AlbumGroupMember:
    """One user's album inside a same-name candidate group."""

    user: ResolvedUser
    album: AlbumSummary


@dataclass(frozen=True, slots=True)
class AlbumGroup:
    """Albums grouped by a shared exact-match name."""

    match_name: str
    display_name: str
    members: tuple[AlbumGroupMember, ...]


@dataclass(frozen=True, slots=True)
class CanonicalAlbumSelection:
    """Choice of the canonical owner, target album, and source albums."""

    group: AlbumGroup
    canonical_user: ResolvedUser
    target_album_member: AlbumGroupMember
    source_members: tuple[AlbumGroupMember, ...]
    recipient_users: tuple[ResolvedUser, ...]


@dataclass(frozen=True, slots=True)
class ShareAlbumAction:
    """Planned share operation from the canonical owner to a recipient."""

    album_id: str
    canonical_owner_user_id: str
    recipient_user_id: str
    sharing_role: SharingRole


@dataclass(frozen=True, slots=True)
class AddAssetsAction:
    """Planned add-assets operation executed in source-owner context."""

    shared_album_id: str
    acting_user_id: str
    source_album_id: str
    asset_ids_to_add: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RenameAlbumAction:
    """Planned rename of an old source album for later cleanup."""

    album_id: str
    acting_user_id: str
    target_album_name: str


@dataclass(frozen=True, slots=True)
class AlbumMergePlan:
    """Complete planned work for one same-name album group."""

    selection: CanonicalAlbumSelection
    rename_source_actions: tuple[RenameAlbumAction, ...]
    share_actions: tuple[ShareAlbumAction, ...]
    add_assets_actions: tuple[AddAssetsAction, ...]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PlanReport:
    """Read-only plan output for discovery and operator review."""

    config: AppConfig
    resolved_users: tuple[ResolvedUser, ...]
    catalogs: tuple[UserAlbumCatalog, ...]
    album_groups: tuple[AlbumGroup, ...]
    merge_plans: tuple[AlbumMergePlan, ...]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class VerificationReport:
    """Authentication and identity verification output."""

    config: AppConfig
    resolved_users: tuple[ResolvedUser, ...]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ApplyReport:
    """Execution result placeholder for the future apply workflow."""

    plan_report: PlanReport
    completed_steps: tuple[str, ...] = field(default_factory=tuple)
    warnings: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class CleanupAlbumAction:
    """Planned deletion of an owned old-prefix album."""

    album_id: str
    acting_user_id: str
    album_name: str


@dataclass(frozen=True, slots=True)
class CleanupReport:
    """Dry-run or execution report for old-album cleanup."""

    config: AppConfig
    resolved_users: tuple[ResolvedUser, ...]
    catalogs: tuple[UserAlbumCatalog, ...]
    delete_actions: tuple[CleanupAlbumAction, ...]
    completed_steps: tuple[str, ...] = field(default_factory=tuple)
    warnings: tuple[str, ...] = field(default_factory=tuple)
