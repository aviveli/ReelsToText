"""Explicit, single-request acquisition of public social videos via SoClip."""

import json
import os
import re
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from time import monotonic
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from reels_to_text.descriptions import MAX_DESCRIPTION_BYTES
from reels_to_text.media import MediaStageError

_ENDPOINT = "https://api.soclip.dev/v1/media"
_USER_AGENT = "reels-to-text"
_PROJECT_KEY = Path(".tools") / "soclip-api-key.dpapi"
_MAX_SHARE_HOPS = 4
_MAX_RESPONSE_BYTES = 256 * 1024
_MAX_VIDEO_BYTES = 128 * 1024 * 1024
_SOCKET_TIMEOUT = 15
_TOTAL_TIMEOUT = 120
_INVALID_SOCIAL_URL = "Expected a public Instagram, TikTok, or Facebook HTTPS video URL."
_UNSAFE_URL_CHARS = re.compile(r"[\s\x00-\x1f\x7f\\]")
_TOKEN = r"[A-Za-z0-9_-]{1,64}"
_VIDEO_ID = r"[0-9]{1,32}"


@dataclass(frozen=True, slots=True)
class SocialVideoLink:
    platform: Literal["Instagram", "TikTok", "Facebook"]
    url: str
    is_share: bool = False


def parse_social_video_url(value: str) -> SocialVideoLink:
    if _UNSAFE_URL_CHARS.search(value):
        raise ValueError(_INVALID_SOCIAL_URL)
    try:
        parts = urlsplit(value)
    except ValueError:
        raise ValueError(_INVALID_SOCIAL_URL) from None
    host = parts.netloc.lower()
    path = parts.path.removesuffix("/")
    if parts.scheme != "https":
        raise ValueError(_INVALID_SOCIAL_URL)

    if host in {"instagram.com", "www.instagram.com"}:
        if match := re.fullmatch(
            rf"/(reel|p|share(?:/reel|/p)?)/({_TOKEN})", path, re.IGNORECASE | re.ASCII
        ):
            kind, token = match[1].lower(), match[2]
            return SocialVideoLink(
                "Instagram", f"https://www.instagram.com/{kind}/{token}/", kind.startswith("share")
            )
    elif host in {"tiktok.com", "www.tiktok.com", "m.tiktok.com"}:
        if re.fullmatch(rf"/@[A-Za-z0-9._]{{1,64}}/video/{_VIDEO_ID}", path):
            return SocialVideoLink("TikTok", f"https://www.tiktok.com{path}")
        if re.fullmatch(rf"/t/{_TOKEN}", path):
            return SocialVideoLink("TikTok", f"https://www.tiktok.com{path}/", is_share=True)
    elif host in {"vt.tiktok.com", "vm.tiktok.com"} and re.fullmatch(rf"/{_TOKEN}", path):
        return SocialVideoLink("TikTok", f"https://{host}{path}/", is_share=True)
    elif host in {"facebook.com", "www.facebook.com", "m.facebook.com"}:
        if re.fullmatch(
            rf"/(?:reel|(?:[A-Za-z0-9][A-Za-z0-9._-]{{0,99}}/)?videos)/{_VIDEO_ID}", path
        ):
            return SocialVideoLink("Facebook", f"https://www.facebook.com{path}/")
        if path in {"/watch", "/video.php"}:
            ids = parse_qs(parts.query, keep_blank_values=True).get("v", [])
            if len(ids) == 1 and re.fullmatch(_VIDEO_ID, ids[0]):
                return SocialVideoLink("Facebook", f"https://www.facebook.com/watch/?v={ids[0]}")
        if re.fullmatch(rf"/share/r/{_TOKEN}", path):
            # Keep the app's redirect flag, not unrelated tracking parameters.
            flags = parse_qs(parts.query).get("fb_share_wa_redirect")
            query = "?fb_share_wa_redirect=true" if flags == ["true"] else ""
            return SocialVideoLink(
                "Facebook", f"https://www.facebook.com{path}/{query}", is_share=True
            )
    elif host == "fb.watch" and re.fullmatch(rf"/{_TOKEN}", path):
        return SocialVideoLink("Facebook", f"https://fb.watch{path}/", is_share=True)
    raise ValueError(_INVALID_SOCIAL_URL)


def normalize_instagram_url(value: str) -> str:
    try:
        link = parse_social_video_url(value)
        if link.platform == "Instagram":
            return link.url
    except ValueError:
        pass
    raise ValueError("Expected an Instagram HTTPS /reel/, /p/, or /share/ URL or local path.")


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def resolve_social_video_url(url: str) -> str:
    link = parse_social_video_url(url)
    if not link.is_share:
        return link.url

    opener = build_opener(_NoRedirects())
    visited = set()
    platform = link.platform
    for _ in range(_MAX_SHARE_HOPS):
        if link.url in visited:
            break
        visited.add(link.url)
        try:
            with opener.open(link.url, timeout=_SOCKET_TIMEOUT):
                break
        except HTTPError as error:
            with error:
                location = error.headers.get("Location")
                if not location or error.code not in (301, 302, 303, 307, 308):
                    break
        except (OSError, HTTPException, ValueError):
            break
        try:
            if _UNSAFE_URL_CHARS.search(location):
                break
            target = urlsplit(location)
            if (target.scheme or location.startswith("//")) and not target.netloc:
                break
            link = parse_social_video_url(urljoin(link.url, location))
        except ValueError:
            break
        if link.platform != platform:
            break
        if not link.is_share:
            return link.url

    video, direct = (
        ("reel or post", "/reel/ or /p/") if platform == "Instagram" else ("video", "video")
    )
    raise MediaStageError(
        "download",
        f"{platform} did not redirect the share link to a public {video}. "
        f"Open it in a browser and use the direct {direct} URL.",
    )


def resolve_instagram_url(url: str) -> str:
    return resolve_social_video_url(normalize_instagram_url(url))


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


class PrivateContentError(MediaStageError):
    """The provider reliably reported private or login-required content.

    SoClip currently documents no such signal, so acquisition never raises this yet;
    ambiguous failures stay generic rather than being reported as private.
    """


def download_social_video(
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


download_instagram_video = download_social_video
