import json
from subprocess import CalledProcessError
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.request import Request

import pytest

from reels_to_text import soclip
from reels_to_text.media import MediaStageError

REEL = "https://www.instagram.com/reel/ABC/"
POST = "https://www.instagram.com/p/ABC/"
SHARE = "https://www.instagram.com/share/ShareToken/"
CDN = "https://cdn.example.com/video?signature=private"


@pytest.mark.parametrize(("kind", "target"), [("reel", REEL), ("p", POST)])
def test_share_resolves_to_direct_url_without_fetching_it(monkeypatch, kind, target):
    intermediate = f"https://www.instagram.com/share/{kind}/OtherToken/"
    opener = Mock()
    opener.open.side_effect = [
        HTTPError(SHARE, 302, "", {"Location": f"/share/{kind}/OtherToken"}, None),
        HTTPError(intermediate, 301, "", {"Location": f"{target}?igsh=track"}, None),
    ]
    monkeypatch.setattr(soclip, "build_opener", Mock(return_value=opener))

    assert soclip.resolve_instagram_url(SHARE) == target
    assert [call.args[0] for call in opener.open.call_args_list] == [SHARE, intermediate]


@pytest.mark.parametrize(
    "location",
    [SHARE, "https://example.com/reel/ABC/", "http://www.instagram.com/p/ABC/", "/accounts/login/"],
)
def test_share_stops_before_following_a_loop_or_unsupported_target(monkeypatch, location):
    opener = Mock()
    opener.open.side_effect = HTTPError(SHARE, 302, "", {"Location": location}, None)
    monkeypatch.setattr(soclip, "build_opener", Mock(return_value=opener))

    with pytest.raises(MediaStageError, match="use the direct /reel/ or /p/ URL"):
        soclip.resolve_instagram_url(SHARE)
    opener.open.assert_called_once()


@pytest.mark.parametrize(("url", "use_env"), [(REEL, True), (POST, False)])
def test_acquisition_uses_one_authenticated_resolution_and_credential_free_download(
    monkeypatch, tmp_path, url, use_env
):
    if use_env:
        monkeypatch.setenv("SOCLIP_API_KEY", "test-key")
    else:
        monkeypatch.delenv("SOCLIP_API_KEY", raising=False)
    saved_key = Mock(return_value="saved-key")
    monkeypatch.setattr(soclip, "_read_project_key", saved_key)
    requests = []

    def chunks(request, limit, deadline):
        requests.append(request)
        if len(requests) == 1:
            yield json.dumps(
                {
                    "success": True,
                    "data": {
                        "title": "תיאור הפוסט",
                        "medias": [
                            {"type": "image", "ext": "jpg", "url": "https://cdn.example.com/photo"},
                            {"type": "video", "ext": "mp4", "url": CDN},
                        ],
                    },
                }
            ).encode()
        else:
            yield b"video"

    monkeypatch.setattr(soclip, "_chunks", chunks)
    video, description = soclip.download_instagram_video(
        url, tmp_path, use_provider_description=True
    )
    resolution, download = requests
    assert resolution.get_header("User-agent") == "reels-to-text"
    if use_env:
        saved_key.assert_not_called()
        assert resolution.get_header("Authorization") == "Bearer test-key"
    else:
        saved_key.assert_called_once()
        assert resolution.get_header("Authorization") == "Bearer saved-key"
    assert json.loads(resolution.data) == {"url": url}
    assert download.full_url == CDN and not download.has_header("Authorization")
    redirected = soclip._Redirects().redirect_request(
        download, None, 302, "", {}, "https://media.example.com/video.mp4"
    )
    assert redirected.get_header("User-agent") == "reels-to-text"
    assert not redirected.has_header("Authorization")
    assert video.read_bytes() == b"video"
    assert description.read_text(encoding="utf-8") == "תיאור הפוסט"


def test_unreadable_saved_key_fails_without_revealing_details_or_calling_soclip(
    monkeypatch, tmp_path
):
    monkeypatch.delenv("SOCLIP_API_KEY", raising=False)
    monkeypatch.setattr(
        soclip,
        "_read_project_key",
        Mock(side_effect=CalledProcessError(1, "powershell", output="private detail")),
    )
    chunks = Mock()
    monkeypatch.setattr(soclip, "_chunks", chunks)

    with pytest.raises(MediaStageError, match="Could not unlock") as exc:
        soclip.download_instagram_video(REEL, tmp_path, use_provider_description=True)
    assert "private detail" not in str(exc.value)
    chunks.assert_not_called()


def test_photo_only_post_fails_without_downloading_media(monkeypatch, tmp_path):
    monkeypatch.setenv("SOCLIP_API_KEY", "test-key")

    def chunks(request, limit, deadline):
        assert request.get_method() == "POST"
        yield b'{"success":true,"data":{"medias":[{"type":"image","ext":"jpg"}]}}'

    monkeypatch.setattr(soclip, "_chunks", chunks)
    with pytest.raises(MediaStageError, match="did not return a downloadable MP4"):
        soclip.download_instagram_video(POST, tmp_path, use_provider_description=True)
    assert not list((tmp_path / "downloads").iterdir())


@pytest.mark.parametrize("target", ["SoClip API", "SoClip video download"])
def test_http_failure_identifies_target_and_removes_partial_files(monkeypatch, tmp_path, target):
    monkeypatch.setenv("SOCLIP_API_KEY", "test-key")
    monkeypatch.setattr(soclip, "_video_url", lambda payload: CDN)

    def chunks(request, limit, deadline):
        if request.get_method() == "POST":
            if target == "SoClip API":
                raise HTTPError(request.full_url, 403, "Forbidden", {}, None)
            yield b"{}"
        else:
            yield b"partial"
            raise HTTPError(CDN, 403, "Expired", {}, None)

    monkeypatch.setattr(soclip, "_chunks", chunks)
    with pytest.raises(MediaStageError, match=f"{target} returned HTTP 403") as exc:
        soclip.download_instagram_video(REEL, tmp_path, use_provider_description=True)
    assert CDN not in str(exc.value)
    assert not list((tmp_path / "downloads").iterdir())


def test_authenticated_resolution_cannot_redirect():
    request = Request("https://api.soclip.dev/v1/media", headers={"Authorization": "Bearer key"})
    with pytest.raises(MediaStageError, match="unsafe redirect"):
        soclip._Redirects().redirect_request(request, None, 302, "", {}, CDN)
