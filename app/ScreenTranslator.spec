# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：浮帧 PinFrame（PinFrame）免安装目录版（onedir）。

用法
----
    python -m PyInstaller ScreenTranslator.spec --noconfirm      (或直接跑 build.bat)

设计要点
--------
1. **onedir 而不是 onefile**：onefile 每次启动都要把 300MB+ 解到临时目录、OCR 的
   15MB onnx 模型也要重解压，冷启动几十秒；目录版点开即用。
2. **PySide6 从 ``vendor/`` 收集**：``pathex`` 把 ``vendor`` 放在最前，PyInstaller 的
   PySide6 hook（它在隔离子进程里用 PYTHONPATH=pathex 解析包路径）因此解析到
   ``vendor/PySide6`` = 6.12.0，和开发/测试用的版本一致，不会和系统 site-packages
   里的另一份 PySide6 混装（混装 = pyd 与 Qt DLL 版本错配，必崩）。
3. **OCR 模型必须带上**：``collect_data_files('rapidocr_onnxruntime')`` 收
   ``models/*.onnx``（约 15MB）+ ``config.yaml`` + 字典文件。缺了翻译链路直接废。
4. **screen_translator 打两份**：既作为代码模块进 PYZ（import 快、不怕被删），
   又整目录拷到 ``_internal/vendor/screen_translator``，让
   ``translate._st_roots()`` 在打包后仍能按文件路径找到它。
5. 只丢**纯开发期**的东西（doc / include / *.pyi 类型存根 / MSVC .lib / Qt 命令行
   工具 exe / scripts / __pycache__）。Qt 运行时组件、插件、OCR 模型一个不动。
"""

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files

HERE = Path(SPECPATH).resolve()          # noqa: F821 - SPECPATH 由 PyInstaller 注入
VENDOR = HERE / "vendor"
APP_NAME = "PinFrame"


# --------------------------------------------------------------------------- #
# 过滤：仅丢弃开发期文件（不影响运行时功能）
# --------------------------------------------------------------------------- #
_DROP_DIR_PARTS = (
    "/doc/",
    "/include/",
    "/typesystems/",
    "/scripts/",
    "/support/",
    "/__pycache__/",
)
_DROP_SUFFIXES = (".pyi", ".lib", ".exe", ".pdb", ".prl", ".a")


def _keep(dest: str) -> bool:
    """dest 是包内相对路径；返回 False 表示这是开发期文件，不必进产物。"""
    low = "/" + str(dest).replace("\\", "/").lower()
    if any(part in low for part in _DROP_DIR_PARTS):
        return False
    return not low.endswith(_DROP_SUFFIXES)


datas: list = []
binaries: list = []
hiddenimports: list = []


# --------------------------------------------------------------------------- #
# 1) PySide6：全量收集（vendor 里那份 6.12.0）
# --------------------------------------------------------------------------- #
_ps_datas, _ps_bins, _ps_hidden = collect_all("PySide6")
datas += [d for d in _ps_datas if _keep(d[1])]
binaries += [b for b in _ps_bins if _keep(b[1])]
hiddenimports += _ps_hidden

# 应用实际用到的 Qt 模块（显式声明，避免 hook 漏收）
hiddenimports += [
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "PySide6.QtNetwork",
    "PySide6.QtSvg",
]

# --------------------------------------------------------------------------- #
# 2) RapidOCR 的 onnx 模型 + 配置 + 字典（约 15MB，缺了 OCR 就废）
# --------------------------------------------------------------------------- #
datas += collect_data_files("rapidocr_onnxruntime", includes=["**/*"])
hiddenimports += [
    "rapidocr_onnxruntime",
    "rapidocr_onnxruntime.main",
    "rapidocr_onnxruntime.utils",
    "onnxruntime",
    "onnxruntime.capi",
    "onnxruntime.capi._pybind_state",
]

# --------------------------------------------------------------------------- #
# 3) screen_translator：源码整目录进 vendor/（translate._st_roots() 的落点）
# --------------------------------------------------------------------------- #
_st_dir = VENDOR / "screen_translator"
if not _st_dir.is_dir():
    raise SystemExit(f"[spec] 缺少 {_st_dir}，先执行 vendor 复制步骤")
datas += [
    (str(p), "vendor/screen_translator") for p in sorted(_st_dir.glob("*.py"))
]
hiddenimports += [
    "screen_translator",
    "screen_translator.config",
    "screen_translator.models",
    "screen_translator.ocr_engine",
    "screen_translator.paths",
    "screen_translator.text_layout",
    "screen_translator.translator",
]

# --------------------------------------------------------------------------- #
# 4) 运行期用到的杂项（config / 文档类资源）
# --------------------------------------------------------------------------- #
for _name in ("mechanics.json", "README.md", "MECHANICS.md"):
    _p = HERE / _name
    if _p.is_file():
        datas.append((str(_p), "."))

# --------------------------------------------------------------------------- #
# 5) 排除项
# --------------------------------------------------------------------------- #
excludes = [
    "_evidence",
    "tests",
    "shots",
    "tmp",
    "__pycache__",
    "tkinter",
    "PyQt5",
    "PyQt6",
    "PySide2",
    "pytest",
    "IPython",
    # --- onnxruntime.experimental 会顺着 import 把 torch 整条链拉进来 ---------
    # onnxruntime/__init__.py 里有 `try: from . import experimental`，
    # 而 experimental → tools/quantization/transformers 各自 `import torch`。
    # torch + matplotlib + pandas + tables + sqlalchemy 合起来会把产物撑到数 GB，
    # 而本程序只用 onnxruntime.InferenceSession（OCR 推理），这些一个都用不上。
    "torch",
    "torchvision",
    "torchaudio",
    "torch_onnx_export_helper",
    "matplotlib",
    "pandas",
    "tables",
    "sqlalchemy",
    "openpyxl",
    "jinja2",
    "sympy",
    "tensorboard",
    "triton",
    "onnxruntime.experimental",
    "onnxruntime.transformers",
    "onnxruntime.quantization",
    "onnxruntime.tools",
]


# --------------------------------------------------------------------------- #
# 构建
# --------------------------------------------------------------------------- #
a = Analysis(  # noqa: F821
    ["main.py"],
    pathex=[str(VENDOR), str(HERE)],   # vendor 在前 → PySide6 解析到 vendor 那份
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,          # GUI 程序：不要黑框
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=APP_NAME,
)
