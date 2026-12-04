"""选区翻译：把截图交给 Screen Translator 的 OCR + 翻译链路。

设计要点
--------
* **延迟导入**：``screen_translator`` 随程序分发在 ``vendor/screen_translator``，只有在
  第一次翻译时才把它加进 ``sys.path``，这样没装 OCR/翻译依赖时本程序照常启动。
* **后台线程**：OCR 冷启动约 5 秒，翻译还要联网，绝不能卡住 UI 线程。
* **直接调用**：调用它现成的 ``create_engine`` / ``create_backend``，不复制逻辑；
  这份副本是静态的，上游更新要手动重新同步 ``vendor/screen_translator``。
* **失败降级**：任何异常都通过 ``failed`` 信号回报，不影响截图本身。
"""

from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, Signal
from PySide6.QtGui import QImage

import config

log = logging.getLogger(__name__)

#: 本文件所在目录；PyInstaller 打包后它就是解包目录（``sys._MEIPASS``）。
_HERE = Path(__file__).resolve().parent

_loaded: tuple | None = None
_load_lock = threading.Lock()


def _st_roots() -> list[str]:
    """按优先级返回候选的 sys.path 根目录（每个目录下都要有 ``screen_translator`` 包）。

    1. **随程序分发的** ``<本文件目录>/vendor``——免安装目录版、换机器都能用；
    2. 打包解包目录 ``sys._MEIPASS/vendor``（onedir 下与 1 相同，onefile 才有区别）。
    """
    bases: list[Path] = [_HERE]
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        bases.append(Path(meipass))

    roots: list[str] = []
    for base in bases:
        marker = Path(base) / "vendor" / "screen_translator" / "__init__.py"
        if not marker.is_file():
            marker = Path(base) / "screen_translator" / "__init__.py"
        try:
            if marker.is_file():
                root = str(marker.parent.parent)
                if root not in roots:
                    roots.append(root)
        except OSError:  # 只读/权限问题：跳过这个候选
            continue
    return roots


def _st():
    """把 Screen Translator 载入并返回它要用的几个入口。"""
    global _loaded
    if _loaded is not None:
        return _loaded
    with _load_lock:
        if _loaded is not None:
            return _loaded
        roots = _st_roots()
        if not roots:
            marker = _HERE / "vendor" / "screen_translator" / "__init__.py"
            raise RuntimeError(
                f"找不到 screen_translator：{marker} 不存在，"
                "请确认随包分发的 vendor 目录完整"
            )
        for root in roots:
            if root not in sys.path:
                sys.path.insert(0, root)
        from screen_translator.models import OcrConfig, Rect, TranslatorConfig
        from screen_translator.ocr_engine import create_engine
        from screen_translator.translator import create_backend

        _loaded = (OcrConfig, Rect, TranslatorConfig, create_engine, create_backend)
        return _loaded


def qimage_to_pil(image: QImage):
    """QImage -> PIL.Image（RGB）。"""
    from PIL import Image
    import numpy as np

    img = image.convertToFormat(QImage.Format.Format_RGB888)
    w, h = img.width(), img.height()
    stride = img.bytesPerLine()
    ptr = img.constBits()
    buf = np.frombuffer(ptr, dtype=np.uint8)
    if buf.size < stride * h:
        # 某些平台 constBits 只给有效宽度，兜一次
        buf = np.frombuffer(bytes(buf), dtype=np.uint8)
    arr = buf[: stride * h].reshape(h, stride)[:, : w * 3].reshape(h, w, 3)
    return Image.fromarray(arr.copy())


def user_translator_config():
    """优先复用 Screen Translator 里已经配好的翻译服务。

    用户如果配过大模型 API（本地代理 / 云端），这里直接拿来用——批量一次请求
    翻完所有段落，比零密钥免费接口快一个数量级。读不到配置就退回默认自动链。
    """
    import json
    import os

    _st()  # 保证 screen_translator 可导入
    from screen_translator.config import unprotect_secret
    from screen_translator.models import TranslatorConfig

    path = os.path.join(os.environ.get("APPDATA", ""), "ScreenTranslator", "config.json")
    try:
        raw = json.load(open(path, encoding="utf-8"))
        t = raw.get("translator") or {}
        token = t.get("api_key_protected") or ""
        key = unprotect_secret(token) if token else ""
        return TranslatorConfig(
            provider=t.get("provider") or "openai_compatible",
            base_url=t.get("base_url") or "",
            model=t.get("model") or "",
            api_key=key,
            batch=bool(t.get("batch", True)),
            timeout_s=float(t.get("timeout_s", 30.0)),
        )
    except Exception:  # noqa: BLE001 - 配置坏了也要能出译文
        log.warning("读不到 Screen Translator 的翻译配置，退回零密钥自动链", exc_info=True)
        return TranslatorConfig()


class TranslateService(QObject):
    """OCR + 翻译服务，结果用信号送回 UI 线程。"""

    #: 参数为 ``[(QRectF 全局矩形, 译文), ...]``
    done = Signal(list)
    #: 参数为中文错误说明
    failed = Signal(str)
    #: 进度提示（可选，给状态条用）
    status = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ocr = None
        self._backend = None
        self._cfg = None
        self._lock = threading.Lock()
        self._busy = False

    # ------------------------------------------------------------------ #
    @property
    def busy(self) -> bool:
        return self._busy

    def available(self) -> tuple[bool, str]:
        """检查依赖是否就绪（不加载模型）。"""
        try:
            _st()
        except Exception as exc:  # noqa: BLE001
            return False, f"找不到 Screen Translator：{exc}"
        return True, ""

    # ------------------------------------------------------------------ #
    def _ensure_backends(self):
        OcrConfig, _Rect, TranslatorConfig, create_engine, create_backend = _st()
        with self._lock:
            if self._ocr is None:
                self.status.emit("正在加载 OCR 模型…")
                self._ocr = create_engine(OcrConfig())
            if self._backend is None:
                cfg = user_translator_config()
                self._cfg = cfg
                self._backend = create_backend(cfg)
                log.info("翻译后端：%s（model=%s）", getattr(self._backend, "name", "?"), cfg.model or "-")
        return self._ocr, self._backend

    def warm_up(self) -> None:
        """提前把模型读进内存（可选，启动时调一次可省第一次的 5 秒）。"""

        def run():
            try:
                ocr, _ = self._ensure_backends()
                ocr.warm_up()
                log.info("OCR 预热完成")
            except Exception:  # noqa: BLE001
                log.exception("OCR 预热失败（不影响截图）")

        threading.Thread(target=run, name="ocr-warmup", daemon=True).start()

    # ------------------------------------------------------------------ #
    def translate(
        self,
        image: QImage,
        origin: tuple[int, int, int, int],
        target: str | None = None,
        source: str = "auto",
    ) -> bool:
        """异步翻译。``origin`` 是选区在虚拟桌面上的 ``(left, top, w, h)``（物理像素）。

        ``target`` 不传（None/空串）时用设置里的 ``translate_target``，
        这样"翻译"按钮和托盘菜单都跟着设置页走，不用每处硬编码语言。
        """
        if self._busy:
            return False
        self._busy = True

        def run():
            try:
                self._run(image, origin, source, target)
            except Exception as exc:  # noqa: BLE001
                log.exception("翻译失败")
                self.failed.emit(str(exc) or exc.__class__.__name__)
            finally:
                self._busy = False

        threading.Thread(target=run, name="translate", daemon=True).start()
        return True

    def _run(self, image, origin, source, target) -> None:
        # 调用方没显式指定目标语言时，跟设置页里的 translate_target 走
        target = str(target or config.get("translate_target", "zh-Hans") or "zh-Hans")
        OcrConfig, Rect, TranslatorConfig, create_engine, create_backend = _st()
        ocr, backend = self._ensure_backends()

        self.status.emit("识别文字…")
        pil = qimage_to_pil(image)
        rect = Rect.from_tuple(origin)
        blocks = [b for b in ocr.recognize(pil, rect) if b.text.strip()]
        if not blocks:
            self.status.emit("没有识别到文字")
            self.done.emit([])
            return

        texts = [b.text for b in blocks]
        self.status.emit(f"翻译 {len(texts)} 段…")
        outs = self._translate_texts(backend, texts, source, target)

        result = []
        for block, dst in zip(blocks, outs):
            box = block.box
            r = QRectF(float(box.left), float(box.top), float(box.width), float(box.height))
            result.append((r, block.text.strip(), str(dst or "").strip()))

        kept = [item for item in result if item[2]]
        self.status.emit(f"完成：{len(kept)} 段")
        self.done.emit(kept)

    # ------------------------------------------------------------------ #
    def _translate_texts(
        self,
        backend,
        texts: list[str],
        source: str,
        target: str,
        chunk_size: int = 16,
        workers: int = 3,
    ) -> list[str]:
        """分批 + 并发翻译。

        一次性把几十段丢给模型时编号容易错位，所以切成每批 16 段；
        批与批之间并发（本地代理能吃 3 路），总的等待 ≈ 最慢那一批。
        某批失败退回 ``en`` 再试，仍失败就保留原文，不拖累整张图。
        """
        from concurrent.futures import ThreadPoolExecutor

        total = len(texts)
        chunks = [texts[i:i + chunk_size] for i in range(0, total, chunk_size)]
        self.status.emit(f"翻译 {total} 段（{len(chunks)} 批并发）…")

        def work(chunk: list[str]) -> list[str]:
            got = self._try_batch(backend, chunk, source, target)
            if got is None:
                got = self._try_batch(backend, chunk, "en", target)
            if got is None:
                log.warning("一批 %d 段翻译失败，保留原文", len(chunk))
                got = list(chunk)
            return got

        out: list[str] = []
        if len(chunks) <= 1:
            out = work(chunks[0]) if chunks else []
        else:
            with ThreadPoolExecutor(max_workers=min(workers, len(chunks))) as pool:
                for got in pool.map(work, chunks):
                    out.extend(got)
        return out

    def _try_batch(self, backend, chunk: list[str], source: str, target: str) -> list[str] | None:
        # 先试自己发的 JSON 批量请求：模型的编号列表格式不稳，JSON 数组可靠得多
        api = self._api_translate(chunk, target)
        if api is not None:
            return api
        try:
            got = backend.translate_batch(chunk, source, target)
        except Exception as exc:  # noqa: BLE001
            log.warning("批次翻译失败（%s→%s）：%s", source, target, exc)
            return None
        if not isinstance(got, list) or len(got) != len(chunk):
            log.warning("批次返回数量不符：期望 %d，得到 %r", len(chunk), type(got))
            return None
        return [str(x or "") for x in got]

    def _api_translate(self, texts: list[str], target: str) -> list[str] | None:
        """直接对 OpenAI 兼容接口发一次"JSON 数组进、JSON 数组出"的请求。

        比让模型按 ``1. 2. 3.`` 编号输出稳，数量对不上就直接放弃（上层会回退）。
        """
        import json

        cfg = self._cfg
        if cfg is None or not str(getattr(cfg, "base_url", "") or "").strip():
            return None
        base = str(cfg.base_url).rstrip("/")
        url = base + "/chat/completions"
        payload = {
            "model": cfg.model,
            "temperature": 0.1,
            "stream": False,
            "messages": [
                {"role": "system", "content": "你是翻译引擎。只输出 JSON 数组，不要解释、不要代码块标记。"},
                {"role": "user", "content":
                    "把下面 JSON 数组里的每段文本翻译成简体中文。"
                    "输出必须是长度相同的 JSON 字符串数组，顺序一一对应，不要合并或拆分条目：\n"
                    + json.dumps(texts, ensure_ascii=False)},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if getattr(cfg, "api_key", ""):
            headers["Authorization"] = "Bearer " + cfg.api_key
        try:
            import requests

            resp = requests.post(url, json=payload, headers=headers,
                                 timeout=float(getattr(cfg, "timeout_s", 30.0) or 30.0))
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
        except Exception as exc:  # noqa: BLE001
            log.info("JSON 批量请求不可用（%s），改用内置后端", exc)
            return None
        arr = _extract_json_array(content)
        if not isinstance(arr, list) or len(arr) != len(texts):
            log.info("JSON 批量返回数量不符（期望 %d，得到 %r），改用内置后端",
                     len(texts), len(arr) if isinstance(arr, list) else type(arr).__name__)
            return None
        return [str(x or "").strip() for x in arr]


def _extract_json_array(text: str):
    """从模型回复里抠出第一个 JSON 数组。"""
    import json
    import re

    if not text:
        return None
    text = text.strip()
    # 去掉 ```json ... ``` 包裹
    fence = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    start = text.find("[")
    if start < 0:
        return None
    depth = 0
    for i in range(start, len(text)):
        ch = text[i]
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start:i + 1])
                except Exception:  # noqa: BLE001
                    return None
    return None


def logger_fallback(chunk: list[str], start: int) -> None:
    log.warning("第 %d 段起共 %d 段翻译失败，保留原文", start + 1, len(chunk))
