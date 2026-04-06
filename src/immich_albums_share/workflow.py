"""Workflow functions for discovery, planning, and apply."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import replace

from immich_albums_share.immich_api import ImmichApiClientProtocol
from immich_albums_share.models import (
    AddAssetsAction,
    AlbumGroup,
    AlbumGroupMember,
    AlbumMergePlan,
    AppConfig,
    ApplyReport,
    CanonicalAlbumSelection,
    CleanupAlbumAction,
    CleanupReport,
    ConfiguredUser,
    PlanReport,
    RenameAlbumAction,
    ResolvedUser,
    ShareAlbumAction,
    SharingRole,
    UserAlbumCatalog,
    VerificationReport,
)

ProgressCallback = Callable[[str], None]


def resolve_configured_users(
    *,
    api_client: ImmichApiClientProtocol,
    config: AppConfig,
    configured_users: tuple[ConfiguredUser, ...],
    progress: ProgressCallback | None = None,
) -> tuple[ResolvedUser, ...]:
    """Resolve configured users into verified Immich identities."""

    resolved_users: list[ResolvedUser] = []
    for index, configured_user in enumerate(configured_users):
        _emit_progress(
            progress,
            f"Resolving user {index + 1}/{len(configured_users)}: {configured_user.name}",
        )
        resolved_user = api_client.resolve_current_user(
            server_url=config.server_url,
            configured_user=configured_user,
        )
        resolved_users.append(replace(resolved_user, config_order_index=index))
    return tuple(resolved_users)


def verify_users(
    *,
    api_client: ImmichApiClientProtocol,
    config: AppConfig,
    resolved_users: tuple[ResolvedUser, ...],
) -> VerificationReport:
    """Verify that each configured API key maps to the expected user."""

    del api_client

    warnings: list[str] = []
    seen_resolved_ids: set[str] = set()
    for user in resolved_users:
        configured_user = user.configured_user
        if (
            configured_user.immich_user_id is not None
            and configured_user.immich_user_id != user.resolved_user_id
        ):
            raise ValueError(
                f"Configured user '{configured_user.name}' expected Immich user ID "
                f"{configured_user.immich_user_id!r} but resolved {user.resolved_user_id!r}."
            )

        if configured_user.email is not None:
            if user.resolved_email is None:
                warnings.append(
                    f"Configured user '{configured_user.name}' provided an email, "
                    "but the API did not return one for verification."
                )
            elif configured_user.email.casefold() != user.resolved_email.casefold():
                raise ValueError(
                    f"Configured user '{configured_user.name}' expected email "
                    f"{configured_user.email!r} but resolved {user.resolved_email!r}."
                )

        if configured_user.username is not None and user.resolved_username is None:
            warnings.append(
                f"Configured user '{configured_user.name}' provided a username, "
                "but the API did not return a username field for verification."
            )

        if user.resolved_user_id in seen_resolved_ids:
            raise ValueError(
                "Multiple configured users resolved to the same Immich user ID "
                f"{user.resolved_user_id!r}."
            )
        seen_resolved_ids.add(user.resolved_user_id)

    return VerificationReport(
        config=config,
        resolved_users=resolved_users,
        warnings=tuple(warnings),
    )


def discover_user_albums(
    *,
    api_client: ImmichApiClientProtocol,
    config: AppConfig,
    resolved_users: tuple[ResolvedUser, ...],
    progress: ProgressCallback | None = None,
) -> tuple[UserAlbumCatalog, ...]:
    """Discover albums for each resolved user."""

    catalogs: list[UserAlbumCatalog] = []
    for user in resolved_users:
        _emit_progress(progress, f"Listing albums for {user.configured_user.name}")
        visible_albums = api_client.list_albums(
            server_url=config.server_url,
            acting_user=user,
        )
        owned_albums = tuple(
            sorted(
                (
                    album
                    for album in visible_albums
                    if album.owner_user_id == user.resolved_user_id
                ),
                key=lambda album: (album.album_name.casefold(), album.album_id),
            )
        )
        catalogs.append(UserAlbumCatalog(user=user, albums=owned_albums))
        _emit_progress(
            progress,
            f"Found {len(owned_albums)} owned album(s) for {user.configured_user.name}",
        )
    return tuple(catalogs)


def group_albums_by_name(
    *,
    config: AppConfig,
    catalogs: tuple[UserAlbumCatalog, ...],
) -> tuple[AlbumGroup, ...]:
    """Group albums across users using exact album-name matches."""

    grouped_members: dict[str, list[AlbumGroupMember]] = defaultdict(list)
    for catalog in catalogs:
        for album in catalog.albums:
            match_name = _logical_album_name(config, album.album_name)
            if not match_name:
                continue
            grouped_members[match_name].append(AlbumGroupMember(user=catalog.user, album=album))

    groups: list[AlbumGroup] = []
    for match_name, members in grouped_members.items():
        if len(members) < 2:
            continue
        ordered_members = tuple(
            sorted(
                members,
                key=lambda member: (
                    member.user.config_order_index,
                    member.album.album_name.casefold(),
                ),
            )
        )
        groups.append(
            AlbumGroup(
                match_name=match_name,
                display_name=match_name,
                members=ordered_members,
            )
        )

    return tuple(sorted(groups, key=lambda group: group.match_name.casefold()))


def select_canonical_album(
    *,
    config: AppConfig,
    group: AlbumGroup,
) -> CanonicalAlbumSelection:
    """Pick the canonical owner and classify target vs source albums."""

    members_by_user: dict[str, list[AlbumGroupMember]] = defaultdict(list)
    for member in group.members:
        members_by_user[member.user.resolved_user_id].append(member)

    current_members_by_user: dict[str, AlbumGroupMember | None] = {}
    old_members_by_user: dict[str, AlbumGroupMember | None] = {}
    for user_id, members in members_by_user.items():
        old_members = [
            member for member in members if _is_old_album(config, member.album.album_name)
        ]
        current_members = [
            member for member in members if not _is_old_album(config, member.album.album_name)
        ]

        if len(old_members) > 1 or len(current_members) > 1:
            joined_names = ", ".join(sorted(member.user.configured_user.name for member in members))
            raise ValueError(
                f"Album group {group.match_name!r} is ambiguous because multiple owned albums "
                f"exist for: {joined_names}."
            )

        current_members_by_user[user_id] = current_members[0] if current_members else None
        old_members_by_user[user_id] = old_members[0] if old_members else None

    shared_target_member = _find_existing_shared_target_member(
        current_members=tuple(
            member
            for member in current_members_by_user.values()
            if member is not None
        ),
        matched_user_ids=set(members_by_user),
        group_name=group.match_name,
    )
    if shared_target_member is not None:
        canonical_user = shared_target_member.user
    else:
        canonical_user = min(
            (members[0].user for members in members_by_user.values()),
            key=lambda user: user.config_order_index,
        )
    recipient_users = tuple(
        sorted(
            (
                members[0].user
                for user_id, members in members_by_user.items()
                if user_id != canonical_user.resolved_user_id
            ),
            key=lambda user: user.config_order_index,
        )
    )
    recipient_user_ids = {user.resolved_user_id for user in recipient_users}

    source_members: list[AlbumGroupMember] = []
    target_album_member: AlbumGroupMember | None = None
    any_old_members = any(member is not None for member in old_members_by_user.values())
    for user_id, members in members_by_user.items():
        old_member = old_members_by_user[user_id]
        current_member = current_members_by_user[user_id]

        if user_id == canonical_user.resolved_user_id:
            target_album_member, canonical_source = _classify_canonical_members(
                config=config,
                current_member=current_member,
                old_member=old_member,
                recipient_user_ids=recipient_user_ids,
                any_old_members=any_old_members,
                preferred_target_member=shared_target_member,
            )
            if canonical_source is not None:
                source_members.append(canonical_source)
            continue

        if int(old_member is not None) + int(current_member is not None) != 1:
            raise ValueError(
                f"Album group {group.match_name!r} is ambiguous for "
                f"{members[0].user.configured_user.name!r}."
            )
        source_member = old_member if old_member is not None else current_member
        if source_member is None:
            raise ValueError(
                f"Album group {group.match_name!r} is missing a source album for "
                f"{members[0].user.configured_user.name!r}."
            )
        source_members.append(source_member)

    if target_album_member is None:
        raise ValueError(
            f"Album group {group.match_name!r} has no canonical target album to share."
        )

    return CanonicalAlbumSelection(
        group=group,
        canonical_user=canonical_user,
        target_album_member=target_album_member,
        source_members=tuple(
            sorted(
                source_members,
                key=lambda member: (
                    member.user.config_order_index,
                    member.album.album_name.casefold(),
                    member.album.album_id,
                ),
            )
        ),
        recipient_users=recipient_users,
    )


def build_rename_source_actions(
    *,
    config: AppConfig,
    selection: CanonicalAlbumSelection,
) -> tuple[RenameAlbumAction, ...]:
    """Plan old-prefix renames for recipient source albums."""

    rename_actions: list[RenameAlbumAction] = []
    for source_member in selection.source_members:
        rename_actions.append(
            RenameAlbumAction(
                album_id=source_member.album.album_id,
                acting_user_id=source_member.user.resolved_user_id,
                target_album_name=_old_album_name(
                    config=config,
                    logical_name=selection.group.match_name,
                ),
            )
        )
    return tuple(rename_actions)


def build_share_actions(
    *,
    config: AppConfig,
    selection: CanonicalAlbumSelection,
) -> tuple[ShareAlbumAction, ...]:
    """Plan share actions from the canonical album owner to recipients."""

    del config
    granted_roles = {
        shared_user.user_id: shared_user.role
        for shared_user in selection.target_album_member.album.shared_with_users
    }
    share_actions: list[ShareAlbumAction] = []
    for recipient in selection.recipient_users:
        if granted_roles.get(recipient.resolved_user_id) is SharingRole.EDITOR:
            continue
        share_actions.append(
            ShareAlbumAction(
                album_id=selection.target_album_member.album.album_id,
                canonical_owner_user_id=selection.canonical_user.resolved_user_id,
                recipient_user_id=recipient.resolved_user_id,
                sharing_role=SharingRole.EDITOR,
            )
        )
    return tuple(share_actions)


def build_add_assets_actions(
    *,
    api_client: ImmichApiClientProtocol,
    config: AppConfig,
    selection: CanonicalAlbumSelection,
    progress: ProgressCallback | None = None,
) -> tuple[AddAssetsAction, ...]:
    """Plan source-owner add-assets actions for the canonical shared album."""

    target_album_id = selection.target_album_member.album.album_id
    _emit_progress(
        progress,
        "Fetching target assets for "
        f"{selection.group.match_name} from {selection.canonical_user.configured_user.name}",
    )
    canonical_asset_ids = set(
        api_client.list_album_asset_ids(
            server_url=config.server_url,
            acting_user=selection.canonical_user,
            album_id=target_album_id,
        )
    )

    add_assets_actions: list[AddAssetsAction] = []
    for source_member in selection.source_members:
        _emit_progress(
            progress,
            f"Comparing assets for {selection.group.match_name}: "
            f"{source_member.user.configured_user.name} -> "
            f"{selection.canonical_user.configured_user.name}",
        )
        source_asset_ids = api_client.list_album_asset_ids(
            server_url=config.server_url,
            acting_user=source_member.user,
            album_id=source_member.album.album_id,
        )
        missing_asset_ids = tuple(
            asset_id for asset_id in source_asset_ids if asset_id not in canonical_asset_ids
        )
        canonical_asset_ids.update(missing_asset_ids)
        add_assets_actions.append(
            AddAssetsAction(
                shared_album_id=target_album_id,
                acting_user_id=source_member.user.resolved_user_id,
                source_album_id=source_member.album.album_id,
                asset_ids_to_add=missing_asset_ids,
            )
        )

    return tuple(add_assets_actions)


def build_album_merge_plan(
    *,
    api_client: ImmichApiClientProtocol,
    config: AppConfig,
    group: AlbumGroup,
    progress: ProgressCallback | None = None,
) -> AlbumMergePlan:
    """Build rename, share, and add-assets work for one same-name album group."""

    selection = select_canonical_album(config=config, group=group)
    rename_source_actions = build_rename_source_actions(config=config, selection=selection)
    share_actions = build_share_actions(config=config, selection=selection)
    add_assets_actions = build_add_assets_actions(
        api_client=api_client,
        config=config,
        selection=selection,
        progress=progress,
    )

    warnings: list[str] = []

    return AlbumMergePlan(
        selection=selection,
        rename_source_actions=rename_source_actions,
        share_actions=share_actions,
        add_assets_actions=add_assets_actions,
        warnings=tuple(warnings),
    )


def build_plan_report(
    *,
    api_client: ImmichApiClientProtocol,
    config: AppConfig,
    resolved_users: tuple[ResolvedUser, ...],
    catalogs: tuple[UserAlbumCatalog, ...],
    target_album_name: str | None = None,
    progress: ProgressCallback | None = None,
) -> PlanReport:
    """Build the dry-run plan report across all grouped albums."""

    album_groups = group_albums_by_name(config=config, catalogs=catalogs)
    if target_album_name is not None:
        album_groups = tuple(
            group for group in album_groups if group.match_name == target_album_name
        )
    _emit_progress(progress, f"Grouped {len(album_groups)} candidate album match(es)")
    merge_plans: list[AlbumMergePlan] = []
    warnings: list[str] = []
    for index, group in enumerate(album_groups):
        _emit_progress(
            progress,
            f"Planning group {index + 1}/{len(album_groups)}: {group.match_name}",
        )
        try:
            merge_plan = build_album_merge_plan(
                api_client=api_client,
                config=config,
                group=group,
                progress=progress,
            )
        except ValueError as exc:
            warnings.append(str(exc))
            continue
        merge_plans.append(merge_plan)
        warnings.extend(merge_plan.warnings)

    return PlanReport(
        config=config,
        resolved_users=resolved_users,
        catalogs=catalogs,
        album_groups=album_groups,
        merge_plans=tuple(merge_plans),
        warnings=tuple(warnings),
    )


def apply_plan(
    *,
    api_client: ImmichApiClientProtocol,
    config: AppConfig,
    plan_report: PlanReport,
    progress: ProgressCallback | None = None,
) -> ApplyReport:
    """Execute the create/share/add-assets/rename actions from a validated plan."""

    if config.safety.dry_run:
        return ApplyReport(
            plan_report=plan_report,
            warnings=("Dry-run is enabled; no changes were applied.",),
        )

    completed_steps: list[str] = []
    warnings: list[str] = list(plan_report.warnings)
    for index, merge_plan in enumerate(plan_report.merge_plans):
        _emit_progress(
            progress,
            f"Applying group {index + 1}/{len(plan_report.merge_plans)}: "
            f"{merge_plan.selection.group.match_name}",
        )
        canonical_user = merge_plan.selection.canonical_user
        target_album_id = merge_plan.selection.target_album_member.album.album_id
        source_lookup = {
            member.user.resolved_user_id: member for member in merge_plan.selection.source_members
        }

        for share_action in merge_plan.share_actions:
            _emit_progress(
                progress,
                f"Sharing album {target_album_id} to {share_action.recipient_user_id} "
                f"as {share_action.sharing_role.value}",
            )
            api_client.share_album(
                server_url=config.server_url,
                acting_user=canonical_user,
                album_id=target_album_id,
                recipient_user_id=share_action.recipient_user_id,
                sharing_role=share_action.sharing_role,
            )
            completed_steps.append(
                f"Shared {target_album_id} to {share_action.recipient_user_id} "
                f"as {share_action.sharing_role.value}."
            )

        for add_assets_action in merge_plan.add_assets_actions:
            if not add_assets_action.asset_ids_to_add:
                continue
            acting_user = source_lookup[add_assets_action.acting_user_id].user
            _emit_progress(
                progress,
                f"Adding {len(add_assets_action.asset_ids_to_add)} asset(s) from "
                f"{acting_user.configured_user.name} into {target_album_id}",
            )
            api_client.add_assets_to_album(
                server_url=config.server_url,
                acting_user=acting_user,
                album_id=target_album_id,
                asset_ids=add_assets_action.asset_ids_to_add,
            )
            completed_steps.append(
                f"Added {len(add_assets_action.asset_ids_to_add)} asset(s) from "
                f"{add_assets_action.source_album_id} into {target_album_id}."
            )

        for rename_action in merge_plan.rename_source_actions:
            if rename_action.acting_user_id == canonical_user.resolved_user_id:
                continue
            acting_user = source_lookup[rename_action.acting_user_id].user
            current_album = source_lookup[rename_action.acting_user_id].album
            if current_album.album_name == rename_action.target_album_name:
                continue
            _emit_progress(
                progress,
                f"Renaming old source album {current_album.album_id} to "
                f"{rename_action.target_album_name}",
            )
            api_client.rename_album(
                server_url=config.server_url,
                acting_user=acting_user,
                album_id=rename_action.album_id,
                new_name=rename_action.target_album_name,
            )
            completed_steps.append(
                f"Renamed old source album {current_album.album_id} to "
                f"{rename_action.target_album_name!r}."
            )

    return ApplyReport(
        plan_report=plan_report,
        completed_steps=tuple(completed_steps),
        warnings=tuple(warnings),
    )


def build_cleanup_report(
    *,
    config: AppConfig,
    resolved_users: tuple[ResolvedUser, ...],
    catalogs: tuple[UserAlbumCatalog, ...],
    progress: ProgressCallback | None = None,
) -> CleanupReport:
    """Build a dry-run cleanup report for owned old-prefix albums."""

    delete_actions: list[CleanupAlbumAction] = []
    _emit_progress(progress, "Scanning owned albums for old-prefix cleanup candidates")
    for catalog in catalogs:
        for album in catalog.albums:
            if not album.album_name.startswith(config.merge.old_album_prefix):
                continue
            delete_actions.append(
                CleanupAlbumAction(
                    album_id=album.album_id,
                    acting_user_id=catalog.user.resolved_user_id,
                    album_name=album.album_name,
                )
            )

    ordered_actions = tuple(
        sorted(
            delete_actions,
            key=lambda action: (action.album_name.casefold(), action.album_id),
        )
    )
    return CleanupReport(
        config=config,
        resolved_users=resolved_users,
        catalogs=catalogs,
        delete_actions=ordered_actions,
    )


def apply_cleanup(
    *,
    api_client: ImmichApiClientProtocol,
    config: AppConfig,
    cleanup_report: CleanupReport,
    progress: ProgressCallback | None = None,
) -> CleanupReport:
    """Delete old-prefix albums listed in a cleanup report."""

    if config.safety.dry_run:
        return CleanupReport(
            config=cleanup_report.config,
            resolved_users=cleanup_report.resolved_users,
            catalogs=cleanup_report.catalogs,
            delete_actions=cleanup_report.delete_actions,
            warnings=("Dry-run is enabled; no old albums were deleted.",),
        )

    users_by_id = {
        user.resolved_user_id: user for user in cleanup_report.resolved_users
    }
    completed_steps: list[str] = []
    for action in cleanup_report.delete_actions:
        acting_user = users_by_id[action.acting_user_id]
        _emit_progress(
            progress,
            f"Deleting old album {action.album_name} ({action.album_id}) "
            f"owned by {acting_user.configured_user.name}",
        )
        api_client.delete_album(
            server_url=config.server_url,
            acting_user=acting_user,
            album_id=action.album_id,
        )
        completed_steps.append(f"Deleted {action.album_name!r} ({action.album_id}).")

    return CleanupReport(
        config=cleanup_report.config,
        resolved_users=cleanup_report.resolved_users,
        catalogs=cleanup_report.catalogs,
        delete_actions=cleanup_report.delete_actions,
        completed_steps=tuple(completed_steps),
    )


def _duplicate_group_users(group: AlbumGroup) -> tuple[str, ...]:
    counts: dict[str, int] = defaultdict(int)
    names: dict[str, str] = {}
    for member in group.members:
        counts[member.user.resolved_user_id] += 1
        names[member.user.resolved_user_id] = member.user.configured_user.name
    return tuple(sorted(names[user_id] for user_id, count in counts.items() if count > 1))


def _logical_album_name(config: AppConfig, album_name: str) -> str:
    prefix = config.merge.old_album_prefix
    if album_name.startswith(prefix):
        return album_name[len(prefix) :]
    return album_name


def _old_album_name(*, config: AppConfig, logical_name: str) -> str:
    return f"{config.merge.old_album_prefix}{logical_name}"


def _is_old_album(config: AppConfig, album_name: str) -> bool:
    return album_name.startswith(config.merge.old_album_prefix)


def _classify_canonical_members(
    *,
    config: AppConfig,
    current_member: AlbumGroupMember | None,
    old_member: AlbumGroupMember | None,
    recipient_user_ids: set[str],
    any_old_members: bool,
    preferred_target_member: AlbumGroupMember | None,
) -> tuple[AlbumGroupMember | None, AlbumGroupMember | None]:
    if preferred_target_member is not None:
        if (
            current_member is None
            or current_member.album.album_id != preferred_target_member.album.album_id
        ):
            raise ValueError(
                f"Album group {preferred_target_member.album.album_name!r} has conflicting "
                "canonical target detection."
            )
        return current_member, old_member
    if current_member is None:
        raise ValueError("Canonical user does not have an existing album to share.")
    del config, recipient_user_ids, any_old_members
    return current_member, old_member


def _find_existing_shared_target_member(
    *,
    current_members: tuple[AlbumGroupMember, ...],
    matched_user_ids: set[str],
    group_name: str,
) -> AlbumGroupMember | None:
    candidates = tuple(
        member
        for member in current_members
        if any(
            shared_user.user_id in matched_user_ids
            and shared_user.user_id != member.user.resolved_user_id
            for shared_user in member.album.shared_with_users
        )
    )
    if not candidates:
        return None
    if len(candidates) > 1:
        candidate_names = ", ".join(
            sorted(candidate.user.configured_user.name for candidate in candidates)
        )
        raise ValueError(
            f"Album group {group_name!r} is ambiguous because multiple already-shared "
            f"albums exist for: {candidate_names}."
        )
    return candidates[0]


def _emit_progress(progress: ProgressCallback | None, message: str) -> None:
    if progress is not None:
        progress(message)
