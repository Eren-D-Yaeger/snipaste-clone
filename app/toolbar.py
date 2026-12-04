"""The floating annotation tool bar that appears once an area is selected."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QSizePolicy,
                               QSlider, QToolButton, QVBoxLayout, QWidget)

import ui_theme as T
from scene import CaptureScene

TOOLS = [
    ("rect", "矩形 / 椭圆", "rect"),
    ("ellipse", "椭圆", "ellipse"),
    ("arrow", "箭头", "arrow"),
    ("line", "直线（拖拽画一条，Tab 切换直线/箭头）", "line"),
    ("pencil", "铅笔（滚轮或 1 / 2 调整粗细）", "pencil"),
    ("highlight", "荧光笔", "highlight"),
    ("mosaic", "马赛克", "mosaic"),
    ("text", "文字", "text"),
]


class Swatch(QToolButton):
    def __init__(self, color: str, parent=None):
        super().__init__(parent)
        self.color = QColor(color)
        self.setCheckable(True)
        self.setFixedSize(18, 18)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip(color.upper())

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(2, 2, self.width() - 4, self.height() - 4)
        p.setPen(QPen(QColor("#ffffff") if self.isChecked() else QColor(255, 255, 255, 70), 1.6))
        p.setBrush(self.color)
        p.drawEllipse(r)


class PaintBar(QWidget):
    toolPicked = Signal(str)
    colorPicked = Signal(QColor)
    widthPicked = Signal(int)
    fillToggled = Signal(bool)
    undoRequested = Signal()
    redoRequested = Signal()
    translateRequested = Signal()
    rotateRequested = Signal()
    cancelRequested = Signal()
    copyRequested = Signal()
    saveRequested = Signal()
    pinRequested = Signal()
    doneRequested = Signal()

    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool
                         | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setStyleSheet(T.bar_stylesheet())
        self.tool = None
        self._buttons: dict[str, QToolButton] = {}
        self._build()

    # ---------------------------------------------------------------- build
    def _tool_button(self, icon: str, tip: str, checkable: bool = False) -> QToolButton:
        b = QToolButton(self)
        b.setIcon(T.make_icon(icon, T.TEXT, T.ICON))
        b.setIconSize(QSize(T.ICON, T.ICON))
        b.setFixedSize(T.BTN, T.BTN)
        b.setToolTip(tip)
        b.setCheckable(checkable)
        b.setAutoRaise(True)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        return b

    def _separator(self) -> QFrame:
        f = QFrame(self)
        f.setFixedSize(1, T.SEP_H)
        f.setStyleSheet("background: rgba(255,255,255,0.16);")
        return f

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(T.BAR_PAD + 2, T.BAR_PAD, T.BAR_PAD + 2, T.BAR_PAD)
        outer.setSpacing(4)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(1)

        for tool, tip, icon in TOOLS:
            b = self._tool_button(icon, tip, True)
            b.clicked.connect(lambda _=False, t=tool: self.toolPicked.emit(t))
            self._buttons[tool] = b
            row.addWidget(b)

        row.addSpacing(T.SEP_MARGIN)
        row.addWidget(self._separator())
        row.addSpacing(T.SEP_MARGIN)

        # 翻译是"动作"而不是"工具"，所以不进 TOOLS 的互斥组
        self.translate_btn = self._tool_button("translate", "翻译选区 (Ctrl+G)")
        self.translate_btn.clicked.connect(self.translateRequested)
        row.addWidget(self.translate_btn)

        # 旋转也是"动作"：只改输出结果（保存/复制/贴图），不动选区与标注坐标
        self.rotate_btn = self._tool_button("rotate", "旋转结果 90°")
        self.rotate_btn.clicked.connect(self.rotateRequested)
        row.addWidget(self.rotate_btn)

        row.addSpacing(T.SEP_MARGIN)
        row.addWidget(self._separator())
        row.addSpacing(T.SEP_MARGIN)

        self.undo_btn = self._tool_button("undo", "撤销 (Ctrl+Z)")
        self.undo_btn.clicked.connect(self.undoRequested)
        row.addWidget(self.undo_btn)
        self.redo_btn = self._tool_button("redo", "重做 (Ctrl+Shift+Z)")
        self.redo_btn.clicked.connect(self.redoRequested)
        row.addWidget(self.redo_btn)

        row.addSpacing(T.SEP_MARGIN)
        row.addWidget(self._separator())
        row.addSpacing(T.SEP_MARGIN)

        self.cancel_btn = self._tool_button("close", "退出截图 (Esc)")
        self.cancel_btn.clicked.connect(self.cancelRequested)
        row.addWidget(self.cancel_btn)

        self.pin_btn = self._tool_button("pin", "贴到屏幕 (Ctrl+T)")
        self.pin_btn.clicked.connect(self.pinRequested)
        row.addWidget(self.pin_btn)

        self.save_btn = self._tool_button("save", "保存到文件 (Ctrl+S)")
        self.save_btn.clicked.connect(self.saveRequested)
        row.addWidget(self.save_btn)

        self.copy_btn = self._tool_button("copy", "复制到剪贴板 (Ctrl+C)")
        self.copy_btn.clicked.connect(self.copyRequested)
        row.addWidget(self.copy_btn)

        self.done_btn = self._tool_button("done", "完成 (Enter)")
        self.done_btn.clicked.connect(self.doneRequested)
        row.addWidget(self.done_btn)
        outer.addLayout(row)

        # --- second row: colour, pen width, fill ------------------------
        self.style_row = QWidget(self)
        self.style_row.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        style = QHBoxLayout(self.style_row)
        style.setContentsMargins(2, 0, 2, 0)
        style.setSpacing(3)

        self.swatches: list[Swatch] = []
        for hex_color in T.PALETTE:
            sw = Swatch(hex_color, self.style_row)
            sw.clicked.connect(lambda _=False, s=sw: self._pick_swatch(s))
            style.addWidget(sw)
            self.swatches.append(sw)

        style.addSpacing(5)
        style.addWidget(self._separator())
        style.addSpacing(5)

        width_label = QLabel("宽度", self.style_row)
        width_label.setFont(T.ui_font(9))
        width_label.setStyleSheet("color: #b9b9bd;")
        width_label.setFixedSize(30, 20)
        width_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        width_label.setWordWrap(False)
        style.addWidget(width_label)

        self.width_slider = QSlider(Qt.Orientation.Horizontal, self.style_row)
        self.width_slider.setRange(1, 5)
        self.width_slider.setValue(2)
        self.width_slider.setFixedWidth(74)
        self.width_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.width_slider.valueChanged.connect(self.widthPicked)
        style.addWidget(self.width_slider)

        self.width_value = QLabel("3", self.style_row)
        self.width_value.setFont(T.ui_font(9))
        self.width_value.setFixedWidth(16)
        self.width_value.setStyleSheet("color: #f1f1f2;")
        style.addWidget(self.width_value)

        style.addSpacing(4)
        self.fill_btn = self._tool_button("fill", "填充图形")
        self.fill_btn.setCheckable(True)
        self.fill_btn.clicked.connect(lambda: self.fillToggled.emit(self.fill_btn.isChecked()))
        style.addWidget(self.fill_btn)

        outer.addWidget(self.style_row)
        self.style_row.hide()

        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    # ------------------------------------------------------------- state
    def select_tool(self, tool: str | None) -> None:
        self.tool = tool
        for name, button in self._buttons.items():
            button.setChecked(name == tool)
        self.style_row.setVisible(tool is not None)
        if tool == "rect":
            self._buttons["rect"].setChecked(True)
        if tool in ("rect", "ellipse"):
            self.fill_btn.show()
        else:
            self.fill_btn.hide()
        if tool in ("arrow", "line"):
            self._buttons["arrow"].setChecked(tool == "arrow")
            self._buttons["line"].setChecked(tool == "line")
        self.adjustSize()

    def select_color(self, color: QColor) -> None:
        for sw in self.swatches:
            sw.setChecked(sw.color.rgb() == color.rgb())

    def set_width_level(self, level: int) -> None:
        level = max(1, min(5, level))
        self.width_slider.blockSignals(True)
        self.width_slider.setValue(level)
        self.width_slider.blockSignals(False)
        self.width_value.setText(str(level))

    def set_history(self, can_undo: bool, can_redo: bool) -> None:
        self.undo_btn.setEnabled(can_undo)
        self.redo_btn.setEnabled(can_redo)
        dim = "opacity: 0.35;" if not can_undo else ""
        self.undo_btn.setStyleSheet(dim)
        self.redo_btn.setStyleSheet("opacity: 0.35;" if not can_redo else "")

    def set_rotation_label(self, angle: int) -> None:
        """把当前旋转角度显示在按钮提示上（0° 时恢复默认文案）。"""
        if getattr(self, "rotate_btn", None) is None:
            return
        # 注意写成 % (int(angle) % 360)：``"...%d..." % int(angle) % 360`` 会被解析成
        # (str % angle) % 360，第二次格式化作用在结果字符串上，直接 TypeError。
        if angle:
            self.rotate_btn.setToolTip("旋转结果 90°（当前 %d°，再点继续转）" % (int(angle) % 360))
        else:
            self.rotate_btn.setToolTip("旋转结果 90°")

    def _pick_swatch(self, sw: Swatch) -> None:
        for other in self.swatches:
            other.setChecked(other is sw)
        self.colorPicked.emit(QColor(sw.color))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(T.BAR_BORDER, 1))
        p.setBrush(T.BAR_BG)
        p.drawRoundedRect(r, T.BAR_RADIUS, T.BAR_RADIUS)

    # ---------------------------------------------------------- placement
    def place(self, selection: QRectF | None, scene: CaptureScene, cursor: QPointF | None) -> None:
        self.adjustSize()
        w, h = self.width(), self.height()
        anchor = selection if selection is not None and selection.isValid() else None
        if anchor is not None:
            screen = scene.screen_at(anchor.center())
            geo = screen.geometry if screen else scene.bounds.toRect()
            x = anchor.right() - w
            # 始终贴选区下沿；下方放不下就贴屏幕底，不整个跳到选区上方
            # —— 用户要的是「工具条一直在截屏下面」。
            y = anchor.bottom() + T.BAR_GAP
            if y + h > geo.bottom() - 4:
                y = geo.bottom() - h - 4
        else:
            pt = cursor or QPointF(scene.bounds.center())
            screen = scene.screen_at(pt)
            geo = screen.geometry if screen else scene.bounds.toRect()
            x = pt.x() + 18
            y = pt.y() + 18
            if x + w > geo.right() - 4:
                x = pt.x() - w - 18
            if y + h > geo.bottom() - 4:
                y = pt.y() - h - 18
        x = min(max(geo.left() + 4, x), geo.right() - w - 4)
        y = min(max(geo.top() + 4, y), geo.bottom() - h - 4)
        self.move(int(round(x)), int(round(y)))


