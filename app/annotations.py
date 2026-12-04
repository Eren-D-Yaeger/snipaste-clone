"""The eight annotation tools, drawn in global screen coordinates."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QPainter,
                           QPainterPath, QPainterPathStroker, QPen, QPolygonF)

from scene import CaptureScene


def _dist_point_segment(p: QPointF, a: QPointF, b: QPointF) -> float:
    """点 P 到线段 AB 的最短距离（全部为全局坐标）。"""
    ax, ay = float(a.x()), float(a.y())
    bx, by = float(b.x()), float(b.y())
    px, py = float(p.x()), float(p.y())
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    if denom <= 1e-9:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / denom
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


@dataclass
class Item:
    kind: str                       # rect | ellipse | arrow | line | pencil | highlight | mosaic | text
    color: QColor
    width: float
    points: list[QPointF] = field(default_factory=list)
    filled: bool = False
    text: str = ""
    font_px: int = 18
    bold: bool = True
    background: QColor | None = None

    # -- geometry -----------------------------------------------------
    def head(self) -> QPointF:
        return self.points[-1] if self.points else QPointF()

    def tail(self) -> QPointF:
        return self.points[0] if self.points else QPointF()

    def bounds(self) -> QRectF:
        if self.kind == "text":
            f = self.font()
            fm = QFontMetricsF(f)
            br = fm.boundingRect(QRectF(0, 0, 4000, 4000),
                                 int(Qt.TextFlag.TextWordWrap), self.text or " ")
            return QRectF(self.tail(), br.size()).adjusted(-4, -4, 4, 4)
        if not self.points:
            return QRectF()
        # 直接算 min/max：Qt 对 isNull() 的零尺寸矩形做并集时会短路返回对方，
        # 所以用 QRectF(p, p) 逐个并起来会失效、最终只剩最后一个点。
        xs = [p.x() for p in self.points]
        ys = [p.y() for p in self.points]
        pad = max(self.width, 4.0) * 2.0
        return QRectF(min(xs) - pad, min(ys) - pad,
                      (max(xs) - min(xs)) + pad * 2,
                      (max(ys) - min(ys)) + pad * 2)

    def font(self) -> QFont:
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(max(6, int(round(self.font_px))))
        f.setBold(self.bold)
        return f

    def hit_test(self, pos, tol: float = 6.0) -> bool:
        """判断 ``pos``（全局坐标）是否落在本标注的可点区域内。"""
        if pos is None:
            return False
        p = QPointF(float(pos.x()), float(pos.y()))
        if self.kind in ("text", "rect", "ellipse", "mosaic"):
            return self.hit_box().adjusted(-tol, -tol, tol, tol).contains(p)
        reach = max(float(self.width), 4.0) + tol
        if self.kind in ("arrow", "line"):
            if len(self.points) < 2:
                return self.hit_box().adjusted(-tol, -tol, tol, tol).contains(p)
            return _dist_point_segment(p, self.tail(), self.head()) <= reach
        if self.kind in ("pencil", "highlight"):
            pts = self.points
            if not pts:
                return False
            if len(pts) == 1:
                return math.hypot(p.x() - pts[0].x(), p.y() - pts[0].y()) <= reach
            best = min(_dist_point_segment(p, pts[i], pts[i + 1])
                       for i in range(len(pts) - 1))
            return best <= reach
        return self.hit_box().adjusted(-tol, -tol, tol, tol).contains(p)

    def _points_rect(self) -> QRectF:
        """所有点的包围盒（与 bounds() 不同：不依赖 QRectF.united 对零尺寸矩形的处理）。"""
        if not self.points:
            return QRectF()
        xs = [pt.x() for pt in self.points]
        ys = [pt.y() for pt in self.points]
        return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

    def hit_box(self) -> QRectF:
        """命中判断与选中高亮共用的矩形：text 用字体度量，其余用点包围盒。"""
        if self.kind == "text":
            return self.bounds()
        return self._points_rect()

    def move_by(self, dx: float, dy: float) -> None:
        """整体平移：所有 points 各加 (dx, dy)。"""
        if not self.points:
            return
        self.points = [QPointF(pt.x() + dx, pt.y() + dy) for pt in self.points]

    # -- painting -----------------------------------------------------
    def draw(self, p: QPainter, scene: CaptureScene) -> None:
        if self.kind in ("rect", "ellipse"):
            self._draw_shape(p)
        elif self.kind in ("arrow", "line"):
            self._draw_line(p)
        elif self.kind in ("pencil", "highlight"):
            self._draw_stroke(p)
        elif self.kind == "mosaic":
            self._draw_mosaic(p, scene)
        elif self.kind == "text":
            self._draw_text(p)

    def _stroke_path(self, width: float) -> QPainterPath:
        path = QPainterPath()
        pts = self.points
        if not pts:
            return path
        if len(pts) == 1:
            path.addEllipse(pts[0], width / 2.0, width / 2.0)
            return path
        path.moveTo(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        stroker = QPainterPathStroker()
        stroker.setWidth(max(1.0, width))
        stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
        stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        return stroker.createStroke(path)

    def _draw_shape(self, p: QPainter) -> None:
        r = QRectF(self.tail(), self.head()).normalized()
        if r.width() < 0.5 or r.height() < 0.5:
            return
        pen = QPen(self.color, self.width)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        p.setPen(pen)
        if self.filled:
            fill = QColor(self.color)
            fill.setAlpha(70)
            p.setBrush(fill)
        else:
            p.setBrush(Qt.BrushStyle.NoBrush)
        if self.kind == "rect":
            p.drawRect(r)
        else:
            p.drawEllipse(r)

    def _draw_line(self, p: QPainter) -> None:
        a, b = self.tail(), self.head()
        pen = QPen(self.color, self.width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self.kind == "line":
            p.drawLine(a, b)
            return
        # arrow: shorten the shaft so the head is not doubled
        angle = math.atan2(b.y() - a.y(), b.x() - a.x())
        head_len = max(12.0, self.width * 4.4)
        shaft_end = QPointF(b.x() - math.cos(angle) * head_len * 0.75,
                            b.y() - math.sin(angle) * head_len * 0.75)
        p.drawLine(a, shaft_end)
        half = max(5.5, self.width * 2.2)
        base = QPointF(b.x() - math.cos(angle) * head_len,
                       b.y() - math.sin(angle) * head_len)
        nx, ny = -math.sin(angle), math.cos(angle)
        poly = QPolygonF([b,
                          QPointF(base.x() + nx * half, base.y() + ny * half),
                          QPointF(base.x() - nx * half, base.y() - ny * half)])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.color)
        p.drawPolygon(poly)

    def _draw_stroke(self, p: QPainter) -> None:
        pts = self.points
        if len(pts) < 1:
            return
        if self.kind == "highlight":
            color = QColor(self.color)
            color.setAlpha(88)
            pen = QPen(color, max(6.0, self.width * 3.2))
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        else:
            pen = QPen(self.color, self.width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if len(pts) == 1:
            p.drawPoint(pts[0])
            return
        path = QPainterPath(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        p.drawPath(path)

    def _draw_mosaic(self, p: QPainter, scene: CaptureScene) -> None:
        if not self.points:
            return
        block = max(6.0, self.width * 3.4)
        path = self._stroke_path(max(10.0, self.width * 2.6))
        img, bounds = scene.mosaic_layer(block)
        p.save()
        p.setClipPath(path)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        p.drawImage(bounds, img)
        p.restore()

    def _draw_text(self, p: QPainter) -> None:
        f = self.font()
        p.setFont(f)
        fm = QFontMetricsF(f)
        line_h = fm.lineSpacing()
        x, y = self.tail().x(), self.tail().y() + fm.ascent()
        if self.background is not None and self.background.alpha() > 0:
            br = fm.boundingRect(QRectF(0, 0, 4000, 4000),
                                 int(Qt.TextFlag.TextWordWrap), self.text or " ")
            box = QRectF(x - 3, self.tail().y() - 2, br.width() + 6, br.height() + 4)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self.background)
            p.drawRoundedRect(box, 3, 3)
        p.setPen(QPen(self.color))
        for line in (self.text or "").split("\n"):
            p.drawText(QPointF(x, y), line)
            y += line_h


def text_size(text: str, font: QFont) -> QRectF:
    fm = QFontMetricsF(font)
    return fm.boundingRect(QRectF(0, 0, 4000, 4000),
                           int(Qt.TextFlag.TextWordWrap), text or " ")
