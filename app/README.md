# 截图贴图（Snipaste 核心工作流复刻）

用 Python + PySide6 写的 Windows 截图工具，复刻 Snipaste 的核心交互：
全局热键、冻结屏幕、矩形选区、标注、复制/保存、贴图。

## 运行

```bat
python main.py
```

PySide6 已经放在 `vendor/` 里（无需联网安装），`main.py` 会自动把它加入
导入路径。用 Python 3.10 以上即可。

想直接进入截图（跳过主面板）：

```bat
python main.py --snip
```

## 用法

| 操作 | 效果 |
|---|---|
| `F1`（被占用时自动换成 `Ctrl+Alt+F1` / `F8`，面板上会显示实际键） | 开始截图 |
| `F3`（同上） | 把剪贴板里的图片贴成置顶窗口 |
| 拖拽 | 框选区域；松手后出现标注工具条 |
| 拖动选区内部 / 拖 8 个手柄 | 移动 / 调整选区（选区小于 80 px 时显示手柄） |
| `Esc` | 取消截图 |
| `Enter` / 双击选区 / `Ctrl+C` | 复制到剪贴板 |
| `Ctrl+S` | 保存 PNG |
| `Ctrl+T` / 中键点选区 | 贴到屏幕上 |
| **`Ctrl+G`** | **翻译选区（OCR + 机器翻译，译文盖在原文上）** |
| `Ctrl+Z` / `Ctrl+Shift+Z` | 撤销 / 重做 |
| 滚轮、`1`、`2` | 调整画笔粗细 |
| `Tab` | 直线与箭头互切 |
| 右键 | 结束当前图形；没有工具时退出截图 |

工具条上依次是：矩形、椭圆、箭头、直线、铅笔、荧光笔、马赛克、文字、**翻译**，
然后是撤销/重做，以及退出、贴图、保存、复制、完成。选中工具后第二排出现
颜色、粗细和填充开关。

## 翻译

工具条上的「文→」按钮（或 `Ctrl+G`）会把当前选区交给 **Screen Translator** 的
OCR + 翻译链路：

1. 裁剪选区（含已画的标注）→ 本地 RapidOCR 识别文字块
2. 把文字块批量交给翻译后端（默认零密钥自动链，无需配置）
3. 译文按原文位置盖回去，深色底白字

译文**会跟着导出走**：`Ctrl+C` 复制、`Ctrl+S` 保存、`Ctrl+T` 贴图都带译文。
再点一次翻译会刷新（不会叠加）。

依赖：`screen_translator` 已经随程序分发在 `vendor/screen_translator/`（30 个 .py，与上游
逐文件 SHA256 一致），不需要外部项目目录；OCR/翻译还要 rapidocr-onnxruntime /
onnxruntime / numpy / Pillow / requests（本机已装）。
首次翻译要加载 OCR 模型，约 5 秒；之后每块约 0.2 秒 + 网络时间。**翻译要联网**。

### 用 API 翻（快 7 倍）

如果本机装过 Screen Translator 并配好大模型 API（`%APPDATA%\ScreenTranslator\config.json`
的 `translator` 段），本程序会**自动复用**，不需要再填一次 key：

* 走 OpenAI 兼容接口，**每批 16 段一次请求，3 批并发**
* 实测 49 段截图：**19.6 秒**（零密钥免费接口要 134 秒）
* 模型编号列表格式不稳，所以这里直接发「JSON 数组进、JSON 数组出」的请求，
  数量对不上就自动回退到内置后端，再不行保留原文

没配 API 时自动退回零密钥链（MyMemory），只是慢一些。

贴图窗口：拖动移动、滚轮缩放、双击关闭、右键菜单、`Esc` 关闭；靠近屏幕
边缘 20 px 时会自动吸附。

## 检查用

```bat
python main.py --screenshot shots\now.png
```

启动后绘制约 120 帧，把主窗口存成 PNG 再退出。

## 文件

| 文件 | 作用 |
|---|---|
| `main.py` | 入口、托盘、热键绑定、`--screenshot` |
| `home.py` | 启动面板 |
| `overlay.py` | 冻结屏幕的覆盖窗、选区、放大镜、键盘操作 |
| `annotations.py` | 八种标注的绘制 |
| `toolbar.py` | 标注工具条 |
| `pin.py` | 置顶贴图窗口 |
| `translate.py` | 调 Screen Translator 的 OCR + 翻译（后台线程） |
| `vendor/screen_translator/` | Screen Translator 的随包分发副本（30 个 .py，与上游逐文件一致）；由 `translate.py` 延迟导入，不需要外部项目目录 |
| `scene.py` | 多显示器冻结画面与导出渲染 |
| `ui_theme.py` | 颜色、尺寸、矢量图标 |
| `MECHANICS.md` / `mechanics.json` | 从原程序读到的规则、常量与出处 |

## 已知取舍

- 不做 OCR、条码、历史记录、多语言、编号标注、取色器工具、圆角截图。
- 跨显示器且缩放率不同时，导出按选区所在显示器的缩放率渲染，另一块屏幕
  的像素会被轻微缩放（几何位置正确）。
- 工具条的像素尺寸、画笔分级宽度等在原程序里位于运行时填充的样式表或
  虚函数中，本版本用估算值，集中写在 `ui_theme.py` 与 `annotations.py` 顶部。
