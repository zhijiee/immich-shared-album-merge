"""Command-line entry point for the application."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path

from immich_albums_share.config import load_config
from immich_albums_share.immich_api import ImmichApiClient, ImmichApiError
from immich_albums_share.models import (
    AlbumMergePlan,
    AppConfig,
    ApplyReport,
    CleanupReport,
    CommandName,
    CommandOptions,
    PlanReport,
    VerificationReport,
)
from immich_albums_share.workflow import (
    apply_cleanup,
    apply_plan,
    build_cleanup_report,
    build_plan_report,
    discover_user_albums,
    resolve_configured_users,
    verify_users,
)


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI parser for the supported subcommands."""

    parser = argparse.ArgumentParser(prog="immich-shared-album-merge")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command_name, help_text in (
        (CommandName.VERIFY, "Verify configured users and preview ownership/add counts."),
        (CommandName.PLAN, "Build a dry-run merge plan."),
        (CommandName.APPLY, "Apply a previously reviewed merge plan."),
        (CommandName.CLEANUP, "Delete owned albums whose names start with the old prefix."),
    ):
        subparser = subparsers.add_parser(command_name.value, help=help_text)
        _add_common_arguments(
            subparser,
            include_album_filter=command_name is not CommandName.CLEANUP,
        )
    return parser


def parse_command_options(argv: Sequence[str] | None = None) -> CommandOptions:
    """Parse command-line arguments into a typed command options object."""

    parser = build_parser()
    namespace = parser.parse_args(argv)
    return CommandOptions(
        command_name=CommandName(namespace.command),
        config_path=namespace.config,
        dry_run_override=namespace.dry_run_override,
        target_album_name=getattr(namespace, "target_album_name", None),
        verbose=namespace.verbose,
    )


def run_verify(options: CommandOptions) -> int:
    """Run the verification command."""

    config = _load_effective_config(options)
    api_client = ImmichApiClient()
    progress = _make_progress_reporter(options)
    resolved_users = resolve_configured_users(
        api_client=api_client,
        config=config,
        configured_users=config.users,
        progress=progress,
    )
    verification_report = verify_users(
        api_client=api_client,
        config=config,
        resolved_users=resolved_users,
    )
    catalogs = discover_user_albums(
        api_client=api_client,
        config=config,
        resolved_users=resolved_users,
        progress=progress,
    )
    plan_report = build_plan_report(
        api_client=api_client,
        config=config,
        resolved_users=resolved_users,
        catalogs=catalogs,
        target_album_name=options.target_album_name,
        progress=progress,
    )
    plan_report = _filter_plan_report(plan_report, options)
    print(render_verification_report(verification_report))
    print()
    print(render_merge_preview(plan_report))
    return 0


def run_plan(options: CommandOptions) -> int:
    """Run the dry-run planning command."""

    config = _load_effective_config(options)
    api_client = ImmichApiClient()
    progress = _make_progress_reporter(options)
    resolved_users = resolve_configured_users(
        api_client=api_client,
        config=config,
        configured_users=config.users,
        progress=progress,
    )
    verification_report = verify_users(
        api_client=api_client,
        config=config,
        resolved_users=resolved_users,
    )
    catalogs = discover_user_albums(
        api_client=api_client,
        config=config,
        resolved_users=resolved_users,
        progress=progress,
    )
    plan_report = build_plan_report(
        api_client=api_client,
        config=config,
        resolved_users=resolved_users,
        catalogs=catalogs,
        target_album_name=options.target_album_name,
        progress=progress,
    )
    plan_report = _filter_plan_report(plan_report, options)
    print(render_verification_report(verification_report))
    print()
    print(render_plan_report(plan_report))
    return 0


def run_apply(options: CommandOptions) -> int:
    """Run the apply command."""

    config = _load_effective_config(options)
    api_client = ImmichApiClient()
    progress = _make_progress_reporter(options)
    resolved_users = resolve_configured_users(
        api_client=api_client,
        config=config,
        configured_users=config.users,
        progress=progress,
    )
    verification_report = verify_users(
        api_client=api_client,
        config=config,
        resolved_users=resolved_users,
    )
    catalogs = discover_user_albums(
        api_client=api_client,
        config=config,
        resolved_users=resolved_users,
        progress=progress,
    )
    plan_report = build_plan_report(
        api_client=api_client,
        config=config,
        resolved_users=resolved_users,
        catalogs=catalogs,
        target_album_name=options.target_album_name,
        progress=progress,
    )
    plan_report = _filter_plan_report(plan_report, options)
    apply_report = apply_plan(
        api_client=api_client,
        config=config,
        plan_report=plan_report,
        progress=progress,
    )
    print(render_verification_report(verification_report))
    print()
    print(render_plan_report(plan_report))
    print()
    print(render_apply_report(apply_report))
    return 0


def run_cleanup(options: CommandOptions) -> int:
    """Run the old-album cleanup command."""

    config = _load_effective_config(options)
    api_client = ImmichApiClient()
    progress = _make_progress_reporter(options)
    resolved_users = resolve_configured_users(
        api_client=api_client,
        config=config,
        configured_users=config.users,
        progress=progress,
    )
    verification_report = verify_users(
        api_client=api_client,
        config=config,
        resolved_users=resolved_users,
    )
    catalogs = discover_user_albums(
        api_client=api_client,
        config=config,
        resolved_users=resolved_users,
        progress=progress,
    )
    cleanup_report = build_cleanup_report(
        config=config,
        resolved_users=resolved_users,
        catalogs=catalogs,
        progress=progress,
    )
    applied_cleanup_report = apply_cleanup(
        api_client=api_client,
        config=config,
        cleanup_report=cleanup_report,
        progress=progress,
    )
    print(render_verification_report(verification_report))
    print()
    print(render_cleanup_report(applied_cleanup_report))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Dispatch the CLI command."""

    options = parse_command_options(argv)
    try:
        if options.command_name is CommandName.VERIFY:
            return run_verify(options)
        if options.command_name is CommandName.PLAN:
            return run_plan(options)
        if options.command_name is CommandName.APPLY:
            return run_apply(options)
        return run_cleanup(options)
    except (ImmichApiError, ValueError, OSError) as exc:
        print(f"Error: {exc}")
        return 1


def render_verification_report(report: VerificationReport) -> str:
    """Render the verification report as plain text."""

    lines = [
        "Verification",
        f"Server: {report.config.server_url}",
        f"Users verified: {len(report.resolved_users)}",
    ]
    for user in report.resolved_users:
        lines.append(
            f"- {user.configured_user.name}: {user.resolved_email or user.resolved_user_id} "
            f"(user_id={user.resolved_user_id})"
        )
    if report.warnings:
        lines.append("Warnings:")
        for warning in report.warnings:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def render_plan_report(report: PlanReport) -> str:
    """Render the dry-run plan report as plain text."""

    lines = [
        "Plan",
        f"Dry run: {report.config.safety.dry_run}",
        f"Users: {len(report.resolved_users)}",
        f"Owned albums discovered: {sum(len(catalog.albums) for catalog in report.catalogs)}",
        f"Album groups: {len(report.album_groups)}",
        f"Merge plans: {len(report.merge_plans)}",
    ]
    for catalog in report.catalogs:
        lines.append(
            f"- {catalog.user.configured_user.name}: {len(catalog.albums)} owned album(s)"
        )

    for merge_plan in report.merge_plans:
        owner_name = merge_plan.selection.canonical_user.configured_user.name
        lines.append(
            f"* {merge_plan.selection.group.match_name}: "
            f"owner={owner_name} "
            f"(target={merge_plan.selection.group.match_name!r})"
        )
        if not merge_plan.selection.recipient_users:
            lines.append("  recipients: none")
        else:
            recipient_names = ", ".join(
                recipient.configured_user.name for recipient in merge_plan.selection.recipient_users
            )
            lines.append(f"  recipients: {recipient_names}")

        if merge_plan.share_actions:
            lines.append(f"  share actions: {len(merge_plan.share_actions)}")
        else:
            lines.append("  share actions: 0 (already shared)")

        recipient_names_by_id = {
            user.resolved_user_id: user.configured_user.name
            for user in merge_plan.selection.recipient_users
        }
        add_counts = []
        for add_action in merge_plan.add_assets_actions:
            source_name = (
                merge_plan.selection.canonical_user.configured_user.name
                if add_action.acting_user_id == merge_plan.selection.canonical_user.resolved_user_id
                else recipient_names_by_id[add_action.acting_user_id]
            )
            add_counts.append(f"{source_name}={len(add_action.asset_ids_to_add)}")
        lines.append(f"  add-assets actions: {', '.join(add_counts) if add_counts else 'none'}")
        if merge_plan.rename_source_actions:
            rename_counts = []
            for rename_action in merge_plan.rename_source_actions:
                source_name = (
                    merge_plan.selection.canonical_user.configured_user.name
                    if rename_action.acting_user_id
                    == merge_plan.selection.canonical_user.resolved_user_id
                    else recipient_names_by_id[rename_action.acting_user_id]
                )
                rename_counts.append(
                    f"{source_name}->{rename_action.target_album_name!r}"
                )
            lines.append(f"  old-album renames: {', '.join(rename_counts)}")

    if report.warnings:
        lines.append("Warnings:")
        for warning in report.warnings:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def render_apply_report(report: ApplyReport) -> str:
    """Render the apply report as plain text."""

    lines = ["Apply"]
    if report.completed_steps:
        lines.append(f"Completed steps: {len(report.completed_steps)}")
        for step in report.completed_steps:
            lines.append(f"- {step}")
    else:
        lines.append("Completed steps: 0")
    if report.warnings:
        lines.append("Warnings:")
        for warning in report.warnings:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def render_merge_preview(report: PlanReport) -> str:
    """Render a concise verification-time preview of ownership and add counts."""

    lines = [
        "Merge Preview",
        f"Album groups ready to merge: {len(report.merge_plans)}",
    ]
    for merge_plan in report.merge_plans:
        owner_name = merge_plan.selection.canonical_user.configured_user.name
        contribution_parts: list[str] = []
        for action in merge_plan.add_assets_actions:
            contribution_parts.append(
                f"{_display_source_name(merge_plan, action.acting_user_id)} adds "
                f"{len(action.asset_ids_to_add)}"
            )
        if contribution_parts:
            contributions = ", ".join(contribution_parts)
        else:
            contributions = "no recipient additions"
        lines.append(
            f"- {merge_plan.selection.group.match_name}: owner={owner_name}; {contributions}"
        )
    if report.warnings:
        lines.append("Warnings:")
        for warning in report.warnings:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def render_cleanup_report(report: CleanupReport) -> str:
    """Render the cleanup report as plain text."""

    user_names = {
        user.resolved_user_id: user.configured_user.name for user in report.resolved_users
    }
    lines = [
        "Cleanup",
        f"Dry run: {report.config.safety.dry_run}",
        f"Old albums found: {len(report.delete_actions)}",
    ]
    for action in report.delete_actions:
        owner_name = user_names[action.acting_user_id]
        lines.append(f"- owner={owner_name}: delete {action.album_name!r} ({action.album_id})")
    if report.completed_steps:
        lines.append("Completed:")
        for step in report.completed_steps:
            lines.append(f"- {step}")
    if report.warnings:
        lines.append("Warnings:")
        for warning in report.warnings:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def _load_effective_config(options: CommandOptions) -> AppConfig:
    config = load_config(options.config_path)
    if options.dry_run_override is None:
        return config
    return replace(
        config,
        safety=replace(config.safety, dry_run=options.dry_run_override),
    )


def _add_common_arguments(
    parser: argparse.ArgumentParser,
    *,
    include_album_filter: bool,
) -> None:
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config.yaml"),
        help="Path to the YAML config file.",
    )
    dry_run_group = parser.add_mutually_exclusive_group()
    dry_run_group.add_argument(
        "--dry-run",
        dest="dry_run_override",
        action="store_const",
        const=True,
        default=None,
        help="Force dry-run behavior for this invocation.",
    )
    dry_run_group.add_argument(
        "--execute",
        dest="dry_run_override",
        action="store_const",
        const=False,
        help="Override config and allow write operations for this invocation.",
    )
    if include_album_filter:
        parser.add_argument(
            "--album",
            dest="target_album_name",
            help="Limit verify/plan/apply to one exact logical album group name.",
        )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print progress updates while the command is running.",
    )


def _filter_plan_report(report: PlanReport, options: CommandOptions) -> PlanReport:
    target_album_name = options.target_album_name
    if target_album_name is None:
        return report

    filtered_groups = tuple(
        group for group in report.album_groups if group.match_name == target_album_name
    )
    filtered_merge_plans = tuple(
        merge_plan
        for merge_plan in report.merge_plans
        if merge_plan.selection.group.match_name == target_album_name
    )
    if not filtered_groups and not filtered_merge_plans:
        raise ValueError(
            f"No merge group found for exact album name {target_album_name!r}."
        )
    return replace(
        report,
        album_groups=filtered_groups,
        merge_plans=filtered_merge_plans,
    )


def _make_progress_reporter(
    options: CommandOptions,
) -> Callable[[str], None] | None:
    if not options.verbose:
        return None

    def report(message: str) -> None:
        print(f"[progress] {message}", file=sys.stderr, flush=True)

    return report


def _display_source_name(merge_plan: AlbumMergePlan, acting_user_id: str) -> str:
    selection = merge_plan.selection
    if acting_user_id == selection.canonical_user.resolved_user_id:
        return selection.canonical_user.configured_user.name
    for recipient in selection.recipient_users:
        if recipient.resolved_user_id == acting_user_id:
            return recipient.configured_user.name
    raise ValueError(f"Unknown acting user ID {acting_user_id!r}.")
