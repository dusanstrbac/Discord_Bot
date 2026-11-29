"""
Izvori muzike i pretraga.

Redosled pretrage za tekstualni upit (/play naziv pesme):
    1. YouTube            (glavni izvor)
    2. SoundCloud         (rezerva 1)
    3. Deezer             (rezerva 2: pronalazi tačan naziv "Izvođač - Pesma" pa ponovo
                           traži na YouTube/SoundCloud; ako ni tada nema, pušta 30s Deezer pregled)

Linkovi:
    - YouTube / SoundCloud (pesme i plejliste) -> direktno preko yt-dlp
    - Spotify (pesma / album / plejlista)       -> čita se javna Spotify stranica (bez naloga i API ključa),
                                                   a pesme se puštaju preko YouTube-a
    - Deezer  (pesma / album / plejlista)       -> besplatni javni Deezer API (bez naloga),
                                                   pesme se puštaju preko YouTube-a
"""
from __future__ import annotations

import asyncio
import html as htmllib
import json
import logging
import os
import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import parse_qs, urlparse

import aiohttp
import yt_dlp

log = logging.getLogger("muzika.izvori")

MAX_PLAYLIST = int(os.getenv("MAX_PLAYLIST", "100"))
YTDL_COOKIES = os.getenv("YTDL_COOKIES", "").strip()

URL_RE = re.compile(r"^https?://", re.I)
SPOTIFY_RE = re.compile(
    r"open\.spotify\.com/(?:intl-[a-zA-Z-]+/)?(?:embed/)?(track|album|playlist)/([A-Za-z0-9]+)"
)
DEEZER_RE = re.compile(r"deezer\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?(track|album|playlist)/(\d+)")
SHORT_LINK_HOSTS = ("spotify.link", "spotify.app.link", "link.deezer.com", "deezer.page.link")

DEEZER_API = "https://api.deezer.com"

YTDL_OPTS = {
    "format": "bestaudio/best",
    "quiet": True,
    "no_warnings": True,
    "noplaylist": True,
    "skip_download": True,
    "cachedir": False,
}
# NAPOMENA: ne forsiramo IPv4. YouTube link za stream je vezan za IP adresu koja ga je tražila;
# ako yt-dlp koristi IPv4 a FFmpeg IPv6 (ili obrnuto), YouTube vraća 403 i zvuka nema.
if os.getenv("YTDL_FORCE_IPV4", "").strip() == "1":
    YTDL_OPTS["source_address"] = "0.0.0.0"
if YTDL_COOKIES and os.path.isfile(YTDL_COOKIES):
    YTDL_OPTS["cookiefile"] = YTDL_COOKIES


class ResolveError(Exception):
    """Pesma/link ne može da se pronađe ili pusti."""


@dataclass
class Track:
    title: str
    url: Optional[str] = None          # link stranice (YouTube/SoundCloud) ili direktan audio link
    search: Optional[str] = None       # tekst za pretragu u trenutku puštanja (Spotify/Deezer pesme)
    duration: Optional[float] = None   # sekunde
    source: str = "YouTube"
    thumbnail: Optional[str] = None
    preview_url: Optional[str] = None  # Deezer 30s pregled (poslednja rezerva)
    direct: bool = False               # url je direktan audio fajl (bez yt-dlp)
    requester: str = ""
    requester_id: int = 0


# --------------------------------------------------------------------------- yt-dlp

def _source_name(key: Optional[str]) -> str:
    key = (key or "").lower()
    if "youtube" in key:
        return "YouTube"
    if "soundcloud" in key:
        return "SoundCloud"
    return key.capitalize() or "Web"


async def _ytdl(query: str, *, flat: bool = False, playlist: bool = False) -> Optional[dict]:
    opts = dict(YTDL_OPTS)
    if playlist:
        opts["noplaylist"] = False
    if flat:
        opts["extract_flat"] = "in_playlist"
        opts["playlistend"] = MAX_PLAYLIST

    def work():
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(query, download=False)

    try:
        return await asyncio.to_thread(work)
    except yt_dlp.utils.DownloadError as e:
        log.info("yt-dlp nije uspeo za %r: %s", query, e)
    except Exception:
        log.exception("Neočekivana greška u yt-dlp za %r", query)
    return None


def _thumb(entry: dict) -> Optional[str]:
    if entry.get("thumbnail"):
        return entry["thumbnail"]
    thumbs = entry.get("thumbnails") or []
    return thumbs[-1].get("url") if thumbs else None


def _entry_to_track(entry: dict, source: str) -> Track:
    url = entry.get("webpage_url") or entry.get("url")
    if url and not URL_RE.match(url) and "youtube" in (entry.get("ie_key") or "").lower():
        url = f"https://www.youtube.com/watch?v={url}"
    return Track(
        title=entry.get("title") or f"{source} pesma",
        url=url,
        duration=entry.get("duration"),
        source=source,
        thumbnail=_thumb(entry),
    )


async def _search(prefix: str, query: str, source: str) -> Optional[Track]:
    """prefix: 'ytsearch' ili 'scsearch'."""
    info = await _ytdl(f"{prefix}1:{query}", flat=(prefix == "ytsearch"))
    entries = [e for e in (info or {}).get("entries") or [] if e]
    if not entries:
        return None
    track = _entry_to_track(entries[0], source)
    return track if track.url else None


async def _search_any(query: str) -> Optional[Track]:
    return await _search("ytsearch", query, "YouTube") or await _search("scsearch", query, "SoundCloud")


# Lične YouTube liste (vezane za nalog) — ne mogu da se učitaju bez prijave
PERSONAL_LISTS = ("RDMM", "LL", "WL", "LM", "RDEM")


async def _youtube_list(url: str) -> Optional[tuple[list[Track], Optional[str]]]:
    """Link sa ?list= : učitava celu plejlistu/mix i kreće od pesme iz linka."""
    q = parse_qs(urlparse(url).query)
    lst = (q.get("list") or [""])[0]
    if not lst:
        return None
    vid = youtube_id(url)
    personal = lst.startswith(PERSONAL_LISTS)
    if personal and not YTDL_OPTS.get("cookiefile"):
        # Lična lista bez prijave: puštamo samo pesmu iz linka (bez zamene sličnim pesmama)
        if not vid:
            raise ResolveError("To je tvoja lična YouTube lista — bot može da je otvori samo uz cookies "
                               "tvog YouTube naloga (vidi procitaj_me.txt, deo o YouTube cookies).")
        tracks = await _generic_url(f"https://www.youtube.com/watch?v={vid}")
        return tracks, ("ℹ️ \"My Mix\" je lična lista tvog YouTube naloga — bez prijave puštam samo ovu pesmu. "
                        "Za ceo miks podesi YouTube cookies (procitaj_me.txt).")

    tracks: list[Track] = []
    attempts = [url]
    if lst.startswith("RD") and not personal:
        attempts.append(f"https://www.youtube.com/playlist?list={lst}")
    for attempt in attempts:
        info = await _ytdl(attempt, flat=True, playlist=True)
        entries = [e for e in (info or {}).get("entries") or [] if e]
        log.info("YouTube lista %s -> tip=%s, %d stavki", attempt, (info or {}).get("_type"), len(entries))
        tracks = [t for t in (_entry_to_track(e, "YouTube") for e in entries) if t.url]
        if len(tracks) > 1:
            break
    if len(tracks) <= 1:
        log.warning("YouTube lista nije učitana: %s", url)
        if personal:
            raise ResolveError("Ne mogu da učitam tvoj My Mix ni sa cookies — možda su istekli. "
                               "Izvezi ih ponovo (procitaj_me.txt).")
        return None
    note = None
    if vid:  # kreni od pesme na koju si kliknuo
        pos = next((k for k, t in enumerate(tracks) if youtube_id(t.url) == vid), None)
        if pos:
            tracks = tracks[pos:]
    return tracks[:MAX_PLAYLIST], note


async def _generic_url(url: str) -> list[Track]:
    info = await _ytdl(url, flat=True)
    if not info:
        raise ResolveError("Ne mogu da otvorim taj link (privatan, obrisan ili nepodržan).")
    source = _source_name(info.get("extractor_key") or info.get("ie_key"))
    if info.get("entries") is not None:  # plejlista
        tracks = []
        for e in list(info["entries"])[:MAX_PLAYLIST]:
            if not e:
                continue
            t = _entry_to_track(e, _source_name(e.get("ie_key")) if e.get("ie_key") else source)
            if t.url:
                tracks.append(t)
        if not tracks:
            raise ResolveError("Plejlista je prazna ili nedostupna.")
        return tracks
    return [_entry_to_track(info, source)]


# --------------------------------------------------------------------------- HTTP pomoćne

async def _get_json(session: aiohttp.ClientSession, url: str, **params) -> Optional[dict]:
    try:
        async with session.get(url, params=params or None, timeout=aiohttp.ClientTimeout(total=15)) as r:
            if r.status != 200:
                return None
            return await r.json(content_type=None)
    except (aiohttp.ClientError, asyncio.TimeoutError, json.JSONDecodeError) as e:
        log.info("HTTP greška %s: %s", url, e)
        return None


async def _get_text(session: aiohttp.ClientSession, url: str) -> Optional[str]:
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=15)) as r:
            if r.status != 200:
                return None
            return await r.text()
    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
        log.info("HTTP greška %s: %s", url, e)
        return None


async def _follow_redirect(session: aiohttp.ClientSession, url: str) -> str:
    try:
        async with session.get(url, allow_redirects=True, timeout=aiohttp.ClientTimeout(total=15)) as r:
            return str(r.url)
    except (aiohttp.ClientError, asyncio.TimeoutError):
        return url


# --------------------------------------------------------------------------- Deezer (besplatno, bez naloga)

def _deezer_track(d: dict) -> Track:
    artist = (d.get("artist") or {}).get("name", "")
    title = d.get("title") or d.get("title_short") or ""
    name = f"{artist} - {title}" if artist else title
    return Track(
        title=name,
        search=name,
        duration=d.get("duration"),
        source="Deezer → YouTube",
        thumbnail=(d.get("album") or {}).get("cover_medium"),
        preview_url=d.get("preview") or None,
    )


async def _deezer_paginate(session: aiohttp.ClientSession, url: str) -> list[dict]:
    out: list[dict] = []
    while url and len(out) < MAX_PLAYLIST:
        d = await _get_json(session, url)
        if not d or "error" in d:
            break
        out.extend(d.get("data") or [])
        url = d.get("next")
    return out[:MAX_PLAYLIST]


async def _deezer_url(url: str, session: aiohttp.ClientSession) -> list[Track]:
    m = DEEZER_RE.search(url)
    if not m:
        raise ResolveError("Nepoznat Deezer link (podržani su: pesma, album, plejlista).")
    kind, did = m.groups()
    if kind == "track":
        d = await _get_json(session, f"{DEEZER_API}/track/{did}")
        if not d or "error" in d:
            raise ResolveError("Deezer pesma nije pronađena.")
        return [_deezer_track(d)]

    cover = None
    if kind == "album":
        album = await _get_json(session, f"{DEEZER_API}/album/{did}")
        cover = (album or {}).get("cover_medium")
    items = await _deezer_paginate(session, f"{DEEZER_API}/{kind}/{did}/tracks?limit=100")
    tracks = [_deezer_track(i) for i in items if i.get("title")]
    for t in tracks:
        t.thumbnail = t.thumbnail or cover
    if not tracks:
        raise ResolveError("Deezer album/plejlista je prazna ili privatna.")
    return tracks


async def _deezer_search(session: aiohttp.ClientSession, query: str) -> Optional[dict]:
    d = await _get_json(session, f"{DEEZER_API}/search", q=query, limit="1")
    data = (d or {}).get("data") or []
    return data[0] if data else None


# --------------------------------------------------------------------------- Spotify (bez API-ja)
# Od februara 2026. Spotify Web API (Development Mode) zahteva Premium nalog, pa ga ne koristimo.
# Umesto toga čitamo javnu "embed" stranicu linka (isto što vidi svaki posetilac sajta).

def _find_key(obj, key):
    if isinstance(obj, dict):
        if key in obj:
            return obj
        for v in obj.values():
            r = _find_key(v, key)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _find_key(v, key)
            if r is not None:
                return r
    return None


def _spotify_entity(page: Optional[str]) -> Optional[dict]:
    if not page:
        return None
    m = re.search(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(1))
    except json.JSONDecodeError:
        return None
    try:
        return data["props"]["pageProps"]["state"]["data"]["entity"]
    except (KeyError, TypeError):
        return _find_key(data, "trackList") or _find_key(data, "artists")


def _clean(s: str) -> str:
    return (s or "").replace(" ", " ").strip()


def _ms(v) -> Optional[float]:
    return v / 1000 if isinstance(v, (int, float)) and v > 0 else None


def _spotify_cover(entity: dict) -> Optional[str]:
    try:
        return entity["coverArt"]["sources"][0]["url"]
    except (KeyError, IndexError, TypeError):
        try:
            return entity["visualIdentity"]["image"][0]["url"]
        except (KeyError, IndexError, TypeError):
            return None


def _spotify_make(title: str, artist: str, duration, cover) -> Track:
    name = f"{artist} - {title}" if artist else title
    return Track(title=name, search=name, duration=duration, source="Spotify → YouTube", thumbnail=cover)


async def _spotify_og(session: aiohttp.ClientSession, sid: str) -> Optional[Track]:
    page = await _get_text(session, f"https://open.spotify.com/track/{sid}")
    if not page:
        return None

    def meta(prop):
        m = re.search(rf'<meta[^>]+property="{prop}"[^>]+content="([^"]*)"', page)
        return htmllib.unescape(m.group(1)) if m else ""

    title = meta("og:title")
    desc = meta("og:description")  # format: "Izvođač · Album · Song · 2020"
    artist = desc.split(" · ")[0] if " · " in desc else ""
    if not title:
        return None
    return _spotify_make(_clean(title), _clean(artist), None, meta("og:image") or None)


async def _spotify(url: str, session: aiohttp.ClientSession) -> list[Track]:
    m = SPOTIFY_RE.search(url)
    if not m:
        raise ResolveError("Nepoznat Spotify link (podržani su: pesma, album, plejlista).")
    kind, sid = m.groups()

    entity = _spotify_entity(await _get_text(session, f"https://open.spotify.com/embed/{kind}/{sid}"))
    tracks: list[Track] = []
    if entity:
        cover = _spotify_cover(entity)
        if kind == "track":
            title = _clean(entity.get("name") or entity.get("title") or "")
            artists = ", ".join(_clean(a.get("name", "")) for a in entity.get("artists") or [] if a.get("name"))
            artists = artists or _clean(entity.get("subtitle", ""))
            if title:
                tracks.append(_spotify_make(title, artists, _ms(entity.get("duration")), cover))
        else:
            for it in entity.get("trackList") or []:
                title = _clean(it.get("title", ""))
                if title:
                    tracks.append(_spotify_make(title, _clean(it.get("subtitle", "")), _ms(it.get("duration")), cover))

    if not tracks and kind == "track":
        t = await _spotify_og(session, sid)
        if t:
            tracks.append(t)
    if not tracks:
        raise ResolveError("Ne mogu da pročitam taj Spotify link (možda je plejlista privatna).")
    return tracks[:MAX_PLAYLIST]


# --------------------------------------------------------------------------- autoplay

YT_ID_RE = re.compile(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|embed/)|youtu\.be/)([A-Za-z0-9_-]{11})")


def youtube_id(url: Optional[str]) -> Optional[str]:
    m = YT_ID_RE.search(url or "")
    return m.group(1) if m else None


async def related(seed: Track, exclude: set[str]) -> Optional[Track]:
    """Sledeća slična pesma iz YouTube "Mix"-a poslednje pesme (za /autoplay)."""
    vid = youtube_id(seed.url)
    if not vid:
        found = await _search("ytsearch", seed.search or seed.title, "YouTube")
        vid = youtube_id(found.url if found else None)
        if not vid:
            return None
        exclude = exclude | {vid}
    info = await _ytdl(f"https://www.youtube.com/watch?v={vid}&list=RD{vid}", flat=True, playlist=True)
    for e in (info or {}).get("entries") or []:
        if not e:
            continue
        t = _entry_to_track(e, "Autoplay · YouTube")
        eid = youtube_id(t.url)
        if not eid or eid in exclude or eid == vid:
            continue
        if t.duration and t.duration > 15 * 60:  # preskoči duge mikseve
            continue
        return t
    return None


# --------------------------------------------------------------------------- javni API modula

def _use_preview(track: Track) -> tuple[str, dict]:
    track.url = track.preview_url
    track.direct = True
    track.source = "Deezer (30s pregled)"
    return track.url, {}


async def _search_text(query: str, session: aiohttp.ClientSession) -> tuple[list[Track], Optional[str]]:
    t = await _search("ytsearch", query, "YouTube")
    if t:
        return [t], None

    t = await _search("scsearch", query, "SoundCloud")
    if t:
        return [t], "ℹ️ Nije pronađeno na YouTube-u — puštam sa SoundCloud-a."

    d = await _deezer_search(session, query)
    if d:
        dt = _deezer_track(d)
        if dt.search and dt.search.lower() != query.lower():
            t = await _search_any(dt.search)
            if t:
                t.source += " (preko Deezer-a)"
                return [t], f"ℹ️ Pronađeno preko Deezer-a kao **{dt.title}**."
        if dt.preview_url:
            _use_preview(dt)
            return [dt], "ℹ️ Pesma postoji samo kao 30-sekundni Deezer pregled."

    raise ResolveError(f"Ništa nije pronađeno za: **{query}**")


async def resolve(query: str, session: aiohttp.ClientSession) -> tuple[list[Track], Optional[str]]:
    """Pretvara upit (tekst ili link) u listu pesama. Vraća (pesme, napomena_za_korisnika)."""
    query = query.strip().strip("<>")
    if not query:
        raise ResolveError("Upiši naziv pesme ili link.")

    if URL_RE.match(query):
        if any(h in query for h in SHORT_LINK_HOSTS):
            query = await _follow_redirect(session, query)
        if "spotify.com" in query:
            return await _spotify(query, session), "🔁 Spotify ne dozvoljava direktan stream — pesme se puštaju preko YouTube-a."
        if "deezer.com" in query:
            return await _deezer_url(query, session), "🔁 Deezer pesme se puštaju preko YouTube-a."
        if ("youtube.com" in query or "youtu.be" in query) and "list=" in query:
            res = await _youtube_list(query)
            if res:
                return res
        return await _generic_url(query), None

    return await _search_text(query, session)


async def prepare(track: Track) -> tuple[str, bool]:
    """
    Neposredno pre puštanja vraća (url, direktan).
      direktan=True  -> url je običan audio fajl (Deezer pregled), FFmpeg ga otvara sam
      direktan=False -> url je stranica (YouTube/SoundCloud); zvuk preuzima yt-dlp i šalje ga FFmpeg-u.
    (FFmpeg ne sme sam da otvara YouTube stream linkove — YouTube ih odbija sa 403.)
    """
    if track.direct and track.url:
        return track.url, True

    if not track.url and track.search:
        found = await _search_any(track.search)
        if found:
            track.url = found.url
            track.duration = track.duration or found.duration
            track.thumbnail = track.thumbnail or found.thumbnail
        elif track.preview_url:
            _use_preview(track)
            return track.url, True
        else:
            raise ResolveError(f"Nije pronađeno: {track.search}")

    if not track.url:
        raise ResolveError(f"Ne mogu da učitam: {track.title}")
    return track.url, False
