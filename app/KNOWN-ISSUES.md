# 已知问题（KNOWN ISSUES）

本文件记录**已知但未修**的问题。修掉一条就删一条。新问题随手追加，不要只留在对话记录里。

核对时间：2026-11-17。下列结论来自当天真实排查，不是推测的地方都写了依据；推测的地方标了「推测」。

---

## 1. 裁剪掉的 Qt 模块会影响未来功能

**现象**：目前运行正常。但打包目录里已经没有 `Qt6PrintSupport.dll`、`Qt6Sql.dll`、`Qt6Xml.dll`、`Qt6Test.dll`。

**原因**：`app\tools\trim-list.txt` 把它们列为待删除项（第 1816、1862、1863、1865 行，另 2184、2185 行还有顶层的 `Qt6Sql.dll`、`Qt6Test.dll`），`app\trim_bundle.ps1` 按清单裁剪。

**影响**：当前代码不打印、不用数据库、不解析 XML，所以现在没有任何表现。将来一旦做了下面任一件事，就会在**运行时**炸（不是打包时）：
- 加打印 / 导出 PDF → 缺 `Qt6PrintSupport`，表现为 `ImportError: cannot import name 'QtPrintSupport'`；
- 加历史记录数据库 → 缺 `Qt6Sql`，`QSqlDatabase` 驱动全部不可用，表现为「驱动未加载」或功能静默失效；
- 用依赖 XML 的库（QDomDocument、部分第三方库）→ 缺 `Qt6Xml`，同样是 `ImportError`；
- 跑 Qt 单元测试 → 缺 `Qt6Test`。

这类失败最难查，因为报错点在深层 import，看不出是裁剪造成的。

**怎么办**：从 `app\tools\trim-list.txt` 里删掉对应行后重新打包；或临时从 `app\dist.untrimmed-20261117`（未裁剪的完整包）里把对应 DLL 拷进 `app\dist\SnipasteClone` 验证。

---

## 2. `pin_store` 的 `PermissionError`（未验证是否为真实缺陷）

**现象**：冒烟测试中出现过
`PermissionError: ...\AppData\Roaming\SnipasteClone\pins\index.json.tmp`
栈在 `pin_store.save_pins`。

**原因**：推测——冒烟脚本连续启动/停止两个实例，前一个进程还没退干净，后一个已经开始写同一份索引，临时文件被前者占着。真实使用有单实例保护（`app\main.py:1332` 的 `acquire_single_instance`，`main.py:1425` 调用），正常路径下不该出现。

**影响**：目前没有观察到实际数据损坏。风险是「贴图重启后丢失」——如果 `index.json` 写入被中断，索引可能落后于磁盘上的贴图文件。

**怎么办**：如果以后出现「贴图重启后丢失」，从这里开始查：先看 `pins\index.json` 与 `pins\` 目录下的实际文件是否对得上，再看是否有并发实例。真要修，方向是写临时文件后 `os.replace` 原子替换 + 失败重试，而不是直接覆盖。

---

## 3. 翻译链路在打包版中未做过端到端自动化验证

**现象**：`app\smoke_test.ps1` 只验证「能启动 / 主窗口渲染出来 / 退出后无残留进程」。

**原因**：OCR + 翻译需要联网、且首次加载模型约 5 秒，不适合放进冒烟脚本。

**影响**：人工验证过 F1 截图与 Ctrl+G 翻译可用，但没有回归测试。也就是说，改过 `translate.py` / `translate_window.py` / vendor 的 `screen_translator` 之后，翻译是否还能用只能靠手点一遍。发布前若跳过人工验证，坏掉不会被发现。

**怎么办**：改动翻译相关代码后，手工跑一遍 F1 → Ctrl+G，确认出译文。长期方案是补一条需要联网的独立测试（不放进冒烟脚本），标记为手动/夜间任务。

---

## 4. UI 尺寸常量部分为估算值

**现象**：工具条高度、按钮间距、画笔分级宽度等像素值与原 Snipaste 不完全一致，肉眼看接近但不保证逐像素相同。

**原因**：这些数值取自原 Snipaste 运行时样式表和虚函数，读不到；`app\ui_theme.py` 与 `app\annotations.py` 顶部的常量是按截图比对估出来的。

**影响**：不影响功能，只影响观感与像素级复刻度。改这些常量会同时影响所有已截图/已贴图的排版观感，属于牵一发动全身。

**怎么办**：见 `app\README.md` 第 99 行起的「已知取舍」一节。要精修就以原版截图逐像素比对，别凭手感调。

---

## 5. `app\smoke_test.ps1` 的默认路径是过期值

**现象**：直接运行脚本会报 `exe not found`。

**原因**：脚本第 6、7 行的默认值还是旧目录
`-Dist "D:\Projects\snipaste-clone\app\dist\SnipasteClone"`、`-ShotDir "D:\Projects\snipaste-clone\app\tmp"`，
缺了一层 `app`。项目已迁到 `<PROJECT_ROOT>`。

**影响**：谁直接跑谁踩坑，且报错信息只说过滤器找不到 exe，容易误判成「打包失败」。

**怎么办**：必须显式传参：

```
powershell -NoProfile -ExecutionPolicy Bypass -File app\smoke_test.ps1 -Dist "<PROJECT_ROOT>\app\dist\SnipasteClone" -ShotDir "<PROJECT_ROOT>\app\tmp"
```

本次**没有**改默认值（避免改掉别人依赖的旧约定），只在此记录。要改就改第 6、7 行。

---

## 6. 工作区带 Low 完整性标签，导致日志/配置/图标全部异常

**现象**：从 `<PROJECT_ROOT>` 启动的 exe，`%APPDATA%\SnipasteClone\logs\app.log` 不写（`PermissionError: [Errno 13]`）、`config.json` 与 `pins\index.json` 存不下、桌面快捷方式图标显示为白纸。

**根因**：该目录带 `Mandatory Label\Low Mandatory Level:(OI)(CI)(NW)`，所有子文件继承 Low 标签。Windows 规则：进程 IL = min(父令牌 IL, 映像文件标签 IL)，所以从该树启动的 exe 一律是 Low（4096）。Low 进程受强制完整性控制（no-write-up），写不了 Medium 标签的 `%APPDATA%`；shell 也读不到该树下的 `.ico` 资源。

**验证方法**：用 `GetTokenInformation(TokenIntegrityLevel)` 读进程 IL（需解 SID 取最后一个 subauthority，直接读 int 会失败），4096=Low、8192=Medium。或 `icacls <exe>` 看 Mandatory Label 行。

**修法**：`icacls "<dist>\SnipasteClone\SnipasteClone.exe" /setintegritylevel Medium`。已封装为 `app\fix-integrity.bat`，并接入 `build-trim` 流程。

**必须记住**：每次重新打包都会生成新 exe、重新继承 Low 标签，**不跑 fix-integrity 就会原样复发**。

**已排除的错误归因**：与 ICO 编码无关（PNG 帧改 BMP 帧无效）、与图标设计无关、与安全软件无关、与 `WMI` 启动方式无关（explorer 启动同样是 Low）、与图标缓存无关（清缓存/重启 explorer 无效）。
