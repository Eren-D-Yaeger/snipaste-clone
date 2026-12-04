"""译文浮窗：拖得动、滚得动、改得了大小。

和 ``pin.py`` 是同一套手感（无边框置顶、拖动、边缘吸附、双击关闭），
区别是内容为「原文 → 译文」的文字列表，而不是一张图。

交互
----
* 拖标题栏 → 移动窗口（贴近屏幕边缘会吸附）
* 滚轮 → 上下滚动译文
* Ctrl + 滚轮 → 缩放字号（9–22px）
* 拖右下角手柄 → 改窗口大小
* 双击标题栏 → 折叠 / 展开
* 正文可以拖选文字；Ctrl+C / 右键 → 复制选中部分（没选中则复制全部译文）
* Esc、✕、右键菜单 → 关闭

正文的像素级排布已经交给 ``QTextBrowser``（自绘 ``drawText`` 拿不到选区），
所以文字能拖选、能用键盘扩选、能借系统的复制路径；窗口这一层只负责壳子
（底板 / 标题栏 / 关闭按钮 / 缩放手柄）和拖动、吸附、缩放。
"""

from __future__ import annotations

import html

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QCursor, QFont, QFontMetricsF, QGuiApplication,
                           QPainter, QPen)
from PySide6.QtWidgets import (QApplication, QFrame, QMenu, QTextBrowser, QToolTip,
                               QWidget)

import ui_theme as T

TITLE_H = 34.0
PAD_X = 14.0
PAD_Y = 10.0
GAP_ITEM = 12.0
MIN_W = 260.0
MIN_H = 140.0
FONT_MIN = 9
FONT_MAX = 22
HANDLE = 16.0


class TranslateWindow(QWidget):
    """显示一批「原文 → 译文」，可拖动缩放。"""

    def __init__(self, blocks, anchor: QPoint | None = None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.ArrowCursor)

        # blocks: [(QRectF, 原文, 译文)]
        self.blocks = list(blocks or [])
        self.font_px = 13
        self.show_source = True
        self.collapsed = False

        self._scroll = 0.0
        self._drag = None            # None | "move" | "resize"
        self._drag_off = QPoint()
        self._start_w = 0
        self._start_h = 0
        self._hover = False
        self._hover_handle = False
        self._hover_close = False

        # 正文交给 QTextBrowser：自绘文字没有选区，选中/复制都做不到
        self.view = QTextBrowser(self)
        self.view.setReadOnly(True)
        self.view.setOpenExternalLinks(False)
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setStyleSheet(
            "QTextBrowser { background: transparent; border: none; }"
            "QScrollBar:vertical { background: transparent; width: 8px; margin: 0; }"
            "QScrollBar::handle:vertical { background: rgba(120,120,120,110);"
            " border-radius: 4px; min-height: 24px; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }")
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        # 半透明底板要透上来：viewport 默认会自己填一层底色
        self.view.viewport().setAutoFillBackground(False)
        self.view.installEventFilter(self)

        w = 520
        h = min(520, int(TITLE_H + self._content_height() + PAD_Y * 2))
        self.resize(w, max(int(MIN_H), h))
        if anchor is not None:
            self.move(anchor)
        else:
            self.move(220, 160)
        self.setToolTip("拖动标题栏移动 · 滚轮滚动 · Ctrl+滚轮缩放字号 · 右下角拖拽改大小 · 双击标题栏折叠")
        self._refresh_content()
        self.show()
        self.raise_()

    # ------------------------------------------------------------------ 内容
    def _body_font(self, delta: int = 0) -> QFont:
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(max(FONT_MIN, min(FONT_MAX, self.font_px + delta)))
        return f

    def _source_font(self) -> QFont:
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(max(8, int(self.font_px * 0.76)))
        return f

    @property
    def _body_w(self) -> float:
        return max(80.0, self.width() - PAD_X * 2)

    def _layout_items(self) -> list[tuple[float, float, str, str]]:
        """返回 [(y, 高度, 原文, 译文)]，单位是内容坐标系。"""
        out: list[tuple[float, float, str, str]] = []
        dst_font = self._body_font()
        src_font = self._source_font()
        dst_fm = QFontMetricsF(dst_font)
        src_fm = QFontMetricsF(src_font)
        flags = int(Qt.TextFlag.TextWordWrap)
        y = 0.0
        for _rect, src, dst in self.blocks:
            text = dst or src
            br = dst_fm.boundingRect(QRectF(0, 0, self._body_w, 100000.0), flags, text)
            h = br.height()
            if self.show_source and src and src != text:
                sbr = src_fm.boundingRect(QRectF(0, 0, self._body_w, 100000.0), flags, src)
                h += sbr.height() + 2.0
            out.append((y, h, src, text))
            y += h + GAP_ITEM
        return out

    def _content_height(self) -> float:
        items = self._layout_items()
        if not items:
            return 40.0
        last = items[-1]
        return last[0] + last[1]

    def _viewport_h(self) -> float:
        return max(10.0, self.height() - TITLE_H - PAD_Y * 2)

    def _max_scroll(self) -> float:
        return max(0.0, self._content_height() - self._viewport_h())

    # -------------------------------------------------------- QTextBrowser 正文
    def _render_html(self) -> str:
        """把 ``self.blocks`` 拼成一段 QTextBrowser 吃得下的 HTML。

        为什么不用 CSS 类/样式表：Qt 的富文本只认一个子集，且 ``setStyleSheet``
        管不到 document 内部，所以字号、颜色、段距一律写成内联样式
        （``font-size`` / ``color`` / ``margin`` 三个都在子集里）。

        颜色取 ``ui_theme`` 里 **dark** 那一套：这个浮窗的底板是固定的深色（见
        :meth:`paintEvent`),跟着当前主题取 ``T.TEXT`` 会在浅色主题下变成
        深灰底 + 近黑字，什么都看不见。
        """
        table = T.THEMES.get("dark") or {}
        fg = table.get("TEXT", "#E8EAEE")
        muted = table.get("MUTED", "#9AA0A8")
        dst_px = max(FONT_MIN, min(FONT_MAX, self.font_px))
        src_px = max(8, int(dst_px * 0.76))
        para = "margin:0 0 %dpx 0;" % int(GAP_ITEM)

        out: list[str] = []
        for _rect, src, dst in self.blocks:
            text = dst or src or ""
            # 必须转义：原文/译文里出现 < > & 会把标签结构直接吃掉
            dst_html = html.escape(text, quote=False)
            if self.show_source and src and src != text:
                out.append(
                    '<p style="%s">'
                    '<span style="font-size:%dpx; color:%s;">%s</span><br>'
                    '<span style="font-size:%dpx; color:%s;">%s</span>'
                    "</p>"
                    % (para, src_px, muted, html.escape(src, quote=False),
                       dst_px, fg, dst_html))
            else:
                out.append(
                    '<p style="%s">'
                    '<span style="font-size:%dpx; color:%s;">%s</span>'
                    "</p>" % (para, dst_px, fg, dst_html))
        return "".join(out)

    def _apply_view_geometry(self) -> None:
        """把正文控件摆进标题栏下面那块区域；折叠时藏起来。

        底部必须让出右下角缩放手柄（见 :meth:`_handle_rect`）：手柄从
        ``height - HANDLE - 3`` 起算，而 view 原来只减 ``PAD_Y``，底边落在
        ``height - 10``，正好压住手柄的左上角 —— 那块的 mousePress 会被
        QTextBrowser 吃掉，手柄变成拖选文字。这里多减 10px
        （8px 手柄空间 + 2px 视觉间隙），手柄完整可拖，宽度不用动
        （纵向已经错开，收宽度只会白改换行）。
        """
        body_top = int(TITLE_H)
        self.view.setGeometry(int(PAD_X) - 2, body_top,
                              max(40, self.width() - int(PAD_X) * 2 + 4),
                              max(20, self.height() - body_top - int(PAD_Y) - 10))
        self.view.setVisible(not self.collapsed)

    def _refresh_content(self) -> None:
        """译文字号 / 显示原文 变了之后重建 HTML（选区会随之清空，这是预期的）。"""
        self.view.setFont(self._body_font())
        self.view.setHtml(self._render_html())
        self._apply_view_geometry()

    # ------------------------------------------------------------------ 绘制
    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)

        # 底板
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(24, 26, 32, 244))
        p.drawRoundedRect(r, 9.0, 9.0)
        p.setPen(QPen(QColor(255, 255, 255, 34), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 9.0, 9.0)

        # 标题栏
        title = QRectF(r.left(), r.top(), r.width(), TITLE_H)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(33, 36, 43, 250))
        path_h = min(9.0, TITLE_H)
        p.save()
        p.setClipRect(title)
        p.drawRoundedRect(QRectF(title.left(), title.top(), title.width(), TITLE_H + 9),
                          9.0, 9.0)
        p.restore()

        tf = QFont("Microsoft YaHei UI")
        tf.setPixelSize(12)
        tf.setBold(True)
        p.setFont(tf)
        p.setPen(QColor(232, 234, 238))
        label = "译文 · %d 段" % len(self.blocks)
        p.drawText(QRectF(title.left() + PAD_X, title.top(), title.width() - 60, TITLE_H),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), label)

        # 关闭按钮
        close_rect = QRectF(title.right() - 30, title.top() + 6, 22, 22)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 22) if self._hover_close else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(close_rect, 5.0, 5.0)
        p.setPen(QPen(QColor(200, 204, 210), 1.5))
        p.drawLine(close_rect.left() + 7, close_rect.top() + 7,
                   close_rect.right() - 7, close_rect.bottom() - 7)
        p.drawLine(close_rect.right() - 7, close_rect.top() + 7,
                   close_rect.left() + 7, close_rect.bottom() - 7)

        # 正文和滚动条都交给 self.view（QTextBrowser 自己画），这里只画壳子。

        # 右下角缩放手柄
        hr = self._handle_rect()
        p.setPen(QPen(QColor(255, 255, 255, 70 if self._hover_handle else 40), 1.4))
        for i in (0, 1, 2):
            off = 4 + i * 4
            p.drawLine(QPointF(hr.right() - off, hr.bottom() - 3),
                       QPointF(hr.right() - 3, hr.bottom() - off))

    # ------------------------------------------------------------- helpers
    def _handle_rect(self) -> QRectF:
        return QRectF(self.width() - HANDLE - 3, self.height() - HANDLE - 3, HANDLE, HANDLE)

    def _close_rect(self) -> QRectF:
        return QRectF(self.width() - 30, 6, 22, 22)

    def _in_handle(self, pos: QPoint) -> bool:
        return self._handle_rect().adjusted(-4, -4, 4, 4).contains(QPointF(pos))

    def _in_title(self, pos: QPoint) -> bool:
        return pos.y() <= TITLE_H

    # ------------------------------------------------------------- 事件
    def mousePressEvent(self, event) -> None:
        pos = event.position().toPoint()
        if event.button() == Qt.MouseButton.LeftButton:
            if self._close_rect().adjusted(-4, -4, 4, 4).contains(QPointF(pos)):
                self.close()
                return
            if self._in_handle(pos):
                self._drag = "resize"
                self._start_w = self.width()
                self._start_h = self.height()
                self._drag_off = event.globalPosition().toPoint()
                self.setCursor(Qt.CursorShape.SizeFDiagCursor)
                return
            if self._in_title(pos):
                self._drag = "move"
                self._drag_off = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                self.raise_()
                return
        elif event.button() == Qt.MouseButton.RightButton:
            self._menu(event.globalPosition().toPoint())

    def mouseMoveEvent(self, event) -> None:
        pos = event.position().toPoint()
        if self._drag is None:
            over_handle = self._in_handle(pos)
            over_close = self._close_rect().adjusted(-4, -4, 4, 4).contains(QPointF(pos))
            if over_handle or over_close:
                self.setCursor(Qt.CursorShape.SizeFDiagCursor if over_handle
                               else Qt.CursorShape.PointingHandCursor)
            elif self._in_title(pos):
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.setCursor(Qt.CursorShape.ArrowCursor)
            if over_handle != self._hover_handle or over_close != getattr(self, "_hover_close", False):
                self._hover_handle = over_handle
                self._hover_close = over_close
                self.update()
            return

        gp = event.globalPosition().toPoint()
        if self._drag == "move":
            target = gp - self._drag_off
            screen = QGuiApplication.screenAt(gp)
            if screen:
                g = screen.geometry()
                snap = int(T.SNAP_EDGE * (screen.devicePixelRatio() or 1))
                if abs(target.x() - g.left()) < snap:
                    target.setX(g.left())
                if abs(target.y() - g.top()) < snap:
                    target.setY(g.top())
                if abs(target.x() + self.width() - g.right()) < snap:
                    target.setX(g.right() - self.width())
                if abs(target.y() + self.height() - g.bottom()) < snap:
                    target.setY(g.bottom() - self.height())
            self.move(target)
        elif self._drag == "resize":
            dx = gp.x() - self._drag_off.x()
            dy = gp.y() - self._drag_off.y()
            self.resize(max(int(MIN_W), self._start_w + dx),
                        max(int(MIN_H), self._start_h + dy))
            self._clamp_scroll()

    def mouseReleaseEvent(self, event) -> None:
        self._drag = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def resizeEvent(self, event) -> None:
        # 拖右下角、折叠 / 展开、程序化 resize 都走这里，正文控件跟着同步
        self._apply_view_geometry()
        super().resizeEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._in_title(event.position().toPoint()):
            self.collapsed = not self.collapsed
            if self.collapsed:
                self._expanded_h = self.height()
                self.resize(self.width(), int(TITLE_H + 2))
            else:
                self.resize(self.width(), int(getattr(self, "_expanded_h", 360)))
            self._apply_view_geometry()   # resize 已触发过一次，这里兜住「高度没变」的情形
            self.update()

    def _wheel(self, event) -> None:
        """滚轮的唯一实现：标题栏和正文都走它，别让同一个窗口两种脾气。

        Ctrl → 改字号；否则直接推 QTextBrowser 的滚动条（不去碰 ``self._scroll``，
        那个字段只为 ``_layout_items`` 的初始高度估算留着）。
        """
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            step = 1 if event.angleDelta().y() > 0 else -1
            new_px = max(FONT_MIN, min(FONT_MAX, self.font_px + step))
            if new_px != self.font_px:
                self.font_px = new_px
                self._refresh_content()
            event.accept()
            return
        bar = self.view.verticalScrollBar()
        step = int(round(-event.angleDelta().y() / 120.0 * 60))
        if step:
            bar.setValue(bar.value() + step)
        event.accept()

    def wheelEvent(self, event) -> None:
        self._wheel(event)

    def eventFilter(self, obj, event) -> bool:
        # 正文上的滚轮收到窗口这一层：否则 Ctrl+滚轮 只有压在标题栏上才生效
        if obj is self.view:
            kind = event.type()
            if kind == QEvent.Type.Wheel:
                self._wheel(event)
                return True
            # Ctrl+C 且没有选区：QTextBrowser 会吃掉这个键但复制不出东西，
            # 于是「没选中就复制全部」在焦点落在正文上时会变成没反应。这里补上。
            if (kind == QEvent.Type.KeyPress
                    and event.key() == Qt.Key.Key_C
                    and event.modifiers() & Qt.KeyboardModifier.ControlModifier
                    and not self.view.textCursor().hasSelection()):
                self._copy_text()
                self._flash_status("已复制全部译文")
                event.accept()
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        # Ctrl+C：先看有没有选中。焦点在 view 上时这条根本轮不到（QTextBrowser 自己
        # 就复制选区并吃掉事件）；焦点在窗口上（刚打开、点过标题栏）时才走这里。
        if (event.key() == Qt.Key.Key_C
                and event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            sel = self.view.textCursor()
            if sel.hasSelection():
                self._copy_selection()
            else:
                self._copy_text()
                self._flash_status("已复制全部译文")
            event.accept()
            return
        super().keyPressEvent(event)

    def _flash_status(self, text: str) -> None:
        """窗口里没有状态栏，用一次性 tooltip 在光标处提示一下，别让它静默复制。"""
        try:
            QToolTip.showText(QCursor.pos(), text, self, self.rect(), 1500)
        except Exception:                  # noqa: BLE001 - 提示失败不影响复制本身
            pass

    def _clamp_scroll(self) -> None:
        self._scroll = max(0.0, min(self._max_scroll(), self._scroll))

    def _menu(self, gp: QPoint) -> None:
        menu = QMenu(self)
        # 复制排第一位（最常用的一项），文案里把快捷键写出来，否则没人知道能按 Ctrl+C
        menu.addAction("复制选中的文字  Ctrl+C", self._copy_selection)
        menu.addAction("复制全部译文", self._copy_text)
        menu.addAction("显示/隐藏原文", self._toggle_source)
        menu.addSeparator()
        menu.addAction("关闭", self.close)
        menu.exec(gp)

    def _copy_selection(self) -> None:
        """复制 QTextBrowser 里用户选中的部分；没有选中则提示。"""
        sel = self.view.textCursor()
        text = sel.selectedText().replace("\u2029", "\n") if sel.hasSelection() else ""
        if text:
            QApplication.clipboard().setText(text)
            self._flash_status("已复制选中文字")
        else:
            self._flash_status("先选中要复制的文字")

    def _copy_text(self) -> None:
        lines = []
        for _rect, src, dst in self.blocks:
            lines.append((src + "\n→ " + dst) if (self.show_source and src) else dst)
        QApplication.clipboard().setText("\n\n".join(lines))

    def _toggle_source(self) -> None:
        self.show_source = not self.show_source
        self._refresh_content()
        self.update()
