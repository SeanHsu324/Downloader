'''靈動島設定頁：外觀與位置、凸片顯示的活動、面板分頁，以及剪貼簿、檔案架、提醒、專注計時、AI 助手。'''

import time

import customtkinter as ctk

from ui import dialogs
from ui import island_tabs
from ui import theme as t
from ui.glass import GlassSegmented
from ui.island import ACTIVITIES, DOCK_CHOICES, SHAPES, THEMES
from ui.pages.settings import SettingsList
from ui.widgets import icon_button

DWELL_LABELS = {"fast": "快", "normal": "一般", "slow": "慢"}
FOCUS_CHOICES = ("15", "25", "45", "60")
BREAK_CHOICES = ("5", "10", "15")
TAB_HINTS = {
    "ClipboardTab": "最近複製的文字，可以釘選；影片網址可以直接播放或下載",
    "ShelfTab": "把檔案拖到靈動島暫放，之後再拖出去或轉檔",
    "WidgetsTab": "時鐘、CPU / GPU / 記憶體使用量、專注計時",
    "RemindersTab": "到時間會在靈動島彈出提醒",
    "AgentsTab": "Claude Code、Codex 的工作狀態",
}


class IslandPage(SettingsList):
    title = "靈動島"
    subtitle = "關閉主視窗後，在螢幕邊緣顯示播放、下載與小工具；這裡可以調整它的外觀與功能"
    icon = island_tabs.ICON_WIDGETS

    def __init__(self, app):
        super().__init__(app)
        icon_button(self.actions, self.theme, None, self._preview, text="預覽靈動島", size=32).pack(side="right")

        # --- 外觀與位置 ---
        self._section("外觀與位置")
        self._switch("關閉視窗時縮到靈動島", "關閉主視窗後程式繼續在背景執行（音樂、下載、提醒不中斷）",
                     "close_to_island")
        self.shape_button = self._segmented("造型", "浮動膠囊，或像筆電瀏海一樣和螢幕邊緣相連；停在角落時一律是圓形",
                                            SHAPES, "island_shape")
        self.theme_button = self._segmented("主題", "玻璃：半透明，可以看到後面的畫面",
                                            {k: v["name"] for k, v in THEMES.items()}, "island_theme")
        dock_row = self._row_frame("位置", "也可以按住 Alt 直接拖曳靈動島，放到任一邊或角落")
        self.dock_menu = self.theme.option(ctk.CTkOptionMenu(
            dock_row, values=list(DOCK_CHOICES.values()), width=130, font=t.FONT_BODY, dropdown_font=t.FONT_BODY,
            command=self._set_dock), active=lambda: False)
        self.dock_menu.pack(side="right")
        self.dwell_button = self._segmented("叫出速度", "滑鼠停在靈動島所在的邊緣多久後露出凸片",
                                            DWELL_LABELS, "island_dwell", restyle=False)

        # --- 凸片 ---
        self._section("凸片顯示的活動")
        self._hint_line("凸片一次只顯示一件事；關掉的活動不會讓靈動島跳出來，但面板裡仍看得到")
        self.activity_switches = {}
        for key, label in ACTIVITIES.items():
            self.activity_switches[key] = self._list_switch(label, ACTIVITY_HINTS[key], "island_activities_off",
                                                            key, inverted=True)

        # --- 面板分頁 ---
        self._section("面板分頁")
        self._hint_line("「進行中」一定會顯示；關掉的分頁不會出現在靈動島的工具列")
        self.tab_switches = {}
        for tab in island_tabs.TABS[1:]:
            self.tab_switches[tab.__name__] = self._list_switch(tab.name, TAB_HINTS.get(tab.__name__, ""),
                                                                "island_hidden_tabs", tab.__name__, inverted=True,
                                                                on_change=lambda: self.app.island.apply_tab_visibility())

        # --- 資料 ---
        self._section("剪貼簿、檔案架與提醒")
        self._switch("記錄剪貼簿", "只存在記憶體，關閉程式就清除；釘選的項目才會存檔", "clipboard_history")
        clip_row = self._row_frame("剪貼簿紀錄", "")
        self.clip_hint = clip_row.hint_label
        self._small_button(clip_row, "清除釘選", self._clear_pins)
        self._small_button(clip_row, "清除紀錄", self._clear_clipboard)
        shelf_row = self._row_frame("檔案架", "")
        self.shelf_hint = shelf_row.hint_label
        self._small_button(shelf_row, "清空", self._clear_shelf)
        remind_row = self._row_frame("提醒事項", "")
        self.remind_hint = remind_row.hint_label
        self._small_button(remind_row, "全部刪除", self._clear_reminders)

        # --- 專注計時 ---
        self._section("專注計時")
        self.focus_button = self._minutes("專注時間", "每段專注的分鐘數", FOCUS_CHOICES, "focus_minutes")
        self.break_button = self._minutes("休息時間", "專注結束後休息的分鐘數", BREAK_CHOICES, "break_minutes")

        # --- AI 助手 ---
        self._section("AI 助手")
        self._switch("偵測 AI 助手", "讀取 Claude Code、Codex 在這台電腦的工作紀錄更新時間，判斷是否在工作"
                     "（不讀對話內容，也不傳送到任何地方）", "agent_detect", on_change=self.app._check_agents)
        self._switch("完成或需要確認時通知", "AI 助手完成工作或等你確認時，靈動島短暫顯示", "agent_notify")
        self._refresh_job = None

    # --- 版面工具 ---

    def _hint_line(self, text):
        ctk.CTkLabel(self.scroll, text=text, font=t.FONT_SMALL, text_color=t.MUTED_TEXT, anchor="w").grid(
            row=self._row, column=0, sticky="ew", padx=4, pady=(0, 4))
        self._row += 1

    def _small_button(self, row, text, command):
        button = icon_button(row, self.theme, None, command, text=text, size=32, accent=False)
        button.configure(width=88)
        button.pack(side="right", padx=(6, 0))
        return button

    def _segmented(self, label, hint, names, key, restyle=True):
        """names：{設定值: 顯示文字}。"""
        def changed(text):
            value = next((k for k, v in names.items() if v == text), None)
            if value and value != self.settings.get(key):
                self.settings.set(key, value)
                if restyle:
                    self.app.island.restyle()
        button = self.theme.segmented(GlassSegmented(
            self._row_frame(label, hint), values=list(names.values()), font=t.FONT_BODY, command=changed))
        button.pack(side="right")
        button.names, button.key = names, key
        return button

    def _minutes(self, label, hint, choices, key):
        def changed(text):
            self.settings.set(key, text.split()[0])
            self.app.apply_focus_lengths()
        button = self.theme.segmented(GlassSegmented(
            self._row_frame(label, hint), values=[f"{c} 分" for c in choices], font=t.FONT_BODY,
            command=changed))
        button.pack(side="right")
        button.key = key
        return button

    def _list_switch(self, label, hint, key, item, inverted=False, on_change=None):
        """存成逗號分隔清單的開關；inverted：清單記錄的是「關掉」的項目。"""
        row = self._row_frame(label, hint)
        var = ctk.StringVar()

        def changed():
            items = [x for x in str(self.settings.get(key) or "").split(",") if x and x != item]
            if (var.get() == "True") != inverted:
                items.append(item)
            self.settings.set(key, ",".join(items))
            if on_change:
                on_change()

        switch = self.theme.field(ctk.CTkSwitch(row, text="", variable=var, onvalue="True", offvalue="False",
                                                command=changed, width=46))
        switch.pack(side="right")
        switch.var, switch.key, switch.item, switch.inverted = var, key, item, inverted
        return switch

    # --- 顯示 ---

    def on_show(self):
        self.refresh_switches()
        for button in (self.shape_button, self.theme_button, self.dwell_button):
            default = next(iter(button.names.values()))
            button.set(button.names.get(self.settings.get(button.key), default))
        self.dwell_button.set(DWELL_LABELS.get(self.settings.get("island_dwell"), DWELL_LABELS["normal"]))
        for button, default in ((self.focus_button, "25"), (self.break_button, "5")):
            button.set(f"{self.settings.get(button.key) or default} 分")
        self.dock_menu.set(DOCK_CHOICES.get(self.app.island.edge, DOCK_CHOICES["top"]))
        for switch in list(self.activity_switches.values()) + list(self.tab_switches.values()):
            listed = switch.item in str(self.settings.get(switch.key) or "").split(",")
            switch.var.set("True" if listed != switch.inverted else "False")
        self._refresh_counts()

    def _refresh_counts(self):
        self._refresh_job = None
        app = self.app
        pinned = len(app.clipboard_history.pinned)
        recent = len(app.clipboard_history.items)
        self.clip_hint.configure(text=f"{recent} 筆紀錄、{pinned} 筆釘選")
        self.shelf_hint.configure(text=f"{len(app.file_shelf.files)} 個檔案（只是捷徑，清空不會刪除檔案）")
        upcoming = app.reminders.upcoming()
        if upcoming:
            first = upcoming[0]
            when = time.strftime("%m/%d %H:%M", time.localtime(first["due"]))
            self.remind_hint.configure(text=f"{len(upcoming)} 個提醒，下一個：{when}　{first['text']}")
        else:
            self.remind_hint.configure(text="沒有提醒；在靈動島的「提醒」分頁新增")
        if app.current_page is self:
            self._refresh_job = self.after(2000, self._refresh_counts)

    # --- 動作 ---

    def _preview(self):
        island = self.app.island
        # 先設定預覽時間：show() 會馬上檢查一次，主視窗開著時原本會立刻把靈動島收起來
        island._peek_until = time.monotonic() + 4
        if not island.visible:
            island.show()
        island._idle_since = time.monotonic()
        island._set_mode("tab")

    def _set_dock(self, label):
        edge = next((k for k, v in DOCK_CHOICES.items() if v == label), None)
        if edge:
            self.app.island.set_dock(edge)
            self._preview()

    def _clear_clipboard(self):
        self.app.clipboard_history.clear()
        self._refresh_counts()

    def _clear_pins(self):
        history = self.app.clipboard_history
        if history.pinned and dialogs.confirm(self, "清除釘選", f"確定要清除 {len(history.pinned)} 筆釘選的剪貼簿內容嗎？",
                                              "清除", danger=True):
            for text in list(history.pinned):
                history.remove(text)
            self._refresh_counts()

    def _clear_shelf(self):
        self.app.file_shelf.clear()
        self._refresh_counts()

    def _clear_reminders(self):
        reminders = self.app.reminders
        if reminders.items and dialogs.confirm(self, "刪除提醒", f"確定要刪除全部 {len(reminders.items)} 個提醒嗎？",
                                               "刪除", danger=True):
            for item in list(reminders.items):
                reminders.remove(item["id"])
            self._refresh_counts()


ACTIVITY_HINTS = {
    "music": "本程式播放的音樂、影院影片",
    "external": "Spotify、瀏覽器等其他程式正在播放的歌曲，也可以在面板控制",
    "downloads": "下載與「其他工具」轉檔的進度",
    "clipboard": "複製影片網址時提示下載",
    "agents": "Claude Code、Codex 正在工作時顯示專案與狀態",
}
