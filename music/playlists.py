"""Sačuvane plejliste korisnika (/playlist save / load / list / delete) — čuvaju se u data/playlists.json."""
from __future__ import annotations

import asyncio
import json
import os
from dataclasses import asdict, fields
from typing import Optional

from .sources import Track

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
FILE = os.path.join(DATA_DIR, "playlists.json")
MAX_PER_USER = 25
MAX_TRACKS = 500
_SAVED_FIELDS = ("title", "url", "search", "duration", "source", "thumbnail", "preview_url", "direct")
_lock = asyncio.Lock()


def _load() -> dict:
    try:
        with open(FILE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save(data: dict) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, FILE)  # atomski upis — fajl se ne kvari ni ako se računar ugasi usred upisa


def _key(name: str) -> str:
    return name.strip().lower()


async def names(user_id: int) -> list[str]:
    async with _lock:
        return [p["name"] for p in _load().get(str(user_id), {}).values()]


async def save(user_id: int, name: str, tracks: list[Track]) -> tuple[bool, str]:
    name = name.strip()[:50]
    if not name:
        return False, "Ime plejliste ne sme biti prazno."
    async with _lock:
        data = _load()
        user = data.setdefault(str(user_id), {})
        if _key(name) not in user and len(user) >= MAX_PER_USER:
            return False, f"Možeš imati najviše {MAX_PER_USER} plejlisti. Obriši neku sa `/playlist delete`."
        existed = _key(name) in user
        user[_key(name)] = {
            "name": name,
            "tracks": [{k: v for k, v in asdict(t).items() if k in _SAVED_FIELDS} for t in tracks[:MAX_TRACKS]],
        }
        _save(data)
    return True, "zamenjena" if existed else "sačuvana"


async def load(user_id: int, name: str) -> Optional[tuple[str, list[Track]]]:
    async with _lock:
        p = _load().get(str(user_id), {}).get(_key(name))
    if not p:
        return None
    allowed = {f.name for f in fields(Track)}
    return p["name"], [Track(**{k: v for k, v in t.items() if k in allowed}) for t in p["tracks"]]


async def delete(user_id: int, name: str) -> Optional[str]:
    async with _lock:
        data = _load()
        p = data.get(str(user_id), {}).pop(_key(name), None)
        if p:
            _save(data)
    return p["name"] if p else None


async def summary(user_id: int) -> list[tuple[str, int, float]]:
    async with _lock:
        user = _load().get(str(user_id), {})
    return [(p["name"], len(p["tracks"]), sum(t.get("duration") or 0 for t in p["tracks"])) for p in user.values()]
