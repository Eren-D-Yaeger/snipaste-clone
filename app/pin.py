"""Pin-to-screen windows: drag to move, wheel to zoom, double click to close."""
from __future__ import annotations

import math
from uuid import uuid4

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication, QMenu, QWidget

import ui_theme as T

ZOOM_MIN = 0.1
ZOOM_MAX = 8.0
ZOOM_STEP = 1.1


class PinWindow(QWidget):
    def __init__(self, image: QImage, logical_size, top_left: QPoint | None = None,
                 on_translate=None, on_hide=None, pin_id=None, on_changed=None,
                 visible: bool = True):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        # 保留 WA_DeleteOnClose：close() 仍是唯一「真销毁」路径（destroy_pin 用它，
        # Alt+F4 / 系统关窗也归这条，不会留下不可见也不可恢复的孤儿窗口）。
        # 四个「关闭」入口已改走 hide_pin()，它们不再调 close()。
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.image = image
        self.on_translate = on_translate
        self.on_hide = on_hide
        #: 持久化身份：恢复时由外部传入，新建时现生成（12 位够用，也当文件名）
        self.pin_id = pin_id or uuid4().hex[:12]
        #: 状态变更回调（拖动 / 缩放 / 隐藏 / 恢复结束时通知，外部据此防抖落盘）
        self.on_changed = on_changed
        self.base_w = max(1.0, float(logical_size[0]))
        self.base_h = max(1.0, float(logical_size[1]))
        self.scale = 1.0
        #: 显示变换：旋转角度（0/90/180/270）+ 水平/垂直镜像。只影响绘制和窗口尺寸，
        #: 不动 ``self.image`` —— 剪贴板复制 / 翻译拿到的仍是原图。
        self.rotation = 0          # 0 / 90 / 180 / 270
        self.flip_h = False
        self.flip_v = False
        self._drag_offset: QPoint | None = None
        self._hover = False
        self.resize(int(round(self.base_w)), int(round(self.base_h)))
        if top_left is None:
            top_left = QPoint(120, 120)
        self.move(top_left)
        self.setToolTip("拖动移动 · 滚轮缩放 · 双击隐藏（托盘菜单可恢复）")
        if visible:
            self.show()
            self.raise_()
            self.activateWindow()

    # ------------------------------------------------------------------
    def _notify_changed(self) -> None:
        """状态变了：通知外面（Controller 会防抖落盘）。回调抛异常不能影响贴图。"""
        if callable(self.on_changed):
            try:
                self.on_changed(self)
            except Exception:              # noqa: BLE001 - 落盘失败不能挡住交互
                pass

    # ------------------------------------------------------------ 变换（旋转 / 镜像）
    def displayed_size(self) -> tuple[int, int]:
        """当前显示尺寸（逻辑 px）。旋转 90°/270° 时宽高互换。"""
        bw, bh = self.base_w, self.base_h
        if self.rotation in (90, 270):
            bw, bh = bh, bw
        return (max(1, int(round(bw * self.scale))),
                max(1, int(round(bh * self.scale))))

    def _apply_size(self) -> None:
        """按当前 ``scale`` + 变换重算窗口尺寸并重绘（唯一的 resize 入口）。"""
        w, h = self.displayed_size()
        self.resize(w, h)
        self.update()

    def _apply_transform(self, rotation=None, flip_h=None, flip_v=None) -> None:
        """统一入口：改变换后重算窗口尺寸、重绘，并通知外部落盘。"""
        if rotation is not None:
            self.rotation = int(rotation) % 360
        if flip_h is not None:
            self.flip_h = bool(flip_h)
        if flip_v is not None:
            self.flip_v = bool(flip_v)
        self._apply_size()
        self._notify_changed()

    def rotate_cw(self) -> int:
        self._apply_transform(rotation=self.rotation + 90)
        return self.rotation

    def rotate_ccw(self) -> int:
        self._apply_transform(rotation=self.rotation - 90)
        return self.rotation

    def flip_horiz(self) -> None:
        self._apply_transform(flip_h=not self.flip_h)

    def flip_vert(self) -> None:
        self._apply_transform(flip_v=not self.flip_v)

    def set_transform(self, rotation, flip_h, flip_v) -> None:
        """恢复用：一次性设好三种变换（不触发 on_changed，不写盘）。"""
        self.rotation = int(rotation or 0) % 360
        self.flip_h = bool(flip_h)
        self.flip_v = bool(flip_v)
        self._apply_size()

    def state(self) -> dict:
        """当前贴图的可持久化状态。

        ``w`` / ``h`` 是**建窗时传入的逻辑尺寸**（``base_w`` / ``base_h``），
        不是当前窗口尺寸：缩放由 ``scale`` 单独记，恢复时 ``base * scale`` 才对。
        存它的理由：png 是设备像素，靠「像素 / 所在屏 dpr」反推逻辑尺寸会偏 ——
        建窗时用的是 ``img_dpr(>1 时) else screen_dpr``，两者不等时差一倍。
        """
        return {"pin_id": self.pin_id, "x": int(self.x()), "y": int(self.y()),
                "scale": float(self.scale), "hidden": not self.isVisible(),
                "w": int(round(self.base_w)), "h": int(round(self.base_h)),
                "rotation": int(self.rotation),
                "flip_h": bool(self.flip_h), "flip_v": bool(self.flip_v)}

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        # 图像走「平移到中心 → 旋转 → 镜像 → 在中心画」这条路；
        # 边框仍在变换之外按 rect() 画，否则 1px 白边会跟着转成一圈歪的。
        w, h = self.displayed_size()
        p.save()
        p.translate(w / 2.0, h / 2.0)
        if self.rotation:
            p.rotate(self.rotation)
        if self.flip_h or self.flip_v:
            p.scale(-1.0 if self.flip_h else 1.0, -1.0 if self.flip_v else 1.0)
        bw, bh = self.base_w * self.scale, self.base_h * self.scale
        p.drawImage(QRectF(-bw / 2.0, -bh / 2.0, bw, bh), self.image)
        p.restore()
        r = QRectF(self.rect())
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 45), 1))
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        if self._hover:
            p.setPen(QPen(T.ACCENT, 1))
            p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()

    # ------------------------------------------------------------------
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.raise_()
        elif event.button() == Qt.MouseButton.MiddleButton:
            self.hide_pin()
        elif event.button() == Qt.MouseButton.RightButton:
            self._menu(event.globalPosition().toPoint())

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is None:
            return
        target = event.globalPosition().toPoint() - self._drag_offset
        screen = QGuiApplication.screenAt(event.globalPosition().toPoint())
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

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self._notify_changed()             # 拖动结束，位置已定，可以落盘了

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.hide_pin()

    def wheelEvent(self, event) -> None:
        notches = event.angleDelta().y() / 120.0
        if not notches:
            return
        old = self.scale
        new = max(ZOOM_MIN, min(ZOOM_MAX, old * (ZOOM_STEP ** notches)))
        if abs(new - old) < 1e-6:
            return
        # keep the point under the pointer still
        # 旋转 90° 时窗口宽高互换，尺寸只能由 _apply_size()/displayed_size() 算 ——
        # 但「指针下的点不动」用的仍是**统一缩放比** ratio，两个方向同比变化，
        # 所以锚点公式与旋转无关，不必区分 0/90/180/270。
        local = event.position()
        ratio = new / old
        px = self.x() + local.x()
        py = self.y() + local.y()
        new_x = int(round(px - local.x() * ratio))
        new_y = int(round(py - local.y() * ratio))
        self.scale = new
        self._apply_size()                 # resize 到 displayed_size()
        self.move(new_x, new_y)
        self._notify_changed()             # 缩放后新的 scale / 位置要进持久化
        event.accept()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide_pin()
        elif event.key() == Qt.Key.Key_C and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            QApplication.clipboard().setImage(self.image)
        else:
            super().keyPressEvent(event)

    def _menu(self, at: QPoint) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background: #2d2d30; color: #f1f1f2; border: 1px solid #4a4a4e;"
            " padding: 4px; } QMenu::item { padding: 5px 22px; }"
            " QMenu::item:selected { background: #4EA1FF; }")
        menu.addAction("复制图片", lambda: QApplication.clipboard().setImage(self.image))
        rot = QMenu("旋转", menu)
        rot.addAction("向右 90°", self.rotate_cw)
        rot.addAction("向左 90°", self.rotate_ccw)
        rot.addSeparator()
        rot.addAction("水平翻转", self.flip_horiz)
        rot.addAction("垂直翻转", self.flip_vert)
        rot.addSeparator()
        rot.addAction("复位（不旋转）",
                      lambda: self._apply_transform(rotation=0, flip_h=False, flip_v=False))
        menu.addMenu(rot)
        if callable(self.on_translate):
            # 子菜单三项 = 一次方向覆盖：点哪项就把哪个方向交给 Controller 落盘，
            # 并用这个方向翻译**这一张**贴图的原图。首项传 None（不改全局）。
            sub = QMenu("翻译这张图", menu)
            sub.addAction("跟随当前方向", lambda: self._request_translate(None))
            sub.addAction("中 → 英", lambda: self._request_translate("zh2en"))
            sub.addAction("英 → 中", lambda: self._request_translate("en2zh"))
            menu.addMenu(sub)
        menu.addAction("原始大小", self._reset_zoom)
        menu.addSeparator()
        menu.addAction("隐藏贴图", self.hide_pin)
        menu.exec(at)

    def _request_translate(self, direction=None) -> None:
        """右键「翻译这张图」：把**原图**（不是缩放后的）交给外部翻译回调，可指定方向。

        ``direction``：``None`` = 跟随配置里的当前方向（首项「跟随当前方向」）；
        ``"zh2en"`` / ``"en2zh"`` = 这一项对应的方向，由 Controller 落盘后生效。
        """
        if callable(self.on_translate):
            try:
                self.on_translate(self.image, direction)
            except TypeError:
                # 兼容只接受一个参数的旧回调
                self.on_translate(self.image)

    # ------------------------------------------------------------ 隐藏 / 恢复
    def hide_pin(self) -> None:
        """关闭 = 隐藏（可从隐藏栈恢复）；真正的销毁走 :meth:`destroy_pin`。"""
        self.hide()
        if callable(self.on_hide):
            self.on_hide(self)
        self._notify_changed()             # 隐藏状态要落盘（重启后仍在隐藏栈里）

    def restore_pin(self) -> None:
        """从隐藏栈恢复显示；原位置已不在任何屏幕内时钳回主屏可视区。"""
        try:
            screen = QGuiApplication.screenAt(self.pos())
            if screen is None:
                screen = QGuiApplication.primaryScreen()
            if screen is not None:
                g = screen.availableGeometry()
                x = max(g.left(), min(self.x(), g.right() - self.width() + 1))
                y = max(g.top(), min(self.y(), g.bottom() - self.height() + 1))
                if (x, y) != (self.x(), self.y()):
                    self.move(x, y)
        except Exception:                  # noqa: BLE001 - 定位失败不能挡住恢复
            pass
        self.show()
        self.raise_()
        self._notify_changed()             # 恢复后 hidden=False，别让重启又把它藏起来

    def destroy_pin(self) -> None:
        """真正销毁（隐藏栈超上限时由外部调用）。

        本窗口带着 ``WA_DeleteOnClose``，所以 ``close()`` 就是销毁路径；
        继承来的 ``destroyed`` 信号会把窗口从 Controller 的列表里摘掉。
        """
        self.close()

    def _reset_zoom(self) -> None:
        self.scale = 1.0
        self._apply_size()                 # 保留旋转/镜像，只把缩放复位
        self._notify_changed()

