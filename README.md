# codex-zh-patch

**给 Windows 商店版 Codex（ChatGPT 桌面应用）打开官方内置简体中文界面的可回滚补丁。**

不下载任何第三方汉化包，不改动官方安装目录，只在 D 盘（或用户目录）生成一份独立副本：把官方打包好的中文开关翻转 1 个字节，并同步更新两级 SHA256 完整性校验，让约 4 万条官方中文翻译生效。

> 本项目只包含脚本与文档，**不包含**任何 OpenAI 二进制文件、官方程序副本、API Key 或个人数据。

## 已验证版本

| 项目 | 值 |
|---|---|
| 应用 | `OpenAI.Codex`（Microsoft Store / MSIX 桌面版，主程序 `ChatGPT.exe`） |
| 已验证版本 | **26.1218.14179.0**（x64） |
| 补丁位置 | `resources\webview.asar` 内 `webview/assets/async/509236.1786ba97b3.js`，偏移 134584531：`enable_i18n",!1)` → `enable_i18n",!0)` |
| exe 清单 | `ChatGPT.exe` 偏移 5066108 处内嵌的 asar 头 SHA256 |
| 环境 | Windows 10/11，Python 3.9+，目标盘至少 3 GB 可用空间 |

**其他版本**：脚本通过模式匹配定位，不写死偏移。若某个新版本里找不到唯一的 `enable_i18n",!1)`、asar 节点没有 `integrity` 字段或 exe 内清单不唯一，脚本会直接报错退出，不会写入任何文件。因此“支持 26.1218.14179.0 及结构相同的后续版本”，请以 `--dry-run` 结果为准。

## 为什么需要它

Codex 桌面版打包了完整的官方中文翻译，但主界面语言开关 `enable_i18n` 的默认值是 `false`（`!1`），且应用清单只声明了 `en-US`，所以设置里的 `App language` 只能把菜单变中文，主界面仍是英文。官方 issue 里有同样的反馈，等待官方修复前，这个补丁把打包的默认值直接打开。

## 使用

```powershell
# 1. 在 PowerShell 中进入本项目目录
# 2. 自动查找已安装的 Codex、复制副本、打补丁（默认副本目录 D:\CodexData\codex-zh）
python scripts\patch_codex_zh.py

# 3. 创建桌面「Codex 中文版」快捷方式
python scripts\make_shortcut.py --dest "D:\CodexData\codex-zh"

# 4. 从桌面快捷方式启动即可看到中文界面
```

其他参数：

```powershell
python scripts\patch_codex_zh.py --dry-run            # 只分析不写入
python scripts\patch_codex_zh.py --verify-only        # 校验副本当前状态
python scripts\patch_codex_zh.py --restore            # 用备份还原为英文原版副本
python scripts\patch_codex_zh.py --refresh-copy       # 重新从官方目录复制副本
python scripts\patch_codex_zh.py --dest "E:\MyCodex"  # 指定副本目录
```

## 原理

补丁只做 3 处等长改动（详见 `SKILL.md`）：

1. 副本 `webview.asar` 中 `enable_i18n` 默认值 `!1` → `!0`（1 字节）。
2. 重算被改 JS 文件的 SHA256 与 4 MiB 分块 SHA256，原位写回 asar 头索引。
3. 重算 asar 头 SHA256，原位替换 `ChatGPT.exe` 内嵌完整性清单。

后续启动由桌面快捷方式附带 `--lang=zh-CN`，并可在 `config.toml` 中保留 `localeOverride = "zh-CN"`。

## 还原与删除

- 还原英文：`python scripts\patch_codex_zh.py --restore`
- 彻底删除：关闭应用，删除副本目录（如 `D:\CodexData\codex-zh`）和桌面「Codex 中文版」快捷方式。官方原版全程未改动。

## 注意事项

- 副本因改过 1 字节不再具有官方签名，个别杀毒软件可能误报；如遇拦截请自行判断并加信任。
- 官方自动更新只更新商店原版，不会更新此副本；副本固定在复制时的版本。官方修复中文后建议换回原版并删除副本。
- 不要同时启动商店原版和中文副本（会共用同一份配置）。
- 需要管理员权限时：复制 `WindowsApps` 目录或将副本放到受限目录时，请用管理员终端运行。
- 本项目与 OpenAI 无关，仅供个人学习研究；请遵守你所在地区的法律法规以及应用的服务条款。

## 许可证

[MIT](LICENSE)
