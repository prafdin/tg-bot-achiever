from urllib.parse import urlsplit


def _is_short_video_url(url):
    if not isinstance(url, str):
        return False
    candidate = url if "://" in url else f"https://{url}"
    try:
        parts = urlsplit(candidate)
        host = parts.hostname.lower() if parts.hostname else ""
    except ValueError:
        return False
    if parts.scheme not in {"http", "https"}:
        return False
    segments = parts.path.strip("/").split("/")
    if host in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        return len(segments) == 2 and segments[0] == "shorts" and bool(segments[1])
    if host in {"instagram.com", "www.instagram.com"}:
        return len(segments) == 2 and segments[0] == "reel" and bool(segments[1])
    if host in {"tiktok.com", "www.tiktok.com"}:
        return (len(segments) == 3 and segments[0].startswith("@")
                and segments[1] == "video" and bool(segments[2]))
    if host in {"vm.tiktok.com", "vt.tiktok.com"}:
        return bool(parts.path.strip("/"))
    return False


def has_short_video_link(message):
    text = message.get("text")
    if not isinstance(text, str):
        return False
    encoded = text.encode("utf-16-le")
    for entity in message.get("entities", ()):
        kind = entity.get("type")
        if kind == "text_link":
            url = entity.get("url")
        elif kind == "url":
            offset, length = entity.get("offset"), entity.get("length")
            if not isinstance(offset, int) or not isinstance(length, int) or offset < 0 or length <= 0:
                continue
            try:
                url = encoded[2 * offset:2 * (offset + length)].decode("utf-16-le")
            except UnicodeDecodeError:
                continue
        else:
            continue
        if _is_short_video_url(url):
            return True
    return False
