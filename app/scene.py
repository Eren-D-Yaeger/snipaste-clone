"""Frozen screen pictures for every monitor, and the shared drawing surface.

One grab is taken when a snipping starts; every overlay window paints its own
slice of that frozen picture, so the screen looks still while you drag.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPixmap


@dataclass
class Shot:
    geometry: QRect      # logical, virtual-desktop coordinates
    image: QImage        # device pixels
    dpr: float

    @property
    def device_rect(self) -> QRect:
        return QRect(self.geometry.x(), self.geometry.y(),
                     round(self.geometry.width() * self.dpr),
                     round(self.geometry.height() * self.dpr))


class CaptureScene:
    """All monitors as one frozen canvas addressed in global logical points."""

    def __init__(self, shots: list[Shot]):
        self.shots = shots
        self._mosaic_cache: dict[tuple[float, int], tuple[QImage, QRectF]] = {}
        if shots:
            g = shots[0].geometry
            for s in shots[1:]:
                g = g.united(s.geometry)
            self.bounds = QRectF(g)
        else:
            self.bounds = QRectF()

    # -- construction -------------------------------------------------
    @classmethod
    def grab(cls) -> "CaptureScene":
        shots: list[Shot] = []
        for screen in QGuiApplication.screens():
            geo = screen.geometry()
            pm: QPixmap = screen.grabWindow(0)
            if pm.isNull():
                continue
            img = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32)
            dpr = img.width() / geo.width() if geo.width() else screen.devicePixelRatio()
            shots.append(Shot(geo, img, dpr))
        if not shots:  # extremely defensive: a blank canvas of the primary screen
            screen = QGuiApplication.primaryScreen()
            geo = screen.geometry()
            img = QImage(geo.size(), QImage.Format.Format_ARGB32)
            img.fill(QColor("#1b1b1e"))
            shots.append(Shot(geo, img, 1.0))
        return cls(shots)

    # -- queries ------------------------------------------------------
    def screen_at(self, gp: QPointF) -> Optional[Shot]:
        p = QPoint(int(gp.x()), int(gp.y()))
        for s in self.shots:
            if s.geometry.contains(p):
                return s
        # nearest monitor when the point sits just outside every rectangle
        best, dist = None, None
        for s in self.shots:
            c = s.geometry.center()
            d = (c.x() - p.x()) ** 2 + (c.y() - p.y()) ** 2
            if dist is None or d < dist:
                best, dist = s, d
        return best

    def dpr_at(self, gp: QPointF) -> float:
        s = self.screen_at(gp)
        return s.dpr if s else 1.0

    def sample(self, gp: QPointF) -> QColor:
        """Colour of the frozen picture at a global point (logical coords)."""
        s = self.screen_at(gp)
        if not s:
            return QColor(0, 0, 0)
        x = int((gp.x() - s.geometry.x()) * s.dpr)
        y = int((gp.y() - s.geometry.y()) * s.dpr)
        x = max(0, min(s.image.width() - 1, x))
        y = max(0, min(s.image.height() - 1, y))
        return s.image.pixelColor(x, y)

    # -- painting -----------------------------------------------------
    def paint_background(self, painter: QPainter) -> None:
        """Painter is already set up so that global points map to the target."""
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        for s in self.shots:
            painter.drawImage(QRectF(s.geometry), s.image)

    def mosaic_layer(self, block: float) -> tuple[QImage, QRectF]:
        """A pixelated copy of the whole canvas, built once per block size."""
        key = (round(block, 2), 0)
        cached = self._mosaic_cache.get(key)
        if cached is not None:
            return cached
        b = max(2.0, float(block))
        w = max(1, int(math.ceil(self.bounds.width() / b)))
        h = max(1, int(math.ceil(self.bounds.height() / b)))
        small = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        small.fill(QColor(0, 0, 0, 0))
        painter = QPainter(small)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        for s in self.shots:
            sw = max(1, round(s.geometry.width() / b))
            sh = max(1, round(s.geometry.height() / b))
            # a smooth downscale averages each block, which is the mosaic look
            part = s.image.scaled(sw, sh, Qt.AspectRatioMode.IgnoreAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation)
            painter.drawImage(QRectF((s.geometry.x() - self.bounds.x()) / b,
                                     (s.geometry.y() - self.bounds.y()) / b,
                                     sw, sh), part)
        painter.end()
        self._mosaic_cache[key] = (small, QRectF(self.bounds))
        if len(self._mosaic_cache) > 6:
            self._mosaic_cache.pop(next(iter(self._mosaic_cache)))
        return small, QRectF(self.bounds)

    def render(self, rect: QRectF, items, dpr: float) -> QImage:
        """Render the selection, annotations included, at device resolution."""
        width = max(1, round(rect.width() * dpr))
        height = max(1, round(rect.height() * dpr))
        out = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        out.fill(QColor(0, 0, 0, 0))
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.scale(dpr, dpr)
        p.translate(-rect.left(), -rect.top())
        p.save()
        p.setClipRect(rect)
        self.paint_background(p)
        p.restore()
        p.save()
        p.setClipRect(rect)
        for item in items:
            item.draw(p, self)
        p.restore()
        p.end()
        out.setDevicePixelRatio(1.0)
        return out


def clamp_point(pt: QPointF, rect: QRectF) -> QPointF:
    return QPointF(min(max(pt.x(), rect.left()), rect.right()),
                   min(max(pt.y(), rect.top()), rect.bottom()))


def normalised(a: QPointF, b: QPointF) -> QRectF:
    r = QRectF(a, b).normalized()
    return r


def point_on_edge(pt: QPointF, rect: QRectF, tol: float) -> bool:
    return (rect.adjusted(-tol, -tol, tol, tol).contains(pt))
