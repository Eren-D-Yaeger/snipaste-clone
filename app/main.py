"""浮帧 PinFrame desktop screenshot, pin, and translation tool: F1 to snip, annotate, copy/save/pin.

Run with ``python main.py``; ``--screenshot out.png`` renders the panel and saves
a picture of it (used by the build checks); ``--minimized`` starts straight into
the tray (that is what the "开机自启" entry points at).

配置接入
--------
热键、标注默认值、翻译目标语言、开机自启全部走 :mod:`config`。设置页现在是
主窗口里的 9 个内嵌标签（见 :mod:`settings_pages`）：**控件一变就落盘**，
不用再点「确定」，热键改动会在 500 ms 防抖后重新注册。
"""
from __future__ import annotations

import argparse
import ctypes
import logging
import os
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR = os.path.join(HERE, "vendor")
if os.path.isdir(VENDOR) and VENDOR not in sys.path:
    sys.path.insert(0, VENDOR)

from PySide6.QtCore import QPoint, QRect, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import (QAction, QActionGroup, QCursor, QGuiApplication, QIcon,
                           QImage, QPixmap)
from PySide6.QtWidgets import (QApplication, QMenu, QMessageBox,
                               QSystemTrayIcon)

import config
import pin_store
import tray_recover
import ui_theme as T
from home import DEFAULT_SETTINGS_PAGE, HomeWindow
from hotkeys import (GlobalHotkeys, MOD_ALT, MOD_CONTROL, MOD_SHIFT, VK,
                     label_for)
from overlay import SnipSession
from pin import PinWindow
# 旧入口：独立的模态设置对话框。文件保留（还有自己的验收测试），但默认路径
# 不再调用它 —— 用户要的是「首页直接就是常规/界面/截屏这些字段」。
from settings_dialog import SettingsDialog  # noqa: F401 - 旧入口，见上
from translate import TranslateService
from translate_window import TranslateWindow

log = logging.getLogger(__name__)

#: 设置改动的防抖窗口（毫秒）：连续拖滑块只落盘一次
SETTINGS_SAVE_DELAY_MS = 500

#: 贴图状态落盘的防抖窗口（毫秒）：拖动时每帧都变，等停手 500 ms 再写一次
PIN_SAVE_DELAY_MS = 500
#: 磁盘上最多保留多少张贴图（超出后按创建时间淘汰最旧的，png 一起删）
MAX_SAVED_PINS = 20
#: 屏幕上最多同时显示多少张贴图（超出后把最旧的收进隐藏栈，不销毁，仍可恢复）
MAX_ACTIVE_PINS = 20

SNIP_KEYS = [("F1", 0), ("F1", MOD_CONTROL | MOD_ALT), ("F8", 0),
             ("F8", MOD_CONTROL | MOD_ALT), ("PRINT", 0)]
PIN_KEYS = [("F3", 0), ("F3", MOD_CONTROL | MOD_ALT), ("F9", 0)]

#: 开机自启在注册表里的位置（HKCU，写它不需要管理员权限）
AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
#: 注册表值名（任务管理器 "启动" 页显示的就是它）
AUTOSTART_VALUE = "PinFrame"

_MOD_BY_NAME = {"CTRL": MOD_CONTROL, "CONTROL": MOD_CONTROL,
                "ALT": MOD_ALT, "SHIFT": MOD_SHIFT}
_KEY_ALIAS = {"PRTSC": "PRINT", "PRINTSCREEN": "PRINT", "SNAPSHOT": "PRINT",
              "SNAPSHOTKEY": "PRINT"}


# ---------------------------------------------------------------- 热键字符串
def parse_hotkey(spec):
    """把设置页存的 ``"Ctrl+Alt+S"`` / ``"F1"`` 解析成 ``(键名, 修饰键)``。

    只有 :data:`hotkeys.VK` 里登记过的键才能注册（F1–F10、PrtSc）；解析不出来
    就返回 ``None``，调用方退回内置候选键，程序不会因为一个坏配置起不来。
    """
    text = str(spec or "").strip()
    if not text:
        return None
    parts = [p for p in text.replace(" ", "").split("+") if p]
    if not parts:
        return None
    mods = 0
    for part in parts[:-1]:
        bit = _MOD_BY_NAME.get(part.upper())
        if bit is None:
            return None
        mods |= bit
    name = _KEY_ALIAS.get(parts[-1].upper(), parts[-1].upper())
    if name not in VK:
        return None
    return name, mods


# ------------------------------------------------------------- 开机自启命令
def autostart_command() -> str:
    """注册表里那一行命令：``"pythonw.exe" "…\\main.py" --minimized``。

    * 源码运行时用 ``sys.executable`` 同目录的 ``pythonw.exe``（无控制台窗口）；
    * 打包成 exe 后 ``sys.frozen`` 为真，``sys.executable`` 本身就是那个 exe，
      再拼 ``main.py`` 就不对了 —— 只留 ``--minimized``。
    """
    if getattr(sys, "frozen", False):
        return '"%s" --minimized' % sys.executable
    folder = os.path.dirname(os.path.abspath(sys.executable))
    pythonw = os.path.join(folder, "pythonw.exe")
    exe = pythonw if os.path.exists(pythonw) else sys.executable
    return '"%s" "%s" --minimized' % (exe, os.path.join(HERE, "main.py"))


class Controller:
    def __init__(self, app: QApplication):
        self.app = app
        self.cfg = config.load()
        self.session: SnipSession | None = None
        self.pins: list[PinWindow] = []
        self._last_pin_win = None          # 最近一次「剪贴板直贴」出来的窗口
        self._last_pin_sig = None          # 它的内容签名，用于判断剪贴板是不是换了新图
        #: F3 历史轮换指针：None = 还没开始翻；否则是 _pin_history() 里的下标
        self._pin_history_cursor = None
        #: 关闭（= 隐藏）后仍可恢复的贴图，先进先出；超过上限就真正销毁最旧的
        self.hidden_pins: list[PinWindow] = []
        self.max_hidden_pins = 20
        #: 屏幕上同时可见的贴图上限，超出的由 _enforce_active_limit 收进隐藏栈
        self.max_active_pins = MAX_ACTIVE_PINS
        self.translate_windows: list[TranslateWindow] = []
        #: 旧的独立设置对话框实例（默认路径不再创建，保留是为了兼容老调用方）
        self.settings_dialog = None
        self.clip_translate: TranslateService | None = None
        self.tray: QSystemTrayIcon | None = None
        self.menu: QMenu | None = None

        self.home = HomeWindow(self.cfg)
        self.home.snipRequested.connect(self.start_snip)
        self.home.pinRequested.connect(self.pin_clipboard)
        self.home.settingsRequested.connect(self.open_settings)

        # 设置页「改动即时生效」：控件一变就排一次落盘（500 ms 防抖，拖滑块只写一次）
        self._pending_settings: dict | None = None
        self._settings_timer = QTimer()
        self._settings_timer.setSingleShot(True)
        self._settings_timer.setInterval(SETTINGS_SAVE_DELAY_MS)
        self._settings_timer.timeout.connect(self._flush_settings)
        self.home.settings_owner.changed.connect(self._queue_settings_save)

        self.hotkeys = GlobalHotkeys()
        self.hotkeys.triggered.connect(self.on_hotkey)
        # 标签就是设置里那个键（配置是唯一口径）；万一它被别的程序占了、
        # 程序退回到内置候选键，实际生效的键另记在 *_actual 里，状态栏会提示。
        self.snip_label = self._label_from_config("hotkey_snip", "F1")
        self.pin_label = self._label_from_config("hotkey_pin", "F3")
        self.snip_actual = ""
        self.pin_actual = ""

        self._make_tray()
        # 有托盘 → 关窗口只是收进去；没托盘 → 关窗口必须真退出，否则就找不回来了
        self.home.keep_in_tray = getattr(self, "tray", None) is not None
        snip_ok, pin_ok = self.register_hotkeys()
        self._report_hotkeys(snip_ok, pin_ok)

        self.home.closed.connect(self._on_home_closed)
        self.app.aboutToQuit.connect(self._cleanup)

        # ---- 贴图持久化（放在最后：托盘 / home / 热键都就绪了再摸贴图） ----
        #: 防抖落盘定时器（懒创建，见 _schedule_pin_save）
        self._pin_save_timer: QTimer | None = None
        #: 正在退出：退出的收尾已经自己落过盘，之后不再排新的定时器
        self._quitting = False
        #: 启动恢复是否走完（走完才允许清孤儿 png：恢复半路炸了的话，
        #: 内存里没有那些记录，一清就等于把旧索引引用的图删了）
        self._pins_restore_ok = False
        # 恢复上次运行留下的贴图。内部整体 try/except：恢复失败也绝不能让程序起不来
        self.restore_pins_from_disk()

    # ------------------------------------------------------------- 热键
    def _label_from_config(self, key: str, fallback: str) -> str:
        """配置里的热键字符串 → 界面上显示的标签（解析不了就原样显示）。"""
        spec = str(self.cfg.get(key) or "").strip()
        parsed = parse_hotkey(spec)
        if parsed:
            return label_for(*parsed)
        return spec or fallback

    def _candidates(self, key: str, defaults):
        """配置里的热键排第一，内置候选键做兜底（配置键注册不上时老行为不变）。"""
        first = parse_hotkey(self.cfg.get(key))
        out = [first] if first else []
        for item in defaults:
            if item not in out:
                out.append(item)
        return out

    def register_hotkeys(self) -> tuple[bool, bool]:
        """（重新）按当前配置注册全局热键，返回 ``(截图成功, 贴图成功)``。"""
        self.hotkeys.unregister_all()
        self.snip_label = self._label_from_config("hotkey_snip", "F1")
        self.pin_label = self._label_from_config("hotkey_pin", "F3")
        self.snip_actual = self._bind(self._candidates("hotkey_snip", SNIP_KEYS), "snip")
        self.pin_actual = self._bind(self._candidates("hotkey_pin", PIN_KEYS), "pin")
        self.home.set_keys(self.snip_label, self.pin_label)
        return bool(self.snip_actual), bool(self.pin_actual)

    def _report_hotkeys(self, snip_ok: bool, pin_ok: bool) -> None:
        if snip_ok and pin_ok:
            self.home.set_status("全局热键：%s 截图，%s 贴图%s"
                                 % (self.snip_label, self.pin_label, self._hotkey_note()))
        elif snip_ok:
            self.home.set_status("%s 截图已就绪；贴图请用按钮或托盘菜单%s"
                                 % (self.snip_label, self._hotkey_note()), ok=False)
        else:
            self.home.set_status("全局热键被其他程序占用，请用窗口里的按钮开始截图%s"
                                 % self._hotkey_note(), ok=False)
        self._refresh_tray()

    def _hotkey_note(self) -> str:
        """配置里的键被占用、程序退到内置候选键时，把真实生效的键说清楚。"""
        notes = []
        if self.snip_actual and self.snip_actual != self.snip_label:
            notes.append("截图实际用 %s" % self.snip_actual)
        if self.pin_actual and self.pin_actual != self.pin_label:
            notes.append("贴图实际用 %s" % self.pin_actual)
        return ("（%s）" % "，".join(notes)) if notes else ""

    def _on_home_closed(self) -> None:
        # without a tray icon the panel is the only way back into the app
        if getattr(self, "tray", None) is None:
            self.app.quit()

    def _bind(self, candidates, action: str) -> str:
        """按候选顺序注册，返回真正注册上的键标签（一个都没注册上就是空串）。"""
        for name, mods in candidates:
            if self.hotkeys.register(name, mods, action):
                return label_for(name, mods)
        return ""

    # -------------------------------------------------------------- 托盘
    def _make_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = None
            log.info("系统托盘不可用，只保留主窗口")
            return
        self.tray = QSystemTrayIcon(T.make_icon("mark", T.ACCENT, 22), self.app)
        menu = QMenu()

        self.act_snip = QAction("截图", menu)
        self.act_snip.triggered.connect(lambda *_: self.start_snip())
        self.act_pin = QAction("贴图", menu)
        self.act_pin.triggered.connect(lambda *_: self.pin_clipboard())
        menu.addAction(self.act_snip)
        menu.addAction(self.act_pin)
        menu.addSeparator()

        self.act_translate = QAction("翻译剪贴板图片", menu)
        self.act_translate.triggered.connect(lambda *_: self.translate_clipboard())

        # ---- 翻译方向子菜单（紧跟在「翻译剪贴板图片」后面）----
        # 三项互斥：触发时写配置 → 同步勾 → 刷新菜单 → 托盘气泡说清当前方向。
        # 之所以做成子菜单而不是三个顶层项：托盘顶层已经 9 项，再塞三个会挤爆。
        self.menu_direction = QMenu("翻译方向", menu)
        self.act_dir_auto = QAction("自动（按设置页目标语言）", menu)
        self.act_dir_zh2en = QAction("中 → 英", menu)
        self.act_dir_en2zh = QAction("英 → 中", menu)
        #: 互斥组：用户点一项时组内只剩一项。
        #: 注意它只对「点了才变」这种情况可靠，程序里写 setChecked 时组记不住
        #: 谁在选中（见 _sync_direction_actions 的说明），所以勾选状态一律由那边
        #: 三个显式赋值兜底，不依赖组。
        self.direction_group = QActionGroup(menu)
        self.direction_group.setExclusive(True)
        for act, direction in ((self.act_dir_auto, "auto"),
                               (self.act_dir_zh2en, "zh2en"),
                               (self.act_dir_en2zh, "en2zh")):
            act.setCheckable(True)
            act.setActionGroup(self.direction_group)
            act.triggered.connect(
                lambda *_a, d=direction: self.set_translate_direction(d))
            self.menu_direction.addAction(act)

        self.act_settings = QAction("设置…", menu)
        self.act_settings.triggered.connect(lambda *_: self.open_settings())
        self.act_autostart = QAction("开机自启", menu)
        self.act_autostart.setCheckable(True)
        self.act_autostart.toggled.connect(self.set_autostart)
        menu.addAction(self.act_translate)
        menu.addMenu(self.menu_direction)          # 就在「翻译剪贴板图片」下面
        menu.addAction(self.act_settings)
        menu.addAction(self.act_autostart)
        menu.addSeparator()

        self.act_show = QAction("显示主窗口", menu)
        self.act_show.triggered.connect(lambda *_: self._show_home())
        # 贴图「关闭」= 隐藏；这一项把隐藏栈里的全部捞回来（数量见 _refresh_tray）
        self.act_restore = QAction("显示全部隐藏贴图", menu)
        self.act_restore.triggered.connect(lambda *_: self.restore_hidden_pins())
        self.act_about = QAction("关于", menu)
        self.act_about.triggered.connect(lambda *_: self.show_about())
        self.act_quit = QAction("退出", menu)
        self.act_quit.triggered.connect(lambda *_: self.app.quit())
        menu.addAction(self.act_show)
        menu.addAction(self.act_restore)
        menu.addAction(self.act_about)
        menu.addAction(self.act_quit)

        self.menu = menu
        self.tray.setContextMenu(menu)
        self.tray.setToolTip("浮帧 PinFrame")
        self.tray.activated.connect(self._tray_clicked)
        self.tray.show()
        self._refresh_tray()
        self._install_tray_recover()

    # --------------------------------------------------- 托盘图标恢复
    def _install_tray_recover(self) -> None:
        """监听 explorer 重启广播，收到后重建托盘图标。

        explorer.exe 重启时外壳会把所有 ``Shell_NotifyIcon`` 登记作废，而广播
        只来一次、不补发：不监听的话图标就永久消失（``isSystemTrayAvailable``
        和 ``tray.isVisible()`` 都还是 True，照样查不出来）。
        过滤器必须挂在 ``self`` 上——Qt 不接管所有权，被 GC 掉就静默失效。
        """
        try:
            msg_id = tray_recover.register_taskbar_created()
        except Exception:                  # noqa: BLE001 - 恢复能力缺失不能阻断启动
            log.warning("TaskbarCreated 消息注册异常", exc_info=True)
            msg_id = 0
        if not msg_id:
            log.info("TaskbarCreated 消息注册失败，托盘图标无法自动恢复")
            return
        self._tray_msg_id = msg_id
        self._tray_filter = tray_recover.TaskbarCreatedFilter(msg_id, self._restore_tray)
        self.app.installNativeEventFilter(self._tray_filter)
        log.info("TaskbarCreated 监听已安装, msg_id=%d", msg_id)

    def _restore_tray(self) -> None:
        """``TaskbarCreated`` 回调：hide + show 让 Qt 重新 Shell_NotifyIcon。

        外壳刚起来时可能还没准备好接收登记，所以 1.5 秒后再补一次 show（Qt
        侧是幂等的，重复 show 无副作用）。
        """
        if self.tray is None:
            log.info("TaskbarCreated：没有托盘图标，忽略")
            return
        # 广播是发给**每个顶层窗口**的：主窗口 + 托盘窗口 + 每张贴图各收一份，
        # 恢复 20 张贴图时实测一秒内进来 21 次。用时间戳去抖，只重建一次
        # （反复 add/delete 同一个图标会让外壳把它当新图标、丢位置）。
        now = time.monotonic()
        if now - getattr(self, "_tray_restore_at", 0.0) < 1.0:
            return
        self._tray_restore_at = now
        try:
            self.tray.hide()
            self.tray.show()
        except Exception:                  # noqa: BLE001 - 重建失败也不能炸事件循环
            log.warning("TaskbarCreated：重建托盘图标失败", exc_info=True)
            return
        log.info("TaskbarCreated：重建托盘图标")
        QTimer.singleShot(1500, self._reshow_tray)

    def _reshow_tray(self) -> None:
        """补一次 show：外壳刚启动时第一次登记可能被丢掉。"""
        if self.tray is None:
            return
        try:
            self.tray.show()
            log.debug("TaskbarCreated：补一次 tray.show()")
        except Exception:                  # noqa: BLE001 - 只是兜底
            log.debug("TaskbarCreated：补 show 失败", exc_info=True)

    def _refresh_tray(self) -> None:
        """热键或自启状态变了以后，同步托盘菜单上的文案与勾选。"""
        act = getattr(self, "act_snip", None)
        if act is not None:
            act.setText("截图 (%s)" % self.snip_label)
        act = getattr(self, "act_pin", None)
        if act is not None:
            act.setText("贴图 (%s)" % self.pin_label)
        act = getattr(self, "act_restore", None)
        if act is not None:
            count = len(getattr(self, "hidden_pins", None) or [])
            act.setText("显示全部隐藏贴图 (%d)" % count)
            act.setEnabled(count > 0)
        if self.tray is not None:
            self.tray.setToolTip("浮帧 PinFrame　·　%s 截图，%s 贴图"
                                 % (self.snip_label, self.pin_label))
        self._sync_autostart_action()
        self._sync_direction_actions()

    def _sync_autostart_action(self) -> None:
        """把注册表的真实状态反映到「开机自启」的勾上（不触发写回）。"""
        act = getattr(self, "act_autostart", None)
        if act is None:
            return
        with QSignalBlocker(act):
            act.setChecked(self.is_autostart_enabled())

    # -------------------------------------------------------- 翻译方向
    #: 三个方向 action 对应的配置值（顺序 = 菜单顺序）
    DIRECTIONS = (("act_dir_auto", "auto"),
                  ("act_dir_zh2en", "zh2en"),
                  ("act_dir_en2zh", "en2zh"))

    def _sync_direction_actions(self) -> None:
        """按配置里的 ``translate_direction`` 同步三个勾。

        **故意不套 QSignalBlocker**：三个 action 只连了 ``triggered``，
        而 ``setChecked`` 发的是 ``toggled``，本来就不会回调到
        :meth:`set_translate_direction`，不需要屏蔽。反过来，一旦屏蔽，
        QActionGroup 就收不到「现在选中了哪一项」，之后用户点另一项时
        它去取消一个已经过期的旧项，菜单上会出现两个勾（实测 PySide6 6.11.2）。
        这里三个都显式赋值，所以无论组内状态如何，结果一定是恰好一个勾。
        """
        current = str(config.get("translate_direction", "auto") or "auto")
        for attr, value in self.DIRECTIONS:
            act = getattr(self, attr, None)
            if act is None:
                continue
            act.setChecked(value == current)

    def set_translate_direction(self, direction: str) -> None:
        """托盘「翻译方向」：落盘 → 同步勾选 → 刷新菜单 → 气泡说清当前方向。"""
        direction = str(direction or "auto")
        if direction not in ("auto", "zh2en", "en2zh"):
            direction = "auto"
        config.set("translate_direction", direction)
        self.cfg["translate_direction"] = direction
        self._sync_direction_actions()
        self._refresh_tray()
        text = "翻译方向：%s" % self.direction_text(direction)
        self.home.set_status(text)
        if self.tray is not None:
            self.tray.showMessage("浮帧 PinFrame", text)

    def direction_text(self, direction: str | None = None) -> str:
        """方向的人话说明，气泡和状态栏共用（``auto`` 顺带说出目标语言）。"""
        direction = str(direction or config.get("translate_direction", "auto") or "auto")
        if direction == "zh2en":
            return "中 → 英"
        if direction == "en2zh":
            return "英 → 中"
        return "自动（目标 %s）" % config.translation_target()

    def _tray_clicked(self, reason) -> None:
        # 单击/双击托盘 = 把主窗口叫回来；中键 = 直接开始截图
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self._show_home()
        elif reason == QSystemTrayIcon.ActivationReason.MiddleClick:
            self.start_snip()

    def _show_home(self) -> None:
        self.home.show()
        self.home.raise_()
        self.home.activateWindow()

    def show_tray_menu(self) -> None:
        """重复启动时只弹托盘菜单，不亮主窗口。

        用户主动点托盘图标仍然走 :meth:`_show_home` —— 那是明确的「我要看界面」，
        和「又双击了一次启动器」语义不同。
        """
        menu = getattr(self, "menu", None)
        if menu is not None and self.tray is not None and self.tray.isVisible():
            try:
                menu.popup(QCursor.pos())
                # 拿前台：否则 Qt 会给 popup 设自动消失定时器（实测约 4.1 秒）
                try:
                    hwnd = int(menu.winId())
                    if hwnd:
                        ctypes.windll.user32.SetForegroundWindow(hwnd)
                except Exception:          # noqa: BLE001 - 抢不到前台只是菜单会早关
                    log.debug("菜单抢前台失败", exc_info=True)
                return
            except Exception:              # noqa: BLE001 - 弹菜单失败要能退回亮窗口
                log.debug("托盘菜单弹出失败，退回显示主窗口", exc_info=True)
        self._show_home()

    def on_hotkey(self, name: str) -> None:
        if name == "snip":
            self.start_snip()
        elif name == "pin":
            self.pin_clipboard()

    # ------------------------------------------------------------ 设置
    def open_settings(self, page: str = DEFAULT_SETTINGS_PAGE) -> None:
        """「设置」= 主窗口切到对应标签（默认「常规」）。**不再弹独立窗口**。

        托盘「设置…」和首页那个「设置」按钮都走这里；切标签不阻塞事件循环，
        所以设置页里改动会立刻反映到界面上。
        """
        self._show_home()
        self.home.show_settings_tab(page)

    def _queue_settings_save(self, values: dict) -> None:
        """设置页的 ``changed``：先记下最新值，500 ms 内没有新改动才落盘。"""
        self._pending_settings = dict(values or {})
        self._settings_timer.start()

    def _flush_settings(self) -> None:
        """防抖到点：把攒下来的那份值真正写进配置。"""
        values, self._pending_settings = self._pending_settings, None
        if values:
            self.apply_settings(values)

    def apply_settings(self, values: dict) -> None:
        """设置改动的落点：保存 → 立即生效（不用重启）。"""
        data = dict(values or {})
        before = dict(self.cfg)
        config.save(data)
        self.cfg = config.load()
        # 只有热键变了才重新注册：其它字段（比如保存目录）不该动全局热键，
        # 否则每输一个字就 unregister/register 一轮，白折腾还可能撞上占用窗口。
        if (before.get("hotkey_snip") != self.cfg.get("hotkey_snip")
                or before.get("hotkey_pin") != self.cfg.get("hotkey_pin")):
            snip_ok, pin_ok = self.register_hotkeys()
            self._report_hotkeys(snip_ok, pin_ok)
        # 设置页里的「开机自启」勾选要落到注册表，而不能只是写配置文件
        want = bool(self.cfg.get("autostart"))
        if want != self.is_autostart_enabled():
            self.set_autostart(want)
        self._sync_autostart_action()

    # -------------------------------------------------------- 开机自启
    def is_autostart_enabled(self) -> bool:
        """查注册表里有没有我们的自启项（读不到一律当"没开"）。"""
        try:
            import winreg
        except ImportError:                      # 非 Windows，本项目不会走到这里
            return False
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY,
                                0, winreg.KEY_READ) as key:
                value, _kind = winreg.QueryValueEx(key, AUTOSTART_VALUE)
        except FileNotFoundError:
            return False
        except OSError:
            log.warning("读开机自启注册表失败", exc_info=True)
            return False
        return bool(str(value or "").strip())

    def set_autostart(self, enabled: bool) -> bool:
        """写/删自启注册表值，并把结果回写到配置；权限不足时只提示、不崩。"""
        enabled = bool(enabled)
        ok = False
        try:
            import winreg
        except ImportError:
            log.warning("当前环境没有 winreg，跳过开机自启设置")
            winreg = None
        if winreg is not None:
            try:
                with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY,
                                        0, winreg.KEY_SET_VALUE) as key:
                    if enabled:
                        winreg.SetValueEx(key, AUTOSTART_VALUE, 0, winreg.REG_SZ,
                                          autostart_command())
                    else:
                        try:
                            winreg.DeleteValue(key, AUTOSTART_VALUE)
                        except FileNotFoundError:
                            pass          # 本来就没有，删掉等于成功
                        except OSError:
                            log.warning("删除开机自启值失败", exc_info=True)
                ok = True
            except OSError:
                log.warning("写开机自启注册表失败（权限不足？）", exc_info=True)
        if ok:
            config.set("autostart", enabled)
            self.cfg["autostart"] = enabled
        else:
            self.home.set_status("开机自启设置失败（注册表不可写）", ok=False)
        self._sync_autostart_action()
        return ok

    # ---------------------------------------------------------- 翻译
    def _translation_target(self) -> str:
        """按「翻译方向」开关决定目标语言；auto 时跟设置页的 translate_target 走。

        **解析逻辑只有一处**：:func:`config.translation_target`（overlay 也要用，
        而那边没有 Controller，所以实现放在 config 里）。这里只是委托，
        不要再在 Controller 里抄第二份判断，否则两边迟早不一致。
        """
        return config.translation_target()

    def _clipboard_service(self) -> TranslateService:
        """剪贴板翻译用的服务：懒创建，用完留在内存里复用 OCR 模型。"""
        if self.clip_translate is None:
            svc = TranslateService(self.app)
            svc.done.connect(self.create_translate_window)
            svc.failed.connect(self._on_clipboard_translate_failed)
            svc.status.connect(self._on_clipboard_translate_status)
            self.clip_translate = svc
        return self.clip_translate

    def translate_clipboard(self) -> None:
        """托盘里的「翻译剪贴板图片」：OCR + 翻译 → 弹译文窗口。"""
        img = self._clipboard_image()
        if img.isNull():
            self.home.set_status("剪贴板里没有图片，先复制一张图片再翻译", ok=False)
            if self.tray is not None:
                self.tray.showMessage("浮帧 PinFrame", "剪贴板里没有图片，先复制一张图片再翻译")
            return
        svc = self._clipboard_service()
        ready, why = svc.available()
        if not ready:
            self.home.set_status("翻译不可用：%s" % str(why)[:60], ok=False)
            if self.tray is not None:
                self.tray.showMessage("浮帧 PinFrame", "翻译不可用：%s" % str(why)[:80])
            return
        started = svc.translate(img, (0, 0, img.width(), img.height()),
                                target=self._translation_target())
        if not started:
            self.home.set_status("上一次翻译还没结束，稍等一下", ok=False)
        else:
            self.home.set_status("正在翻译剪贴板图片…")

    def translate_pin_image(self, img, direction=None) -> None:
        """贴图窗口右键「翻译这张图」：复用剪贴板翻译的服务与译文窗口。

        ``direction`` 来自右键子菜单：``None`` = 跟随当前配置（不改全局）；
        ``"auto"`` / ``"zh2en"`` / ``"en2zh"`` 先经 :meth:`set_translate_direction`
        落盘 + 同步托盘勾 + 弹气泡，随后 ``_translation_target()`` 读到的就是新方向。
        默认 ``None`` 保证 ``on_translate=self.translate_pin_image`` 这种
        单参数回调（三处建窗点）照旧可用。
        """
        if direction in ("auto", "zh2en", "en2zh"):
            try:
                self.set_translate_direction(direction)
            except Exception:              # noqa: BLE001 - 方向没设上也别挡住翻译
                log.debug("设置翻译方向失败", exc_info=True)
        svc = self._clipboard_service()
        ready, why = svc.available()
        if not ready:
            text = "翻译不可用：%s" % str(why)[:60]
            self.home.set_status(text, ok=False)
            if self.tray is not None:
                self.tray.showMessage("浮帧 PinFrame", text)
            return
        started = svc.translate(img, (0, 0, img.width(), img.height()),
                                target=self._translation_target())
        if not started:
            self.home.set_status("上一次翻译还没结束，稍等一下", ok=False)
            if self.tray is not None:
                self.tray.showMessage("浮帧 PinFrame", "上一次翻译还没结束，稍等一下")
        else:
            self.home.set_status("正在翻译贴图…")

    def _on_clipboard_translate_status(self, message: str) -> None:
        self.home.set_status(message)

    def _on_clipboard_translate_failed(self, message: str) -> None:
        text = "翻译失败：%s" % str(message)[:60]
        self.home.set_status(text, ok=False)
        if self.tray is not None:
            self.tray.showMessage("浮帧 PinFrame", text)

    # ---------------------------------------------------------- 关于
    def translate_available(self) -> tuple[bool, str]:
        """翻译链路是否就绪（找不到 Screen Translator 时返回原因）。"""
        try:
            return TranslateService().available()
        except Exception as exc:               # noqa: BLE001 - 只用来显示状态
            return False, str(exc) or exc.__class__.__name__

    def show_about(self) -> None:
        try:
            import PySide6
            pyside = PySide6.__version__
        except Exception:                      # noqa: BLE001
            pyside = "?"
        ready, why = self.translate_available()
        lines = [
            "浮帧 PinFrame %s" % config.VERSION,
            "",
            "Python %s" % sys.version.split()[0],
            "PySide6 %s" % pyside,
            "翻译链路：%s" % ("可用" if ready else "不可用 — " + str(why)[:80]),
            "配置文件：%s" % config.config_path(),
            "开机自启：%s" % ("已启用" if self.is_autostart_enabled() else "未启用"),
        ]
        QMessageBox.about(self.home, "关于 浮帧 PinFrame", "\n".join(lines))

    # ---------------------------------------------------------- 截图
    def start_snip(self) -> None:
        if self.session is not None:
            return
        was_visible = self.home.isVisible()
        self.home.hide()
        QTimer.singleShot(80, lambda: self._open_session(was_visible))

    def _open_session(self, restore_home: bool) -> None:
        if self.session is not None:
            return
        self.session = SnipSession(
            on_finish=lambda: self._session_finished(restore_home),
            on_pin=self.create_pin,
            on_translate=self.create_translate_window,
        )
        self.session.start()

    def _session_finished(self, restore_home: bool) -> None:
        self.session = None
        if restore_home:
            self.home.show()
            self.home.raise_()

    def create_pin(self, image: QImage, pos, logical_size) -> None:
        win = PinWindow(image, (logical_size.width(), logical_size.height()), pos,
                        on_translate=self.translate_pin_image,
                        on_hide=self._on_pin_hidden,
                        on_changed=self._pin_changed)
        win._created_ts = time.time()      # 超限淘汰时按它判「谁最旧」
        self.pins.append(win)
        win.destroyed.connect(lambda *_: self._forget(win))
        self._schedule_pin_save()          # 新贴图尽快落盘（含 png），别等下次交互
        self._enforce_active_limit()       # 选区钉图也计入活跃上限

    def create_translate_window(self, blocks) -> None:
        """翻译完成 → 弹一个可拖动 / 可缩放的译文窗口。"""
        if not blocks:
            return
        anchor = None
        try:
            sel = getattr(self.session, "selection", None)
            if sel is not None:
                anchor = QPoint(int(sel.left()), int(sel.bottom()) + 18)
        except Exception:  # noqa: BLE001 - 定位失败就用默认位置
            anchor = None
        win = TranslateWindow(blocks, anchor)
        self.translate_windows.append(win)
        win.destroyed.connect(lambda *_: self._forget_translate(win))

    def _forget_translate(self, win) -> None:
        if win in self.translate_windows:
            self.translate_windows.remove(win)

    def _forget(self, win) -> None:
        if win in self.pins:
            self.pins.remove(win)
        # 真正销毁的窗口也要从隐藏栈摘掉，否则之后恢复会操作已销毁对象
        hidden = getattr(self, "hidden_pins", None) or []
        if win in hidden:
            self.hidden_pins.remove(win)
        self._schedule_pin_save()          # 列表变了，索引要跟着少一条

    def _on_pin_hidden(self, win) -> None:
        """贴图被隐藏：移出活跃列表，进隐藏栈；超上限就真正销毁最旧的。"""
        if win in self.pins:
            self.pins.remove(win)
        if win not in self.hidden_pins:
            self.hidden_pins.append(win)
        while len(self.hidden_pins) > getattr(self, "max_hidden_pins", 20):
            oldest = self.hidden_pins.pop(0)
            try:
                oldest.destroy_pin()
            except Exception:              # noqa: BLE001 - 销毁失败不能影响贴图
                log.debug("销毁超限贴图失败", exc_info=True)
        self._refresh_tray()
        self._schedule_pin_save()          # 隐藏 / 淘汰都改变了持久化状态

    def restore_hidden_pins(self) -> None:
        """托盘「显示全部隐藏贴图」：把隐藏栈全部恢复，并重新计入活跃列表。"""
        if not self.hidden_pins:
            self.home.set_status("没有隐藏的贴图")
            return
        restored = list(self.hidden_pins)
        self.hidden_pins.clear()
        for win in restored:
            try:
                win.restore_pin()
                self.pins.append(win)
            except Exception:              # noqa: BLE001
                log.debug("恢复贴图失败", exc_info=True)
        self._refresh_tray()
        self.home.set_status("已恢复 %d 张贴图" % len(restored))
        self._schedule_pin_save()          # 它们已经不在隐藏栈里了

    def _clipboard_image(self) -> QImage:
        """从剪贴板取图：先试位图，再试文件路径（CF_HDROP），取不到就返回空图。

        只认 ``clipboard().image()`` 会漏掉「在资源管理器里复制图片文件」这一最
        常见的操作 —— 那时剪贴板里放的是文件路径而不是像素，``image()`` 返回
        空图，贴图动作就会静默失败。
        """
        cb = QGuiApplication.clipboard()
        img = cb.image()
        if not img.isNull():
            return img
        mime = cb.mimeData()
        if mime is not None and mime.hasUrls():
            for url in mime.urls():
                if not url.isLocalFile():
                    continue
                path = url.toLocalFile()
                if not path:
                    continue
                loaded = QImage(path)
                if not loaded.isNull():
                    return loaded
        return QImage()

    @staticmethod
    def _dpr_for(pos: QPoint) -> float:
        """光标所在屏幕的设备像素比，拿不到就按 1.0 处理。"""
        screen = None
        try:
            screen = QGuiApplication.screenAt(pos)
        except Exception:              # noqa: BLE001 - 旧版本没有 screenAt
            screen = None
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        dpr = float(screen.devicePixelRatio() or 1.0) if screen is not None else 1.0
        return dpr if dpr > 0 else 1.0

    @staticmethod
    def _image_signature(img) -> tuple:
        """图片内容签名：尺寸 + 像素哈希，用于判断「是不是同一张图」。"""
        try:
            import hashlib
            raw = img.constBits()
            data = bytes(raw) if raw is not None else b""
            return (img.width(), img.height(), hashlib.md5(data).hexdigest())
        except Exception:                  # noqa: BLE001 - 取不到签名就退化成尺寸比较
            log.debug("计算图片签名失败", exc_info=True)
            return (img.width(), img.height(), None)

    def _avoid_overlap(self, pos, w: int, h: int, bounds=None):
        """在 ``bounds``（屏幕可用区）内找一块不和已有贴图重叠的位置。

        先沿右下错开，再沿左上回退；全都不行就退回 ``pos``。
        必须和屏幕收口一起做 —— 只往一个方向推、推完再收口，
        对接近可用区上限的大图会被钳回原位，等于没错开。
        """
        try:
            step = 24
            base_x, base_y = int(pos.x()), int(pos.y())
            offsets = [(0, 0)]
            for i in range(1, 9):
                offsets.append((step * i, step * i))
            for i in range(1, 9):
                offsets.append((-step * i, -step * i))
            # 24px 阶梯只对小图有效：大图要拉开一个自身尺寸才可能不重叠
            px, py = int(w) + 16, int(h) + 16
            offsets += [(px, 0), (-px, 0), (0, py), (0, -py),
                        (px, py), (-px, -py), (px, -py), (-px, py)]
            best = None
            best_area = None
            for dx, dy in offsets:
                x, y = base_x + dx, base_y + dy
                if bounds is not None:
                    x = max(bounds.left(), min(x, bounds.right() - int(w) + 1))
                    y = max(bounds.top(), min(y, bounds.bottom() - int(h) + 1))
                rect = QRect(x, y, int(w), int(h))
                if not any(rect.intersects(pin.geometry()) for pin in self.pins):
                    return QPoint(x, y)
                # 全部候选都被占时记下重叠面积最小的一个，别直接退回原位
                try:
                    area = 0
                    for pin in self.pins:
                        inter = rect.intersected(pin.geometry())
                        area += inter.width() * inter.height()
                    if best_area is None or area < best_area:
                        best_area, best = area, (x, y)
                except Exception:          # noqa: BLE001 - 面积算不出来就跳过该候选
                    log.debug("贴图重叠面积计算失败", exc_info=True)
            if best is not None:
                return QPoint(best[0], best[1])
            # 全部候选都被占用时退回起点 —— 但起点仍要收口到可用区内，
            # 否则窗口会整个甩到屏幕外（旧逻辑的收口在调用方，这里必须自己兜住）
            fx, fy = base_x, base_y
            if bounds is not None:
                fx = max(bounds.left(), min(fx, bounds.right() - int(w) + 1))
                fy = max(bounds.top(), min(fy, bounds.bottom() - int(h) + 1))
            return QPoint(fx, fy)
        except Exception:                  # noqa: BLE001 - 布局失败就用原位置
            log.debug("贴图错位计算失败", exc_info=True)
            return pos

    def pin_clipboard(self) -> None:
        """贴图（F3）：剪贴板是新图就贴它；没变或为空就按历史轮换往前翻。

        四条分支的顺序（顺序就是语义，不要调换）：

        1. 剪贴板是**新图**（签名与上次直贴的不同）→ 正常贴 + 记进历史；
        2. 剪贴板**没变 / 为空** → 从历史里取下一张（往回翻、翻到头循环）；
        3. 历史也为空 → 退回旧的「恢复隐藏栈」逻辑；
        4. 全都没有 → 状态栏 + 托盘气泡提示，不留静默早退。
        """
        img = self._clipboard_image()
        sig = None if img.isNull() else self._image_signature(img)

        # ① 剪贴板是新图：正常贴，并重置轮换指针（换新图就从头开始翻）
        if not img.isNull() and sig != getattr(self, "_last_pin_sig", None):
            win = self._create_pin_window(img)
            if win is None:
                # 建窗失败：不改 _last_pin_*，下次按 F3 还会再试同一张
                log.warning("贴图：剪贴板图建窗失败 %sx%s", img.width(), img.height())
                return
            self._enforce_active_limit()   # 活跃贴图有上限，超了把最旧的收进隐藏栈
            self._last_pin_win = win
            self._last_pin_sig = sig
            self._pin_history_cursor = None
            log.info("贴图：剪贴板新图 → pin_id=%s（%sx%s 物理）",
                     win.pin_id, img.width(), img.height())
            return

        # ② 剪贴板没变或为空：走历史轮换（历史 = 磁盘记录 + 本会话窗口）
        step = self._history_step()
        if step is not None:
            rec, hist_img = step
            win = self._create_pin_window(hist_img)
            if win is not None:
                self._enforce_active_limit()  # 历史轮换同样受上限约束
                # 这里**不写** _last_pin_sig / _last_pin_win：它们只代表
                # 「剪贴板贴出来的那张」，历史图写进去会让下次误判成「剪贴板变新了」。
                pin_id = rec.get("pin_id")
                log.info("贴图：历史轮换 → %s（新窗 pin_id=%s，%sx%s 物理，指针=%s）",
                         pin_id, win.pin_id, hist_img.width(), hist_img.height(),
                         self._pin_history_cursor)
                self.home.set_status("已贴出历史贴图 %s" % (pin_id or "?"))
                return
            log.warning("贴图：历史记录 %s 的图建窗失败，继续往下走", rec.get("pin_id"))

        # ③ 历史也没有 → 退回隐藏栈（显式恢复还可以用托盘菜单）
        if getattr(self, "hidden_pins", None):
            win = self.hidden_pins.pop()
            self.pins.append(win)
            win.restore_pin()
            self._refresh_tray()
            self.home.set_status("已恢复上次关闭的贴图")
            log.info("贴图：剪贴板没换图、历史轮换已翻完，恢复隐藏贴图 pin_id=%s",
                     getattr(win, "pin_id", "?"))
            self._schedule_pin_save()
            return

        # ④ 什么都没有 → 提示（--minimized 下 home 是隐藏的，必须带托盘气泡）
        msg = ("没有可贴的图：剪贴板里没有图片，历史里也还没有贴过图"
               "（先复制一张图片，或在画图里 Ctrl+A、Ctrl+C 再按 F3）")
        self.home.set_status(msg, ok=False)
        if getattr(self, "tray", None) is not None:
            self.tray.showMessage("浮帧 PinFrame", msg)
        log.warning("贴图：剪贴板无图、历史为空，已放弃")

    # --------------------------------------------------------- 贴图建窗
    def _create_pin_window(self, img):
        """为 ``img`` 在当前光标处建一个贴图窗口（建窗流程的唯一实现）。

        剪贴板直贴与历史轮换都调它 —— DPR 换算、95% 限幅、与已有贴图错开、
        ``PinWindow`` 参数、``_created_ts``、``destroyed`` 连接、落盘排期
        只写一份，两条分支才不会因为各抄一遍而漏参数。

        返回新建的窗口；``img`` 为空或建窗失败返回 ``None``。
        **不碰** ``_last_pin_win`` / ``_last_pin_sig``：那两个只代表
        「剪贴板贴出来的那张」，历史轮换不该改写它们。
        """
        if img is None or img.isNull():
            log.warning("贴图：建窗收到空图，跳过")
            return None
        try:
            cursor = QCursor.pos()
            screen_dpr = self._dpr_for(cursor)
            # QImage 自带 DPR 时以它为准（否则会双重缩放）；剪贴板位图通常标注为 1.0，
            # 此时内容其实是屏幕物理像素，要用屏幕 DPR 换算成逻辑尺寸。
            img_dpr = float(img.devicePixelRatio() or 1.0)
            dpr = img_dpr if img_dpr > 1.0 else screen_dpr
            # QImage 的尺寸是设备像素，PinWindow 要的是逻辑像素
            logical_w = max(1, int(round(img.width() / dpr)))
            logical_h = max(1, int(round(img.height() / dpr)))
            screen = None
            try:
                screen = QGuiApplication.screenAt(cursor)
            except Exception:              # noqa: BLE001
                screen = None
            if screen is None:
                screen = QGuiApplication.primaryScreen()
            if screen is not None:
                avail = screen.availableGeometry()
                # 超过屏幕可用区 95% 的图等比缩小，避免「窗口比屏幕还大」看不见全貌
                max_w = max(1, int(avail.width() * 0.95))
                max_h = max(1, int(avail.height() * 0.95))
                ratio = min(1.0, max_w / float(logical_w), max_h / float(logical_h))
                if ratio < 1.0:
                    logical_w = max(1, int(round(logical_w * ratio)))
                    logical_h = max(1, int(round(logical_h * ratio)))
                # 和已有贴图重叠就错开，同时把起点收口到可用区内（错开与收口必须一起做：
                # 单向往一个方向推、推完再收口，大图会被钳回原位，等于没错开）
                cursor = self._avoid_overlap(cursor, logical_w, logical_h, avail)
            else:
                # 拿不到屏幕信息时也要错开，避免和已有贴图完全重叠
                cursor = self._avoid_overlap(cursor, logical_w, logical_h, None)
            log.info(
                "贴图：建窗 img %sx%s 物理 / screen_dpr=%.2f img_dpr=%.2f dpr=%.2f / "
                "窗口 %sx%s 逻辑 @ (%s,%s)",
                img.width(), img.height(), screen_dpr, img_dpr, dpr,
                logical_w, logical_h, cursor.x(), cursor.y(),
            )
            win = PinWindow(img, (logical_w, logical_h), cursor,
                            on_translate=self.translate_pin_image,
                            on_hide=self._on_pin_hidden,
                            on_changed=self._pin_changed)
            win._created_ts = time.time()      # 超限淘汰时按它判「谁最旧」
            self.pins.append(win)
            win.destroyed.connect(lambda *_, w=win: self._forget(w))
            self._schedule_pin_save()          # 新贴图尽快落盘（含 png）
            return win
        except Exception:                  # noqa: BLE001 - 建窗失败不能拖垮程序
            log.warning("贴图：建窗失败 %sx%s", img.width(), img.height(), exc_info=True)
            return None

    def _enforce_active_limit(self) -> None:
        """活跃贴图超过上限时，把最旧的收进隐藏栈（不销毁，仍可恢复）。"""
        try:
            limit = int(getattr(self, "max_active_pins", 20) or 20)
            while len(self.pins) > limit:
                oldest = self.pins[0]
                oldest.hide_pin()          # 会触发 _on_pin_hidden，从 pins 移入 hidden_pins
                if oldest in self.pins:    # 兜底：万一没移走就强制摘掉，避免死循环
                    self.pins.remove(oldest)
                    if oldest not in self.hidden_pins:
                        self.hidden_pins.append(oldest)
                log.info("贴图：活跃数超过 %d，已把最旧的一张收进隐藏栈", limit)
        except Exception:                  # noqa: BLE001 - 清理失败不能影响贴图
            log.debug("活跃贴图上限清理失败", exc_info=True)

    # --------------------------------------------------------- 贴图历史
    def _pin_history(self) -> list:
        """可轮换的贴图历史：磁盘记录 + 本次会话窗口，按 pin_id 去重、按 ts 升序。

        去重时**以本次会话的窗口记录为准**（窗口里的状态更新：位置 / 缩放 /
        是否隐藏都比磁盘上的新）。索引读不出来（``ok is False``）时只丢磁盘那
        一半，历史退化成纯内存 —— 但绝不因为读失败去删任何东西。
        """
        try:
            records, ok = pin_store.load_pins()
            if not ok:
                # 读不出来 ≠ 没有贴图：不能据此清理磁盘，只能不把它算进历史
                log.warning("贴图历史：索引不可用，本次只按内存里的贴图轮换")
                records = []
            merged: dict[str, dict] = {}
            for rec in records or []:
                if not isinstance(rec, dict):
                    continue
                pin_id = str(rec.get("pin_id") or "")
                if pin_id:
                    merged[pin_id] = dict(rec)
            for win in self._iter_pin_windows():
                rec = self._pin_record(win)
                if rec is None:
                    continue
                merged[str(rec["pin_id"])] = rec   # 会话内的更新，覆盖磁盘那条
            out = list(merged.values())
            out.sort(key=lambda r: float(r.get("ts") or 0.0))
            log.debug("贴图历史：磁盘 %d 条 + 会话窗口合并后 %d 条",
                      len(records or []), len(out))
            return out
        except Exception:                  # noqa: BLE001 - 历史取不到就按空处理
            log.warning("贴图历史：读取失败，按空历史处理", exc_info=True)
            return []

    def _history_step(self):
        """取历史里的下一张（往回翻，到 oldest 后回到最新）。无历史返回 None。

        指针语义：``None`` 或越界 → 从**最新**（``len-1``）开始；否则
        ``cursor -= 1``，减到 0 以下回绕到 ``len-1``（循环轮换）。
        返回 ``(rec, img)``；取不到图的记录会被跳过（最多试 ``len`` 次）。
        """
        try:
            history = self._pin_history()
            total = len(history)
            if not total:
                self._pin_history_cursor = None
                log.info("贴图历史：空（磁盘和本次会话都没有贴图）")
                return None
            cursor = getattr(self, "_pin_history_cursor", None)
            if cursor is None or not (0 <= int(cursor) < total):
                cursor = total - 1         # 还没开始翻 / 指针失效 → 从最新开始
            else:
                cursor = int(cursor) - 1   # 继续往前翻
                if cursor < 0:
                    cursor = total - 1     # 翻到 oldest 之后回到最新
            for _ in range(total):
                rec = history[cursor]
                img = self._pin_image_from_record(rec)
                if img is not None and not img.isNull():
                    self._pin_history_cursor = cursor
                    return rec, img
                log.warning("贴图历史：%s 取不到图片，继续往前翻", rec.get("pin_id"))
                cursor -= 1
                if cursor < 0:
                    cursor = total - 1
            # 全都取不到图：指针停在最后试过的那条，下次从它再往前翻
            self._pin_history_cursor = cursor
            log.warning("贴图历史：%d 条记录都取不到图片", total)
            return None
        except Exception:                  # noqa: BLE001 - 轮换失败按没有历史处理
            log.warning("贴图历史：轮换失败", exc_info=True)
            return None

    def _pin_image_from_record(self, rec):
        """从记录取回 QImage（优先磁盘 png；缺了就用内存里同 pin_id 的窗口图）。"""
        try:
            if not isinstance(rec, dict):
                return None
            pin_id = str(rec.get("pin_id") or "")
            if not pin_id:
                return None
            img = pin_store.load_image(pin_id)
            if img is not None and not img.isNull():
                return img
            for win in self._iter_pin_windows():
                if str(getattr(win, "pin_id", "") or "") == pin_id:
                    win_img = getattr(win, "image", None)
                    if win_img is not None and not win_img.isNull():
                        return win_img
            log.debug("贴图历史：%s 既没有 png 也没有内存窗口图", pin_id)
            return None
        except Exception:                  # noqa: BLE001 - 单条取不到就跳过
            log.warning("贴图历史：取图失败 %s", (rec or {}).get("pin_id"), exc_info=True)
            return None

    # ------------------------------------------------------ 贴图持久化
    def _pin_changed(self, win=None) -> None:
        """贴图状态变了（拖动 / 缩放 / 隐藏 / 恢复）：排一次防抖落盘。"""
        self._schedule_pin_save()

    def _iter_pin_windows(self):
        """活跃 + 隐藏的全部贴图窗口（只读快照，遍历中列表被改也不会炸）。"""
        for win in list(getattr(self, "pins", None) or []):
            yield win
        for win in list(getattr(self, "hidden_pins", None) or []):
            yield win

    def _pin_record(self, win) -> dict | None:
        """单个贴图窗口的可持久化记录（含 ts）；取不到就返回 None。"""
        try:
            rec = dict(win.state())
            pin_id = str(rec.get("pin_id") or "")
            if not pin_id:
                return None
            rec["pin_id"] = pin_id
            # ts 只在创建 / 恢复时写一次，用来在超限时判定「谁最旧」
            rec["ts"] = float(getattr(win, "_created_ts", 0.0) or 0.0)
            return rec
        except Exception:                  # noqa: BLE001 - 单张取不到就跳过
            log.debug("读取贴图状态失败", exc_info=True)
            return None

    def _all_pin_records(self) -> list:
        """活跃 + 隐藏的全部贴图记录（含 ts）。"""
        records, seen = [], set()
        for win in self._iter_pin_windows():
            rec = self._pin_record(win)
            if rec is None or rec["pin_id"] in seen:
                continue
            seen.add(rec["pin_id"])
            records.append(rec)
        return records

    def _schedule_pin_save(self) -> None:
        """防抖 500ms 后落盘（重复调用只重置定时器）。"""
        if getattr(self, "_quitting", False):
            return                         # 退出收尾已自己落过盘，别再排定时器
        try:
            timer = getattr(self, "_pin_save_timer", None)
            if timer is None:
                timer = QTimer(self.app)
                timer.setSingleShot(True)
                timer.setInterval(PIN_SAVE_DELAY_MS)
                timer.timeout.connect(self._save_pins_now)
                self._pin_save_timer = timer
            timer.start()                  # start() 会重置已在跑的定时器
        except Exception:                  # noqa: BLE001 - 排不上就下次再说
            log.debug("安排贴图落盘失败", exc_info=True)

    def _save_pins_now(self) -> None:
        """立即落盘：写 index.json + 缺失的 png + 清掉没人引用的孤儿 png。

        png **只在缺失时才写**：每 500 ms 重写一张几 MB 的截图完全是浪费，
        而且磁盘 IO 会拖慢拖动的手感。

        孤儿清理**每次都跑**（不是每 N 次）：防抖 500 ms 意味着最多 2 次/秒，
        而 ``os.listdir`` 在 ≤ ``MAX_SAVED_PINS``(20) 个文件的目录上是微秒级；
        换来的是「贴图一被销毁 / 淘汰，它那张 png 最多 0.5 秒后就消失」，
        不需要维护任何计数器状态。两个前提：索引真的写成功了（否则盘上还是
        旧索引，旧索引引用的图不能删）、启动恢复已经走完。
        """
        try:
            records = self._all_pin_records()
            # 图片单独一轮：只补缺失的 png（存在的跳过，见上方说明）
            for win in self._iter_pin_windows():
                try:
                    pin_id = str(getattr(win, "pin_id", "") or "")
                    if pin_id and not pin_store.has_image(pin_id):
                        pin_store.save_image(pin_id, getattr(win, "image", None))
                except Exception:          # noqa: BLE001 - 单张图片失败不影响索引
                    log.debug("落盘贴图图片失败", exc_info=True)
            records = pin_store.prune(records, MAX_SAVED_PINS)
            if not pin_store.save_pins(records):
                return                     # 索引没写成功：别动盘上的 png
            if getattr(self, "_pins_restore_ok", False):
                pin_store.sweep_orphans([r.get("pin_id") for r in records])
        except Exception:                  # noqa: BLE001 - 落盘失败不能影响贴图
            log.warning("贴图落盘失败", exc_info=True)

    @staticmethod
    def _clamp_to_screen(pos, w: int, h: int):
        """把窗口左上角钳进所在屏幕的可用区（钳法和 :meth:`_avoid_overlap` 一致）。"""
        try:
            screen = None
            try:
                screen = QGuiApplication.screenAt(pos)
            except Exception:              # noqa: BLE001 - 旧版本没有 screenAt
                screen = None
            if screen is None:
                screen = QGuiApplication.primaryScreen()
            if screen is None:
                return pos
            g = screen.availableGeometry()
            x = max(g.left(), min(int(pos.x()), g.right() - int(w) + 1))
            y = max(g.top(), min(int(pos.y()), g.bottom() - int(h) + 1))
            return QPoint(x, y)
        except Exception:                  # noqa: BLE001 - 定位失败就用原点
            log.debug("贴图位置收口失败", exc_info=True)
            return pos

    def restore_pins_from_disk(self) -> None:
        """启动时恢复：读 index.json → 逐条重建 PinWindow，位置钳制到可视区。

        每条独立 try/except（一张图坏了不该带走其它贴图），整体再包一层
        try/except（恢复失败绝不能让程序起不来）。
        """
        try:
            records, ok = pin_store.load_pins()
            if not ok:
                # 索引损坏：records 是空的，但那是「读不出来」而不是「没有贴图」。
                # 此时绝不能把 _pins_restore_ok 置 True —— 否则 _save_pins_now 会
                # 拿空记录去 sweep_orphans，把盘上所有 png 当孤儿删掉（图片永久丢失）。
                self._pins_restore_ok = False
                log.warning("贴图索引损坏，已跳过恢复；为保护已有图片，"
                            "本次运行不会清理孤儿文件")
                return
            if not records:
                log.debug("没有可恢复的贴图")
                # 索引读成功且本来就是空的 → 内存里的集合就是权威的，
                # 允许后面清孤儿（否则「一张贴图都没有」这种最常见状态下永远不清）
                self._pins_restore_ok = True
                return
            restored = 0
            for rec in records:
                try:
                    img = pin_store.load_image(rec.get("pin_id"))
                    if img is None or img.isNull():
                        log.warning("贴图图片缺失，跳过：%s", rec.get("pin_id"))
                        continue
                    # 逻辑尺寸优先用记录里的 w/h（新格式，就是建窗时的 base_w/base_h，
                    # 最准确）；旧记录没有这两个键（读回来是 0）才退回「png 设备像素 /
                    # 所在屏 dpr」推算 —— 那条路只在建窗 dpr == 所在屏 dpr 时才对。
                    pos = QPoint(int(rec.get("x") or 0), int(rec.get("y") or 0))
                    rec_w = int(rec.get("w") or 0)
                    rec_h = int(rec.get("h") or 0)
                    if rec_w > 0 and rec_h > 0:
                        logical_w, logical_h = rec_w, rec_h
                    else:
                        dpr = self._dpr_for(pos)
                        logical_w = max(1, int(round(img.width() / dpr)))
                        logical_h = max(1, int(round(img.height() / dpr)))
                        log.debug("旧格式记录（无 w/h），按 png 像素/dpr 反推：%sx%s",
                                  logical_w, logical_h)
                    scale = float(rec.get("scale") or 1.0)
                    if scale <= 0:
                        scale = 1.0
                    win_w = max(1, int(round(logical_w * scale)))
                    win_h = max(1, int(round(logical_h * scale)))
                    pos = self._clamp_to_screen(pos, win_w, win_h)
                    is_hidden = bool(rec.get("hidden"))
                    win = PinWindow(img, (logical_w, logical_h), pos,
                                    on_translate=self.translate_pin_image,
                                    on_hide=self._on_pin_hidden,
                                    pin_id=rec.get("pin_id"),
                                    on_changed=self._pin_changed,
                                    visible=not is_hidden)
                    # PinWindow 只按 base 尺寸建窗，缩放要自己补回来
                    win.scale = scale
                    win.resize(win_w, win_h)
                    # 旋转 / 镜像必须在这里补：上面 win_w/win_h 是按「未旋转」算的，
                    # 旋转 90°/270° 后显示尺寸宽高互换，只能交给 set_transform 重算。
                    # 单条失败只记日志，不能挡住其它贴图恢复。
                    try:
                        win.set_transform(rec.get("rotation", 0),
                                          rec.get("flip_h", False),
                                          rec.get("flip_v", False))
                    except Exception:
                        log.debug("恢复贴图变换失败（%s）", rec.get("pin_id"),
                                  exc_info=True)
                    else:
                        # set_transform 可能改变了实际宽高，按真实尺寸再收口一次
                        # （未旋转时与原 clamp 等价，不会挪动位置）。
                        win.move(self._clamp_to_screen(win.pos(),
                                                       win.width(), win.height()))
                    win._created_ts = float(rec.get("ts") or 0.0) or time.time()
                    win.destroyed.connect(lambda *_, w=win: self._forget(w))
                    if is_hidden:
                        self.hidden_pins.append(win)
                    else:
                        self.pins.append(win)
                    restored += 1
                except Exception:          # noqa: BLE001 - 单条失败跳过继续
                    log.warning("恢复贴图失败：%s", rec.get("pin_id"), exc_info=True)
            self._refresh_tray()
            self._pins_restore_ok = True   # 恢复走完，内存集合已权威 → 可以清孤儿
            log.info("已恢复 %d 张贴图", restored)
            if restored:
                self.home.set_status("已恢复 %d 张贴图" % restored)
        except Exception:                  # noqa: BLE001 - 恢复失败不能让程序起不来
            log.warning("恢复贴图失败（忽略，按没有贴图继续启动）", exc_info=True)

    def _cleanup(self) -> None:
        self._quitting = True
        self._save_pins_now()              # 退出前把防抖里还没写的那次补上
        self.hotkeys.unregister_all()
        if getattr(self, "tray", None):
            self.tray.hide()


def run_screenshot(app: QApplication, controller: Controller, path: str, frames: int) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    if folder and not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
    controller.home.show()
    controller.home.raise_()
    state = {"frame": 0}

    def tick() -> None:
        state["frame"] += 1
        if state["frame"] < frames:
            return
        timer.stop()
        pm = controller.home.grab()
        if pm.isNull():
            pm = QPixmap(controller.home.size())
            pm.fill(Qt.GlobalColor.black)
        pm.save(path, "PNG")
        app.quit()

    timer = QTimer()
    timer.setInterval(16)
    timer.timeout.connect(tick)
    timer.start()


# ---------------------------------------------------------------- 启动流程
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="浮帧 PinFrame — 桌面截屏、悬浮贴图与选区翻译工具")
    parser.add_argument("--screenshot", metavar="FILE", help="保存主窗口截图后退出")
    parser.add_argument("--frames", type=int, default=120, help=argparse.SUPPRESS)
    parser.add_argument("--snip", action="store_true", help="启动后立刻截图")
    parser.add_argument("--minimized", action="store_true",
                        help="只进托盘，不显示主窗口（开机自启用它）")
    return parser


def should_start_minimized(controller: Controller, args) -> bool:
    """``--minimized`` 或设置里的「启动时最小化」任一为真就只进托盘。"""
    flag = bool(getattr(args, "minimized", False))
    return flag or bool(controller.cfg.get("start_minimized"))


def show_startup_window(controller: Controller, *, minimized: bool,
                        snip: bool = False) -> None:
    """决定启动时要不要亮主窗口（单独抽出来，好让测试直接验证）。"""
    if not minimized:
        controller.home.show()
        controller.home.raise_()
        controller.home.activateWindow()
    elif getattr(controller, "tray", None) is not None:
        # 只进托盘时给一次可见反馈，否则用户双击后会觉得「什么都没发生」
        controller.tray.showMessage(
            "浮帧 PinFrame",
            "已在后台运行 · %s 截图 · %s 贴图"
            % (controller.snip_label, controller.pin_label),
        )
    if snip:
        QTimer.singleShot(150, controller.start_snip)


SINGLE_INSTANCE_KEY = "PinFrame-single-instance"


def acquire_single_instance(app: QApplication) -> tuple[bool, object]:
    """保证只有一个实例在跑。

    返回 ``(is_first, server)``：

    * ``is_first=True`` —— 本进程是唯一实例，``server`` 是监听对象（要保活，
      否则被 GC 掉连接就断了）；
    * ``is_first=False`` —— 已有一个实例在跑，本进程应该立刻 ``return 0``。
      走之前会给旧实例发一条 ``activate``，让它把主窗口亮出来。
    """
    try:
        from PySide6.QtNetwork import QLocalServer, QLocalSocket
    except Exception:                      # 没装 QtNetwork 就不做限制，别把程序搞挂
        return True, None

    probe = QLocalSocket()
    probe.connectToServer(SINGLE_INSTANCE_KEY)
    if probe.waitForConnected(300):
        # 授权对端抢前台：否则它弹出的托盘菜单会被 Windows 当成「非前台 popup」
        # 而自动消失（实测约 4.1 秒）
        try:
            ctypes.windll.user32.AllowSetForegroundWindow(-1)   # ASFW_ANY
        except Exception:                  # noqa: BLE001 - 拿不到权限只是菜单会早关
            log.debug("AllowSetForegroundWindow 失败", exc_info=True)
        probe.write(b"activate")
        probe.flush()
        probe.waitForBytesWritten(300)
        probe.disconnectFromServer()
        return False, None

    # 上次崩溃可能留下同名 socket（Linux）/ 命名管道（Windows），先清掉
    QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
    server = QLocalServer(app)
    if not server.listen(SINGLE_INSTANCE_KEY):
        return True, None                  # 监听失败就退化，不要因为锁失败起不来

    def _on_activate() -> None:
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.readyRead.connect(conn.deleteLater)
            conn.disconnected.connect(conn.deleteLater)
        controller = getattr(app, "_controller", None)
        if controller is not None:
            try:
                controller.show_tray_menu()
            except Exception:              # noqa: BLE001 - 激活失败也不能崩
                pass

    server.newConnection.connect(_on_activate)
    return True, server


#: 主日志系统自己失败时的留痕文件（pythonw / 打包版没有控制台，只能落文件）
LOG_SETUP_ERROR_FILE = "pinframe-log-setup-error.txt"


def _dump_log_setup_error(stage: str) -> str:
    """把 ``setup_file_logging`` 吞掉的异常写到 ``%TEMP%``，返回落点（写不了返回 ""）。

    必须在 ``except`` 里面调（用的是 ``traceback.format_exc()``）——日志系统本身
    挂了的时候，这是唯一还能说话的地方，静默 pass 等于把根因一起埋掉。
    """
    try:
        path = os.path.join(tempfile.gettempdir(), LOG_SETUP_ERROR_FILE)
        with open(path, "a", encoding="utf-8") as fp:
            fp.write("\n==== %s %s ====\n%s\n"
                     % (time.strftime("%Y-%m-%d %H:%M:%S"), stage,
                        traceback.format_exc()))
        return path
    except Exception:                      # noqa: BLE001 - 连 TEMP 都写不了就放弃
        return ""


def _log_dir_candidates() -> list[str]:
    """日志目录候选：配置目录优先，失败时退到 ``LOCALAPPDATA\\PinFrame\\logs``。"""
    out: list[str] = []
    try:
        out.append(os.path.join(config.config_dir(), "logs"))
    except Exception:                      # noqa: BLE001 - 算不出目录就只用兜底项
        _dump_log_setup_error("config.config_dir() 失败")
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if base:
        fallback = os.path.join(base, "PinFrame", "logs")
        if fallback not in out:
            out.append(fallback)
    return out


def setup_file_logging() -> None:
    """pythonw 无控制台：把日志落到 ``%APPDATA%\\PinFrame\\logs\\app.log``。

    没有这一步，热键回调抛的异常、静默早退全都不留痕，排查时只能靠猜。
    任何失败都不阻断启动；但每个失败都会追加进
    ``%TEMP%\\pinframe-log-setup-error.txt``（带 traceback），配一个备用目录。
    """

    def _hook(exc_type, exc, tb) -> None:
        logging.getLogger("pinframe").error(
            "未捕获异常", exc_info=(exc_type, exc, tb))

    sys.excepthook = _hook

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    have_handler = any(isinstance(h, logging.FileHandler) for h in root.handlers)

    for log_dir in _log_dir_candidates():
        try:
            os.makedirs(log_dir, exist_ok=True)
            path = os.path.join(log_dir, "app.log")
            if not have_handler:
                handler = logging.FileHandler(path, encoding="utf-8")
                handler.setFormatter(logging.Formatter(
                    "%(asctime)s %(levelname)s %(name)s: %(message)s"))
                root.addHandler(handler)
                have_handler = True
        except Exception:                  # noqa: BLE001 - 换下一个候选目录
            _dump_log_setup_error("建立日志失败：%s" % log_dir)
            continue
        logging.getLogger(__name__).info(
            "文件日志已启用：%s（frozen=%s, executable=%s）",
            path, bool(getattr(sys, "frozen", False)), sys.executable)
        return

    _dump_log_setup_error("所有日志目录都不可用")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeMenuBar, False)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("浮帧 PinFrame")
    app.setApplicationDisplayName("浮帧 PinFrame")
    app.setFont(T.ui_font())
    app.setQuitOnLastWindowClosed(False)

    config.migrate_legacy_appdata()
    setup_file_logging()

    is_first, _server = acquire_single_instance(app)
    if not is_first:
        return 0

    controller = Controller(app)
    app._controller = controller
    if args.screenshot:
        run_screenshot(app, controller, args.screenshot, max(1, args.frames))
    else:
        show_startup_window(controller,
                            minimized=should_start_minimized(controller, args),
                            snip=args.snip)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
