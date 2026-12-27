from __future__ import annotations

import base64
import os
from dataclasses import dataclass

import requests


DEFAULT_RPC_URL = "http://transmission:9091/transmission/rpc"


class TransmissionError(RuntimeError):
    pass


@dataclass(frozen=True)
class TransmissionTorrent:
    torrent_id: int
    name: str
    hash_string: str
    total_size: int
    percent_done: float
    rate_download: int
    status: int
    error: str | None = None


class TransmissionClient:
    """Small Transmission RPC client that only exposes queue operations we need."""

    def __init__(
        self,
        *,
        rpc_url: str | None = None,
        username: str | None = None,
        password: str | None = None,
        timeout_seconds: int = 20,
        session: requests.Session | None = None,
    ) -> None:
        self.rpc_url = (rpc_url or os.getenv("TRANSMISSION_RPC_URL") or DEFAULT_RPC_URL).strip()
        self.timeout_seconds = timeout_seconds
        self.session = session or requests.Session()
        configured_username = username if username is not None else os.getenv("TRANSMISSION_RPC_USERNAME", "")
        configured_password = password if password is not None else os.getenv("TRANSMISSION_RPC_PASSWORD", "")
        self.auth = (configured_username, configured_password) if configured_username else None
        self._session_id: str | None = None

    def add_torrent(self, *, metainfo: bytes, download_dir: str) -> TransmissionTorrent:
        if not metainfo:
            raise TransmissionError("Torrent file is empty.")
        return self._add(
            {
                "metainfo": base64.b64encode(metainfo).decode("ascii"),
                "download-dir": download_dir,
                "paused": False,
            }
        )

    def add_magnet(self, *, magnet_uri: str, download_dir: str) -> TransmissionTorrent:
        if not magnet_uri.lower().startswith("magnet:?"):
            raise TransmissionError("Magnet link is invalid.")
        return self._add(
            {
                "filename": magnet_uri,
                "download-dir": download_dir,
                "paused": False,
            }
        )

    def _add(self, arguments: dict) -> TransmissionTorrent:
        payload = self._rpc(
            "torrent-add",
            arguments,
        )
        added = payload.get("torrent-added") or payload.get("torrent-duplicate")
        if not isinstance(added, dict) or not isinstance(added.get("id"), int):
            raise TransmissionError("Transmission did not return a torrent identifier.")
        return TransmissionTorrent(
            torrent_id=int(added["id"]),
            name=str(added.get("name") or "Torrent download"),
            hash_string=str(added.get("hashString") or ""),
            total_size=0,
            percent_done=0.0,
            rate_download=0,
            status=0,
        )

    def ping(self) -> None:
        """Verify that the configured Transmission RPC endpoint is usable."""
        self._rpc("session-get", {})

    def get_torrent(self, torrent_id: int) -> TransmissionTorrent:
        payload = self._rpc(
            "torrent-get",
            {
                "ids": [torrent_id],
                "fields": ["id", "name", "hashString", "totalSize", "percentDone", "rateDownload", "status", "errorString"],
            },
        )
        torrents = payload.get("torrents")
        if not isinstance(torrents, list) or not torrents or not isinstance(torrents[0], dict):
            raise TransmissionError("Transmission no longer has this torrent.")
        torrent = torrents[0]
        return TransmissionTorrent(
            torrent_id=int(torrent.get("id") or torrent_id),
            name=str(torrent.get("name") or "Torrent download"),
            hash_string=str(torrent.get("hashString") or ""),
            total_size=int(torrent.get("totalSize") or 0),
            percent_done=float(torrent.get("percentDone") or 0.0),
            rate_download=int(torrent.get("rateDownload") or 0),
            status=int(torrent.get("status") or 0),
            error=str(torrent.get("errorString") or "").strip() or None,
        )

    def remove_torrent(self, torrent_id: int, *, delete_local_data: bool) -> None:
        self._rpc("torrent-remove", {"ids": [torrent_id], "delete-local-data": delete_local_data})

    def _rpc(self, method: str, arguments: dict) -> dict:
        headers = {"X-Transmission-Session-Id": self._session_id} if self._session_id else {}
        try:
            response = self.session.post(
                self.rpc_url,
                json={"method": method, "arguments": arguments},
                headers=headers,
                auth=self.auth,
                timeout=self.timeout_seconds,
            )
            if response.status_code == 409:
                session_id = response.headers.get("X-Transmission-Session-Id")
                if not session_id:
                    raise TransmissionError("Transmission rejected the RPC session handshake.")
                self._session_id = session_id
                response = self.session.post(
                    self.rpc_url,
                    json={"method": method, "arguments": arguments},
                    headers={"X-Transmission-Session-Id": session_id},
                    auth=self.auth,
                    timeout=self.timeout_seconds,
                )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise TransmissionError(self._unavailable_message(exc)) from exc
        if not isinstance(payload, dict) or payload.get("result") != "success":
            raise TransmissionError(str(payload.get("result") if isinstance(payload, dict) else "Invalid Transmission RPC response."))
        arguments = payload.get("arguments")
        return arguments if isinstance(arguments, dict) else {}

    def _unavailable_message(self, exc: Exception) -> str:
        detail = str(exc)
        # The default hostname exists only when web and Transmission are
        # started by the same Compose project.
        if "Failed to resolve 'transmission'" in detail or "NameResolutionError" in detail:
            return (
                "Transmission service is not available in this Docker network. "
                "Deploy the updated Compose stack and run `docker compose up -d --remove-orphans`."
            )
        return f"Transmission RPC is unavailable: {detail}"
