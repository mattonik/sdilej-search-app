from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import quote

import requests


ARCHIVE_API_URL = "https://archive.org/advancedsearch.php"
ARCHIVE_METADATA_URL = "https://archive.org/metadata/{identifier}"
ARCHIVE_ITEM_URL = "https://archive.org/details/{identifier}"
ARCHIVE_DOWNLOAD_URL = "https://archive.org/download/{identifier}/{filename}"

_MEDIA_EXTENSIONS = {
    "movies": {".mp4", ".mkv", ".webm", ".ogv", ".avi", ".mov", ".m4v"},
    "audio": {".mp3", ".flac", ".m4a", ".ogg", ".opus", ".wav", ".aac"},
}


class InternetArchiveError(RuntimeError):
    pass


def is_redistributable_license(value: object) -> bool:
    """Only accept items explicitly marked as CC or public-domain material."""
    license_url = str(value or "").strip().lower()
    return "creativecommons.org" in license_url or "publicdomain" in license_url


@dataclass(frozen=True)
class ArchiveDownload:
    identifier: str
    filename: str
    title: str
    media_type: str
    license_url: str

    @property
    def detail_url(self) -> str:
        return ARCHIVE_DOWNLOAD_URL.format(
            identifier=quote(self.identifier, safe=""),
            filename=quote(self.filename, safe="/"),
        )

    @property
    def item_url(self) -> str:
        return ARCHIVE_ITEM_URL.format(identifier=quote(self.identifier, safe=""))

    def to_dict(self) -> dict:
        return {
            "identifier": self.identifier,
            "filename": self.filename,
            "title": self.title,
            "media_type": self.media_type,
            "license_url": self.license_url,
            "detail_url": self.detail_url,
            "item_url": self.item_url,
        }


class InternetArchiveClient:
    def __init__(self, timeout_seconds: int = 20, session: requests.Session | None = None) -> None:
        self.timeout_seconds = timeout_seconds
        self.session = session or requests.Session()

    def search(self, *, query: str, media_type: str = "movies", limit: int = 12) -> list[dict]:
        normalized_type = self._normalize_media_type(media_type)
        text = query.strip()
        if not text:
            return []

        escaped = text.replace('"', r'\"')
        solr_query = f'mediatype:{normalized_type} AND licenseurl:* AND (title:"{escaped}" OR creator:"{escaped}")'
        try:
            response = self.session.get(
                ARCHIVE_API_URL,
                params={
                    "q": solr_query,
                    "fl[]": ["identifier", "title", "year", "creator", "description", "licenseurl", "downloads"],
                    "rows": max(1, min(int(limit), 24)),
                    "output": "json",
                },
                timeout=self.timeout_seconds,
            )
            response.raise_for_status()
            documents = response.json().get("response", {}).get("docs", [])
        except (requests.RequestException, ValueError, TypeError) as exc:
            raise InternetArchiveError(f"Internet Archive search failed: {exc}") from exc

        items: list[dict] = []
        for document in documents if isinstance(documents, list) else []:
            if not isinstance(document, dict) or not is_redistributable_license(document.get("licenseurl")):
                continue
            identifier = str(document.get("identifier") or "").strip()
            title = str(document.get("title") or "").strip()
            if not identifier or not title:
                continue
            items.append(
                {
                    "identifier": identifier,
                    "title": title,
                    "year": document.get("year"),
                    "creator": document.get("creator"),
                    "description": document.get("description"),
                    "license_url": str(document.get("licenseurl")),
                    "downloads": document.get("downloads") or 0,
                    "media_type": normalized_type,
                    "item_url": ARCHIVE_ITEM_URL.format(identifier=quote(identifier, safe="")),
                }
            )
        return items

    def resolve_download(self, *, identifier: str, media_type: str) -> ArchiveDownload:
        normalized_type = self._normalize_media_type(media_type)
        safe_identifier = identifier.strip()
        if not safe_identifier or "/" in safe_identifier or "\\" in safe_identifier:
            raise InternetArchiveError("Invalid Internet Archive item identifier.")
        try:
            response = self.session.get(
                ARCHIVE_METADATA_URL.format(identifier=quote(safe_identifier, safe="")),
                timeout=self.timeout_seconds,
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError, TypeError) as exc:
            raise InternetArchiveError(f"Internet Archive item lookup failed: {exc}") from exc

        metadata = payload.get("metadata") if isinstance(payload, dict) else None
        if not isinstance(metadata, dict):
            raise InternetArchiveError("This Internet Archive item is not publicly downloadable.")
        private_or_restricted = str(payload.get("is_private") or metadata.get("access-restricted") or "").lower()
        if private_or_restricted in {"1", "true", "yes"}:
            raise InternetArchiveError("This Internet Archive item is not publicly downloadable.")
        license_url = str(metadata.get("licenseurl") or "").strip()
        if not is_redistributable_license(license_url):
            raise InternetArchiveError("This item does not declare a Creative Commons or public-domain license.")

        files = payload.get("files") if isinstance(payload, dict) else None
        candidates = [
            file
            for file in (files if isinstance(files, list) else [])
            if isinstance(file, dict) and self._is_media_file(file, normalized_type)
        ]
        if not candidates:
            raise InternetArchiveError("No downloadable media file was found for this item.")
        selected = max(candidates, key=lambda item: self._file_size(item))
        filename = str(selected.get("name") or "")
        title = str(metadata.get("title") or safe_identifier).strip() or safe_identifier
        return ArchiveDownload(
            identifier=safe_identifier,
            filename=filename,
            title=title,
            media_type=normalized_type,
            license_url=license_url,
        )

    @staticmethod
    def _normalize_media_type(value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in _MEDIA_EXTENSIONS:
            raise InternetArchiveError("Internet Archive supports only movies or audio in this view.")
        return normalized

    @staticmethod
    def _file_size(file: dict) -> int:
        try:
            return int(file.get("size") or 0)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _is_media_file(file: dict, media_type: str) -> bool:
        name = str(file.get("name") or "")
        if not name or name.startswith("_") or "/" in name or "\\" in name:
            return False
        return PurePosixPath(name).suffix.lower() in _MEDIA_EXTENSIONS[media_type]
