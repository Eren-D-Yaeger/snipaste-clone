"""Colours, sizes and small vector icons shared by every window.

两套配色（浅色 / 深色）都集中在 :data:`THEMES`；深色的取值沿用原来的那套，
浅色照 Snipaste 首选项的观感（浅灰窗口 + 纯白内容区 + ``#2F6FEB`` 强调色）。
程序默认浅色，用户可以在「界面 → 主题」里改成深色（下次启动生效）。

The values come from the original program's own resources where they could be
read out of it (see MECHANICS.md): a rounded tool bar, light-blue selection,
80 px anchor threshold, 20 px edge snapping.
"""
from __future__ import annotations

import json

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap

# --- palette ---------------------------------------------------------------
# 两套配色都写在 :data:`THEMES` 里；下面这些**模块级常量**（``ACCENT`` / ``TEXT`` /
# ``BAR_BG`` …）由 :func:`use_theme` 按当前主题刷新。这样做的原因：整个工程（工具条、
# 取景遮罩、贴图窗口、主窗口、设置页）都在读 ``T.XXX`` 这种模块级名字，改成"传参"或
# "取色函数"会动到一堆不相关的文件；用 ``globals().update()`` 换值，调用点一个都不用改。
#
# 注意：常量是**建控件时**读走的（``setStyleSheet`` / ``setPen``），所以 ``use_theme()``
# 只对新控件生效 —— 已经在屏幕上的控件要重建（重启程序，或重开窗口）。
#
# 颜色一律写成 ``#RRGGBB``；需要半透明的项额外配一个 ``<KEY>_ALPHA``。``use_theme``
# 把每个色值转成 ``QColor`` 放到模块级，QSS 生成函数则直接拿字典里的字符串插值。
THEMES: dict[str, dict] = {
    # -------------------------------------------------------------- 浅色
    # 参照 Snipaste 首选项：浅灰窗口 + 纯白内容区 + 细边框 + 蓝色强调。
    "light": {
        # 窗口 / 面板
        "WINDOW_BG": "#F0F0F0",          # 对话框底色
        "HOME_BG": "#F0F0F0",            # 主窗口 central widget
        "CARD_BG": "#FFFFFF",            # 「截图」页卡片底
        "PANEL_BG": "#FFFFFF",           # 画在截图上的信息面板（放大镜、尺寸读数）
        "PANEL_BG_ALPHA": 236,
        "CONTENT_BG": "#FFFFFF",         # 标签页内容区
        "PANE_BORDER": "#D8D8D8",
        "STATUS_BG": "#F0F0F0",
        "STATUS_BORDER": "#D8D8D8",
        "GROUP_BG": "#FFFFFF",
        "GROUP_BORDER": "#D8D8D8",
        "GROUP_TITLE": "#202020",
        "LOGO_BG": "#EFEFEF",
        # 文字
        "TEXT": "#202020",
        "MUTED": "#6B6B6B",
        "TEXT_SOFT": "#5A5A5A",
        "TEXT_FAINT": "#9A9A9A",
        "WARN": "#B45309",
        # 输入框
        "FIELD_BG": "#FFFFFF",
        "FIELD_BORDER": "#C8C8C8",
        "FOCUS_BORDER": "#2F6FEB",
        "SELECTION_BG": "#2F6FEB",
        "SELECTION_TEXT": "#FFFFFF",
        "FIELD_SELECTION_BG": "#2F6FEB",
        "FIELD_SELECTION_TEXT": "#FFFFFF",
        # 按钮
        "BTN_HOVER_BG": "#E8E8E8",
        "BTN_HOVER_BORDER": "#B8B8B8",
        "BTN_PRESSED_BG": "#DCDCDC",
        "PRIMARY_TEXT": "#FFFFFF",
        "PRIMARY_HOVER": "#4A85F0",
        "PRIMARY_PRESSED": "#2559C9",
        # 勾选 / 滑块 / 滚动条
        "CHECK_BORDER": "#C8C8C8",
        "CHECK_MARK": "#FFFFFF",
        "SLIDER_GROOVE": "#D8D8D8",
        "SLIDER_HANDLE": "#2F6FEB",
        "SCROLLBAR": "#C8C8C8",
        # 标签栏
        "TAB_ON": "#2F6FEB",
        "TAB_IDLE": "#5A5A5A",
        # 强调色
        "ACCENT": "#2F6FEB",
        "ACCENT_DIM": "#2F6FEB",
        "ACCENT_DIM_ALPHA": 90,
        # 提示气泡 / 小按钮
        "TIP_BG": "#FFFFFF",
        "TIP_TEXT": "#202020",
        "TIP_BORDER": "#C8C8C8",
        "INFO_TEXT": "#5A5A5A",
        "INFO_BORDER": "#C8C8C8",
        # 画在截图上的工具条 / 遮罩 / 锚点
        "BAR_BG": "#F0F0F0",
        "BAR_BG_ALPHA": 252,
        "BAR_BORDER": "#000000",
        "BAR_BORDER_ALPHA": 26,
        "MENU_BG": "#FFFFFF",
        "BTN_HOVER": "#000000",
        "BTN_HOVER_ALPHA": 20,
        "BTN_DOWN": "#000000",
        "BTN_DOWN_ALPHA": 36,
        "BAR_HOVER_QSS": "rgba(0,0,0,0.07)",
        "BAR_DOWN_QSS": "rgba(0,0,0,0.12)",
        "BAR_CHECKED_QSS": "rgba(47,111,235,0.90)",
        "BAR_LABEL": "#202020",
        "BAR_SLIDER_GROOVE": "#D8D8D8",
        "BAR_SLIDER_HANDLE": "#2F6FEB",
        "MASK": "#000000",
        "MASK_ALPHA": 118,
        "HANDLE_FILL": "#FFFFFF",
        "HANDLE_EDGE": "#2C2C2E",
        # 「截图」标签页
        "HERO_FROM": "#FFFFFF",
        "HERO_TO": "#FFFFFF",
        "HERO_BORDER": "#E0E0E0",
        "HINT_TEXT": "#202020",
        "CHIP_BG": "#F0F0F0",
        "CHIP_BORDER": "#C8C8C8",
        "CHIP_TEXT": "#202020",
        "BADGE_BG": "#E8F0FE",
        "BADGE_TEXT": "#2F6FEB",
        "STEP_TEXT": "#6B6B6B",
        "TIPS_TEXT": "#6B6B6B",
        "STATUS_TEXT": "#6B6B6B",
        "SECONDARY_BG": "#F0F0F0",
        "SECONDARY_BORDER": "#C8C8C8",
        "SECONDARY_HOVER_BG": "#E8E8E8",
        "SNAP_TEXT": "#FFFFFF",
        "SWATCH_EDGE": "#C8C8C8",
        "SWATCH_EDGE_ALPHA": 255,
    },
    # -------------------------------------------------------------- 深色
    # 逐字保留原来的取值（工具条 / 遮罩 / 设置页都没变）。
    "dark": {
        "WINDOW_BG": "#1A1C20",
        "HOME_BG": "#1D1D20",
        "CARD_BG": "#1D1D20",
        "PANEL_BG": "#18181A",
        "PANEL_BG_ALPHA": 236,
        "CONTENT_BG": "#22242A",
        "PANE_BORDER": "#2E3239",
        "STATUS_BG": "#17181B",
        "STATUS_BORDER": "#2A2C31",
        "GROUP_BG": "#1F2126",
        "GROUP_BORDER": "#34383F",
        "GROUP_TITLE": "#E8EAEE",
        "LOGO_BG": "#262A31",
        "TEXT": "#E8EAEE",
        "MUTED": "#9AA0A8",
        "TEXT_SOFT": "#C6CBD3",
        "TEXT_FAINT": "#6F747C",
        "WARN": "#D08A4A",
        "FIELD_BG": "#2A2D34",
        "FIELD_BORDER": "#34383F",
        "FOCUS_BORDER": "#4EA1FF",
        "SELECTION_BG": "#35618F",
        "SELECTION_TEXT": "#FFFFFF",
        "FIELD_SELECTION_BG": "#4EA1FF",
        "FIELD_SELECTION_TEXT": "#10151D",
        "BTN_HOVER_BG": "#32363E",
        "BTN_HOVER_BORDER": "#4A5058",
        "BTN_PRESSED_BG": "#252930",
        "PRIMARY_TEXT": "#10151D",
        "PRIMARY_HOVER": "#63AEFF",
        "PRIMARY_PRESSED": "#3D8CE6",
        "CHECK_BORDER": "#4A5058",
        "CHECK_MARK": "#10151D",
        "SLIDER_GROOVE": "#454A52",
        "SLIDER_HANDLE": "#FFFFFF",
        "SCROLLBAR": "#3A3F47",
        "TAB_ON": "#E8EAEE",
        "TAB_IDLE": "#9AA0A8",
        "ACCENT": "#4EA1FF",
        "ACCENT_DIM": "#4EA1FF",
        "ACCENT_DIM_ALPHA": 90,
        "TIP_BG": "#2b2b2e",
        "TIP_TEXT": "#f1f1f2",
        "TIP_BORDER": "#4a4a4e",
        "INFO_TEXT": "#C6CBD3",
        "INFO_BORDER": "#565C66",
        "BAR_BG": "#262629",
        "BAR_BG_ALPHA": 252,
        "BAR_BORDER": "#FFFFFF",
        "BAR_BORDER_ALPHA": 26,
        "MENU_BG": "#2D2D30",
        "BTN_HOVER": "#FFFFFF",
        "BTN_HOVER_ALPHA": 28,
        "BTN_DOWN": "#FFFFFF",
        "BTN_DOWN_ALPHA": 46,
        "BAR_HOVER_QSS": "rgba(255,255,255,0.11)",
        "BAR_DOWN_QSS": "rgba(255,255,255,0.20)",
        "BAR_CHECKED_QSS": "rgba(78,161,255,0.92)",
        "BAR_LABEL": "#f1f1f2",
        "BAR_SLIDER_GROOVE": "#6a6a6e",
        "BAR_SLIDER_HANDLE": "#FFFFFF",
        "MASK": "#000000",
        "MASK_ALPHA": 118,
        "HANDLE_FILL": "#FFFFFF",
        "HANDLE_EDGE": "#2C2C2E",
        "HERO_FROM": "#2B3A55",
        "HERO_TO": "#1F2430",
        "HERO_BORDER": "#4EA1FF",
        "HINT_TEXT": "#C9D6EA",
        "CHIP_BG": "#2A3242",
        "CHIP_BORDER": "#3D4A60",
        "CHIP_TEXT": "#C9D6EA",
        "BADGE_BG": "#232C3B",
        "BADGE_TEXT": "#8CC2FF",
        "STEP_TEXT": "#B4B4BB",
        "TIPS_TEXT": "#8E8E95",
        "STATUS_TEXT": "#6F6F76",
        "SECONDARY_BG": "#26262B",
        "SECONDARY_BORDER": "#35353B",
        "SECONDARY_HOVER_BG": "#2E2E34",
        "SNAP_TEXT": "#10151D",
        "SWATCH_EDGE": "#FFFFFF",
        "SWATCH_EDGE_ALPHA": 110,
    },
}

#: 程序启动时的主题。用户从没在「界面」页选过主题时用它（老配置里 ``theme`` 缺省是
#: ``"dark"``，那是上一版的出厂默认值，不代表用户的选择，所以不能拿它当依据）。
DEFAULT_THEME = "light"

#: 当前主题名；由 :func:`use_theme` 改写，别直接赋值。
_current = DEFAULT_THEME

#: 配置里**显式**写过的主题（``None`` = 用户没选过，用的是 :data:`DEFAULT_THEME`）。
#: 由 :func:`apply_configured_theme` 填，:func:`theme_is_configured` 读。
_explicit: str | None = None

WHITE = QColor("#FFFFFF")

#: 三段 QSS 的**当前主题**版本。先给空串占位，由文件末尾的 ``use_theme()`` 填上；
#: 这样 ``import ui_theme`` 任何时刻都不会因为"属性还不存在"炸掉。
SETTINGS_QSS = ""
SETTINGS_QSS_V2 = ""
INLINE_QSS = ""


def _qcolor(spec: str, alpha: int = 255) -> QColor:
    """``"#RRGGBB"`` + 可选 alpha → ``QColor``。"""
    color = QColor(spec)
    if alpha != 255:
        color.setAlpha(int(alpha))
    return color


# 这些键属于"浮在截图上的控件"（右键菜单、取景遮罩、锚点手柄）。
# 菜单和遮罩固定深色（画面背景任意，必须保证辨识度）。
# **工具条（BAR_ / BTN_）不在此列**：它跟随主题走 —— 浅色主题下是浅灰底深色图标，
# 用户反馈"深色工具条太暗看不清"，所以让两边保持一致。
_CHROME_PREFIXES = ("MENU_", "MASK", "HANDLE_")


def _palette(name: str) -> dict:
    """主题名 → 模块级常量表（每个色值一个 ``QColor``）。

    ``<KEY>_ALPHA`` 不单独暴露，只用来给同名的 ``<KEY>`` 配透明度。
    浮层控件（见 :data:`_CHROME_PREFIXES`）无论当前主题都取深色表的值。
    """
    table = dict(THEMES[name])
    dark = THEMES["dark"]
    for key in list(table):
        if key.startswith(_CHROME_PREFIXES):
            table[key] = dark[key]
    out = {}
    for key, value in table.items():
        if key.endswith("_ALPHA") or not isinstance(value, str):
            continue
        out[key] = _qcolor(value, table.get(key + "_ALPHA", 255))
    return out


def theme_names() -> tuple[str, ...]:
    """:data:`THEMES` 里的主题名（顺序即设置页下拉框的顺序）。"""
    return tuple(THEMES)


def current_theme() -> str:
    """当前主题名：``"light"`` / ``"dark"``。"""
    return _current


def use_theme(name: str) -> None:
    """切换主题：更新模块级常量，并按新配色重建三段 QSS。

    **只对新控件生效**：已经 ``setStyleSheet`` / ``setPen`` 过的控件拿的是旧值，
    要重建才看得到（重启程序，或关掉再打开窗口）。未知主题名退回 ``"light"``。
    """
    global _current, SETTINGS_QSS, SETTINGS_QSS_V2, INLINE_QSS
    if name not in THEMES:
        name = DEFAULT_THEME
    _current = name
    globals().update(_palette(name))
    table = THEMES[name]
    # 老名字（字符串）：settings_dialog / home 里还有地方在拼内联样式，保持可用
    globals().update({
        "SET_BG": table["WINDOW_BG"],
        "SET_PANEL": table["CONTENT_BG"],
        "SET_FIELD": table["FIELD_BG"],
        "SET_BORDER": table["FIELD_BORDER"],
        "SET_ACCENT": table["ACCENT"],
        "SET_TEXT": table["TEXT"],
        "SET_MUTED": table["MUTED"],
    })
    SETTINGS_QSS = _build_settings_qss(table)
    SETTINGS_QSS_V2 = _build_settings_qss_v2(table)
    INLINE_QSS = _build_inline_qss(table)


def hex_color(key: str) -> str:
    """当前主题里某个键的原始 ``#RRGGBB`` 字符串（拼 QSS / 自绘都用它）。"""
    return THEMES[_current][key]


def _saved_theme() -> str | None:
    """配置里**用户显式选过**的主题；从没选过（老配置文件没这个键）返回 ``None``。

    为什么不能直接 ``config.load()["theme"]``：``DEFAULTS["theme"]`` 是上一版的
    出厂值 ``"dark"``，``load()`` 会给缺键的老配置补上它，于是"没选过"和"选了深色"
    在读回来的字典里长得一模一样。这里读原始 JSON，只看文件里**真有没有**这个键。
    """
    try:
        import config
        with open(config.config_path(), encoding="utf-8") as fh:
            raw = json.load(fh)
    except Exception:
        return None
    if not isinstance(raw, dict) or "theme" not in raw:
        return None
    try:
        value = config.get("theme")       # 让 config 自己的枚举校验兜底
    except Exception:
        return None
    return value if value in THEMES else None


def theme_is_configured() -> bool:
    """配置里是否**显式**写过主题（= 用户自己选过，不是出厂默认值填出来的）。"""
    return _explicit is not None


def apply_configured_theme() -> str:
    """按配置应用主题，返回生效的主题名。

    * 配置里显式写过 ``theme`` → 用它（写坏的值由 config 的枚举校验改回默认，
      这里再兜一层：不在 :data:`THEMES` 里就当没写过）；
    * 从没写过（老配置文件 / 首次运行）→ 用 :data:`DEFAULT_THEME`（浅色）。

    这里**不写配置文件**：``config.json`` 保持原样，界面只是按新默认值显示浅色。
    「界面」页那个下拉框由 :class:`home.HomeWindow` 调
    ``settings_owner.set_theme_display()`` 对齐到实际主题，所以用户随便改个设置
    时写回文件的也是 ``"light"``，不会把过期的 ``"dark"`` 带回去。

    只在建窗口之前调用一次（:class:`home.HomeWindow` 的 ``__init__`` 开头）。
    """
    global _explicit, BASE_FONT_PX
    saved = _saved_theme()
    _explicit = saved
    # 字号：从配置读，夹进 config.RANGES["ui_font_px"] 规定的区间（范围只写在一处，
    # 不在这里再抄一份 10/20）。必须在 use_theme() 之前设，因为 QSS 是按
    # BASE_FONT_PX 现算的 —— 谁先调 use_theme()，谁决定这一轮的 QSS 字号。
    try:
        import config
        value = int(config.get("ui_font_px") or 12)
        low, high = config.RANGES["ui_font_px"]
    except Exception:                       # 配置坏了也不能让界面建不出来
        value, low, high = 12, 10, 20
    BASE_FONT_PX = max(int(low), min(int(high), value))
    use_theme(saved or DEFAULT_THEME)
    return _current

# --- geometry --------------------------------------------------------------
BAR_RADIUS = 6
BAR_PAD = 6
BTN = 30
ICON = 17
SEP_H = 14
SEP_MARGIN = 2
BAR_GAP = 8            # distance between the selection and the tool bar
HANDLE = 6             # square anchor side, logical px
ANCHORS_THRESHOLD = 80  # Snipaste Snip/anchors_threshold default, times the DPI scale
MAG_SIZE = 124
MAG_ZOOM = 7           # magnifier pixels per screen pixel
SNAP_EDGE = 20         # Paste/magnetic_attach_threshold default (x DPI)

# Pen widths for the five effect levels (logical px at 100 % scaling).
PEN_WIDTHS = (2.0, 3.0, 4.5, 7.0, 10.0)

PALETTE = [
    "#FF3B30",  # red (default annotation colour)
    "#FFCC00",  # yellow
    "#34C759",  # green
    "#4EA1FF",  # blue
    "#AF52DE",  # purple
    "#FFFFFF",  # white
    "#1C1C1E",  # black
]

UI_FONT = "Microsoft YaHei UI"

# Base UI font size in logical px. Updated by ``apply_configured_theme()`` from
# ``config["ui_font_px"]``; every QSS rule derives from it so the whole window
# scales together when the user changes 界面字号.
BASE_FONT_PX = 12


def _fpx(delta: int = 0) -> str:
    """Return a CSS font-size string derived from BASE_FONT_PX."""
    return "%dpx" % max(8, BASE_FONT_PX + delta)


def ui_font(size: int | None = None, bold: bool = False) -> QFont:
    f = QFont(UI_FONT)
    f.setPixelSize(BASE_FONT_PX if size is None else size)
    f.setBold(bold)
    return f


# --- icons -----------------------------------------------------------------
def _pen(p: QPainter, color: QColor, w: float = 1.7) -> None:
    pen = QPen(color, w)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)


def _draw_icon(p: QPainter, kind: str, color: QColor, s: float) -> None:
    _pen(p, color)
    if kind == "rect":
        p.drawRoundedRect(QRectF(2.0, 3.5, s - 4.0, s - 7.0), 1.6, 1.6)
    elif kind == "ellipse":
        p.drawEllipse(QRectF(2.0, 3.5, s - 4.0, s - 7.0))
    elif kind == "arrow":
        start = QPointF(3.0, s - 4.0)
        tip = QPointF(s - 3.0, 4.0)
        p.drawLine(start, tip)
        p.setBrush(color)
        head = QPainterPath(tip)
        head.lineTo(tip + QPointF(-5.4, 1.2))
        head.lineTo(tip + QPointF(-1.4, 5.2))
        head.closeSubpath()
        p.drawPath(head)
    elif kind == "line":
        p.drawLine(QPointF(3.0, s - 4.0), QPointF(s - 3.0, 4.0))
    elif kind == "pencil":
        body = QPen(color, 3.0)
        body.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(body)
        p.drawLine(QPointF(7.2, s - 7.2), QPointF(s - 4.0, 4.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawPolygon([QPointF(2.2, s - 2.2), QPointF(6.4, s - 3.6), QPointF(5.4, s - 6.0)])
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(color, 1.4))
        p.drawLine(QPointF(s - 5.8, 5.6), QPointF(s - 3.4, 7.4))
    elif kind == "highlight":
        pen = QPen(QColor(color.red(), color.green(), color.blue(), 110), 6.0)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(pen)
        p.drawLine(QPointF(4.0, s - 4.0), QPointF(s - 5.0, 5.0))
        _pen(p, color, 1.3)
        p.drawPolygon([QPointF(s - 5.6, 8.2), QPointF(s - 2.4, 9.4), QPointF(s - 3.4, 4.6),
                       QPointF(s - 6.8, 4.2)])
    elif kind == "mosaic":
        n = 3
        cell = (s - 5.0) / n
        for r in range(n):
            for c in range(n):
                if (r + c) % 2 == 0:
                    p.fillRect(QRectF(2.5 + c * cell, 2.5 + r * cell, cell - 0.7, cell - 0.7), color)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(2.5, 2.5, cell * n, cell * n))
    elif kind == "text":
        f = QFont("Georgia")
        f.setPixelSize(int(s * 0.82))
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(0, 0, s, s), Qt.AlignmentFlag.AlignCenter, "T")
    elif kind == "translate":
        # "文" + 向右小箭头：一眼看出是"翻译"
        f = QFont("Microsoft YaHei")
        f.setPixelSize(int(s * 0.74))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QPen(color))
        p.drawText(QRectF(-1.5, -1.0, s * 0.74, s + 2.0), Qt.AlignmentFlag.AlignCenter, "\u6587")
        _pen(p, color, 1.4)
        p.drawLine(QPointF(s * 0.70, s * 0.5), QPointF(s - 2.2, s * 0.5))
        p.setBrush(color)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon([QPointF(s - 2.0, s * 0.5 - 2.1), QPointF(s - 2.0, s * 0.5 + 2.1),
                       QPointF(s + 0.6, s * 0.5)])
        p.setBrush(Qt.BrushStyle.NoBrush)
    elif kind == "undo" or kind == "redo":
        f = QFont("Segoe UI Symbol")
        f.setPixelSize(int(s * 1.02))
        p.setFont(f)
        p.setPen(QPen(color))
        p.drawText(QRectF(0, -1, s, s), Qt.AlignmentFlag.AlignCenter,
                   "\u21b6" if kind == "undo" else "\u21b7")
    elif kind == "rotate":
        # 顺时针圆弧 + 箭头：通用的"旋转"符号，坐标一律按 s 归一化，
        # 跟 rect / arrow / save 那几段用同一套 0..s 画布。
        c = QPointF(s / 2.0, s / 2.0)
        r = s * 0.30
        box = QRectF(c.x() - r, c.y() - r, r * 2.0, r * 2.0)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(color, max(1.5, s * 0.09), Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        path = QPainterPath()
        path.arcMoveTo(box, 60.0)
        path.arcTo(box, 60.0, -270.0)      # 负 span = 顺时针，留 90° 缺口给箭头
        p.drawPath(path)
        # 箭头尖贴弧的起点（60°），方向取弧在该处的切线（不引 math，靠采样两点求方向）
        a = path.pointAtPercent(0.0)
        b = path.pointAtPercent(0.06)
        dx, dy = b.x() - a.x(), b.y() - a.y()
        dl = max(1e-6, (dx * dx + dy * dy) ** 0.5)
        tx, ty = dx / dl, dy / dl
        L, W = s * 0.24, s * 0.135
        tip = QPointF(a.x() + tx * L * 0.5, a.y() + ty * L * 0.5)
        base = QPointF(tip.x() - tx * L, tip.y() - ty * L)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawPolygon([tip,
                       QPointF(base.x() - ty * W, base.y() + tx * W),
                       QPointF(base.x() + ty * W, base.y() - tx * W)])
        p.setBrush(Qt.BrushStyle.NoBrush)
    elif kind == "close":
        p.drawLine(QPointF(5, 5), QPointF(s - 5, s - 5))
        p.drawLine(QPointF(s - 5, 5), QPointF(5, s - 5))
    elif kind == "copy":
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(3.0, 4.5, s - 7.0, s - 7.0), 1.4, 1.4)
        p.drawRoundedRect(QRectF(6.0, 2.5, s - 7.0, s - 7.0), 1.4, 1.4)
    elif kind == "save":
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(4.5, s - 4.0), QPointF(s - 4.5, s - 4.0))
        p.drawLine(QPointF(4.5, s - 4.0), QPointF(4.5, s - 6.4))
        p.drawLine(QPointF(s - 4.5, s - 4.0), QPointF(s - 4.5, s - 6.4))
        p.drawLine(QPointF(s / 2, 2.8), QPointF(s / 2, s - 7.6))
        p.setBrush(color)
        p.drawPolygon([QPointF(s / 2 - 3.4, s - 7.8), QPointF(s / 2 + 3.4, s - 7.8),
                       QPointF(s / 2, s - 3.4)])
    elif kind == "pin":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawEllipse(QRectF(s / 2 - 3.4, 2.0, 6.8, 6.8))
        p.drawPolygon([QPointF(s / 2 - 3.6, 7.4), QPointF(s / 2 + 3.6, 7.4),
                       QPointF(s / 2 + 1.3, 12.4), QPointF(s / 2 - 1.3, 12.4)])
        p.setPen(QPen(color, 1.7))
        p.drawLine(QPointF(s / 2, 12.0), QPointF(s / 2, s - 2.4))
    elif kind == "done":
        pen = QPen(color, 2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawPolyline([QPointF(4.5, s / 2), QPointF(8.2, s - 5.0), QPointF(s - 4.0, 5.2)])
    elif kind == "fill":
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(3.5, 4.5, s - 7.0, s - 9.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color.red(), color.green(), color.blue(), 165))
        p.drawPolygon([QPointF(4.0, s - 5.0), QPointF(s - 4.0, s - 5.0),
                       QPointF(s - 4.0, 5.0)])
    elif kind == "handle":
        p.drawLine(QPointF(5, 10), QPointF(s - 5, 10))
        p.drawLine(QPointF(10, 5), QPointF(10, s - 5))
        for pt in (QPointF(5, 5), QPointF(s - 5, 5), QPointF(5, s - 5), QPointF(s - 5, s - 5)):
            p.setBrush(color)
            p.drawRect(QRectF(pt.x() - 1.6, pt.y() - 1.6, 3.2, 3.2))
    elif kind == "dot":
        p.setBrush(color)
        p.drawEllipse(QRectF(6, 6, s - 12, s - 12))
    elif kind == "mark":
        pen = QPen(color, 2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        m, L = 3.0, 5.2
        e = s - m
        for x, y, dx, dy in ((m, m, 1, 1), (e, m, -1, 1), (m, e, 1, -1), (e, e, -1, -1)):
            p.drawLine(QPointF(x, y), QPointF(x + dx * L, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + dy * L))
        p.setPen(QPen(color, 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(s / 2 - 2.7, s / 2 - 2.7, 5.4, 5.4))
    elif kind == "camera":
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(2.5, 6.0, s - 5.0, s - 10.0), 2.4, 2.4)
        p.setBrush(color)
        p.drawEllipse(QRectF(s / 2 - 4.2, s / 2 - 3.6, 8.4, 8.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(7.0, 6.0), QPointF(8.6, 3.6))
        p.drawLine(QPointF(8.6, 3.6), QPointF(12.4, 3.6))


def make_icon(kind: str, color: QColor | None = None, size: int = 20, ratio: float = 2.0) -> QIcon:
    # 默认取**当前**主题的 TEXT：写成 ``color: QColor = TEXT`` 会在定义时就把对象
    # 绑死，``use_theme()`` 之后默认值还是上一套颜色。
    if color is None:
        color = TEXT
    pm = QPixmap(int(size * ratio), int(size * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    _draw_icon(p, kind, color, float(size))
    p.end()
    return QIcon(pm)


# --- 三段 QSS：按主题生成 ----------------------------------------------------
# 原来这三段是写死的字符串（深色）。现在拆成「按配色插值」的生成函数：颜色全部来自
# :data:`THEMES`，QSS 里不出现任何硬编码色值。``use_theme()`` 会把生成结果重新
# 赋给 ``SETTINGS_QSS`` / ``SETTINGS_QSS_V2`` / ``INLINE_QSS`` 三个老名字，所以
# 老的调用点（``T.SETTINGS_QSS``）继续可用，``settings_stylesheet()`` 也仍然是
# 这两段的拼接。
def _build_settings_qss(t: dict) -> str:
    """设置页基础层（按钮 / 输入框 / 标签栏 / 滚动条）。"""
    return f"""
QDialog#settingsDialog {{ background: {t["WINDOW_BG"]}; }}
QLabel {{ color: {t["TEXT"]}; background: transparent; }}
QLabel#sectionTitle {{ color: {t["TEXT"]}; font-size: {_fpx(1)}; }}
QLabel#fieldLabel {{ color: {t["MUTED"]}; font-size: {_fpx(0)}; }}
QLabel#hint {{ color: {t["MUTED"]}; font-size: {_fpx(-1)}; }}
QLabel#pathText {{ color: {t["TEXT_FAINT"]}; font-size: {_fpx(-1)}; }}

QTabWidget::pane {{
    background: {t["CONTENT_BG"]};
    border: 1px solid {t["PANE_BORDER"]};
    border-radius: 8px;
    top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    color: {t["TAB_IDLE"]};
    font-size: {_fpx(0)};
    padding: 7px 16px;
    margin-right: 2px;
    border: none;
    border-bottom: 2px solid transparent;
}}
QTabBar::tab:hover {{ color: {t["TEXT"]}; }}
QTabBar::tab:selected {{ color: {t["TAB_ON"]}; border-bottom: 2px solid {t["ACCENT"]}; }}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {t["FIELD_BG"]};
    border: 1px solid {t["FIELD_BORDER"]};
    border-radius: 6px;
    padding: 5px 8px;
    color: {t["TEXT"]};
    font-size: {_fpx(0)};
    selection-background-color: {t["FIELD_SELECTION_BG"]};
    selection-color: {t["FIELD_SELECTION_TEXT"]};
    min-height: 18px;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border-color: {t["FOCUS_BORDER"]};
}}
QLineEdit:read-only {{ color: {t["TEXT_SOFT"]}; }}
QLineEdit:disabled {{ color: {t["TEXT_FAINT"]}; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox QAbstractItemView {{
    background: {t["CONTENT_BG"]};
    color: {t["TEXT"]};
    border: 1px solid {t["FIELD_BORDER"]};
    font-size: {_fpx(0)};
    selection-background-color: {t["SELECTION_BG"]};
    selection-color: {t["SELECTION_TEXT"]};
    outline: none;
    padding: 2px;
}}

QPushButton {{
    background: {t["FIELD_BG"]};
    color: {t["TEXT"]};
    border: 1px solid {t["FIELD_BORDER"]};
    border-radius: 6px;
    font-size: {_fpx(0)};
    padding: 6px 14px;
}}
QPushButton:hover {{ background: {t["BTN_HOVER_BG"]}; border-color: {t["BTN_HOVER_BORDER"]}; }}
QPushButton:pressed {{ background: {t["BTN_PRESSED_BG"]}; }}
QPushButton#primaryButton {{
    background: {t["ACCENT"]}; color: {t["PRIMARY_TEXT"]}; border: none;
}}
QPushButton#primaryButton:hover {{ background: {t["PRIMARY_HOVER"]}; }}
QPushButton#primaryButton:pressed {{ background: {t["PRIMARY_PRESSED"]}; }}

QCheckBox {{ color: {t["TEXT"]}; spacing: 8px; background: transparent; font-size: {_fpx(0)}; }}
QCheckBox::indicator {{
    width: 15px; height: 15px; border-radius: 4px;
    border: 1px solid {t["CHECK_BORDER"]}; background: {t["FIELD_BG"]};
}}
QCheckBox::indicator:hover {{ border-color: {t["ACCENT"]}; }}
QCheckBox::indicator:checked {{ background: {t["ACCENT"]}; border-color: {t["ACCENT"]}; }}

QToolButton {{ background: transparent; border: none; }}

QSlider::groove:horizontal {{ height: 3px; background: {t["SLIDER_GROOVE"]}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {t["ACCENT"]}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    width: 12px; margin: -6px 0; border-radius: 6px; background: {t["SLIDER_HANDLE"]};
}}

QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0px; }}
QScrollBar::handle:vertical {{ background: {t["SCROLLBAR"]}; border-radius: 4px; min-height: 20px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 0px; }}
QScrollBar::handle:horizontal {{ background: {t["SCROLLBAR"]}; border-radius: 4px; min-width: 20px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0px; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}

QToolTip {{
    background: {t["TIP_BG"]}; color: {t["TIP_TEXT"]}; border: 1px solid {t["TIP_BORDER"]};
    font-size: {_fpx(-1)};
    padding: 4px 6px;
}}
"""


def _build_settings_qss_v2(t: dict) -> str:
    """设置页第二层：9 个主标签 + 15 个二级标签 + 分组框。

    全部按 objectName 限定（``#mainTabBar`` / ``#subTabBar`` / ``#settingsGroup`` …），
    因为主窗口有两级 ``QTabWidget``，裸写 ``QTabBar::tab`` 会同时命中两级。
    """
    return f"""
QWidget#settingsPage {{ background: transparent; }}
QWidget#buttonBar {{ background: transparent; }}
QTabWidget#subTabs, QTabBar#subTabBar {{ background: transparent; }}

QTabBar#mainTabBar::tab {{
    font-size: {_fpx(0)};
    padding: 8px 17px;
    margin-right: 1px;
}}
QTabBar#subTabBar::tab {{
    font-size: {_fpx(0)};
    padding: 5px 13px;
    margin-right: 1px;
}}
QTabWidget#subTabs::pane {{
    background: transparent;
    border: 1px solid {t["PANE_BORDER"]};
    border-radius: 7px;
    top: -1px;
}}

QGroupBox {{
    border: 1px solid {t["GROUP_BORDER"]};
    border-radius: 8px;
    /* 标题行高跟着字号走：12px 时正好 15px（原来的固定值），调大字号也不会把
       标题压到边框上（截断感就是这么来的）。 */
    margin-top: {_fpx(3)};
    background: {t["GROUP_BG"]};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0 6px;
    font-size: {_fpx(1)};
    color: {t["GROUP_TITLE"]};
}}

QToolButton#infoButton {{
    color: {t["INFO_TEXT"]};
    background: {t["FIELD_BG"]};
    border: 1px solid {t["INFO_BORDER"]};
    border-radius: 8px;
    font-size: {_fpx(-2)};
    font-weight: bold;
    min-width: 15px; max-width: 15px;
    min-height: 15px; max-height: 15px;
    padding: 0px;
}}
QToolButton#infoButton:hover {{ color: {t["ACCENT"]}; border-color: {t["ACCENT"]}; }}

QToolButton#helpButton {{
    color: {t["MUTED"]};
    background: {t["FIELD_BG"]};
    border: 1px solid {t["FIELD_BORDER"]};
    border-radius: 6px;
    font-size: {_fpx(0)};
    font-weight: bold;
    padding: 0px;
}}
QToolButton#helpButton:hover {{ color: {t["TEXT"]}; border-color: {t["BTN_HOVER_BORDER"]}; }}
QToolButton#helpButton:pressed {{ background: {t["BTN_PRESSED_BG"]}; }}

QLabel#valueLabel {{ color: {t["ACCENT"]}; }}
QLabel#keyCap {{ color: {t["TEXT_SOFT"]}; }}
QLabel#appLogo {{ background: {t["LOGO_BG"]}; border-radius: 10px; }}
"""


def _build_inline_qss(t: dict) -> str:
    """主窗口（截图 + 9 个内嵌设置页）那一层：底色 / 状态栏 / 滚动区 / 恢复默认。"""
    return f"""
QMainWindow#homeWindow, QWidget#homeRoot {{ background: {t["HOME_BG"]}; }}

QScrollArea#settingsScroll {{ background: transparent; border: none; }}
QScrollArea#settingsScroll > QWidget > QWidget {{ background: transparent; }}

QStatusBar {{ background: {t["STATUS_BG"]}; border-top: 1px solid {t["STATUS_BORDER"]}; }}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ color: {t["MUTED"]}; background: transparent; padding: 0px 4px; }}

/* 10 个标签挤在一行：主窗口里把水平内边距收窄（17px → 12px），
   640px 最小宽度下 10 个标签 + 右上角「恢复默认」正好排得下，不出滚动箭头。
   只作用于 homeWindow 内的标签栏，旧对话框的 #mainTabBar 仍是 17px。 */
QMainWindow#homeWindow QTabBar#mainTabBar::tab {{ padding: 8px 7px; }}

QPushButton#resetButton {{
    background: {t["FIELD_BG"]};
    color: {t["TEXT"]};
    border: 1px solid {t["FIELD_BORDER"]};
    border-radius: 6px;
    padding: 2px 12px;
    margin: 0px 8px 0px 0px;
}}
QPushButton#resetButton:hover {{ background: {t["BTN_HOVER_BG"]}; border-color: {t["BTN_HOVER_BORDER"]}; }}
QPushButton#resetButton:pressed {{ background: {t["BTN_PRESSED_BG"]}; }}
"""


def settings_stylesheet() -> str:
    """``settings_dialog.SettingsDialog`` 的样式（当前主题的基础层 + v2 层）。"""
    return SETTINGS_QSS + SETTINGS_QSS_V2


def inline_stylesheet() -> str:
    """主窗口（截图 + 9 个内嵌设置页）的样式：设置页那套 + 内嵌页补充。"""
    return SETTINGS_QSS + SETTINGS_QSS_V2 + INLINE_QSS


def bar_stylesheet() -> str:
    """画在截图上的那条工具条（跟随主题：浅色系统里是浅灰条 + 深色图标）。"""
    t = THEMES[_current]
    return f"""
    QWidget#bar {{ background: transparent; }}
    QToolButton {{
        background: transparent; border: none; border-radius: 4px; padding: 0px;
    }}
    QToolButton:hover {{ background: {t["BAR_HOVER_QSS"]}; }}
    QToolButton:pressed {{ background: {t["BAR_DOWN_QSS"]}; }}
    QToolButton:checked {{ background: {t["BAR_CHECKED_QSS"]}; }}
    QToolTip {{
        background: {t["TIP_BG"]}; color: {t["TIP_TEXT"]}; border: 1px solid {t["TIP_BORDER"]};
        padding: 4px 6px;
    }}
    QLabel {{ color: {t["BAR_LABEL"]}; background: transparent; }}
    QSlider::groove:horizontal {{
        height: 3px; background: {t["BAR_SLIDER_GROOVE"]}; border-radius: 1px;
    }}
    QSlider::sub-page:horizontal {{ background: {t["ACCENT"]}; border-radius: 1px; }}
    QSlider::handle:horizontal {{
        width: 11px; margin: -5px 0; border-radius: 5px; background: {t["BAR_SLIDER_HANDLE"]};
    }}
    """


# 模块导入即按默认主题生成一次：任何调用 ``T.SETTINGS_QSS`` / ``T.inline_stylesheet()``
# 的地方（包括不建主窗口的脚本）拿到的都是可用值。
use_theme(DEFAULT_THEME)
