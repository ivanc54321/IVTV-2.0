"""
IVTV Local Media engine (Windows / desktop server).

- User-managed folder list (persisted in ivtv_app_state.json -> "localFolders")
- Recursive scan (depth <= 8, <= 5000 files per folder) with an id -> path allowlist
- ffmpeg/ffprobe discovery (bundled bin\\ffmpeg.exe first, then PATH)
- Thumbnails cached on disk in thumb_cache/
- Media probing (codecs, audio tracks, embedded + sidecar subtitles)
- Live transcoding to fragmented MP4 (seek via -ss) for formats the browser can't play
- Subtitles converted to WebVTT (with time offset for transcoded playback)
"""
import os
import re
import json
import shutil
import hashlib
import threading
import subprocess

APP_ROOT = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(APP_ROOT, 'ivtv_app_state.json')
THUMB_DIR = os.path.join(APP_ROOT, 'thumb_cache')

VIDEO_EXTS = {
    '.mp4', '.mkv', '.webm', '.mov', '.m4v', '.avi', '.ogv', '.ogm',
    '.ts', '.mts', '.m2t', '.m2ts', '.vob', '.wmv', '.asf', '.flv',
    '.mpg', '.mpeg', '.mpe', '.m1v', '.m2v', '.3gp', '.3g2',
    '.divx', '.mxf', '.rm', '.rmvb', '.qt'
}
AUDIO_EXTS = {'.mp3', '.flac', '.wav', '.m4a', '.aac', '.ogg', '.opus', '.wma'}
SUB_EXTS = {'.srt', '.vtt'}
SKIP_DIRS = {'$recycle.bin', 'system volume information', 'windows', 'program files', 'program files (x86)', 'appdata', 'node_modules'}

MAX_DEPTH = 8
MAX_FILES = 5000

# Browser-friendly containers / codecs (Chromium / Edge WebView)
DIRECT_CONTAINERS = {'.mp4', '.m4v', '.webm', '.mov', '.ogv', '.mp3', '.m4a', '.aac', '.wav', '.ogg', '.opus', '.flac'}
DIRECT_VCODECS = {'h264', 'vp8', 'vp9', 'av1', 'theora'}
DIRECT_ACODECS = {'aac', 'mp3', 'opus', 'vorbis', 'flac', 'pcm_s16le', 'pcm_s24le', 'pcm_u8', 'pcm_f32le'}

MIME_MAP = {
    '.mp4': 'video/mp4', '.m4v': 'video/mp4', '.webm': 'video/webm',
    '.3gp': 'video/3gpp', '.3g2': 'video/3gpp2',
    '.mov': 'video/mp4', '.qt': 'video/quicktime',
    '.mkv': 'video/x-matroska', '.avi': 'video/x-msvideo', '.divx': 'video/divx',
    '.ogv': 'video/ogg', '.ogm': 'video/ogg',
    '.ts': 'video/mp2t', '.mts': 'video/mp2t', '.m2t': 'video/mp2t', '.m2ts': 'video/mp2t',
    '.vob': 'video/mpeg', '.mpg': 'video/mpeg', '.mpeg': 'video/mpeg',
    '.mpe': 'video/mpeg', '.m1v': 'video/mpeg', '.m2v': 'video/mpeg',
    '.asf': 'video/x-ms-asf', '.mxf': 'application/mxf',
    '.rm': 'application/vnd.rn-realmedia', '.rmvb': 'application/vnd.rn-realmedia-vbr',
    '.wmv': 'video/x-ms-wmv', '.flv': 'video/x-flv',
    '.mp3': 'audio/mpeg', '.wav': 'audio/wav', '.flac': 'audio/flac',
    '.m4a': 'audio/mp4', '.aac': 'audio/aac', '.ogg': 'audio/ogg', '.opus': 'audio/ogg', '.wma': 'audio/x-ms-wma'
}

FILES = {}      # id -> absolute media path (allowlist)
SUBS = {}       # sub id -> absolute sidecar subtitle path (allowlist)
_PROBE_CACHE = {}
_H264_ENCODER_CACHE = {}
_lock = threading.Lock()
_thumb_sem = threading.Semaphore(3)
_THUMBNAIL_CACHE_VERSION = 2
_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000) if os.name == 'nt' else 0


# ---------------------------------------------------------------- tools
_tool_cache = {}


def find_tool(name):
    if name in _tool_cache:
        return _tool_cache[name]
    exe = name + ('.exe' if os.name == 'nt' else '')
    found = None
    for cand in (os.path.join(APP_ROOT, 'bin', exe), os.path.join(APP_ROOT, exe)):
        if os.path.isfile(cand):
            found = cand
            break
    if not found:
        found = shutil.which(name)
    _tool_cache[name] = found
    return found


def has_ffmpeg():
    return bool(find_tool('ffmpeg') and find_tool('ffprobe'))


def find_h264_encoder():
    ffmpeg = find_tool('ffmpeg')
    if not ffmpeg:
        return None
    if ffmpeg in _H264_ENCODER_CACHE:
        return _H264_ENCODER_CACHE[ffmpeg]
    encoder = None
    try:
        result = subprocess.run(
            [ffmpeg, '-hide_banner', '-encoders'],
            capture_output=True, timeout=15, creationflags=_NO_WINDOW
        )
        output = (result.stdout + result.stderr).decode('utf-8', errors='ignore')
        for candidate in ('libx264', 'libopenh264'):
            if re.search(rf'(?m)^\s*V\S{{5}}\s+{candidate}\b', output):
                encoder = candidate
                break
    except (OSError, subprocess.SubprocessError):
        pass
    _H264_ENCODER_CACHE[ffmpeg] = encoder
    return encoder


# ---------------------------------------------------------------- state
def _load_state():
    try:
        with open(STATE_PATH, 'r', encoding='utf-8') as f:
            st = json.load(f)
        return st if isinstance(st, dict) else {}
    except Exception:
        return {}


def _save_state(st):
    with _lock:
        with open(STATE_PATH, 'w', encoding='utf-8') as f:
            json.dump(st, f, indent=2)


def get_folders():
    st = _load_state()
    folders = st.get('localFolders')
    if not isinstance(folders, list):
        folders = []
        legacy = (st.get('lastFolder') or '').strip()
        if legacy and os.path.isdir(legacy):
            folders = [legacy]
            st['localFolders'] = folders
            try:
                _save_state(st)
            except Exception:
                pass
    return [{"path": p, "name": os.path.basename(p.rstrip('\\/')) or p, "exists": os.path.isdir(p)} for p in folders]


def add_folder(path):
    path = os.path.abspath(os.path.expanduser((path or '').strip().strip('"')))
    if not os.path.isdir(path):
        raise ValueError(f"Folder not found: {path}")
    st = _load_state()
    folders = st.get('localFolders') if isinstance(st.get('localFolders'), list) else []
    if not any(f.lower() == path.lower() for f in folders):
        folders.append(path)
    st['localFolders'] = folders
    _save_state(st)
    return path


def remove_folder(path):
    st = _load_state()
    folders = st.get('localFolders') if isinstance(st.get('localFolders'), list) else []
    folders = [f for f in folders if f.lower() != (path or '').strip().lower()]
    st['localFolders'] = folders
    if (st.get('lastFolder') or '').lower() == (path or '').strip().lower():
        st['lastFolder'] = ''
    _save_state(st)


# ---------------------------------------------------------------- scan
def _fid(path):
    return hashlib.sha1(path.encode('utf-8', errors='ignore')).hexdigest()[:16]


def scan_folder(folder):
    folder = os.path.abspath(folder)
    if not os.path.isdir(folder):
        raise ValueError(f"Folder not found: {folder}")
    items = []
    truncated = False
    for root_dir, dirs, files in os.walk(folder):
        rel_depth = 0 if root_dir == folder else (os.path.relpath(root_dir, folder).count(os.sep) + 1)
        if rel_depth >= MAX_DEPTH:
            dirs[:] = []
        dirs[:] = sorted(d for d in dirs if not d.startswith('.') and d.lower() not in SKIP_DIRS)
        subs_here = [f for f in files if os.path.splitext(f)[1].lower() in SUB_EXTS]
        for fname in sorted(files, key=str.lower):
            ext = os.path.splitext(fname)[1].lower()
            if ext not in VIDEO_EXTS and ext not in AUDIO_EXTS:
                continue
            full_path = os.path.join(root_dir, fname)
            try:
                fsize = os.path.getsize(full_path)
            except OSError:
                continue
            fid = _fid(full_path)
            FILES[fid] = full_path
            kind = 'video' if ext in VIDEO_EXTS else 'audio'
            base = os.path.splitext(fname)[0].lower()
            sidecars = []
            if kind == 'video':
                for s in subs_here:
                    sb = os.path.splitext(s)[0].lower()
                    if sb == base or sb.startswith(base + '.'):
                        sp = os.path.join(root_dir, s)
                        sid = _fid(sp)
                        SUBS[sid] = sp
                        label = os.path.splitext(s)[0][len(base):].strip('._ -') or 'External'
                        sidecars.append({"id": sid, "label": label, "src": f"/api/local/subtitle?sid={sid}"})
            items.append({
                "id": fid,
                "name": os.path.splitext(fname)[0],
                "filename": fname,
                "ext": ext.lstrip('.').upper(),
                "kind": kind,
                "size": fsize,
                "relPath": os.path.relpath(full_path, folder),
                "streamUrl": f"/api/local/stream?id={fid}",
                "thumbUrl": f"/api/local/thumb?id={fid}",
                "subtitles": sidecars,
            })
            if len(items) >= MAX_FILES:
                truncated = True
                break
        if truncated:
            break
    return items, truncated


# ---------------------------------------------------------------- probe
def probe(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (path, st.st_mtime, st.st_size)
    if key in _PROBE_CACHE:
        return _PROBE_CACHE[key]
    ext = os.path.splitext(path)[1].lower()
    info = {"duration": 0, "vcodec": None, "audio": [], "subs": [], "hasVideo": False, "ffmpeg": has_ffmpeg()}
    ffprobe = find_tool('ffprobe')
    if ffprobe:
        try:
            out = subprocess.run(
                [ffprobe, '-v', 'error', '-print_format', 'json', '-show_format', '-show_streams', path],
                capture_output=True, timeout=20, creationflags=_NO_WINDOW
            ).stdout
            data = json.loads(out.decode('utf-8', errors='ignore') or '{}')
            info["duration"] = float((data.get('format') or {}).get('duration') or 0)
            sub_counter = 0
            for s in data.get('streams', []):
                ctype = s.get('codec_type')
                tags = s.get('tags') or {}
                disp = s.get('disposition') or {}
                if ctype == 'video' and not disp.get('attached_pic'):
                    if not info["hasVideo"]:
                        info["hasVideo"] = True
                        info["vcodec"] = s.get('codec_name')
                        info["width"] = s.get('width')
                        info["height"] = s.get('height')
                elif ctype == 'audio':
                    info["audio"].append({
                        "index": len(info["audio"]),
                        "codec": s.get('codec_name'),
                        "lang": tags.get('language') or '',
                        "title": tags.get('title') or '',
                        "channels": s.get('channels') or 0,
                        "default": bool(disp.get('default')),
                    })
                elif ctype == 'subtitle':
                    codec = s.get('codec_name') or ''
                    sub_idx = sub_counter
                    sub_counter += 1
                    if codec in ('subrip', 'ass', 'ssa', 'webvtt', 'mov_text', 'text'):
                        info["subs"].append({
                            "index": sub_idx,
                            "codec": codec,
                            "lang": tags.get('language') or '',
                            "title": tags.get('title') or '',
                        })
        except Exception:
            pass
    acodec = info["audio"][0]["codec"] if info["audio"] else None
    if not ffprobe:
        # No ffprobe: guess by extension only
        direct = ext in {'.mp4', '.m4v', '.webm', '.mov', '.mp3', '.m4a', '.aac', '.wav', '.ogg', '.opus', '.flac', '.ogv'}
    else:
        direct = ext in DIRECT_CONTAINERS
        if info["hasVideo"] and info["vcodec"] not in DIRECT_VCODECS:
            direct = False
        if acodec and acodec not in DIRECT_ACODECS:
            direct = False
    info["direct"] = direct
    can_transcode = has_ffmpeg()
    if can_transcode and info["hasVideo"] and info["vcodec"] != 'h264':
        can_transcode = bool(find_h264_encoder())
    info["canTranscode"] = can_transcode
    _PROBE_CACHE[key] = info
    return info


def media_info(fid):
    path = FILES.get(fid)
    if not path or not os.path.isfile(path):
        return None
    info = dict(probe(path) or {})
    info["id"] = fid
    info["kind"] = 'video' if os.path.splitext(path)[1].lower() in VIDEO_EXTS else 'audio'
    info["embeddedSubtitles"] = [
        dict(s, src=f"/api/local/subtitle?id={fid}&track={s['index']}") for s in info.get("subs", [])
    ]
    return info


# ---------------------------------------------------------------- thumbnails
def thumbnail(fid):
    """Returns JPEG bytes or None."""
    path = FILES.get(fid)
    if not path or not os.path.isfile(path):
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = hashlib.sha1(
        f"{_THUMBNAIL_CACHE_VERSION}|{path}|{st.st_mtime}|{st.st_size}".encode('utf-8', errors='ignore')
    ).hexdigest()
    os.makedirs(THUMB_DIR, exist_ok=True)
    cache = os.path.join(THUMB_DIR, key + '.jpg')
    miss = os.path.join(THUMB_DIR, key + '.none')
    if os.path.isfile(cache):
        with open(cache, 'rb') as f:
            return f.read()
    if os.path.isfile(miss):
        return None
    ffmpeg = find_tool('ffmpeg')
    if not ffmpeg:
        return None
    with _thumb_sem:
        if os.path.isfile(cache):
            with open(cache, 'rb') as f:
                return f.read()
        if os.path.isfile(miss):
            return None

        ext = os.path.splitext(path)[1].lower()
        tmp = cache + '.tmp.jpg'
        try:
            if ext in AUDIO_EXTS:
                cmd = [ffmpeg, '-v', 'error', '-y', '-i', path, '-an', '-map', '0:v:0', '-frames:v', '1',
                       '-vf', 'scale=320:-2', tmp]
            else:
                cmd = [ffmpeg, '-v', 'error', '-y', '-ss', '2.00', '-i', path, '-map', '0:v:0', '-frames:v', '1',
                       '-vf', 'scale=320:-2', '-q:v', '5', tmp]
            subprocess.run(cmd, capture_output=True, timeout=30, creationflags=_NO_WINDOW)
            if os.path.isfile(tmp) and os.path.getsize(tmp) > 0:
                os.replace(tmp, cache)
                with open(cache, 'rb') as f:
                    return f.read()
        except Exception:
            pass
        finally:
            if os.path.isfile(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        try:
            open(miss, 'w').close()
        except OSError:
            pass
    return None


# ---------------------------------------------------------------- transcoding
def transcode_cmd(fid, start=0.0, audio_index=0):
    path = FILES.get(fid)
    ffmpeg = find_tool('ffmpeg')
    if not path or not ffmpeg or not os.path.isfile(path):
        return None
    info = probe(path) or {}
    cmd = [ffmpeg, '-v', 'error', '-nostdin']
    if start and start > 0:
        cmd += ['-ss', f"{float(start):.3f}"]
    cmd += ['-i', path]
    if info.get('hasVideo'):
        cmd += ['-map', '0:v:0']
        if info.get('vcodec') == 'h264':
            cmd += ['-c:v', 'copy']
        else:
            encoder = find_h264_encoder()
            if not encoder:
                return None
            cmd += ['-c:v', encoder]
            if encoder == 'libx264':
                cmd += ['-preset', 'veryfast', '-crf', '21']
            else:
                cmd += ['-b:v', '3M']
            cmd += ['-pix_fmt', 'yuv420p', '-vf', "scale='min(1920,iw)':-2"]
    else:
        cmd += ['-vn']
    if info.get('audio'):
        ai = max(0, min(int(audio_index or 0), len(info['audio']) - 1))
        cmd += ['-map', f'0:a:{ai}', '-c:a', 'aac', '-b:a', '192k', '-ac', '2']
    cmd += ['-sn', '-dn', '-map_metadata', '-1',
            '-movflags', 'frag_keyframe+empty_moov+default_base_moof', '-f', 'mp4', 'pipe:1']
    return cmd


def start_transcode(fid, start=0.0, audio_index=0):
    cmd = transcode_cmd(fid, start, audio_index)
    if not cmd:
        return None
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW, bufsize=0)


# ---------------------------------------------------------------- subtitles
_TS_RE = re.compile(r'(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})')


def _to_sec(m):
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4)) / 1000.0


def _fmt(t):
    t = max(0.0, t)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}"


def _normalize_vtt(text, offset=0.0):
    text = text.replace('\r\n', '\n').replace('\r', '\n').lstrip('\ufeff')
    blocks = re.split(r'\n\s*\n', text)
    out = ['WEBVTT', '']
    for b in blocks:
        lines = [l for l in b.split('\n') if l.strip() != '']
        if not lines or lines[0].startswith('WEBVTT') or lines[0].startswith('NOTE') or lines[0].startswith('STYLE'):
            continue
        ti = next((i for i, l in enumerate(lines) if '-->' in l), None)
        if ti is None:
            continue
        a, _, rest = lines[ti].partition('-->')
        ma, mb = _TS_RE.search(a), _TS_RE.search(rest)
        if not ma or not mb:
            continue
        s, e = _to_sec(ma) - offset, _to_sec(mb) - offset
        if e <= 0:
            continue
        out.append(f"{_fmt(s)} --> {_fmt(e)}")
        out.extend(lines[ti + 1:])
        out.append('')
    return '\n'.join(out)


def subtitle_vtt(sid=None, fid=None, track=0, offset=0.0):
    text = None
    if sid:
        path = SUBS.get(sid)
        if not path or not os.path.isfile(path):
            return None
        with open(path, 'rb') as f:
            raw = f.read()
        for enc in ('utf-8-sig', 'cp1252', 'latin-1'):
            try:
                text = raw.decode(enc)
                break
            except Exception:
                continue
    elif fid:
        path = FILES.get(fid)
        ffmpeg = find_tool('ffmpeg')
        if not path or not ffmpeg:
            return None
        try:
            res = subprocess.run([ffmpeg, '-v', 'error', '-nostdin', '-i', path, '-map', f'0:s:{int(track)}',
                                  '-f', 'webvtt', 'pipe:1'], capture_output=True, timeout=120, creationflags=_NO_WINDOW)
            text = res.stdout.decode('utf-8', errors='ignore')
        except Exception:
            return None
    if text is None:
        return None
    return _normalize_vtt(text, float(offset or 0))
