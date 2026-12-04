"""主窗口：顶部 10 个内嵌标签（截图 + 9 个设置页），底部状态栏。

为什么变成这样
-------------
以前是「小面板 + 点设置弹一个独立对话框」。用户要的是**首页进去就直接看到常规 /
界面 / 截屏这些字段**，所以这里把设置页的 9 个页面直接当标签挂在主窗口上
（见 :mod:`settings_pages`），不再有第二个窗口。

结构::

    ┌────────────────────────────────────────────┐
    │ [截图][常规][界面][截屏][贴图][输出] …  [恢复默认] │ ← QTabWidget
    ├────────────────────────────────────────────┤
    │  标签 0：截图面板（logo / 开始截图 / 热键 / 3 步说明）│
    │  标签 1–9：设置页                                  │
    ├────────────────────────────────────────────┤
    │ 状态栏（全局热键状态）                        │
    └────────────────────────────────────────────┘

标签 0 是「截图」卡片（浅色：白底 + 1px 灰边），标签 1–9 的页面内容在
``settings_pages.py`` 里，逐字照搬自 ``settings_dialog.py``。两处颜色都来自
:mod:`ui_theme` 的当前主题，不在这里写死。

对外接口（``main.Controller`` 用到的都在这儿，名字别改）
------------------------------------------------------
``snipRequested`` / ``pinRequested`` / ``settingsRequested`` / ``closed`` 四个信号、
``set_status()`` / ``set_keys()``、``tabs``、``settings_pages``、``settings_owner``，
以及 ``show_settings_tab()``（托盘「设置…」用它切到「常规」）。

``settings_btn`` 还留着（``text()`` / ``click()`` 照旧），但已经**不在布局里、
不可见** —— 设置就是主标签栏那 9 页，底栏那个按钮是多余的。
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMainWindow, QPushButton,
                               QTabWidget, QVBoxLayout, QWidget)

import ui_theme as T
from settings_pages import PAGE_NAMES, SettingsPages

#: 「设置」按钮 / 托盘「设置…」落在哪个标签上（索引 1 = 常规）
DEFAULT_SETTINGS_PAGE = "常规"


class HeroCard(QWidget):
    """「按 F1 截取屏幕上的任意区域」那块卡片。

    浅色主题下是**纯白卡片 + 1px 灰边**（参照 Snipaste 首选项），深色主题仍是
    原来的蓝灰渐变，两端色同色即为纯色填充 —— 一份代码两套观感。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(104)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, 10, 10)
        grad = QLinearGradient(r.topLeft(), r.bottomRight())
        grad.setColorAt(0.0, T.HERO_FROM)
        grad.setColorAt(1.0, T.HERO_TO)
        p.fillPath(path, grad)
        p.setPen(QPen(T.HERO_BORDER, 1))
        p.drawPath(path)


class CapturePanel(QWidget):
    """标签 0「截图」：原来整个 home.py 的内容，一个字节的排版都没动。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("capturePanel")
        self._build()

    # ------------------------------------------------------------------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 14)
        root.setSpacing(14)

        # header ---------------------------------------------------------
        head = QHBoxLayout()
        head.setSpacing(12)
        logo = QLabel(self)
        logo.setPixmap(T.make_icon("mark", T.ACCENT, 26).pixmap(30, 30))
        logo.setFixedSize(44, 44)
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setStyleSheet("background: %s; border-radius: 10px;"
                           % T.hex_color("SECONDARY_BG"))
        head.addWidget(logo)

        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("截图贴图", self)
        title.setFont(T.ui_font(T.BASE_FONT_PX + 7, True))
        title.setStyleSheet("color: %s; background: transparent;" % T.hex_color("TEXT"))
        sub = QLabel("截屏 · 标注 · 贴到屏幕上", self)
        sub.setFont(T.ui_font(T.BASE_FONT_PX - 2))
        sub.setStyleSheet("color: %s;" % T.hex_color("MUTED"))
        titles.addWidget(title)
        titles.addWidget(sub)
        head.addLayout(titles)
        head.addStretch(1)
        root.addLayout(head)

        # hero -----------------------------------------------------------
        card = HeroCard(self)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 14, 18, 14)
        card_layout.setSpacing(10)
        self.hint_label = QLabel("按 F1 截取屏幕上的任意区域", card)
        self.hint_label.setFont(T.ui_font(T.BASE_FONT_PX - 1))
        self.hint_label.setStyleSheet(
            "color: %s; background: transparent;" % T.hex_color("HINT_TEXT"))
        card_layout.addWidget(self.hint_label)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.snip_btn = QPushButton("开始截图", card)
        self.snip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.snip_btn.setFixedHeight(38)
        self.snip_btn.setFont(T.ui_font(T.BASE_FONT_PX, True))
        self.snip_btn.setStyleSheet(
            "QPushButton {{ background: {0}; color: {1}; border: none;"
            " border-radius: 7px; padding: 0 22px; }}"
            "QPushButton:hover {{ background: {2}; }}"
            "QPushButton:pressed {{ background: {3}; }}".format(
                T.hex_color("ACCENT"), T.hex_color("SNAP_TEXT"),
                T.hex_color("PRIMARY_HOVER"), T.hex_color("PRIMARY_PRESSED")))
        row.addWidget(self.snip_btn)

        self.key_chip = QLabel("F1", card)
        self.key_chip.setFont(T.ui_font(T.BASE_FONT_PX - 2, True))
        self.key_chip.setStyleSheet(
            "color: %s; background: %s; border: 1px solid %s;"
            " border-radius: 5px; padding: 5px 10px;"
            % (T.hex_color("CHIP_TEXT"), T.hex_color("CHIP_BG"),
               T.hex_color("CHIP_BORDER")))
        row.addWidget(self.key_chip)
        row.addStretch(1)
        card_layout.addLayout(row)
        root.addWidget(card)

        # secondary action ----------------------------------------------
        self.pin_btn = QPushButton("贴图（把剪贴板里的图片贴到屏幕上）", self)
        self.pin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pin_btn.setFixedHeight(36)
        self.pin_btn.setFont(T.ui_font(T.BASE_FONT_PX - 2))
        self.pin_btn.setStyleSheet(
            "QPushButton {{ background: {0}; color: {1}; border: 1px solid {2};"
            " border-radius: 7px; padding: 0 14px; text-align: left; }}"
            "QPushButton:hover {{ background: {3}; border-color: {4}; }}".format(
                T.hex_color("SECONDARY_BG"), T.hex_color("TEXT"),
                T.hex_color("SECONDARY_BORDER"), T.hex_color("SECONDARY_HOVER_BG"),
                T.hex_color("ACCENT")))
        root.addWidget(self.pin_btn)

        # what the three steps look like --------------------------------
        steps_box = QWidget(self)
        steps_layout = QVBoxLayout(steps_box)
        steps_layout.setContentsMargins(0, 2, 0, 2)
        steps_layout.setSpacing(7)
        for number, text in (
            ("1", "拖拽框选屏幕上的区域，实时显示尺寸与坐标"),
            ("2", "用矩形、椭圆、箭头、直线、铅笔、荧光笔、马赛克、文字标注"),
            ("3", "复制、保存 PNG，或把结果贴成置顶窗口"),
        ):
            line = QHBoxLayout()
            line.setSpacing(9)
            badge = QLabel(number, steps_box)
            badge.setFixedSize(17, 17)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setFont(T.ui_font(T.BASE_FONT_PX - 3, True))
            badge.setStyleSheet(
                "color: %s; background: %s; border-radius: 8px;"
                % (T.hex_color("BADGE_TEXT"), T.hex_color("BADGE_BG")))
            line.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
            label = QLabel(text, steps_box)
            label.setFont(T.ui_font(T.BASE_FONT_PX - 2))
            label.setStyleSheet("color: %s; background: transparent;"
                                % T.hex_color("STEP_TEXT"))
            label.setWordWrap(True)
            line.addWidget(label, 1)
            steps_layout.addLayout(line)
        root.addWidget(steps_box)

        # shortcuts ------------------------------------------------------
        tips = QLabel(
            "拖拽选区　·　Esc 取消　·　Enter 复制\n"
            "Ctrl+C 复制　·　Ctrl+S 保存 PNG　·　Ctrl+T 贴图", self)
        tips.setFont(T.ui_font(T.BASE_FONT_PX - 2))
        tips.setStyleSheet("color: %s; line-height: 150%%;" % T.hex_color("TIPS_TEXT"))
        root.addWidget(tips)

        root.addStretch(1)
        # 底栏：只剩状态文字。原来那个「设置」按钮已经删掉（设置就是主标签栏里的
        # 那 9 页），但对象本身留着：``home.settings_btn`` 还有调用方和验收脚本在用，
        # 这里只是**不进布局、不可见**，``text()`` / ``click()`` 都照旧能用。
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.setSpacing(8)
        self.status = QLabel("", self)
        self.status.setFont(T.ui_font(T.BASE_FONT_PX - 2))
        self.status.setStyleSheet("color: %s;" % T.hex_color("STATUS_TEXT"))
        self.status.setWordWrap(True)
        bottom.addWidget(self.status, 1)

        self.settings_btn = QPushButton("设置", self)
        self.settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_btn.setFixedSize(62, 26)
        self.settings_btn.setFont(T.ui_font(T.BASE_FONT_PX - 2))
        self.settings_btn.setToolTip("切到「常规」设置页：热键、保存位置、标注默认值、翻译")
        self.settings_btn.setStyleSheet(
            "QPushButton {{ background: {0}; color: {1}; border: 1px solid {2};"
            " border-radius: 6px; }}"
            "QPushButton:hover {{ background: {3}; border-color: {4}; }}".format(
                T.hex_color("SECONDARY_BG"), T.hex_color("TEXT_SOFT"),
                T.hex_color("SECONDARY_BORDER"), T.hex_color("SECONDARY_HOVER_BG"),
                T.hex_color("ACCENT")))
        self.settings_btn.hide()          # 不再显示，但对象留着（text()/click() 仍可用）
        root.addLayout(bottom)

    def set_status(self, text: str, ok: bool = True) -> None:
        self.status.setText(text)
        self.status.setStyleSheet(
            "color: %s;" % T.hex_color("STATUS_TEXT" if ok else "WARN"))

    def set_keys(self, snip_label: str, pin_label: str) -> None:
        self.key_chip.setText(snip_label)
        self.hint_label.setText("按 %s 截取屏幕上的任意区域" % snip_label)
        self.pin_btn.setText("贴图 %s（把剪贴板里的图片贴到屏幕上）" % pin_label)

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), T.CARD_BG)


class HomeWindow(QMainWindow):
    """主窗口：标签 0 = 截图面板，标签 1–9 = 9 个设置页。"""

    snipRequested = Signal()
    pinRequested = Signal()
    settingsRequested = Signal()
    closed = Signal()

    def __init__(self, values: dict | None = None):
        super().__init__()
        # 主题必须在建任何控件之前定下来：颜色的模块级常量（T.TEXT 之类）和三段 QSS
        # 都是 apply_configured_theme() 生成的，控件一旦建好就固化在旧值上。
        T.apply_configured_theme()
        self.setObjectName("homeWindow")
        self.setWindowTitle("截图贴图")
        self.setStyleSheet(T.inline_stylesheet())
        # 默认 687×535（照 Snipaste 首选项的窗口大小）；最小 640×500 —— 页面里还有
        # QScrollArea 兜底，窗口再矮也不会挤压控件。
        self.resize(687, 535)
        self.setMinimumSize(640, 500)
        self._build(values)

    # ------------------------------------------------------------------
    def _build(self, values: dict | None) -> None:
        central = QWidget(self)
        central.setObjectName("homeRoot")
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 10, 12, 6)
        root.setSpacing(0)

        self.tabs = QTabWidget(central)
        self.tabs.setObjectName("homeTabs")
        self.tabs.tabBar().setObjectName("mainTabBar")
        self.tabs.tabBar().setFont(T.ui_font(T.BASE_FONT_PX + 1))
        self.tabs.tabBar().setExpanding(False)
        self.tabs.tabBar().setDrawBase(False)

        # 标签 0：截图面板（原 home.py 的内容）
        self.capture_panel = CapturePanel(self.tabs)
        self.capture_panel.snip_btn.clicked.connect(self.snipRequested)
        self.capture_panel.pin_btn.clicked.connect(self.pinRequested)
        self.capture_panel.settings_btn.clicked.connect(self.settingsRequested)
        # 老代码/老测试里的 home.settings_btn / home.status 还能用
        self.settings_btn = self.capture_panel.settings_btn
        self.status = self.capture_panel.status
        self.tabs.addTab(self.capture_panel, "截图")

        # 标签 1–9：9 个设置页（方案 A —— 直接挂在主标签栏上，不嵌套第二层 QTabWidget）
        self.settings_owner = SettingsPages(values, self)
        if not T.theme_is_configured():
            # 配置里没写过主题 → 界面用的是新默认浅色，「界面」页的下拉框也调到浅色，
            # 免得它显示过期的「深色」并在下次保存时写回文件。
            self.settings_owner.set_theme_display(T.current_theme())
        self.settings_pages: dict[str, QWidget] = dict(self.settings_owner.pages)
        for name in PAGE_NAMES:
            self.tabs.addTab(self.settings_pages[name], name)

        # 标签栏右上角：随时可点的「恢复默认」
        self.reset_btn = self.settings_owner.reset_button()
        self.tabs.setCornerWidget(self.reset_btn, Qt.Corner.TopRightCorner)

        root.addWidget(self.tabs, 1)
        self.setCentralWidget(central)

        # 底部状态栏：全局热键状态（和截图面板里那一行同步显示）
        self.status_bar_label = QLabel("", self)
        self.status_bar_label.setFont(T.ui_font(T.BASE_FONT_PX - 2))
        self.statusBar().addWidget(self.status_bar_label, 1)
        self.statusBar().setSizeGripEnabled(False)

    # ------------------------------------------------------------------ 对外
    def set_status(self, text: str, ok: bool = True) -> None:
        """热键/托盘之类的临时提示：截图页底栏 + 窗口状态栏一起显示。"""
        self.capture_panel.set_status(text, ok)
        self.status_bar_label.setText(text)
        self.status_bar_label.setStyleSheet(
            "color: %s;" % (T.hex_color("MUTED") if ok else T.hex_color("WARN")))

    def set_keys(self, snip_label: str, pin_label: str) -> None:
        self.capture_panel.set_keys(snip_label, pin_label)

    def settings_index(self, page: str = DEFAULT_SETTINGS_PAGE) -> int:
        """设置页名 → 主标签索引（标签 0 是「截图」，所以设置页从 1 开始）。"""
        try:
            return 1 + PAGE_NAMES.index(page)
        except ValueError:
            return 1

    def show_settings_tab(self, page: str = DEFAULT_SETTINGS_PAGE) -> None:
        """切到某个设置页（默认「常规」）—— 这就是原来的「打开设置」。"""
        self.tabs.setCurrentIndex(self.settings_index(page))

    def values(self) -> dict:
        """当前 9 个页面上的全部字段（47 键）。"""
        return self.settings_owner.values()

    def load_values(self, values: dict) -> None:
        """外部改了配置后重新灌进界面。"""
        self.settings_owner.load_values(values)

    # ------------------------------------------------------------------
    def closeEvent(self, event):
        """点 ✕ 只是收进托盘，不退出程序（热键、托盘菜单继续可用）。

        真正退出走托盘菜单的「退出」；没有托盘图标时才允许关窗口就退出，
        否则用户会失去唯一的入口。
        """
        keep_alive = getattr(self, "keep_in_tray", True)
        if keep_alive:
            event.ignore()
            self.hide()
            return
        self.closed.emit()
        super().closeEvent(event)
