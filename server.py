#!/usr/bin/env python3
"""
Soundboard - PC server. Powered by RhavaApps.

Runs on your PC. Your phone opens the board over Wi-Fi and taps buttons;
the Engine page (Chrome/Edge on the PC) plays the sounds into Discord,
games and your headset. Uses only the Python standard library.
"""
import json
import mimetypes
import shutil
import subprocess
import zipfile
from datetime import datetime
import os
import queue
import re
import socket
import sys
import threading
import time
import urllib.request
import uuid
import webbrowser
from html import unescape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urljoin, urlparse

PORT = int(os.environ.get("SOUNDBOARD_PORT", "8765"))
BASE = os.path.dirname(os.path.abspath(__file__))
PUBLIC = os.path.join(BASE, "public")
SOUNDS_DIR = os.path.join(BASE, "sounds")
TMP_DIR = os.path.join(BASE, "sounds", ".incoming")
PACK_JSON = os.path.join(SOUNDS_DIR, "pack", "pack.json")
DB = os.path.join(BASE, "sounds.json")

AUDIO_EXT = {".mp3", ".wav", ".ogg", ".oga", ".m4a", ".aac", ".flac", ".webm", ".opus"}
VIDEO_EXT = {".mp4", ".m4v", ".mov", ".3gp"}
MEDIA_EXT = AUDIO_EXT | VIDEO_EXT
TYPE_EXT = {
    "audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/wave": ".wav",
    "audio/ogg": ".ogg", "audio/mp4": ".m4a", "audio/x-m4a": ".m4a", "audio/aac": ".aac", "audio/flac": ".flac",
    "audio/x-flac": ".flac", "audio/webm": ".webm", "audio/opus": ".opus", "video/mp4": ".mp4",
    "video/quicktime": ".mov", "video/webm": ".webm", "video/3gpp": ".3gp",
}
MAX_UPLOAD = 80 * 1024 * 1024
MAX_RESTORE = 2 * 1024 * 1024 * 1024
MY = "My Sounds"
COLORS = ["#ff5c7a", "#ff9f43", "#feca57", "#1dd1a1", "#2ecbe9", "#5f7bff", "#a55eea", "#ff6bd6"]

os.makedirs(SOUNDS_DIR, exist_ok=True)
os.makedirs(TMP_DIR, exist_ok=True)
lock = threading.RLock()
listeners = {}
status = {"micOn": False, "playing": [], "engineReady": False, "replay": False, "bleep": "off"}
SERVER = None


# ---------------- storage ----------------

def clean_name(stem):
    name = re.sub(r"[_\-]+", " ", str(stem))
    name = re.sub(r"(?i)\b(my\s*instants?(\.com)?)\b", " ", name)
    name = re.sub(r"\s+", " ", name).strip()
    return (name or "Sound")[:48]


def safe_path(rel):
    """Resolve a path inside the sounds folder, refusing anything outside it."""
    p = os.path.realpath(os.path.join(SOUNDS_DIR, rel))
    root = os.path.realpath(SOUNDS_DIR)
    return p if p.startswith(root + os.sep) else None


def load_pack():
    try:
        with open(PACK_JSON, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def pack_entry(p):
    return {"id": "p-" + re.sub(r"[^a-z0-9]+", "-", p["name"].lower().replace("#", " sharp")).strip("-"), "name": p["name"], "file": p["file"],
            "volume": 1.0, "color": None, "icon": p.get("icon", "🔊"), "cat": p["cat"], "dur": p.get("dur"),
            "fav": False, "builtin": True}


def load_db():
    try:
        with open(DB, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        data = None
    except Exception as e:
        print("Could not read sounds.json:", e)
        data = None
    if isinstance(data, list):  # version 1 file
        data = {"version": 2, "packInstalled": False, "sounds": data}
    if not isinstance(data, dict):
        data = {"version": 2, "packInstalled": False, "sounds": []}
    out = []
    for s in data.get("sounds", []):
        if not isinstance(s, dict) or not s.get("file"):
            continue
        p = safe_path(s["file"])
        if p and os.path.isfile(p):
            s.setdefault("cat", MY)
            s.setdefault("icon", "🎵")
            s.setdefault("fav", False)
            s.setdefault("volume", 1.0)
            out.append(s)
    data["sounds"] = out
    return data


db = load_db()
sounds = db["sounds"]
db.setdefault("settings", {})
db["settings"].setdefault("clipSeconds", 10)
db["settings"].setdefault("swearFilter", False)
db["settings"].setdefault("swearWords", [])
# Words the bleeper starts with. A * on the end also catches longer forms (fuck* = fucking, fucker...).
DEFAULT_SWEARS = sorted("""fuck* motherf* cunt* shit* bullshit* wank* twat* bollock* bellend* dickhead* knobhead*
arse arsehole* asshole* ass bastard* bitch* bugger* cock cocks cocksucker* crap dick dicks knob piss pissed pisshead*
prick* slag* slut* tosser* whore* damn goddamn* bloody sod sodding nonce* minger*""".split())
if not db["settings"].get("swearWordsInit"):
    db["settings"]["swearWords"] = sorted(set(DEFAULT_SWEARS) | set(db["settings"]["swearWords"]))
    db["settings"]["swearWordsInit"] = True
db["settings"].setdefault("bleepDelay", 1.0)
if not db["settings"].get("bleepDelayV2"):  # old default was 1.5s, which felt laggy
    db["settings"]["bleepDelay"] = 1.0 if db["settings"]["bleepDelay"] == 1.5 else db["settings"]["bleepDelay"]
    db["settings"]["bleepDelayV2"] = True
db["settings"].setdefault("bleepSound", "beep")
db["settings"].setdefault("voiceFx", "normal")
db["settings"].setdefault("voicePitch", 0)
db["settings"].setdefault("voiceMix", 100)
db["settings"].setdefault("voiceCommands", False)
db["settings"].setdefault("autoLevel", True)
db["settings"].setdefault("triggers", [])          # [{"phrase": "let's go", "id": sound id}]
db["settings"].setdefault("profiles", [])          # saved setups (voice, bleeper, volumes...)
db["settings"].setdefault("activeProfile", "")
db["settings"].setdefault("guestOn", False)
db["settings"].setdefault("guestPin", "")
db["settings"].setdefault("stopHotkey", "")
db["settings"].setdefault("voiceTriggers", False)
db.setdefault("combos", [])                        # sound sequences
db.setdefault("stats", {})                         # play counts + time of day, for "For you"
combos = db["combos"]
stats = db["stats"]
PROFILE_KEYS = ("voiceFx", "voicePitch", "voiceMix", "swearFilter", "bleepDelay", "bleepSound", "bleepLead",
                "voiceCommands", "autoLevel", "clipSeconds")
SOUND_FX_KEYS = ("fadeIn", "fadeOut", "rate", "reverse", "repeat", "loop", "hotkey")
VOICE_FX = ("normal", "deep", "demon", "villain", "chipmunk", "helium", "robot", "alien", "radio", "megaphone",
            "cave", "ghost", "underwater", "telephone", "announcer", "trailer", "oldman", "cartoon", "tough",
            "newsreader", "podium")
db["settings"].setdefault("bleepLead", 30)
settings = db["settings"]


def save_db():
    tmp = DB + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(db, f, indent=1, ensure_ascii=False)
    os.replace(tmp, DB)


def install_pack(force=False):
    """Add the built-in pack. On first run everything; with force, re-add deleted ones."""
    if db.get("packInstalled") and not force:
        return 0
    have = {s["id"] for s in sounds}
    added = 0
    for p in load_pack():
        e = pack_entry(p)
        if e["id"] not in have and safe_path(e["file"]) and os.path.isfile(safe_path(e["file"])):
            sounds.append(e)
            added += 1
    db["packInstalled"] = True
    save_db()
    return added


# ---------- friendly file names: sounds/<Category>/<Name>.ext ----------
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
SKIP_DIRS = {"pack", ".incoming"}


def safe_filename(name, fallback="Sound"):
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", str(name or "")).strip().rstrip(". ")
    n = re.sub(r"\s+", " ", n)[:60].rstrip(". ") or fallback
    if n.split(".")[0].upper() in RESERVED:
        n = "_" + n
    return n


def folder_for(cat):
    f = safe_filename(cat or MY, MY)
    return f + " sounds" if f.lower() in SKIP_DIRS else f


def same_file(a, b):
    return bool(a and b) and os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def place_file(s):
    """Move a user sound's file to sounds/<Category>/<Name>.ext (keeps built-in pack files where they are)."""
    old = s["file"]
    if old.startswith("pack/"):
        return
    old_path = safe_path(old)
    if not old_path or not os.path.isfile(old_path):
        return
    ext = os.path.splitext(old)[1].lower() or ".wav"
    folder, base = folder_for(s.get("cat")), safe_filename(s.get("name"))
    i = 1
    while True:
        rel = f"{folder}/{base}{ext}" if i == 1 else f"{folder}/{base} ({i}){ext}"
        dst = safe_path(rel)
        if dst and (not os.path.exists(dst) or same_file(dst, old_path)):
            break
        i += 1
    if rel == old:
        return
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    os.replace(old_path, dst)
    s["file"] = rel
    # tidy up a folder we just emptied
    try:
        d = os.path.dirname(old_path)
        if not same_file(d, SOUNDS_DIR) and not same_file(d, TMP_DIR) and not os.listdir(d):
            os.rmdir(d)
    except OSError:
        pass


def adopt_loose_files():
    """Audio dropped into the sounds folder (or a category subfolder) gets added to the board."""
    known = {os.path.normcase(s["file"]) for s in sounds}
    added = 0
    spots = [("", MY)] + [(d, d) for d in sorted(os.listdir(SOUNDS_DIR))
                          if os.path.isdir(os.path.join(SOUNDS_DIR, d)) and d.lower() not in SKIP_DIRS]
    for sub, cat in spots:
        base = os.path.join(SOUNDS_DIR, sub)
        for fn in sorted(os.listdir(base)):
            rel = f"{sub}/{fn}" if sub else fn
            stem, ext = os.path.splitext(fn)
            if ext.lower() in MEDIA_EXT and os.path.normcase(rel) not in known and os.path.isfile(os.path.join(base, fn)):
                e = new_entry(clean_name(stem) if not sub else stem[:48], rel, cat, "⏺️" if cat == "Clips" else "🎵")
                sounds.insert(0, e)
                place_file(e)
                added += 1
    if added:
        save_db()
    return added


def migrate_files():
    moved = 0
    for s in sounds:
        if re.search(r"(?i)\bmy\s*instants?\b", s.get("name", "")):
            s["name"] = clean_name(s["name"])  # tidy names from older link imports
            moved += 1
        before = s["file"]
        place_file(s)
        moved += before != s["file"]
    if moved:
        save_db()
    return moved


def new_entry(name, file, cat=MY, icon="🎵"):
    return {"id": uuid.uuid4().hex[:10], "name": name, "file": file, "volume": 1.0,
            "color": None, "icon": icon or "🎵", "cat": cat or MY,
            "dur": None, "fav": False, "builtin": False}


def clean_tmp():
    os.makedirs(TMP_DIR, exist_ok=True)
    now = time.time()
    for fn in os.listdir(TMP_DIR):
        p = os.path.join(TMP_DIR, fn)
        try:
            if now - os.path.getmtime(p) > 3600:
                os.remove(p)
        except OSError:
            pass


def find(sid):
    return next((s for s in sounds if s["id"] == sid), None)


HOTKEY_FAILED = []
last_check = {}


def boards_count():
    return sum(1 for r in list(listeners.values()) if r == "board")


def engines_count():
    return sum(1 for r in listeners.values() if r == "engine")


def snapshot():
    return {"sounds": sounds, "status": status, "engines": engines_count(), "settings": public_settings(),
            "combos": combos, "stats": stats}


def public_settings():
    out = dict(settings)
    out["guestPin"] = "set" if settings.get("guestPin") else ""
    return out


_save_timer = None


def save_soon():
    """Coalesce lots of small changes (like play counts) into one disk write."""
    global _save_timer
    if _save_timer:
        return
    def go():
        global _save_timer
        _save_timer = None
        with lock:
            save_db()
    _save_timer = threading.Timer(5.0, go)
    _save_timer.daemon = True
    _save_timer.start()


def find_any(sid):
    return find(sid) or next((c for c in combos if c.get("id") == sid), None)


def record_play(sid):
    st = stats.setdefault(sid, {"n": 0, "h": [0] * 24})
    st["n"] = st.get("n", 0) + 1
    h = st.setdefault("h", [0] * 24)
    if len(h) != 24:
        st["h"] = h = [0] * 24
    h[datetime.now().hour] += 1
    st["last"] = int(time.time())
    save_soon()


def trigger_play(sid, source=""):
    snd = find_any(sid)
    if not snd:
        return False
    broadcast("play", {"id": sid})
    record_play(sid)
    note = f"   \033[38;2;140;140;165m({source})\033[0m" if source else ""
    log(f"\033[38;2;245;245;250m{snd.get('name', '')}\033[0m{note}" + ("" if engines_count() else "   \033[38;2;255;184;0m(engine not open!)\033[0m"),
        "play" if engines_count() else "warn")
    return True


def match_name(q):
    q = re.sub(r"[^a-z0-9]", "", str(q).lower())
    if not q:
        return None
    pool = sounds + combos
    for x in pool:
        if x.get("id") == q or re.sub(r"[^a-z0-9]", "", x.get("name", "").lower()) == q:
            return x
    return next((x for x in pool if q in re.sub(r"[^a-z0-9]", "", x.get("name", "").lower())), None)


def push_combos():
    broadcast("combos", {"combos": combos})


def broadcast(event, data):
    msg = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()
    with lock:
        qs = list(listeners)
    for q in qs:
        q.put(msg)


def push_sounds():
    broadcast("sounds", {"sounds": sounds})


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


# ---------------- downloads, backups, restore ----------------

def disposition(filename):
    ascii_name = re.sub(r"[^A-Za-z0-9 ._()\-]", "_", filename) or "sound"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


def build_backup(scope):
    """Zip the user's own sounds (plus favourites/volumes etc. for everything) into a temp file."""
    if scope == "clips":
        chosen = [s for s in sounds if s.get("cat") == "Clips"]
    elif scope.startswith("cat:"):
        chosen = [s for s in sounds if s.get("cat") == scope[4:]]
    else:
        chosen = list(sounds)
    os.makedirs(TMP_DIR, exist_ok=True)
    path = os.path.join(TMP_DIR, f"backup-{uuid.uuid4().hex[:8]}.zip")
    entries = []
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for snd in chosen:
            e = dict(snd)
            if not snd["file"].startswith("pack/") or scope.startswith("cat:"):   # packs carry their audio, so mates without it still get it
                src = safe_path(snd["file"])
                if not src or not os.path.isfile(src):
                    continue
                arc = "sounds/" + snd["file"]
                z.write(src, arc, compress_type=zipfile.ZIP_STORED if arc.lower().endswith((".mp3", ".m4a", ".ogg", ".opus", ".mp4", ".mov")) else zipfile.ZIP_DEFLATED)
                e["zipPath"] = arc
            entries.append(e)
        z.writestr("soundboard-backup.json", json.dumps({"app": "WindUP-Board by RhavaApps", "version": 1, "scope": scope,
                                                        "created": datetime.now().isoformat(timespec="seconds"),
                                                        "settings": settings, "sounds": entries}, ensure_ascii=False, indent=1))
    return path, len([e for e in entries if "zipPath" in e])


def restore_backup(zpath):
    added = updated = 0
    with zipfile.ZipFile(zpath) as z:
        try:
            meta = json.loads(z.read("soundboard-backup.json").decode("utf-8"))
        except KeyError:
            raise ValueError("That zip isn't a WindUP-Board backup")
        names = set(z.namelist())
        have = {x["id"]: x for x in sounds}
        new_list = []
        for e in meta.get("sounds", []):
            if not isinstance(e, dict) or not e.get("file"):
                continue
            keep = {k: e[k] for k in ("name", "volume", "color", "icon", "cat", "fav", "dur") + SOUND_FX_KEYS if k in e}
            if str(e["file"]).startswith("pack/"):
                cur = have.get(e.get("id"))
                if cur:
                    cur.update(keep); updated += 1
                elif safe_path(e["file"]) and os.path.isfile(safe_path(e["file"])):
                    ent = pack_entry({"name": e.get("name", "Sound"), "file": e["file"], "cat": e.get("cat", MY), "icon": e.get("icon")})
                    ent.update(keep); ent["id"] = e.get("id") or ent["id"]; new_list.append(ent); added += 1
                continue
            arc = e.get("zipPath")
            if not arc or arc not in names:
                continue
            info = z.getinfo(arc)
            ext = os.path.splitext(arc)[1].lower()
            if ext not in MEDIA_EXT or info.file_size > MAX_UPLOAD:
                continue
            cur = have.get(e.get("id"))
            if cur and not cur.get("builtin") and cur.get("name") == e.get("name"):
                continue  # already on this board
            tmp = uuid.uuid4().hex[:10] + ext
            with z.open(info) as src, open(os.path.join(TMP_DIR, tmp), "wb") as dst:
                shutil.copyfileobj(src, dst)
            ent = new_entry(str(e.get("name") or "Sound")[:48], ".incoming/" + tmp, e.get("cat") or MY, e.get("icon") or "🎵")
            ent.update(keep)
            if e.get("id") and e["id"] not in have:
                ent["id"] = str(e["id"])[:24]
            place_file(ent)
            new_list.append(ent); added += 1
        sounds[:0] = new_list
        if isinstance(meta.get("settings"), dict) and meta["settings"].get("clipSeconds"):
            settings["clipSeconds"] = int(max(3, min(60, meta["settings"]["clipSeconds"])))
        save_db()
    return added, updated


def open_folder(path):
    if sys.platform.startswith("win"):
        os.startfile(path)  # noqa
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ---------------- downloading from a link ----------------

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
MEDIA_RE = re.compile(r"""(?:https?:)?//[^"'\s<>()]+?\.(?:mp3|wav|ogg|m4a|aac|opus|webm|mp4|m4v|mov)(?:\?[^"'\s<>()]*)?"""
                      r"""|/[^"'\s<>()]+?\.(?:mp3|wav|ogg|m4a|aac|opus|webm|mp4|m4v|mov)(?:\?[^"'\s<>()]*)?""", re.I)


def http_get(url, limit):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=25) as r:
        ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        n = int(r.headers.get("Content-Length") or 0)
        if n and n > limit:
            raise ValueError("That file is too big (over 80 MB).")
        data = r.read(limit + 1)
        if len(data) > limit:
            raise ValueError("That file is too big (over 80 MB).")
        return r.geturl(), ctype, data


def fetch_media(url):
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    host = (urlparse(url).hostname or "").lower()
    if any(h in host for h in ("youtube.com", "youtu.be", "tiktok.com", "instagram.com", "spotify.com")):
        raise ValueError("Links to YouTube, TikTok, Instagram or Spotify can't be downloaded. Save the video to your device "
                         "first, then use 'From a file' and trim it.")
    final, ctype, data = http_get(url, MAX_UPLOAD)
    title = None
    ext = os.path.splitext(urlparse(final).path)[1].lower()
    if ctype.startswith("text/html") or (ext not in MEDIA_EXT and data[:200].lstrip().lower().startswith((b"<!doctype", b"<html"))):
        html = data.decode("utf-8", "replace")
        m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
        if m:
            title = unescape(re.sub(r"\s+", " ", m.group(1))).strip()
            title = re.split(r"\s+[|\-–—]\s+", title)[0][:48]
        og = re.search(r"""<meta[^>]+property=["']og:(?:audio|video)(?::url)?["'][^>]+content=["']([^"']+)""", html, re.I)
        links = ([og.group(1)] if og else []) + [unescape(x) for x in MEDIA_RE.findall(html)]
        links = [l for l in links if not l.lower().startswith("//fonts")]
        if not links:
            raise ValueError("Couldn't find a sound or video on that page. Try a direct link to an mp3/mp4 file.")
        media_url = urljoin(final, links[0])
        final, ctype, data = http_get(media_url, MAX_UPLOAD)
        ext = os.path.splitext(urlparse(final).path)[1].lower()
    if ext not in MEDIA_EXT:
        ext = TYPE_EXT.get(ctype, "")
    if not ext:
        raise ValueError("That link isn't a sound or video file.")
    stem = os.path.splitext(os.path.basename(unquote(urlparse(final).path)))[0]
    name = title or clean_name(stem)
    fn = uuid.uuid4().hex[:12] + ext
    with open(os.path.join(TMP_DIR, fn), "wb") as f:
        f.write(data)
    return {"tmp": "/incoming/" + fn, "tmpFile": fn, "name": clean_name(name)}


# ---------------- HTTP ----------------

class Handler(BaseHTTPRequestHandler):
    server_version = "WindUP-Board/2.1"

    def log_message(self, *args):
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path, ctype=None, cache="no-cache", download=None):
        if not path or not os.path.isfile(path):
            return self.send_json({"error": "not found"}, 404)
        ctype = ctype or mimetypes.guess_type(path)[0] or "application/octet-stream"
        size = os.path.getsize(path)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", cache)
        if download:
            self.send_header("Content-Disposition", disposition(download))
        self.end_headers()
        with open(path, "rb") as f:
            while True:
                chunk = f.read(1 << 16)
                if not chunk:
                    break
                self.wfile.write(chunk)

    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 2_000_000:
            raise ValueError("request too large")
        raw = self.rfile.read(n) if n else b"{}"
        return json.loads(raw or b"{}")

    def read_upload(self, dest):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            raise ValueError("empty file")
        if n > MAX_UPLOAD:
            raise ValueError("file is over 80 MB")
        remaining = n
        with open(dest, "wb") as f:
            while remaining > 0:
                chunk = self.rfile.read(min(1 << 16, remaining))
                if not chunk:
                    break
                f.write(chunk)
                remaining -= len(chunk)
        if remaining:
            os.remove(dest)
            raise ValueError("upload was cut off")

    def upload_ext(self, fname):
        ext = os.path.splitext(fname)[1].lower()
        if ext in MEDIA_EXT:
            return ext
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        ext = TYPE_EXT.get(ctype, "")
        if not ext:
            raise ValueError(f"'{fname}' isn't a sound or video file this app can read")
        return ext

    def hdr(self, name, default=""):
        return unquote(self.headers.get(name) or "") or default

    # ----- GET -----
    def do_GET(self):
        u = urlparse(self.path)
        p = u.path
        if p in ("/", "/board"):
            return self.send_file(os.path.join(PUBLIC, "board.html"), "text/html; charset=utf-8")
        if p == "/guest":
            return self.send_file(os.path.join(PUBLIC, "board.html"), "text/html; charset=utf-8")
        if p == "/overlay":
            return self.send_file(os.path.join(PUBLIC, "overlay.html"), "text/html; charset=utf-8")
        if p == "/changelog.json":
            return self.send_file(os.path.join(BASE, "changelog.json"), "application/json")
        if p.startswith("/t/") or p == "/api/trigger":
            # One-tap trigger URLs for Stream Deck ("API Request"/"Website" in background), Touch Portal, shortcuts...
            q = unquote(p[3:]) if p.startswith("/t/") else parse_qs(u.query).get("name", [""])[0]
            if q.lower() in ("stop", "stopall", "stop-all"):
                broadcast("stop", {"id": None})
                return self.send_json({"ok": True, "did": "stop"})
            x = match_name(q)
            if not x:
                return self.send_json({"error": "No sound called " + q}, 404)
            trigger_play(x["id"], "trigger")
            return self.send_json({"ok": True, "played": x["name"]})
        if p == "/engine":
            return self.send_file(os.path.join(PUBLIC, "engine.html"), "text/html; charset=utf-8")
        if p.startswith("/fonts/"):
            fn = os.path.basename(unquote(p[len("/fonts/"):]))
            ctype = {"woff": "font/woff", "woff2": "font/woff2", "ttf": "font/ttf"}.get(fn.rsplit(".", 1)[-1], None)
            return self.send_file(os.path.join(PUBLIC, "fonts", fn), ctype, "max-age=604800")
        if p in ("/icon.svg", "/manifest.json"):
            return self.send_file(os.path.join(PUBLIC, p[1:]))
        if p == "/api/state":
            return self.send_json(snapshot())
        if p == "/api/info":
            return self.send_json({"url": f"http://{lan_ip()}:{PORT}/", "version": app_version(), "update": update_status(),
                                   "engines": engines_count(), "boards": boards_count(), "ip": lan_ip(),
                                   "hotkeys": {"set": len(hotkey_map()), "failed": list(HOTKEY_FAILED), "windows": sys.platform == "win32"},
                                   "lastCheck": last_check})
        if p == "/api/events":
            return self.sse(parse_qs(u.query).get("role", ["board"])[0])
        if p.startswith("/sounds/"):
            path = safe_path(unquote(p[len("/sounds/"):]))
            return self.send_file(path, cache="max-age=86400" if "/pack/" in p else "no-cache")
        if p == "/api/download":
            snd = find(parse_qs(u.query).get("id", [""])[0])
            if not snd:
                return self.send_json({"error": "unknown sound"}, 404)
            ext = os.path.splitext(snd["file"])[1].lower()
            return self.send_file(safe_path(snd["file"]), download=safe_filename(snd["name"]) + ext)
        if p == "/api/backup":
            raw_scope = parse_qs(u.query).get("scope", ["all"])[0]
            scope = raw_scope if raw_scope == "clips" or raw_scope.startswith("cat:") else "all"
            with lock:
                path, n = build_backup(scope)
            try:
                label = "Clips" if scope == "clips" else (scope[4:] + " pack") if scope.startswith("cat:") else "Sounds"
                return self.send_file(path, "application/zip", "no-store",
                                      download=f"WindUP-Board {label} backup {datetime.now():%Y-%m-%d %H%M}.zip")
            finally:
                try:
                    os.remove(path)
                except OSError:
                    pass
        if p.startswith("/incoming/"):
            return self.send_file(os.path.join(TMP_DIR, os.path.basename(unquote(p[len("/incoming/"):]))))
        return self.send_json({"error": "not found"}, 404)

    def sse(self, role):
        role = "engine" if role == "engine" else "board"
        q = queue.Queue()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        with lock:
            listeners[q] = role
        if role == "engine":
            broadcast("engines", {"engines": engines_count()})
            log("\033[38;2;34;227;160mPC engine connected\033[0m", "ok")
        try:
            self.wfile.write(f"retry: 1500\nevent: state\ndata: {json.dumps(snapshot(), ensure_ascii=False)}\n\n".encode())
            self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=15)
                except queue.Empty:
                    msg = b": ping\n\n"
                self.wfile.write(msg)
                self.wfile.flush()
        except OSError:
            pass
        finally:
            with lock:
                listeners.pop(q, None)
                if role == "engine" and engines_count() == 0:
                    status.update(engineReady=False, playing=[], micOn=False, replay=False, bleep="off")
                    log("\033[38;2;255;184;0mPC engine closed\033[0m \033[38;2;140;140;165m- reopen localhost:%d/engine to keep sounds working\033[0m" % PORT, "warn")
            if role == "engine":
                broadcast("engines", {"engines": engines_count()})
                broadcast("status", status)

    # ----- POST -----
    def do_POST(self):
        u = urlparse(self.path)
        p = u.path
        qs = parse_qs(u.query)
        try:
            if p == "/api/upload":
                return self.upload()
            if p == "/api/replace":
                return self.replace(qs.get("id", [""])[0])
            if p == "/api/clip-upload":
                return self.clip_upload(qs.get("req", [""])[0])
            if p == "/api/restore":
                return self.restore()
            data = self.read_json()
            if p == "/api/play":
                if not trigger_play(data.get("id"), str(data.get("via", ""))[:20]):
                    return self.send_json({"error": "unknown sound"}, 404)
                return self.send_json({"ok": True, "engines": engines_count()})
            if p == "/api/guest-play":
                if not settings.get("guestOn"):
                    return self.send_json({"error": "Guest mode is off on this PC"}, 403)
                if str(data.get("pin", "")) != str(settings.get("guestPin", "")):
                    time.sleep(0.6)
                    return self.send_json({"error": "Wrong PIN"}, 403)
                if data.get("stop"):
                    broadcast("stop", {"id": None})
                    return self.send_json({"ok": True})
                if not trigger_play(data.get("id"), "guest"):
                    return self.send_json({"error": "unknown sound"}, 404)
                return self.send_json({"ok": True})
            if p == "/api/combo":
                with lock:
                    steps = [i for i in data.get("steps", []) if find(i)][:12]
                    if not steps:
                        return self.send_json({"error": "Pick at least one sound"}, 400)
                    c = next((x for x in combos if x["id"] == data.get("id")), None)
                    if not c:
                        c = {"id": "c-" + uuid.uuid4().hex[:8], "cat": "Combos"}
                        combos.insert(0, c)
                    c["name"] = str(data.get("name") or "Combo").strip()[:48]
                    c["steps"] = steps
                    c["gap"] = int(max(-2000, min(3000, float(data.get("gap", 150)))))
                    c["icon"] = str(data.get("icon") or "i:layers")[:24]
                    c["dur"] = round(sum((find(i) or {}).get("dur") or 1 for i in steps) + c["gap"] / 1000 * (len(steps) - 1), 2)
                    save_db()
                push_combos()
                return self.send_json(c)
            if p == "/api/combo-delete":
                with lock:
                    combos[:] = [x for x in combos if x["id"] != data.get("id")]
                    save_db()
                push_combos()
                return self.send_json({"ok": True})
            if p == "/api/profile":
                act, name = data.get("action"), str(data.get("name", "")).strip()[:32]
                with lock:
                    profs = settings["profiles"]
                    if act == "save" and name:
                        snap = {k: settings.get(k) for k in PROFILE_KEYS}
                        cur = next((x for x in profs if x["name"].lower() == name.lower()), None)
                        if cur:
                            cur["settings"] = snap
                        else:
                            profs.append({"name": name, "settings": snap})
                        settings["activeProfile"] = name
                        log(f"Saved profile \033[38;2;245;245;250m{name}\033[0m", "ok")
                    elif act == "load":
                        cur = next((x for x in profs if x["name"] == name), None)
                        if not cur:
                            return self.send_json({"error": "No profile called that"}, 404)
                        settings.update({k: v for k, v in cur["settings"].items() if k in PROFILE_KEYS and v is not None})
                        settings["activeProfile"] = name
                        log(f"Switched to profile \033[38;2;245;245;250m{name}\033[0m", "ok")
                    elif act == "delete":
                        settings["profiles"] = [x for x in profs if x["name"] != name]
                        if settings.get("activeProfile") == name:
                            settings["activeProfile"] = ""
                    save_db()
                broadcast("settings", public_settings())
                return self.send_json(public_settings())
            if p == "/api/stop":
                broadcast("stop", {"id": data.get("id")})
                return self.send_json({"ok": True})
            if p == "/api/mic":
                broadcast("mic", {"on": bool(data.get("on"))})
                return self.send_json({"ok": True})
            if p == "/api/status":
                with lock:
                    status["micOn"] = bool(data.get("micOn"))
                    status["engineReady"] = bool(data.get("engineReady"))
                    status["replay"] = bool(data.get("replay"))
                    status["bleep"] = str(data.get("bleep", "off"))[:12]
                    status["playing"] = [i for i in data.get("playing", []) if isinstance(i, str)][:300]
                broadcast("status", status)
                return self.send_json({"ok": True})
            if p == "/api/update":
                with lock:
                    s = find(data.get("id"))
                    if not s:
                        return self.send_json({"error": "unknown sound"}, 404)
                    if "name" in data:
                        s["name"] = str(data["name"]).strip()[:48] or s["name"]
                    if "volume" in data:
                        s["volume"] = max(0.0, min(2.0, float(data["volume"])))
                    if "color" in data:
                        c = data["color"]
                        s["color"] = c if (c is None or re.fullmatch(r"#[0-9a-fA-F]{6}", str(c))) else s.get("color")
                    if "icon" in data:
                        s["icon"] = str(data["icon"]).strip()[:24] or s.get("icon", "i:music")
                    if "cat" in data:
                        s["cat"] = str(data["cat"]).strip()[:32] or MY
                    if "fav" in data:
                        s["fav"] = bool(data["fav"])
                    if "dur" in data and isinstance(data["dur"], (int, float)):
                        s["dur"] = round(float(data["dur"]), 2)
                    if "fadeIn" in data:
                        s["fadeIn"] = round(max(0.0, min(5.0, float(data["fadeIn"]))), 2)
                    if "fadeOut" in data:
                        s["fadeOut"] = round(max(0.0, min(5.0, float(data["fadeOut"]))), 2)
                    if "rate" in data:
                        s["rate"] = round(max(0.5, min(2.0, float(data["rate"]))), 2)
                    if "reverse" in data:
                        s["reverse"] = bool(data["reverse"])
                    if "repeat" in data:
                        s["repeat"] = int(max(1, min(10, float(data["repeat"]))))
                    if "loop" in data:
                        s["loop"] = bool(data["loop"])
                    if "hotkey" in data:
                        hk = normalize_hotkey(data["hotkey"])
                        for other in sounds:
                            if hk and other is not s and other.get("hotkey") == hk:
                                other["hotkey"] = ""
                        s["hotkey"] = hk
                        hotkeys_changed()
                    if "name" in data or "cat" in data:
                        place_file(s)
                    save_db()
                push_sounds()
                return self.send_json(s)
            if p == "/api/reorder":
                ids = data.get("ids", [])
                with lock:
                    by_id = {s["id"]: s for s in sounds}
                    new = [by_id.pop(i) for i in ids if i in by_id]
                    rest = [s for s in sounds if s["id"] in by_id]
                    sounds[:] = new + rest
                    save_db()
                push_sounds()
                return self.send_json({"ok": True})
            if p == "/api/delete":
                with lock:
                    s = find(data.get("id"))
                    if not s:
                        return self.send_json({"error": "unknown sound"}, 404)
                    sounds.remove(s)
                    save_db()
                    if not s.get("builtin") and not s["file"].startswith("pack/"):
                        try:
                            os.remove(safe_path(s["file"]))
                        except (OSError, TypeError):
                            pass
                broadcast("stop", {"id": s["id"]})
                push_sounds()
                return self.send_json({"ok": True})
            if p == "/api/settings":
                with lock:
                    if "clipSeconds" in data:
                        settings["clipSeconds"] = int(max(3, min(60, float(data["clipSeconds"]))))
                    if "swearFilter" in data:
                        settings["swearFilter"] = bool(data["swearFilter"])
                        log("Swear bleeper " + ("\033[38;2;34;227;160mon\033[0m" if settings["swearFilter"] else "\033[38;2;140;140;165moff\033[0m"), "bleep")
                    if "bleepDelay" in data:
                        settings["bleepDelay"] = round(max(0.0, min(3.0, float(data["bleepDelay"]))), 1)
                    if "swearWords" in data and isinstance(data["swearWords"], list):
                        words = []
                        for w in data["swearWords"]:
                            w = str(w).strip().lower()
                            star = w.endswith("*")
                            w = re.sub(r"[^a-z0-9']", "", w)[:24]
                            if len(w) >= 2:
                                words.append(w + ("*" if star else ""))
                        settings["swearWords"] = sorted(set(words))[:400]
                    if data.get("voiceFx") in VOICE_FX:
                        if data["voiceFx"] != settings.get("voiceFx"):
                            log("Voice changer: \033[38;2;245;245;250m" + data["voiceFx"] + "\033[0m", "voice")
                        settings["voiceFx"] = data["voiceFx"]
                    if "voicePitch" in data:
                        settings["voicePitch"] = int(max(-12, min(12, float(data["voicePitch"]))))
                    if "voiceMix" in data:
                        settings["voiceMix"] = int(max(0, min(100, float(data["voiceMix"]))))
                    if "voiceCommands" in data:
                        settings["voiceCommands"] = bool(data["voiceCommands"])
                        log("Voice commands " + ("\033[38;2;34;227;160mon\033[0m" if settings["voiceCommands"] else "\033[38;2;140;140;165moff\033[0m"), "voice")
                    if "autoLevel" in data:
                        settings["autoLevel"] = bool(data["autoLevel"])
                    if isinstance(data.get("triggers"), list):
                        trg = []
                        for t in data["triggers"][:50]:
                            ph = re.sub(r"[^a-z0-9' ]", "", str((t or {}).get("phrase", "")).lower()).strip()[:40]
                            if len(ph) >= 2 and find_any((t or {}).get("id")):
                                trg.append({"phrase": ph, "id": t["id"]})
                        settings["triggers"] = trg
                    if data.get("accent") in ("purple", "ocean", "sunset", "toxic", "gold", "crimson", "ice"):
                        settings["accent"] = data["accent"]
                    if "voiceTriggers" in data:
                        settings["voiceTriggers"] = bool(data["voiceTriggers"])
                    if "guestOn" in data:
                        settings["guestOn"] = bool(data["guestOn"])
                    if "guestPin" in data:
                        pin = re.sub(r"\D", "", str(data["guestPin"]))[:6]
                        if pin and len(pin) >= 4:
                            settings["guestPin"] = pin
                    if "stopHotkey" in data:
                        settings["stopHotkey"] = normalize_hotkey(data["stopHotkey"])
                        hotkeys_changed()
                    if data.get("bleepSound") in ("beep", "silence", "duck", "horn"):
                        settings["bleepSound"] = data["bleepSound"]
                    if "bleepLead" in data:
                        settings["bleepLead"] = int(max(0, min(60, float(data["bleepLead"]))))
                    if data.get("resetSwearWords"):
                        settings["swearWords"] = list(DEFAULT_SWEARS)
                    save_db()
                broadcast("settings", public_settings())
                return self.send_json(public_settings())
            if p == "/api/restart":
                self.send_json({"ok": True})
                restart_server()
                return
            if p == "/api/check-request":
                if not engines_count():
                    return self.send_json({"error": "Open the PC engine (localhost:8765/engine in Chrome) and press Start first"}, 409)
                broadcast("runcheck", {"from": "phone"})
                log("Running the setup check...", "info")
                return self.send_json({"ok": True})
            if p == "/api/check-result":
                last_check.clear()
                last_check.update({"at": int(time.time()), "items": data.get("items", [])[:40], "done": bool(data.get("done"))})
                broadcast("checkresult", last_check)
                if data.get("done"):
                    items = last_check["items"]
                    bad = sum(1 for i in items if i.get("state") == "fail")
                    warn = sum(1 for i in items if i.get("state") == "warn")
                    good = sum(1 for i in items if i.get("state") == "ok")
                    log(f"Setup check: {good} ok, {warn} to look at, {bad} to fix", "ok" if not bad else "warn")
                return self.send_json({"ok": True})
            if p == "/api/voicecmd":
                said = re.sub(r"[^\w '*-]", "", str(data.get("said", "")))[:80]
                did = re.sub(r"[^\w '*:().-]", "", str(data.get("did", "")))[:80]
                log(f"\033[38;2;34;211;238m\"{said}\"\033[0m  \033[38;2;140;140;165m→\033[0m  {did}", "voice")
                return self.send_json({"ok": True})
            if p == "/api/bleeped":
                w = re.sub(r"[^a-z*']", "", str(data.get("word", "")).lower())[:24]
                shown = (w[0] + "*" * (len(w) - 1)) if len(w) > 1 else "a swear"
                late = "   \033[38;2;255;184;0m(too late - raise the voice delay)\033[0m" if data.get("late") else ""
                log(f"\033[38;2;255;79;216mBleeped {shown}\033[0m{late}", "bleep")
                return self.send_json({"ok": True})
            if p == "/api/clip":
                req = re.sub(r"[^a-zA-Z0-9]", "", str(data.get("req", "")))[:24]
                if not engines_count():
                    return self.send_json({"error": "The PC engine isn't open"}, 409)
                if not status.get("replay"):
                    return self.send_json({"error": "Clipping is off on the PC. Turn on 'Clip that' in the engine."}, 409)
                broadcast("clip-request", {"req": req, "seconds": settings["clipSeconds"]})
                return self.send_json({"ok": True})
            if p == "/api/clip-error":
                broadcast("clip-error", {"req": str(data.get("req", ""))[:24], "error": str(data.get("error", "Clip failed"))[:200]})
                return self.send_json({"ok": True})
            if p == "/api/open-folder":
                cat = data.get("cat")
                path = os.path.join(SOUNDS_DIR, folder_for(cat)) if cat else SOUNDS_DIR
                if not os.path.isdir(path):
                    path = SOUNDS_DIR
                try:
                    open_folder(path)
                except Exception as e:
                    return self.send_json({"error": f"Couldn't open the folder: {e}", "path": path}, 500)
                return self.send_json({"ok": True, "path": path})
            if p == "/api/where":
                snd = find(data.get("id"))
                return self.send_json({"path": safe_path(snd["file"]) if snd else SOUNDS_DIR, "root": SOUNDS_DIR})
            if p == "/api/restore-pack":
                with lock:
                    n = install_pack(force=True)
                push_sounds()
                return self.send_json({"ok": True, "added": n})
            if p == "/api/fetch-url":
                url = str(data.get("url", "")).strip()
                if not url:
                    return self.send_json({"error": "Paste a link first"}, 400)
                try:
                    return self.send_json(fetch_media(url))
                except ValueError as e:
                    return self.send_json({"error": str(e)}, 400)
                except Exception as e:
                    return self.send_json({"error": f"Couldn't download that link ({e.__class__.__name__}). Check it opens in a browser."}, 400)
            if p == "/api/adopt-incoming":
                # keep a downloaded file as-is (no trimming)
                fn = os.path.basename(str(data.get("tmpFile", "")))
                src = os.path.join(TMP_DIR, fn)
                if not fn or not os.path.isfile(src):
                    return self.send_json({"error": "That download has expired, try again"}, 404)
                with lock:
                    e = new_entry(clean_name(str(data.get("name") or "Sound")), ".incoming/" + fn, data.get("cat") or MY, data.get("icon") or "🎵")
                    sounds.insert(0, e)
                    place_file(e)
                    save_db()
                push_sounds()
                return self.send_json(e)
            return self.send_json({"error": "not found"}, 404)
        except (ValueError, TypeError, KeyError) as e:
            return self.send_json({"error": str(e)}, 400)

    def upload(self):
        fname = os.path.basename(self.hdr("X-Filename", "sound"))
        ext = self.upload_ext(fname)
        sid = uuid.uuid4().hex[:10]
        file = ".incoming/" + sid + ext
        self.read_upload(os.path.join(TMP_DIR, sid + ext))
        with lock:
            e = new_entry(clean_name(self.hdr("X-Name") or os.path.splitext(fname)[0]), file,
                          self.hdr("X-Category", MY), self.hdr("X-Icon", "🎵"))
            e["id"] = sid
            try:
                e["dur"] = round(float(self.headers.get("X-Duration") or 0), 2) or None
            except ValueError:
                pass
            sounds.insert(0, e)
            place_file(e)
            save_db()
        push_sounds()
        return self.send_json(e)

    def restore(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_RESTORE:
            return self.send_json({"error": "That backup is empty or too big"}, 400)
        os.makedirs(TMP_DIR, exist_ok=True)
        path = os.path.join(TMP_DIR, f"restore-{uuid.uuid4().hex[:8]}.zip")
        remaining = n
        with open(path, "wb") as f:
            while remaining > 0:
                chunk = self.rfile.read(min(1 << 16, remaining))
                if not chunk:
                    break
                f.write(chunk)
                remaining -= len(chunk)
        try:
            if remaining:
                raise ValueError("Upload was cut off")
            with lock:
                added, updated = restore_backup(path)
        except zipfile.BadZipFile:
            return self.send_json({"error": "That file isn't a zip backup"}, 400)
        except ValueError as e:
            return self.send_json({"error": str(e)}, 400)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
        push_sounds()
        broadcast("settings", public_settings())
        return self.send_json({"ok": True, "added": added, "updated": updated})

    def clip_upload(self, req):
        req = re.sub(r"[^a-zA-Z0-9]", "", req)[:24]
        fn = "clip-" + uuid.uuid4().hex[:10] + ".wav"
        self.read_upload(os.path.join(TMP_DIR, fn))
        broadcast("clip-ready", {"req": req, "tmp": "/incoming/" + fn, "tmpFile": fn,
                                 "dur": self.headers.get("X-Duration") or ""})
        return self.send_json({"ok": True})

    def replace(self, sid):
        s = find(sid)
        if not s:
            return self.send_json({"error": "unknown sound"}, 404)
        ext = self.upload_ext(os.path.basename(self.hdr("X-Filename", "clip.wav")))
        tmpname = uuid.uuid4().hex[:10] + ext
        self.read_upload(os.path.join(TMP_DIR, tmpname))
        with lock:
            old = s["file"]
            if not old.startswith("pack/"):
                try:
                    os.remove(safe_path(old))
                except (OSError, TypeError):
                    pass
            s["file"] = ".incoming/" + tmpname
            s["builtin"] = False
            try:
                s["dur"] = round(float(self.headers.get("X-Duration") or 0), 2) or s.get("dur")
            except ValueError:
                pass
            if self.hdr("X-Name"):
                s["name"] = clean_name(self.hdr("X-Name"))
            place_file(s)
            save_db()
        broadcast("stop", {"id": sid})
        push_sounds()
        return self.send_json(s)


# ---------------- startup banner ----------------
LOGO = {
    "W": ["██╗    ██╗", "██║    ██║", "██║ █╗ ██║", "██║███╗██║", "╚███╔███╔╝", " ╚══╝╚══╝ "],
    "I": ["██╗", "██║", "██║", "██║", "██║", "╚═╝"],
    "N": ["███╗   ██╗", "████╗  ██║", "██╔██╗ ██║", "██║╚██╗██║", "██║ ╚████║", "╚═╝  ╚═══╝"],
    "D": ["██████╗ ", "██╔══██╗", "██║  ██║", "██║  ██║", "██████╔╝", "╚═════╝ "],
    "U": ["██╗   ██╗", "██║   ██║", "██║   ██║", "██║   ██║", "╚██████╔╝", " ╚═════╝ "],
    "P": ["██████╗ ", "██╔══██╗", "██████╔╝", "██╔═══╝ ", "██║     ", "╚═╝     "],
    "-": ["      ", "      ", "█████╗", "╚════╝", "      ", "      "],
    "B": ["██████╗ ", "██╔══██╗", "██████╔╝", "██╔══██╗", "██████╔╝", "╚═════╝ "],
    "O": [" ██████╗ ", "██╔═══██╗", "██║   ██║", "██║   ██║", "╚██████╔╝", " ╚═════╝ "],
    "A": [" █████╗ ", "██╔══██╗", "███████║", "██╔══██║", "██║  ██║", "╚═╝  ╚═╝"],
    "R": ["██████╗ ", "██╔══██╗", "██████╔╝", "██╔══██╗", "██║  ██║", "╚═╝  ╚═╝"],
}


def logo_rows(word):
    return ["".join(LOGO[ch][r] for ch in word) for r in range(6)]


def app_version():
    try:
        return open(os.path.join(BASE, "version.txt"), encoding="utf-8").read().strip() or "?"
    except Exception:
        return "?"


def update_status():
    try:
        return json.load(open(os.path.join(BASE, ".update_status"), encoding="utf-8"))
    except Exception:
        return {"state": "off"}


def update_line():
    st = update_status()
    return {"updated": ("● Just updated (" + st.get("detail", "") + ")", "\033[38;2;34;227;160m"),
            "current": ("Up to date", "\033[38;2;34;227;160m"),
            "offline": ("Couldn't check for updates", "\033[38;2;255;184;0m"),
            "failed": ("Update failed - using this version", "\033[38;2;255;184;0m")}.get(st.get("state"), ("Auto-update off", "\033[38;2;140;140;165m"))


# ---------------- Global hotkeys (Windows) ----------------
# Uses the standard Windows RegisterHotKey API: works while you're in a game, needs no admin rights,
# and doesn't read any other keys (it's not a keylogger and anti-cheat treats it like any media key).
VK = {**{f"F{i}": 0x6F + i for i in range(1, 25)}, **{str(i): 0x30 + i for i in range(10)},
      **{chr(c): c for c in range(ord("A"), ord("Z") + 1)}, **{f"NUM{i}": 0x60 + i for i in range(10)},
      "NUM*": 0x6A, "NUM+": 0x6B, "NUM-": 0x6D, "NUM.": 0x6E, "NUM/": 0x6F, "PAUSE": 0x13, "SCROLLLOCK": 0x91,
      "INSERT": 0x2D, "HOME": 0x24, "PAGEUP": 0x21, "PAGEDOWN": 0x22, "END": 0x23, "DELETE": 0x2E}
MODS = {"ALT": 1, "CTRL": 2, "SHIFT": 4, "WIN": 8}
_hk_thread_id = None


def normalize_hotkey(v):
    parts = [p.strip().upper() for p in re.split(r"[+ ]+", str(v or "")) if p.strip()]
    parts = ["CTRL" if p in ("CONTROL", "CTL") else "NUM" + p[6:] if p.startswith("NUMPAD") else p for p in parts]
    mods = [m for m in ("CTRL", "ALT", "SHIFT", "WIN") if m in parts]
    keys = [p for p in parts if p not in MODS]
    if len(keys) != 1 or keys[0] not in VK:
        return ""
    k = keys[0]
    if not mods and (len(k) == 1):        # a bare letter/number would fire while typing in chat
        return ""
    return "+".join([m.title() for m in mods] + [k.title() if k.startswith("NUM") or len(k) > 2 else k])


def hotkey_map():
    m = {s["hotkey"]: s["id"] for s in sounds if s.get("hotkey")}
    if settings.get("stopHotkey"):
        m[settings["stopHotkey"]] = "__stop__"
    return m


def hotkeys_changed():
    if _hk_thread_id and sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(_hk_thread_id, 0x8001, 0, 0)  # WM_APP+1: re-register
        except Exception:
            pass


def hotkey_thread():
    global _hk_thread_id
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    _hk_thread_id = kernel32.GetCurrentThreadId()
    registered = {}

    def register_all():
        for hid in list(registered):
            user32.UnregisterHotKey(None, hid)
        registered.clear()
        HOTKEY_FAILED.clear()
        for n, (combo, sid) in enumerate(hotkey_map().items(), start=1):
            parts = combo.upper().split("+")
            mods = sum(MODS.get(p, 0) for p in parts[:-1]) | 0x4000  # MOD_NOREPEAT
            if user32.RegisterHotKey(None, n, mods, VK.get(parts[-1], 0)):
                registered[n] = sid
            else:
                HOTKEY_FAILED.append(combo)
                log(f"Hotkey {combo} is already used by another app - pick a different one", "warn")
        if registered:
            log(f"{len(registered)} hotkey(s) ready", "ok")

    register_all()
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
        if msg.message == 0x0312:            # WM_HOTKEY
            sid = registered.get(msg.wParam)
            if sid == "__stop__":
                broadcast("stop", {"id": None})
            elif sid:
                trigger_play(sid, "hotkey")
        elif msg.message == 0x8001:
            register_all()


def start_hotkeys():
    if sys.platform == "win32":
        threading.Thread(target=hotkey_thread, daemon=True).start()


def restart_server():
    """Restart WindUP-Board in the same window (phone and engine reconnect by themselves)."""
    def go():
        time.sleep(0.5)
        log("\033[38;2;255;184;0mRestarting WindUP-Board (and checking for updates)...\033[0m", "warn")
        try:
            sys.stdout.write("\033[r"); sys.stdout.flush()
        except Exception:
            pass
        try:
            SERVER.server_close()
        except Exception:
            pass
        if os.environ.get("WINDUP_LOOP"):
            os._exit(3)  # the Start .bat sees this and starts it again
        args = [sys.executable, os.path.abspath(__file__)] + [a for a in sys.argv[1:] if a != "--no-browser"] + ["--no-browser"]
        subprocess.Popen(args, cwd=BASE)
        os._exit(0)
    threading.Thread(target=go, daemon=True).start()


def quiet_error(request, client_address):
    err = sys.exc_info()[1]
    if isinstance(err, (ConnectionError, TimeoutError, BrokenPipeError)):
        return  # a phone went to sleep or a tab closed: nothing to worry about
    log(f"Problem with a request: {err}", "warn")


OUT_LOCK = threading.Lock()


LOG_KINDS = {  # marker, colour
    "play": ("►", (182, 92, 240)), "ok": ("●", (34, 227, 160)), "warn": ("▲", (255, 184, 0)),
    "bleep": ("*", (255, 79, 216)), "voice": ("◆", (34, 211, 238)), "info": ("•", (140, 140, 165)),
}


def log(msg, kind="info"):
    """Short timestamped line printed under the pinned banner."""
    mark, (r, g, b) = LOG_KINDS.get(kind, LOG_KINDS["info"])
    try:
        with OUT_LOCK:
            print(f"  \033[38;2;95;92;120m{time.strftime('%H:%M:%S')}\033[0m  \033[38;2;{r};{g};{b}m{mark}\033[0m  {msg}", flush=True)
    except Exception:
        pass


def pin_banner(lines):
    """Keep the logo at the top: anything printed later scrolls underneath it."""
    if not sys.stdout.isatty():
        return
    try:
        cols, rows = shutil.get_terminal_size((120, 40))
        vis = lambda t: len(re.sub(r"\033\[[0-9;]*m", "", t))
        used = sum(max(1, -(-vis(l) // cols)) for l in lines)
        if rows - used < 6 or used != len(lines):
            return False  # window too small to pin; just let it scroll normally
        sys.stdout.write(f"\033[{used + 1};{rows}r\033[{used + 1};1H")
        sys.stdout.flush()
        import atexit
        atexit.register(lambda: (sys.stdout.write("\033[r\033[?25h"), sys.stdout.flush()))
        return True
    except Exception:
        return False


# Colours the logo cycles through: purple -> pink -> cyan -> back to purple
LOGO_CYCLE = [(124, 92, 255), (182, 92, 240), (255, 79, 216), (150, 100, 255), (34, 211, 238), (124, 92, 255)]


def cycle_colour(t):
    t = t % 1.0
    seg = t * (len(LOGO_CYCLE) - 1)
    i = int(seg)
    f = seg - i
    a, b = LOGO_CYCLE[i], LOGO_CYCLE[i + 1]
    return tuple(int(a[k] + (b[k] - a[k]) * f) for k in range(3))


def animate_logo(rows, first_line, pad, eq, tag):
    """Slowly shifts the logo's colours. Redraws only the logo lines at the top of the window."""
    width = max(len(r) for r in rows)
    bars = "▁▂▃▄▅▆▇█"
    step = 3  # one colour per 3 columns keeps the console output small
    frame = 0
    sys.stdout.write("\033[?25l")  # hide the blinking cursor
    while True:
        phase = frame * 0.012
        out = ["\0337"]  # save cursor
        for r, row in enumerate(rows):
            line = [f"\033[{first_line + r};1H{pad}"]
            for c in range(0, len(row), step):
                rgb = cycle_colour(c / (width * 1.6) - phase)
                line.append("\033[38;2;%d;%d;%dm" % rgb + row[c:c + step])
            out.append("".join(line) + "\033[0m")
        # the equaliser bounces too
        import math
        eqline = [f"\033[{first_line + len(rows)};1H{pad}"]
        for c in range(len(eq)):
            h = (math.sin(c * 0.55 + frame * 0.35) + math.sin(c * 0.23 - frame * 0.21) + 2) / 4
            rgb = cycle_colour(c / (width * 1.6) - phase)
            eqline.append("\033[38;2;%d;%d;%dm" % rgb + bars[min(7, int(h * 8))])
        eqline.append("  \033[38;2;245;245;250m\033[1m" + tag + "\033[0m")
        out.append("".join(eqline))
        out.append("\0338")  # back to where the log lines go
        try:
            with OUT_LOCK:
                sys.stdout.write("".join(out))
                sys.stdout.flush()
        except Exception:
            return
        frame += 1
        time.sleep(0.14)


def show_banner(phone, count, extra):
    if os.name == "nt":
        os.system("")  # switches on colour support in the Windows console
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    rows = logo_rows("WINDUP-BOARD")
    width = max(len(r) for r in rows)
    pad = "  "

    def grad(i, n):  # purple -> pink, like the app
        t = i / max(1, n - 1)
        r, g, b = int(124 + (255 - 124) * t), int(92 + (79 - 92) * t), int(255 + (216 - 255) * t)
        return f"\033[38;2;{r};{g};{b}m"

    reset, dim, bold, green, white = "\033[0m", "\033[38;2;140;140;165m", "\033[1m", "\033[38;2;34;227;160m", "\033[38;2;245;245;250m"
    try:
        out = ["", ""]
        for row in rows:
            line = pad
            for i, ch in enumerate(row):
                line += (grad(i, width) + ch) if ch != " " else " "
            out.append(line + reset)
        # equaliser bars under the logo
        bars = "▁▂▃▅▆▇█▇▆▅▃▂▁▂▄▆█▆▄▂▁▃▅▇▅▃▁"
        eq = (bars * (width // len(bars) + 1))[:width - 24]
        tag = "powered by RhavaApps"
        out.append(pad + "".join(grad(i, width) + c for i, c in enumerate(eq)) + "  " + white + bold + tag + reset)
        out.append("")
        box = width
        edge = "\033[38;2;88;70;150m"
        label_c, cyan = "\033[38;2;150;140;190m", "\033[38;2;34;211;238m"
        title = " WINDUP-BOARD · STATUS "
        out.append(pad + edge + "╭─" + "\033[38;2;182;92;240m" + bold + title + reset + edge + "─" * (box - 3 - len(title)) + "╮" + reset)

        def boxline(icon, label, value, col=white, ic=label_c):
            vis = f"  {icon}  {label:<16}{value}"
            fill = " " * max(0, box - 2 - len(vis))
            return (pad + edge + "│" + reset + "  " + ic + icon + reset + "  " + label_c + f"{label:<16}" + reset
                    + col + value + reset + fill + edge + "│" + reset)

        out.append(boxline("●", "Status", "Running", green + bold, green))
        out.append(boxline("■", "PC engine", f"http://localhost:{PORT}/engine", cyan))
        out.append(boxline("□", "On your phone", phone, cyan + bold))
        out.append(boxline("♫", "Sounds loaded", f"{count}{extra}"))
        ut, uc = update_line()
        out.append(boxline("↻", "Version", f"v{app_version()}  ·  {ut}", uc))
        out.append(pad + edge + "╰" + "─" * (box - 2) + "╯" + reset)
        out.append(pad + dim + "Keep this window open while you play  ·  close it to stop WindUP-Board" + reset)
        act = " ACTIVITY "
        out.append(pad + edge + "──" + "\033[38;2;150;140;190m" + bold + act + reset + edge + "─" * (box - 2 - len(act)) + reset)
        if sys.stdout.isatty():
            sys.stdout.write("\033[2J\033[H")
        print("\n".join(out), flush=True)
        if pin_banner(out) and "--still" not in sys.argv:
            threading.Thread(target=animate_logo, args=(rows, 3, pad, eq, tag), daemon=True).start()
    except (UnicodeEncodeError, UnicodeError):
        print("=" * 60)
        print("  WINDUP-BOARD is running            (powered by RhavaApps)")
        print("=" * 60)
        print(f"  PC engine:      http://localhost:{PORT}/engine")
        print(f"  On your phone:  {phone}")
        print(f"  Sounds loaded:  {count}{extra}")
        print("  Keep this window open. Close it to stop WindUP-Board.")
        print("=" * 60)


def main():
    clean_tmp()
    with lock:
        added_pack = install_pack()
        migrate_files()
        added = adopt_loose_files()
    try:
        srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    except OSError as e:
        print(f"\nCould not start on port {PORT}: {e}")
        print("Is the soundboard already running? Close the other window and try again.")
        if sys.stdin and sys.stdin.isatty():
            input("Press Enter to close...")
        sys.exit(1)
    global SERVER
    SERVER = srv
    start_hotkeys()
    srv.daemon_threads = True
    srv.handle_error = quiet_error
    phone = f"http://{lan_ip()}:{PORT}/"
    extra = (f"  (+{added_pack} built-in)" if added_pack else "") + (f"  (+{added} from folder)" if added else "")
    show_banner(phone, len(sounds), extra)
    if "--no-browser" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(f"http://localhost:{PORT}/engine")).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
