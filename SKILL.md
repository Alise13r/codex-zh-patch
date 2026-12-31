---
name: codex-zh-patch
description: 为 Windows 商店版 Codex（ChatGPT）桌面应用生成可回滚的中文界面副本：复制官方程序到可写目录，只翻转官方内置的 enable_i18n 开关 1 个字节并同步两级 SHA256 完整性校验。当用户要求“Codex 汉化 / ChatGPT 中文界面 / Codex 中文版 / 给 Codex 打中文补丁”时使用。
version: 1.0.0
display_name: Codex 中文界面补丁
display_name_en: Codex Chinese UI Patcher
visibility: "public"
---

# Codex 中文界面补丁（codex-zh-patch）

把 Windows 应用商店版 **Codex（安装包名 OpenAI.Codex，主程序 ChatGPT.exe）** 的官方内置简体中文翻译打开，生成一个**独立、可回滚、不改动原版**的中文副本。

## 适用前提

- Windows 10/11，已通过 Microsoft Store / 应用安装程序安装 Codex 桌面版。
- 已验证版本：**26.1218.14179.0**（`resources\webview.asar` 中 `enable_i18n",!1)` 恰好 1 处，且 `ChatGPT.exe` 内含对应 asar 完整性清单）。
- 其他版本：脚本按模式匹配定位，找不到唯一开关或清单条目时会**拒绝执行**，不会改坏文件。
- 需要：Python 3.9+；目标磁盘至少 3 GB 空闲（副本约 1.8 GB + 备份约 0.4 GB）。

## 工作流程

1. **确认已安装版本**（只读）：
   ```powershell
   Get-AppxPackage -Name OpenAI.Codex | Select-Object Name, Version, InstallLocation
   ```
2. **打补丁**（默认自动查找官方目录、复制副本到 `D:\CodexData\codex-zh`，若 D 盘不存在则放到 `%LOCALAPPDATA%\CodexZh`）：
   ```powershell
   python scripts\patch_codex_zh.py
   ```
   常用参数：`--dest <副本目录>`、`--source <官方app目录>`、`--dry-run`（只分析不写）、`--verify-only`（只校验）、`--restore`（用备份还原）、`--refresh-copy`（重新复制官方程序）。
3. **建桌面快捷方式**：
   ```powershell
   python scripts\make_shortcut.py --dest "D:\CodexData\codex-zh"
   ```
   生成的快捷方式目标为 `<副本>\app\ChatGPT.exe --lang=zh-CN`。
4. **验证**：
   - `python scripts\patch_codex_zh.py --dest "D:\CodexData\codex-zh" --verify-only` 应输出“补丁完整有效”。
   - 从桌面「Codex 中文版」启动，界面菜单与主界面应为简体中文，能正常对话。

## 原理（仅 3 处等长数据改动）

| # | 位置 | 改动 |
|---|---|---|
| 1 | 副本 `resources\webview.asar` 内目标 JS（26.1218.14179.0 为 `webview/assets/async/509236.1786ba97b3.js`，绝对偏移 134584531） | `enable_i18n",!1)` → `enable_i18n",!0)`，1 字节 |
| 2 | 同文件 asar 头 JSON 中该节点的 `integrity.hash` 与 `integrity.blocks`（4 MiB 分块，4 个哈希） | 重算 SHA256 后原位覆盖 |
| 3 | 副本 `ChatGPT.exe` 内嵌清单 `{"file":"resources\\webview.asar","alg":"SHA256","value":"..."}`（本版本偏移 5066108） | 替换为新 asar 头 SHA256 |

官方安装目录（WindowsApps）全程只读，不修改、不删除。

## 安全边界（必须遵守）

- **绝不**把 `config.toml`、API Key（`sk-` 开头）、聊天记录、截图、`%USERPROFILE%` 下的配置打进仓库或发给他人。
- **绝不**在仓库中分发官方 `app` 目录、`*.asar`、`ChatGPT.exe` 或任何修改后的二进制文件。
- 不下载、不执行任何第三方“汉化包 / 汉化启动器”。
- 脚本只改副本；如果用户要求改官方安装目录，应拒绝并说明原因。
- 提示用户：副本因改了 1 字节会失去官方签名，个别杀毒软件可能误报；官方更新不受影响但副本停留在当前版本；不要与商店原版同时启动。

## 故障排查

| 现象 | 处理 |
|---|---|
| 找不到已安装的 Codex | 确认是商店版；或手动传 `--source "C:\Program Files\WindowsApps\OpenAI.Codex_<版本>_x64__<发布者ID>\app"` |
| 提示“无法唯一定位 enable_i18n 开关 / 清单” | 版本结构已变化，停止操作；等脚本适配或检查新版 asar 结构 |
| 界面仍是英文 | 确认从“Codex 中文版”快捷方式启动；核对 `config.toml` 有 `localeOverride = "zh-CN"`；运行 `--verify-only` |
| 启动失败或提示完整性错误 | 运行 `--restore` 还原，或 `--refresh-copy` 重新复制后再打补丁 |
| 想彻底删除 | 关闭应用，删除副本目录与桌面快捷方式即可；原版不受影响 |

## 目录

```
codex-zh-patch/
├─ SKILL.md                  # 本文件（WorkBuddy 技能入口）
├─ README.md                 # GitHub 项目说明
├─ 使用说明.txt               # 小白向中文说明书
├─ LICENSE                   # MIT
└─ scripts/
   ├─ patch_codex_zh.py      # 核心补丁脚本
   └─ make_shortcut.py       # 桌面快捷方式脚本
```
