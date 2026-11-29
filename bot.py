"""
Muzički Discord bot — ulazna tačka.
Pokretanje:  python bot.py   (ili dupli klik na start.bat)
"""
from __future__ import annotations

import logging
import logging.handlers
import os
import shutil
import sys

from dotenv import load_dotenv

load_dotenv()  # mora pre importa modula koji čitaju .env

import aiohttp  # noqa: E402
import discord  # noqa: E402
from discord.ext import commands  # noqa: E402

log = logging.getLogger("muzika")

TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
GUILD_ID = os.getenv("GUILD_ID", "").strip()
FFMPEG_PATH = os.getenv("FFMPEG_PATH", "").strip() or "ffmpeg"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


class MuzickiBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()  # dovoljno: serveri + voice stanja (bez privilegovanih intenta)
        super().__init__(command_prefix=commands.when_mentioned, intents=intents, help_command=None)
        self.http_session: aiohttp.ClientSession | None = None

    async def setup_hook(self):
        self.http_session = aiohttp.ClientSession(headers={"User-Agent": USER_AGENT, "Accept-Language": "en"})
        await self.load_extension("cogs.music")
        if GUILD_ID.isdigit():
            guild = discord.Object(id=int(GUILD_ID))
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info("Sinhronizovano %d komandi za server %s (odmah vidljive).", len(synced), GUILD_ID)
        else:
            synced = await self.tree.sync()
            log.info("Sinhronizovano %d globalnih komandi (mogu kasniti do 1h prvi put).", len(synced))

    async def on_ready(self):
        log.info("Prijavljen kao %s (ID %s) — na %d server(a).", self.user, self.user.id, len(self.guilds))
        await self.change_presence(activity=discord.Activity(type=discord.ActivityType.listening, name="/play"))

    async def close(self):
        if self.http_session:
            await self.http_session.close()
        await super().close()


def check_environment() -> bool:
    ok = True
    if not TOKEN:
        log.error("DISCORD_TOKEN nije podešen! Otvori fajl .env i upiši token bota.")
        ok = False
    if not (shutil.which(FFMPEG_PATH) or os.path.isfile(FFMPEG_PATH)):
        log.error("FFmpeg nije pronađen (%s). Instaliraj ga (vidi procitaj_me.txt) ili podesi FFMPEG_PATH u .env.",
                  FFMPEG_PATH)
        ok = False
    if not shutil.which("deno"):
        log.warning("Deno nije pronađen — YouTube može da ne radi pouzdano. Instaliraj: winget install DenoLand.Deno")
    try:
        import davey  # noqa: F401
    except ImportError:
        log.warning("Paket 'davey' nije instaliran — Discord voice (DAVE enkripcija) neće raditi. "
                    "Pokreni: pip install -r requirements.txt")
    return ok


_instance_lock = None


def single_instance() -> bool:
    """Sprečava da se bot pokrene dva puta (npr. u pozadini + start.bat) — inače bi odgovarao duplo."""
    global _instance_lock
    import socket
    _instance_lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        _instance_lock.bind(("127.0.0.1", int(os.getenv("LOCK_PORT", "47821"))))
    except OSError:
        return False
    return True


def main():
    if not single_instance():
        print("Bot već radi (verovatno u pozadini). Ugasi ga sa zaustavi_bota.bat pa probaj ponovo.")
        sys.exit(3)
    base = os.path.dirname(os.path.abspath(__file__))
    os.makedirs(os.path.join(base, "logs"), exist_ok=True)
    with open(os.path.join(base, "logs", "bot.pid"), "w") as f:
        f.write(str(os.getpid()))
    discord.utils.setup_logging(level=logging.INFO)
    # Prozor (start.bat) prikazuje sve; u pozadini i u logs/bot.log idu SAMO upozorenja i greške.
    root = logging.getLogger()
    if not (sys.stdout and sys.stdout.isatty()):
        for h in list(root.handlers):  # u pozadini nema prozora — sve ide samo u bot.log
            root.removeHandler(h)
    fh = logging.handlers.RotatingFileHandler(os.path.join(base, "logs", "bot.log"), maxBytes=2_000_000,
                                              backupCount=2, encoding="utf-8")
    fh.setLevel(logging.WARNING)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-8s %(name)s: %(message)s"))
    root.addHandler(fh)
    log.info("discord.py %s | Python %s", discord.__version__, sys.version.split()[0])
    if not check_environment():
        sys.exit(1)
    bot = MuzickiBot()
    try:
        bot.run(TOKEN, log_handler=None)
    except discord.LoginFailure:
        log.error("Token nije ispravan. Napravi novi token na Developer Portalu (Bot → Reset Token).")
        sys.exit(1)


if __name__ == "__main__":
    main()
