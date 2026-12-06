"""WindUP-Board auto-updater (powered by RhavaApps).

Runs before the server starts. If update_config.json points at a GitHub repo and that repo has a newer
version.txt, it downloads the new files and copies them in. Your own sounds, clips, favourites and
settings (sounds.json and the sounds folder) are never touched or deleted.
Standard library only, so nothing needs installing.
"""
import io
import json
import os
import re
import sys
import time
import urllib.request
import zipfile

BASE = os.path.dirname(os.path.abspath(__file__))
STATUS = os.path.join(BASE, ".update_status")


def say(msg):
    try:
        print("  " + msg, flush=True)
    except Exception:
        pass


def done(state, detail=""):
    try:
        with open(STATUS, "w", encoding="utf-8") as f:
            json.dump({"state": state, "detail": detail, "at": int(time.time())}, f)
    except Exception:
        pass
    sys.exit(0)


def ver(v):
    nums = [int(x) for x in re.findall(r"\d+", v or "")[:3]]
    return tuple(nums + [0] * (3 - len(nums)))


def fetch(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": "WindUP-Board-updater", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def main():
    try:
        cfg = json.load(open(os.path.join(BASE, "update_config.json"), encoding="utf-8"))
    except Exception:
        cfg = {}
    repo, branch = str(cfg.get("repo", "")).strip(), str(cfg.get("branch", "main")).strip() or "main"
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        done("off", "Auto-update isn't set up")
    try:
        local = open(os.path.join(BASE, "version.txt"), encoding="utf-8").read().strip()
    except Exception:
        local = "0"
    say("Checking for WindUP-Board updates...")
    try:
        remote = fetch(f"https://raw.githubusercontent.com/{repo}/{branch}/version.txt?t={int(time.time())}", 6).decode().strip()
    except Exception:
        say("Couldn't check for updates (no internet?). Starting anyway.")
        done("offline", "Couldn't reach GitHub")
    if ver(remote) <= ver(local):
        done("current", local)
    say(f"Updating WindUP-Board v{local} -> v{remote} ...")
    try:
        data = fetch(f"https://codeload.github.com/{repo}/zip/refs/heads/{branch}", 120)
        z = zipfile.ZipFile(io.BytesIO(data))
    except Exception as e:
        say(f"Download failed ({e}). Starting the version you have.")
        done("failed", str(e)[:80])
    changed = 0
    for info in z.infolist():
        name = info.filename.replace("\\", "/")
        rel = name.split("/", 1)[1] if "/" in name else ""
        if not rel or rel.endswith("/") or rel.startswith("/") or ".." in rel.split("/"):
            continue
        low = rel.lower()
        dest = os.path.join(BASE, *rel.split("/"))
        if low == "sounds.json" or low.startswith(".update"):
            continue                                   # your sound list and settings
        if low.startswith("sounds/") and not low.startswith("sounds/pack/"):
            continue                                   # your clips and imported sounds
        if (low.startswith("sounds/pack/") or low.endswith(".bat")) and os.path.exists(dest):
            continue                                   # built-ins: only add new ones; never rewrite the running .bat
        try:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            tmp = dest + ".part"
            with open(tmp, "wb") as f:
                f.write(z.read(info))
            os.replace(tmp, dest)
            changed += 1
        except Exception as e:
            say(f"Couldn't update {rel}: {e}")
    say(f"Updated to v{remote} ({changed} files).")
    done("updated", f"{local} -> {remote}")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        say(f"Updater problem: {e}. Starting anyway.")
        done("failed", str(e)[:80])
