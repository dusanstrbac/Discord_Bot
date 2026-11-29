"""Izgled poruka (embed) i dugmići ispod poruke "Sada svira"."""
from __future__ import annotations

from typing import TYPE_CHECKING, Optional

import discord

from .sources import Track

if TYPE_CHECKING:
    from .player import GuildPlayer

COLOR = discord.Color.from_rgb(88, 101, 242)
LOOP_LABEL = {"off": "isključeno", "track": "🔂 pesma", "queue": "🔁 ceo red"}


def fmt_time(sec: Optional[float]) -> str:
    if not sec:
        return "?"
    sec = int(sec)
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def short(text: str, n: int = 60) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def track_link(t: Track, n: int = 60) -> str:
    title = discord.utils.escape_markdown(short(t.title, n)).replace("[", "(").replace("]", ")")
    if t.url and t.url.startswith("http") and not t.direct:
        return f"[{title}]({t.url})"
    return title


def progress_bar(elapsed: float, total: Optional[float], width: int = 18) -> str:
    if not total:
        return f"`{fmt_time(elapsed)}`"
    pos = min(width - 1, int(width * elapsed / total))
    bar = "▬" * pos + "🔘" + "▬" * (width - pos - 1)
    return f"`{fmt_time(elapsed)}` {bar} `{fmt_time(total)}`"


def now_playing_embed(player: "GuildPlayer", track: Track, show_progress: bool = False) -> discord.Embed:
    title = "⏸️ Pauzirano" if player.paused else "🎶 Sada svira"
    desc = f"**{track_link(track, 80)}**"
    if show_progress:
        desc += "\n\n" + progress_bar(player.elapsed, track.duration)
    e = discord.Embed(title=title, description=desc, color=COLOR)
    e.add_field(name="Trajanje", value=fmt_time(track.duration))
    e.add_field(name="Izvor", value=track.source)
    e.add_field(name="Pustio/la", value=f"<@{track.requester_id}>" if track.requester_id else (track.requester or "—"))
    e.set_footer(
        text=f"U redu: {len(player.upcoming())} • Ponavljanje: {LOOP_LABEL[player.loop_mode.value]}"
        f" • Jačina: {round(player.volume * 100)}%"
        + (" • ♾️ Autoplay" if player.autoplay else "")
        + (f" • 🎛️ {player.filter}" if player.filter != "off" else "")
    )
    if track.thumbnail:
        e.set_thumbnail(url=track.thumbnail)
    return e


class PlayerControls(discord.ui.View):
    def __init__(self, player: "GuildPlayer"):
        super().__init__(timeout=None)
        self.player = player

    async def interaction_check(self, itx: discord.Interaction) -> bool:
        vc = self.player.vc
        m = itx.user
        if not vc or not isinstance(m, discord.Member) or not m.voice or m.voice.channel != vc.channel:
            await itx.response.send_message("Moraš biti u istom voice kanalu kao bot.", ephemeral=True)
            return False
        return True

    @discord.ui.button(emoji="⏮️", style=discord.ButtonStyle.secondary)
    async def b_prev(self, itx: discord.Interaction, _: discord.ui.Button):
        await itx.response.send_message("⏮️ Prethodna pesma.", ephemeral=True)
        await self.player.back()

    @discord.ui.button(emoji="⏯️", style=discord.ButtonStyle.primary)
    async def b_pause(self, itx: discord.Interaction, _: discord.ui.Button):
        if self.player.paused:
            self.player.resume()
            await itx.response.send_message("▶️ Nastavljeno.", ephemeral=True)
        elif self.player.pause():
            await itx.response.send_message("⏸️ Pauzirano.", ephemeral=True)
        else:
            await itx.response.send_message("Trenutno ništa ne svira.", ephemeral=True)

    @discord.ui.button(emoji="⏭️", style=discord.ButtonStyle.secondary)
    async def b_next(self, itx: discord.Interaction, _: discord.ui.Button):
        await itx.response.send_message("⏭️ Sledeća pesma.", ephemeral=True)
        await self.player.skip()

    @discord.ui.button(emoji="🔀", style=discord.ButtonStyle.secondary)
    async def b_shuffle(self, itx: discord.Interaction, _: discord.ui.Button):
        n = self.player.shuffle()
        await itx.response.send_message(f"🔀 Izmešano {n} pesama u redu.", ephemeral=True)

    @discord.ui.button(emoji="⏹️", style=discord.ButtonStyle.danger)
    async def b_stop(self, itx: discord.Interaction, _: discord.ui.Button):
        await itx.response.send_message("⏹️ Zaustavljeno i red je obrisan.", ephemeral=True)
        self.player.stop()
