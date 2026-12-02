from __future__ import annotations

import responses

from app.transmission_client import DEFAULT_RPC_URL, TransmissionClient


@responses.activate
def test_transmission_client_retries_with_session_id_and_adds_torrent() -> None:
    responses.post(DEFAULT_RPC_URL, status=409, headers={"X-Transmission-Session-Id": "session-1"})
    responses.post(
        DEFAULT_RPC_URL,
        json={"result": "success", "arguments": {"torrent-added": {"id": 7, "name": "Legal media", "hashString": "abc"}}},
    )

    torrent = TransmissionClient().add_torrent(metainfo=b"d4:infod4:name4:Testee", download_dir="/downloads/movies")

    assert torrent.torrent_id == 7
    assert torrent.name == "Legal media"
    assert responses.calls[1].request.headers["X-Transmission-Session-Id"] == "session-1"

