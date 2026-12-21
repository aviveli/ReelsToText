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
TIKTOK = "https://www.tiktok.com/@demo.name/video/1234567890123456789"
FACEBOOK = "https://www.facebook.com/reel/1234567890/"
TIKTOK_SHARE = "https://vt.tiktok.com/Demo123/"
FACEBOOK_SHARE = "https://www.facebook.com/share/r/Demo123/?fb_share_wa_redirect=true"


@pytest.mark.parametrize(
    ("value", "platform", "canonical", "is_share"),
    [
        ("HTTPS://INSTAGRAM.COM/ReEl/ABC?igsh=track", "Instagram", REEL, False),
        ("https://instagram.com/p/ABC/#chapter", "Instagram", POST, False),
        ("https://instagram.com/share/ShareToken", "Instagram", SHARE, True),
        (TIKTOK + "/?utm_source=app", "TikTok", TIKTOK, False),
        ("https://vt.tiktok.com/Demo123/?_r=1", "TikTok", "https://vt.tiktok.com/Demo123/", True),
        ("https://vm.tiktok.com/Demo123", "TikTok", "https://vm.tiktok.com/Demo123/", True),
        ("https://www.tiktok.com/t/Demo123", "TikTok", "https://www.tiktok.com/t/Demo123/", True),
        ("https://m.facebook.com/reel/1234567890/?mibextid=track", "Facebook", FACEBOOK, False),
        (
            "https://facebook.com/watch/?tracking=app&v=1234567890#chapter",
            "Facebook",
            "https://www.facebook.com/watch/?v=1234567890",
            False,
        ),
        (
            "https://www.facebook.com/DemoPage/videos/1234567890?ref=app",
            "Facebook",
            "https://www.facebook.com/DemoPage/videos/1234567890/",
            False,
        ),
        (
            "https://www.facebook.com/share/r/Demo123/?fb_share_wa_redirect=true&mibextid=track",
            "Facebook",
            "https://www.facebook.com/share/r/Demo123/?fb_share_wa_redirect=true",
            True,
        ),
        ("https://fb.watch/Demo123", "Facebook", "https://fb.watch/Demo123/", True),
    ],
)
def test_parse_social_video_url_canonicalizes_supported_links(value, platform, canonical, is_share):
    link = soclip.parse_social_video_url(value)

    assert (link.platform, link.url, link.is_share) == (platform, canonical, is_share)


@pytest.mark.parametrize(
    "value",
    [
        "http://vt.tiktok.com/Demo123/",
        "https://name:password@www.facebook.com/reel/123/",
        "https://www.facebook.com:8443/reel/123/",
        "https://www.facebook.com.example.com/reel/123/",
        "https://[malformed",
        "https://v\tt.tiktok.com/Demo123/",
        "https://www.tiktok.com/@demo/photo/123/",
        "https://www.facebook.com/share/r/",
        "https://www.facebook.com/../videos/123/",
        "https://www.facebook.com/watch/?v=",
        "https://www.facebook.com/watch/?v=123&v=456",
    ],
)
def test_parse_social_video_url_rejects_unsupported_or_malformed_inputs(value):
    with pytest.raises(ValueError, match="public Instagram, TikTok, or Facebook HTTPS video URL"):
        soclip.parse_social_video_url(value)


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


@pytest.mark.parametrize(
    ("share", "intermediate", "location", "direct"),
    [
        (
            TIKTOK_SHARE,
            "https://www.tiktok.com/t/Demo456/",
            TIKTOK + "?utm_source=app",
            TIKTOK,
        ),
        (
            "https://fb.watch/Demo456/",
            FACEBOOK_SHARE,
            "/reel/1234567890/?mibextid=track",
            FACEBOOK,
        ),
    ],
)
def test_social_share_resolves_only_supported_hops(
    monkeypatch, share, intermediate, location, direct
):
    opener = Mock()
    opener.open.side_effect = [
        HTTPError(share, 302, "", {"Location": intermediate}, None),
        HTTPError(intermediate, 307, "", {"Location": location}, None),
    ]
    monkeypatch.setattr(soclip, "build_opener", Mock(return_value=opener))

    assert soclip.resolve_social_video_url(share) == direct
    assert [call.args[0] for call in opener.open.call_args_list] == [share, intermediate]


@pytest.mark.parametrize(
    ("share", "location", "platform"),
    [
        (TIKTOK_SHARE, TIKTOK_SHARE + "?utm_source=again", "TikTok"),
        (TIKTOK_SHARE, FACEBOOK_SHARE, "TikTok"),
        (TIKTOK_SHARE, "http://www.tiktok.com/t/Demo456/", "TikTok"),
        (TIKTOK_SHARE, "https:/Demo456/", "TikTok"),
        (FACEBOOK_SHARE, "https://www.facebook.com.example.com/reel/123/", "Facebook"),
        (FACEBOOK_SHARE, "https://www.face\tbook.com/reel/123/", "Facebook"),
        (FACEBOOK_SHARE, "/login/?next=track", "Facebook"),
        (FACEBOOK_SHARE, TIKTOK, "Facebook"),
    ],
)
def test_social_share_rejects_unsupported_redirects(monkeypatch, share, location, platform):
    opener = Mock()
    opener.open.side_effect = HTTPError(share, 302, "", {"Location": location}, None)
    monkeypatch.setattr(soclip, "build_opener", Mock(return_value=opener))

    with pytest.raises(MediaStageError, match=f"{platform} did not redirect"):
        soclip.resolve_social_video_url(share)
    opener.open.assert_called_once()


@pytest.mark.parametrize("resolves", [True, False])
def test_social_share_allows_at_most_four_redirects(monkeypatch, resolves):
    links = [f"https://vt.tiktok.com/Demo{index}/" for index in range(5)]
    targets = links[1:4] + [TIKTOK if resolves else links[4]]
    opener = Mock()
    opener.open.side_effect = [
        HTTPError(url, 302, "", {"Location": target}, None)
        for url, target in zip(links[:4], targets, strict=True)
    ]
    monkeypatch.setattr(soclip, "build_opener", Mock(return_value=opener))

    if resolves:
        assert soclip.resolve_social_video_url(links[0]) == TIKTOK
    else:
        with pytest.raises(MediaStageError, match="use the direct video URL"):
            soclip.resolve_social_video_url(links[0])
    assert [call.args[0] for call in opener.open.call_args_list] == links[:4]


@pytest.mark.parametrize(
    ("url", "use_env"), [(REEL, True), (POST, False), (TIKTOK, True), (FACEBOOK, True)]
)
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
    video, description = soclip.download_social_video(url, tmp_path, use_provider_description=True)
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
