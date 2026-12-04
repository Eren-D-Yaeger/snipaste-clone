# 核心机制（读自原始程序）

对象：`D:\app\Snipaste-2.7（64bit）\Snipaste.exe.orig`（7,008,768 字节，
SHA-256 `29aac14e…b19b33a`）。程序是 Qt 6 + MSVC 构建，符号已剥离。
Ghidra 在这台机器上无法打开该文件，所以函数体由 Craft Anything 自带的
反编译器读取；地址与字符串都是文件中的实际位置。

本文件只记录**行为依据**。代码是按这些规则自己写的，没有把反编译文本抄进 app/。

## 1. 热键与退出方式

| 项目 | 值 | 出处 |
|---|---|---|
| 截图热键 | `F1` | 内置帮助文本 `0x1404dbcf2` |
| 贴图热键 | `F3` | 同上 |
| 中止截图 | `Esc`、工具条的 `X`、非编辑状态下右键、切到别的程序 | 同上 |
| 复制 | `Ctrl+C`、`Enter`、在选区内双击 | 同上 |
| 保存 | `Ctrl+S`；快速保存 `Ctrl+Shift+S` | 同上 |
| 贴图 | `Ctrl+T`、在选区内按中键 | 同上 |
| 像素微调 | `WASD` 移动光标；方向键移动选区；`Ctrl`+方向键扩大；`Shift`+方向键缩小 | 同上 |
| 画笔粗细 | 鼠标滚轮、`1`、`2` | 同上；中文语言包 `lang/zh_cn.qm` 亦有同句 |
| 直线/箭头切换 | `Tab` | 同上 |
| 直线画法 | 拖拽 = 单条直线；点按 = 折线 | 同上 |
| 结束当前图形 | 右键 | 同上 |
| 放大镜 | 需要时自动出现；按住 `Alt` 强制显示 | 同上 |
| 取色 | 放大镜可见时按 `C`（复制 RGB/Hex）；`Shift` 切换颜色格式 | 同上 |

## 2. 截图流程（运行时日志）

`splog.txt` 记录的顺序是：`Snipper: preparing…` → `preparation done` →
`shown` → `ready [0.163 s]`；退出时 `hidden` → `quit` → `scene saved`。
也就是**先把屏幕抓成静止画面，再显示覆盖窗**（本实现同样先抓图、后显示）。
`Snipper: focus out` 后紧跟 `hidden`，与"切到别的程序即中止"一致。

## 3. 标注工具条（`sub_140197d00`，0x140197d00）

工具条对象名 `paintbar0`，外层 `outerFrame`，横向布局 `hboxLayout`。
按钮顺序（创建顺序，同一函数内）：

1. `pb_rectEllipse` 2. `pb_arrow` 3. `pb_pencil` 4. `pb_highlight`
5. `pb_mosaic` 6. `pb_text` 7. `pb_number` 8. `pb_magnify`
9. `pb_eraser` 10. `pb_none`
11. 分隔线 12. `pb_ocr`（专业版）
13. 分隔线 14. `pb_undo` 15. `pb_redo`
16. 分隔线 17. `pb_cancel` 18. `pb_share` 19. `pb_pin` 20. `pb_save`
21. `pb_copy` 22. `pb_done` 23. `pb_more`

第二排（`paintbar1`，`sub_140199790`）：填充模式（`pb_ellipseFill` /
`pb_ellipse`）、字体、字号、起点箭头、画笔样式、终点箭头；另有
`hs_effectLevel` 滑杆与 `lb_effectLevelLabel`（粗细等级），
`pb_effectPreview` 预览按钮。

`PaintBar` 构造函数（`sub_14019bb50`，0x14019bb50）为 **12 个画笔槽**
（每槽 0x98 字节）分配内存，并读取 `Interface/font` 作为文字标注字体；
本实现保留 7 个常用颜色，画笔槽数量不同。

提示文字（`sub_140199500`，0x140199500）：

| 按钮 | 提示 |
|---|---|
| undo | `Undo (Ctrl+Z)` |
| cancel | `Quit snipping (Esc)` |
| pin | `Pin to screen (Ctrl+T)` |
| save | `Save to file (Ctrl+S)` |
| copy | `Copy to clipboard (Ctrl+C)` |
| done | `Finish edit (Esc)` |

`paintbar1` 的提示（`sub_14019b7f0`，0x14019b7f0）：`Filled ellipse`、
`Fill with stroke`、`Font family`、`Font scale`、`Line start`、`Pen style`、
`Line end`。

本实现保留同样的顺序与分组，但只做需求里的 8 个工具
（矩形、椭圆、箭头、直线、铅笔、荧光笔、马赛克、文字），不做编号、取色器、
橡皮、OCR、分享。

## 4. 选区锚点（`sub_14031c3d0`，0x14031c3d0）

读取配置 `Snip/anchors_threshold`，比较选区宽度、高度：

```
if (right - left + 1) >= threshold -> 隐藏锚点
if (bottom - top + 1) >= threshold -> 隐藏锚点
```

配置说明（`0x1404da330`）写明默认值是 **80 × DPI 缩放率**，设为 0 表示永不隐藏。
本实现：宽或高 ≥ 80 × 选区所在屏幕的缩放率时隐藏 8 个手柄
（150% 缩放即 120 逻辑像素），见 `SnipSession.anchors_threshold()`。

`sub_14031b9d0`（0x14031b9d0）负责 `Snip/corner_radius`（截图圆角）的保存与生效，
说明截图本身支持圆角；本版本不实现圆角。

## 5. 贴图相关（配置说明 `0x1404da330`）

| 键 | 默认 | 含义 |
|---|---|---|
| `Paste/magnetic_attach_threshold` | `20 × DPI` | 贴图贴边吸附距离 |
| `Paste/disable_frame_resize` | false | 禁用贴图边缘缩放 |
| `Paste/max_hidden` | — | 关闭后仍可恢复的贴图数上限 |
| `Interface/magnifier_pixel_scale` | 读取于 `sub_1400ebe60` | 放大镜像素倍率 |
| `Interface/show_coordinate` | 读取于 `sub_1400ebe60` | 是否显示坐标 |
| `Interface/show_magnifier_grid_lines` | 读取于 `sub_1400ebe60` | 放大镜网格线 |

## 6. 标注对象类型（RTTI 字符串）

`RectEllipsePaintItem`、`PencilPaintItem`、`HightlightPaintItem`（原文拼写如此）、
`LinePaintItem`、`LinestripPaintItem`、`ArrowPaintItem`、`MosaicPaintItem`、
`TextPaintItem`、`NumberPaintItem`、`MagnifyPaintItem`、`EraserPaintItem`，
见 `.rdata` 0x1404b58xx 与 RTTI 0x14065bxxx。

## 7. 估算值（在代码里找过，但无法静态确定）

二分查找过相关函数后仍未取到精确常量，原因写在这里，避免把猜测当事实：

- **各粗细等级对应的像素宽度**：等级由 `effectLevelChanged(int)` 发出
  （`sub_1401a4290`，0x1401a4290），实际宽度在虚函数里换算，剥离后的调用是间接的。
  本实现用 2 / 3 / 4.5 / 7 / 10 逻辑像素（等级 1–5）。
- **马赛克块大小**：`MosaicPaintItem` 的绘制走 Qt 画笔路径，块大小由
  效果等级推导；本实现取 `max(6, 粗细 × 3.4)`。
- **荧光笔透明度/宽度**：取 alpha 88/255、宽度 = 粗细 × 3.2。
- **箭头头部**：长度 = 粗细 × 4.4，半宽 = 粗细 × 2.2。
- **放大镜倍率**：配置默认值由 `Interface/magnifier_pixel_scale` 决定，
  代码里没有硬编码常数；本实现取 7×。
- **工具条尺寸与配色**：Qt 样式表由 `%1…%11` 运行时填充（`sub_1401a8500`），
  字符串模板见 `ev_29c51faaf3aa0d13956a843828582b7148c86b55ba5345bf278b5acf9f0bf728`。
  从中可确定分隔线宽 1 px、高 14 px、外边距 2 px、按下位移 2 px；按钮边长、图标
  尺寸和圆角的具体数字在构造参数里，未能逐项取出。本实现用 30 px 按钮、17 px
  图标、6 px 圆角、分隔线 14 px + 2 px 边距、`rgba(38,38,41,244)` 底色、
  `rgba(0,0,0,118)` 遮罩。
- **贴图滚轮缩放步进**：未取到常数；本实现每格 1.1 倍，范围 0.1–8。

这些值都集中在 `ui_theme.py` / `annotations.py` 顶部，便于以后按实测调整。
