"""配置持久化：``%APPDATA%\\PinFrame\\config.json``，纯标准库实现。

为什么要单独一个模块
-------------------
热键、导出、翻译、设置页都要读同一份用户偏好，如果各写各的就会互相 import
成环。这里做成一个没有 Qt 依赖的纯数据模块，谁都能安全引入（包括后台线程）。

对外接口（P2 阶段的设置页会直接用，名字不要改）
-----------------------------------------------
``DEFAULTS`` / ``load()`` / ``save()`` / ``get()`` / ``set()`` / ``reset()``

另外对外暴露两张**校验表**（供设置页做下拉框/滑块的取值范围，别自己再抄一份）：
``VALID_VALUES`` 枚举型字段的合法值、``RANGES`` 数值型字段的闭区间。

设计要点
--------
* **纯标准库**：只 import json / os / logging，绝不碰 PySide6；
* **原子写**：先写 ``config.json.tmp`` 再 ``os.replace``，
  断电或崩溃不会留下半截文件（Windows 上 replace 也是原子覆盖）；
* **补全新增的键**：老版本配置文件缺新键时按默认值补齐，用户不用手改文件；
* **坏文件不致命**：JSON 解析失败时把原文件备份成 ``config.json.bak`` 再回默认值；
* **三道校验**（只在 ``_merge()`` / 也就是读盘时做，``save()`` 原样落盘）：
  1. 类型同族 —— 不对就退回默认值（``"autostart": 1`` 这种手改坏的值会被挡掉）；
  2. 枚举合法 —— 不在 ``VALID_VALUES`` 里就退回默认值（``theme="purple"`` → ``"dark"``）；
  3. 数值区间 —— 超出 ``RANGES`` 就 clamp 到边界（``jpeg_quality=999`` → ``100``）。
  之所以 clamp 而不是退回默认值：这些字段用户是有意调大/调小的，
  夹到边界比把他的设置整个抹掉更符合预期。
"""

from __future__ import annotations

import json
import logging
import os
import shutil

log = logging.getLogger(__name__)

#: 配置目录名（在 %APPDATA% 下面）
APP_DIR_NAME = "PinFrame"
#: 历史配置目录名（用于一次性向后兼容迁移，绝不删除旧目录）
LEGACY_APP_DIR_NAME = "SnipasteClone"
#: 配置文件名
CONFIG_NAME = "config.json"

#: 程序版本号（唯一来源，别处应从这里读或与它保持一致）。
#: settings_dialog 会用正则扫这一行来显示版本；它读不到时退回 "0.2.0"，
#: 所以这里先跟它保持一致，正式发版时只改这一处。
VERSION = "0.2.0"

#: 全部默认值。**新增配置项必须加在这里**，load() 会用它补齐老配置文件。
#: 顺序按设置页的分区排（常规 → 界面 → 截屏 → 贴图 → 输出 → 控制 → 标注 → 翻译），
#: 方便和界面逐项对照。
DEFAULTS: dict = {
    # === 常规 ===
    "language": "zh-CN",                              # zh-CN | en
    "autostart": False,
    "start_minimized": False,
    "as_admin": False,
    "keep_responsive": True,
    "enhanced_tray_menu": True,
    "log_level": "normal",                            # normal | verbose | debug

    # === 界面 ===
    "theme": "light",                                 # dark | light
    "ui_font_px": 12,                                 # 10-20
    "toolbar_icon_size": 22,                          # 16-32
    "show_anchors": True,
    "anchor_size": 6,                                 # 4-12
    "magnifier_default": True,
    "magnifier_zoom": 4,                              # 2-10

    # === 截屏 ===
    "hotkey_snip": "F1",                              # 截图热键
    "snip_delay_s": 0,                                # 0-10
    "capture_cursor": False,
    "show_coordinate": False,
    "auto_crosslines": True,
    "magnifier_size": 120,                            # 80-240
    "default_shape": "rect",                          # rect | ellipse

    # === 贴图 ===
    "hotkey_pin": "F3",                               # 贴图热键
    "paster_shadow": True,
    "pin_over_desktops": False,
    "double_click_quit": True,
    "zoom_at_cursor": True,
    "paster_opacity": 100,                            # 20-100

    # === 输出 ===
    # 默认留空：未配置时自动退回用户「图片\PinFrame」目录。
    "save_dir": "",
    "filename_pattern": "截图_%Y-%m-%d_%H-%M-%S.png",
    "image_format": "png",                            # png | jpg
    "jpeg_quality": 92,                               # 1-100
    "copy_format": "png",                             # png | jpg
    "remember_last_ext": True,

    # === 控制（热键开关）===
    "hotkey_snip_global": True,
    "hotkey_pin_global": True,
    "hotkey_esc_cancel": True,
    "hotkey_enter_copy": True,

    # === 标注 ===
    "default_color": "#FF3B30",
    "default_width": 2,                               # 1-5
    "default_font_px": 13,                            # 9-24
    "pen_sizes": 4,                                   # 2-6

    # === 翻译 ===
    "translate_target": "zh-Hans",                    # zh-Hans | zh-Hant | en | ja
    # 翻译方向开关（托盘「翻译方向」子菜单）：zh2en / en2zh 强制目标语言，
    # auto 时以上面的 translate_target 为准。默认 auto —— 老行为完全不变，
    # 老配置文件里没有这个键，load() 会自动补上。
    "translate_direction": "auto",                    # auto | zh2en | en2zh
    "translate_mode": "window",                       # window | overlay | below
    "translate_show_source": True,
    "api_base": "",                                   # 空 = 用 Screen Translator 的配置
    "api_model": "",
    "api_timeout_s": 30.0,                            # 5.0-120.0
}

#: 枚举型字段的合法值。``_merge()`` 发现值不在这张表里就退回默认值。
#: 设置页做下拉框时直接用这里的顺序，别自己另抄一份（抄了迟早和这里对不上）。
#:
#: 注意 ``language`` 多一个 ``"en-US"``：老配置文件和旧测试里用的是这个写法，
#: 它在功能上等同 ``"en"``。多留一个别名比把用户的设置忽然打回中文要好。
VALID_VALUES: dict = {
    "language": ("zh-CN", "en", "en-US"),
    "log_level": ("normal", "verbose", "debug"),
    "theme": ("dark", "light"),
    "default_shape": ("rect", "ellipse"),
    "image_format": ("png", "jpg"),
    "copy_format": ("png", "jpg"),
    "translate_target": ("zh-Hans", "zh-Hant", "en", "ja"),
    # 翻译方向（和 DEFAULTS 里的同名项配套；不在表里就退回 "auto"）
    "translate_direction": ("auto", "zh2en", "en2zh"),
    "translate_mode": ("window", "overlay", "below"),
}

#: 数值型字段的闭区间 ``(最小, 最大)``。``_merge()`` 把越界值 clamp 到边界，
#: 不让它退回默认值（用户是有意调的，夹边界更符合预期）。设置页的滑块范围也用这张表。
RANGES: dict = {
    "ui_font_px": (10, 20),
    "toolbar_icon_size": (16, 32),
    "anchor_size": (4, 12),
    "magnifier_zoom": (2, 10),
    "snip_delay_s": (0, 10),
    "magnifier_size": (80, 240),
    "paster_opacity": (20, 100),
    "jpeg_quality": (1, 100),
    "default_width": (1, 5),
    "default_font_px": (9, 24),
    "pen_sizes": (2, 6),
    "api_timeout_s": (5.0, 120.0),
}


# --------------------------------------------------------------------- paths
def config_dir() -> str:
    """配置目录：``%APPDATA%\\PinFrame``（取不到 APPDATA 就退回用户目录）。"""
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, APP_DIR_NAME)


def _copy_missing_tree(src_dir: str, dst_dir: str) -> None:
    """将 ``src_dir`` 下目标不存在的文件复制到 ``dst_dir``，绝不覆盖已有文件，不删源目录。"""
    for root, _dirs, files in os.walk(src_dir):
        rel = os.path.relpath(root, src_dir)
        target_root = dst_dir if rel == "." else os.path.join(dst_dir, rel)
        os.makedirs(target_root, exist_ok=True)
        for name in files:
            src_file = os.path.join(root, name)
            dst_file = os.path.join(target_root, name)
            if not os.path.exists(dst_file):
                shutil.copy2(src_file, dst_file)


def migrate_legacy_appdata() -> None:
    """一次性安全迁移旧版 ``SnipasteClone`` 数据到 ``PinFrame``（不覆盖、不删旧目录）。"""
    try:
        roaming_base = os.environ.get("APPDATA") or os.path.expanduser("~")
        legacy_roaming = os.path.join(roaming_base, LEGACY_APP_DIR_NAME)
        new_roaming = config_dir()

        legacy_cfg = os.path.join(legacy_roaming, CONFIG_NAME)
        new_cfg = os.path.join(new_roaming, CONFIG_NAME)
        if not os.path.exists(new_cfg) and os.path.isfile(legacy_cfg):
            os.makedirs(new_roaming, exist_ok=True)
            shutil.copy2(legacy_cfg, new_cfg)
            log.info("已迁移旧配置：%s -> %s", legacy_cfg, new_cfg)

        legacy_pins = os.path.join(legacy_roaming, "pins")
        new_pins = os.path.join(new_roaming, "pins")
        if os.path.isdir(legacy_pins) and not os.path.exists(new_pins):
            _copy_missing_tree(legacy_pins, new_pins)
            log.info("已迁移旧贴图目录：%s -> %s", legacy_pins, new_pins)

        local_base = os.environ.get("LOCALAPPDATA") or roaming_base
        legacy_ico = os.path.join(local_base, LEGACY_APP_DIR_NAME, "icon-e.ico")
        new_ico_dir = os.path.join(local_base, APP_DIR_NAME)
        new_ico = os.path.join(new_ico_dir, "icon-e.ico")
        if not os.path.exists(new_ico) and os.path.isfile(legacy_ico):
            os.makedirs(new_ico_dir, exist_ok=True)
            shutil.copy2(legacy_ico, new_ico)
            log.info("已迁移托盘/快捷方式图标：%s -> %s", legacy_ico, new_ico)
    except OSError:
        log.warning("迁移旧版 SnipasteClone 数据失败（忽略，不影响启动）", exc_info=True)


def config_path() -> str:
    """配置文件完整路径。"""
    return os.path.join(config_dir(), CONFIG_NAME)


def _backup_path() -> str:
    return config_path() + ".bak"


# ------------------------------------------------------------------- helpers
def _defaults_copy() -> dict:
    """默认值副本（浅拷贝够用：值都是不可变类型）。"""
    return dict(DEFAULTS)


def _type_ok(value, default) -> bool:
    """值类型是否与默认值同族。

    bool 要单独判断，因为 ``isinstance(True, int)`` 在 Python 里是 True，
    否则 ``"autostart": 1`` 这种手改坏的值会被当成合法布尔。
    """
    if isinstance(default, bool):
        return isinstance(value, bool)
    if isinstance(default, float):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if isinstance(default, int):
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, type(default))


def _clamp(key: str, value, bounds) -> object:
    """把数值夹进 ``bounds`` 闭区间；越界时记一条 warning 方便排查手改坏的配置。"""
    lo, hi = bounds
    if value < lo:
        log.warning("配置项 %s=%r 小于下限 %r，已夹到下限", key, value, lo)
        return lo
    if value > hi:
        log.warning("配置项 %s=%r 超过上限 %r，已夹到上限", key, value, hi)
        return hi
    return value


def _sanitize(key: str, value):
    """按需对单个值做枚举/区间校验；返回值已经可以写进 merged。

    调用前必须保证 ``key`` 在 ``DEFAULTS`` 里、且 ``value`` 类型已经过 ``_type_ok``。
    """
    allowed = VALID_VALUES.get(key)
    if allowed is not None and value not in allowed:
        log.warning("配置项 %s 的值 %r 不在允许范围 %r 内，改用默认值 %r",
                    key, value, allowed, DEFAULTS[key])
        return DEFAULTS[key]
    bounds = RANGES.get(key)
    if bounds is not None:
        return _clamp(key, value, bounds)
    return value


def _merge(values: dict) -> dict:
    """默认值 + 文件里的值，顺便把类型不对 / 枚举非法 / 数值越界的项修好。

    * 类型不对 → 退回默认值；
    * 枚举不在 ``VALID_VALUES`` 里 → 退回默认值；
    * 数值超出 ``RANGES`` → clamp 到边界。

    文件里多出来的未知键**保留**：可能是别的新模块先写了，丢掉会造成静默数据丢失。
    """
    merged = _defaults_copy()
    for key, value in values.items():
        if key in DEFAULTS:
            if not _type_ok(value, DEFAULTS[key]):
                log.warning("配置项 %s 的类型不对（%r），改用默认值 %r",
                            key, value, DEFAULTS[key])
                continue
            value = _sanitize(key, value)
        merged[key] = value
    # float 键收一次 int，避免后面 format 出 "30" 而不是 "30.0"
    for key, default in DEFAULTS.items():
        if isinstance(default, float) and isinstance(merged.get(key), int) \
                and not isinstance(merged.get(key), bool):
            merged[key] = float(merged[key])
    return merged


# ---------------------------------------------------------------- public API
def save(values: dict) -> None:
    """全量写配置（原子写：先 .tmp 再 os.replace）。

    **不做校验**：``save()`` 是"照单落盘"，校验统一放在读盘的 ``_merge()`` 里。
    这样写坏的值不会当场报错炸掉调用方，下次 ``load()`` 会自动修回来。
    """
    migrate_legacy_appdata()
    path = config_path()
    tmp = path + ".tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(dict(values or {}), fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except OSError:
        # 磁盘满 / 目录只读时不能让整个程序挂掉，但要留痕
        log.warning("保存配置失败：%s", path, exc_info=True)
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def load() -> dict:
    """读配置；文件缺失/损坏时返回默认值副本。

    * 首次运行（文件不存在）：写一份默认配置再返回；
    * JSON 解析失败 / 根节点不是对象：原文件备份成 ``config.json.bak``，回默认值；
    * 缺新键：按 DEFAULTS 补齐（只在内存里补，下次 save 时才会落到文件）；
    * 值非法：枚举退回默认值、数值 clamp 到 ``RANGES`` 区间。
    """
    migrate_legacy_appdata()
    path = config_path()
    if not os.path.exists(path):
        values = _defaults_copy()
        save(values)                      # 首次运行自动落盘
        return values
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        log.warning("配置文件损坏，备份后回默认值：%s", path, exc_info=True)
        _backup_corrupt(path)
        values = _defaults_copy()
        save(values)
        return values
    if not isinstance(raw, dict):
        log.warning("配置文件根节点不是对象（%r），备份后回默认值", type(raw).__name__)
        _backup_corrupt(path)
        values = _defaults_copy()
        save(values)
        return values
    return _merge(raw)


def _backup_corrupt(path: str) -> None:
    """坏文件改名成 .bak（覆盖上一次的备份）。"""
    bak = _backup_path()
    try:
        os.replace(path, bak)
        log.warning("损坏的配置已备份到 %s", bak)
    except OSError:
        log.warning("备份损坏配置失败：%s", bak, exc_info=True)


def get(key: str, default=None):
    """读单个值；键不存在（也不在 DEFAULTS 里）时返回 ``default``。"""
    values = load()
    if key in values:
        return values[key]
    return DEFAULTS.get(key, default)


def set(key, value) -> None:
    """写单个值并立刻落盘（读-改-写，全量覆盖）。

    注意：写完不会当场校验；非法值在下次 ``load()`` 时被修好
    （枚举回默认、数值夹边界），所以 ``set()`` 之后 ``get()`` 可能看到修正后的值。
    """
    values = load()
    values[key] = value
    save(values)


def reset() -> dict:
    """恢复默认：把默认值写回文件，并返回默认值副本。"""
    values = _defaults_copy()
    save(values)
    return values


# ------------------------------------------------------------- 派生查询
def translation_target() -> str:
    """按 ``translate_direction`` 解析翻译目标语言（overlay / main 共用）。

    **这是全项目唯一一处方向解析逻辑**，调用方不要再自己拼：

    * ``zh2en`` → 强制 ``"en"``（中译英）；
    * ``en2zh`` → 强制 ``"zh-Hans"``（英译中）；
    * ``auto``（以及任何读不出来的值）→ 沿用设置页的 ``translate_target``。

    返回的字符串一定是 :data:`VALID_VALUES` 里登记过的目标语言之一，
    所以下层 ``TranslateService`` 拿到的一定是合法值。
    """
    direction = str(get("translate_direction", "auto") or "auto")
    if direction == "zh2en":
        return "en"
    if direction == "en2zh":
        return "zh-Hans"
    return str(get("translate_target", "zh-Hans") or "zh-Hans")


if __name__ == "__main__":  # 自测：python config.py
    print("config:", config_path())
    print("fields:", len(DEFAULTS))
    for k, v in load().items():
        print("  %-22s %r" % (k, v))
