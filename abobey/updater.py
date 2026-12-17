"""GitHub'dan avtomatik yangilanish.

Abobey ishlab turganda har daqiqada (UPDATE_EVERY) `git fetch` qiladi. GitHub'da yangi
o'zgarish (merge qilingan PR) bo'lsa, main.py 10-kod bilan chiqadi va start.sh
`git pull` qilib Abobey'ni qayta ishga tushiradi. Papka git'ga ulanmagan bo'lsa yoki
ABOBEY_AUTO_UPDATE=0 bo'lsa, hech narsa qilmaydi.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UPDATE_EXIT_CODE = 10
UPDATE_EVERY = 60


def _git(*args: str, timeout: int = 60) -> str:
    r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or f"git {args[0]} xato")
    return r.stdout.strip()


def enabled() -> bool:
    return os.environ.get("ABOBEY_AUTO_UPDATE", "1") != "0" and (ROOT / ".git").exists()


def update_available() -> bool:
    """GitHub'da yangi commit bormi. Internet yoki git xatosida False (Abobey ishlashda davom etadi)."""
    if not enabled():
        return False
    try:
        _git("fetch", "--quiet", "origin")
        upstream = _git("rev-parse", "@{u}")
        head = _git("rev-parse", "HEAD")
        if upstream == head:
            return False
        # faqat oldinga yurish mumkin bo'lsa (mahalliy o'zgarish bo'lmasa)
        return _git("merge-base", "HEAD", upstream) == head
    except Exception:
        return False


UPDATE_WORDS = {"yangilan", "yangila", "yangilash", "update", "/update", "/yangilan"}


def is_update_command(text: str) -> bool:
    return text.strip().lower().rstrip("!.") in UPDATE_WORDS


def current_version() -> str:
    try:
        return _git("log", "-1", "--format=%h %s")
    except Exception:
        return "noma'lum"
