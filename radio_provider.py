r"""
IVTV UK Radio Studio Provider
Curated verified UK Hip-Hop & multi-genre radio stations + live Radio Browser UK API
enrichment/search + Icecast/Shoutcast ICY Now-Playing StreamTitle reader.
"""

import json
import os
import re
import time
import urllib.parse
import urllib.request
import user_db

USER_AGENT = "IVTV/2.0 (Windows NT 10.0; Win64; x64)"
CACHE_PATH = os.path.join(user_db.DATA_DIR, "radio_stations_cache.json")
CACHE_TTL = 1800  # 30 minutes

GENRE_META = [
    {"id": "hip-hop", "label": "Hip-Hop", "icon": "🔥", "tags": ["hip-hop", "hiphop", "rap", "grime"]},
    {"id": "rb-soul", "label": "R&B & Soul", "icon": "💜", "tags": ["rnb", "soul", "urban"]},
    {"id": "dance-edm", "label": "Dance & EDM", "icon": "⚡", "tags": ["dance", "electronic", "house", "drum and bass"]},
    {"id": "pop-top-40", "label": "Pop & Hits", "icon": "🎵", "tags": ["pop", "top 40", "hits"]},
    {"id": "80s-90s", "label": "80s & 90s", "icon": "📼", "tags": ["80s", "90s", "classic hits"]},
    {"id": "news-talk", "label": "News & Talk", "icon": "📰", "tags": ["news", "talk", "sport"]},
]

# Curated verified UK radio streams (fast, reliable, zero dead links)
CURATED_STATIONS = [
    # --- HIP-HOP & URBAN UK (inspired by radio-uk.co.uk/genre/hip-hop) ---
    {
        "id": "radio-capital-xtra-london",
        "name": "Capital XTRA London",
        "genre": "hip-hop",
        "genreLabel": "Hip-Hop & Urban",
        "tagline": "Reloaded Hip-Hop, Grime & Afrobeats — London",
        "streamUrl": "https://media-the.musicradio.com/CapitalXTRALondonMP3",
        "logo": "https://static.mytuner.mobi/media/radios-150px/918/capital-xtra-london.ee29bd72.png",
        "codec": "MP3",
        "bitrate": 128,
        "accent": "#00ff88",
        "city": "London, UK",
    },
    {
        "id": "radio-capital-xtra-reloaded",
        "name": "Capital XTRA Reloaded",
        "genre": "hip-hop",
        "genreLabel": "Old Skool Hip-Hop & R&B",
        "tagline": "Non-Stop Classic Hip-Hop, R&B & Garage Anthems",
        "streamUrl": "https://media-the.musicradio.com/CapitalXTRAReloadedMP3",
        "logo": "",
        "codec": "MP3",
        "bitrate": 128,
        "accent": "#00e5ff",
        "city": "London, UK",
    },
    {
        "id": "radio-rinse-fm",
        "name": "Rinse FM",
        "genre": "hip-hop",
        "genreLabel": "Grime, UK Rap & Underground",
        "tagline": "East London Underground — Grime, Rap, Bass & Garage",
        "streamUrl": "https://admin.stream.rinse.fm/proxy/rinse_uk/stream",
        "logo": "",
        "codec": "AAC",
        "bitrate": 128,
        "accent": "#ff4d94",
        "city": "London, UK",
    },
    {
        "id": "radio-reprezent",
        "name": "Reprezent 107.3 FM",
        "genre": "hip-hop",
        "genreLabel": "UK Hip-Hop & Grime",
        "tagline": "South London's Youth Culture, UK Rap & Grime",
        "streamUrl": "https://radio.canstream.co.uk:8022/live.mp3",
        "logo": "",
        "codec": "MP3",
        "bitrate": 128,
        "accent": "#a855f7",
        "city": "Brixton, UK",
    },
    {
        "id": "radio-netil",
        "name": "Netil Radio",
        "genre": "hip-hop",
        "genreLabel": "Hip-Hop, Beats & Eclectic",
        "tagline": "Hackney Independent Hip-Hop, Soul & Beats",
        "streamUrl": "https://netilradio.out.airtime.pro/netilradio_a",
        "logo": "",
        "codec": "MP3",
        "bitrate": 128,
        "accent": "#f59e0b",
        "city": "London, UK",
    },
    {
        "id": "radio-sonic-flow",
        "name": "Sonic Flow Radio",
        "genre": "hip-hop",
        "genreLabel": "Hip-Hop & Chill Beats",
        "tagline": "High-Bitrate UK Hip-Hop & Underground Flows",
        "streamUrl": "https://sonic-flow-radio-1156528a.radiocult.fm/stream",
        "logo": "",
        "codec": "MP3",
        "bitrate": 192,
        "accent": "#22d3ee",
        "city": "UK",
    },
    {
        "id": "radio-global-funk",
        "name": "Global Funk Radio",
        "genre": "hip-hop",
        "genreLabel": "Hip-Hop, Funk & Grooves",
        "tagline": "Old School Hip-Hop, Funk & Rare Grooves",
        "streamUrl": "https://securestreams2.autopo.st:1148/stream",
        "logo": "",
        "codec": "MP3",
        "bitrate": 192,
        "accent": "#34d399",
        "city": "UK",
    },
    # --- R&B & SOUL ---
    {
        "id": "radio-kisstory",
        "name": "KISSTORY",
        "genre": "rb-soul",
        "genreLabel": "Old Skool R&B & Hip-Hop",
        "tagline": "Non-Stop Old Skool Anthems — R&B, Hip-Hop & Garage",
        "streamUrl": "https://stream-al.planetradio.co.uk/kisstory.mp3",
        "logo": "",
        "codec": "MP3",
        "bitrate": 112,
        "accent": "#ec4899",
        "city": "London, UK",
    },
    {
        "id": "radio-smooth-chill",
        "name": "Smooth Chill",
        "genre": "rb-soul",
        "genreLabel": "Chillout & Soul",
        "tagline": "Laid-Back Soul, R&B & Ambient Grooves",
        "streamUrl": "https://media-the.musicradio.com/SmoothChillMP3",
        "logo": "",
        "codec": "MP3",
        "bitrate": 128,
        "accent": "#8b5cf6",
        "city": "UK",
    },
    {
        "id": "radio-smooth-uk",
        "name": "Smooth Radio UK",
        "genre": "rb-soul",
        "genreLabel": "Soul & Easy Listening",
        "tagline": "Always the Best Soul & Relaxing Classics",
        "streamUrl": "https://media-the.musicradio.com/SmoothUKMP3",
        "logo": "",
        "codec": "MP3",
        "bitrate": 128,
        "accent": "#a78bfa",
        "city": "UK",
    },
    # --- DANCE & EDM ---
    {
        "id": "radio-capital-dance",
        "name": "Capital Dance",
        "genre": "dance-edm",
        "genreLabel": "Dance & House",
        "tagline": "The UK's Official Dance Station — 24/7 Club Energy",
        "streamUrl": "https://media-the.musicradio.com/CapitalDanceMP3",
        "logo": "",
        "codec": "MP3",
        "bitrate": 128,
        "accent": "#06b6d4",
        "city": "London, UK",
    },
    {
        "id": "radio-heart-dance",
        "name": "Heart Dance",
        "genre": "dance-edm",
        "genreLabel": "Club Classics & Dance",
        "tagline": "Biggest Club Classics & Feel-Good Dance Anthems",
        "streamUrl": "https://media-the.musicradio.com/HeartDanceMP3",
        "logo": "",
        "codec": "MP3",
        "bitrate": 128,
        "accent": "#f43f5e",
        "city": "UK",
    },
    {
        "id": "radio-kiss-uk",
        "name": "KISS UK",
        "genre": "dance-edm",
        "genreLabel": "Dance, Hip-Hop & R&B",
        "tagline": "The Best Vibes & Energy — London",
        "streamUrl": "https://stream-al.planetradio.co.uk/kissnational.mp3",
        "logo": "",
        "codec": "MP3",
        "bitrate": 112,
        "accent": "#f97316",
        "city": "London, UK",
    },
    # --- POP & HITS ---
    {
        "id": "radio-capital-uk",
        "name": "Capital UK",
        "genre": "pop-top-40",
        "genreLabel": "UK Top 40 & Hit Music",
        "tagline": "The UK's No.1 Hit Music Station",
        "streamUrl": "https://media-the.musicradio.com/CapitalUKMP3",
        "logo": "",
        "codec": "MP3",
        "bitrate": 128,
        "accent": "#3b82f6",
        "city": "London, UK",
    },
    {
        "id": "radio-heart-uk",
        "name": "Heart UK",
        "genre": "pop-top-40",
        "genreLabel": "Feel Good Pop",
        "tagline": "Turn Up The Feel Good",
        "streamUrl": "https://media-the.musicradio.com/HeartUKMP3",
        "logo": "",
        "codec": "MP3",
        "bitrate": 128,
        "accent": "#ef4444",
        "city": "UK",
    },
    # --- 80s & 90s ---
    {
        "id": "radio-heart-80s",
        "name": "Heart 80s",
        "genre": "80s-90s",
        "genreLabel": "80s Throwbacks",
        "tagline": "Non-Stop 80s Feel-Good Classics",
        "streamUrl": "https://media-the.musicradio.com/Heart80sMP3",
        "logo": "",
        "codec": "MP3",
        "bitrate": 128,
        "accent": "#f59e0b",
        "city": "UK",
    },
    {
        "id": "radio-heart-90s",
        "name": "Heart 90s",
        "genre": "80s-90s",
        "genreLabel": "90s Classics",
        "tagline": "Non-Stop 90s Pop, R&B & Dance",
        "streamUrl": "https://media-the.musicradio.com/Heart90sMP3",
        "logo": "",
        "codec": "MP3",
        "bitrate": 128,
        "accent": "#10b981",
        "city": "UK",
    },
    {
        "id": "radio-gold-uk",
        "name": "Gold Radio UK",
        "genre": "80s-90s",
        "genreLabel": "Classic Hits",
        "tagline": "The Greatest Hits of All Time",
        "streamUrl": "https://media-the.musicradio.com/GoldMP3",
        "logo": "",
        "codec": "MP3",
        "bitrate": 128,
        "accent": "#eab308",
        "city": "UK",
    },
    # --- NEWS & TALK ---
    {
        "id": "radio-lbc-uk",
        "name": "LBC UK",
        "genre": "news-talk",
        "genreLabel": "UK News & Debate",
        "tagline": "Leading Britain's Conversation — Live Talk",
        "streamUrl": "https://media-the.musicradio.com/LBCUKMP3",
        "logo": "",
        "codec": "MP3",
        "bitrate": 128,
        "accent": "#38bdf8",
        "city": "London, UK",
    },
    {
        "id": "radio-lbc-news",
        "name": "LBC News",
        "genre": "news-talk",
        "genreLabel": "24/7 Rolling UK News",
        "tagline": "Rolling UK & World Breaking News",
        "streamUrl": "https://media-the.musicradio.com/LBCNewsUKMP3",
        "logo": "",
        "codec": "MP3",
        "bitrate": 128,
        "accent": "#60a5fa",
        "city": "London, UK",
    },
    {
        "id": "radio-classic-fm",
        "name": "Classic FM",
        "genre": "news-talk",
        "genreLabel": "Classical & Relax",
        "tagline": "The World's Greatest Classical Music",
        "streamUrl": "https://media-the.musicradio.com/ClassicFMMP3",
        "logo": "",
        "codec": "MP3",
        "bitrate": 128,
        "accent": "#c084fc",
        "city": "UK",
    },
]


def _slugify(text):
    clean = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return f"radio-{clean[:42]}" if clean else "radio-station"


def _proxy_url(stream_url):
    if not stream_url:
        return ""
    if ".m3u8" in stream_url.lower():
        return f"/api/proxy/hls?url={urllib.parse.quote(stream_url, safe='')}"
    return f"/api/proxy/audio?url={urllib.parse.quote(stream_url, safe='')}"


def _format_station(st):
    stream = st.get("streamUrl") or ""
    return {
        "id": st["id"],
        "name": st["name"],
        "genre": st.get("genre", "hip-hop"),
        "genreLabel": st.get("genreLabel") or "UK Radio",
        "tagline": st.get("tagline") or "Live UK Radio Broadcast",
        "streamUrl": stream,
        "playUrl": _proxy_url(stream),
        "isHls": ".m3u8" in stream.lower(),
        "logo": st.get("logo") or "",
        "codec": st.get("codec") or "MP3",
        "bitrate": st.get("bitrate") or 128,
        "accent": st.get("accent") or "#00ff88",
        "city": st.get("city") or "UK",
    }


def _load_cache():
    try:
        if os.path.exists(CACHE_PATH):
            with open(CACHE_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def _save_cache(cache_obj):
    try:
        os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
        with open(CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(cache_obj, f)
    except Exception:
        pass


def _fetch_radio_browser(params, limit=18):
    """Query public Radio Browser UK API for additional live stations."""
    qs = urllib.parse.urlencode({
        "countrycode": "GB",
        "hidebroken": "true",
        "order": "clickcount",
        "reverse": "true",
        "limit": str(limit),
        **params,
    })
    for host in ("de1.api.radio-browser.info", "nl1.api.radio-browser.info", "at1.api.radio-browser.info"):
        url = f"https://{host}/json/stations/search?{qs}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=6) as r:
                raw = json.loads(r.read().decode("utf-8", errors="ignore"))
                if isinstance(raw, list):
                    return raw
        except Exception:
            continue
    return []


def get_stations(genre="hip-hop", query=""):
    genre = (genre or "hip-hop").strip().lower()
    query = (query or "").strip()

    # Live keyword search across curated + Radio Browser UK
    if query:
        q_low = query.lower()
        results = []
        seen_names = set()
        seen_urls = set()
        for st in CURATED_STATIONS:
            hay = f"{st['name']} {st['genreLabel']} {st['tagline']} {st['genre']}".lower()
            if q_low in hay:
                results.append(_format_station(st))
                seen_names.add(st["name"].lower())
                seen_urls.add(st["streamUrl"].lower())

        rb_items = _fetch_radio_browser({"name": query}, limit=20)
        for item in rb_items:
            name = (item.get("name") or "").strip()
            url = (item.get("url_resolved") or item.get("url") or "").strip()
            if not name or not url or not url.startswith("http"):
                continue
            if name.lower() in seen_names or url.lower() in seen_urls:
                continue
            seen_names.add(name.lower())
            seen_urls.add(url.lower())
            results.append(_format_station({
                "id": _slugify(name),
                "name": name,
                "genre": genre,
                "genreLabel": (item.get("tags") or "UK Radio").split(",")[0].strip().title() or "UK Radio",
                "tagline": item.get("tags") or "Live UK Radio",
                "streamUrl": url,
                "logo": item.get("favicon") or "",
                "codec": (item.get("codec") or "MP3").upper(),
                "bitrate": item.get("bitrate") or 128,
                "accent": "#00ff88",
                "city": item.get("state") or "UK",
            }))
        return {"success": True, "genre": genre, "query": query, "genres": GENRE_META, "stations": results[:36]}

    # Curated stations for the selected genre (or all)
    if genre == "all":
        base = list(CURATED_STATIONS)
    else:
        base = [s for s in CURATED_STATIONS if s["genre"] == genre]

    results = [_format_station(s) for s in base]
    seen_names = {s["name"].lower() for s in base}
    seen_urls = {s["streamUrl"].lower() for s in base}

    # Enrich from Radio Browser UK (cached 30 min per genre)
    genre_info = next((g for g in GENRE_META if g["id"] == genre), None)
    if genre_info:
        cache = _load_cache()
        entry = cache.get(genre)
        now = time.time()
        rb_cached = None
        if entry and (now - entry.get("ts", 0)) < CACHE_TTL:
            rb_cached = entry.get("items", [])
        else:
            collected = []
            for tag in genre_info["tags"][:2]:
                collected.extend(_fetch_radio_browser({"tag": tag}, limit=12))
            rb_cached = []
            for item in collected:
                name = (item.get("name") or "").strip()
                url = (item.get("url_resolved") or item.get("url") or "").strip()
                codec = (item.get("codec") or "MP3").upper()
                if not name or not url or not url.startswith("http"):
                    continue
                if codec not in ("MP3", "AAC", "AAC+", "OGG", "UNKNOWN", ""):
                    continue
                rb_cached.append({
                    "id": _slugify(name),
                    "name": name,
                    "genre": genre,
                    "genreLabel": genre_info["label"],
                    "tagline": (item.get("tags") or f"UK {genre_info['label']} Radio")[:72],
                    "streamUrl": url,
                    "logo": item.get("favicon") or "",
                    "codec": codec or "MP3",
                    "bitrate": item.get("bitrate") or 128,
                    "accent": "#00ff88",
                    "city": item.get("state") or "UK",
                })
            if rb_cached:
                cache[genre] = {"ts": now, "items": rb_cached[:24]}
                _save_cache(cache)

        for st in (rb_cached or []):
            if st["name"].lower() in seen_names or st["streamUrl"].lower() in seen_urls:
                continue
            seen_names.add(st["name"].lower())
            seen_urls.add(st["streamUrl"].lower())
            results.append(_format_station(st))

    return {"success": True, "genre": genre, "query": "", "genres": GENRE_META, "stations": results[:28]}


def fetch_icy_now_playing(stream_url):
    """Briefly connects with Icy-MetaData: 1 to extract live StreamTitle ('Artist - Track')."""
    if not stream_url or not stream_url.startswith("http") or ".m3u8" in stream_url.lower():
        return {"success": False, "title": "", "artist": "", "raw": ""}
    try:
        req = urllib.request.Request(stream_url, headers={
            "User-Agent": USER_AGENT,
            "Icy-MetaData": "1",
        })
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            metaint = resp.headers.get("icy-metaint")
            icy_name = resp.headers.get("icy-name") or ""
            if not metaint:
                return {"success": True, "title": "", "artist": "", "stationName": icy_name, "raw": ""}
            interval = int(metaint)
            if interval <= 0 or interval > 262144:
                return {"success": False, "title": "", "artist": "", "raw": ""}
            # Skip audio bytes until first metadata block
            remaining = interval
            while remaining > 0:
                chunk = resp.read(min(8192, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
            length_byte = resp.read(1)
            if not length_byte:
                return {"success": True, "title": "", "artist": "", "stationName": icy_name, "raw": ""}
            meta_len = length_byte[0] * 16
            if meta_len == 0:
                return {"success": True, "title": "", "artist": "", "stationName": icy_name, "raw": ""}
            meta_bytes = resp.read(meta_len)
            meta_str = meta_bytes.decode("utf-8", errors="ignore").rstrip("\x00")
            m = re.search(r"StreamTitle='([^']*)'", meta_str)
            raw_title = m.group(1).strip() if m else ""
            artist = ""
            title = raw_title
            if " - " in raw_title:
                parts = raw_title.split(" - ", 1)
                artist = parts[0].strip()
                title = parts[1].strip()
            return {
                "success": True,
                "title": title,
                "artist": artist,
                "raw": raw_title,
                "stationName": icy_name,
            }
    except Exception:
        return {"success": False, "title": "", "artist": "", "raw": ""}
