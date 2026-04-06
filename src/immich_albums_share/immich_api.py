"""Immich API contracts and client methods."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Protocol
from urllib import error, request

from immich_albums_share.models import (
    AlbumSummary,
    ConfiguredUser,
    ResolvedUser,
    SharedAlbumUser,
    SharingRole,
)


class ImmichApiError(RuntimeError):
    """Raised when an Immich API request fails."""


class ImmichApiClientProtocol(Protocol):
    """Behavior required from the eventual Immich API client."""

    def resolve_current_user(
        self,
        *,
        server_url: str,
        configured_user: ConfiguredUser,
    ) -> ResolvedUser:
        """Resolve the identity behind a provided API key."""

    def list_albums(
        self,
        *,
        server_url: str,
        acting_user: ResolvedUser,
    ) -> tuple[AlbumSummary, ...]:
        """List albums visible to the acting user."""

    def list_album_asset_ids(
        self,
        *,
        server_url: str,
        acting_user: ResolvedUser,
        album_id: str,
    ) -> tuple[str, ...]:
        """List asset identifiers currently attached to an album."""

    def share_album(
        self,
        *,
        server_url: str,
        acting_user: ResolvedUser,
        album_id: str,
        recipient_user_id: str,
        sharing_role: SharingRole,
    ) -> None:
        """Share an album with a recipient using the requested role."""

    def add_assets_to_album(
        self,
        *,
        server_url: str,
        acting_user: ResolvedUser,
        album_id: str,
        asset_ids: tuple[str, ...],
    ) -> None:
        """Add the acting user's assets to a shared album."""

    def create_album(
        self,
        *,
        server_url: str,
        acting_user: ResolvedUser,
        album_name: str,
    ) -> AlbumSummary:
        """Create a new owned album in the acting user's context."""

    def rename_album(
        self,
        *,
        server_url: str,
        acting_user: ResolvedUser,
        album_id: str,
        new_name: str,
    ) -> None:
        """Rename an album in the acting user's context."""

    def delete_album(
        self,
        *,
        server_url: str,
        acting_user: ResolvedUser,
        album_id: str,
    ) -> None:
        """Delete an owned album in the acting user's context."""


class ImmichApiClient:
    """Small typed client around the Immich endpoints used by this tool."""

    def resolve_current_user(
        self,
        *,
        server_url: str,
        configured_user: ConfiguredUser,
    ) -> ResolvedUser:
        """Resolve the identity behind a provided API key."""

        payload = self._request_json(
            server_url=server_url,
            api_key=configured_user.api_key,
            path="/users/me",
        )
        user_mapping = _expect_mapping(payload, context="users/me response")
        return ResolvedUser(
            configured_user=configured_user,
            resolved_user_id=_expect_string(user_mapping.get("id"), context="users/me.id"),
            resolved_email=_optional_string(user_mapping.get("email"), context="users/me.email"),
            resolved_username=None,
            config_order_index=-1,
        )

    def list_albums(
        self,
        *,
        server_url: str,
        acting_user: ResolvedUser,
    ) -> tuple[AlbumSummary, ...]:
        """List albums visible to the acting user."""

        payload = self._request_json(
            server_url=server_url,
            api_key=acting_user.configured_user.api_key,
            path="/albums",
        )
        album_items = _expect_sequence(payload, context="albums response")
        albums: list[AlbumSummary] = []
        for item in album_items:
            album_mapping = _expect_mapping(item, context="album item")
            albums.append(_parse_album_summary(album_mapping))
        return tuple(albums)

    def list_album_asset_ids(
        self,
        *,
        server_url: str,
        acting_user: ResolvedUser,
        album_id: str,
    ) -> tuple[str, ...]:
        """List asset identifiers currently attached to an album."""

        payload = self._request_json(
            server_url=server_url,
            api_key=acting_user.configured_user.api_key,
            path=f"/albums/{album_id}",
        )
        album_mapping = _expect_mapping(payload, context=f"album {album_id} response")
        asset_items = _expect_sequence(
            album_mapping.get("assets"),
            context=f"album {album_id}.assets",
        )
        asset_ids: list[str] = []
        for item in asset_items:
            asset_mapping = _expect_mapping(item, context=f"album {album_id} asset")
            asset_ids.append(
                _expect_string(
                    asset_mapping.get("id"),
                    context=f"album {album_id} asset.id",
                )
            )
        return tuple(asset_ids)

    def share_album(
        self,
        *,
        server_url: str,
        acting_user: ResolvedUser,
        album_id: str,
        recipient_user_id: str,
        sharing_role: SharingRole,
    ) -> None:
        """Share an album with a recipient using the requested role."""

        album_details = self._request_json(
            server_url=server_url,
            api_key=acting_user.configured_user.api_key,
            path=f"/albums/{album_id}",
        )
        album_mapping = _expect_mapping(album_details, context=f"album {album_id} response")
        current_role = _shared_album_role(album_mapping, recipient_user_id=recipient_user_id)
        if current_role is sharing_role:
            return

        if current_role is None:
            self._request_json(
                server_url=server_url,
                api_key=acting_user.configured_user.api_key,
                path=f"/albums/{album_id}/users",
                method="PUT",
                body={
                    "albumUsers": [
                        {
                            "userId": recipient_user_id,
                            "role": sharing_role.value,
                        }
                    ]
                },
            )
            return

        self._request_json(
            server_url=server_url,
            api_key=acting_user.configured_user.api_key,
            path=f"/albums/{album_id}/user/{recipient_user_id}",
            method="PUT",
            body={"role": sharing_role.value},
        )

    def add_assets_to_album(
        self,
        *,
        server_url: str,
        acting_user: ResolvedUser,
        album_id: str,
        asset_ids: tuple[str, ...],
    ) -> None:
        """Add the acting user's assets to a shared album."""

        if not asset_ids:
            return

        payload = self._request_json(
            server_url=server_url,
            api_key=acting_user.configured_user.api_key,
            path=f"/albums/{album_id}/assets",
            method="PUT",
            body={"ids": list(asset_ids)},
        )
        results = _expect_sequence(payload, context=f"add assets response for album {album_id}")
        failed_assets: list[str] = []
        for result in results:
            result_mapping = _expect_mapping(
                result,
                context=f"add assets result for album {album_id}",
            )
            added = result_mapping.get("success")
            result_asset_id = _optional_string(
                result_mapping.get("id"),
                context="add assets result.id",
            )
            if added is True:
                continue
            if result_asset_id is not None:
                failed_assets.append(result_asset_id)

        if failed_assets:
            joined = ", ".join(failed_assets)
            raise ImmichApiError(f"Immich failed to add asset(s) to album {album_id}: {joined}")

    def create_album(
        self,
        *,
        server_url: str,
        acting_user: ResolvedUser,
        album_name: str,
    ) -> AlbumSummary:
        """Create a new owned album in the acting user's context."""

        payload = self._request_json(
            server_url=server_url,
            api_key=acting_user.configured_user.api_key,
            path="/albums",
            method="POST",
            body={"albumName": album_name},
        )
        album_mapping = _expect_mapping(payload, context="create album response")
        return _parse_album_summary(album_mapping)

    def rename_album(
        self,
        *,
        server_url: str,
        acting_user: ResolvedUser,
        album_id: str,
        new_name: str,
    ) -> None:
        """Rename an album in the acting user's context."""

        self._request_json(
            server_url=server_url,
            api_key=acting_user.configured_user.api_key,
            path=f"/albums/{album_id}",
            method="PATCH",
            body={"albumName": new_name},
        )

    def delete_album(
        self,
        *,
        server_url: str,
        acting_user: ResolvedUser,
        album_id: str,
    ) -> None:
        """Delete an owned album in the acting user's context."""

        self._request_json(
            server_url=server_url,
            api_key=acting_user.configured_user.api_key,
            path=f"/albums/{album_id}",
            method="DELETE",
        )

    def _request_json(
        self,
        *,
        server_url: str,
        api_key: str,
        path: str,
        method: str = "GET",
        body: Mapping[str, object] | None = None,
    ) -> object:
        url = f"{server_url.rstrip('/')}{path}"
        payload = None if body is None else json.dumps(body).encode("utf-8")
        http_request = request.Request(url, data=payload, method=method)
        http_request.add_header("x-api-key", api_key)
        http_request.add_header("accept", "application/json")
        if body is not None:
            http_request.add_header("content-type", "application/json")

        try:
            with request.urlopen(http_request, timeout=30) as response:
                raw_body = response.read().decode("utf-8")
        except error.HTTPError as exc:
            raw_body = exc.read().decode("utf-8", "replace")
            message = _error_message(raw_body)
            raise ImmichApiError(
                f"Immich API {method} {path} failed with {exc.code}: {message}"
            ) from exc
        except error.URLError as exc:
            raise ImmichApiError(f"Immich API {method} {path} failed: {exc.reason}") from exc

        if not raw_body:
            return None

        try:
            return json.loads(raw_body)
        except json.JSONDecodeError as exc:
            raise ImmichApiError(f"Immich API {method} {path} returned invalid JSON.") from exc


def _parse_album_summary(album_mapping: Mapping[str, object]) -> AlbumSummary:
    shared_users_raw = album_mapping.get("albumUsers")
    shared_users: list[SharedAlbumUser] = []
    if shared_users_raw is not None:
        for item in _expect_sequence(shared_users_raw, context="albumUsers"):
            shared_user_mapping = _expect_mapping(item, context="albumUsers item")
            user_mapping = _expect_mapping(
                shared_user_mapping.get("user"),
                context="albumUsers user",
            )
            shared_users.append(
                SharedAlbumUser(
                    user_id=_expect_string(user_mapping.get("id"), context="albumUsers user.id"),
                    role=SharingRole(
                        _expect_string(shared_user_mapping.get("role"), context="albumUsers role")
                    ),
                )
            )

    return AlbumSummary(
        album_id=_expect_string(album_mapping.get("id"), context="album.id"),
        album_name=_expect_string(album_mapping.get("albumName"), context="album.albumName"),
        owner_user_id=_expect_string(album_mapping.get("ownerId"), context="album.ownerId"),
        asset_count=_expect_int(album_mapping.get("assetCount"), context="album.assetCount"),
        is_shared=_expect_bool(album_mapping.get("shared"), context="album.shared"),
        shared_with_users=tuple(shared_users),
    )


def _shared_album_role(
    album_mapping: Mapping[str, object],
    *,
    recipient_user_id: str,
) -> SharingRole | None:
    for item in _expect_sequence(album_mapping.get("albumUsers"), context="albumUsers"):
        shared_user_mapping = _expect_mapping(item, context="albumUsers item")
        user_mapping = _expect_mapping(
            shared_user_mapping.get("user"),
            context="albumUsers user",
        )
        if (
            _expect_string(user_mapping.get("id"), context="albumUsers user.id")
            == recipient_user_id
        ):
            return SharingRole(
                _expect_string(shared_user_mapping.get("role"), context="albumUsers role")
            )
    return None


def _error_message(raw_body: str) -> str:
    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        return raw_body or "unknown error"

    if isinstance(payload, Mapping):
        message = payload.get("message")
        if isinstance(message, str):
            return message
        if isinstance(message, Sequence) and not isinstance(message, (str, bytes)):
            return ", ".join(str(item) for item in message)
    return raw_body or "unknown error"


def _expect_mapping(value: object, *, context: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ImmichApiError(f"Expected mapping in {context}.")
    return value


def _expect_sequence(value: object, *, context: str) -> Sequence[object]:
    if not isinstance(value, Sequence) or isinstance(value, str | bytes):
        raise ImmichApiError(f"Expected sequence in {context}.")
    return value


def _expect_string(value: object, *, context: str) -> str:
    if not isinstance(value, str) or not value:
        raise ImmichApiError(f"Expected non-empty string in {context}.")
    return value


def _optional_string(value: object, *, context: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ImmichApiError(f"Expected string or null in {context}.")
    return value


def _expect_int(value: object, *, context: str) -> int:
    if not isinstance(value, int):
        raise ImmichApiError(f"Expected integer in {context}.")
    return value


def _expect_bool(value: object, *, context: str) -> bool:
    if not isinstance(value, bool):
        raise ImmichApiError(f"Expected boolean in {context}.")
    return value
