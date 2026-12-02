from __future__ import annotations

import re
import unicodedata

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from ..diagnostics import error_response
from ..internet_archive import InternetArchiveClient, InternetArchiveError
from ..media_routing import classify_media_title
from ..services import get_services as _get_services
from ..models import SearchResult
from ..sdilej_client import SdilejClientError
from ..tmdb_client import DiscoveryMode, TmdbClient, TmdbClientError

router = APIRouter()

_POPULAR_FILE_EXTENSION_RE = re.compile(r"\.[a-z0-9]{2,5}$", re.IGNORECASE)
_POPULAR_SEPARATOR_RE = re.compile(r"[._\-]+")
_POPULAR_TITLE_STOP_RE = re.compile(
    r"^(?:480p|576p|720p|1080p|2160p|4k|fhd|uhd|web|webdl|webrip|bluray|bdrip|brrip|remux|"
    r"x26[45]|h26[45]|hevc|av1|aac|dts|ddp?\d*|mkv|mp4|avi|mov|cz|sk|cs|en|de|fr|it|es|pl|ru|"
    r"dab(?:ing)?|dub|tit(?:ulky)?|sub(?:title)?s?)$",
    re.IGNORECASE,
)


def _normalize_key(value: str | None) -> str:
    normalized = (
        unicodedata.normalize("NFKD", value or "")
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
    )
    return re.sub(r"[^a-z0-9]+", " ", normalized).strip()


def _title_contains_phrase(title: str | None, phrase: str | None) -> bool:
    title_key = _normalize_key(title)
    phrase_key = _normalize_key(phrase)
    if not title_key or not phrase_key:
        return False
    return f" {phrase_key} " in f" {title_key} "


def _parse_size_bytes(value: str | None) -> int:
    if not value:
        return 0
    match = re.search(r"(\d+(?:[.,]\d+)?)\s*([kmgt])?b", value, re.IGNORECASE)
    if not match:
        return 0
    amount = float(match.group(1).replace(",", "."))
    unit = (match.group(2) or "").lower()
    multiplier = {"k": 1024, "m": 1024**2, "g": 1024**3, "t": 1024**4}.get(unit, 1)
    return int(amount * multiplier)


def _popular_movie_query(title: str) -> str:
    normalized = _POPULAR_SEPARATOR_RE.sub(" ", _POPULAR_FILE_EXTENSION_RE.sub("", title)).strip()
    kept: list[str] = []
    for token in normalized.split():
        if _POPULAR_TITLE_STOP_RE.fullmatch(token) and kept:
            break
        kept.append(token)
    return " ".join(kept).strip() or title.strip()


def _popular_item(result: SearchResult) -> dict:
    classification = classify_media_title(result.title)
    is_tv = classification.media_kind == "tv" and bool(classification.series_name)
    if is_tv:
        show_name = str(classification.series_name)
        episode_query = f"{show_name} S{int(classification.season_number or 0):02d}E{int(classification.episode_number or 0):02d}"
        search_query = episode_query
    else:
        show_name = None
        search_query = _popular_movie_query(result.title)
    return {
        **result.to_dict(),
        "media_kind": "tv" if is_tv else "movie",
        "search_query": search_query,
        "show_name": show_name,
    }


def _score_candidate(result: SearchResult, *, movie: dict) -> int:
    movie_titles = [movie.get("title"), movie.get("original_title")]
    score = 0
    title_matches = False
    for candidate in movie_titles:
        candidate_key = _normalize_key(candidate)
        if candidate_key and _title_contains_phrase(result.title, candidate):
            score += 50
            title_matches = True
            break
    if not title_matches:
        return 0
    if movie.get("year") and movie.get("year") in result.detected_years:
        score += 20
    if result.is_playable:
        score += 10
    score += min(_parse_size_bytes(result.size) // (700 * 1024 * 1024), 8)
    return score


def _availability_for_movie(request: Request, movie: dict, *, language: str | None) -> dict:
    services = _get_services(request)
    queries: list[str] = []
    for value in [movie.get("title"), movie.get("original_title")]:
        text = str(value or "").strip()
        if text and text.lower() not in {item.lower() for item in queries}:
            queries.append(text)

    best_result = None
    best_score = -1
    best_query = None
    total_results = 0
    for query in queries[:2]:
        response = services.client.search(
            query=query,
            category="video",
            sort="downloads",
            language=language or "",
            language_scope="any",
            strict_dubbing=False,
            release_year=movie.get("year"),
            max_results=8,
        )
        total_results += response.result_count
        for result in response.results:
            score = _score_candidate(result, movie=movie)
            if score > 0 and score > best_score:
                best_score = score
                best_result = result
                best_query = query

    if best_result is None:
        return {
            "status": "not_found",
            "query": queries[0] if queries else "",
            "result_count": total_results,
            "best_result": None,
        }

    status = "available" if best_score >= 55 else "weak_match"
    return {
        "status": status,
        "query": best_query,
        "result_count": total_results,
        "best_result": best_result.to_dict(),
    }


@router.get("/api/discovery/movie-genres")
def api_discovery_movie_genres(
    request: Request,
    language: str = Query(default="sk-SK", max_length=16),
):
    try:
        return JSONResponse({"configured": True, "items": TmdbClient().list_movie_genres(language=language)})
    except TmdbClientError as exc:
        return JSONResponse(
            {
                "configured": False,
                "items": [],
                "error": str(exc),
                "hint": "Set TMDB_BEARER_TOKEN to enable movie discovery.",
            }
        )
    except Exception as exc:  # noqa: BLE001
        return error_response(
            request,
            status_code=502,
            error="Movie genres could not be loaded.",
            error_code="tmdb_genres_failed",
            hint="Retry the request or check TMDB connectivity.",
            retryable=True,
            details=str(exc),
        )


@router.get("/api/discovery/movies")
def api_discovery_movies(
    request: Request,
    mode: DiscoveryMode = Query(default="trending"),
    time_window: str = Query(default="week", pattern="^(day|week)$"),
    genre: int | None = Query(default=None, ge=1),
    year: int | None = Query(default=None, ge=1900, le=2099),
    region: str = Query(default="SK", max_length=8),
    language: str = Query(default="sk-SK", max_length=16),
    sdilej_language: str = Query(default="", max_length=32),
    limit: int = Query(default=12, ge=1, le=20),
):
    try:
        movies = TmdbClient().discover_movies(
            mode=mode,
            language=language,
            region=region,
            genre=genre,
            year=year,
            time_window="day" if time_window == "day" else "week",
            limit=limit,
        )
        items = []
        for movie in movies:
            try:
                availability = _availability_for_movie(request, movie, language=sdilej_language)
            except SdilejClientError as exc:
                availability = {
                    "status": "error",
                    "query": movie.get("title") or movie.get("original_title") or "",
                    "result_count": 0,
                    "best_result": None,
                    "error": str(exc),
                }
            items.append({**movie, "availability": availability})
        return JSONResponse({"configured": True, "items": items})
    except TmdbClientError as exc:
        return JSONResponse(
            {
                "configured": False,
                "items": [],
                "error": str(exc),
                "hint": "Set TMDB_BEARER_TOKEN to enable movie discovery.",
            }
        )
    except Exception as exc:  # noqa: BLE001
        return error_response(
            request,
            status_code=502,
            error="Movie discovery failed.",
            error_code="tmdb_discovery_failed",
            hint="Retry the request or check TMDB and sdilej connectivity.",
            retryable=True,
            details=str(exc),
        )


@router.get("/api/discovery/sdilej-popular")
def api_discovery_sdilej_popular(
    request: Request,
    limit: int = Query(default=80, ge=1, le=200),
):
    try:
        results = _get_services(request).client.list_user_downloads(max_results=limit)
        return JSONResponse(
            {
                "source_url": "https://sdilej.cz/uzivatele_stahuji",
                "items": [_popular_item(result) for result in results],
            }
        )
    except SdilejClientError as exc:
        return error_response(
            request,
            status_code=502,
            error="Sdilej popular list could not be loaded.",
            error_code="sdilej_popular_list_failed",
            hint="Retry shortly; Sdilej may be temporarily unavailable.",
            retryable=True,
            details=str(exc),
        )
    except Exception as exc:  # noqa: BLE001
        return error_response(
            request,
            status_code=502,
            error="Sdilej popular list could not be loaded.",
            error_code="sdilej_popular_list_failed",
            hint="Retry shortly; Sdilej may be temporarily unavailable.",
            retryable=True,
            details=str(exc),
        )


@router.get("/api/discovery/archive")
def api_discovery_archive(
    request: Request,
    query: str = Query(min_length=1, max_length=200),
    media_type: str = Query(default="movies", pattern="^(movies|audio)$"),
    limit: int = Query(default=12, ge=1, le=24),
):
    try:
        items = InternetArchiveClient().search(query=query, media_type=media_type, limit=limit)
        return JSONResponse(
            {
                "source_url": "https://archive.org",
                "license_policy": "Creative Commons or public-domain items only",
                "items": items,
            }
        )
    except InternetArchiveError as exc:
        return error_response(
            request,
            status_code=502,
            error="Internet Archive search could not be loaded.",
            error_code="archive_search_failed",
            hint="Retry shortly or open Internet Archive directly.",
            retryable=True,
            details=str(exc),
        )
    except Exception as exc:  # noqa: BLE001
        return error_response(
            request,
            status_code=502,
            error="Internet Archive search could not be loaded.",
            error_code="archive_search_failed",
            hint="Retry shortly or open Internet Archive directly.",
            retryable=True,
            details=str(exc),
        )
