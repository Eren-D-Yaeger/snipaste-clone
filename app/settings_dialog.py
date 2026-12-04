"""Snipaste 风格首选项：9 个主标签、其中 5 个带二级子页（共 15 个子页）。

为什么要这么排
--------------
Snipaste 把「界面 / 截屏 / 贴图 / 输出 / 控制」这些配置量大的页再切成二级页
（原程序的 ``tab_snip_behavior`` / ``tab_paste_transform`` …），主标签只留
9 个短词，扫视成本低。这里照抄这个结构：外层 :class:`QTabWidget` 装 9 个主标签，
其中 5 个在主标签里再放一个 :class:`QTabWidget` 作二级页。

* 主标签：常规 / 界面 / 截屏 / 贴图 / 输出 / 控制 / 标注 / 翻译 / 关于
* 二级页：界面(常规·工具栏·放大镜) 截屏(行为·显示·热键) 贴图(行为·转换·显示)
  输出(剪贴板·文件) 控制(全局热键·鼠标·快捷键)
* 「标注」「翻译」是原程序没有的（我们的增强），所以不带子页。

数据契约
--------
对话框**不落盘**：进来的 ``dict`` 不修改，出去的是**新** ``dict``。缺键用
``DEFAULTS`` 兜底，来路不明的键原样带回（``main.apply_settings`` 是
``config.save(values)`` 全量覆盖，吞掉别人的键就是静默丢数据）。

**键名与取值范围只有一个来源：``config``。** 从它读三张表，不在本文件里另抄一份：

* ``config.DEFAULTS``     —— 47 个键，``SettingsDialog.DEFAULTS`` 是它的一份字面副本
  （写成字面量而不是 ``dict(config.DEFAULTS)``，这样 ``test_settings_v2`` 能用 ast
  把两边比出差异；一旦哪边加了键忘了同步，测试立刻红）；
* ``config.VALID_VALUES`` —— 8 个枚举字段的合法值与顺序，下拉框按它生成；
* ``config.RANGES``       —— 12 个数值字段的闭区间，QSpinBox / QSlider 按它设范围。

自定义一份的后果：``config.save()`` 不校验，界面上超范围的值存盘后被 ``load()``
夹回来，用户会以为「设置了没生效」。
"""
from __future__ import annotations

import os
import platform
import re

import config as cfg
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
                               QFileDialog, QGroupBox, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPushButton,
                               QSlider, QSpinBox, QTabWidget, QToolButton,
                               QVBoxLayout, QWidget)

import ui_theme as T

APP_DIR = os.path.dirname(os.path.abspath(__file__))
FALLBACK_VERSION = "0.1.0"

#: 左侧字段名列宽（右对齐），右侧控件一律从同一列起步 —— 这是「对齐感」的来源
LABEL_W = 110
#: 字段名与控件之间的间距
GAP = 10

#: 枚举值的显示名。**只放文案**，合法值本身和顺序一律以 ``config.VALID_VALUES``
#: 为准；这里缺哪个值就原样显示那个值（不会漏项、也不会崩）。
VALUE_LABELS = {
    "language": {"zh-CN": "简体中文", "en": "English", "en-US": "English (US)"},
    "log_level": {"normal": "普通", "verbose": "详细", "debug": "调试"},
    "theme": {"dark": "深色", "light": "浅色"},
    "default_shape": {"rect": "矩形", "ellipse": "椭圆"},
    "image_format": {"png": "PNG", "jpg": "JPG"},
    "copy_format": {"png": "PNG", "jpg": "JPG"},
    "translate_target": {"zh-Hans": "简体中文", "zh-Hant": "繁體中文",
                         "en": "English", "ja": "日本語"},
    "translate_mode": {"window": "独立窗口", "overlay": "覆盖原图",
                       "below": "原文下方"},
}

#: 只读的快捷键表（控制 / 快捷键）：程序里写死的，不做成配置项
SHORTCUT_TABLE = (
    ("Ctrl+C", "复制选区到剪贴板"),
    ("Ctrl+S", "保存为文件"),
    ("Ctrl+T", "贴图到屏幕"),
    ("Ctrl+Shift+C", "复制 OCR 纯原文"),
    ("Ctrl+Alt+C", "复制译文文字"),
)


# Qt 里的枚举有的能直接 int()，有的（flag 类型）不行，统一从这里取整数比较，
# 这样热键录制不依赖 PySide6 对枚举的包装方式。
def _enum_value(flag) -> int:
    return int(getattr(flag, "value", flag))


_MODIFIER_KEYS = {
    _enum_value(Qt.Key.Key_Control): "Ctrl",
    _enum_value(Qt.Key.Key_Alt): "Alt",
    _enum_value(Qt.Key.Key_Shift): "Shift",
    _enum_value(Qt.Key.Key_Meta): "Win",
}
_NAMED_KEYS = {
    _enum_value(Qt.Key.Key_Print): "PrintScreen",
    _enum_value(Qt.Key.Key_Space): "Space",
    _enum_value(Qt.Key.Key_Tab): "Tab",
    _enum_value(Qt.Key.Key_Insert): "Insert",
    _enum_value(Qt.Key.Key_Home): "Home",
    _enum_value(Qt.Key.Key_End): "End",
    _enum_value(Qt.Key.Key_PageUp): "PageUp",
    _enum_value(Qt.Key.Key_PageDown): "PageDown",
}
_CTRL = _enum_value(Qt.KeyboardModifier.ControlModifier)
_ALT = _enum_value(Qt.KeyboardModifier.AltModifier)
_SHIFT = _enum_value(Qt.KeyboardModifier.ShiftModifier)
_META = _enum_value(Qt.KeyboardModifier.MetaModifier)
_ESC = _enum_value(Qt.Key.Key_Escape)
_F1 = _enum_value(Qt.Key.Key_F1)
_F35 = _enum_value(Qt.Key.Key_F35)


# ------------------------------------------------------------------ 路径/版本
def _detect_version() -> str:
    """从 ``config.py`` **按文本**扫 ``VERSION``，不 import。

    config.py 由别的模块持有，可能正被改到一半；扫文本 + 兜底比 import 稳。
    """
    path = os.path.join(APP_DIR, "config.py")
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as handle:
            head = handle.read(8192)
    except OSError:
        return FALLBACK_VERSION
    match = re.search(r"""^VERSION\s*=\s*['"]([^'"]+)['"]""", head, re.MULTILINE)
    return match.group(1) if match else FALLBACK_VERSION


def config_directory() -> str:
    """``%APPDATA%\\SnipasteClone``（拿不到 APPDATA 就退回用户目录）。"""
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, cfg.APP_DIR_NAME)


def config_file_path() -> str:
    """配置文件完整路径（只用于显示/打开，不做读写）。"""
    return os.path.join(config_directory(), cfg.CONFIG_NAME)


def default_save_dir() -> str:
    home = os.path.expanduser("~")
    pictures = os.path.join(home, "Pictures")
    if not os.path.isdir(pictures):
        pictures = home
    return os.path.join(pictures, "Snipaste")


# -------------------------------------------------------------------- 类型收敛
def _as_bool(value, fallback: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on", "y")
    return fallback


def _as_int(value, fallback: int, low: int, high: int) -> int:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        number = fallback
    return max(low, min(high, number))


def _as_float(value, fallback: float, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = fallback
    return max(low, min(high, number))


def _as_text(value, fallback: str) -> str:
    return fallback if value is None else str(value)


# ---------------------------------------------------------------- 复用控件
class HotkeyEdit(QLineEdit):
    """只读输入框，点「录制」后把下一次按键记下来。"""

    recordingChanged = Signal(bool)

    def __init__(self, value: str = "", parent=None):
        super().__init__(value, parent)
        self.setObjectName("hotkeyEdit")
        self.setReadOnly(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedWidth(168)
        self._recording = False
        self._backup = value

    @property
    def recording(self) -> bool:
        return self._recording

    def start_recording(self) -> None:
        if self._recording:
            return
        self._backup = self.text()
        self._recording = True
        self.setText("按下快捷键…")
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self.recordingChanged.emit(True)

    def stop_recording(self, restore: bool = True) -> None:
        if not self._recording:
            return
        self._recording = False
        if restore:
            self.setText(self._backup or "未设置")
        self.recordingChanged.emit(False)

    def keyPressEvent(self, event):  # noqa: N802 - Qt 命名
        if not self._recording:
            super().keyPressEvent(event)
            return
        if _enum_value(event.key()) == _ESC:
            self.stop_recording()
            event.accept()
            return
        text = hotkey_text(event)
        if text:
            self._recording = False
            self.setText(text)
            self.recordingChanged.emit(False)
        event.accept()

    def focusOutEvent(self, event):  # noqa: N802 - Qt 命名
        if self._recording:
            self.stop_recording()
        super().focusOutEvent(event)


def hotkey_text(event) -> str:
    """``"Ctrl+Alt+S"``；不可用时返回 ``""``。"""
    key = _enum_value(event.key())
    name = ""
    if _F1 <= key <= _F35:
        name = "F%d" % (key - _F1 + 1)
    elif key in _NAMED_KEYS:
        name = _NAMED_KEYS[key]
    elif key in _MODIFIER_KEYS:
        return ""
    else:
        text = (event.text() or "").strip().upper()
        if len(text) == 1 and (text.isalnum() or text in "-=[];',./\\`"):
            name = text
    if not name:
        return ""

    mods = _enum_value(event.modifiers())
    parts = []
    if mods & _CTRL:
        parts.append("Ctrl")
    if mods & _ALT:
        parts.append("Alt")
    if mods & _SHIFT:
        parts.append("Shift")
    if mods & _META:
        parts.append("Win")

    # 裸字母/数字会把日常打字吞成全局热键，所以除功能键外都要求带修饰键
    if not parts and not (name.startswith("F") or name == "PrintScreen"):
        return ""
    parts.append(name)
    return "+".join(parts)


class TickCheckBox(QCheckBox):
    """QSS 只给指示器涂了强调色方块，缺一道对勾；这里自己补上。

    为什么不给 QSS 加 ``image: url(...)``：那需要一个随程序分发的图片文件，
    而本模块只该动 ``settings_dialog.py`` / ``ui_theme.py`` 两个文件，多一个
    图片就有打包时漏掉的风险（``ScreenTranslator.spec`` 的 datas 要同步改）。
    画一条折线只要十行，还没有资源依赖。
    """

    SIDE = 15          # 与 QSS 里 QCheckBox::indicator 的 width/height 一致

    def paintEvent(self, event):  # noqa: N802 - Qt 命名
        super().paintEvent(event)
        if not self.isChecked():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        top = (self.height() - self.SIDE) / 2.0
        pen = QPen(T.CHECK_MARK, 1.9)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline([
            QPointF(3.4, top + 7.6),
            QPointF(6.2, top + 10.4),
            QPointF(11.4, top + 4.4),
        ])


class ColorSwatch(QToolButton):
    """圆角色块；被选中的那块加一圈强调色描边。"""

    def __init__(self, color: str, parent=None):
        super().__init__(parent)
        self.color = QColor(color)
        self.setCheckable(True)
        self.setFixedSize(28, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip(color.upper())

    def paintEvent(self, event):  # noqa: N802 - Qt 命名
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(3.0, 3.0, self.width() - 6.0, self.height() - 6.0)
        if self.isChecked():
            painter.setPen(QPen(T.ACCENT, 2.2))
        else:
            painter.setPen(QPen(T.SWATCH_EDGE, 1.5))
        painter.setBrush(self.color)
        painter.drawRoundedRect(rect, 7.0, 7.0)


# ===========================================================================
class SettingsDialog(QDialog):
    """9 个主标签的首选项窗口。``values`` 传进来的 dict 永远不会被改。"""

    saved = Signal(dict)

    #: 47 个字段的默认值。**与 ``config.DEFAULTS`` 逐键逐值相同**（契约测试用 ast
    #: 比对源文件里的字面量，任何一边漏改都会红）。写副本而不是 ``dict(config.DEFAULTS)``
    #: 是刻意的：这样两边真的有两份可比的字面量，契约才有意义。
    DEFAULTS = {
        # ---------- 常规（7）----------
        "language": "zh-CN",
        "autostart": False,
        "start_minimized": False,
        "as_admin": False,
        "keep_responsive": True,
        "enhanced_tray_menu": True,
        "log_level": "normal",
        # ---------- 界面（7）----------
        "theme": "light",
        "ui_font_px": 12,
        "toolbar_icon_size": 22,
        "show_anchors": True,
        "anchor_size": 6,
        "magnifier_default": True,
        "magnifier_zoom": 4,
        # ---------- 截屏（7）----------
        "hotkey_snip": "F1",
        "snip_delay_s": 0,
        "capture_cursor": False,
        "show_coordinate": False,
        "auto_crosslines": True,
        "magnifier_size": 120,
        "default_shape": "rect",
        # ---------- 贴图（6）----------
        "hotkey_pin": "F3",
        "paster_shadow": True,
        "pin_over_desktops": False,
        "double_click_quit": True,
        "zoom_at_cursor": True,
        "paster_opacity": 100,
        # ---------- 输出（6）----------
        "save_dir": r"D:\截图",
        "filename_pattern": "截图_%Y-%m-%d_%H-%M-%S.png",
        "image_format": "png",
        "jpeg_quality": 92,
        "copy_format": "png",
        "remember_last_ext": True,
        # ---------- 控制 / 热键开关（4）----------
        "hotkey_snip_global": True,
        "hotkey_pin_global": True,
        "hotkey_esc_cancel": True,
        "hotkey_enter_copy": True,
        # ---------- 标注（4）----------
        "default_color": "#FF3B30",
        "default_width": 2,
        "default_font_px": 13,
        "pen_sizes": 4,
        # ---------- 翻译（6）----------
        "translate_target": "zh-Hans",
        "translate_mode": "window",
        "translate_show_source": True,
        "api_base": "",
        "api_model": "",
        "api_timeout_s": 30.0,
    }

    def __init__(self, values: dict | None = None, parent=None):
        super().__init__(parent)
        incoming = dict(values or {})
        # 不认识的键原样带回：可能是别的模块先写的新键，吞掉就是静默丢数据
        self._extra = {k: v for k, v in incoming.items()
                       if k not in self.DEFAULTS and v is not None}
        self._data = dict(self.DEFAULTS)
        for key in self.DEFAULTS:
            if key in incoming and incoming[key] is not None:
                self._data[key] = incoming[key]
        self.version = _as_text(incoming.get("version"), _detect_version())
        self._color_index = 0

        # key -> widget，values() / _apply() 全靠这几张表，新增字段只要在这里登记
        self._checkboxes: dict[str, QCheckBox] = {}
        self._combos: dict[str, QComboBox] = {}
        self._spins: dict[str, QSpinBox] = {}
        self._dspins: dict[str, QDoubleSpinBox] = {}
        self._edits: dict[str, QLineEdit] = {}
        self._sliders: dict[str, QSlider] = {}
        self._hotkeys: dict[str, HotkeyEdit] = {}
        self.sub_tabs: dict[str, QTabWidget] = {}
        #: 「更改…」选中的配置文件路径（仅本窗口记录，迁移由 config 模块决定）
        self.chosen_config_path = config_file_path()

        self.setObjectName("settingsDialog")
        self.setWindowTitle("首选项")
        self.setStyleSheet(T.settings_stylesheet())
        self.setMinimumSize(640, 520)
        self.resize(720, 620)

        self._build()
        self._apply(self._data)

    # ------------------------------------------------------------------ API
    def values(self) -> dict:
        """把每个控件现在的值收集成一份新 dict（47 个已知键 + 来路不明的键）。"""
        data = dict(self.DEFAULTS)
        data.update(self._extra)
        for key, box in self._checkboxes.items():
            data[key] = box.isChecked()
        for key, combo in self._combos.items():
            data[key] = combo.currentData()
        for key, spin in self._spins.items():
            data[key] = int(spin.value())
        for key, spin in self._dspins.items():
            data[key] = round(float(spin.value()), 2)
        for key, edit in self._edits.items():
            data[key] = edit.text().strip()
        for key, slider in self._sliders.items():
            data[key] = int(slider.value())
        for key, edit in self._hotkeys.items():
            data[key] = edit.text().strip() or self.DEFAULTS[key]
        data["default_color"] = self._picked_color()
        return data

    def reset_to_defaults(self) -> None:
        """全部控件回到 ``DEFAULTS``（来路不明的键按老规矩丢弃）。"""
        self._extra.clear()
        self._data = dict(self.DEFAULTS)
        self._apply(self._data)

    def load_values(self, values: dict) -> None:
        """重新灌入一组值（owner 在配置被外部改动后调用）。"""
        merged = dict(self.DEFAULTS)
        merged.update({k: v for k, v in (values or {}).items() if v is not None})
        self._data = merged
        self._apply(merged)

    # ---------------------------------------------------------------- 構建
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("settingsTabs")
        self.tabs.tabBar().setObjectName("mainTabBar")
        self.tabs.tabBar().setFont(T.ui_font(13))
        self.tabs.tabBar().setExpanding(False)
        self.tabs.tabBar().setDrawBase(False)

        self.tabs.addTab(self._build_general(), "常规")
        self.tabs.addTab(self._build_interface(), "界面")
        self.tabs.addTab(self._build_snip(), "截屏")
        self.tabs.addTab(self._build_paste(), "贴图")
        self.tabs.addTab(self._build_output(), "输出")
        self.tabs.addTab(self._build_control(), "控制")
        self.tabs.addTab(self._build_annotate(), "标注")
        self.tabs.addTab(self._build_translate(), "翻译")
        self.tabs.addTab(self._build_about(), "关于")
        root.addWidget(self.tabs, 1)
        root.addWidget(self._build_buttons())

        # 只读汇总页（控制 / 全局热键、贴图 / 热键）要跟着复选框实时变
        for box in self._checkboxes.values():
            box.toggled.connect(lambda _=False: self._refresh_hotkey_summary())

    # -- 通用零件 ---------------------------------------------------------
    def _page(self, margins=(20, 16, 20, 16)):
        """一个带统一内边距的标签页 → ``(page, vbox)``。"""
        page = QWidget(self)
        page.setObjectName("settingsPage")
        box = QVBoxLayout(page)
        box.setContentsMargins(*margins)
        box.setSpacing(10)
        return page, box


    def _hint(self, text: str, parent: QWidget) -> QLabel:
        label = QLabel(text, parent)
        label.setObjectName("hint")
        label.setFont(T.ui_font(11))
        label.setWordWrap(True)
        return label

    def _field_label(self, text: str, parent: QWidget) -> QLabel:
        label = QLabel(text, parent)
        label.setObjectName("fieldLabel")
        label.setFont(T.ui_font(12))
        label.setFixedWidth(LABEL_W)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return label

    def _field(self, parent: QWidget, caption: str, *widgets,
               hint: str = "", grow: bool = False) -> QWidget:
        """一行「左标签 + 右控件」，可选下方说明文字（与控件左边缘对齐）。"""
        wrap = QWidget(parent)
        col = QVBoxLayout(wrap)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(GAP)
        row.addWidget(self._field_label(caption, wrap))
        for index, widget in enumerate(widgets):
            last = index == len(widgets) - 1
            row.addWidget(widget, 1 if (grow and last) else 0)
        if not grow:
            row.addStretch(1)
        col.addLayout(row)

        if hint:
            hint_row = QHBoxLayout()
            hint_row.setContentsMargins(0, 0, 0, 0)
            hint_row.addSpacing(LABEL_W + GAP)
            hint_row.addWidget(self._hint(hint, wrap), 1)
            col.addLayout(hint_row)
        return wrap

    def _group(self, parent: QWidget, title: str, spacing: int = 8):
        """``QGroupBox`` 分组，标题 13px 加粗，1px 边框（边框在 ui_theme 里）。"""
        box = QGroupBox(title, parent)
        box.setObjectName("settingsGroup")
        box.setFont(T.ui_font(13, True))
        col = QVBoxLayout(box)
        col.setContentsMargins(14, 18, 14, 12)
        col.setSpacing(spacing)
        return box, col

    def _checks(self, parent: QWidget, entries) -> QWidget:
        """竖排 checkbox，行距 8px，整体缩进到控件列。

        ``entries`` 每项是 ``(key, 文字)`` / ``(key, 文字, tooltip)`` /
        ``(key, 文字, tooltip, info)``。
        """
        wrap = QWidget(parent)
        col = QVBoxLayout(wrap)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        for entry in entries:
            key, text = entry[0], entry[1]
            tip = entry[2] if len(entry) > 2 else ""
            info = entry[3] if len(entry) > 3 else ""
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            row.addSpacing(LABEL_W + GAP - 6)
            box = TickCheckBox(text, wrap)
            box.setFont(T.ui_font(12))
            box.setCursor(Qt.CursorShape.PointingHandCursor)
            if tip:
                box.setToolTip(tip)
            self._checkboxes[key] = box
            row.addWidget(box)
            if info:
                row.addWidget(self._info_button(wrap, info))
            row.addStretch(1)
            col.addLayout(row)
        return wrap

    def _info_button(self, parent: QWidget, tip: str) -> QToolButton:
        """圆圈里一个 i：Snipaste 用来说明「这个选项有什么副作用」。"""
        button = QToolButton(parent)
        button.setObjectName("infoButton")
        button.setText("i")
        button.setToolTip(tip)
        button.setCursor(Qt.CursorShape.WhatsThisCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return button

    def _combo(self, parent: QWidget, key: str, width: int = 190) -> QComboBox:
        """下拉框：选项与顺序统统来自 ``config.VALID_VALUES[key]``。"""
        combo = QComboBox(parent)
        combo.setFont(T.ui_font(12))
        labels = VALUE_LABELS.get(key, {})
        for value in cfg.VALID_VALUES[key]:
            combo.addItem(labels.get(value, value), value)
        combo.setFixedWidth(width)
        combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._combos[key] = combo
        return combo

    def _spin(self, parent: QWidget, key: str, suffix: str = "",
              width: int = 90) -> QSpinBox:
        """整数输入框：范围来自 ``config.RANGES[key]``。"""
        spin = QSpinBox(parent)
        spin.setFont(T.ui_font(12))
        spin.setRange(*cfg.RANGES[key])
        spin.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if suffix:
            spin.setSuffix(suffix)
        spin.setFixedWidth(width)
        self._spins[key] = spin
        return spin

    def _dspin(self, parent: QWidget, key: str, suffix: str = "",
               width: int = 100) -> QDoubleSpinBox:
        """小数输入框：范围来自 ``config.RANGES[key]``。"""
        spin = QDoubleSpinBox(parent)
        spin.setFont(T.ui_font(12))
        spin.setRange(*cfg.RANGES[key])
        spin.setDecimals(1)
        spin.setSingleStep(1.0)
        spin.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if suffix:
            spin.setSuffix(suffix)
        spin.setFixedWidth(width)
        self._dspins[key] = spin
        return spin

    def _line(self, parent: QWidget, key: str, placeholder: str = "") -> QLineEdit:
        edit = QLineEdit(parent)
        edit.setFont(T.ui_font(12))
        if placeholder:
            edit.setPlaceholderText(placeholder)
        edit.setMinimumWidth(240)
        self._edits[key] = edit
        return edit

    def _slider(self, parent: QWidget, key: str, suffix: str = "",
                width: int = 190) -> QWidget:
        """滑块 + 右侧数值（数值宽度固定，拖动时整行不会跳动）。

        范围来自 ``config.RANGES[key]``。
        """
        wrap = QWidget(parent)
        row = QHBoxLayout(wrap)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        slider = QSlider(Qt.Orientation.Horizontal, wrap)
        slider.setRange(*cfg.RANGES[key])
        slider.setSingleStep(1)
        slider.setPageStep(1)
        slider.setFixedWidth(width)
        slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sliders[key] = slider
        value = QLabel("", wrap)
        value.setObjectName("valueLabel")
        value.setFont(T.ui_font(12, True))
        value.setFixedWidth(44)
        row.addWidget(slider)
        row.addWidget(value)
        row.addStretch(1)
        slider.valueChanged.connect(
            lambda number, lab=value, suf=suffix: lab.setText("%d%s" % (number, suf)))
        return wrap

    def _hotkey_field(self, parent: QWidget, key: str, caption: str,
                      hint: str = "") -> QWidget:
        """热键行：录制框 + 「录制」按钮（录制中按钮变「取消」）。"""
        edit = HotkeyEdit(_as_text(self._data.get(key), self.DEFAULTS[key]), parent)
        self._hotkeys[key] = edit
        button = QPushButton("录制", parent)
        button.setFont(T.ui_font(12))
        button.setFixedWidth(64)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda _=False, e=edit: self._toggle_record(e))
        edit.recordingChanged.connect(
            lambda on, b=button: b.setText("取消" if on else "录制"))
        edit.textChanged.connect(lambda _="": self._refresh_hotkey_summary())
        setattr(self, key + "_record_btn", button)
        return self._field(parent, caption, edit, button, hint=hint)

    @staticmethod
    def _sub_tabs(parent: QWidget) -> QTabWidget:
        """主标签里的二级 ``QTabWidget``（Snipaste 的 ``tab_snip_behavior`` 结构）。

        **不开** ``documentMode``：它会让标签栏用调色板的 Base 色自绘一条浅色底，
        在深色主题里就是一条白杠（实测过）。外观全部交给 ui_theme 的 QSS。
        """
        tabs = QTabWidget(parent)
        tabs.setObjectName("subTabs")
        tabs.tabBar().setObjectName("subTabBar")
        tabs.tabBar().setFont(T.ui_font(12))
        tabs.tabBar().setExpanding(False)
        tabs.tabBar().setDrawBase(False)
        return tabs

    def _readout_row(self, group, col, caption: str) -> QLabel:
        """「截图   F1（全局生效）」这种只读汇总行，返回可刷新的值标签。"""
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(GAP)
        name = QLabel(caption, group)
        name.setObjectName("fieldLabel")
        name.setFont(T.ui_font(12))
        name.setFixedWidth(LABEL_W)
        name.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        value = QLabel("", group)
        value.setFont(T.ui_font(12))
        row.addWidget(name)
        row.addWidget(value)
        row.addStretch(1)
        col.addLayout(row)
        return value

    # -- 1 常规 -----------------------------------------------------------
    def _build_general(self) -> QWidget:
        page, box = self._page()

        box.addWidget(self._field(
            page, "显示语言", self._combo(page, "language")))

        box.addWidget(self._checks(page, (
            ("autostart", "开机启动",
             "写入注册表 HKCU\\…\\Run，登录 Windows 后自动运行本程序。"),
            ("start_minimized", "启动时最小化到托盘",
             "启动后不弹出主面板，只在托盘区留一个图标。"),
            ("as_admin", "以管理员身份运行",
             "勾选后每次启动都会请求管理员权限；这样能截到 UAC 保护窗口、"
             "并把贴图置顶到管理员程序之上。",
             "需要重启程序才生效；每次启动都会弹一次 UAC 授权框，"
             "不想每次都点同意就别开。"),
            ("keep_responsive", "保持快速响应",
             "截图界面独立响应输入，多显示器 / 大分辨率下更跟手，代价是内存占用略高。"),
            ("enhanced_tray_menu", "增强版托盘菜单",
             "托盘右键菜单带最近截图与常用项；取消勾选则退回系统精简菜单。"),
        )))

        box.addSpacing(4)
        box.addWidget(self._field(
            page, "日志级别", self._combo(page, "log_level"),
            hint="写进 %s 下的日志；遇到崩溃时切到「调试」。" % config_directory()))

        # ---- 配置文件存储位置 ----
        group, col = self._group(page, "配置文件存储位置")
        path_edit = QLineEdit(self.chosen_config_path, group)
        path_edit.setObjectName("pathEdit")
        path_edit.setFont(T.ui_font(12))
        path_edit.setReadOnly(True)
        path_edit.setEnabled(False)
        path_edit.setCursorPosition(0)
        self.config_path_edit = path_edit
        col.addWidget(path_edit)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(8)
        for text, slot in (("打开所在文件夹", self._open_config_folder),
                           ("打开", self._open_config_file),
                           ("更改…", self._choose_config_folder)):
            button = QPushButton(text, group)
            button.setFont(T.ui_font(12))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, fn=slot: fn())
            buttons.addWidget(button)
        buttons.addStretch(1)
        col.addLayout(buttons)
        col.addWidget(self._hint(
            "配置以 JSON 明文保存；改目录要重启程序才会读到新位置。"
            "「更改…」只记录选择，真正的迁移由 config 模块负责。", group))
        box.addWidget(group)

        # 状态行默认不占位：640x520 最小尺寸下 常规 页只差 4px 就挤，
        # 空标签白占 16px。只有真的点了「打开/更改…」才显示。
        self.config_status = QLabel("", page)
        self.config_status.setObjectName("hint")
        self.config_status.setFont(T.ui_font(11))
        self.config_status.setWordWrap(True)
        self.config_status.setVisible(False)
        box.addWidget(self.config_status)

        box.addStretch(1)
        return page

    # -- 2 界面（3 子页）--------------------------------------------------
    def _build_interface(self) -> QWidget:
        page, box = self._page(margins=(12, 10, 12, 12))
        tabs = self._sub_tabs(page)
        self.sub_tabs["界面"] = tabs

        # 界面 / 常规
        sub, sub_box = self._page()
        group, col = self._group(sub, "外观")
        col.addWidget(self._field(sub, "主题", self._combo(sub, "theme"),
                                  hint="深色跟随工具条配色；浅色在强光环境下更清楚。"))
        col.addWidget(self._field(sub, "界面字号",
                                  self._spin(sub, "ui_font_px", " px"),
                                  hint="菜单、标签与正文的基础字号（10–20 px，默认 12）；"
                                       "改完要重启程序才生效。"))
        sub_box.addWidget(group)

        group, col = self._group(sub, "选区锚点")
        col.addWidget(self._checks(sub, (
            ("show_anchors", "显示选中锚点", "截图选区四角与中点的小方块。"),
        )))
        col.addWidget(self._field(sub, "锚点大小",
                                  self._spin(sub, "anchor_size", " px"),
                                  hint="越大越好抓。"))
        sub_box.addWidget(group)
        sub_box.addStretch(1)
        tabs.addTab(sub, "常规")

        # 界面 / 工具栏
        sub, sub_box = self._page()
        group, col = self._group(sub, "工具条")
        col.addWidget(self._field(sub, "图标大小",
                                  self._spin(sub, "toolbar_icon_size", " px"),
                                  hint="截图后那条工具条上的图标边长。"))
        col.addWidget(self._checks(sub, (
            ("auto_crosslines", "自动十字线", "移动鼠标时显示贯穿屏幕的十字辅助线。"),
        )))
        sub_box.addWidget(group)
        sub_box.addStretch(1)
        tabs.addTab(sub, "工具栏")

        # 界面 / 放大镜
        sub, sub_box = self._page()
        group, col = self._group(sub, "放大镜")
        col.addWidget(self._checks(sub, (
            ("magnifier_default", "截屏时默认开启放大镜", ""),
        )))
        col.addWidget(self._field(sub, "放大倍率",
                                  self._spin(sub, "magnifier_zoom", "x"),
                                  hint="每个屏幕像素放大成几倍。"))
        col.addWidget(self._field(sub, "放大镜尺寸",
                                  self._spin(sub, "magnifier_size", " px"),
                                  hint="放大镜窗口边长。"))
        sub_box.addWidget(group)
        sub_box.addStretch(1)
        tabs.addTab(sub, "放大镜")

        box.addWidget(tabs, 1)
        return page

    # -- 3 截屏（3 子页）--------------------------------------------------
    def _build_snip(self) -> QWidget:
        page, box = self._page(margins=(12, 10, 12, 12))
        tabs = self._sub_tabs(page)
        self.sub_tabs["截屏"] = tabs

        # 截屏 / 行为
        sub, sub_box = self._page()
        group, col = self._group(sub, "截图")
        col.addWidget(self._hotkey_field(
            sub, "hotkey_snip", "热键",
            hint="点「录制」后按下组合键，Esc 取消；字母键需要带 Ctrl / Alt / Shift。"))
        col.addWidget(self._field(sub, "延时截图",
                                  self._spin(sub, "snip_delay_s", " 秒"),
                                  hint="0 表示立刻开始；想先摆好窗口就调大。"))
        sub_box.addWidget(group)

        group, col = self._group(sub, "捕获内容")
        col.addWidget(self._checks(sub, (
            ("capture_cursor", "捕获鼠标指针", "截图里带上鼠标指针形状。"),
            ("show_coordinate", "显示屏幕坐标", "截屏时实时显示光标坐标与选区尺寸。"),
        )))
        sub_box.addWidget(group)
        sub_box.addStretch(1)
        tabs.addTab(sub, "行为")

        # 截屏 / 显示
        sub, sub_box = self._page()
        group, col = self._group(sub, "选区")
        col.addWidget(self._field(
            sub, "默认形状", self._combo(sub, "default_shape"),
            hint="每次开始截图时沿用的选区形状，截图过程中可以随时切换。"))
        sub_box.addWidget(group)
        sub_box.addStretch(1)
        tabs.addTab(sub, "显示")

        # 截屏 / 热键
        sub, sub_box = self._page()
        group, col = self._group(sub, "按键行为")
        col.addWidget(self._checks(sub, (
            ("hotkey_snip_global", "全局生效",
             "勾选后截图热键在任意程序前台时都生效（需要注册全局热键）。"),
            ("hotkey_esc_cancel", "Esc 取消截图", ""),
            ("hotkey_enter_copy", "Enter 直接复制", ""),
        )))
        sub_box.addWidget(group)
        sub_box.addWidget(self._hint(
            "全局热键与别的程序冲突时注册会失败，并在状态栏提示；"
            "此时可换一个组合键，或取消「全局生效」改用窗口内热键。", sub))
        sub_box.addStretch(1)
        tabs.addTab(sub, "热键")

        box.addWidget(tabs, 1)
        return page

    # -- 4 贴图（4 子页）--------------------------------------------------
    def _build_paste(self) -> QWidget:
        page, box = self._page(margins=(12, 10, 12, 12))
        tabs = self._sub_tabs(page)
        self.sub_tabs["贴图"] = tabs

        # 贴图 / 行为
        sub, sub_box = self._page()
        group, col = self._group(sub, "贴图")
        col.addWidget(self._hotkey_field(
            sub, "hotkey_pin", "热键",
            hint="点「录制」后按下组合键，Esc 取消；字母键需要带 Ctrl / Alt / Shift。"))
        sub_box.addWidget(group)

        group, col = self._group(sub, "行为")
        col.addWidget(self._checks(sub, (
            ("hotkey_pin_global", "全局生效",
             "贴图热键在任意程序前台时都生效（需要注册全局热键）。"),
            ("double_click_quit", "双击关闭贴图", "双击贴图窗口即关闭它。"),
            ("pin_over_desktops", "在所有虚拟桌面显示",
             "Windows 10/11 多桌面时，贴图跟着你切到每一个桌面。"),
        )))
        sub_box.addWidget(group)
        sub_box.addStretch(1)
        tabs.addTab(sub, "行为")

        # 贴图 / 转换
        sub, sub_box = self._page()
        group, col = self._group(sub, "缩放")
        col.addWidget(self._checks(sub, (
            ("zoom_at_cursor", "以光标为中心缩放", "滚轮缩放时固定光标下的那一点。"),
        )))
        sub_box.addWidget(group)

        group, col = self._group(sub, "不透明度")
        col.addWidget(self._field(
            sub, "默认不透明度",
            self._slider(sub, "paster_opacity", "%"),
            hint="新贴图的初始不透明度。"))
        sub_box.addWidget(group)
        sub_box.addStretch(1)
        tabs.addTab(sub, "转换")

        # 贴图 / 显示
        sub, sub_box = self._page()
        group, col = self._group(sub, "外观")
        col.addWidget(self._checks(sub, (
            ("paster_shadow", "贴图阴影", "贴图窗口投一层柔和阴影，和桌面区分得更清楚。"),
        )))
        sub_box.addWidget(group)
        sub_box.addStretch(1)
        tabs.addTab(sub, "显示")

        # 贴图 / 热键（只读汇总，改键在「行为」里）
        sub, sub_box = self._page()
        group, col = self._group(sub, "当前贴图热键")
        self.pin_scope_label = self._readout_row(group, col, "贴图热键")
        self.pin_quit_label = self._readout_row(group, col, "双击关闭")
        sub_box.addWidget(group)
        sub_box.addWidget(self._hint(
            "热键本身与「全局生效」开关都在「行为」子页里改；这一页只是汇总。"
            "全局注册失败通常是别的程序先占了同一个组合键。", sub))
        sub_box.addStretch(1)
        tabs.addTab(sub, "热键")

        box.addWidget(tabs, 1)
        return page

    # -- 5 输出（2 子页）--------------------------------------------------
    def _build_output(self) -> QWidget:
        page, box = self._page(margins=(12, 10, 12, 12))
        tabs = self._sub_tabs(page)
        self.sub_tabs["输出"] = tabs

        # 输出 / 剪贴板
        sub, sub_box = self._page()
        group, col = self._group(sub, "剪贴板")
        col.addWidget(self._field(
            sub, "复制格式", self._combo(sub, "copy_format"),
            hint="PNG 无损、体积大；JPG 有损、体积小，适合直接粘进聊天窗口。"))
        sub_box.addWidget(group)
        sub_box.addStretch(1)
        tabs.addTab(sub, "剪贴板")

        # 输出 / 文件
        sub, sub_box = self._page()
        group, col = self._group(sub, "保存")
        save_dir = self._line(sub, "save_dir", default_save_dir())
        browse = QPushButton("浏览…", sub)
        browse.setFont(T.ui_font(12))
        browse.setFixedWidth(74)
        browse.setCursor(Qt.CursorShape.PointingHandCursor)
        browse.clicked.connect(lambda _=False: self._browse_save_dir())
        col.addWidget(self._field(sub, "保存目录", save_dir, browse, grow=True,
                                  hint="留空或目录不存在时退回「图片」文件夹。"))
        col.addWidget(self._field(
            sub, "文件名模板", self._line(sub, "filename_pattern"), grow=True,
            hint="支持 %Y %m %d %H %M %S 占位符，例如 截图_%Y-%m-%d_%H-%M-%S.png。"))
        sub_box.addWidget(group)

        group, col = self._group(sub, "格式")
        col.addWidget(self._field(
            sub, "图片格式", self._combo(sub, "image_format"),
            hint="保存时默认使用的编码格式。"))
        col.addWidget(self._field(
            sub, "JPEG 质量", self._slider(sub, "jpeg_quality", "%"),
            hint="只影响 JPG；PNG 是无损的，不吃这个值。"))
        col.addWidget(self._checks(sub, (
            ("remember_last_ext", "记住上次使用的格式",
             "下次保存时沿用上一次手动选的扩展名。"),
        )))
        sub_box.addWidget(group)
        sub_box.addStretch(1)
        tabs.addTab(sub, "文件")

        box.addWidget(tabs, 1)
        return page

    # -- 6 控制（3 子页，全部只读展示）-------------------------------------
    def _build_control(self) -> QWidget:
        page, box = self._page(margins=(12, 10, 12, 12))
        tabs = self._sub_tabs(page)
        self.sub_tabs["控制"] = tabs

        # 控制 / 全局热键
        sub, sub_box = self._page()
        group, col = self._group(sub, "已注册的全局热键")
        self.snip_global_label = self._readout_row(group, col, "截图")
        self.pin_global_label = self._readout_row(group, col, "贴图")
        sub_box.addWidget(group)
        sub_box.addWidget(self._hint(
            "这两个热键的按键本身在「截屏 / 热键」和「贴图 / 热键」里改，"
            "「全局生效」开关也在同样的子页里；这里只是汇总当前状态。"
            "注册失败通常是别的程序先占了同一个组合键。", sub))
        sub_box.addStretch(1)
        tabs.addTab(sub, "全局热键")

        # 控制 / 鼠标
        sub, sub_box = self._page()
        group, col = self._group(sub, "鼠标操作")
        for text in ("拖拽选区 —— 按住左键拉出截图范围",
                     "滚轮调线宽 —— 标注笔的粗细随滚轮增减",
                     "右键取消 —— 中途放弃本次截图"):
            label = QLabel(text, group)
            label.setFont(T.ui_font(12))
            col.addWidget(label)
        sub_box.addWidget(group)
        sub_box.addWidget(self._hint("鼠标操作是本程序写死的手感，不做成配置项。", sub))
        sub_box.addStretch(1)
        tabs.addTab(sub, "鼠标")

        # 控制 / 快捷键
        sub, sub_box = self._page()
        group, col = self._group(sub, "程序内快捷键")
        for keys, what in SHORTCUT_TABLE:
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(12)
            key_label = QLabel(keys, group)
            key_label.setObjectName("keyCap")
            key_label.setFont(T.ui_font(12, True))
            key_label.setFixedWidth(96)
            key_label.setAlignment(Qt.AlignmentFlag.AlignRight
                                   | Qt.AlignmentFlag.AlignVCenter)
            text_label = QLabel(what, group)
            text_label.setFont(T.ui_font(12))
            row.addWidget(key_label)
            row.addWidget(text_label)
            row.addStretch(1)
            col.addLayout(row)
        sub_box.addWidget(group)
        sub_box.addWidget(self._hint(
            "这些是编辑时的固定快捷键，跟随键盘布局，不可改。", sub))
        sub_box.addStretch(1)
        tabs.addTab(sub, "快捷键")

        box.addWidget(tabs, 1)
        return page

    # -- 7 标注 -----------------------------------------------------------
    def _build_annotate(self) -> QWidget:
        page, box = self._page()
        group, col = self._group(page, "默认画笔")

        swatches = QWidget(group)
        swatch_row = QHBoxLayout(swatches)
        swatch_row.setContentsMargins(0, 0, 0, 0)
        swatch_row.setSpacing(8)
        self.swatches: list[ColorSwatch] = []
        for hex_color in T.PALETTE:
            chip = ColorSwatch(hex_color, swatches)
            chip.clicked.connect(lambda _=False, c=chip: self._pick_swatch(c))
            swatch_row.addWidget(chip)
            self.swatches.append(chip)
        swatch_row.addStretch(1)
        col.addWidget(self._field(page, "默认颜色", swatches, grow=True))

        self.color_value = QLabel("", group)
        self.color_value.setObjectName("valueLabel")
        self.color_value.setFont(T.ui_font(11))
        hex_row = QHBoxLayout()
        hex_row.setContentsMargins(0, 0, 0, 0)
        hex_row.addSpacing(LABEL_W + GAP)
        hex_row.addWidget(self.color_value)
        hex_row.addStretch(1)
        col.addLayout(hex_row)

        col.addWidget(self._field(page, "默认线宽",
                                  self._slider(page, "default_width"),
                                  hint="1 最细 → 5 最粗；滚轮也能调。"))
        col.addWidget(self._field(page, "文字字号",
                                  self._spin(page, "default_font_px", " px"),
                                  hint="标注文字默认大小。"))
        col.addWidget(self._field(page, "画笔档数",
                                  self._spin(page, "pen_sizes", " 档"),
                                  hint="工具条上可循环切换的笔宽数量。"))
        box.addWidget(group)

        group, col = self._group(page, "预览")
        self.preview = QLabel("示例文字 Aa 123", group)
        self.preview.setMinimumHeight(48)
        col.addWidget(self.preview)
        box.addWidget(group)

        box.addStretch(1)
        self._sync_color(self._color_index)
        return page

    # -- 8 翻译 -----------------------------------------------------------
    def _build_translate(self) -> QWidget:
        page, box = self._page()
        group, col = self._group(page, "翻译")
        col.addWidget(self._field(
            page, "目标语言", self._combo(page, "translate_target"),
            hint="译文要译成的语言。"))
        col.addWidget(self._field(
            page, "译文显示方式", self._combo(page, "translate_mode"),
            hint="独立窗口：另开一个窗口；覆盖原图：直接把译文画在原文位置；"
                 "原文下方：原文与译文上下并列。"))
        col.addSpacing(4)
        col.addWidget(self._checks(page, (
            ("translate_show_source", "显示原文（原文与译文一起显示）", ""),
        )))
        box.addWidget(group)

        group, col = self._group(page, "API")
        col.addWidget(self._field(
            page, "API 地址", self._line(page, "api_base", "http://127.0.0.1:3065/v1"),
            grow=True))
        col.addWidget(self._field(
            page, "模型名", self._line(page, "api_model", "deepseek-v4.1-flash"),
            grow=True))
        col.addWidget(self._field(
            page, "超时", self._dspin(page, "api_timeout_s", " 秒"),
            hint="单次请求最长等待时间。"))
        col.addWidget(self._hint("留空则复用 Screen Translator 已配置的 API。", group))
        box.addWidget(group)

        box.addStretch(1)
        return page

    # -- 9 关于 -----------------------------------------------------------
    def _build_about(self) -> QWidget:
        page, box = self._page()

        head = QHBoxLayout()
        head.setSpacing(14)
        logo = QLabel(page)
        logo.setObjectName("appLogo")
        logo.setPixmap(T.make_icon("mark", T.ACCENT, 26).pixmap(30, 30))
        logo.setFixedSize(46, 46)
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        head.addWidget(logo)

        titles = QVBoxLayout()
        titles.setSpacing(3)
        name = QLabel("截图贴图", page)
        name.setFont(T.ui_font(16, True))
        version = QLabel("版本 " + self.version, page)
        version.setObjectName("hint")
        version.setFont(T.ui_font(11))
        titles.addWidget(name)
        titles.addWidget(version)
        head.addLayout(titles)
        head.addStretch(1)
        box.addLayout(head)

        box.addSpacing(6)
        group, col = self._group(page, "运行环境")
        for caption, value in (
            ("PySide6", self._pyside_version()),
            ("Python", platform.python_version() + "  ·  " + platform.machine()),
            ("OCR 后端", "启动时检测"),
            ("翻译后端", "启动时检测"),
        ):
            label = QLabel(value, group)
            label.setFont(T.ui_font(12))
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(GAP)
            row.addWidget(self._field_label(caption, group))
            row.addWidget(label)
            row.addStretch(1)
            col.addLayout(row)
        box.addWidget(group)

        group, col = self._group(page, "配置与许可")
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(8)
        open_dir = QPushButton("打开配置目录", group)
        open_dir.setFont(T.ui_font(12))
        open_dir.setCursor(Qt.CursorShape.PointingHandCursor)
        open_dir.clicked.connect(lambda _=False: self._open_config_folder())
        license_btn = QPushButton("开源许可", group)
        license_btn.setFont(T.ui_font(12))
        license_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        license_btn.clicked.connect(lambda _=False: self._show_licenses())
        buttons.addWidget(open_dir)
        buttons.addWidget(license_btn)
        buttons.addStretch(1)
        col.addLayout(buttons)
        col.addWidget(self._hint(config_directory(), group))
        box.addWidget(group)

        box.addSpacing(4)
        copyright_row = QLabel(
            "© 2026 截图贴图  ·  基于 PySide6（LGPLv3）与 Python（PSF）构建"
            "  ·  界面参考 Snipaste", page)
        copyright_row.setObjectName("hint")
        copyright_row.setFont(T.ui_font(11))
        copyright_row.setWordWrap(True)
        box.addWidget(copyright_row)

        box.addStretch(1)
        return page

    @staticmethod
    def _pyside_version() -> str:
        try:
            import PySide6
            return getattr(PySide6, "__version__", "未知")
        except Exception:                       # noqa: BLE001 - 显示用，不能崩
            return "未知"

    # -- 底部按钮栏 -------------------------------------------------------
    def _build_buttons(self) -> QWidget:
        bar = QWidget(self)
        bar.setObjectName("buttonBar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        self.help_btn = QToolButton(bar)
        self.help_btn.setObjectName("helpButton")
        self.help_btn.setText("?")
        self.help_btn.setToolTip("帮助")
        self.help_btn.setCursor(Qt.CursorShape.WhatsThisCursor)
        self.help_btn.setFixedSize(26, 26)
        self.help_btn.clicked.connect(lambda _=False: self._show_help())
        row.addWidget(self.help_btn)
        row.addStretch(1)

        self.reset_btn = QPushButton("恢复默认", bar)
        self.reset_btn.setFont(T.ui_font(12))
        self.reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_btn.clicked.connect(lambda _=False: self.reset_to_defaults())
        row.addWidget(self.reset_btn)

        self.cancel_btn = QPushButton("取消", bar)
        self.cancel_btn.setFont(T.ui_font(12))
        self.cancel_btn.setFixedWidth(88)
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.clicked.connect(lambda _=False: self.reject())
        row.addWidget(self.cancel_btn)

        self.ok_btn = QPushButton("确定", bar)
        self.ok_btn.setObjectName("primaryButton")
        self.ok_btn.setFont(T.ui_font(12, True))
        self.ok_btn.setFixedWidth(88)
        self.ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ok_btn.setDefault(True)
        self.ok_btn.clicked.connect(lambda _=False: self._on_ok())
        row.addWidget(self.ok_btn)
        return bar

    # ------------------------------------------------------------- 填值
    def _apply(self, data: dict) -> None:
        for key, box in self._checkboxes.items():
            box.setChecked(_as_bool(data.get(key), bool(self.DEFAULTS[key])))
        for key, combo in self._combos.items():
            self._select(combo, data.get(key))
        for key, spin in self._spins.items():
            spin.setValue(_as_int(data.get(key), int(self.DEFAULTS[key]),
                                  spin.minimum(), spin.maximum()))
        for key, spin in self._dspins.items():
            spin.setValue(_as_float(data.get(key), float(self.DEFAULTS[key]),
                                    spin.minimum(), spin.maximum()))
        for key, edit in self._edits.items():
            edit.setText(_as_text(data.get(key), self.DEFAULTS[key]))
            edit.setCursorPosition(0)
        for key, slider in self._sliders.items():
            slider.setValue(_as_int(data.get(key), int(self.DEFAULTS[key]),
                                    slider.minimum(), slider.maximum()))
        for key, edit in self._hotkeys.items():
            edit.stop_recording(restore=False)
            edit.setText(_as_text(data.get(key), self.DEFAULTS[key]))

        self._sync_color(self._color_from(data.get("default_color")))
        self._refresh_hotkey_summary()
        self._refresh_preview()

    @staticmethod
    def _select(combo: QComboBox, value) -> None:
        index = combo.findData(value)
        combo.setCurrentIndex(index if index >= 0 else 0)

    # ------------------------------------------------------------- 交互
    @staticmethod
    def _toggle_record(edit: HotkeyEdit) -> None:
        if edit.recording:
            edit.stop_recording()
        else:
            edit.start_recording()

    def _refresh_hotkey_summary(self) -> None:
        """控制 / 全局热键 的只读汇总，跟着热键框和开关实时变。"""
        for label, key, flag_key in (
            (getattr(self, "snip_global_label", None), "hotkey_snip",
             "hotkey_snip_global"),
            (getattr(self, "pin_global_label", None), "hotkey_pin",
             "hotkey_pin_global"),
        ):
            if label is None:
                continue
            edit = self._hotkeys.get(key)
            text = edit.text().strip() if edit is not None else ""
            if not text or text == "按下快捷键…":
                text = self.DEFAULTS[key]
            box = self._checkboxes.get(flag_key)
            scope = "全局生效" if (box is not None and box.isChecked()) else "仅窗口内"
            label.setText("%s（%s）" % (text, scope))

        # 贴图 / 热键 的只读汇总
        pin_scope = getattr(self, "pin_scope_label", None)
        if pin_scope is not None:
            text = self._hotkeys["hotkey_pin"].text().strip() or self.DEFAULTS["hotkey_pin"]
            scope = ("全局生效" if self._checkboxes["hotkey_pin_global"].isChecked()
                     else "仅窗口内")
            pin_scope.setText("%s（%s）" % (text, scope))
        pin_quit = getattr(self, "pin_quit_label", None)
        if pin_quit is not None:
            pin_quit.setText("开启" if self._checkboxes["double_click_quit"].isChecked()
                             else "关闭")

    def _browse_save_dir(self) -> None:
        edit = self._edits["save_dir"]
        start = edit.text().strip() or os.path.expanduser("~")
        picked = QFileDialog.getExistingDirectory(self, "选择保存目录", start)
        if picked:
            edit.setText(os.path.normpath(picked))

    def _open_config_folder(self) -> None:
        path = os.path.dirname(self.chosen_config_path)
        try:
            os.makedirs(path, exist_ok=True)
        except OSError as exc:
            self._status("创建目录失败：" + str(exc)[:70])
            return
        self._reveal(path, "已打开配置目录：" + path)

    def _open_config_file(self) -> None:
        path = self.chosen_config_path
        if not os.path.exists(path):
            directory = os.path.dirname(path)
            try:
                os.makedirs(directory, exist_ok=True)
            except OSError as exc:
                self._status("创建目录失败：" + str(exc)[:70])
                return
            self._status("配置文件还没生成（首次保存后出现）：" + path)
            self._reveal(directory, "已打开配置目录：" + directory)
            return
        self._reveal(path, "已打开：" + path)

    def _choose_config_folder(self) -> None:
        start = os.path.dirname(self.chosen_config_path)
        picked = QFileDialog.getExistingDirectory(self, "选择配置文件所在文件夹", start)
        if not picked:
            return
        self.chosen_config_path = os.path.join(os.path.normpath(picked), "config.json")
        self.config_path_edit.setText(self.chosen_config_path)
        self.config_path_edit.setCursorPosition(0)
        self._status("已选择：%s（迁移由 config 模块负责，重启后生效）"
                     % self.chosen_config_path)

    def _reveal(self, path: str, message: str) -> None:
        if not hasattr(os, "startfile"):
            self._status("请手动打开：" + path)
            return
        try:
            os.startfile(path)  # noqa: S606 - 打开文件夹/文件就是这个按钮的功能
        except OSError as exc:
            self._status("打开失败：" + str(exc)[:70])
            return
        self._status(message)

    def _status(self, text: str) -> None:
        """配置目录三个按钮的结果回显（空文字 = 收起，不占版面）。"""
        label = getattr(self, "config_status", None)
        if label is not None:
            label.setText(text)
            label.setVisible(bool(text))

    def _show_help(self) -> None:
        QMessageBox.information(
            self, "帮助",
            "<b>首选项怎么找东西</b><br><br>"
            "· <b>常规</b>：语言、开机启动、管理员权限、日志级别、配置文件位置。<br>"
            "· <b>界面</b>：主题与字号、工具条图标、放大镜。<br>"
            "· <b>截屏</b>：截图热键与延时、坐标显示、选区形状、Esc/Enter 行为。<br>"
            "· <b>贴图</b>：贴图热键、双击关闭、虚拟桌面、不透明度与阴影。<br>"
            "· <b>输出</b>：复制格式、保存目录、文件名模板、JPEG 质量。<br>"
            "· <b>控制</b>：当前全局热键状态、鼠标操作、程序内快捷键（只读）。<br>"
            "· <b>标注</b> / <b>翻译</b>：本程序相对原版的增强项。<br><br>"
            "改完点「确定」立刻生效；「恢复默认」只改这个窗口里的值，按「取消」就不写盘。")

    def _show_licenses(self) -> None:
        QMessageBox.information(
            self, "开源许可",
            "<b>本程序使用的第三方组件</b><br><br>"
            "· <b>PySide6</b> / <b>PySide6-Essentials</b> —— LGPLv3<br>"
            "· <b>shiboken6</b> —— LGPLv3<br>"
            "· <b>Python</b> —— PSF License<br>"
            "· <b>Screen Translator</b>（OCR / 翻译后端接入）—— 随包分发，见 LICENSE<br>"
            "· <b>Qt</b> 6 —— LGPLv3 / 商业双许可<br><br>"
            "LGPLv3 全文见 Qt 官方站点；随程序分发的 Qt 库可替换。")

    # ------------------------------------------------------------- 颜色
    def _pick_swatch(self, chip: ColorSwatch) -> None:
        self._sync_color(self.swatches.index(chip))

    def _color_from(self, value) -> int:
        text = _as_text(value, T.PALETTE[0]).upper()
        palette = [c.upper() for c in T.PALETTE]
        return palette.index(text) if text in palette else 0

    def _sync_color(self, index: int) -> None:
        self._color_index = max(0, min(len(T.PALETTE) - 1, int(index)))
        for i, chip in enumerate(getattr(self, "swatches", [])):
            chip.setChecked(i == self._color_index)
        if hasattr(self, "color_value"):
            self.color_value.setText(T.PALETTE[self._color_index].upper())
        self._refresh_preview()

    def _picked_color(self) -> str:
        return T.PALETTE[max(0, min(len(T.PALETTE) - 1, self._color_index))]

    def _refresh_preview(self) -> None:
        preview = getattr(self, "preview", None)
        if preview is None:
            return
        preview.setFont(T.ui_font(int(self._spins["default_font_px"].value())))
        preview.setStyleSheet(
            "color: %s; background: %s; border: 1px solid %s;"
            " border-radius: 6px; padding: 8px 12px;"
            % (self._picked_color(), T.hex_color("FIELD_BG"),
               T.hex_color("FIELD_BORDER")))

    # --------------------------------------------------------------- 确定
    def _on_ok(self) -> None:
        self.saved.emit(self.values())
        self.accept()

