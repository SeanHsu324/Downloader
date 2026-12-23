'''DC 音樂機器人的指令與功能（只在啟動機器人時匯入，見 ui/dcbot.py）。

音樂：/play（網址、播放清單或關鍵字）、/volume、/play_list、/jump_over_music、/del_all_my_song、/del、/leave
媒體庫：/library（Downloader 音樂頁裡的歌，打字時自動提示歌名）、/library_playlist（整個歌單或收藏）
其他：被標註時回覆伺服器資訊、把記錄轉發到文字頻道

網址解析與音訊串流都用程式內建、會自動更新的 yt-dlp.exe（modules.stream_cache），
播放用內建的 FFmpeg。每個伺服器有自己的播放佇列。
'''

import asyncio
import hashlib
import os
import shutil
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from modules import config, stream_cache  # type: ignore
from ui.dcbot import parse_id

PROJECT_URL = "https://seanhsu324.github.io/Downloader/"
AUTHOR_URL = "https://github.com/SeanHsu324"
PLAY_EMOJI = "🎵"
MAX_ADD = 200                 # 一次最多加入幾首（播放清單）
PRIME_TIMEOUT_S = 45          # 取得第一段音訊最多等幾秒（yt-dlp 卡住時不要一直等）
DEFAULT_VOLUME = 30           # 沒設定時的音量（%）；原始音量對 Discord 來說太大聲
STALL_S = 15                  # 播放中超過這麼多秒沒送出聲音＝卡住了，跳到下一首
DAVE_WAIT_S = 10              # 端對端加密金鑰最多等幾秒才開始播放
LIBRARY_RESCAN_S = 120        # 音樂頁還沒掃描過時，機器人自己掃描的結果保留多久
FAVORITES = "__favorites__"   # /library_playlist 的「收藏」


def track_id(path):
    """自動提示的值最長 100 字：用路徑的雜湊代表一首歌。"""
    return hashlib.sha1(path.encode("utf-8", "surrogatepass")).hexdigest()[:20]


def is_local(path):
    return not path.startswith(("http://", "https://"))


def ffmpeg_path():
    if os.path.isfile(config.FFMPEG_PATH):
        return config.FFMPEG_PATH
    return shutil.which("ffmpeg") or "ffmpeg"


class YtdlpAudio(discord.FFmpegPCMAudio):
    """yt-dlp 下載音訊 → 管線 → FFmpeg 轉成 Discord 要的 PCM。"""

    def __init__(self, url):
        self._process, self.errors, self._cleanup = stream_cache.open_audio(url)
        try:
            super().__init__(self._process.stdout, pipe=True, executable=ffmpeg_path(), options="-vn")
        except Exception:
            self._cleanup()
            raise

    def cleanup(self):
        try:
            super().cleanup()
        finally:
            self._cleanup()


class PrimedSource(discord.AudioSource):
    """先在背景讀到第一個音訊框再交給 discord.py 播放。

    discord.py 的播放器從 play() 那一刻開始計時：如果第一個框要等好幾秒（yt-dlp 解析網址），
    它會把累積的幾秒聲音一口氣送出去追進度，Discord 會把這些封包丟掉，聽起來就是沒聲音。
    """

    def __init__(self, inner):
        self.inner = inner
        self.errors = getattr(inner, "errors", None)
        self._first = None

    def prime(self):
        """讀第一個框（會等待，請在背景執行緒呼叫）；回傳是否讀到聲音。"""
        self._first = self.inner.read()
        return bool(self._first)

    def read(self):
        if self._first is not None:
            data, self._first = self._first, None
            return data
        return self.inner.read()

    def is_opus(self):
        return False

    def cleanup(self):
        self.inner.cleanup()


class Song:
    __slots__ = ("url", "title", "requester", "voice_channel", "text_channel")

    def __init__(self, url, title, requester, voice_channel, text_channel):
        self.url = url
        self.title = title or "未知的標題"
        self.requester = requester            # discord.Member
        self.voice_channel = voice_channel
        self.text_channel = text_channel


def default_volume(service):
    """設定頁的預設音量（%，1–100）。"""
    text = str(service.settings.get("dcbot_volume") or "").strip()
    return max(1, min(100, int(text))) if text.isdigit() else DEFAULT_VOLUME


def is_owner(service, user):
    owner = parse_id(service.settings.get("dcbot_owner_id"))
    return owner is not None and user.id == owner


def is_manager(service, user):
    """擁有者，或在這個伺服器有「管理伺服器」權限的人。"""
    if is_owner(service, user):
        return True
    permissions = getattr(user, "guild_permissions", None)
    return bool(permissions and permissions.manage_guild)


class Music(commands.Cog):
    def __init__(self, bot, service):
        self.bot = bot
        self.service = service
        self.queues = {}          # guild id → [Song]
        self.current = {}         # guild id → 正在播放的 Song
        self._starting = set()    # 正在準備下一首（取得音訊中）的伺服器，避免同時開始兩首
        self.volumes = {}         # guild id → 用 /volume 調過的音量（%）；沒調過用設定頁的預設音量
        self._scan = None         # (時間, [Track])：音樂頁還沒掃描時，機器人自己掃描的結果
        self._scanning = False

    async def cog_load(self):
        self._refresh_library()

    # --- 媒體庫 ---

    @property
    def library(self):
        return self.service.library if self.service.settings.get_bool("dcbot_library") else None

    def _tracks(self):
        """媒體庫的歌曲（新的在前）。音樂頁掃描過就用它的結果，否則用機器人自己在背景掃描的。"""
        library = self.library
        if library is None:
            return []
        tracks = list(library.tracks)
        if tracks:
            return tracks
        if self._scan is None or time.monotonic() - self._scan[0] > LIBRARY_RESCAN_S:
            self._refresh_library()
        return self._scan[1] if self._scan else []

    def _refresh_library(self):
        library = self.service.library
        if library is None or self._scanning or library.tracks:
            return
        self._scanning = True
        folder = self.service.settings.get("download_folder")

        def scan():
            try:
                tracks, _meta = library.scan(folder)
                self._scan = (time.monotonic(), tracks)
            except Exception as exc:
                self.service.log(f"掃描媒體庫失敗：{exc}", forward=False)
            finally:
                self._scanning = False
        asyncio.get_running_loop().run_in_executor(None, scan)

    async def _library_choices(self, interaction: discord.Interaction, current: str):
        current = current.strip().lower()
        choices = []
        for track in self._tracks():
            text = f"{track.title} - {track.artist}" if track.artist else track.title
            if current and current not in text.lower():
                continue
            choices.append(app_commands.Choice(name=text[:100], value=track_id(track.path)))
            if len(choices) >= 25:
                break
        return choices

    async def _playlist_choices(self, interaction: discord.Interaction, current: str):
        library = self.library
        if library is None:
            return []
        current = current.strip().lower()
        names = [("❤ 收藏", FAVORITES)] if library.favorites else []
        names += [(p["name"], p["name"]) for p in library.playlists if p.get("items")]
        return [app_commands.Choice(name=f"{name}"[:100], value=value[:100])
                for name, value in names if not current or current in name.lower()][:25]

    def _check_voice(self, interaction):
        if not interaction.user.voice or not interaction.user.voice.channel:
            return "❌ 您必須先加入語音頻道！"
        if self.library is None:
            return "❌ 擁有者沒有開放媒體庫。"
        return None

    @app_commands.command(name="library", description="播放 Downloader 媒體庫裡的歌（打字時會提示歌名）")
    @app_commands.describe(song="歌名或歌手；選提示的那首，或輸入文字加入所有符合的歌")
    @app_commands.autocomplete(song=_library_choices)
    @app_commands.guild_only()
    @app_commands.checks.cooldown(1, 3.0, key=lambda i: i.user.id)
    async def library_play(self, interaction: discord.Interaction, song: str):
        problem = self._check_voice(interaction)
        if problem:
            return await interaction.response.send_message(problem, ephemeral=True)
        tracks = self._tracks()
        picked = [t for t in tracks if track_id(t.path) == song]
        if not picked:
            text = song.strip().lower()
            picked = [t for t in tracks if text and (text in t.title.lower() or text in (t.artist or "").lower())]
        picked = [t for t in picked if is_local(t.path) is False or os.path.isfile(t.path)]
        if not picked:
            return await interaction.response.send_message("❓ 媒體庫裡找不到符合的歌。", ephemeral=True)
        await interaction.response.defer()
        await self._enqueue(interaction, [(t.path, t.title) for t in picked])

    @app_commands.command(name="library_playlist", description="播放 Downloader 媒體庫的整個歌單或收藏")
    @app_commands.describe(playlist="歌單名稱")
    @app_commands.autocomplete(playlist=_playlist_choices)
    @app_commands.guild_only()
    @app_commands.checks.cooldown(1, 5.0, key=lambda i: i.user.id)
    async def library_playlist(self, interaction: discord.Interaction, playlist: str):
        problem = self._check_voice(interaction)
        if problem:
            return await interaction.response.send_message(problem, ephemeral=True)
        library = self.library
        if playlist == FAVORITES:
            paths = list(library.favorites)
        else:
            found = library.playlist(playlist)
            paths = list(found["items"]) if found else []
        items = [(path, library.track(path).title) for path in paths if not is_local(path) or os.path.isfile(path)]
        if not items:
            return await interaction.response.send_message("❓ 找不到這個歌單，或歌單裡的檔案都不在了。",
                                                           ephemeral=True)
        await interaction.response.defer()
        await self._enqueue(interaction, items)

    def queue(self, guild):
        return self.queues.setdefault(guild.id, [])

    async def _resolve(self, query):
        loop = asyncio.get_running_loop()
        if query.startswith(("http://", "https://")):
            return await loop.run_in_executor(None, stream_cache.resolve, query)
        return await loop.run_in_executor(None, stream_cache.search, query)

    @app_commands.command(name="play", description="播放音樂（影片網址、播放清單，或直接打關鍵字搜尋）")
    @app_commands.describe(query="網址或要搜尋的關鍵字")
    @app_commands.guild_only()
    @app_commands.checks.cooldown(1, 5.0, key=lambda i: i.user.id)
    async def play(self, interaction: discord.Interaction, query: str):
        if not interaction.user.voice or not interaction.user.voice.channel:
            return await interaction.response.send_message("❌ 您必須先加入語音頻道！", ephemeral=True)
        await interaction.response.defer()
        try:
            items = await self._resolve(query.strip())
        except Exception as exc:
            return await interaction.followup.send(f"⚠️ 無法取得音樂資訊：{exc}")
        if not items:
            return await interaction.followup.send("⚠️ 找不到可以播放的內容。")
        await self._enqueue(interaction, [(item["url"], item["title"]) for item in items])

    async def _enqueue(self, interaction, items):
        """items：[(網址或本機路徑, 歌名)]。加入佇列、加入語音頻道，沒在播就開始播。"""
        guild = interaction.guild
        voice_channel = interaction.user.voice.channel
        queue = self.queue(guild)
        ahead = len(queue)                     # 前面還在等的歌
        for url, title in items[:MAX_ADD]:
            queue.append(Song(url, title, interaction.user, voice_channel, interaction.channel))
        current = self.current.get(guild.id) if self._busy(guild) else None
        wait = ""
        if current or ahead:
            parts = [f"正在播放 **{current.title}**"] if current else []
            if ahead:
                parts.append(f"前面還有 {ahead} 首")
            wait = "\n⏳ " + "，".join(parts) + "，輪到時會自動播放"
        if len(items) > 1:
            await interaction.followup.send(f"✅ 已加入 **{min(len(items), MAX_ADD)}** 首歌曲{wait}")
        else:
            await interaction.followup.send(f"🎶 已加入隊列：**{items[0][1]}**{wait}")
        notes = ([f"正在播放 {current.title[:30]}"] if current else []) + ([f"前面 {ahead} 首"] if ahead else [])
        where = f"（排隊中：{'，'.join(notes)}）" if notes else ""
        self.service.log(f"[{guild.name}] {interaction.user.display_name} 點了 {len(items)} 首{where}", forward=False)

        try:
            voice = guild.voice_client
            if voice is None:
                await voice_channel.connect()
            elif voice.channel != voice_channel and not voice.is_playing():
                await voice.move_to(voice_channel)
        except Exception as exc:
            return await interaction.followup.send(f"⚠️ 無法加入語音頻道：{exc}")
        if guild.voice_client and not self._busy(guild):
            await self.play_next(guild)

    def _busy(self, guild):
        """正在播放或正在準備下一首。只看實際狀態：留下來的舊「正在播放」記錄不會擋住佇列。"""
        voice = guild.voice_client
        return guild.id in self._starting or bool(voice and (voice.is_playing() or voice.is_paused()))

    async def play_next(self, guild):
        if guild.id in self._starting:        # 已經在準備下一首（例如播完和點歌同時發生）
            return
        voice = guild.voice_client
        if voice and (voice.is_playing() or voice.is_paused()):
            return
        self._starting.add(guild.id)
        try:
            await self._play_next(guild)
        finally:
            self._starting.discard(guild.id)

    async def _play_next(self, guild):
        voice = guild.voice_client
        queue = self.queue(guild)
        self.current.pop(guild.id, None)
        if voice is None:
            queue.clear()
            self.service.set_playing(guild, None)
            return
        if not [m for m in voice.channel.members if not m.bot]:     # 沒人聽了就離開
            queue.clear()
            await voice.disconnect()
            self.service.set_playing(guild, None)
            await self._idle()
            return
        if not queue:
            self.service.set_playing(guild, None)
            await self._idle()
            return
        song = queue.pop(0)
        self.current[guild.id] = song
        try:
            if voice.channel != song.voice_channel:
                await voice.move_to(song.voice_channel)
            if is_local(song.url):            # 媒體庫的檔案：FFmpeg 直接讀
                if not os.path.isfile(song.url):
                    raise FileNotFoundError("檔案已經不在了")
                source = PrimedSource(discord.FFmpegPCMAudio(song.url, executable=ffmpeg_path(), options="-vn"))
            else:                             # 網路：yt-dlp 下載並用管線交給 FFmpeg
                source = PrimedSource(YtdlpAudio(song.url))
            self.service.log(f"[{guild.name}] 正在取得音訊：{song.title}", forward=False)
            waited = time.monotonic()
            try:
                primed = await asyncio.wait_for(
                    asyncio.get_running_loop().run_in_executor(None, source.prime), PRIME_TIMEOUT_S)
            except asyncio.TimeoutError:
                source.cleanup()             # 結束 yt-dlp / FFmpeg，背景的讀取也會跟著結束
                raise RuntimeError(f"等了 {PRIME_TIMEOUT_S} 秒還拿不到音訊")
            if not primed:
                detail = "；".join(source.errors or []) or "讀不到音訊"
                source.cleanup()
                raise RuntimeError(detail)
            self.service.log(f"[{guild.name}] 音訊就緒（{time.monotonic() - waited:.1f} 秒），"
                             f"{self._dave_text(guild.voice_client)}", forward=False)
            if guild.voice_client is None:    # 等待期間被踢出語音頻道
                source.cleanup()
                return
            voice = guild.voice_client
            await self._wait_dave(guild, voice)
            started = time.monotonic()

            def after(error):
                elapsed = time.monotonic() - started
                if error:
                    self.service.log(f"[{guild.name}] 播放時發生錯誤（{song.title}）：{error}")
                elif elapsed < 3:             # 幾乎立刻結束＝沒讀到聲音
                    detail = "；".join(getattr(source, "errors", None) or []) or "讀不到音訊"
                    self.service.log(f"[{guild.name}] 無法播放（{song.title}）：{detail}")
                    asyncio.run_coroutine_threadsafe(
                        self._send(song, content=f"⚠️ 無法播放 **{song.title}**：{detail}"), self.bot.loop)
                asyncio.run_coroutine_threadsafe(self.play_next(guild), self.bot.loop)

            volume = discord.PCMVolumeTransformer(source, self.volume(guild) / 100)
            voice.play(volume, after=after)
            self.service.log(f"[{guild.name}] 開始播放：{song.title}", forward=False)
            loop = asyncio.get_running_loop()
            loop.create_task(self._voice_report(guild, song.title))
            loop.create_task(self._watchdog(guild, voice, volume, song))
        except Exception as exc:
            self.current.pop(guild.id, None)
            self.service.log(f"[{guild.name}] 播放失敗（{song.title}）：{exc}")
            await self._send(song, content=f"❌ 播放錯誤（**{song.title}**）：{exc}")
            self._starting.discard(guild.id)
            await self.play_next(guild)
            return
        self.service.set_playing(guild, song.title)
        text = f"**{song.title}**（媒體庫）" if is_local(song.url) else f"**[{song.title}]({song.url})**"
        embed = discord.Embed(title=f"{PLAY_EMOJI}  正在播放", description=text, color=discord.Color.blue())
        embed.add_field(name="點歌者", value=song.requester.mention)
        await self._send(song, embed=embed)
        await self.bot.change_presence(activity=discord.Activity(type=discord.ActivityType.listening,
                                                                 name=song.title[:120]))

    async def _watchdog(self, guild, voice, source, song):
        """播放中如果一直沒送出聲音（網路串流卡住、FFmpeg 沒反應），排在後面的歌會一直等：卡住就跳到下一首。"""
        last, still = None, time.monotonic()
        while voice.source is source and voice.is_connected():
            await asyncio.sleep(3)
            if voice.source is not source:
                return
            if voice.is_paused() or not voice.is_playing():
                still = time.monotonic()
                continue
            sequence = getattr(voice, "sequence", None)
            if sequence != last:
                last, still = sequence, time.monotonic()
            elif time.monotonic() - still > STALL_S:
                self.service.log(f"[{guild.name}] {song.title} 超過 {STALL_S} 秒沒有聲音，跳到下一首")
                await self._send(song, content=f"⚠️ **{song.title}** 播放卡住了，跳到下一首")
                voice.stop()             # 會觸發 after → 下一首
                return

    async def _voice_report(self, guild, title):
        """播放幾秒後記錄語音狀態（沒聲音時看得出是沒送出封包，還是端對端加密沒準備好）。"""
        await asyncio.sleep(6)
        voice = guild.voice_client
        if voice is None:
            self.service.log(f"[{guild.name}] 語音狀態（{title[:30]}）：已經離開語音頻道", forward=False)
            return
        playing = "播放中" if voice.is_playing() else "已停止播放"
        self.service.log(f"[{guild.name}] 語音狀態（{title[:30]}）：{playing}，"
                         f"已送出 {getattr(voice, 'sequence', '?')} 個封包，Opus "
                         f"{'已' if discord.opus.is_loaded() else '未'}載入，{self._dave_text(voice)}", forward=False)

    @staticmethod
    def _dave_text(voice):
        state = getattr(voice, "_connection", None)
        if state is None:
            return "未連線"
        session = getattr(state, "dave_session", None)
        ready = bool(session and session.ready)
        encrypting = bool(getattr(state, "can_encrypt", False))
        return (f"DAVE 版本 {getattr(state, 'dave_protocol_version', '?')}，金鑰{'已' if ready else '未'}就緒，"
                f"{'有' if encrypting else '沒有'}加密")

    async def _wait_dave(self, guild, voice):
        """頻道要求端對端加密（DAVE）時，等金鑰交換完成才開始送聲音，否則對方解不開＝沒聲音。"""
        state = getattr(voice, "_connection", None)
        if state is None or not getattr(state, "dave_protocol_version", 0):
            return
        deadline = time.monotonic() + DAVE_WAIT_S
        while time.monotonic() < deadline:
            session = getattr(state, "dave_session", None)
            if session is not None and session.ready:
                return
            await asyncio.sleep(0.2)
        self.service.log(f"[{guild.name}] 端對端加密金鑰等了 {DAVE_WAIT_S} 秒還沒就緒，先開始播放", forward=False)

    async def _send(self, song, **kwargs):
        """優先傳到語音頻道的文字聊天，沒權限就傳到點歌的文字頻道。"""
        for channel in (song.voice_channel, song.text_channel):
            try:
                await asyncio.wait_for(channel.send(**kwargs), 15)
                return
            except Exception:
                continue

    async def _idle(self):
        """某個伺服器播完了：其他伺服器還在播就顯示那首歌，全部播完才變成閒置。"""
        if not self.current:
            await self.bot.change_presence(status=discord.Status.idle, activity=None)
            return
        song = next(iter(self.current.values()))
        await self.bot.change_presence(activity=discord.Activity(type=discord.ActivityType.listening,
                                                                 name=song.title[:120]))

    @app_commands.command(name="play_list", description="列出待播放的前 10 首歌")
    @app_commands.guild_only()
    async def play_list(self, interaction: discord.Interaction):
        queue = self.queue(interaction.guild)
        current = self.current.get(interaction.guild.id)
        if not queue and not current:
            return await interaction.response.send_message("目前播放隊列是空的喔！🎶", ephemeral=True)
        embed = discord.Embed(title="📋 當前播放隊列（前 10 首）", color=discord.Color.orange(),
                              description=f"目前總共有 **{len(queue)}** 首歌在排隊中")
        if current:
            embed.add_field(name="正在播放", value=f"{current.title}（點歌者：{current.requester.mention}）",
                            inline=False)
        if queue:
            lines = [f"**{i}.** {song.title} | 點歌者：{song.requester.mention}"
                     for i, song in enumerate(queue[:10], start=1)]
            embed.add_field(name="待播放歌曲", value="\n".join(lines)[:1024], inline=False)
        if len(queue) > 10:
            embed.set_footer(text=f"還有額外的 {len(queue) - 10} 首歌未顯示…")
        await interaction.response.send_message(embed=embed)

    def volume(self, guild):
        return self.volumes.get(guild.id) or default_volume(self.service)

    @app_commands.command(name="volume", description="調整機器人的播放音量（1–100%）")
    @app_commands.describe(percent="音量百分比；不填就顯示目前音量")
    @app_commands.guild_only()
    async def set_volume(self, interaction: discord.Interaction,
                         percent: app_commands.Range[int, 1, 100] | None = None):
        guild = interaction.guild
        if percent is None:
            return await interaction.response.send_message(f"🔊 目前音量：**{self.volume(guild)}%**", ephemeral=True)
        voice = guild.voice_client
        if voice and (not interaction.user.voice or interaction.user.voice.channel != voice.channel):
            return await interaction.response.send_message("❌ 你必須跟機器人在同一個語音頻道才能調整音量。",
                                                           ephemeral=True)
        self.volumes[guild.id] = percent
        if voice and isinstance(voice.source, discord.PCMVolumeTransformer):
            voice.source.volume = percent / 100       # 正在播的歌立刻改變
        self.service.log(f"[{guild.name}] {interaction.user.display_name} 把音量調成 {percent}%", forward=False)
        await interaction.response.send_message(f"🔊 音量已調整為 **{percent}%**")

    @app_commands.command(name="jump_over_music", description="跳過你點播的當前歌曲並播放下一首")
    @app_commands.guild_only()
    async def jump_over_music(self, interaction: discord.Interaction):
        voice = interaction.guild.voice_client
        if not voice or not voice.is_playing():
            return await interaction.response.send_message("❌ 目前沒有正在播放的音樂。", ephemeral=True)
        if not interaction.user.voice or interaction.user.voice.channel != voice.channel:
            return await interaction.response.send_message("❌ 你必須跟機器人在同一個語音頻道才能執行此指令。",
                                                           ephemeral=True)
        current = self.current.get(interaction.guild.id)
        if current and current.requester.id == interaction.user.id:
            voice.stop()          # 會觸發 after → 下一首
            await interaction.response.send_message(f"⏭️ 已由點歌者 {interaction.user.mention} 跳過當前歌曲。")
        elif is_manager(self.service, interaction.user):
            voice.stop()
            await interaction.response.send_message("👑 管理員已強制跳過當前歌曲。")
        else:
            await interaction.response.send_message("❌ 你不是這首歌的點歌者，無法跳過它！", ephemeral=True)

    @app_commands.command(name="del_all_my_song", description="刪除你在播放隊列中點播的所有歌曲")
    @app_commands.guild_only()
    async def del_all_my_song(self, interaction: discord.Interaction):
        queue = self.queue(interaction.guild)
        before = len(queue)
        queue[:] = [song for song in queue if song.requester.id != interaction.user.id]
        removed = before - len(queue)
        if removed:
            await interaction.response.send_message(f"✅ 已從隊列中移除 {interaction.user.mention} 點播的 {removed} 首歌曲。")
        else:
            await interaction.response.send_message("❌ 隊列中沒有你點播的歌曲。", ephemeral=True)

    @app_commands.command(name="del", description="（管理員）刪除特定使用者的所有待播放歌曲")
    @app_commands.describe(member="選擇要清理歌曲的使用者")
    @app_commands.guild_only()
    async def delete_user_songs(self, interaction: discord.Interaction, member: discord.Member):
        if not is_manager(self.service, interaction.user):
            return await interaction.response.send_message("❌ 你沒有權限執行此管理指令", ephemeral=True)
        queue = self.queue(interaction.guild)
        before = len(queue)
        queue[:] = [song for song in queue if song.requester.id != member.id]
        removed = before - len(queue)
        if removed:
            await interaction.response.send_message(
                f"✅ 已從隊列中移除 **{member.display_name}** 的 {removed} 首歌曲。", delete_after=10)
        else:
            await interaction.response.send_message(f"❓ 播放隊列中沒有找到 **{member.display_name}** 的歌曲。",
                                                    ephemeral=True)

    @app_commands.command(name="leave", description="（管理員）離開語音頻道並清空播放清單")
    @app_commands.guild_only()
    async def leave(self, interaction: discord.Interaction):
        if not is_manager(self.service, interaction.user):
            return await interaction.response.send_message("❌ 你沒有權限叫我離開！", ephemeral=True)
        guild = interaction.guild
        self.queue(guild).clear()
        voice = guild.voice_client
        if not voice:
            return await interaction.response.send_message("❓ 我目前不在任何語音頻道中哦！", ephemeral=True)
        self.current.pop(guild.id, None)
        await voice.disconnect()
        self.service.set_playing(guild, None)
        await self._idle()
        await interaction.response.send_message("👋 已離開並清空播放清單", delete_after=10)


class General(commands.Cog):
    """上線通知、斜線指令同步、伺服器資訊、轉發記錄。"""

    def __init__(self, bot, service):
        self.bot = bot
        self.service = service
        self._synced = False

    async def cog_load(self):
        self.forward_logs.start()

    async def cog_unload(self):
        self.forward_logs.cancel()

    def _log_channel(self):
        channel_id = parse_id(self.service.settings.get("dcbot_log_channel"))
        channel = self.bot.get_channel(channel_id) if channel_id else None
        return channel if isinstance(channel, discord.TextChannel) else None

    @commands.Cog.listener()
    async def on_ready(self):
        await self.bot.change_presence(status=discord.Status.idle, activity=None)
        self.service.on_ready(self.bot)
        self.service.log(f"{self.bot.user} 已上線（{len(self.bot.guilds)} 個伺服器）")
        if not self._synced:
            try:
                synced = await self.bot.tree.sync()
                self._synced = True
                self.service.log(f"已同步 {len(synced)} 個斜線指令（新指令最久約 1 小時後才會出現在所有伺服器）")
            except Exception as exc:
                self.service.log(f"同步斜線指令時發生錯誤：{exc}")

    @commands.Cog.listener()
    async def on_guild_join(self, guild):
        self.service.update_guilds(self.bot)
        self.service.log(f"加入伺服器：{guild.name}")

    @commands.Cog.listener()
    async def on_guild_remove(self, guild):
        self.service.update_guilds(self.bot)
        self.service.log(f"離開伺服器：{guild.name}")

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.author.bot or not message.guild:       # 被標註時一律回覆伺服器資訊（不能關閉）
            return
        if self.bot.user not in message.mentions:
            return
        guild = message.guild
        owner = f"<@{guild.owner_id}>" if guild.owner_id else "未知"
        region = guild.voice_channels[0].rtc_region if guild.voice_channels else None
        embed = discord.Embed(
            title=f"{guild.name} 伺服器資訊",
            description=(f"**關於我：**\n我是 {self.bot.user.mention}，打 `/` 可以看到所有指令"
                         f"（用 `/play` 點歌）。\n\n**伺服器描述：**\n{guild.description or '無可用描述。'}"),
            color=discord.Color.blue())
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        embed.add_field(name="擁有者", value=owner, inline=True)
        embed.add_field(name="伺服器 ID", value=str(guild.id), inline=True)
        embed.add_field(name="成員數量", value=str(guild.member_count or "未知"), inline=True)
        embed.add_field(name="語音區域", value=str(region or "自動"), inline=True)
        embed.add_field(name="🎧 也想要自己的音樂機器人？",
                        value=f"免費下載 [Downloader]({PROJECT_URL})：影音下載、音樂播放，還能架這個機器人\n"
                              f"作者：[SeanHsu324]({AUTHOR_URL})", inline=False)
        embed.set_footer(text="DC 音樂機器人 · Downloader")
        await message.channel.send(embed=embed)

    @tasks.loop(seconds=5)
    async def forward_logs(self):
        forward = self.service.forward
        if not forward:
            return
        channel = self._log_channel()
        lines = []
        while forward:
            lines.append(forward.popleft())
        if channel is None or not self.bot.is_ready():
            return
        text = "\n".join(lines)[-1900:]
        try:
            await channel.send(f"```diff\n{text}\n```")
        except Exception:
            pass

    @forward_logs.before_loop
    async def _wait_ready(self):
        await self.bot.wait_until_ready()


async def setup(bot, service):
    await bot.add_cog(General(bot, service))
    await bot.add_cog(Music(bot, service))          # 音樂指令一律開啟（這是機器人的主要功能）

    @bot.tree.error
    async def on_app_command_error(interaction, error):
        if isinstance(error, app_commands.CommandOnCooldown):
            text = f"⏳ 請等 {error.retry_after:.0f} 秒再用一次。"
        elif isinstance(error, app_commands.NoPrivateMessage):
            text = "❌ 這個指令只能在伺服器裡使用。"
        else:
            service.log(f"指令錯誤：{error}")
            text = f"⚠️ 發生錯誤：{error}"
        try:
            if interaction.response.is_done():
                await interaction.followup.send(text, ephemeral=True)
            else:
                await interaction.response.send_message(text, ephemeral=True)
        except Exception:
            pass
