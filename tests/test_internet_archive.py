from __future__ import annotations

from unittest.mock import Mock

import pytest
import responses
from fastapi.testclient import TestClient

from app.internet_archive import ARCHIVE_API_URL, ARCHIVE_METADATA_URL, InternetArchiveClient, InternetArchiveError
from app.main import create_app


@responses.activate
def test_archive_search_returns_only_explicitly_redistributable_items() -> None:
    responses.get(
        ARCHIVE_API_URL,
        json={
            "response": {
                "docs": [
                    {
                        "identifier": "licensed-film",
                        "title": "Licensed Film",
                        "licenseurl": "https://creativecommons.org/licenses/by/4.0/",
                    },
                    {"identifier": "unknown-rights", "title": "Unknown Rights", "licenseurl": "https://example.test/license"},
                ]
            }
        },
    )

    items = InternetArchiveClient().search(query="film", media_type="movies")

    assert [item["identifier"] for item in items] == ["licensed-film"]


@responses.activate
def test_archive_resolve_rejects_item_without_redistributable_license() -> None:
    responses.get(
        ARCHIVE_METADATA_URL.format(identifier="restricted-item"),
        json={"metadata": {"title": "Restricted", "licenseurl": "https://example.test/license"}, "files": []},
    )

    with pytest.raises(InternetArchiveError, match="does not declare"):
        InternetArchiveClient().resolve_download(identifier="restricted-item", media_type="movies")


@responses.activate
def test_archive_resolve_selects_largest_allowed_media_file() -> None:
    responses.get(
        ARCHIVE_METADATA_URL.format(identifier="licensed-film"),
        json={
            "metadata": {"title": "Licensed Film", "licenseurl": "https://creativecommons.org/licenses/by/4.0/"},
            "files": [
                {"name": "licensed-film_meta.xml", "size": "500"},
                {"name": "small.mp4", "size": "100"},
                {"name": "large.webm", "size": "200"},
            ],
        },
    )

    item = InternetArchiveClient().resolve_download(identifier="licensed-film", media_type="movies")

    assert item.filename == "large.webm"
    assert item.detail_url == "https://archive.org/download/licensed-film/large.webm"


def test_archive_resolve_endpoint_returns_validated_file(storage, monkeypatch) -> None:
    resolved = Mock()
    resolved.to_dict.return_value = {
        "identifier": "licensed-film",
        "filename": "film.mp4",
        "title": "Licensed Film",
        "media_type": "movies",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "detail_url": "https://archive.org/download/licensed-film/film.mp4",
        "item_url": "https://archive.org/details/licensed-film",
    }
    archive_client = Mock()
    archive_client.resolve_download.return_value = resolved
    monkeypatch.setattr("app.routes.downloads.InternetArchiveClient", lambda: archive_client)
    app = create_app(storage_instance=storage, start_workers=False)

    with TestClient(app) as client:
        response = client.post("/api/discovery/archive/resolve", json={"identifier": "licensed-film", "media_type": "movies"})

    assert response.status_code == 200
    assert response.json()["filename"] == "film.mp4"
    archive_client.resolve_download.assert_called_once_with(identifier="licensed-film", media_type="movies")
