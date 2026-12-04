"""贴图持久化：``%APPDATA%\\SnipasteClone\\pins\\`` 下的 index.json + 每张图一个 png。

设计要点
--------
* **职责单一**：只管「记录怎么落盘、图片怎么落盘」，不碰任何 Qt 窗口 ——
  只 import ``QImage``（QtGui），没有 QtWidgets，测试可以在没有 QApplication
  的情况下直接跑。
* **绝不抛异常**：索引坏了、目录没权限、图片读不出来，一律 log 后返回空值。
  持久化是锦上添花的功能，任何一条失败都不该让贴图 / 启动挂掉。
* **原子写**：index.json 先写 ``.tmp`` 再原子替换，断电不会留下半截 JSON。
* **文件名消毒**：``pin_id`` 来自用户可以手改的 index.json，拼路径前必须过滤掉
  路径分隔符和 ``..``，否则一条恶意记录就能把 png 写到目录外。

对外接口
--------
``PINS_DIR`` / ``save_pins()`` / ``load_pins()`` / ``save_image()`` /
``load_image()`` / ``has_image()`` / ``remove_pin()`` / ``prune()`` /
``sweep_orphans()``

``load_pins()`` 返回 ``(records, ok)``：``ok is False`` 表示索引损坏，
调用方**不得**据此清理孤儿 png（见其 docstring）。
"""

from __future__ import annotations

import json
import logging
import os
import time

from PySide6.QtGui import QImage

import config

log = logging.getLogger(__name__)

#: 贴图存放目录（和 config.json 同根，便于用户一起备份）
PINS_DIR = os.path.join(config.config_dir(), "pins")
#: 索引文件名
INDEX_NAME = "index.json"
#: 索引格式版本（字段变化时 +1，便于以后迁移）
SCHEMA = 1

#: pin_id 允许的字符。生成端是 uuid4().hex[:12]，这里只做白名单过滤。
_ID_OK = set("0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ-_")


# --------------------------------------------------------------------- 路径
def _safe_id(pin_id) -> str:
    """把 ``pin_id`` 过滤成安全的文件名片段；不合法返回 ``""``。"""
    try:
        text = str(pin_id or "").strip()
        return "".join(ch for ch in text if ch in _ID_OK)
    except Exception:                      # noqa: BLE001 - 消毒失败就当作没有
        return ""


def _index_path() -> str:
    return os.path.join(PINS_DIR, INDEX_NAME)


def _png_path(pin_id: str) -> str:
    return os.path.join(PINS_DIR, _safe_id(pin_id) + ".png")


def _ensure_dir() -> str:
    os.makedirs(PINS_DIR, exist_ok=True)
    return PINS_DIR


def _as_float(value, fallback: float) -> float:
    try:
        return float(value)
    except Exception:                      # noqa: BLE001 - 手改坏的值退回默认
        return fallback


def _as_int(value, fallback: int) -> int:
    try:
        return int(round(float(value)))
    except Exception:                      # noqa: BLE001
        return fallback


# --------------------------------------------------------------------- 索引
def save_pins(records) -> bool:
    """把一组贴图记录写进 index.json；失败只 log，不抛。

    返回是否真的写成功 —— 调用方（``_save_pins_now``）用它决定能不能顺手清
    孤儿 png：索引没写成功时磁盘上还是旧索引，旧索引引用的图**不能**删。
    """
    try:
        pins = [dict(r) for r in (records or []) if isinstance(r, dict)]
        payload = {"schema": SCHEMA, "saved_at": time.time(), "pins": pins}
        _ensure_dir()
        path = _index_path()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.flush()
        os.replace(tmp, path)
        log.debug("贴图索引已落盘：%d 条", len(pins))
        return True
    except Exception:                      # noqa: BLE001 - 落盘失败不能影响贴图
        log.warning("写贴图索引失败", exc_info=True)
        return False


def load_pins() -> tuple[list[dict], bool]:
    """读 index.json，返回 ``(records, ok)`` —— 第二个值决定「能不能清理磁盘」。

    ``ok`` 的语义（**调用方必须按它决定是否允许删除磁盘文件**）：

    * ``ok is True`` —— 索引**可用**：要么文件 / 目录本来就不存在（正常空状态，
      此时 ``records`` 就是磁盘的权威内容，允许据它 ``sweep_orphans()``），
      要么解析完全成功。
    * ``ok is False`` —— 索引**损坏**：读取失败 / ``json`` 解析失败 / 顶层结构
      不合法（不是 dict、``pins`` 不是 list）/ 归一化阶段出意外。这时
      ``records`` 恒为 ``[]``，但它表示「读不出来」，**不是**「没有贴图」。
      **不得据此调用 :func:`sweep_orphans` / :func:`prune` 等删除操作** ——
      否则内存里的空集合会被当成权威记录，盘上所有 png 都被判成孤儿删掉，
      用户的贴图图片永久丢失。

    本函数不抛异常（``pin_store`` 的既有约定）：任何意外异常都归为
    ``([], False)``。
    """
    try:
        return _load_pins_impl()
    except Exception:                      # noqa: BLE001 - 任何意外都按「索引不可用」
        log.warning("读贴图索引时出现意外异常，按损坏处理", exc_info=True)
        return [], False


def _load_pins_impl() -> tuple[list[dict], bool]:
    """``load_pins`` 的实现体；意外异常由 ``load_pins`` 兜成 ``([], False)``。"""
    try:
        with open(_index_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        # 文件不存在 / 目录不存在都走这里 —— 这是正常状态，允许后续清理孤儿。
        log.debug("没有贴图索引文件，按空处理")
        return [], True
    except Exception:                      # noqa: BLE001 - 读不出来 ≠ 没有贴图
        log.warning("读贴图索引失败，按损坏处理（本次不清理孤儿）", exc_info=True)
        return [], False
    try:
        if not isinstance(data, dict):
            log.warning("贴图索引结构不对（顶层不是对象），按损坏处理")
            return [], False
        raw = data.get("pins")
        if not isinstance(raw, list):
            log.warning("贴图索引结构不对（pins 不是列表），按损坏处理")
            return [], False
        out: list[dict] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            pin_id = _safe_id(item.get("pin_id"))
            if not pin_id:
                continue                    # 没有可用 id 的记录读回来也没法加载图片
            out.append({
                "pin_id": pin_id,
                "x": _as_int(item.get("x"), 0),
                "y": _as_int(item.get("y"), 0),
                "scale": _as_float(item.get("scale"), 1.0),
                "hidden": bool(item.get("hidden", False)),
                "ts": _as_float(item.get("ts"), 0.0),
                # 逻辑尺寸（新格式）。旧记录没有这两个键 → 归零，
                # 调用方见到 0 就知道「得自己按 png 像素 / dpr 反推」。
                "w": _as_int(item.get("w"), 0),
                "h": _as_int(item.get("h"), 0),
                # 显示变换（新格式）。旧记录没有 → 不旋转、不镜像。
                # rotation 取模 360：手改成 -90 / 450 也归一成合法值。
                "rotation": _as_int(item.get("rotation"), 0) % 360,
                "flip_h": bool(item.get("flip_h", False)),
                "flip_v": bool(item.get("flip_v", False)),
            })
        log.debug("贴图索引读取成功：%d 条", len(out))
        return out, True
    except Exception:                      # noqa: BLE001 - 归一化阶段也不能抛
        log.warning("解析贴图索引失败，按损坏处理（本次不清理孤儿）", exc_info=True)
        return [], False


# --------------------------------------------------------------------- 图片
def save_image(pin_id, img) -> bool:
    """把 ``img`` 存成 ``<pin_id>.png``，返回是否成功。"""
    try:
        safe = _safe_id(pin_id)
        if not safe or img is None or img.isNull():
            return False
        _ensure_dir()
        path = _png_path(safe)
        ok = bool(img.save(path, "PNG"))
        if not ok:
            log.warning("保存贴图图片失败：%s", path)
        return ok
    except Exception:                      # noqa: BLE001
        log.warning("保存贴图图片异常：%s", pin_id, exc_info=True)
        return False


def load_image(pin_id):
    """读回 ``<pin_id>.png``；不存在或损坏时返回 ``None``。"""
    try:
        safe = _safe_id(pin_id)
        if not safe:
            return None
        path = _png_path(safe)
        if not os.path.isfile(path):
            log.debug("贴图图片不存在：%s", path)
            return None
        img = QImage(path)
        if img.isNull():
            log.warning("贴图图片读取为空：%s", path)
            return None
        return img
    except Exception:                      # noqa: BLE001
        log.warning("读贴图图片异常：%s", pin_id, exc_info=True)
        return None


def has_image(pin_id) -> bool:
    """``<pin_id>.png`` 是否已经存在（存在就别重写，几 MB 的图写一次很贵）。"""
    try:
        safe = _safe_id(pin_id)
        return bool(safe) and os.path.isfile(_png_path(safe))
    except Exception:                      # noqa: BLE001
        return False


def remove_pin(pin_id) -> None:
    """删除该贴图的 png（索引由 :func:`save_pins` 另行重写）。"""
    try:
        safe = _safe_id(pin_id)
        if not safe:
            return
        path = _png_path(safe)
        if os.path.isfile(path):
            os.remove(path)
            log.debug("已删除贴图图片：%s", path)
    except Exception:                      # noqa: BLE001
        log.warning("删除贴图图片失败：%s", pin_id, exc_info=True)


def prune(records, limit: int) -> list[dict]:
    """超过 ``limit`` 时按 ``ts`` 保留最新 limit 条，被淘汰的 png 一并删掉。

    返回保留的记录（**保持传入顺序**，让贴图叠放次序和原来一致）。
    """
    try:
        items = [r for r in (records or []) if isinstance(r, dict)]
        try:
            limit = int(limit)
        except Exception:                  # noqa: BLE001
            limit = 0
        if limit < 0:
            limit = 0
        if len(items) <= limit:
            return items
        ranked = sorted(items, key=lambda r: _as_float(r.get("ts"), 0.0),
                        reverse=True)
        keep = {_safe_id(r.get("pin_id")) for r in ranked[:limit]}
        dropped = [_safe_id(r.get("pin_id")) for r in items
                   if _safe_id(r.get("pin_id")) not in keep]
        for pin_id in dropped:
            remove_pin(pin_id)
        log.info("贴图超过上限 %d 条，已淘汰 %d 张最旧的", limit, len(dropped))
        return [r for r in items if _safe_id(r.get("pin_id")) in keep]
    except Exception:                      # noqa: BLE001 - 清理失败就原样返回
        log.warning("清理超限贴图失败", exc_info=True)
        return [r for r in (records or []) if isinstance(r, dict)]


def sweep_orphans(keep_ids) -> int:
    """删掉 pins 目录里不在 ``keep_ids`` 中的 ``.png``，返回删除数量。

    为什么需要它：:func:`prune` 只在「记录超限」时删 png。贴图被销毁（双击 /
    隐藏栈超限 / 用户关掉）后记录消失了，png 却留在盘上再也不会被引用。

    安全边界（三条都必须守住）：
    1. 只处理 ``.png`` 后缀 —— ``index.json``、``*.png.tmp`` 等一律不碰；
    2. 文件名（去后缀）必须能通过 :func:`_safe_id` 并且**过滤前后完全一致**，
       即它长得就像本模块自己写出来的 ``<pin_id>.png``。用户往这个目录里随手
       丢的 ``family photo.png``（空格 / 非 ASCII 名）因此不会被误删；
    3. 只在 ``PINS_DIR`` 里 ``os.listdir`` + 拼名，从不用传进来的 id 拼路径，
       所以 ``../..`` 之类的穿越值最多把自己的前缀过滤成一个无害的文件名，
       删不到目录外的任何东西。
    整个函数 try/except，失败只 log 返回 0。
    """
    try:
        if not os.path.isdir(PINS_DIR):
            return 0
        keep_names = set()
        for pin_id in (keep_ids or []):
            safe = _safe_id(pin_id)
            if safe:
                keep_names.add(safe + ".png")
        removed = 0
        for name in os.listdir(PINS_DIR):
            if not name.lower().endswith(".png"):
                continue                   # 只碰 .png，index.json 原样留着
            stem = name[:-4]
            if _safe_id(stem) != stem:
                continue                   # 不是我们写出来的文件名，别动
            if name in keep_names:
                continue
            path = os.path.join(PINS_DIR, name)
            if not os.path.isfile(path):
                continue
            try:
                os.remove(path)
                removed += 1
            except OSError:                # 单张删不掉（被占用 / 无权限）不打断整轮
                log.warning("删除孤儿贴图失败：%s", path, exc_info=True)
        if removed:
            log.info("清理孤儿贴图图片 %d 张（保留 %d 张）",
                     removed, len(keep_names))
        return removed
    except Exception:                      # noqa: BLE001 - 清理失败不能影响贴图
        log.warning("清理孤儿贴图失败", exc_info=True)
        return 0
