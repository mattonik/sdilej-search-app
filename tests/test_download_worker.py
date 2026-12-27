from pathlib import Path
import base64
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from app.downloader import DownloadWorker, DownloadCanceledError
from app.transmission_client import TransmissionTorrent


def enqueue(storage, tmp_path, mode="free"):
    storage.enqueue_download_job(
        detail_url="https://sdilej.cz/123/clip.mp4", file_id=123, title="Clip",
        preferred_mode=mode, output_dir=str(tmp_path), priority=0,
    )
    return storage.claim_next_download_job()


def fake_client(monkeypatch, response):
    client = Mock()
    client.probe_detail.return_value = SimpleNamespace(
        download_fast_url=None, download_slow_url="https://example.test/file",
        title="Clip", detail_url="https://sdilej.cz/123/clip.mp4",
    )
    client.session.get.return_value = response
    monkeypatch.setattr("app.downloader.SdilejClient", lambda **kw: client)
    return client


def test_login_timeout_fails_job_instead_of_escaping(storage, tmp_path, monkeypatch):
    job = enqueue(storage, tmp_path, "premium")
    storage.set_account_credentials("fixture", "fixture")
    client = fake_client(monkeypatch, None)
    client.login.side_effect = requests.Timeout("login timed out")
    DownloadWorker(storage)._process_job(job)
    result = storage.get_download_job(job["id"])
    assert result["status"] == "failed"
    assert "login timed out" in result["error"]
    client.session.close.assert_called_once()


@pytest.mark.parametrize("resume", [False, True])
def test_http_error_does_not_create_finished_media(storage, tmp_path, monkeypatch, resume):
    job = enqueue(storage, tmp_path)
    error = Mock(status_code=503, url="https://example.test/file", headers={"Content-Type": "text/plain"})
    error.raise_for_status.side_effect = requests.HTTPError("503 unavailable")
    client = fake_client(monkeypatch, error)
    if resume:
        partial = tmp_path / "Clip.mp4.part"
        partial.write_bytes(b"partial")
        job["working_path"] = str(partial)
        initial = Mock(status_code=200, url=error.url, headers={"Accept-Ranges": "bytes", "Content-Length": "100"})
        client.session.get.side_effect = [initial, error]
    DownloadWorker(storage)._process_job(job)
    result = storage.get_download_job(job["id"])
    assert result["status"] == "failed"
    assert result["save_path"] is None
    assert not (tmp_path / "Clip.mp4").exists()
    error.iter_content.assert_not_called()
    if resume:
        assert partial.read_bytes() == b"partial"


def test_worker_survives_claim_failure(storage, monkeypatch):
    worker = DownloadWorker(storage, poll_seconds=0)
    calls = []
    def claim():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("temporary database failure")
        worker._stop_event.set()
    monkeypatch.setattr(storage, "claim_next_download_job", claim)
    worker._run_loop(0)
    assert len(calls) == 2


def test_bandwidth_limit_smaller_than_chunk_completes(storage, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr("app.downloader.time.monotonic", lambda: clock[0])
    worker = DownloadWorker(storage)
    worker.configure(bandwidth_limit_kbps=100)
    def advance(seconds):
        clock[0] += seconds
        assert clock[0] < 10, "throttle stalled"
    monkeypatch.setattr(worker._stop_event, "wait", advance)
    worker._throttle(256 * 1024)
    assert 1.5 <= clock[0] <= 2.0


def test_throttle_observes_cancel_and_changed_limit(storage, monkeypatch):
    worker = DownloadWorker(storage)
    worker.configure(bandwidth_limit_kbps=1)
    monkeypatch.setattr(worker._stop_event, "wait", lambda _: worker.configure(bandwidth_limit_kbps=0))
    worker._throttle(256 * 1024)
    worker._stop_event.set()
    with pytest.raises(DownloadCanceledError):
        worker._throttle(256 * 1024)


def test_archive_job_downloads_validated_direct_media(storage, tmp_path, monkeypatch):
    storage.enqueue_download_job(
        detail_url="https://archive.org/download/licensed-film/film.mp4",
        file_id=None,
        title="Licensed Film",
        preferred_mode="auto",
        source_type="archive",
        source_metadata={"identifier": "licensed-film", "filename": "film.mp4", "media_type": "movies"},
        output_dir=str(tmp_path),
        priority=0,
    )
    job = storage.claim_next_download_job()
    response = Mock(
        status_code=200,
        url="https://archive.org/download/licensed-film/film.mp4",
        headers={"Content-Type": "video/mp4", "Content-Length": "4", "Accept-Ranges": "bytes"},
    )
    response.iter_content.return_value = [b"data"]
    monkeypatch.setattr("app.downloader.requests.get", lambda *args, **kwargs: response)

    DownloadWorker(storage)._process_job(job)

    result = storage.get_download_job(job["id"])
    assert result["status"] == "done"
    assert (tmp_path / "film.mp4").read_bytes() == b"data"


def test_torrent_job_tracks_transmission_completion(storage, tmp_path, monkeypatch):
    monkeypatch.setenv("DOWNLOAD_DIR", str(tmp_path))
    storage.enqueue_download_job(
        detail_url="torrent://fixture",
        file_id=None,
        title="Authorized torrent",
        preferred_mode="auto",
        source_type="torrent",
        source_metadata={"metainfo": base64.b64encode(b"d4:infod4:name4:Testee").decode("ascii")},
        output_dir=str(tmp_path),
        priority=0,
    )
    job = storage.claim_next_download_job()
    client = Mock()
    client.add_torrent.return_value = TransmissionTorrent(7, "Authorized torrent", "hash", 0, 0, 0, 0)
    client.get_torrent.return_value = TransmissionTorrent(7, "Authorized torrent", "hash", 100, 1.0, 0, 6)
    monkeypatch.setattr("app.downloader.TransmissionClient", lambda: client)

    DownloadWorker(storage)._process_job(job)

    result = storage.get_download_job(job["id"])
    assert result["status"] == "done"
    assert result["bytes_total"] == 100
    assert result["save_path"] == str(tmp_path)
    client.add_torrent.assert_called_once()


def test_magnet_job_tracks_transmission_completion(storage, tmp_path, monkeypatch):
    monkeypatch.setenv("DOWNLOAD_DIR", str(tmp_path))
    magnet = "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567"
    storage.enqueue_download_job(
        detail_url=magnet,
        file_id=None,
        title="Authorized magnet",
        preferred_mode="auto",
        source_type="torrent",
        source_metadata={"magnet_uri": magnet},
        output_dir=str(tmp_path),
        priority=0,
    )
    job = storage.claim_next_download_job()
    client = Mock()
    client.add_magnet.return_value = TransmissionTorrent(8, "Authorized magnet", "hash", 0, 0, 0, 0)
    client.get_torrent.return_value = TransmissionTorrent(8, "Authorized magnet", "hash", 100, 1.0, 0, 6)
    monkeypatch.setattr("app.downloader.TransmissionClient", lambda: client)

    DownloadWorker(storage)._process_job(job)

    result = storage.get_download_job(job["id"])
    assert result["status"] == "done"
    assert result["title"] == "Authorized magnet"
    client.add_magnet.assert_called_once()
    client.add_torrent.assert_not_called()
