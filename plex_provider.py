r"""
IVTV Plex Live TV & Custom M3U/XMLTV Sources Provider
Supports:
  1. Native Plex 4-digit PIN authentication (plex.tv/link) & manual X-Plex-Token
  2. Live Plex FAST channel lineup fetching from epg.provider.plex.tv
  3. Generic Custom M3U/M3U8 playlist & optional XMLTV EPG importing
All tokens & URLs are persisted in %APPDATA%\IVTV\ivtv_users.db (app_state).
"""

import json
import os
import re
import time
import urllib.parse
import urllib.request
import uuid
import user_db

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"

def _get_client_id():
    cid = user_db.get_app_state("plex_client_id")
    if not cid:
        cid = f"ivtv-{uuid.uuid4().hex[:16]}"
        user_db.set_app_state("plex_client_id", cid)
    return cid

def _plex_headers(token=None):
    headers = {
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
        "X-Plex-Product": "IVTV 2.0",
        "X-Plex-Version": "2.0",
        "X-Plex-Client-Identifier": _get_client_id(),
        "X-Plex-Platform": "Windows",
        "X-Plex-Device": "IVTV Desktop",
    }
    if token:
        headers["X-Plex-Token"] = token
    return headers

def get_source_config():
    plex_token = user_db.get_app_state("plex_token") or ""
    m3u_url = user_db.get_app_state("custom_m3u_url") or ""
    epg_url = user_db.get_app_state("custom_epg_url") or ""
    return {
        "plexConnected": bool(plex_token),
        "plexTokenMasked": (plex_token[:4] + "••••" + plex_token[-4:]) if len(plex_token) >= 8 else ("••••" if plex_token else ""),
        "m3uUrl": m3u_url,
        "epgUrl": epg_url,
    }

def set_plex_token(token):
    token = (token or "").strip()
    user_db.set_app_state("plex_token", token)
    return get_source_config()

def disconnect_plex():
    user_db.set_app_state("plex_token", "")
    cache_path = os.path.join(user_db.DATA_DIR, "plex_channels_cache.json")
    try:
        if os.path.exists(cache_path):
            os.remove(cache_path)
    except Exception:
        pass
    return get_source_config()

def save_m3u_config(m3u_url="", epg_url=""):
    user_db.set_app_state("custom_m3u_url", (m3u_url or "").strip())
    user_db.set_app_state("custom_epg_url", (epg_url or "").strip())
    return get_source_config()

def create_plex_pin():
    """Creates a 4-character Plex Link PIN (plex.tv/link) for zero-password TV-style sign-in."""
    req = urllib.request.Request(
        "https://plex.tv/api/v2/pins?strong=false",
        data=b"",
        method="POST",
        headers=_plex_headers()
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return {
        "success": True,
        "id": data.get("id"),
        "code": data.get("code"),
        "expiresIn": data.get("expiresIn", 900),
        "linkUrl": "https://plex.tv/link",
    }

def poll_plex_pin(pin_id):
    """Checks if the user completed PIN linking at plex.tv/link; saves token when authorized."""
    if not pin_id:
        return {"success": False, "authorized": False, "error": "Missing PIN id"}
    req = urllib.request.Request(
        f"https://plex.tv/api/v2/pins/{urllib.parse.quote(str(pin_id), safe='')}",
        headers=_plex_headers()
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    token = data.get("authToken")
    if token:
        set_plex_token(token)
        return {"success": True, "authorized": True, "config": get_source_config()}
    return {"success": True, "authorized": False}

def _slugify(text, prefix="plex"):
    clean = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return f"{prefix}-{clean[:40]}" if clean else f"{prefix}-{uuid.uuid4().hex[:8]}"

def fetch_plex_channels(force_refresh=False, limit=60):
    token = user_db.get_app_state("plex_token") or ""
    if not token:
        return []

    cache_path = os.path.join(user_db.DATA_DIR, "plex_channels_cache.json")
    now = time.time()
    if not force_refresh and os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if (now - cached.get("fetched_at", 0)) < 10800 and cached.get("channels"):
                return cached["channels"][:limit]
        except Exception:
            pass

    url = f"https://epg.provider.plex.tv/lineups/plex/channels?X-Plex-Token={urllib.parse.quote(token, safe='')}"
    req = urllib.request.Request(url, headers=_plex_headers(token))
    channels = []
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        raw_chs = data.get("MediaContainer", {}).get("Channel", [])
        seen = set()
        for idx, ch in enumerate(raw_chs):
            title = (ch.get("title") or "").strip()
            if not title:
                continue
            media_list = ch.get("Media") or []
            stream_key = ""
            for m in media_list:
                parts = m.get("Part") or []
                for p in parts:
                    k = p.get("key") or ""
                    if k:
                        stream_key = k
                        break
                if stream_key:
                    break
            if not stream_key:
                continue

            if stream_key.startswith("/"):
                full_stream = f"https://epg.provider.plex.tv{stream_key}"
            else:
                full_stream = stream_key
            sep = "&" if "?" in full_stream else "?"
            if "X-Plex-Token=" not in full_stream:
                full_stream = f"{full_stream}{sep}X-Plex-Token={urllib.parse.quote(token, safe='')}"

            slug = _slugify(ch.get("slug") or title, prefix="plex")
            if slug in seen:
                continue
            seen.add(slug)

            logo = ch.get("thumb") or ""
            genre = "Plex Live TV"
            genres = ch.get("Genre") or []
            if genres and isinstance(genres, list) and isinstance(genres[0], dict):
                genre = genres[0].get("tag") or genre

            ch_num = 700 + len(channels) + 1
            channels.append({
                "id": slug,
                "name": title,
                "number": ch_num,
                "chNumber": ch_num,
                "category": "Plex",
                "genre": genre,
                "logo": logo,
                "badge": "PLEX",
                "directHlsUrl": f"/api/proxy/hls?url={urllib.parse.quote(full_stream, safe='')}",
                "source": "Plex Live TV",
            })

        if channels:
            try:
                with open(cache_path, "w", encoding="utf-8") as f:
                    json.dump({"fetched_at": now, "channels": channels}, f)
            except Exception:
                pass
    except Exception as e:
        print(f"[Plex Provider] Fetch channels notice: {e}")

    return channels[:limit]

def fetch_custom_m3u_channels(force_refresh=False, limit=120):
    m3u_url = user_db.get_app_state("custom_m3u_url") or ""
    if not m3u_url:
        return []

    cache_path = os.path.join(user_db.DATA_DIR, "custom_m3u_cache.json")
    now = time.time()
    if not force_refresh and os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if cached.get("url") == m3u_url and (now - cached.get("fetched_at", 0)) < 3600 and cached.get("channels"):
                return cached["channels"][:limit]
        except Exception:
            pass

    channels = []
    try:
        req = urllib.request.Request(m3u_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=15) as resp:
            text = resp.read().decode("utf-8", errors="ignore")

        lines = [l.strip() for l in text.splitlines() if l.strip()]
        seen = set()
        current_meta = None
        for line in lines:
            if line.startswith("#EXTINF"):
                name = line.rsplit(",", 1)[-1].strip() if "," in line else "Custom Channel"
                logo_m = re.search(r'tvg-logo="([^"]+)"', line)
                group_m = re.search(r'group-title="([^"]+)"', line)
                current_meta = {
                    "name": name,
                    "logo": logo_m.group(1) if logo_m else "",
                    "genre": group_m.group(1) if group_m else "Custom M3U",
                }
            elif not line.startswith("#") and current_meta:
                stream_url = line
                slug = _slugify(current_meta["name"], prefix="m3u")
                if slug not in seen and stream_url.startswith("http"):
                    seen.add(slug)
                    ch_num = 800 + len(channels) + 1
                    channels.append({
                        "id": slug,
                        "name": current_meta["name"],
                        "number": ch_num,
                        "chNumber": ch_num,
                        "category": "Plex",
                        "genre": current_meta["genre"],
                        "logo": current_meta["logo"],
                        "badge": "M3U",
                        "directHlsUrl": f"/api/proxy/hls?url={urllib.parse.quote(stream_url, safe='')}",
                        "source": "Custom M3U",
                    })
                current_meta = None

        if channels:
            try:
                with open(cache_path, "w", encoding="utf-8") as f:
                    json.dump({"url": m3u_url, "fetched_at": now, "channels": channels}, f)
            except Exception:
                pass
    except Exception as e:
        print(f"[M3U Provider] Fetch notice: {e}")

    return channels[:limit]

def get_all_external_channels(force_refresh=False):
    plex_chs = fetch_plex_channels(force_refresh=force_refresh)
    m3u_chs = fetch_custom_m3u_channels(force_refresh=force_refresh)
    return plex_chs + m3u_chs
