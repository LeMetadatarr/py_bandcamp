import html
import json
import re
from urllib.parse import urlsplit

from py_bandcamp.errors import UnreadableReply, unreadable_page
from py_bandcamp.session import HTTP as requests
from py_bandcamp.transport import fetch


def release_key(url):
    """What two links to one release share: the scheme, the query and a final "/" do not count."""
    parts = urlsplit(url)
    return parts.netloc.lower(), parts.path.rstrip("/")


def _parse_iso_duration(iso):
    """Parse an ISO 8601 duration such as 'P00H11M17S' or 'PT1H5M' to total seconds."""
    if not iso:
        return 0
    m = re.fullmatch(r'P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?', iso.strip())
    if not m:
        return 0
    d, h, mn, s = m.groups()
    try:
        return int(int(d or 0) * 86400 + int(h or 0) * 3600 + int(mn or 0) * 60 + float(s or 0))
    except (OverflowError, ValueError):
        return 0


def _extract_blob_from_text(text):
    """Pull and decode the ``data-blob`` JSON from an already-fetched HTML
    string. Returns ``None`` when the blob is absent. Same parsing rules as
    :func:`extract_blob`, exposed separately so callers that already have
    the HTML body don't pay for a second HTTP fetch."""
    for b in text.split("data-blob='")[1:]:
        json_blob = html.unescape(b.split("'")[0])
        return json.loads(json_blob)
    for b in text.split("data-blob=\"")[1:]:
        json_blob = html.unescape(b.split("\"")[0])
        return json.loads(json_blob)
    return None


def known_page(soup):
    """Whether *soup* is a band, album or track page of Bandcamp, or the signup
    page. Only on such a page does "nothing found" mean that there is nothing."""
    return band_page(soup) or signup_page(soup)


def signup_page(soup):
    """Whether *soup* is the page that Bandcamp serves for a name that nobody
    has: the signup form, and no mark of a band."""
    return bool(soup.find(id="signupform")) and not band_page(soup)


def band_page(soup):
    """Whether *soup* has a mark of a band, album or track page."""
    if (soup.find(attrs={"data-band": True}) or soup.find(attrs={"data-tralbum": True})
            or soup.find(id=["band-name-location", "music-grid"])):
        return True
    # an old layout or a custom domain can have the ld+json only
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except (ValueError, RecursionError):
            continue
        if isinstance(data, dict) and data.get("@type") in ("MusicGroup", "MusicAlbum", "MusicRecording"):
            return True
    return False


def extract_blob(url, params=None):
    text = fetch(requests, url, params=params).text
    try:
        return _extract_blob_from_text(text)
    except (ValueError, RecursionError) as error:
        raise unreadable_page(f"the data-blob of {url} is not JSON") from error


def _extract_tralbum(text):
    """Parse the data-tralbum HTML attribute and return the decoded dict."""
    if 'data-tralbum' not in text:
        return {}
    try:
        raw = text.split('data-tralbum="')[1].split('"')[0]
        return json.loads(html.unescape(raw))
    except Exception:
        return {}


def _parse_ldjson(text, clean=False):
    """Parse ld+json from an already-fetched HTML string."""
    if '<script type="application/ld+json">' not in text:  # a JSON reply is not a page
        raise unreadable_page("the page has no ld+json that can be read")
    json_blob = text \
        .split('<script type="application/ld+json">')[-1] \
        .split("</script>")[0]
    try:
        data = json.loads(json_blob)
    except (ValueError, RecursionError) as error:
        raise unreadable_page("the page has no ld+json that can be read") from error
    if not isinstance(data, dict):
        raise unreadable_page("the page has no ld+json that can be read")

    def _clean_list(l):
        for idx, v in enumerate(l):
            if isinstance(v, dict):
                l[idx] = _clean_dict(v)
            if isinstance(v, list):
                l[idx] = _clean_list(v)
        return l

    def _clean_dict(d):
        clean = {}
        for k, v in d.items():
            if isinstance(v, dict):
                v = _clean_dict(v)
            if isinstance(v, list):
                v = _clean_list(v)
            k = k.replace("@", "")
            clean[k] = v
        return clean

    if clean:
        return _clean_dict(data)
    return data


def extract_ldjson_blob(url, clean=False):
    return _parse_ldjson(fetch(requests, url).text, clean=clean)


def get_props(d, props=None):
    props = props or []
    data = {}
    for p in d.get('additionalProperty') or []:
        if p['name'] in props or not props:
            data[p['name']] = p['value']
    return data


def get_stream_data(url):
    text = fetch(requests, url).text

    # ld+json gives metadata; data-tralbum gives the actual streaming URLs
    if '<script type="application/ld+json">' not in text:
        raise unreadable_page(f"No ld+json at {url}")
    ld_blob = text.split('<script type="application/ld+json">')[-1].split("</script>")[0]
    try:
        data = json.loads(ld_blob)
    except (ValueError, RecursionError) as e:
        raise unreadable_page(f"Failed to parse ld+json from {url}: {e}") from e
    if not isinstance(data, dict):
        raise unreadable_page(f"Failed to parse ld+json from {url}")

    tralbum = _extract_tralbum(text)

    artist_data = data.get('byArtist') or {}
    album_data = data.get('inAlbum') or {}
    kws = data.get("keywords", "")
    if isinstance(kws, str):
        kws = kws.split(", ") if kws else []

    result = {
        "categories": data.get("@type"),
        'album_name': album_data.get('name'),
        'artist': artist_data.get('name'),
        'image': data.get('image'),
        "title": data.get('name'),
        "url": url,
        "tags": kws + data.get("tags", [])
    }

    # Try ld+json additionalProperty first (some tracks expose it there)
    for p in data.get('additionalProperty') or []:
        if p['name'] == 'file_mp3-128':
            result["stream"] = p["value"]

    # Fall back to data-tralbum trackinfo (more reliable)
    if "stream" not in result:
        trackinfo = tralbum.get("trackinfo") or []
        if trackinfo:
            mp3 = (trackinfo[0].get("file") or {}).get("mp3-128")
            if mp3:
                result["stream"] = mp3

    return result
