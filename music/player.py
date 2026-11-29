"""Plejer za jedan server: red pesama, istorija (za /previous), ponavljanje, jačina, automatski izlazak."""
from __future__ import annotations

import asyncio
import logging
import os
import random
import subprocess
import sys
import threading
import time
from enum import Enum
from typing import Optional

import discord

from . import sources
from .sources import Track

log = logging.getLogger("muzika.plejer")

FFMPEG_PATH = os.getenv("FFMPEG_PATH", "").strip() or "ffmpeg"
FFMPEG_BEFORE_DIRECT = "-hide_banner -loglevel error -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5 -nostdin"
FFMPEG_BEFORE_PIPE = "-hide_banner -loglevel error"


class _ErrorPipe:
    """Pipe u koji FFmpeg/yt-dlp pišu greške; svaka linija ide u log (logs/bot.log) sa vremenom."""

    def __init__(self, name: str):
        self._log = logging.getLogger(f"muzika.{name}")
        r, w = os.pipe()
        self.file = os.fdopen(w, "wb", buffering=0)  # ima fileno(), pa ga discord.py predaje procesu direktno
        threading.Thread(target=self._reader, args=(r,), daemon=True, name=f"{name}-stderr").start()

    def _reader(self, r: int) -> None:
        with os.fdopen(r, "rb") as f:
            for raw in f:
                line = raw.decode("utf-8", "replace").strip()
                if line:
                    self._log.warning(line)


_pipes: dict[str, _ErrorPipe] = {}


def _errors_to(name: str):
    if name not in _pipes:
        _pipes[name] = _ErrorPipe(name)
    return _pipes[name].file


def _ytdlp_cmd(url: str) -> list[str]:
    cmd = [sys.executable, "-m", "yt_dlp", "--quiet", "--no-warnings", "--no-progress", "--no-playlist", "--no-part",
           "-f", "bestaudio/best", "-o", "-"]
    if sources.YTDL_OPTS.get("cookiefile"):
        cmd += ["--cookies", sources.YTDL_OPTS["cookiefile"]]
    if sources.YTDL_OPTS.get("source_address"):
        cmd += ["--force-ipv4"]
    return cmd + ["--", url]


class YTDLPipeAudio(discord.FFmpegPCMAudio):
    """yt-dlp preuzima zvuk (kao što YouTube očekuje) i kroz pipe ga šalje FFmpeg-u."""

    def __init__(self, url: str, **kwargs):
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._ytdlp = subprocess.Popen(_ytdlp_cmd(url), stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                       stderr=_errors_to("yt-dlp"), creationflags=flags)
        super().__init__(self._ytdlp.stdout, pipe=True, **kwargs)
        self._buffered: Optional[bytes] = None

    def prime(self) -> bool:
        """Sačeka prvi komad zvuka PRE puštanja (inače bi Discord dobio nalet zaostalih paketa odjednom)."""
        self._buffered = super().read()
        return bool(self._buffered)

    def read(self) -> bytes:
        if self._buffered is not None:
            data, self._buffered = self._buffered, None
        else:
            data = super().read()
        return data

    def cleanup(self) -> None:
        try:
            if self._ytdlp.poll() is None:
                self._ytdlp.kill()
        except Exception:
            pass
        super().cleanup()


IDLE_TIMEOUT = int(os.getenv("IDLE_TIMEOUT", "300"))
MESSAGE_TTL = int(os.getenv("MESSAGE_TTL", "300"))  # poruke bota se brišu posle ovoliko sekundi (0 = nikad)

# Audio efekti za /filter: (FFmpeg filter, faktor brzine — za tačan prikaz vremena)
FILTERS: dict[str, tuple[str, float]] = {
    "off": ("", 1.0),
    "bassboost": ("bass=g=10,dynaudnorm=f=200", 1.0),
    "nightcore": ("aresample=48000,asetrate=48000*1.25,aresample=48000", 1.25),
    "vaporwave": ("aresample=48000,asetrate=48000*0.8,aresample=48000", 0.8),
    "8d": ("apulsator=hz=0.08", 1.0),
    "karaoke": ("pan=stereo|c0=c0-c1|c1=c1-c0", 1.0),
    "brzo": ("atempo=1.25", 1.25),
    "sporo": ("atempo=0.8", 0.8),
}
MAX_QUEUE = int(os.getenv("MAX_QUEUE", "500"))
DEFAULT_VOLUME = max(0, min(150, int(os.getenv("DEFAULT_VOLUME", "60"))))


class LoopMode(str, Enum):
    OFF = "off"
    TRACK = "track"
    QUEUE = "queue"


class GuildPlayer:
    """
    Sve pesme sesije čuvaju se u self.tracks, a self.index pokazuje na trenutnu.
    Sve pre indeksa = već puštene (istorija za /previous), sve posle = red čekanja.
    """

    def __init__(self, bot: discord.Client, guild: discord.Guild):
        self.bot = bot
        self.guild = guild
        self.tracks: list[Track] = []
        self.index = -1
        self.active = False            # nešto svira, pauzirano je ili se upravo učitava
        self.loop_mode = LoopMode.OFF
        self.volume = DEFAULT_VOLUME / 100
        self.text_channel: Optional[discord.abc.Messageable] = None
        self.np_message: Optional[discord.Message] = None
        self.autoplay = False
        self.filter = "off"

        self._jump: Optional[int] = None
        self._gen = 0                  # menja se pri /stop da bi se poništili zaostali callback-ovi
        self._lock = asyncio.Lock()
        self._idle_task: Optional[asyncio.Task] = None
        self._bg: set[asyncio.Task] = set()
        self._started = 0.0
        self._paused_at: Optional[float] = None
        self._paused_total = 0.0
        self._offset = 0.0             # odakle je pesma krenula (posle /seek ili /filter)
        self._rate = 1.0               # brzina (nightcore/vaporwave menjaju tempo)
        self._seek: Optional[tuple[Track, float]] = None

    # ------------------------------------------------------------------ stanje

    @property
    def vc(self) -> Optional[discord.VoiceClient]:
        return self.guild.voice_client  # type: ignore[return-value]

    @property
    def current(self) -> Optional[Track]:
        if self.active and 0 <= self.index < len(self.tracks):
            return self.tracks[self.index]
        return None

    @property
    def paused(self) -> bool:
        vc = self.vc
        return bool(vc and vc.is_paused())

    @property
    def elapsed(self) -> float:
        if not self.current:
            return 0.0
        end = self._paused_at or time.monotonic()
        return self._offset + max(0.0, end - self._started - self._paused_total) * self._rate

    def upcoming(self) -> list[Track]:
        return self.tracks[self.index + 1:]

    # ------------------------------------------------------------------ dodavanje / puštanje

    async def add(self, tracks: list[Track]) -> None:
        start = len(self.tracks)
        self.tracks.extend(tracks)
        if not self.active:
            await self.play_at(start)

    def _make_source(self, url: str, direct: bool, seek: float = 0.0) -> discord.AudioSource:
        ff_err = _errors_to("ffmpeg")
        chain = []
        if seek and not direct:
            # kroz pipe ne može da se premota, pa FFmpeg odbaci početak pesme
            chain.append(f"atrim=start={seek:.2f},asetpts=PTS-STARTPTS")
        if FILTERS[self.filter][0]:
            chain.append(FILTERS[self.filter][0])
        options = "-vn" + (f" -af {','.join(chain)}" if chain else "")
        if direct:
            before = FFMPEG_BEFORE_DIRECT + (f" -ss {seek:.2f}" if seek else "")
            audio = discord.FFmpegPCMAudio(url, executable=FFMPEG_PATH, before_options=before,
                                           options=options, stderr=ff_err)
        else:
            audio = YTDLPipeAudio(url, executable=FFMPEG_PATH, before_options=FFMPEG_BEFORE_PIPE,
                                  options=options, stderr=ff_err)
        return discord.PCMVolumeTransformer(audio, volume=self.volume)

    async def play_at(self, i: int) -> None:
        self.active = True
        self._cancel_idle()
        async with self._lock:
            gen = self._gen
            autoplay_tries = 0
            while True:
                result = await self._play_loop(i, gen)
                if result != "end":
                    return
                # Red je došao do kraja – autoplay dodaje sličnu pesmu
                if (self.autoplay and self.tracks and gen == self._gen and autoplay_tries < 3
                        and self.vc and self.vc.is_connected()):
                    autoplay_tries += 1
                    rel = await sources.related(self.tracks[-1], self._recent_ids())
                    if rel and gen == self._gen:
                        rel.requester = "Autoplay"
                        self.tracks.append(rel)
                        i = len(self.tracks) - 1
                        continue
                break
        await self._finish()

    def _recent_ids(self) -> set[str]:
        return {vid for t in self.tracks[-100:] if (vid := sources.youtube_id(t.url))}

    async def _play_loop(self, i: int, gen: int) -> str:
        """Vraća 'played' (pesma krenula), 'abort' (prekid) ili 'end' (nema više pesama)."""
        while 0 <= i < len(self.tracks):
            vc = self.vc
            if vc is None or not vc.is_connected():
                self.active = False
                return "abort"
            if vc.is_playing() or vc.is_paused():
                # Već nešto svira – prelaz prepuštamo "after" callback-u.
                self._jump = i
                vc.stop()
                return "abort"

            track = self.tracks[i]
            seek = 0.0
            if self._seek and self._seek[0] is track:
                seek = self._seek[1]
            self._seek = None
            try:
                url, direct = await sources.prepare(track)
                source = self._make_source(url, direct, seek)
                if isinstance(source.original, YTDLPipeAudio):
                    try:
                        ok = await asyncio.wait_for(asyncio.to_thread(source.original.prime), timeout=40)
                    except asyncio.TimeoutError:
                        ok = False
                    if not ok:
                        source.cleanup()
                        raise sources.ResolveError("yt-dlp nije poslao zvuk (pogledaj logs/bot.log)")
            except Exception as e:
                log.warning("Ne mogu da pustim %r: %s", track.title, e)
                await self._say(f"⚠️ Ne mogu da pustim **{discord.utils.escape_markdown(track.title)}** — preskačem.")
                i += 1
                continue

            if gen != self._gen:  # u međuvremenu je bio /stop ili /leave
                source.cleanup()
                return "abort"
            idx = next((k for k, t in enumerate(self.tracks) if t is track), None)
            vc = self.vc
            if idx is None or vc is None or not vc.is_connected():
                source.cleanup()
                if idx is None:
                    continue  # pesma je uklonjena dok se učitavala; i sada pokazuje na sledeću
                self.active = False
                return "abort"

            self.index = idx
            self._started = time.monotonic()
            self._paused_at = None
            self._paused_total = 0.0
            self._offset = seek
            self._rate = FILTERS[self.filter][1]
            vc.play(source, after=lambda err, g=gen: self._after(g, err))
            log.info("Puštam %r (%s) u kanalu %s | povezan=%s, svira=%s", track.title, track.source,
                     vc.channel, vc.is_connected(), vc.is_playing())
            if not seek:
                await self._announce(track)
            return "played"
        return "end"

    def _after(self, gen: int, error: Optional[Exception]) -> None:
        if error:
            log.warning("Greška tokom puštanja: %s", error)
        if self.bot.loop.is_closed():
            return
        asyncio.run_coroutine_threadsafe(self._advance(gen), self.bot.loop)

    async def _advance(self, gen: int) -> None:
        if gen != self._gen:
            return
        played = time.monotonic() - self._started
        cur = self.current
        if self._jump is None and cur and (cur.duration or 0) > 15 and played < 5 and not self._offset:
            log.warning("Pesma %r se prekinula posle %.1fs — FFmpeg verovatno nije mogao da otvori stream "
                        "(pogledaj greške iznad u logu).", cur.title, played)
            await self._say("⚠️ Zvuk se prekinuo odmah po pokretanju. Detalji su u `logs/bot.log` na računaru bota.")
        if self._jump is not None:
            nxt, self._jump = self._jump, None
        elif self.loop_mode is LoopMode.TRACK:
            nxt = self.index
        else:
            nxt = self.index + 1
            if nxt >= len(self.tracks) and self.loop_mode is LoopMode.QUEUE and self.tracks:
                nxt = 0
        await self.play_at(nxt)

    async def _finish(self) -> None:
        self.active = False
        await self._clear_np_view()
        if self.tracks:
            await self._say("✅ Red je završen. Dodaj još pesama sa `/play`.")
        self._schedule_idle()

    # ------------------------------------------------------------------ kontrole

    async def skip_to(self, i: int) -> None:
        vc = self.vc
        if vc and (vc.is_playing() or vc.is_paused()):
            self._jump = i
            vc.stop()
        else:
            await self.play_at(i)

    async def skip(self) -> None:
        nxt = self.index + 1
        if nxt >= len(self.tracks) and self.loop_mode is LoopMode.QUEUE and self.tracks:
            nxt = 0
        await self.skip_to(nxt)

    async def back(self) -> bool:
        if not self.tracks:
            return False
        if self.active:
            if self.index > 0:
                target = self.index - 1
            elif self.loop_mode is LoopMode.QUEUE:
                target = len(self.tracks) - 1
            else:
                target = 0  # prva pesma – kreće ispočetka
        else:
            target = min(max(self.index, 0), len(self.tracks) - 1)
        await self.skip_to(target)
        return True

    async def seek(self, seconds: float) -> bool:
        track = self.current
        if not track:
            return False
        if track.duration:
            seconds = min(seconds, max(0.0, track.duration - 1))
        self._seek = (track, max(0.0, seconds))
        await self.skip_to(self.index)
        return True

    async def set_filter(self, name: str) -> None:
        pos = self.elapsed
        self.filter = name
        if self.current:
            await self.seek(pos)  # ponovo pokreni trenutnu pesmu sa novim efektom, od istog mesta

    def pause(self) -> bool:
        vc = self.vc
        if vc and vc.is_playing():
            vc.pause()
            self._paused_at = time.monotonic()
            return True
        return False

    def resume(self) -> bool:
        vc = self.vc
        if vc and vc.is_paused():
            vc.resume()
            if self._paused_at:
                self._paused_total += time.monotonic() - self._paused_at
            self._paused_at = None
            return True
        return False

    def stop(self) -> None:
        self._gen += 1
        self._jump = None
        self.tracks.clear()
        self.index = -1
        self.active = False
        vc = self.vc
        if vc and (vc.is_playing() or vc.is_paused()):
            vc.stop()
        self._spawn(self._clear_np_view())
        self._schedule_idle()

    def set_volume(self, percent: int) -> None:
        self.volume = percent / 100
        vc = self.vc
        if vc and isinstance(vc.source, discord.PCMVolumeTransformer):
            vc.source.volume = self.volume

    def shuffle(self) -> int:
        up = self.upcoming()
        random.shuffle(up)
        self.tracks[self.index + 1:] = up
        return len(up)

    def remove(self, position: int) -> Track:
        """position = redni broj u /queue (1 = sledeća pesma)."""
        return self.tracks.pop(self.index + position)

    def clear_upcoming(self) -> int:
        n = len(self.upcoming())
        del self.tracks[self.index + 1:]
        return n

    def cleanup(self) -> None:
        """Poziva se kada bot izađe iz voice kanala."""
        self._gen += 1
        self._jump = None
        self.tracks.clear()
        self.index = -1
        self.active = False
        self._cancel_idle()
        self._spawn(self._clear_np_view())

    # ------------------------------------------------------------------ poruke

    async def _say(self, content: Optional[str] = None, *, keep: bool = False, **kwargs) -> Optional[discord.Message]:
        ch = self.text_channel
        if ch is None:
            return None
        if MESSAGE_TTL > 0 and not keep:
            kwargs["delete_after"] = MESSAGE_TTL
        try:
            return await ch.send(content, **kwargs)
        except discord.HTTPException as e:
            log.info("Ne mogu da pošaljem poruku: %s", e)
            return None

    async def _announce(self, track: Track) -> None:
        from .ui import PlayerControls, now_playing_embed
        await self._clear_np_view()
        # "Sada svira" ostaje dok pesma traje, a briše se kad krene sledeća
        self.np_message = await self._say(embed=now_playing_embed(self, track), view=PlayerControls(self), keep=True)

    async def _clear_np_view(self) -> None:
        msg, self.np_message = self.np_message, None
        if msg:
            try:
                if MESSAGE_TTL > 0:
                    await msg.delete()
                else:
                    await msg.edit(view=None)
            except discord.HTTPException:
                pass

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)

    # ------------------------------------------------------------------ neaktivnost

    def _schedule_idle(self) -> None:
        self._cancel_idle()
        self._idle_task = asyncio.create_task(self._idle_leave())

    def _cancel_idle(self) -> None:
        if self._idle_task and not self._idle_task.done():
            self._idle_task.cancel()
        self._idle_task = None

    async def _idle_leave(self) -> None:
        try:
            await asyncio.sleep(IDLE_TIMEOUT)
        except asyncio.CancelledError:
            return
        if self.active:
            return
        vc = self.vc
        if vc and vc.is_connected():
            self._idle_task = None
            await self._say("👋 Napuštam voice kanal zbog neaktivnosti.")
            await vc.disconnect(force=False)
