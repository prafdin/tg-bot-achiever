import pytest

from app.short_videos import has_short_video_link


@pytest.mark.parametrize("url, expected", [
    ("https://www.youtube.com/shorts/abc", True),
    ("https://m.youtube.com/shorts/abc?t=1", True),
    ("youtube.com/shorts/abc", True),
    ("https://www.instagram.com/reel/abc/", True),
    ("https://www.tiktok.com/@user/video/123", True),
    ("https://vm.tiktok.com/abc/", True),
    ("https://vt.tiktok.com/abc/", True),
    ("https://youtube.com/watch?v=abc", False),
    ("https://youtu.be/abc", False),
    ("https://instagram.com/p/abc", False),
    ("https://tiktok.com/@user", False),
    ("https://youtube.com.evil.test/shorts/abc", False),
    ("https://evil.test/youtube.com/shorts/abc", False),
    ("https://instagram.com/reel/", False),
])
def test_url_entity_matches_only_short_video_links(url, expected):
    message = {"text": url, "entities": [{"type": "url", "offset": 0,
                                         "length": len(url.encode("utf-16-le")) // 2}]}
    assert has_short_video_link(message) is expected


def test_text_link_and_utf16_offsets():
    message = {
        "text": "🐘 смотри видео",
        "entities": [{"type": "text_link", "offset": 3, "length": 6,
                      "url": "https://instagram.com/reel/abc"}],
    }
    assert has_short_video_link(message)
    message["entities"] = [{"type": "url", "offset": 3, "length": 6}]
    assert not has_short_video_link(message)


def test_plain_url_after_emoji_uses_utf16_offset():
    url = "https://youtube.com/shorts/abc"
    assert has_short_video_link({
        "text": f"🐘 {url}",
        "entities": [{"type": "url", "offset": 3, "length": len(url)}],
    })


def test_ignores_caption_and_unlinked_text():
    assert not has_short_video_link({"caption": "https://youtube.com/shorts/abc"})
    assert not has_short_video_link({"text": "https://youtube.com/shorts/abc"})
