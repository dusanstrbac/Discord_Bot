"""Sve slash (/) komande muzičkog bota."""
from __future__ import annotations

import asyncio
import logging
import math
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from music import playlists, sources
from music.player import FILTERS, MAX_QUEUE, MESSAGE_TTL, GuildPlayer, LoopMode
from music.ui import COLOR, LOOP_LABEL, fmt_time, now_playing_embed, track_link

log = logging.getLogger("muzika.komande")
PAGE = 10
ALONE_TIMEOUT = 60
FILTER_LABEL = {
    "off": "bez efekta", "bassboost": "Bass boost", "nightcore": "Nightcore", "vaporwave": "Vaporwave",
    "8d": "8D zvuk", "karaoke": "Karaoke (bez vokala)", "brzo": "Brže ×1.25", "sporo": "Sporije ×0.8",
}


def parse_time(text: str) -> Optional[float]:
    """'90' -> 90, '1:30' -> 90, '1:02:03' -> 3723"""
    try:
        parts = [float(p) for p in text.strip().split(":")]
    except ValueError:
        return None
    if not parts or len(parts) > 3 or any(p < 0 for p in parts):
        return None
    sec = 0.0
    for p in parts:
        sec = sec * 60 + p
    return sec


class Music(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.players: dict[int, GuildPlayer] = {}
        self._bg: set[asyncio.Task] = set()

    # ------------------------------------------------------------------ pomoćne

    def get_player(self, guild: discord.Guild) -> GuildPlayer:
        p = self.players.get(guild.id)
        if p is None:
            p = self.players[guild.id] = GuildPlayer(self.bot, guild)
        return p

    @staticmethod
    async def send(itx: discord.Interaction, content: Optional[str] = None, *, ephemeral: bool = False, **kw):
        """Odgovor na komandu. Javne poruke se same brišu posle MESSAGE_TTL sekundi."""
        if content is not None:
            kw["content"] = content
        if itx.response.is_done():
            msg = await itx.followup.send(ephemeral=ephemeral, wait=True, **kw)
        else:
            await itx.response.send_message(ephemeral=ephemeral, **kw)
            msg = None if ephemeral or MESSAGE_TTL <= 0 else await itx.original_response()
        if msg is not None and not ephemeral and MESSAGE_TTL > 0:
            # brišemo preko kanala (ne preko interakcije), jer interakcija ističe posle 15 min
            partial = getattr(itx.channel, "get_partial_message", None)
            target = partial(msg.id) if partial else msg
            await target.delete(delay=MESSAGE_TTL)

    async def _join(self, itx: discord.Interaction) -> Optional[discord.VoiceClient]:
        m = itx.user
        if not isinstance(m, discord.Member) or not m.voice or not m.voice.channel:
            await self.send(itx, "🎧 Prvo uđi u neki voice kanal, pa pozovi `/play`.", ephemeral=True)
            return None
        channel = m.voice.channel
        vc: Optional[discord.VoiceClient] = itx.guild.voice_client  # type: ignore[assignment]

        if vc is None:
            perms = channel.permissions_for(itx.guild.me)
            if not perms.connect or not perms.speak:
                await self.send(itx, f"❌ Nemam dozvolu da uđem/pričam u {channel.mention}.", ephemeral=True)
                return None
            try:
                vc = await channel.connect(self_deaf=True, timeout=20)
            except Exception as e:
                log.exception("Povezivanje na voice nije uspelo")
                await self.send(itx, f"❌ Ne mogu da se povežem na voice kanal: `{e}`", ephemeral=True)
                return None
        elif vc.channel != channel:
            player = self.get_player(itx.guild)
            humans = [x for x in vc.channel.members if not x.bot]
            if player.active and humans:
                await self.send(itx, f"❌ Već puštam muziku u {vc.channel.mention}. Pridruži se tamo.", ephemeral=True)
                return None
            await vc.move_to(channel)
        return vc

    async def _control(self, itx: discord.Interaction, need_active: bool = True) -> Optional[GuildPlayer]:
        vc = itx.guild.voice_client
        player = self.players.get(itx.guild.id)
        if not vc or not player:
            await self.send(itx, "Bot trenutno nije u voice kanalu.", ephemeral=True)
            return None
        m = itx.user
        if not isinstance(m, discord.Member) or not m.voice or m.voice.channel != vc.channel:
            await self.send(itx, "Moraš biti u istom voice kanalu kao bot.", ephemeral=True)
            return None
        if need_active and not player.active:
            await self.send(itx, "Trenutno ništa ne svira.", ephemeral=True)
            return None
        return player

    def _spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self._bg.add(t)
        t.add_done_callback(self._bg.discard)

    # ------------------------------------------------------------------ /play

    @app_commands.command(name="play", description="Pusti pesmu — naziv ili link (YouTube, SoundCloud, Spotify, Deezer)")
    @app_commands.describe(pesma="Naziv pesme (npr. 'Bajaga Plavi safir') ili link pesme/plejliste")
    @app_commands.guild_only()
    async def play(self, itx: discord.Interaction, pesma: str):
        await itx.response.defer(thinking=True)
        vc = await self._join(itx)
        if not vc:
            return
        player = self.get_player(itx.guild)
        player.text_channel = itx.channel

        room = MAX_QUEUE - len(player.upcoming())
        if room <= 0:
            return await self.send(itx, f"❌ Red je pun (maksimum {MAX_QUEUE} pesama).")

        try:
            tracks, note = await sources.resolve(pesma, self.bot.http_session)
        except sources.ResolveError as e:
            return await self.send(itx, f"❌ {e}")

        cut = len(tracks) > room
        tracks = tracks[:room]
        for t in tracks:
            t.requester = itx.user.display_name
            t.requester_id = itx.user.id

        will_play_now = not player.active
        if len(tracks) == 1:
            t = tracks[0]
            if will_play_now:
                e = discord.Embed(description=f"▶️ Puštam **{track_link(t)}**", color=COLOR)
            else:
                pos = len(player.upcoming()) + 1
                e = discord.Embed(
                    description=f"➕ Dodato u red (#{pos}): **{track_link(t)}** `{fmt_time(t.duration)}`",
                    color=COLOR,
                )
        else:
            total = sum(t.duration or 0 for t in tracks)
            e = discord.Embed(
                description=f"📃 Dodato **{len(tracks)}** pesama u red (≈ {fmt_time(total)}).",
                color=COLOR,
            )
            if cut:
                e.description += f"\n⚠️ Red je mogao da primi još samo {room} pesama."
        if note:
            e.set_footer(text=note.replace("**", ""))
        await self.send(itx, embed=e)
        await player.add(tracks)

    # ------------------------------------------------------------------ navigacija

    @app_commands.command(name="next", description="Preskoči na sledeću pesmu")
    @app_commands.guild_only()
    async def next_cmd(self, itx: discord.Interaction):
        player = await self._control(itx)
        if not player:
            return
        has_next = bool(player.upcoming()) or player.loop_mode is LoopMode.QUEUE
        await self.send(itx, "⏭️ Sledeća pesma." if has_next else "⏭️ To je bila poslednja pesma u redu.")
        await player.skip()

    @app_commands.command(name="previous", description="Vrati se na prethodnu pesmu")
    @app_commands.guild_only()
    async def previous(self, itx: discord.Interaction):
        player = await self._control(itx, need_active=False)
        if not player:
            return
        if not player.tracks:
            return await self.send(itx, "Nema prethodnih pesama.", ephemeral=True)
        await self.send(itx, "⏮️ Prethodna pesma.")
        await player.back()

    @app_commands.command(name="jump", description="Skoči direktno na pesmu iz reda (broj iz /queue)")
    @app_commands.describe(pozicija="Redni broj pesme iz /queue")
    @app_commands.guild_only()
    async def jump(self, itx: discord.Interaction, pozicija: app_commands.Range[int, 1, 10000]):
        player = await self._control(itx, need_active=False)
        if not player:
            return
        up = player.upcoming()
        if pozicija > len(up):
            return await self.send(itx, f"U redu ima samo {len(up)} pesama.", ephemeral=True)
        await self.send(itx, f"⤵️ Skačem na **{track_link(up[pozicija - 1])}**.")
        await player.skip_to(player.index + pozicija)

    # ------------------------------------------------------------------ pauza / stop

    @app_commands.command(name="pause", description="Pauziraj muziku")
    @app_commands.guild_only()
    async def pause(self, itx: discord.Interaction):
        player = await self._control(itx)
        if player:
            ok = player.pause()
            await self.send(itx, "⏸️ Pauzirano." if ok else "Već je pauzirano.", ephemeral=not ok)

    @app_commands.command(name="resume", description="Nastavi pauziranu muziku")
    @app_commands.guild_only()
    async def resume(self, itx: discord.Interaction):
        player = await self._control(itx)
        if player:
            ok = player.resume()
            await self.send(itx, "▶️ Nastavljeno." if ok else "Muzika nije pauzirana.", ephemeral=not ok)

    @app_commands.command(name="stop", description="Zaustavi muziku i obriši ceo red (bot ostaje u kanalu)")
    @app_commands.guild_only()
    async def stop(self, itx: discord.Interaction):
        player = await self._control(itx, need_active=False)
        if player:
            player.stop()
            await self.send(itx, "⏹️ Muzika je zaustavljena, a red obrisan.")

    @app_commands.command(name="leave", description="Izbaci bota iz voice kanala")
    @app_commands.guild_only()
    async def leave(self, itx: discord.Interaction):
        player = await self._control(itx, need_active=False)
        if not player:
            return
        player.stop()
        await itx.guild.voice_client.disconnect(force=False)
        await self.send(itx, "👋 Ćao!")

    # ------------------------------------------------------------------ prikaz reda

    @app_commands.command(name="queue", description="Prikaži pesme koje slede (red čekanja)")
    @app_commands.describe(strana="Broj strane (po 10 pesama)")
    @app_commands.guild_only()
    async def queue(self, itx: discord.Interaction, strana: app_commands.Range[int, 1, 1000] = 1):
        player = self.players.get(itx.guild.id)
        if not player or (not player.current and not player.upcoming()):
            return await self.send(itx, "📭 Red je prazan. Dodaj nešto sa `/play`.", ephemeral=True)
        up = player.upcoming()
        pages = max(1, math.ceil(len(up) / PAGE))
        strana = min(strana, pages)
        start = (strana - 1) * PAGE

        lines = []
        if player.current:
            lines.append(f"**Sada svira:** {track_link(player.current)} `{fmt_time(player.current.duration)}`\n")
        for n, t in enumerate(up[start:start + PAGE], start=start + 1):
            lines.append(f"`{n}.` {track_link(t)} `{fmt_time(t.duration)}`")
        if not up:
            lines.append("_Nema pesama koje slede._")

        total = sum(t.duration or 0 for t in up)
        e = discord.Embed(title="📜 Red čekanja", description="\n".join(lines), color=COLOR)
        e.set_footer(
            text=f"Strana {strana}/{pages} • {len(up)} pesama • ≈ {fmt_time(total)}"
            f" • Ponavljanje: {LOOP_LABEL[player.loop_mode.value]}"
        )
        await self.send(itx, embed=e)

    @app_commands.command(name="list", description="Prikaži celu listu sesije: puštene, trenutnu i sledeće pesme")
    @app_commands.describe(strana="Broj strane (podrazumevano: strana sa trenutnom pesmom)")
    @app_commands.guild_only()
    async def list_cmd(self, itx: discord.Interaction, strana: Optional[app_commands.Range[int, 1, 1000]] = None):
        player = self.players.get(itx.guild.id)
        if not player or not player.tracks:
            return await self.send(itx, "📭 Lista je prazna.", ephemeral=True)
        tracks = player.tracks
        pages = max(1, math.ceil(len(tracks) / PAGE))
        if strana is None:
            strana = max(0, player.index) // PAGE + 1
        strana = min(strana, pages)
        start = (strana - 1) * PAGE

        lines = []
        for k in range(start, min(start + PAGE, len(tracks))):
            t = tracks[k]
            if k == player.index and player.active:
                lines.append(f"▶️ **{track_link(t)}** `{fmt_time(t.duration)}`")
            elif k <= player.index:
                lines.append(f"✓ ~~{track_link(t, 50)}~~")
            else:
                lines.append(f"`{k - player.index}.` {track_link(t)} `{fmt_time(t.duration)}`")
        e = discord.Embed(title="🗂️ Lista sesije", description="\n".join(lines), color=COLOR)
        played = max(0, player.index + (0 if player.active else 1))
        e.set_footer(text=f"Strana {strana}/{pages} • ukupno {len(tracks)} • pušteno {played}")
        await self.send(itx, embed=e)

    @app_commands.command(name="nowplaying", description="Šta trenutno svira (sa trakom napretka i dugmićima)")
    @app_commands.guild_only()
    async def nowplaying(self, itx: discord.Interaction):
        player = self.players.get(itx.guild.id)
        if not player or not player.current:
            return await self.send(itx, "Trenutno ništa ne svira.", ephemeral=True)
        from music.ui import PlayerControls
        await self.send(itx, embed=now_playing_embed(player, player.current, show_progress=True),
                        view=PlayerControls(player))

    # ------------------------------------------------------------------ uređivanje reda

    @app_commands.command(name="remove", description="Ukloni pesmu iz reda (broj iz /queue)")
    @app_commands.describe(pozicija="Redni broj pesme iz /queue")
    @app_commands.guild_only()
    async def remove(self, itx: discord.Interaction, pozicija: app_commands.Range[int, 1, 10000]):
        player = await self._control(itx, need_active=False)
        if not player:
            return
        if pozicija > len(player.upcoming()):
            return await self.send(itx, f"U redu ima samo {len(player.upcoming())} pesama.", ephemeral=True)
        t = player.remove(pozicija)
        await self.send(itx, f"🗑️ Uklonjeno: **{track_link(t)}**")

    @app_commands.command(name="clear", description="Obriši sve pesme koje slede (trenutna nastavlja)")
    @app_commands.guild_only()
    async def clear(self, itx: discord.Interaction):
        player = await self._control(itx, need_active=False)
        if player:
            n = player.clear_upcoming()
            await self.send(itx, f"🧹 Obrisano {n} pesama iz reda.")

    @app_commands.command(name="shuffle", description="Izmešaj pesme u redu")
    @app_commands.guild_only()
    async def shuffle(self, itx: discord.Interaction):
        player = await self._control(itx, need_active=False)
        if player:
            n = player.shuffle()
            await self.send(itx, f"🔀 Izmešano {n} pesama." if n > 1 else "Nema dovoljno pesama za mešanje.")

    @app_commands.command(name="loop", description="Ponavljanje: isključeno / trenutna pesma / ceo red")
    @app_commands.describe(mod="Način ponavljanja")
    @app_commands.choices(mod=[
        app_commands.Choice(name="Isključeno", value="off"),
        app_commands.Choice(name="Trenutna pesma", value="track"),
        app_commands.Choice(name="Ceo red", value="queue"),
    ])
    @app_commands.guild_only()
    async def loop(self, itx: discord.Interaction, mod: app_commands.Choice[str]):
        player = await self._control(itx, need_active=False)
        if player:
            player.loop_mode = LoopMode(mod.value)
            await self.send(itx, f"Ponavljanje: **{LOOP_LABEL[mod.value]}**")

    @app_commands.command(name="volume", description="Podesi jačinu zvuka (0–150%)")
    @app_commands.describe(jacina="Jačina u procentima, npr. 60")
    @app_commands.guild_only()
    async def volume(self, itx: discord.Interaction, jacina: app_commands.Range[int, 0, 150]):
        player = await self._control(itx, need_active=False)
        if player:
            player.set_volume(jacina)
            await self.send(itx, f"🔊 Jačina: **{jacina}%**")

    # ------------------------------------------------------------------ autoplay / seek / filter

    @app_commands.command(name="autoplay", description="Kad se red isprazni, bot sam nastavlja sa sličnim pesmama")
    @app_commands.describe(ukljuci="Uključi ili isključi (bez vrednosti = prebaci)")
    @app_commands.guild_only()
    async def autoplay(self, itx: discord.Interaction, ukljuci: Optional[bool] = None):
        player = await self._control(itx, need_active=False)
        if not player:
            return
        player.autoplay = (not player.autoplay) if ukljuci is None else ukljuci
        if player.autoplay:
            await self.send(itx, "♾️ Autoplay je **uključen** — kad se red isprazni, puštam slične pesme.")
            if not player.active and player.tracks:
                await player.play_at(len(player.tracks))  # odmah nastavi ako je red već završen
        else:
            await self.send(itx, "♾️ Autoplay je **isključen**.")

    @app_commands.command(name="seek", description="Premotaj trenutnu pesmu na zadato vreme (npr. 1:30 ili 90)")
    @app_commands.describe(vreme="Vreme u formatu m:ss, h:mm:ss ili u sekundama")
    @app_commands.guild_only()
    async def seek(self, itx: discord.Interaction, vreme: str):
        player = await self._control(itx)
        if not player:
            return
        sec = parse_time(vreme)
        if sec is None:
            return await self.send(itx, "Neispravno vreme. Primeri: `1:30`, `90`, `1:02:03`.", ephemeral=True)
        dur = player.current.duration
        if dur and sec >= dur:
            return await self.send(itx, f"Pesma traje samo {fmt_time(dur)}.", ephemeral=True)
        await self.send(itx, f"⏩ Premotavam na **{fmt_time(sec) if sec else '0:00'}**…")
        await player.seek(sec)

    @app_commands.command(name="filter", description="Audio efekat: bass boost, nightcore, 8D, karaoke…")
    @app_commands.describe(efekat="Izaberi efekat (\"Bez efekta\" vraća normalan zvuk)")
    @app_commands.choices(efekat=[app_commands.Choice(name=FILTER_LABEL[k], value=k) for k in FILTERS])
    @app_commands.guild_only()
    async def filter(self, itx: discord.Interaction, efekat: app_commands.Choice[str]):
        player = await self._control(itx, need_active=False)
        if not player:
            return
        await self.send(itx, f"🎛️ Efekat: **{FILTER_LABEL[efekat.value]}**"
                             + (" — primenjujem za par sekundi…" if player.current else ""))
        await player.set_filter(efekat.value)

    # ------------------------------------------------------------------ /playlist

    playlist = app_commands.Group(name="playlist", description="Tvoje sačuvane plejliste", guild_only=True)

    async def _pl_autocomplete(self, itx: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        names = await playlists.names(itx.user.id)
        cur = current.lower()
        return [app_commands.Choice(name=n, value=n) for n in names if cur in n.lower()][:25]

    @playlist.command(name="save", description="Sačuvaj trenutnu listu (sve pesme iz /list) pod nekim imenom")
    @app_commands.describe(ime="Ime plejliste (ako već postoji, biće zamenjena)")
    async def pl_save(self, itx: discord.Interaction, ime: str):
        player = self.players.get(itx.guild.id)
        if not player or not player.tracks:
            return await self.send(itx, "📭 Nema pesama za čuvanje. Prvo pusti nešto sa `/play`.", ephemeral=True)
        ok, msg = await playlists.save(itx.user.id, ime, player.tracks)
        if not ok:
            return await self.send(itx, f"❌ {msg}", ephemeral=True)
        await self.send(itx, f"💾 Plejlista **{discord.utils.escape_markdown(ime.strip())}** je {msg} "
                             f"({min(len(player.tracks), playlists.MAX_TRACKS)} pesama).")

    @playlist.command(name="load", description="Učitaj svoju sačuvanu plejlistu u red")
    @app_commands.describe(ime="Ime plejliste", izmesaj="Izmešaj pesme pri učitavanju")
    @app_commands.autocomplete(ime=_pl_autocomplete)
    async def pl_load(self, itx: discord.Interaction, ime: str, izmesaj: bool = False):
        res = await playlists.load(itx.user.id, ime)
        if not res:
            return await self.send(itx, f"Nemaš plejlistu **{discord.utils.escape_markdown(ime)}**. "
                                        f"Pogledaj `/playlist list`.", ephemeral=True)
        name, tracks = res
        await itx.response.defer(thinking=True)
        vc = await self._join(itx)
        if not vc:
            return
        player = self.get_player(itx.guild)
        player.text_channel = itx.channel
        room = MAX_QUEUE - len(player.upcoming())
        if room <= 0:
            return await self.send(itx, f"❌ Red je pun (maksimum {MAX_QUEUE} pesama).")
        tracks = tracks[:room]
        if izmesaj:
            import random
            random.shuffle(tracks)
        for t in tracks:
            t.requester = itx.user.display_name
            t.requester_id = itx.user.id
        total = sum(t.duration or 0 for t in tracks)
        await self.send(itx, embed=discord.Embed(
            description=f"📂 Učitana plejlista **{discord.utils.escape_markdown(name)}**: "
                        f"{len(tracks)} pesama (≈ {fmt_time(total)})" + (" 🔀" if izmesaj else ""),
            color=COLOR))
        await player.add(tracks)

    @playlist.command(name="list", description="Prikaži svoje sačuvane plejliste")
    async def pl_list(self, itx: discord.Interaction):
        items = await playlists.summary(itx.user.id)
        if not items:
            return await self.send(itx, "Nemaš sačuvanih plejlisti. Napravi jednu sa `/playlist save`.",
                                   ephemeral=True)
        lines = [f"• **{discord.utils.escape_markdown(n)}** — {c} pesama (≈ {fmt_time(d)})" for n, c, d in items]
        e = discord.Embed(title=f"📂 Plejliste — {itx.user.display_name}", description="\n".join(lines), color=COLOR)
        e.set_footer(text=f"{len(items)}/{playlists.MAX_PER_USER} • /playlist load <ime>")
        await self.send(itx, embed=e, ephemeral=True)

    @playlist.command(name="delete", description="Obriši svoju sačuvanu plejlistu")
    @app_commands.describe(ime="Ime plejliste")
    @app_commands.autocomplete(ime=_pl_autocomplete)
    async def pl_delete(self, itx: discord.Interaction, ime: str):
        name = await playlists.delete(itx.user.id, ime)
        if not name:
            return await self.send(itx, f"Nemaš plejlistu **{discord.utils.escape_markdown(ime)}**.", ephemeral=True)
        await self.send(itx, f"🗑️ Plejlista **{discord.utils.escape_markdown(name)}** je obrisana.", ephemeral=True)

    # ------------------------------------------------------------------ /help

    @app_commands.command(name="help", description="Spisak svih komandi")
    async def help(self, itx: discord.Interaction):
        e = discord.Embed(
            title="🎵 Muzički bot — komande",
            description=(
                "Jedna komanda za sve: **`/play`** + naziv ili link. Bot prvo traži na **YouTube-u**, "
                "zatim na **SoundCloud-u**, a ako ne nađe — preko **Deezer-a**. "
                "Spotify i Deezer linkovi (pesme, albumi, plejliste) takođe rade."
            ),
            color=COLOR,
        )
        e.add_field(name="▶️ Puštanje", inline=False, value=(
            "`/play <naziv ili link>` — pusti ili dodaj u red\n"
            "`/next` — sledeća pesma\n"
            "`/previous` — prethodna pesma\n"
            "`/jump <broj>` — skoči na pesmu iz reda\n"
            "`/pause` · `/resume` — pauza / nastavak\n"
            "`/stop` — zaustavi i obriši red\n"
            "`/leave` — izbaci bota iz kanala"
        ))
        e.add_field(name="📜 Red", inline=False, value=(
            "`/queue [strana]` — pesme koje slede\n"
            "`/list [strana]` — cela sesija (puštene ✓, trenutna ▶️, sledeće)\n"
            "`/nowplaying` — trenutna pesma sa trakom napretka\n"
            "`/remove <broj>` · `/clear` · `/shuffle`"
        ))
        e.add_field(name="⚙️ Podešavanja", inline=False, value=(
            "`/loop <isključeno|pesma|red>` — ponavljanje\n"
            "`/volume <0-150>` — jačina zvuka\n"
            "`/seek <1:30>` — premotaj pesmu\n"
            "`/filter <efekat>` — bass boost, nightcore, vaporwave, 8D, karaoke…\n"
            "`/autoplay` — slične pesme kad se red isprazni"
        ))
        e.add_field(name="📂 Plejliste", inline=False, value=(
            "`/playlist save <ime>` — sačuvaj trenutnu listu\n"
            "`/playlist load <ime>` — učitaj u red\n"
            "`/playlist list` · `/playlist delete <ime>`"
        ))
        e.set_footer(text="Dugmići ispod poruke 'Sada svira': ⏮️ ⏯️ ⏭️ 🔀 ⏹️")
        await self.send(itx, embed=e, ephemeral=True)

    # ------------------------------------------------------------------ događaji

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState,
                                    after: discord.VoiceState):
        guild = member.guild
        if self.bot.user and member.id == self.bot.user.id:
            if after.channel is None:  # bot je izašao/izbačen
                p = self.players.pop(guild.id, None)
                if p:
                    p.cleanup()
            return
        vc = guild.voice_client
        if not vc or not vc.channel:
            return
        if before.channel == vc.channel and after.channel != vc.channel:
            if not any(not m.bot for m in vc.channel.members):
                self._spawn(self._leave_if_alone(guild))

    async def _leave_if_alone(self, guild: discord.Guild):
        await asyncio.sleep(ALONE_TIMEOUT)
        vc = guild.voice_client
        if vc and vc.channel and not any(not m.bot for m in vc.channel.members):
            p = self.players.get(guild.id)
            if p:
                await p._say("👋 Svi su izašli iz kanala — i ja izlazim.")
                p.stop()
            await vc.disconnect(force=False)

    async def cog_app_command_error(self, itx: discord.Interaction, error: app_commands.AppCommandError):
        log.exception("Greška u komandi", exc_info=error)
        try:
            await self.send(itx, "❌ Došlo je do greške. Pogledaj konzolu bota za detalje.", ephemeral=True)
        except discord.HTTPException:
            pass


async def setup(bot: commands.Bot):
    await bot.add_cog(Music(bot))
