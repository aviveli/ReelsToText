"""Explicit, single-request acquisition of a public Instagram video via SoClip."""

import json
import os
import re
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import suppress
from http.client import HTTPException
from pathlib import Path
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from reels_to_text.descriptions import MAX_DESCRIPTION_BYTES
from reels_to_text.media import MediaStageError

_ENDPOINT = "https://api.soclip.dev/v1/media"
_USER_AGENT = "reels-to-text"
_PROJECT_KEY = Path(".tools") / "soclip-api-key.dpapi"
_SHARE_PREFIX = "https://www.instagram.com/share/"
_MAX_SHARE_HOPS = 4
_MAX_RESPONSE_BYTES = 256 * 1024
_MAX_VIDEO_BYTES = 128 * 1024 * 1024
_SOCKET_TIMEOUT = 15
_TOTAL_TIMEOUT = 120


def normalize_instagram_url(value: str) -> str:
    match = re.fullmatch(
        r"https://(?:www\.)?instagram\.com/(reel|p|share(?:/reel|/p)?)/"
        r"([A-Za-z0-9_-]{1,64})/?(?:[?#][^\s]*)?",
        value,
        flags=re.IGNORECASE | re.ASCII,
    )
    if match is None:
        raise ValueError("Expected an Instagram HTTPS /reel/, /p/, or /share/ URL or local path.")
    return f"https://www.instagram.com/{match[1].lower()}/{match[2]}/"


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def resolve_instagram_url(url: str) -> str:
    if not url.startswith(_SHARE_PREFIX):
        return url

    opener = build_opener(_NoRedirects())
    visited = set()
    for _ in range(_MAX_SHARE_HOPS):
        if url in visited:
            break
        visited.add(url)
        try:
            with opener.open(url, timeout=_SOCKET_TIMEOUT):
                break
        except HTTPError as error:
            with error:
                location = error.headers.get("Location")
                if not location or error.code not in (301, 302, 303, 307, 308):
                    break
        except (OSError, HTTPException):
            break
        try:
            url = normalize_instagram_url(urljoin(url, location))
        except ValueError:
            break
        if not url.startswith(_SHARE_PREFIX):
            return url

    raise MediaStageError(
        "download",
        "Instagram did not redirect the share link to a public reel or post. "
        "Open it in a browser and use the direct /reel/ or /p/ URL.",
    )


def _is_https(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        return (
            parsed.scheme == "https"
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
        )
    except ValueError:
        return False


class _Redirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.get_header("Authorization") or not _is_https(newurl):
            raise MediaStageError("download", "SoClip or its CDN returned an unsafe redirect.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _chunks(request: Request, limit: int, deadline: float) -> Iterator[bytes]:
    with build_opener(_Redirects()).open(request, timeout=_SOCKET_TIMEOUT) as response:
        remaining = limit
        while monotonic() < deadline:
            chunk = response.read1(min(64 * 1024, remaining + 1))
            if monotonic() >= deadline:
                break
            if not chunk:
                if response.length:
                    raise MediaStageError("download", "SoClip or its CDN returned incomplete data.")
                return
            remaining -= len(chunk)
            if remaining < 0:
                raise MediaStageError("download", "SoClip response exceeds the size limit.")
            yield chunk
    raise MediaStageError("download", "SoClip download exceeded the time limit.")


def _video_url(payload: dict) -> str:
    if payload.get("success") is True:
        for item in payload["data"]["medias"]:
            if (
                item.get("type") == "video"
                and item.get("ext") == "mp4"
                and isinstance(url := item.get("url"), str)
                and _is_https(url)
            ):
                return url
    raise MediaStageError("download", "SoClip did not return a downloadable MP4.")


def _read_project_key() -> str:
    if os.name != "nt" or not _PROJECT_KEY.is_file():
        return ""

    powershell = (
        Path(os.environ.get("SystemRoot", r"C:\Windows"))
        / "System32"
        / "WindowsPowerShell"
        / "v1.0"
        / "powershell.exe"
    )
    script = (
        "$ErrorActionPreference = 'Stop'; "
        r"Import-Module (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Security"
        r"\Microsoft.PowerShell.Security.psd1'); "
        f"$key = (Get-Content -LiteralPath '{_PROJECT_KEY}' -Raw).Trim() | ConvertTo-SecureString; "
        "[Console]::Write([System.Net.NetworkCredential]::new('', $key).Password)"
    )
    return subprocess.run(
        [str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="ascii",
        timeout=10,
        check=True,
    ).stdout.strip()


def _soclip_api_key() -> str:
    key = os.environ.get("SOCLIP_API_KEY", "").strip()
    if not key:
        try:
            key = _read_project_key()
        except (OSError, subprocess.SubprocessError, UnicodeError):
            raise MediaStageError(
                "download",
                f"Could not unlock {_PROJECT_KEY}. Re-save it as this Windows user "
                "or set SOCLIP_API_KEY.",
            ) from None
    if not re.fullmatch(r"[A-Za-z0-9_-]+", key):
        raise MediaStageError(
            "download",
            f"Set SOCLIP_API_KEY or save a valid Windows-protected key at {_PROJECT_KEY}.",
        )
    return key


def download_instagram_video(
    source_url: str, output: Path, *, use_provider_description: bool
) -> tuple[Path, Path | None]:
    key = _soclip_api_key()
    directory = None
    saved = False
    request_target = "SoClip API"
    try:
        parent = output / "downloads"
        parent.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix="reel-", dir=parent))
        video = directory / "video.mp4"
        description = directory / "video.description"
        deadline = monotonic() + _TOTAL_TIMEOUT
        request = Request(
            _ENDPOINT,
            data=json.dumps({"url": source_url}).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "User-Agent": _USER_AGENT,
            },
        )
        payload = json.loads(b"".join(_chunks(request, _MAX_RESPONSE_BYTES, deadline)))
        media_url = _video_url(payload)
        request_target = "SoClip video download"
        download = Request(media_url, headers={"User-Agent": _USER_AGENT})
        with video.open("xb") as stream:
            for chunk in _chunks(download, _MAX_VIDEO_BYTES, deadline):
                stream.write(chunk)
            if not stream.tell():
                raise MediaStageError("download", "SoClip returned an empty MP4.")
        title = payload["data"].get("title")
        description_path = None
        if use_provider_description and isinstance(title, str) and title.strip():
            raw = title.encode("utf-8")
            if len(raw) <= MAX_DESCRIPTION_BYTES:
                description.write_bytes(raw)
                description_path = description
        saved = True
        return video, description_path
    except HTTPError as error:
        raise MediaStageError("download", f"{request_target} returned HTTP {error.code}.") from None
    except (URLError, OSError, HTTPException, ValueError, TypeError, AttributeError, KeyError):
        raise MediaStageError(
            "download", "Could not retrieve or save the SoClip video. You can use a local video."
        ) from None
    finally:
        if directory is not None and not saved:
            for name in ("video.mp4", "video.description"):
                with suppress(OSError):
                    (directory / name).unlink()
            with suppress(OSError):
                directory.rmdir()
