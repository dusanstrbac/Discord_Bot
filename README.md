# 🎵 Muzički Discord bot (Python)

Jednostavan muzički bot za Discord koji radi **sa tvog računara**, bez plaćenih naloga i bez API ključeva.
Jedna komanda — `/play` — prihvata naziv pesme ili link sa **YouTube-a, SoundCloud-a, Spotify-a ili Deezer-a**.

---

## ✨ Mogućnosti

- **Jedna komanda za sve** — `/play Bajaga Plavi safir` ili `/play <link>`
- **Pametna pretraga sa rezervama:** YouTube → SoundCloud → Deezer
  (ako nema na YouTube-u, bot sam traži dalje)
- **Linkovi:** YouTube video / plejlista / Mix, SoundCloud pesma / set,
  Spotify pesma / album / plejlista, Deezer pesma / album / plejlista
- **Spotify i Deezer bez Premium-a** — bot čita javne podatke o pesmama i pušta ih preko YouTube-a
- **Red i istorija** — `/next`, `/previous`, `/jump`, `/queue`, `/list`, `/shuffle`, `/loop`
- **Autoplay** — kad se red isprazni, bot nastavlja sa sličnim pesmama
- **Premotavanje** (`/seek 1:30`) i **audio efekti** (bass boost, nightcore, vaporwave, 8D, karaoke…)
- **Sačuvane plejliste** po korisniku (`/playlist save` / `load`)
- **Dugmići** ispod poruke „Sada svira“: ⏮️ ⏯️ ⏭️ 🔀 ⏹️
- **Čist kanal** — poruke bota se same brišu posle 5 minuta
- **Rad u pozadini na Windows-u** — bez prozora, pali se sa računarom, sam se restartuje ako padne
- Bot sam izlazi iz kanala kad nema muzike ili kad svi izađu
- Ne traži privilegovane intente i ne čita poruke — samo slash komande

## 📋 Komande

| Komanda | Opis |
|---|---|
| `/play <naziv ili link>` | Pusti pesmu ili je dodaj u red |
| `/next` · `/previous` | Sledeća / prethodna pesma |
| `/jump <broj>` | Skoči na pesmu iz reda |
| `/pause` · `/resume` | Pauza / nastavak |
| `/stop` | Zaustavi i obriši red |
| `/leave` | Izbaci bota iz kanala |
| `/queue [strana]` | Pesme koje slede |
| `/list [strana]` | Cela sesija: puštene ✓, trenutna ▶️, sledeće |
| `/nowplaying` | Trenutna pesma sa trakom napretka |
| `/remove <broj>` · `/clear` · `/shuffle` | Uređivanje reda |
| `/loop <isključeno / pesma / red>` | Ponavljanje |
| `/volume <0-150>` | Jačina zvuka |
| `/seek <vreme>` | Premotaj (`1:30`, `90`, `1:02:03`) |
| `/filter <efekat>` | Bass boost, Nightcore, Vaporwave, 8D, Karaoke, Brže, Sporije |
| `/autoplay [da/ne]` | Slične pesme kad se red isprazni |
| `/playlist save <ime>` | Sačuvaj trenutnu listu |
| `/playlist load <ime>` | Učitaj sačuvanu plejlistu |
| `/playlist list` · `/playlist delete <ime>` | Pregled / brisanje plejlisti |
| `/help` | Spisak komandi |

## 🔧 Šta je potrebno

- **Windows 10/11** (skripte su za Windows; na Linux-u/macOS-u bot radi ručnim pokretanjem `python bot.py`)
- **Python 3.10+** (preporuka 3.12)
- **FFmpeg** — `winget install Gyan.FFmpeg`
- **Deno** (potreban yt-dlp-u za YouTube) — `winget install DenoLand.Deno`
- Discord nalog i server na kome imaš dozvolu *Manage Server*

## 🚀 Instalacija (ukratko)

> Detaljno uputstvo korak po korak nalazi se u **[`procitaj_me.txt`](procitaj_me.txt)**.

1. **Preuzmi projekat** — zeleno dugme **Code → Download ZIP** i raspakuj, ili `git clone`.
2. **Napravi bota** na [Discord Developer Portalu](https://discord.com/developers/applications):
   *New Application* → *Bot* → *Reset Token* (kopiraj token).
3. **Pozovi bota na server:** *OAuth2 → URL Generator* → scopes `bot` + `applications.commands`,
   dozvole *View Channels, Send Messages, Embed Links, Read Message History, Connect, Speak* → otvori link.
4. Dupli klik na **`install.bat`** (pravi virtuelno okruženje i instalira pakete).
5. Otvori **`.env`** i upiši `DISCORD_TOKEN=...` (preporuka: i `GUILD_ID=` ID tvog servera — komande se tada pojavljuju odmah).
6. Pokreni:
   - **`start.bat`** — sa prozorom (za probu), ili
   - **`ukljuci_autostart.bat`** — u pozadini, bez prozora, i automatski pri svakom pokretanju Windows-a.

U Discordu: uđi u voice kanal i ukucaj `/play neka pesma`. 🎶

## 🖥️ Rad u pozadini

| Skripta | Šta radi |
|---|---|
| `ukljuci_autostart.bat` | Pokreće bota u pozadini i uključuje automatsko pokretanje sa Windows-om |
| `status_bota.bat` | Da li bot radi + poslednje greške iz loga |
| `zaustavi_bota.bat` | Gasi bota (autostart ostaje uključen) |
| `iskljuci_autostart.bat` | Gasi bota i isključuje automatsko pokretanje |

Ako bot padne ili nestane interneta, sam se ponovo pokreće posle 15 sekundi.
Pri svakom pokretanju sam ažurira **yt-dlp** (YouTube se često menja).

## ⚙️ Podešavanja (`.env`)

| Promenljiva | Podrazumevano | Opis |
|---|---|---|
| `DISCORD_TOKEN` | — | Token bota (**obavezno**) |
| `GUILD_ID` | prazno | ID servera — komande se pojavljuju odmah |
| `FFMPEG_PATH` | `ffmpeg` | Putanja do `ffmpeg.exe` ako nije u PATH-u |
| `DEFAULT_VOLUME` | `60` | Početna jačina (0–150) |
| `IDLE_TIMEOUT` | `300` | Sekunde bez muzike pre izlaska iz kanala |
| `MAX_QUEUE` | `500` | Maksimalan broj pesama u redu |
| `MAX_PLAYLIST` | `100` | Maksimum pesama iz jedne plejliste |
| `MESSAGE_TTL` | `300` | Brisanje poruka bota posle N sekundi (`0` = nikad) |
| `YTDL_COOKIES` | prazno | `cookies.txt` za lične YouTube liste (My Mix, Liked) |
| `YTDL_FORCE_IPV4` | prazno | `1` = YouTube samo preko IPv4 |

## 🛠️ Česti problemi

| Problem | Rešenje |
|---|---|
| Bot „svira“ (zeleni krug), ali se ništa ne čuje | Pokreni **`popravi_davey.bat`** — instalira proverenu verziju DAVE biblioteke (`davey 0.1.x`) |
| `FFmpeg nije pronađen` | Instaliraj FFmpeg ili upiši `FFMPEG_PATH` u `.env` |
| Komande se ne pojavljuju | Upiši `GUILD_ID` u `.env` i restartuj bota; restartuj Discord (Ctrl+R) |
| YouTube greška 403 / „Sign in to confirm…“ | Restartuj bota (ažurira yt-dlp); proveri `deno --version`; po potrebi `YTDL_COOKIES` |
| „My Mix“ pušta samo jednu pesmu | To je lična lista naloga — potreban je `YTDL_COOKIES` (vidi `procitaj_me.txt`, tačka 9b) |

Greške se upisuju u **`logs/bot.log`** (samo greške — ako je prazan, sve radi).

## 📁 Struktura

```
bot.py               pokretanje, provera okruženja, registracija komandi
cogs/music.py        sve /komande
music/sources.py     pretraga i izvori (YouTube, SoundCloud, Deezer, Spotify linkovi)
music/player.py      red, istorija, autoplay, seek, filteri, auto-izlazak
music/ui.py          izgled poruka i dugmići
music/playlists.py   sačuvane plejliste (data/playlists.json)
*.bat / *.vbs        instalacija, pokretanje i rad u pozadini (Windows)
procitaj_me.txt      detaljno uputstvo na srpskom
```

## ℹ️ Napomene

- **Spotify:** od 2026. Spotify developer API zahteva Premium nalog, pa ga bot ne koristi.
  Spotify **linkovi** rade (bot čita javnu stranicu linka), a zvuk ide preko YouTube-a.
  Pretraga po nazivu ide preko YouTube/SoundCloud/Deezer.
- **Deezer** se koristi preko besplatnog javnog API-ja; ako pesma ne postoji nigde drugde, pušta se zvanični 30s pregled.
- Puštanje sa YouTube-a preko yt-dlp-a nije u skladu sa YouTube uslovima korišćenja.
  Projekat je namenjen **privatnoj upotrebi** na sopstvenom serveru.
- **Nikad ne objavljuj svoj `.env` ni `cookies.txt`** — u njima su token bota i pristup tvom nalogu (oba su u `.gitignore`).

## 🧰 Napravljeno sa

[discord.py](https://github.com/Rapptz/discord.py) · [yt-dlp](https://github.com/yt-dlp/yt-dlp) ·
[FFmpeg](https://ffmpeg.org/) · [davey](https://github.com/Snazzah/davey) · [aiohttp](https://github.com/aio-libs/aiohttp)
