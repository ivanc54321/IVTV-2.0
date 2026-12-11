import html as html_lib
import json
import re
import time
import urllib.parse
import urllib.request

BASE_URL = "https://hydrahd.gd"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

_CACHE = {}
_CACHE_TTL = 300  # 5 minutes


def _get_cached(key):
    entry = _CACHE.get(key)
    if entry and (time.time() - entry["ts"] < _CACHE_TTL):
        return entry["data"]
    return None


def _set_cached(key, data):
    _CACHE[key] = {"ts": time.time(), "data": data}


def _fetch_html(url, referer=BASE_URL, timeout=10):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Referer": referer,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def _abs_url(path):
    if not path:
        return ""
    path = path.strip()
    if path.startswith("http://") or path.startswith("https://"):
        return path
    if not path.startswith("/"):
        path = "/" + path
    return BASE_URL + path


def _parse_figures(page_html):
    """Parse <figure class="figured">...</figure> cards from HydraHD HTML."""
    items = []
    seen = set()
    for block in re.findall(r'<figure\s+class=["\']figured["\'][^>]*>.*?</figure>', page_html, re.S | re.I):
        href_m = re.search(r'href=["\']([^"\']+)["\']', block)
        if not href_m:
            continue
        raw_href = href_m.group(1).strip()
        full_url = _abs_url(raw_href)
        if full_url in seen:
            continue
        seen.add(full_url)

        media_type = "series" if "/watchseries/" in raw_href else "movie"

        title_m = re.search(r'<div\s+class=["\']title[^"\']*["\'][^>]*>(.*?)</div>', block, re.S | re.I)
        if not title_m:
            title_m = re.search(r'alt=["\']([^"\']+)["\']', block, re.I)
        title = html_lib.unescape(re.sub(r"<[^>]+>", "", title_m.group(1)).strip()) if title_m else "Untitled"

        poster_m = re.search(r'data-src=["\']([^"\']+)["\']', block, re.I)
        if not poster_m:
            poster_m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', block, re.I)
        poster = poster_m.group(1).strip() if poster_m else ""
        if poster.startswith("/") and "placeholder" in poster:
            poster = ""
        elif poster.startswith("/"):
            poster = _abs_url(poster)

        year_m = re.search(r'>\s*((?:19|20)\d{2})\s*<', block)
        year = year_m.group(1) if year_m else ""

        rating_m = re.search(r'fa-star[^>]*></i>\s*([0-9]+(?:\.[0-9]+)?)', block, re.I)
        rating = rating_m.group(1) if rating_m else ""

        quality_m = re.search(r'>\s*(HD|4K|CAM|TS|SD|FHD)\s*<', block, re.I)
        quality = quality_m.group(1).upper() if quality_m else "HD"

        items.append({
            "title": title,
            "url": full_url,
            "path": raw_href,
            "poster": poster,
            "year": year,
            "rating": rating,
            "quality": quality,
            "type": media_type,
            "source": "hydrahd",
        })
    return items


def _fallback_itunes_search(query, limit=18):
    """Fallback metadata search via public iTunes API if HydraHD is unreachable."""
    results = []
    try:
        q_enc = urllib.parse.quote(query)
        api_url = f"https://itunes.apple.com/search?term={q_enc}&media=movie&entity=movie&limit={limit}"
        raw = _fetch_html(api_url, referer="https://itunes.apple.com/", timeout=6)
        data = json.loads(raw)
        for row in data.get("results", []):
            title = row.get("trackName") or row.get("collectionName") or ""
            if not title:
                continue
            artwork = (row.get("artworkUrl100") or "").replace("100x100bb", "400x600bb")
            year = (row.get("releaseDate") or "")[:4]
            results.append({
                "title": title,
                "url": f"{BASE_URL}/index.php?menu=search&query={urllib.parse.quote(title)}",
                "path": "",
                "poster": artwork,
                "year": year,
                "rating": "",
                "quality": "HD",
                "type": "movie",
                "source": "fallback",
            })
    except Exception:
        pass
    return results


def browse(category="trending", query=""):
    """Browse trending/category items or search HydraHD for movies & TV series."""
    q = (query or "").strip()
    cat = (category or "trending").strip().lower()
    cache_key = f"browse:{cat}:{q.lower()}"
    cached = _get_cached(cache_key)
    if cached is not None:
        return cached

    items = []
    source_used = "hydrahd"
    error_msg = ""

    try:
        if q:
            target = f"{BASE_URL}/index.php?menu=search&query={urllib.parse.quote(q)}"
        elif cat == "movies":
            target = f"{BASE_URL}/movies/popular/"
        elif cat == "series":
            target = f"{BASE_URL}/watchseries/"
        elif cat == "anime":
            target = f"{BASE_URL}/index.php?menu=search&query=anime"
        else:
            target = f"{BASE_URL}/"

        page_html = _fetch_html(target)
        items = _parse_figures(page_html)

        # If homepage trending had fewer figures, also pull /movies/popular/
        if not q and cat == "trending" and len(items) < 12:
            try:
                pop_html = _fetch_html(f"{BASE_URL}/movies/popular/")
                seen_urls = {it["url"] for it in items}
                for it in _parse_figures(pop_html):
                    if it["url"] not in seen_urls:
                        items.append(it)
                        seen_urls.add(it["url"])
            except Exception:
                pass
    except Exception as exc:
        error_msg = str(exc)

    if q and not items:
        fallback = _fallback_itunes_search(q)
        if fallback:
            items = fallback
            source_used = "fallback"

    payload = {
        "success": True,
        "category": cat,
        "query": q,
        "source": source_used,
        "count": len(items),
        "items": items[:36],
        "error": error_msg,
    }
    if items:
        _set_cached(cache_key, payload)
    return payload


def _label_for_embed(embed_url):
    low = embed_url.lower()
    if "vixsrc.to" in low:
        return "VixSrc HD"
    if "vidfast.vc" in low:
        return "VidFast"
    if "1src.org/players" in low:
        return "1Src Player"
    if "1src.org/embed" in low:
        return "1Src Embed"
    if "primesrc.me" in low:
        return "PrimeSrc"
    if "ythd.org" in low:
        return "YtHD"
    if "play.xpass.top" in low:
        return "XPass"
    if "vidup.to" in low:
        return "VidUp"
    if "moviesapi.to" in low:
        return "MoviesAPI"
    if "2embed.cc" in low:
        return "2Embed"
    if "vidy.st" in low:
        return "Vidy"
    if "embedmaster" in low:
        return "EmbedMaster"
    if "airflix" in low:
        return "AirFlix"
    host = urllib.parse.urlparse(embed_url).netloc.replace("www.", "")
    return host or "Server"


def _extract_servers_from_ajax(ajax_html):
    servers = []
    seen = set()
    # Clean HTML entities like &amp;
    cleaned = html_lib.unescape(ajax_html)
    for url in re.findall(r'https?://[^\s"\'<>]+', cleaned):
        low = url.lower()
        if any(skip in low for skip in ("w3.org", "hydrahd.gd/templates", "loadingbar", "movieplayer.php", ".gif", ".png", ".jpg", ".css", ".js")):
            continue
        if url in seen:
            continue
        seen.add(url)
        servers.append({
            "name": _label_for_embed(url),
            "url": url,
        })
    return servers


def _build_tmdb_fallback_servers(tmdb_id, media_type="movie", season=1, episode=1):
    if not tmdb_id:
        return []
    if media_type == "series":
        return [
            {"name": "VidFast", "url": f"https://vidfast.vc/tv/{tmdb_id}/{season}/{episode}?autoPlay=true&theme=e50914"},
            {"name": "1Src Embed", "url": f"https://www.1src.org/embed/tv/{tmdb_id}/{season}/{episode}"},
            {"name": "PrimeSrc", "url": f"https://primesrc.me/embed/tv?tmdb={tmdb_id}&season={season}&episode={episode}"},
            {"name": "VidUp", "url": f"https://vidup.to/tv/{tmdb_id}/{season}/{episode}?autoPlay=true&theme=e50914"},
            {"name": "2Embed", "url": f"https://www.2embed.cc/embedtv/{tmdb_id}&s={season}&e={episode}"},
        ]
    return [
        {"name": "VidFast", "url": f"https://vidfast.vc/movie/{tmdb_id}?autoPlay=true&theme=e50914"},
        {"name": "1Src Embed", "url": f"https://www.1src.org/embed/movie/{tmdb_id}"},
        {"name": "PrimeSrc", "url": f"https://primesrc.me/embed/movie?tmdb={tmdb_id}"},
        {"name": "VidUp", "url": f"https://vidup.to/movie/{tmdb_id}?autoPlay=true&theme=e50914"},
        {"name": "2Embed", "url": f"https://www.2embed.cc/embed/{tmdb_id}"},
    ]


def resolve(target_url, season=1, episode=1):
    """Resolve a HydraHD movie or series URL into playable embed servers (+ seasons/episodes for TV)."""
    clean_url = _abs_url(target_url) if not str(target_url).startswith("http") else str(target_url).strip()
    season = max(1, int(season or 1))
    episode = max(1, int(episode or 1))

    cache_key = f"resolve:{clean_url}:{season}:{episode}"
    cached = _get_cached(cache_key)
    if cached is not None:
        return cached

    is_series = "/watchseries/" in clean_url
    page_html = _fetch_html(clean_url)

    title_m = re.search(r"<h1[^>]*>(.*?)</h1>", page_html, re.S | re.I)
    title = html_lib.unescape(re.sub(r"<[^>]+>", "", title_m.group(1)).strip()) if title_m else "HydraHD Cinema"
    title = re.sub(r"^Watch\s+|\s+Online\s+Free$|\s+Online\s+HD$", "", title, flags=re.I).strip() or "HydraHD Cinema"

    poster_m = re.search(r'<meta\s+property=["\']og:image["\']\s+content=["\']([^"\']+)["\']', page_html, re.I)
    poster = poster_m.group(1).strip() if poster_m else ""

    seasons = {}
    slug = ""
    if is_series:
        ep_matches = re.findall(
            r'data-slug=["\']([^"\']+)["\'][^>]*data-season=["\'](\d+)["\'][^>]*data-episode=["\'](\d+)["\']',
            page_html,
            re.S | re.I,
        )
        for s_slug, s_num, e_num in ep_matches:
            slug = slug or s_slug
            sn = int(s_num)
            en = int(e_num)
            seasons.setdefault(sn, [])
            if en not in seasons[sn]:
                seasons[sn].append(en)
        for sn in seasons:
            seasons[sn].sort()

        if not slug:
            m_slug = re.search(r"/watchseries/([^/]+?)-online-free", clean_url)
            if m_slug:
                slug = m_slug.group(1)

        if slug:
            ep_url = f"{BASE_URL}/watchseries/{slug}-online-free/season/{season}/episode/{episode}"
            try:
                ep_html = _fetch_html(ep_url, referer=clean_url)
            except Exception:
                ep_html = page_html
        else:
            ep_html = page_html
    else:
        ep_html = page_html

    imdb_m = re.search(r'["\']i["\']\s*:\s*["\'](tt\d+)["\']', ep_html)
    tmdb_m = re.search(r'["\']t["\']\s*:\s*["\'](\d+)["\']', ep_html)
    imdb_id = imdb_m.group(1) if imdb_m else ""
    tmdb_id = tmdb_m.group(1) if tmdb_m else ""

    servers = []
    if imdb_id or tmdb_id:
        if is_series:
            ajax_url = f"{BASE_URL}/ajax/tv_0.php?i={urllib.parse.quote(imdb_id)}&t={urllib.parse.quote(tmdb_id)}&s={season}&e={episode}"
        else:
            ajax_url = f"{BASE_URL}/ajax/mov_0.php?i={urllib.parse.quote(imdb_id)}&t={urllib.parse.quote(tmdb_id)}"
        try:
            ajax_html = _fetch_html(ajax_url, referer=clean_url, timeout=10)
            servers = _extract_servers_from_ajax(ajax_html)
        except Exception:
            servers = []

    if not servers and tmdb_id:
        servers = _build_tmdb_fallback_servers(tmdb_id, "series" if is_series else "movie", season, episode)

    # Prefer sandbox-safe, ad-free servers first (MoviesAPI / 2Embed / VixSrc HD), then fallback servers
    priority = {
        "MoviesAPI": 0,
        "2Embed": 1,
        "VixSrc HD": 2,
        "PrimeSrc": 3,
        "1Src Embed": 4,
        "VidFast": 10,
        "VidUp": 11,
        "YtHD": 12,
    }
    servers.sort(key=lambda s: priority.get(s["name"], 50))

    payload = {
        "success": bool(servers),
        "title": title,
        "poster": poster,
        "type": "series" if is_series else "movie",
        "url": clean_url,
        "imdb_id": imdb_id,
        "tmdb_id": tmdb_id,
        "season": season,
        "episode": episode,
        "seasons": {str(k): v for k, v in sorted(seasons.items())},
        "servers": servers,
    }
    if servers:
        _set_cached(cache_key, payload)
    return payload


def extract_stream(embed_url, timeout_ms=7000):
    """Extract a direct playable .m3u8 / .mp4 stream URL from an embed page via headless Chromium."""
    clean_url = str(embed_url or "").strip()
    if not clean_url.startswith(("http://", "https://")):
        return {"success": False, "error": "Invalid embed URL"}

    cache_key = f"stream:{clean_url}"
    cached = _get_cached(cache_key)
    if cached is not None:
        return cached

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return {"success": False, "error": "Playwright not installed"}

    parsed = urllib.parse.urlparse(clean_url)
    default_ref = f"{parsed.scheme}://{parsed.netloc}/"
    found = []

    def _is_media_url(u):
        low = u.lower()
        if any(bad in low for bad in (
            "ping.gif", "doubleclick", "googlesyndication", "googletagmanager",
            "histats", "adsterra", "popcash", "aclib", "adbpage", "monetag",
            ".js", ".css", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".woff", ".ico"
        )):
            return False
        return (
            ".m3u8" in low
            or ".mp4" in low
            or "/playlist/" in low
            or "master.txt" in low
        )

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(user_agent=USER_AGENT)
            page = context.new_page()

            def _on_request(req):
                if _is_media_url(req.url):
                    ref = req.headers.get("referer") or default_ref
                    found.append((req.url, ref))

            page.on("request", _on_request)
            try:
                page.goto(clean_url, wait_until="domcontentloaded", timeout=timeout_ms)
            except Exception:
                pass

            deadline = time.time() + (timeout_ms / 1000.0)
            while not found and time.time() < deadline:
                page.wait_for_timeout(250)

            browser.close()
    except Exception as e:
        return {"success": False, "error": str(e)}

    if not found:
        return {"success": False, "error": "No direct stream found"}

    # Prefer master.m3u8 or /playlist/ over sub-playlists/mp4
    best_url, best_ref = found[0]
    for u, ref in found:
        if "master.m3u8" in u.lower() or "/playlist/" in u.lower():
            best_url, best_ref = u, ref
            break

    result = {
        "success": True,
        "streamUrl": best_url,
        "referer": best_ref,
        "type": "mp4" if ".mp4" in best_url.lower() and ".m3u8" not in best_url.lower() else "hls",
    }
    _set_cached(cache_key, result)
    return result
