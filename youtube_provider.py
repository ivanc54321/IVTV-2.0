"""
IVTV 2.0 — YouTube & YouTube Music Account, Playlist & Native Stream Provider
Zero external dependencies (100% Python stdlib).

Supports:
1. Official Google OAuth 2.0 (Web Popup + TV Device Code Flow at google.com/device + Refresh Tokens)
2. Zero-Setup Browser Session Sync (SAPISIDHASH Innertube client for Liked Music LM & Personal Playlists)
3. Public/Unlisted Playlist Track Resolver (/api/youtube/playlist?list=...)
4. Zero-"Video Unavailable" Native Stream Resolver (/api/youtube/stream?v=...) using IOS 1080p HLS + ANDROID_VR MP4
"""

import gzip
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

AUTH_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "youtube_auth.json")

WEB_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
IOS_UA = "com.google.ios.youtube/20.03.02 (iPhone16,2; U; CPU iOS 18_2_1 like Mac OS X;)"
ANDROID_UA = "com.google.android.youtube/20.10.38 (Linux; U; Android 14) gzip"
VR_UA = ANDROID_UA

STREAM_RESOLVE_CACHE = {}
LIBRARY_CACHE = {"ts": 0, "data": None}


DEFAULT_WEB_CLIENT_ID = os.environ.get("IVTV_YT_WEB_CLIENT_ID", "")
DEFAULT_WEB_CLIENT_SECRET = os.environ.get("IVTV_YT_WEB_CLIENT_SECRET", "")
DEFAULT_TV_CLIENT_ID = os.environ.get("IVTV_YT_TV_CLIENT_ID", "")
DEFAULT_TV_CLIENT_SECRET = os.environ.get("IVTV_YT_TV_CLIENT_SECRET", "")


def _default_state():
    return {
        "signedIn": False,
        "mode": "",  # "oauth" | "cookie"
        "oauthSource": "",  # "web" | "device"
        "displayName": "",
        "handle": "",
        "avatar": "",
        "clientId": DEFAULT_WEB_CLIENT_ID,
        "clientSecret": DEFAULT_WEB_CLIENT_SECRET,
        "tvClientId": DEFAULT_TV_CLIENT_ID,
        "tvClientSecret": DEFAULT_TV_CLIENT_SECRET,
        "accessToken": "",
        "refreshToken": "",
        "tokenExpiry": 0,
        "cookieHeader": "",
        "deviceFlow": {}
    }


def load_state():
    state = _default_state()
    if os.path.isfile(AUTH_FILE):
        try:
            with open(AUTH_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                state.update(saved)
        except Exception:
            pass
    if not state.get("clientId"):
        state["clientId"] = DEFAULT_WEB_CLIENT_ID
    if not state.get("clientSecret"):
        state["clientSecret"] = DEFAULT_WEB_CLIENT_SECRET
    if not state.get("tvClientId"):
        state["tvClientId"] = DEFAULT_TV_CLIENT_ID
    if not state.get("tvClientSecret"):
        state["tvClientSecret"] = DEFAULT_TV_CLIENT_SECRET
    return state


def save_state(state):
    try:
        with open(AUTH_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
    except Exception as e:
        print(f"[YouTubeProvider] Could not save state: {e}")


def invalidate_library_cache():
    LIBRARY_CACHE["ts"] = 0
    LIBRARY_CACHE["data"] = None


def public_account_status():
    st = load_state()
    return {
        "signedIn": bool(st.get("signedIn") and (st.get("accessToken") or st.get("cookieHeader"))),
        "mode": st.get("mode") or "",
        "displayName": st.get("displayName") or "",
        "handle": st.get("handle") or "",
        "avatar": st.get("avatar") or "",
        "hasClientId": bool(st.get("clientId")),
        "hasClientSecret": bool(st.get("clientSecret")),
        "clientId": st.get("clientId") or DEFAULT_WEB_CLIENT_ID,
        "tvClientId": st.get("tvClientId") or DEFAULT_TV_CLIENT_ID
    }


def sign_out():
    st = load_state()
    # Keep saved OAuth clientId/clientSecret so user doesn't have to re-type them next time
    cleaned = _default_state()
    cleaned["clientId"] = st.get("clientId", "")
    cleaned["clientSecret"] = st.get("clientSecret", "")
    save_state(cleaned)
    invalidate_library_cache()
    return public_account_status()


# ==============================================================================
# 1. COOKIE / BROWSER SESSION PARSER & SAPISIDHASH INNERTUBE CLIENT
# ==============================================================================

def parse_cookie_input(raw_text):
    """
    Accepts any of:
    - Raw Cookie header string: 'SID=...; SAPISID=...; __Secure-3PAPISID=...'
    - Full 'Cookie: ...' HTTP header or cURL command pasted from DevTools
    - Netscape cookies.txt lines
    """
    text = (raw_text or "").strip()
    if not text:
        return ""

    # Extract from cURL -H 'Cookie: ...' or -b '...'
    curl_match = re.search(r"(?:-H\s+['\"]cookie:\s*|(?:-b|--cookie)\s+['\"])([^'\"]+)", text, re.I)
    if curl_match:
        text = curl_match.group(1).strip()

    if text.lower().startswith("cookie:"):
        text = text.split(":", 1)[1].strip()

    # Netscape cookies.txt format (tab-separated lines)
    if "\t" in text and ("youtube.com" in text or "google.com" in text):
        pairs = []
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") and not line.startswith("#HttpOnly_"):
                continue
            if line.startswith("#HttpOnly_"):
                line = line[len("#HttpOnly_"):]
            cols = line.split("\t")
            if len(cols) >= 7 and ("youtube.com" in cols[0] or "google.com" in cols[0]):
                pairs.append(f"{cols[5]}={cols[6]}")
        if pairs:
            return "; ".join(pairs)

    # Single-line or multi-line key=value pairs
    cleaned_lines = [ln.strip() for ln in text.splitlines() if "=" in ln]
    joined = "; ".join(cleaned_lines)
    return re.sub(r";\s*;+", "; ", joined).strip("; ")


def _extract_cookie_map(cookie_header):
    cmap = {}
    for part in (cookie_header or "").split(";"):
        if "=" in part:
            k, v = part.strip().split("=", 1)
            cmap[k.strip()] = v.strip()
    return cmap


def _build_sapisidhash(cookie_header, origin="https://www.youtube.com"):
    cmap = _extract_cookie_map(cookie_header)
    sapisid = cmap.get("SAPISID") or cmap.get("__Secure-3PAPISID") or cmap.get("__Secure-1PAPISID")
    if not sapisid:
        return ""
    ts = int(time.time())
    digest = hashlib.sha1(f"{ts} {sapisid} {origin}".encode("utf-8")).hexdigest()
    return f"SAPISIDHASH {ts}_{digest}"


def _innertube_post(endpoint_url, payload, cookie_header="", origin="https://www.youtube.com"):
    headers = {
        "Content-Type": "application/json",
        "User-Agent": WEB_UA,
        "Accept-Language": "en-GB,en;q=0.9",
        "Origin": origin,
        "Referer": origin + "/",
        "X-Youtube-Client-Name": "67" if "music.youtube.com" in origin else "1",
        "X-Youtube-Client-Version": "1.20250219.01.00" if "music.youtube.com" in origin else "2.20250220.01.00"
    }
    if cookie_header:
        headers["Cookie"] = cookie_header
        auth = _build_sapisidhash(cookie_header, origin)
        if auth:
            headers["Authorization"] = auth
            headers["X-Origin"] = origin
            headers["X-Goog-AuthUser"] = "0"
    else:
        headers["Cookie"] = "SOCS=CAI"

    req = urllib.request.Request(
        endpoint_url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore"))


def save_cookie_session(raw_cookie):
    cookie_header = parse_cookie_input(raw_cookie)
    cmap = _extract_cookie_map(cookie_header)
    has_auth = any(k in cmap for k in ("SAPISID", "__Secure-3PAPISID", "__Secure-1PAPISID", "SID", "__Secure-3PSID"))
    if not cookie_header or not has_auth:
        raise ValueError(
            "No valid YouTube session cookies found (missing SAPISID / __Secure-3PAPISID). "
            "Make sure you are signed into YouTube or YouTube Music first."
        )

    # Fetch profile metadata via Innertube account_menu
    display_name = "YouTube Signed In"
    handle = ""
    avatar = ""
    try:
        ctx = {"context": {"client": {"clientName": "WEB", "clientVersion": "2.20250220.01.00", "hl": "en", "gl": "GB"}}}
        acc = _innertube_post("https://www.youtube.com/youtubei/v1/account/account_menu?prettyPrint=false", ctx, cookie_header, "https://www.youtube.com")
        acc_str = json.dumps(acc)
        name_m = re.search(r'"accountName":\s*\{"simpleText":\s*"([^"]+)"', acc_str)
        if name_m:
            display_name = name_m.group(1)
        handle_m = re.search(r'"channelHandle":\s*\{"simpleText":\s*"([^"]+)"', acc_str)
        if handle_m:
            handle = handle_m.group(1)
        av_m = re.search(r'"accountPhoto":\s*\{"thumbnails":\s*\[\{"url":\s*"([^"]+)"', acc_str)
        if av_m:
            avatar = av_m.group(1)
    except Exception as e:
        print(f"[YouTubeProvider] Account profile lookup warning: {e}")

    st = load_state()
    st["signedIn"] = True
    st["mode"] = "cookie"
    st["cookieHeader"] = cookie_header
    st["displayName"] = display_name
    st["handle"] = handle
    st["avatar"] = avatar
    save_state(st)
    invalidate_library_cache()
    return public_account_status()


# ==============================================================================
# 2. GOOGLE OAUTH 2.0 (WEB POPUP + TV DEVICE CODE FLOW + TOKEN REFRESH)
# ==============================================================================

def save_oauth_credentials(client_id, client_secret="", tv_client_id="", tv_client_secret=""):
    st = load_state()
    if client_id is not None and client_id.strip():
        st["clientId"] = client_id.strip()
    if client_secret is not None and client_secret.strip():
        st["clientSecret"] = client_secret.strip()
    if tv_client_id is not None and tv_client_id.strip():
        st["tvClientId"] = tv_client_id.strip()
    if tv_client_secret is not None and tv_client_secret.strip():
        st["tvClientSecret"] = tv_client_secret.strip()
    save_state(st)
    return public_account_status()


def save_oauth_token(access_token, refresh_token="", expires_in=3600, oauth_source="web"):
    if not access_token:
        raise ValueError("Missing access token")

    st = load_state()
    st["accessToken"] = access_token
    if refresh_token:
        st["refreshToken"] = refresh_token
    st["tokenExpiry"] = int(time.time()) + int(expires_in or 3600) - 60
    st["signedIn"] = True
    st["mode"] = "oauth"
    st["oauthSource"] = oauth_source or st.get("oauthSource") or "web"

    # Fetch user's YouTube channel profile
    try:
        prof = _yt_data_api_get("channels", {"part": "snippet", "mine": "true"}, access_token)
        items = prof.get("items") or []
        if items:
            snip = items[0].get("snippet") or {}
            st["displayName"] = snip.get("title") or "Google YouTube Account"
            st["handle"] = snip.get("customUrl") or ""
            st["avatar"] = ((snip.get("thumbnails") or {}).get("default") or {}).get("url") or ""
        elif not st.get("displayName"):
            st["displayName"] = "Google YouTube Account"
    except Exception as e:
        print(f"[YouTubeProvider] OAuth channel snippet warning: {e}")
        if not st.get("displayName"):
            st["displayName"] = "Google YouTube Account"

    save_state(st)
    invalidate_library_cache()
    return public_account_status()


def _get_valid_oauth_token(st):
    token = st.get("accessToken") or ""
    expiry = st.get("tokenExpiry") or 0
    if token and time.time() < expiry:
        return token

    refresh_token = st.get("refreshToken") or ""
    use_tv = st.get("oauthSource") == "device"
    client_id = (st.get("tvClientId") if use_tv else st.get("clientId")) or DEFAULT_TV_CLIENT_ID
    client_secret = (st.get("tvClientSecret") if use_tv else st.get("clientSecret")) or DEFAULT_TV_CLIENT_SECRET
    if refresh_token and client_id:
        try:
            form = {
                "client_id": client_id,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token"
            }
            if client_secret:
                form["client_secret"] = client_secret
            req = urllib.request.Request(
                "https://oauth2.googleapis.com/token",
                data=urllib.parse.urlencode(form).encode("utf-8"),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                tdata = json.loads(resp.read().decode("utf-8"))
            if tdata.get("access_token"):
                st["accessToken"] = tdata["access_token"]
                st["tokenExpiry"] = int(time.time()) + int(tdata.get("expires_in", 3600)) - 60
                save_state(st)
                return st["accessToken"]
        except Exception as e:
            print(f"[YouTubeProvider] OAuth refresh warning: {e}")

    return token


def start_device_code_flow(client_id="", client_secret=""):
    st = load_state()
    cid = (client_id or st.get("tvClientId") or st.get("clientId") or "").strip()
    csec = (client_secret or st.get("tvClientSecret") or st.get("clientSecret") or "").strip()
    if not cid:
        raise ValueError("Enter a Google OAuth Client ID (TVs and Limited-Input devices) first.")

    if client_id and client_id.strip():
        st["tvClientId"] = client_id.strip()
        if not st.get("clientId"):
            st["clientId"] = client_id.strip()
    if csec:
        st["tvClientSecret"] = csec
        if not st.get("clientSecret"):
            st["clientSecret"] = csec

    form = urllib.parse.urlencode({
        "client_id": cid,
        "scope": "https://www.googleapis.com/auth/youtube.readonly"
    }).encode("utf-8")

    req = urllib.request.Request(
        "https://oauth2.googleapis.com/device/code",
        data=form,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as he:
        err_body = he.read().decode("utf-8", errors="ignore")
        raise ValueError(f"Google Device Code error: {err_body or he.reason}")

    st["deviceFlow"] = {
        "device_code": data.get("device_code", ""),
        "user_code": data.get("user_code", ""),
        "verification_url": data.get("verification_url") or data.get("verification_uri") or "https://www.google.com/device",
        "interval": int(data.get("interval", 5)),
        "expires_at": int(time.time()) + int(data.get("expires_in", 1800))
    }
    save_state(st)
    return {
        "success": True,
        "userCode": st["deviceFlow"]["user_code"],
        "verificationUrl": st["deviceFlow"]["verification_url"],
        "interval": st["deviceFlow"]["interval"]
    }


def poll_device_code_flow():
    st = load_state()
    df = st.get("deviceFlow") or {}
    device_code = df.get("device_code") or ""
    cid = st.get("tvClientId") or st.get("clientId") or ""
    csec = st.get("tvClientSecret") or st.get("clientSecret") or ""
    if not device_code or not cid:
        return {"success": False, "status": "expired", "error": "No active TV code session."}

    if time.time() > (df.get("expires_at") or 0):
        return {"success": False, "status": "expired", "error": "Activation code expired. Generate a new code."}

    form_dict = {
        "client_id": cid,
        "code": device_code,
        "grant_type": "urn:ietf:params:oauth:grant-type:device_code"
    }
    if csec:
        form_dict["client_secret"] = csec

    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token",
        data=urllib.parse.urlencode(form_dict).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            tdata = json.loads(resp.read().decode("utf-8"))
        if tdata.get("access_token"):
            st["deviceFlow"] = {}
            save_state(st)
            status = save_oauth_token(
                tdata["access_token"],
                tdata.get("refresh_token", ""),
                tdata.get("expires_in", 3600),
                oauth_source="device"
            )
            return {"success": True, "status": "connected", "account": status}
    except urllib.error.HTTPError as he:
        body = he.read().decode("utf-8", errors="ignore")
        if "authorization_pending" in body or "slow_down" in body:
            return {"success": True, "status": "pending"}
        return {"success": False, "status": "error", "error": body or str(he)}
    except Exception as e:
        return {"success": False, "status": "error", "error": str(e)}

    return {"success": True, "status": "pending"}


def _yt_data_api_get(resource, params, access_token):
    qs = urllib.parse.urlencode(params)
    url = f"https://www.googleapis.com/youtube/v3/{resource}?{qs}"
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json"
    })
    with urllib.request.urlopen(req, timeout=12) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore"))


# ==============================================================================
# 3. PERSONAL LIBRARY & PLAYLIST TRACK EXTRACTORS (LIKED MUSIC LM + MY PLAYLISTS)
# ==============================================================================

def _runs_text(obj):
    if not isinstance(obj, dict):
        return ""
    if "simpleText" in obj:
        return str(obj["simpleText"])
    runs = obj.get("runs") or []
    return "".join(str(r.get("text", "")) for r in runs if isinstance(r, dict))


def _best_thumb(thumbs_container, fallback_vid=""):
    thumbs = []
    if isinstance(thumbs_container, dict):
        if "thumbnails" in thumbs_container:
            thumbs = thumbs_container.get("thumbnails") or []
        elif "musicThumbnailRenderer" in thumbs_container:
            thumbs = ((thumbs_container["musicThumbnailRenderer"].get("thumbnail") or {}).get("thumbnails")) or []
    elif isinstance(thumbs_container, list):
        thumbs = thumbs_container

    if thumbs and isinstance(thumbs[-1], dict) and thumbs[-1].get("url"):
        return thumbs[-1]["url"]
    if fallback_vid:
        return f"https://i.ytimg.com/vi/{fallback_vid}/hqdefault.jpg"
    return "assets/images/hero-cinema-neon.jpg"


def _extract_tracks_from_innertube(data, max_items=80):
    tracks = []
    seen = set()

    def walk(node):
        if len(tracks) >= max_items:
            return
        if isinstance(node, dict):
            # 1. Standard YouTube playlistVideoRenderer / videoRenderer
            pvr = node.get("playlistVideoRenderer") or node.get("videoRenderer")
            if isinstance(pvr, dict) and pvr.get("videoId"):
                vid = pvr["videoId"]
                is_playable = pvr.get("isPlayable", True)
                if vid not in seen and is_playable is not False:
                    title = _runs_text(pvr.get("title"))
                    if title and title not in ("[Deleted video]", "[Private video]"):
                        seen.add(vid)
                        owner = _runs_text(pvr.get("shortBylineText") or pvr.get("ownerText")) or "YouTube"
                        dur = _runs_text(pvr.get("lengthText")) or "TRACK"
                        tracks.append({
                            "videoId": vid,
                            "title": title,
                            "channel": owner,
                            "duration": dur,
                            "isLive": False,
                            "thumbnail": _best_thumb(pvr.get("thumbnail"), vid)
                        })
                return

            # 2. YouTube Music musicResponsiveListItemRenderer (VLLM Liked Music & YTM Playlists)
            mrl = node.get("musicResponsiveListItemRenderer")
            if isinstance(mrl, dict):
                pid_data = mrl.get("playlistItemData") or {}
                vid = pid_data.get("videoId") or ""
                if not vid:
                    m_str = json.dumps(mrl.get("overlay") or {})
                    vm = re.search(r'"videoId":\s*"([a-zA-Z0-9_-]{11})"', m_str)
                    if vm:
                        vid = vm.group(1)
                if vid and vid not in seen:
                    cols = mrl.get("flexColumns") or []
                    title = ""
                    artist = "YouTube Music"
                    if len(cols) >= 1:
                        title = _runs_text((cols[0].get("musicResponsiveListItemFlexColumnRenderer") or {}).get("text"))
                    if len(cols) >= 2:
                        artist_raw = _runs_text((cols[1].get("musicResponsiveListItemFlexColumnRenderer") or {}).get("text"))
                        if artist_raw:
                            artist = artist_raw.split("•")[0].strip() or artist_raw
                    fixed_cols = mrl.get("fixedColumns") or []
                    dur = "MUSIC"
                    if fixed_cols:
                        dur = _runs_text((fixed_cols[0].get("musicResponsiveListItemFixedColumnRenderer") or {}).get("text")) or "MUSIC"
                    if title:
                        seen.add(vid)
                        tracks.append({
                            "videoId": vid,
                            "title": title,
                            "channel": artist,
                            "duration": dur,
                            "isLive": False,
                            "isYouTubeMusic": True,
                            "thumbnail": _best_thumb(mrl.get("thumbnail"), vid)
                        })
                return

            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    return tracks


def _extract_playlists_from_innertube(data, max_items=50):
    playlists = []
    seen = set()

    def walk(node):
        if len(playlists) >= max_items:
            return
        if isinstance(node, dict):
            # 1. YouTube lockupViewModel (modern FEplaylist_aggregation)
            lvm = node.get("lockupViewModel")
            if isinstance(lvm, dict) and lvm.get("contentType") == "LOCKUP_CONTENT_TYPE_PLAYLIST":
                pl_id = lvm.get("contentId") or ""
                if pl_id and pl_id not in seen and pl_id not in ("WL",):
                    seen.add(pl_id)
                    lstr = json.dumps(lvm)
                    tm = re.search(r'"title":\s*\{"content":\s*"([^"]+)"', lstr)
                    title = tm.group(1) if tm else f"Playlist ({pl_id})"
                    im = re.search(r'"url":\s*"(https://i\.ytimg\.com/[^"]+|https://yt3\.[^"]+|https://lh3\.[^"]+)"', lstr)
                    thumb = im.group(1) if im else "assets/images/hero-cinema-neon.jpg"
                    cm = re.search(r'"text":\s*"(\d+\s+(?:videos?|songs?|tracks?))"', lstr, re.I)
                    count_txt = cm.group(1) if cm else "Playlist"
                    playlists.append({
                        "playlistId": pl_id,
                        "title": title,
                        "countText": count_txt,
                        "thumbnail": thumb
                    })
                return

            # 2. Classic gridPlaylistRenderer / playlistRenderer
            gpr = node.get("gridPlaylistRenderer") or node.get("playlistRenderer")
            if isinstance(gpr, dict) and gpr.get("playlistId"):
                pl_id = gpr["playlistId"]
                if pl_id not in seen and pl_id not in ("WL",):
                    seen.add(pl_id)
                    title = _runs_text(gpr.get("title")) or "Playlist"
                    cnt = _runs_text(gpr.get("videoCountText") or gpr.get("videoCountShortText")) or "Playlist"
                    playlists.append({
                        "playlistId": pl_id,
                        "title": title,
                        "countText": cnt,
                        "thumbnail": _best_thumb(gpr.get("thumbnail") or (gpr.get("thumbnails") or [{}])[0])
                    })
                return

            # 3. YouTube Music musicTwoRowItemRenderer (FEmusic_liked_playlists)
            mtr = node.get("musicTwoRowItemRenderer")
            if isinstance(mtr, dict):
                nav = ((mtr.get("navigationEndpoint") or {}).get("browseEndpoint") or {})
                bid = nav.get("browseId") or ""
                if bid.startswith("VL"):
                    pl_id = bid[2:]
                    if pl_id and pl_id not in seen:
                        seen.add(pl_id)
                        title = _runs_text(mtr.get("title")) or "Music Playlist"
                        sub = _runs_text(mtr.get("subtitle")) or "YouTube Music"
                        playlists.append({
                            "playlistId": pl_id,
                            "title": title,
                            "countText": sub,
                            "isYouTubeMusic": True,
                            "thumbnail": _best_thumb(mtr.get("thumbnailRenderer"))
                        })
                return

            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    return playlists


def get_personal_library(force_refresh=False):
    st = load_state()
    if not st.get("signedIn"):
        return {
            "success": True,
            "signedIn": False,
            "account": public_account_status(),
            "likedMusic": [],
            "playlists": []
        }

    if not force_refresh and LIBRARY_CACHE["data"] and (time.time() - LIBRARY_CACHE["ts"] < 180):
        return LIBRARY_CACHE["data"]

    liked_music = []
    playlists = []

    if st.get("mode") == "oauth":
        token = _get_valid_oauth_token(st)
        if token:
            try:
                liked_res = _yt_data_api_get(
                    "videos",
                    {"part": "snippet,contentDetails", "myRating": "like", "maxResults": "50"},
                    token
                )
                for v in liked_res.get("items") or []:
                    vid = v.get("id")
                    snip = v.get("snippet") or {}
                    if vid:
                        liked_music.append({
                            "videoId": vid,
                            "title": snip.get("title") or "Liked Track",
                            "channel": snip.get("channelTitle") or "YouTube Music",
                            "duration": "LIKED",
                            "isLive": False,
                            "isYouTubeMusic": True,
                            "thumbnail": ((snip.get("thumbnails") or {}).get("high") or {}).get("url")
                                         or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
                        })
            except Exception as e:
                print(f"[YouTubeProvider] OAuth liked fetch warning: {e}")

            try:
                pl_res = _yt_data_api_get(
                    "playlists",
                    {"part": "snippet,contentDetails", "mine": "true", "maxResults": "50"},
                    token
                )
                for p in pl_res.get("items") or []:
                    pid = p.get("id")
                    snip = p.get("snippet") or {}
                    cnt = ((p.get("contentDetails") or {}).get("itemCount"))
                    if pid:
                        playlists.append({
                            "playlistId": pid,
                            "title": snip.get("title") or "My Playlist",
                            "countText": f"{cnt} items" if cnt is not None else "Playlist",
                            "thumbnail": ((snip.get("thumbnails") or {}).get("high") or {}).get("url")
                                         or ((snip.get("thumbnails") or {}).get("medium") or {}).get("url")
                                         or "assets/images/hero-cinema-neon.jpg"
                        })
            except Exception as e:
                print(f"[YouTubeProvider] OAuth playlists fetch warning: {e}")

    elif st.get("mode") == "cookie" and st.get("cookieHeader"):
        cookie = st["cookieHeader"]
        # 1. Fetch YouTube Music Liked Music (VLLM) first, then merge/fallback with YouTube Liked Videos (VLLL)
        try:
            ytm_payload = {
                "browseId": "VLLM",
                "context": {"client": {"clientName": "WEB_REMIX", "clientVersion": "1.20250219.01.00", "hl": "en", "gl": "GB"}}
            }
            ytm_data = _innertube_post("https://music.youtube.com/youtubei/v1/browse?prettyPrint=false", ytm_payload, cookie, "https://music.youtube.com")
            liked_music.extend(_extract_tracks_from_innertube(ytm_data, 80))
        except Exception as e:
            print(f"[YouTubeProvider] YTM VLLM warning: {e}")

        if len(liked_music) < 5:
            try:
                yt_ll_payload = {
                    "browseId": "VLLL",
                    "context": {"client": {"clientName": "WEB", "clientVersion": "2.20250220.01.00", "hl": "en", "gl": "GB"}}
                }
                ll_data = _innertube_post("https://www.youtube.com/youtubei/v1/browse?prettyPrint=false", yt_ll_payload, cookie, "https://www.youtube.com")
                seen_v = {t["videoId"] for t in liked_music}
                for t in _extract_tracks_from_innertube(ll_data, 60):
                    if t["videoId"] not in seen_v:
                        seen_v.add(t["videoId"])
                        liked_music.append(t)
            except Exception as e:
                print(f"[YouTubeProvider] YT VLLL warning: {e}")

        # 2. Fetch Personal & Saved Playlists (YouTube Music + YouTube)
        seen_pl = set()
        try:
            ytm_pl_payload = {
                "browseId": "FEmusic_liked_playlists",
                "context": {"client": {"clientName": "WEB_REMIX", "clientVersion": "1.20250219.01.00", "hl": "en", "gl": "GB"}}
            }
            ytm_pl_data = _innertube_post("https://music.youtube.com/youtubei/v1/browse?prettyPrint=false", ytm_pl_payload, cookie, "https://music.youtube.com")
            for p in _extract_playlists_from_innertube(ytm_pl_data, 40):
                if p["playlistId"] not in seen_pl and p["playlistId"] not in ("LM", "SE"):
                    seen_pl.add(p["playlistId"])
                    playlists.append(p)
        except Exception as e:
            print(f"[YouTubeProvider] YTM playlists warning: {e}")

        try:
            yt_pl_payload = {
                "browseId": "FEplaylist_aggregation",
                "context": {"client": {"clientName": "WEB", "clientVersion": "2.20250220.01.00", "hl": "en", "gl": "GB"}}
            }
            yt_pl_data = _innertube_post("https://www.youtube.com/youtubei/v1/browse?prettyPrint=false", yt_pl_payload, cookie, "https://www.youtube.com")
            for p in _extract_playlists_from_innertube(yt_pl_data, 40):
                if p["playlistId"] not in seen_pl and p["playlistId"] not in ("LM", "LL"):
                    seen_pl.add(p["playlistId"])
                    playlists.append(p)
        except Exception as e:
            print(f"[YouTubeProvider] YT playlists warning: {e}")

    result = {
        "success": True,
        "signedIn": True,
        "account": public_account_status(),
        "likedMusic": liked_music,
        "playlists": playlists
    }
    LIBRARY_CACHE["ts"] = time.time()
    LIBRARY_CACHE["data"] = result
    return result


def get_playlist_tracks(playlist_id):
    pid = (playlist_id or "").strip()
    if not pid:
        raise ValueError("Missing playlist ID")
    if pid.startswith("VL"):
        pid = pid[2:]

    st = load_state()

    # Special case: LM (Liked Music) or LL (Liked Videos)
    if pid in ("LM", "LL"):
        lib = get_personal_library()
        return {
            "success": True,
            "playlistId": pid,
            "title": "Liked Music" if pid == "LM" else "Liked Videos",
            "items": lib.get("likedMusic") or []
        }

    # 1. Try OAuth YouTube Data API v3 if signed in via OAuth
    if st.get("signedIn") and st.get("mode") == "oauth":
        token = _get_valid_oauth_token(st)
        if token:
            try:
                res = _yt_data_api_get(
                    "playlistItems",
                    {"part": "snippet,contentDetails", "playlistId": pid, "maxResults": "50"},
                    token
                )
                items = []
                for it in res.get("items") or []:
                    snip = it.get("snippet") or {}
                    vid = ((snip.get("resourceId") or {}).get("videoId")) or ((it.get("contentDetails") or {}).get("videoId"))
                    title = snip.get("title") or ""
                    if vid and title not in ("Deleted video", "Private video"):
                        items.append({
                            "videoId": vid,
                            "title": title,
                            "channel": snip.get("videoOwnerChannelTitle") or snip.get("channelTitle") or "YouTube",
                            "duration": "PLAYLIST",
                            "isLive": False,
                            "thumbnail": ((snip.get("thumbnails") or {}).get("high") or {}).get("url")
                                         or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
                        })
                if items:
                    return {"success": True, "playlistId": pid, "title": "Playlist", "items": items}
            except Exception as e:
                print(f"[YouTubeProvider] OAuth playlistItems warning: {e}")

    # 2. Innertube browse VL<pid> (works for signed-in cookie sessions AND any public/unlisted playlist!)
    cookie = st.get("cookieHeader", "") if st.get("signedIn") and st.get("mode") == "cookie" else ""
    tracks = []
    pl_title = "Playlist"

    # Try YouTube Music first for RDCLAK / OLAK / music playlists, then standard YouTube
    try_music_first = pid.startswith(("RD", "OLAK"))
    clients = (
        [("WEB_REMIX", "1.20250219.01.00", "https://music.youtube.com"), ("WEB", "2.20250220.01.00", "https://www.youtube.com")]
        if try_music_first else
        [("WEB", "2.20250220.01.00", "https://www.youtube.com"), ("WEB_REMIX", "1.20250219.01.00", "https://music.youtube.com")]
    )

    for cname, cver, origin in clients:
        try:
            payload = {
                "browseId": f"VL{pid}",
                "context": {"client": {"clientName": cname, "clientVersion": cver, "hl": "en", "gl": "GB"}}
            }
            data = _innertube_post(f"{origin}/youtubei/v1/browse?prettyPrint=false", payload, cookie, origin)
            dstr = json.dumps(data.get("metadata") or data.get("header") or {})
            tm = re.search(r'"title":\s*(?:\{"simpleText":\s*"([^"]+)"|\{"runs":\s*\[\{"text":\s*"([^"]+)")', dstr)
            if tm:
                pl_title = tm.group(1) or tm.group(2) or pl_title
            tracks = _extract_tracks_from_innertube(data, 100)
            if tracks:
                break
        except Exception as e:
            print(f"[YouTubeProvider] Innertube playlist ({cname}) warning: {e}")

    return {
        "success": True,
        "playlistId": pid,
        "title": pl_title,
        "items": tracks
    }


# ==============================================================================
# 4. ZERO-"VIDEO UNAVAILABLE" NATIVE STREAM RESOLVER (IOS 1080p HLS + ANDROID_VR)
# ==============================================================================

def _read_json_resp(req, timeout=10):
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
            raw = gzip.decompress(raw)
        return json.loads(raw.decode("utf-8", errors="ignore"))


def resolve_direct_stream(video_id):
    vid = (video_id or "").strip()
    if not re.match(r"^[a-zA-Z0-9_-]{11}$", vid):
        raise ValueError("Invalid YouTube videoId")

    cached = STREAM_RESOLVE_CACHE.get(vid)
    if cached and (time.time() - cached["ts"] < 1200):
        return cached["data"]

    hls_url = ""
    direct_mp4 = ""
    direct_audio = ""
    title = ""
    author = ""
    is_live = False

    # 1. Primary ANDROID 20.10.38 Innertube Client -> Works across Live HLS, 4K VOD, and VEVO/UMG Music Videos!
    try:
        android_payload = {
            "videoId": vid,
            "context": {
                "client": {
                    "clientName": "ANDROID",
                    "clientVersion": "20.10.38",
                    "androidSdkVersion": 34,
                    "osName": "Android",
                    "osVersion": "14",
                    "hl": "en",
                    "gl": "GB"
                }
            }
        }
        req = urllib.request.Request(
            "https://www.youtube.com/youtubei/v1/player?prettyPrint=false",
            data=json.dumps(android_payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": ANDROID_UA},
            method="POST"
        )
        and_data = _read_json_resp(req, timeout=10)
        vd = and_data.get("videoDetails") or {}
        title = vd.get("title") or title
        author = vd.get("author") or author
        is_live = bool(vd.get("isLiveContent"))
        sd = and_data.get("streamingData") or {}

        if sd.get("hlsManifestUrl"):
            hls_url = "/api/proxy/hls?url=" + urllib.parse.quote(sd["hlsManifestUrl"], safe="")

        for fmt in (sd.get("formats") or []):
            if fmt.get("url"):
                direct_mp4 = "/api/youtube/media?url=" + urllib.parse.quote(fmt["url"], safe="")
                break

        for afmt in (sd.get("adaptiveFormats") or []):
            mime = afmt.get("mimeType") or ""
            if "audio/mp4" in mime and afmt.get("url"):
                direct_audio = "/api/youtube/media?url=" + urllib.parse.quote(afmt["url"], safe="")
                break
    except Exception as e:
        print(f"[YouTubeProvider] ANDROID player resolve warning for {vid}: {e}")

    # 2. Secondary IOS Innertube Client -> 1080p Adaptive HLS Manifest when available
    if not hls_url:
        try:
            ios_payload = {
                "videoId": vid,
                "context": {
                    "client": {
                        "clientName": "IOS",
                        "clientVersion": "20.03.02",
                        "deviceMake": "Apple",
                        "deviceModel": "iPhone16,2",
                        "osName": "iPhone",
                        "osVersion": "18.2.1.22C161",
                        "hl": "en",
                        "gl": "GB"
                    }
                }
            }
            req = urllib.request.Request(
                "https://www.youtube.com/youtubei/v1/player?prettyPrint=false",
                data=json.dumps(ios_payload).encode("utf-8"),
                headers={"Content-Type": "application/json", "User-Agent": IOS_UA},
                method="POST"
            )
            ios_data = _read_json_resp(req, timeout=10)
            vd = ios_data.get("videoDetails") or {}
            title = title or vd.get("title") or ""
            author = author or vd.get("author") or ""
            sd = ios_data.get("streamingData") or {}
            if sd.get("hlsManifestUrl"):
                hls_url = "/api/proxy/hls?url=" + urllib.parse.quote(sd["hlsManifestUrl"], safe="")
        except Exception as e:
            print(f"[YouTubeProvider] IOS player resolve warning for {vid}: {e}")

    if not hls_url and not direct_mp4 and not direct_audio:
        return {"success": False, "videoId": vid, "error": "Stream unavailable"}

    data = {
        "success": True,
        "videoId": vid,
        "title": title,
        "author": author,
        "isLive": is_live,
        "hlsUrl": hls_url,
        "directUrl": direct_mp4,
        "audioUrl": direct_audio
    }
    STREAM_RESOLVE_CACHE[vid] = {"ts": time.time(), "data": data}
    return data


def _ytmusic_post(endpoint, body_extra=None):
    st = load_auth_state()
    cookie_header = st.get("cookieHeader") or ""
    payload = {
        "context": {
            "client": {
                "clientName": "WEB_REMIX",
                "clientVersion": "1.20241106.01.00",
                "hl": "en",
                "gl": "GB",
            }
        }
    }
    if body_extra:
        payload.update(body_extra)
    url = f"https://music.youtube.com/youtubei/v1/{endpoint}?prettyPrint=false"
    return _innertube_post(url, payload, cookie_header=cookie_header, origin="https://music.youtube.com")


def get_ytmusic_home(tab="home"):
    """Fetch YouTube Music home/liked/playlists/charts using the signed-in YouTube session."""
    st = load_auth_state()
    browse_map = {
        "home": "FEmusic_home",
        "discover": "FEmusic_explore",
        "liked": "FEmusic_liked_videos",
        "playlists": "FEmusic_liked_playlists",
        "charts": "FEmusic_charts",
    }
    browse_id = browse_map.get(tab, "FEmusic_home")
    try:
        data = _ytmusic_post("browse", {"browseId": browse_id})
        tracks = _extract_tracks_from_innertube(data, max_items=30)
        playlists = _extract_playlists_from_innertube(data, max_items=20)
        return {
            "ok": True,
            "tab": tab,
            "signedIn": bool(st.get("signedIn") and (st.get("accessToken") or st.get("cookieHeader"))),
            "accountName": st.get("channelTitle") or st.get("accountName") or "",
            "tracks": tracks,
            "playlists": playlists,
        }
    except Exception as e:
        return {
            "ok": False,
            "tab": tab,
            "signedIn": bool(st.get("signedIn") and (st.get("accessToken") or st.get("cookieHeader"))),
            "accountName": st.get("channelTitle") or st.get("accountName") or "",
            "error": str(e),
            "tracks": [],
            "playlists": [],
        }


def search_ytmusic(query):
    """Search YouTube Music tracks & playlists."""
    st = load_auth_state()
    q = (query or "").strip()
    if not q:
        return get_ytmusic_home("home")
    try:
        data = _ytmusic_post("search", {"query": q})
        tracks = _extract_tracks_from_innertube(data, max_items=30)
        playlists = _extract_playlists_from_innertube(data, max_items=15)
        return {
            "ok": True,
            "query": q,
            "signedIn": bool(st.get("signedIn") and (st.get("accessToken") or st.get("cookieHeader"))),
            "accountName": st.get("channelTitle") or st.get("accountName") or "",
            "tracks": tracks,
            "playlists": playlists,
        }
    except Exception as e:
        return {
            "ok": False,
            "query": q,
            "error": str(e),
            "tracks": [],
            "playlists": [],
        }
