"""Freeze-frame overlay: selection, live size/position readout, annotations."""
from __future__ import annotations

import datetime as _dt
import logging
import math
import os
from typing import Callable, Optional

from PySide6.QtCore import (QEvent, QObject, QPoint, QPointF, QRectF, QSize,
                            Qt, QTimer, Signal)
from PySide6.QtGui import (QColor, QCursor, QFont, QFontMetricsF, QGuiApplication,
                           QImage, QKeyEvent, QPainter, QPainterPath, QPen, QTransform)
from PySide6.QtWidgets import QApplication, QFileDialog, QLineEdit, QWidget

import config
import ui_theme as T
from annotations import Item
from scene import CaptureScene, Shot, clamp_point, normalised
from toolbar import PaintBar
from translate import TranslateService

log = logging.getLogger(__name__)

TOOL_KINDS = {"rect", "ellipse", "arrow", "line", "pencil", "highlight", "mosaic", "text"}
FREEHAND = {"pencil", "highlight", "mosaic"}


def paint_translation(p: QPainter, rect: QRectF, text: str, bounds: QRectF | None = None) -> None:
    """把一段译文贴到原文框的**下沿**，不压住原文。

    排版规则（按你反馈改的）：
    * **字号固定 13px**，所有块一样大，不再随原文行高缩放；
    * **宽度按译文实际长度算**（上限是原文框宽），短句就是小胶囊，不会撑满整行；
    * **位置在原文框下方**（+2px），下方放不下（超出选区）才退回覆盖原文；
    * 高度按换行结果算，长句自己长高，不溢出色块。
    """
    if not text:
        return
    f = QFont("Microsoft YaHei UI")
    f.setPixelSize(13)
    fm = QFontMetricsF(f)
    pad_x, pad_y = 5.0, 3.0
    max_w = max(40.0, float(rect.width()))
    avail_w = min(max_w, 460.0) - pad_x * 2
    flags = int(Qt.TextFlag.TextWordWrap)
    br = fm.boundingRect(QRectF(0.0, 0.0, avail_w, 10000.0), flags, text)
    box_w = min(avail_w, br.width()) + pad_x * 2
    box_h = br.height() + pad_y * 2

    bx = float(rect.left())
    by = float(rect.bottom()) + 2.0          # ← 原文下方
    if bounds is not None and by + box_h > bounds.bottom() - 1.0:
        # 下方没地方了：贴着原文底边往上，仍然不跳出选区
        by = max(float(bounds.top()) + 1.0, float(rect.bottom()) - box_h)

    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(16, 18, 24, 230))
    p.drawRoundedRect(QRectF(bx, by, box_w, box_h), 3.0, 3.0)
    p.setPen(QPen(QColor(246, 247, 251)))
    p.setFont(f)
    p.drawText(QRectF(bx + pad_x, by + pad_y, avail_w, br.height()), flags, text)
    p.restore()


class Overlay(QWidget):
    def __init__(self, session: "SnipSession", shot: Shot):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.session = session
        self.shot = shot
        self.setGeometry(shot.geometry)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    # ------------------------------------------------------------------
    def paintEvent(self, event) -> None:
        s = self.session
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.save()
        p.translate(-self.shot.geometry.x(), -self.shot.geometry.y())
        s.scene.paint_background(p)

        sel = s.selection
        if sel is not None and sel.width() >= 1 and sel.height() >= 1:
            # dim everything outside the selection on this monitor
            path = QPainterPath()
            path.setFillRule(Qt.FillRule.OddEvenFill)
            path.addRect(QRectF(self.shot.geometry))
            path.addRect(sel)
            p.fillPath(path, T.MASK)

            p.save()
            p.setClipRect(sel)
            for item in s.items:
                item.draw(p, s.scene)
            if s.draft is not None:
                s.draft.draw(p, s.scene)
            if s.paint_on_image:
                for tr_rect, _src, tr_text in s.translations:
                    paint_translation(p, tr_rect, tr_text, sel)
            p.restore()

            pen = QPen(T.ACCENT, 1)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(sel.adjusted(0.5, 0.5, -0.5, -0.5))
            chosen = s.selected_item
            if chosen is not None and chosen in s.items:
                dash = QPen(T.ACCENT, 1)
                dash.setStyle(Qt.PenStyle.DashLine)
                p.setPen(dash)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(chosen.hit_box().adjusted(-3, -3, 3, 3))
            self._paint_handles(p, sel)
        elif s.draft is not None:
            p.save()
            s.draft.draw(p, s.scene)
            p.restore()
        p.restore()

        self._paint_info(p)
        self._paint_translate_status(p)
        self._paint_magnifier(p)

    # ------------------------------------------------------------------
    def _paint_handles(self, p: QPainter, sel: QRectF) -> None:
        s = self.session
        if s.tool is not None:
            return
        limit = s.anchors_threshold()
        if sel.width() >= limit or sel.height() >= limit:
            return  # Snip/anchors_threshold: anchors hide on large areas
        p.setPen(QPen(T.HANDLE_EDGE, 1))
        p.setBrush(T.HANDLE_FILL)
        h = T.HANDLE
        for pt in s.handle_points(sel):
            p.drawRect(QRectF(pt.x() - h / 2, pt.y() - h / 2, h, h))

    def _paint_info(self, p: QPainter) -> None:
        s = self.session
        if s.selection is None:
            if s.pointer is None:
                return
            text = "%d, %d px" % (round(s.pointer.x()), round(s.pointer.y()))
            small = None
            big = None
        else:
            r = s.selection
            w, h = int(round(r.width())), int(round(r.height()))
            text = "%d × %d px" % (w, h)
            small = "%d, %d px" % (int(round(r.left())), int(round(r.top())))
            big = text
        font_big = T.ui_font(12, True)
        font_small = T.ui_font(9)
        fm_big = QFontMetricsF(font_big)
        fm_small = QFontMetricsF(font_small)
        if big is None:
            fm_big = fm_small
        pad_x, pad_y, gap = 6, 4, 4
        line1 = big or text
        w1 = fm_big.horizontalAdvance(line1)
        w2 = fm_small.horizontalAdvance(small) if small else 0
        box_w = max(w1, w2) + pad_x * 2
        box_h = (fm_big.height() if big else 0) + (fm_small.height() if small else 0) + pad_y * 2 + (gap if small else 0)

        if s.selection is not None:
            r = s.selection
            bx = r.left() + 6
            by = r.top() + 6
            if r.height() < box_h + 18:
                by = r.top() - box_h - 6
            if by < s.scene.bounds.top() + 2:
                by = r.top() + 6
        else:
            bx = s.pointer.x() + 18
            by = s.pointer.y() + 18
        screen = s.scene.screen_at(QPointF(bx, by))
        if screen:
            g = QRectF(screen.geometry)
            bx = min(max(bx, g.left() + 2), g.right() - box_w - 2)
            by = min(max(by, g.top() + 2), g.bottom() - box_h - 2)
        box = QRectF(bx, by, box_w, box_h)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.PANEL_BG)
        p.drawRoundedRect(box, 4, 4)
        p.setPen(T.TEXT)
        ty = box.top() + pad_y
        if big:
            p.setFont(font_big)
            p.drawText(QRectF(box.left() + pad_x, ty, box_w, fm_big.height()),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), line1)
            ty += fm_big.height() + gap
        p.setFont(font_small)
        p.setPen(T.MUTED if big else T.TEXT)
        if small:
            p.drawText(QRectF(box.left() + pad_x, ty, box_w, fm_small.height()),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), small)
        elif not big:
            p.drawText(QRectF(box.left() + pad_x, box.top() + pad_y, box_w, fm_small.height()),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), text)

    def _paint_translate_status(self, p: QPainter) -> None:
        """在选区底部中央画一条胶囊提示：识别中 / 已翻译 N 段 / 失败原因。"""
        s = self.session
        if not s.translate_status or s.selection is None:
            return
        r = s.selection
        f = T.ui_font(11, True)
        fm = QFontMetricsF(f)
        text = s.translate_status
        pad_x, pad_y = 14, 7
        bw = fm.horizontalAdvance(text) + pad_x * 2
        bh = fm.height() + pad_y * 2
        bw = min(bw, max(80.0, r.width() - 16.0))
        bx = r.left() + (r.width() - bw) / 2.0
        by = r.bottom() - bh - 14.0
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(18, 20, 26, 238))
        p.drawRoundedRect(QRectF(bx, by, bw, bh), bh / 2.0, bh / 2.0)
        p.setPen(QColor(255, 209, 92))
        p.setFont(f)
        flags = int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextSingleLine)
        p.drawText(QRectF(bx + pad_x * 0.4, by, bw - pad_x * 0.8, bh), flags, text)
        p.restore()

    def _paint_magnifier(self, p: QPainter) -> None:
        s = self.session
        if s.pointer is None or s.magnifier_hidden:
            return
        # the lens follows a fresh selection and appears on demand with Alt
        showing = s.selection is None or s._drag == "new" or s.alt_down
        if not showing:
            return
        if s.tool is not None and not s.alt_down:
            return
        cursor = s.pointer
        size = T.MAG_SIZE
        zoom = T.MAG_ZOOM
        # keep the lens on screen
        x = cursor.x() + 22
        y = cursor.y() + 22
        screen = s.scene.screen_at(cursor)
        geo = QRectF(screen.geometry) if screen else s.scene.bounds
        if x + size > geo.right() - 4:
            x = cursor.x() - size - 22
        if y + size + 26 > geo.bottom() - 4:
            y = cursor.y() - size - 26 - 22
        x = min(max(geo.left() + 4, x), geo.right() - size - 4)
        y = min(max(geo.top() + 4, y), geo.bottom() - size - 30)

        target = QRectF(x, y, size, size)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        clip = QPainterPath()
        clip.addRoundedRect(target, 4, 4)
        p.setClipPath(clip)
        p.fillRect(target, QColor(0, 0, 0, 200))
        shot = s.scene.screen_at(cursor)
        if shot:
            src_w = size / zoom
            sx = (cursor.x() - shot.geometry.x() - src_w / 2) * shot.dpr
            sy = (cursor.y() - shot.geometry.y() - src_w / 2) * shot.dpr
            src = QRectF(sx, sy, src_w * shot.dpr, src_w * shot.dpr)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
            p.drawImage(target, shot.image, src)
        # grid
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setPen(QPen(QColor(255, 255, 255, 34), 1))
        steps = int(src_w) + 2
        for i in range(steps):
            gx = target.left() + (i - 1) * zoom
            gy = target.top() + (i - 1) * zoom
            if target.left() <= gx <= target.right():
                p.drawLine(QPointF(gx, target.top()), QPointF(gx, target.bottom()))
            if target.top() <= gy <= target.bottom():
                p.drawLine(QPointF(target.left(), gy), QPointF(target.right(), gy))
        # crosshair on the middle cell
        cell = QRectF(target.left() + (size / 2 // zoom) * zoom,
                      target.top() + (size / 2 // zoom) * zoom, zoom, zoom)
        p.setPen(QPen(T.ACCENT, 1.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(cell)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setClipping(False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0, 150), 3))
        p.drawRoundedRect(target.adjusted(-1.5, -1.5, 1.5, 1.5), 5, 5)
        p.setPen(QPen(QColor(255, 255, 255, 170), 1))
        p.drawRoundedRect(target, 4, 4)
        p.restore()

        color = s.scene.sample(cursor)
        strip_w = max(size, 176)
        strip_x = x + (size - strip_w) / 2.0
        strip_x = min(max(geo.left() + 4, strip_x), geo.right() - strip_w - 4)
        strip = QRectF(strip_x, y + size + 2, strip_w, 22)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.PANEL_BG)
        p.drawRoundedRect(strip, 3, 3)
        p.setPen(QColor("#DADADA"))
        p.setFont(T.ui_font(9))
        label = "%s   %d, %d, %d" % (color.name().upper(), color.red(), color.green(), color.blue())
        p.drawText(strip.adjusted(6, 0, -36, 0),
                   int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), label)
        p.setPen(T.MUTED)
        p.drawText(strip.adjusted(0, 0, -7, 0),
                   int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight),
                   "%d×" % zoom)

    # ---------------------------------------------------------------- mouse
    def mousePressEvent(self, event) -> None:
        s = self.session
        gpos = QPointF(event.position() + QPointF(self.shot.geometry.topLeft()))
        s.pointer = gpos
        if event.button() == Qt.MouseButton.RightButton:
            s.right_click()
            return
        if event.button() == Qt.MouseButton.MiddleButton:
            if s.selection is not None and s.selection.contains(gpos):
                s.pin_result()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        s.begin_press(gpos, self)
        self.update()

    def mouseMoveEvent(self, event) -> None:
        s = self.session
        gpos = QPointF(event.position() + QPointF(self.shot.geometry.topLeft()))
        s.pointer = gpos
        s.modifiers = event.modifiers()
        s.begin_move(gpos)
        self._set_cursor(gpos)
        s.refresh()

    def _set_cursor(self, gpos: QPointF) -> None:
        s = self.session
        if s.tool is not None:
            self.setCursor(Qt.CursorShape.CrossCursor)
            return
        if s.selection is not None:
            # 手柄优先，其次边缘（大选区没手柄时靠它），最后才是"在选区里 = 可移动"
            idx = s.hit_handle(gpos)
            if idx is None:
                idx = s.hit_edge(gpos)
            if idx is not None:
                cursors = [Qt.CursorShape.SizeFDiagCursor, Qt.CursorShape.SizeVerCursor,
                           Qt.CursorShape.SizeBDiagCursor, Qt.CursorShape.SizeHorCursor,
                           Qt.CursorShape.SizeBDiagCursor, Qt.CursorShape.SizeVerCursor,
                           Qt.CursorShape.SizeFDiagCursor, Qt.CursorShape.SizeHorCursor]
                self.setCursor(cursors[idx])
                return
            if s.selection.contains(gpos):
                self.setCursor(Qt.CursorShape.SizeAllCursor)
                return
        if s.hit_item(gpos) is not None:
            self.setCursor(Qt.CursorShape.SizeAllCursor)
            return
        self.setCursor(Qt.CursorShape.CrossCursor)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        s = self.session
        gpos = QPointF(event.position() + QPointF(self.shot.geometry.topLeft()))
        s.pointer = gpos
        s.end_press(gpos)
        self.update()

    def mouseDoubleClickEvent(self, event) -> None:
        s = self.session
        gpos = QPointF(event.position() + QPointF(self.shot.geometry.topLeft()))
        if (event.button() == Qt.MouseButton.LeftButton and s.selection is not None
                and s.selection.contains(gpos) and s.tool is None):
            s.copy_result()

    def wheelEvent(self, event) -> None:
        s = self.session
        if s.selection is None or s.tool is None:
            return
        step = 1 if event.angleDelta().y() > 0 else -1
        s.change_width(step)
        event.accept()


class SnipSession(QObject):
    """Owns the frozen scene, the overlays, the tool bar and the edit state."""

    def __init__(self, on_finish: Callable[[], None], on_pin: Callable[[QImage], None],
                 on_translate: Callable[[list], None] | None = None):
        super().__init__()
        self.on_finish = on_finish
        self.on_pin = on_pin
        self.on_translate = on_translate
        self.scene: CaptureScene | None = None
        self.overlays: list[Overlay] = []
        self.bar: PaintBar | None = None
        self.selection: Optional[QRectF] = None
        self.items: list[Item] = []
        self.result_rotation = 0      # 输出结果旋转：0 / 90 / 180 / 270
        self.redo_stack: list[Item] = []
        self.tool: str | None = None
        self._drag_item = None      # 正在拖动的已有标注
        self.selected_item = None   # 当前选中的标注（只用于画选中虚线框）
        # 标注的初始颜色/线宽来自设置页（config.py），坏值退回原来的硬编码默认
        _cfg_color = QColor(config.get("default_color"))
        self.color = _cfg_color if _cfg_color.isValid() else QColor(T.PALETTE[0])
        self.width_level = int(config.get("default_width", 2))
        self.filled = False
        self.draft: Item | None = None
        self.pointer: QPointF | None = None
        self.alt_down = False
        self.magnifier_hidden = False
        self.modifiers = Qt.KeyboardModifier.NoModifier
        self._drag = None            # "new" | "move" | "resize" | "item"
        self._handle: int | None = None
        self._press: QPointF | None = None
        self._orig: QRectF | None = None
        self._editor: QLineEdit | None = None
        self._text_item: Item | None = None
        self._active = False
        # 翻译：[(全局 QRectF, 原文, 译文)]，由 TranslateService 异步填
        self.translations: list[tuple[QRectF, str, str]] = []
        #: 译文默认只进独立窗口，不盖在原图上（改 True 可同时画在截图里）
        self.paint_on_image = False
        self.translate_svc = TranslateService(self)
        self.translate_svc.done.connect(self._on_translated)
        self.translate_svc.failed.connect(self._on_translate_failed)
        self.translate_status = ""

    # ------------------------------------------------------------- start
    def start(self) -> None:
        self.scene = CaptureScene.grab()
        self.bar = PaintBar()
        self.bar.toolPicked.connect(self.set_tool)
        self.bar.colorPicked.connect(self.set_color)
        self.bar.widthPicked.connect(self.set_width_level)
        self.bar.fillToggled.connect(self.set_filled)
        self.bar.undoRequested.connect(self.undo)
        self.bar.redoRequested.connect(self.redo)
        self.bar.translateRequested.connect(self.translate_selection)
        self.bar.rotateRequested.connect(lambda: self.rotate_result(90))
        self.bar.cancelRequested.connect(self.abort)
        self.bar.copyRequested.connect(self.copy_result)
        self.bar.saveRequested.connect(self.save_result)
        self.bar.pinRequested.connect(self.pin_result)
        self.bar.doneRequested.connect(self.copy_result)
        for shot in self.scene.shots:
            ov = Overlay(self, shot)
            ov.show()
            self.overlays.append(ov)
        self._active = True
        QApplication.instance().installEventFilter(self)
        target = self._overlay_at(QPointF(QCursor_pos()))
        if target:
            target.raise_()
            target.activateWindow()
            target.setFocus()
            # a freshly pressed hotkey lets us take the foreground on Windows
            try:
                import ctypes
                ctypes.windll.user32.SetForegroundWindow(int(target.winId()))
            except Exception:
                pass
        self.bar.select_tool(None)
        self.bar.select_color(self.color)
        self.bar.set_width_level(self.width_level)
        self.bar.set_history(False, False)
        self.bar.place(None, self.scene, QPointF(QCursor_pos()))
        self.bar.hide()

    # ------------------------------------------------------------ helpers
    def _overlay_at(self, gp: QPointF) -> Overlay | None:
        for ov in self.overlays:
            if QRectF(ov.shot.geometry).contains(gp):
                return ov
        return self.overlays[0] if self.overlays else None

    def handle_points(self, r: QRectF) -> list[QPointF]:
        cx, cy = r.center().x(), r.center().y()
        return [QPointF(r.left(), r.top()), QPointF(cx, r.top()), QPointF(r.right(), r.top()),
                QPointF(r.left(), cy), QPointF(r.right(), cy),
                QPointF(r.left(), r.bottom()), QPointF(cx, r.bottom()), QPointF(r.right(), r.bottom())]

    def anchors_threshold(self) -> float:
        """Snip/anchors_threshold: 80 px times the selection screen's DPI scale."""
        if self.selection is None or self.scene is None:
            return float(T.ANCHORS_THRESHOLD)
        return T.ANCHORS_THRESHOLD * self.scene.dpr_at(self.selection.center())

    def hit_handle(self, gp: QPointF) -> int | None:
        if self.selection is None or self.tool is not None:
            return None
        limit = self.anchors_threshold()
        if self.selection.width() >= limit or self.selection.height() >= limit:
            return None
        tol = T.HANDLE / 2 + 3
        for i, pt in enumerate(self.handle_points(self.selection)):
            if abs(gp.x() - pt.x()) <= tol and abs(gp.y() - pt.y()) <= tol:
                return i
        return None

    def hit_edge(self, gp: QPointF) -> int | None:
        """大选区（宽或高 ≥ anchors_threshold）不画手柄，但**整条边框仍可拖动改大小**。

        与 ``hit_handle`` 返回同一套索引（0 左上、1 上中、2 右上、3 左中、
        4 右中、5 左下、6 下中、7 右下），好让 ``begin_move`` 的 resize 分支
        原样复用。区别只有两点：**不受 anchors_threshold 限制**，且四边是整条
        边框判定，不是八个点。选区内部不算边（否则会和"移动选区"抢手势）。
        """
        if self.selection is None or self.tool is not None:
            return None
        r = self.selection
        tol = 6.0
        x, y = gp.x(), gp.y()
        if abs(y - r.top()) <= tol and r.left() + tol < x < r.right() - tol:
            return 1
        if abs(y - r.bottom()) <= tol and r.left() + tol < x < r.right() - tol:
            return 6
        if abs(x - r.left()) <= tol and r.top() + tol < y < r.bottom() - tol:
            return 3
        if abs(x - r.right()) <= tol and r.top() + tol < y < r.bottom() - tol:
            return 4
        for idx, cx, cy in ((0, r.left(), r.top()), (2, r.right(), r.top()),
                            (5, r.left(), r.bottom()), (7, r.right(), r.bottom())):
            if abs(x - cx) <= tol and abs(y - cy) <= tol:
                return idx
        return None

    def hit_item(self, gp: QPointF):
        """从最上层（最后画的）往下找命中的标注。"""
        for item in reversed(self.items):
            try:
                if item.hit_test(gp):
                    return item
            except Exception:
                continue
        return None

    def refresh(self) -> None:
        for ov in self.overlays:
            ov.update()
        if self.bar and self.bar.isVisible():
            self.bar.place(self.selection, self.scene, self.pointer)

    def pen_width(self) -> float:
        return T.PEN_WIDTHS[max(0, min(4, self.width_level - 1))]

    def current_color(self) -> QColor:
        c = QColor(self.color)
        return c

    # ------------------------------------------------------------- tools
    def set_tool(self, tool: str) -> None:
        self.finish_text_edit()
        if self.selection is None:
            return
        self.tool = tool
        self.bar.select_tool(tool)
        self.refresh()

    def set_color(self, color: QColor) -> None:
        self.color = QColor(color)
        for ov in self.overlays:
            ov.setCursor(Qt.CursorShape.CrossCursor)
        self.refresh()

    def set_width_level(self, level: int) -> None:
        self.width_level = max(1, min(5, int(level)))
        self.bar.set_width_level(self.width_level)
        self.refresh()

    def set_filled(self, filled: bool) -> None:
        self.filled = filled
        self.refresh()

    def change_width(self, step: int) -> None:
        self.set_width_level(self.width_level + step)

    # ------------------------------------------------------------- mouse
    def begin_press(self, gp: QPointF, overlay: Overlay) -> None:
        if self._editor is not None:
            self.finish_text_edit()
        self.pointer = gp
        if self.tool is not None and self.selection is not None:
            if not self.selection.adjusted(-2, -2, 2, 2).contains(gp):
                return
            self._start_item(gp)
            return
        if self.selection is not None:
            # 手柄优先：标注盖住选区 8 个缩放手柄时，手柄仍然要能拖。
            handle = self.hit_handle(gp)
            if handle is not None:
                self._drag = "resize"
                self._handle = handle
                self._press = gp
                self._orig = QRectF(self.selection)
                return
            edge = self.hit_edge(gp)
            if edge is not None:
                # 选区大于 anchors_threshold 时手柄是隐藏的，靠这条分支整条边框可拖
                self._drag = "resize"
                self._handle = edge
                self._press = gp
                self._orig = QRectF(self.selection)
                return
            hit = self.hit_item(gp)
            if hit is not None:
                self._drag = "item"
                self._drag_item = hit
                self.selected_item = hit
                self._press = gp
                return
            if self.selection.contains(gp):
                self._drag = "move"
                self._press = gp
                self._orig = QRectF(self.selection)
                return
        if self.items:
            # 有标注时点空白：只取消选中，不清空画布、也不清选区 —— 避免点偏一点就丢掉全部标注。
            # 注意**不能**清 self.selection：上面的 `if self.selection is not None:` 整段
            # （手柄 / 标注拖动入口）会被跳过，标注就再也选不中、拖不动，只能撤销到空。
            self.selected_item = None
            self._drag_item = None
            self._drag = None
            self._press = None
            self.refresh()
            return
        self._drag = "new"
        self._press = gp
        self.selection = None
        self.items.clear()
        self.redo_stack.clear()
        # 重新框选 = 换了一张内容，旋转状态跟着复位
        self.result_rotation = 0
        if self.bar is not None:
            self.bar.set_rotation_label(0)
        self.bar.set_history(False, False)
        # 重新框选时**不隐藏**工具条：用户画完一笔想再画时经常要重拖，
        # 一隐藏就得重新找。位置等 end_press 里 bar.place() 再更正。

    def begin_move(self, gp: QPointF) -> None:
        if self.draft is not None and self.tool is not None and self._drag is None:
            self._update_item(gp)
            return
        if self._drag is None:
            return
        if self._drag == "new":
            if self._press is None:
                return
            r = normalised(self._press, gp)
            if self.modifiers & Qt.KeyboardModifier.ShiftModifier:
                side = max(r.width(), r.height())
                r = QRectF(self._press, QSize(int(side), int(side))).normalized()
                if gp.x() < self._press.x():
                    r.moveLeft(self._press.x() - side)
                if gp.y() < self._press.y():
                    r.moveTop(self._press.y() - side)
            self.selection = self._clip_rect(r)
        elif self._drag == "move" and self._orig is not None and self._press is not None:
            delta = gp - self._press
            r = QRectF(self._orig).translated(delta)
            b = self.scene.bounds
            if r.left() < b.left():
                r.moveLeft(b.left())
            if r.top() < b.top():
                r.moveTop(b.top())
            if r.right() > b.right():
                r.moveRight(b.right())
            if r.bottom() > b.bottom():
                r.moveBottom(b.bottom())
            self.selection = r
        elif self._drag == "resize" and self._orig is not None and self._handle is not None:
            r = QRectF(self._orig)
            if self._handle in (0, 1, 2):
                r.setTop(gp.y())
            if self._handle in (5, 6, 7):
                r.setBottom(gp.y())
            if self._handle in (0, 3, 5):
                r.setLeft(gp.x())
            if self._handle in (2, 4, 7):
                r.setRight(gp.x())
            self.selection = self._clip_rect(r.normalized())
        elif self._drag == "item" and self._drag_item is not None and self._press is not None:
            delta = gp - self._press
            self._drag_item.move_by(delta.x(), delta.y())
            self._press = gp          # 增量式，避免累计误差
        elif self.tool is not None and self.draft is not None:
            self._update_item(gp)

    def _clip_rect(self, r: QRectF) -> QRectF:
        b = self.scene.bounds
        r = r.normalized()
        left = max(b.left(), r.left())
        top = max(b.top(), r.top())
        right = min(b.right(), r.right())
        bottom = min(b.bottom(), r.bottom())
        if right <= left or bottom <= top:
            return QRectF(left, top, max(1.0, right - left), max(1.0, bottom - top))
        return QRectF(left, top, right - left, bottom - top)

    def end_press(self, gp: QPointF) -> None:
        if self._drag == "new":
            if self.selection is not None and (self.selection.width() < 3 or self.selection.height() < 3):
                self.selection = None
            if self.selection is not None:
                # 框选完成：保留上次用过的工具，用户可以接着画（笔刷连着画多笔的场景）；
                # 只有真的没选过工具时才保持 None。
                self.bar.select_tool(self.tool)
                self.bar.place(self.selection, self.scene, gp)
                self.bar.show()
                self.bar.raise_()
        self._drag_item = None
        self._drag = None
        self._handle = None
        self._press = None
        self._orig = None
        if self.draft is not None:
            self._commit_item()
        self.refresh()
        # 收尾把工具条顶回最前：refresh() 里还会再 place/move 一次，而 overlay
        # 和工具条都是 topmost 的 Tool 窗，最后那个窗口动作决定谁在上面。
        if self.bar is not None and self.bar.isVisible():
            self.bar.raise_()

    def right_click(self) -> None:
        if self._editor is not None:
            self.finish_text_edit(cancel=True)
            return
        if self.draft is not None:
            self._commit_item()
            return
        if self.tool is not None:
            self.tool = None
            self.bar.select_tool(None)
            self.refresh()
            return
        self.abort()

    # -------------------------------------------------------------- items
    def _start_item(self, gp: QPointF) -> None:
        if self.selection is None:
            return
        start = clamp_point(gp, self.selection)
        if self.tool == "text":
            self._open_text_editor(start)
            return
        self.draft = Item(kind=self.tool, color=self.current_color(),
                          width=self.pen_width(), points=[start, start],
                          filled=self.filled)
        if self.tool in FREEHAND:
            self.draft.points = [start]

    def _update_item(self, gp: QPointF) -> None:
        if self.draft is None or self.selection is None:
            return
        end = clamp_point(gp, self.selection)
        if self.draft.kind in FREEHAND:
            if (end - self.draft.points[-1]).manhattanLength() >= 1.5:
                self.draft.points.append(end)
            return
        start = self.draft.points[0]
        if self.draft.kind in ("arrow", "line") and (self.modifiers & Qt.KeyboardModifier.ShiftModifier):
            dx, dy = end.x() - start.x(), end.y() - start.y()
            angle = math.atan2(dy, dx)
            step = math.pi / 4
            snapped = round(angle / step) * step
            length = math.hypot(dx, dy)
            end = QPointF(start.x() + math.cos(snapped) * length,
                          start.y() + math.sin(snapped) * length)
            end = clamp_point(end, self.selection)
        if self.draft.kind in ("rect", "ellipse") and (self.modifiers & Qt.KeyboardModifier.ShiftModifier):
            side = max(abs(end.x() - start.x()), abs(end.y() - start.y()))
            end = QPointF(start.x() + math.copysign(side, end.x() - start.x() or 1),
                          start.y() + math.copysign(side, end.y() - start.y() or 1))
        self.draft.points = [start, end]

    def _commit_item(self) -> None:
        if self.draft is None:
            return
        item = self.draft
        self.draft = None
        if item.kind in ("rect", "ellipse"):
            if abs(item.head().x() - item.tail().x()) < 2 or abs(item.head().y() - item.tail().y()) < 2:
                return
        if item.kind in ("arrow", "line"):
            if (item.head() - item.tail()).manhattanLength() < 4:
                return
        if item.kind in FREEHAND and len(item.points) < 1:
            return
        self.items.append(item)
        self.redo_stack.clear()
        self.bar.set_history(True, False)
        # 画完一笔：先按当前选区无条件重新定位，再 show/raise/update。
        # refresh() 的 place 挂着 isVisible() 条件，bar 被藏起来时不会重算位置；
        # 这里不依赖那个条件，保证工具条一定贴着当前选区的下沿。
        if self.selection is not None:
            self.bar.place(self.selection, self.scene, None)
        # 它和选区同层，重绘后可能被压在下面
        self.bar.show()
        self.bar.raise_()
        self.bar.update()

    # ---------------------------------------------------------- translate
    def translate_selection(self) -> None:
        """把当前选区（含已有标注）交给 OCR + 翻译，结果盖在原文上。"""
        sel = self.selection
        if sel is None or sel.width() < 6 or sel.height() < 6:
            self._set_translate_status("先框出一块区域")
            return
        img = self._render(with_translations=False, apply_rotation=False)
        if img is None:
            return
        # 清掉旧译文，先把状态显示出来
        self.translations = []
        self._set_translate_status("识别中…")
        started = self.translate_svc.translate(
            img,
            (int(sel.left()), int(sel.top()), int(sel.width()), int(sel.height())),
            target=config.translation_target(),
        )
        if not started:
            self._set_translate_status("上一次翻译还没结束")

    def _set_translate_status(self, message: str, auto_clear: bool = False) -> None:
        self.translate_status = message
        self.refresh()
        if auto_clear:
            QTimer.singleShot(4000, self._clear_translate_status)

    def _clear_translate_status(self) -> None:
        if self.translate_svc.busy:
            return
        self.translate_status = ""
        self.refresh()

    def _on_translated(self, blocks) -> None:
        self.translations = list(blocks or [])
        if self.translations:
            self._set_translate_status("已翻译 %d 段" % len(self.translations), auto_clear=True)
            if callable(self.on_translate):
                self.on_translate(self.translations)
        else:
            self._set_translate_status("没有识别到文字", auto_clear=True)

    def _on_translate_failed(self, message: str) -> None:
        self._set_translate_status("翻译失败：" + str(message)[:60])

    def undo(self) -> None:
        if self.draft is not None:
            self.draft = None
            self.refresh()
            return
        if not self.items:
            return
        self.redo_stack.append(self.items.pop())
        self.bar.set_history(bool(self.items), bool(self.redo_stack))
        self.refresh()

    def redo(self) -> None:
        if not self.redo_stack:
            return
        self.items.append(self.redo_stack.pop())
        self.bar.set_history(bool(self.items), bool(self.redo_stack))
        self.refresh()

    # --------------------------------------------------------------- text
    def _open_text_editor(self, gp: QPointF) -> None:
        if self.selection is None:
            return
        overlay = self._overlay_at(gp)
        if overlay is None:
            return
        item = Item(kind="text", color=self.current_color(), width=self.pen_width(),
                    points=[gp], font_px=int(round(15 * self.scene.dpr_at(gp))) + (self.width_level - 1) * 3)
        self._text_item = item
        ed = QLineEdit(overlay)
        ed.setFont(item.font())
        ed.setStyleSheet(
            "QLineEdit { background: rgba(20,20,22,190); color: %s; border: 1px solid #4EA1FF;"
            " padding: 1px 3px; }" % item.color.name())
        local = gp - QPointF(overlay.shot.geometry.topLeft())
        ed.move(int(local.x()) - 2, int(local.y()) - 2)
        ed.resize(260, int(item.font_px * 1.9))
        ed.show()
        ed.setFocus()
        ed.installEventFilter(self)
        ed.returnPressed.connect(self.finish_text_edit)
        ed.editingFinished.connect(self.finish_text_edit)
        self._editor = ed

    def finish_text_edit(self, cancel: bool = False) -> None:
        ed = self._editor
        item = self._text_item
        self._editor = None
        self._text_item = None
        if ed is None:
            return
        text = ed.text()
        ed.hide()
        ed.deleteLater()
        if item is not None and not cancel and text.strip():
            item.text = text
            self.items.append(item)
            self.redo_stack.clear()
            if self.bar:
                self.bar.set_history(True, False)
                # 和 _commit_item 同理：输入完文字也要重贴位置并顶回最前。
                # 这条路径以前只靠末尾 refresh() 收尾，没有 show/raise，
                # 文字编辑器（overlay 的子控件）抢过焦点之后工具条可能被压住。
                if self.selection is not None:
                    self.bar.place(self.selection, self.scene, None)
                self.bar.show()
                self.bar.raise_()
                self.bar.update()
        self.refresh()

    # ------------------------------------------------------------- results
    def rotate_result(self, delta: int = 90) -> None:
        """旋转**输出结果**（保存/复制/贴图），不影响选区与标注的坐标。"""
        self.result_rotation = (self.result_rotation + int(delta)) % 360
        if self.bar is not None and hasattr(self.bar, "set_rotation_label"):
            try:
                self.bar.set_rotation_label(self.result_rotation)
            except Exception:
                log.debug("更新旋转按钮提示失败", exc_info=True)
        if self.result_rotation:
            self._set_translate_status(
                "结果已旋转 %d°（再点一次继续转）" % self.result_rotation, auto_clear=True)
        else:
            self._set_translate_status("结果旋转已复位", auto_clear=True)
        self.refresh()

    def _apply_result_rotation(self, img: QImage) -> QImage:
        """按 ``self.result_rotation`` 旋转输出图；失败就原样返回，绝不让输出断掉。"""
        if not self.result_rotation:
            return img
        try:
            return img.transformed(QTransform().rotate(self.result_rotation),
                                   Qt.TransformationMode.SmoothTransformation)
        except Exception:
            log.debug("结果旋转失败", exc_info=True)
            return img

    def _render(self, with_translations: bool = True,
                apply_rotation: bool = True) -> QImage | None:
        if self.selection is None or self.scene is None:
            return None
        rect = QRectF(self.selection)
        dpr = self.scene.dpr_at(rect.center())
        img = self.scene.render(rect, self.items, dpr)
        if img is None:
            return None
        if not with_translations or not self.paint_on_image or not self.translations:
            return self._apply_result_rotation(img) if apply_rotation else img
        # 译文要跟着导出/复制走，坐标变换与 scene.render 完全一致
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.scale(dpr, dpr)
        p.translate(-rect.left(), -rect.top())
        p.setClipRect(rect)
        for tr_rect, _src, tr_text in self.translations:
            paint_translation(p, tr_rect, tr_text, rect)
        p.end()
        return self._apply_result_rotation(img) if apply_rotation else img

    def copy_result(self) -> None:
        img = self._render()
        if img is None:
            return
        QApplication.clipboard().setImage(img)
        self.close_session()

    def copy_original(self) -> None:
        """Ctrl+Shift+C：只复制原文（不含已经叠上去的译文）。

        跟 ``copy_result()`` 的差别只有 ``with_translations=False``；
        **不关闭会话**——用户拿到图之后通常还要接着标注。
        """
        img = self._render(with_translations=False)
        if img is None:
            return
        QApplication.clipboard().setImage(img)
        self._set_translate_status("已复制原文", auto_clear=True)

    def copy_translation_text(self) -> None:
        """Ctrl+Alt+C：把译文拼成纯文本放进剪贴板，格式 ``原文\\n→ 译文``，段间空行。

        没有译文时不碰剪贴板，只在选区下方提示一句，避免把上一次复制的内容顶掉。
        """
        if not self.translations:
            self._set_translate_status("还没有译文，先点翻译")
            return
        blocks: list[str] = []
        for _rect, src, dst in self.translations:
            src_text = (src or "").strip()
            dst_text = (dst or "").strip()
            if not dst_text:
                continue
            blocks.append("%s\n→ %s" % (src_text, dst_text) if src_text else "→ " + dst_text)
        if not blocks:
            self._set_translate_status("还没有译文，先点翻译")
            return
        QApplication.clipboard().setText("\n\n".join(blocks))
        self._set_translate_status("已复制 %d 段译文" % len(blocks), auto_clear=True)

    def save_result(self) -> None:
        img = self._render()
        if img is None:
            return
        # 优先用设置里的保存目录；空或不可用才退回 Pictures
        folder = str(config.get("save_dir") or "").strip()
        if not folder or not os.path.isdir(folder):
            folder = os.path.join(os.path.expanduser("~"), "Pictures")
        if not os.path.isdir(folder):
            folder = os.path.expanduser("~")
        pattern = str(config.get("filename_pattern") or "截图_%Y-%m-%d_%H-%M-%S.png")
        try:
            name = _dt.datetime.now().strftime(pattern)
        except Exception:  # noqa: BLE001 - 模板写坏了也不要崩
            name = "截图_%s.png" % _dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        if not name.lower().endswith(".png"):
            name += ".png"
        suggested = os.path.join(folder, name)
        self.bar.hide()
        path, _ = QFileDialog.getSaveFileName(None, "保存截图", suggested, "PNG 图片 (*.png)")
        if not path:
            self.bar.show()
            self.refresh()
            return
        if not path.lower().endswith(".png"):
            path += ".png"
        ok = img.save(path, "PNG")
        # 杀软可能静默丢弃写入：save 返回 True 但文件不存在，这里必须核验
        if not ok or not os.path.exists(path):
            self._set_translate_status(
                "保存失败：%s（可能被杀软拦截，换个 D 盘目录试试）" % os.path.dirname(path)
            )
            self.bar.show()
            self.refresh()
            return
        self.close_session()

    def pin_result(self) -> None:
        img = self._render()
        if img is None:
            return
        if self.selection is None:
            return
        pos = self.selection.topLeft().toPoint()
        size = self.selection.size()
        if self.result_rotation in (90, 270):
            # 结果转过 90/270 后宽高互换，贴图窗口的几何要跟着换，
            # 否则 on_pin 拿到的是未旋转的长宽，图会被拉变形。
            size = size.transposed()
        self.close_session()
        self.on_pin(img, pos, size)

    def abort(self) -> None:
        self.finish_text_edit(cancel=True)
        self.close_session()

    def close_session(self) -> None:
        self._active = False
        if self._editor is not None:
            self._editor.hide()
            self._editor.deleteLater()
            self._editor = None
        try:
            QApplication.instance().removeEventFilter(self)
        except Exception:
            pass
        if self.bar is not None:
            self.bar.hide()
            self.bar.deleteLater()
            self.bar = None
        for ov in self.overlays:
            ov.hide()
            ov.deleteLater()
        self.overlays = []
        self.selection = None
        self.items = []
        self.draft = None
        self.scene = None
        self.result_rotation = 0
        self.on_finish()

    # ---------------------------------------------------------------- keys
    def eventFilter(self, obj, event) -> bool:
        if not self._active:
            return False
        if (self._editor is not None and obj is self._editor
                and event.type() == QEvent.Type.KeyPress
                and event.key() == Qt.Key.Key_Escape):
            self.finish_text_edit(cancel=True)
            return True
        if event.type() == QEvent.Type.KeyRelease:
            if event.key() == Qt.Key.Key_Alt:
                self.alt_down = False
                self.refresh()
            return False
        if event.type() == QEvent.Type.KeyPress and self._editor is None:
            if self.handle_key(event):
                return True
        return False

    def handle_key(self, event: QKeyEvent) -> bool:
        key = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        if key == Qt.Key.Key_Escape:
            self.abort()
            return True
        if ctrl and key == Qt.Key.Key_Z:
            if mods & Qt.KeyboardModifier.ShiftModifier:
                self.redo()
            else:
                self.undo()
            return True
        if ctrl and key == Qt.Key.Key_Y:
            self.redo()
            return True
        # 三档复制：带 Shift / Alt 的分支必须排在纯 Ctrl+C 前面，
        # 否则 Ctrl+Shift+C 会先命中 Ctrl+C 的 copy_result() 把会话关掉。
        if ctrl and key == Qt.Key.Key_C:
            if mods & Qt.KeyboardModifier.ShiftModifier:
                self.copy_original()          # Ctrl+Shift+C 纯原文
            elif mods & Qt.KeyboardModifier.AltModifier:
                self.copy_translation_text()  # Ctrl+Alt+C 译文文字
            elif self.selection is not None:
                self.copy_result()            # Ctrl+C 当前视图（含译文）
            return True
        if ctrl and key == Qt.Key.Key_S:
            if self.selection is not None:
                self.save_result()
            return True
        if ctrl and key == Qt.Key.Key_T:
            if self.selection is not None:
                self.pin_result()
            return True
        if ctrl and key == Qt.Key.Key_G:
            if self.selection is not None:
                self.translate_selection()
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.selection is not None:
                self.copy_result()
                return True
        if key == Qt.Key.Key_Tab and self.tool in ("arrow", "line"):
            self.set_tool("line" if self.tool == "arrow" else "arrow")
            return True
        if key in (Qt.Key.Key_1, Qt.Key.Key_2) and self.tool is not None:
            self.change_width(-1 if key == Qt.Key.Key_1 else 1)
            return True
        if key == Qt.Key.Key_Delete and self.items:
            self.undo()
            return True
        if key == Qt.Key.Key_Alt:
            self.alt_down = True
        return False


def QCursor_pos() -> QPoint:
    return QCursor.pos()
