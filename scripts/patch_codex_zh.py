#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Codex 桌面版中文界面补丁（可回滚副本）。

原理（只改 3 处等长数据，不下载任何第三方文件）：
  1. 在副本的 webview.asar 里，把打包 JS 中 ``enable_i18n",!1)`` 的默认值
     翻转为 ``!0``（1 字节），开启官方自带的中文翻译表。
  2. 重算被改 JS 文件的 SHA256 与按 blockSize 分块哈希，原位写回 asar 索引。
  3. 重算 asar 头 SHA256，原位替换 ChatGPT.exe 内嵌的完整性清单。

官方安装目录（WindowsApps）不会被修改，所有改动只发生在副本目录。

用法：
  python patch_codex_zh.py                 # 自动找已安装版本 -> 复制副本 -> 打补丁 -> 自检
  python patch_codex_zh.py --verify-only   # 只检查副本当前状态，不写入
  python patch_codex_zh.py --dry-run       # 只分析，不写入任何文件
  python patch_codex_zh.py --restore       # 用 backup 还原副本
  python patch_codex_zh.py --source <app目录> --dest <副本目录>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time

APPX_NAME = "OpenAI.Codex"
EXE_NAME = "ChatGPT.exe"
WEBVIEW_REL = os.path.join("resources", "webview.asar")
PATTERN_TEMPLATE = b'enable_i18n",!%s)'
PATCH_ON = b"0"  # !0 => 启用
PATCH_OFF = b"1"  # !1 => 默认关闭
BLOCK = 4194304  # asar integrity 默认分块 4 MiB
SIZE_LIMIT_WARN = 5 * 1024 ** 3  # 副本超过 5 GB 时提示空间


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def info(msg: str) -> None:
    print("[信息] " + msg, flush=True)


def warn(msg: str) -> None:
    print("[提醒] " + msg, flush=True)


def fail(msg: str, code: int = 2) -> "NoReturn":  # type: ignore[name-defined]
    print("[失败] " + msg, file=sys.stderr, flush=True)
    sys.exit(code)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def default_dest() -> str:
    """默认副本目录：D 盘存在放 D:\\CodexData\\codex-zh，否则放用户目录。"""
    if os.path.isdir("D:\\"):
        return r"D:\CodexData\codex-zh"
    return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "CodexZh")


def ps_output(cmd: str) -> str:
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
            capture_output=True, text=True, timeout=40,
        )
        return (r.stdout or "").strip()
    except Exception:
        return ""


def detect_source() -> str:
    """返回已安装 Codex 的 app 目录（含 ChatGPT.exe 和 resources\\webview.asar）。"""
    loc = ps_output(
        f"(Get-AppxPackage -Name '{APPX_NAME}' | Sort-Object Version -Descending "
        "| Select-Object -First 1).InstallLocation"
    )
    candidates: list[str] = []
    if loc:
        candidates.append(os.path.join(loc.splitlines()[-1].strip(), "app"))
    # 兜底：直接扫描 WindowsApps 目录
    for base in (r"C:\Program Files\WindowsApps", os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "WindowsApps")):
        if not os.path.isdir(base):
            continue
        try:
            for n in sorted(os.listdir(base), reverse=True):
                if n.startswith(APPX_NAME + "_"):
                    candidates.append(os.path.join(base, n, "app"))
        except OSError:
            pass
    for c in candidates:
        if os.path.isfile(os.path.join(c, EXE_NAME)) and os.path.isfile(os.path.join(c, WEBVIEW_REL)):
            return c
    fail("未找到已安装的 Codex 桌面版（商店/应用安装程序版）。请用 --source 手动指定 app 目录。")
    raise AssertionError


def source_version(src: str) -> str:
    """从安装路径的包目录名提取版本号，如 26.1218.14179.0。"""
    parts = os.path.normpath(src).split(os.sep)
    for p in reversed(parts):
        if p.startswith(APPX_NAME + "_"):
            segs = p.split("_")
            if len(segs) >= 2:
                return segs[1]
    return "unknown"


# --------------------------------------------------------------------------- #
# asar 解析
# --------------------------------------------------------------------------- #
def parse_header(f) -> tuple[bytes, int]:
    head = f.read(16)
    if len(head) < 16:
        fail("asar 文件过短或损坏")
    header_size = struct.unpack("<I", head[4:8])[0]
    json_len = struct.unpack("<I", head[12:16])[0]
    js = f.read(json_len)
    if len(js) != json_len:
        fail("asar 头长度不符")
    return js, 8 + header_size


def iter_nodes(node: dict, prefix: str = ""):
    files = node.get("files")
    if isinstance(files, dict):
        for name, child in files.items():
            yield from iter_nodes(child, prefix + "/" + name if prefix else name)
    elif "offset" in node:
        yield prefix, node


def calc_integrity(data: bytes, block: int) -> tuple[str, list[str]]:
    h = sha256_hex(data)
    blocks = [sha256_hex(data[i:i + block]) for i in range(0, len(data), block)] or [sha256_hex(b"")]
    return h, blocks


def check_integrity(data: bytes, integ: dict) -> bool:
    if (integ.get("algorithm") or "").upper() != "SHA256":
        return False
    block = int(integ.get("blockSize") or BLOCK)
    h, blocks = calc_integrity(data, block)
    return h == integ.get("hash") and blocks == integ.get("blocks")


def find_node_for_offset(hdr: dict, rel_off: int):
    for path, node in iter_nodes(hdr):
        off = int(node["offset"])
        if off <= rel_off < off + int(node["size"]):
            return path, node
    return None, None


# --------------------------------------------------------------------------- #
# 复制 / 备份 / 还原
# --------------------------------------------------------------------------- #
def copy_app(src: str, dst: str) -> None:
    parent = os.path.dirname(dst)
    if parent:
        os.makedirs(parent, exist_ok=True)
    info(f"复制官方程序副本：{src}  ->  {dst}（约 1.8 GB，需等一会）")
    if os.name == "nt":
        cmd = ["robocopy", src, dst, "/E", "/COPY:DAT", "/R:1", "/W:1", "/NFL", "/NDL", "/NJH", "/NP", "/MT:16"]
        r = subprocess.run(cmd)
        if r.returncode >= 8:
            fail(f"robocopy 复制失败（返回码 {r.returncode}）。可尝试以管理员身份运行。")
    else:
        shutil.copytree(src, dst, dirs_exist_ok=True)
    info("复制完成")


def backup_once(app: str, backup: str) -> None:
    os.makedirs(backup, exist_ok=True)
    for rel, name in ((WEBVIEW_REL, "webview.asar.bak"), (EXE_NAME, "ChatGPT.exe.bak")):
        src = os.path.join(app, rel)
        dst = os.path.join(backup, name)
        if not os.path.exists(dst):
            info(f"备份原始文件：{dst}")
            shutil.copy2(src, dst)


def restore(app: str, backup: str) -> None:
    pairs = ((WEBVIEW_REL, "webview.asar.bak"), (EXE_NAME, "ChatGPT.exe.bak"))
    for rel, name in pairs:
        b = os.path.join(backup, name)
        if not os.path.isfile(b):
            fail(f"缺少备份文件：{b}")
    for rel, name in pairs:
        shutil.copy2(os.path.join(backup, name), os.path.join(app, rel))
        info(f"已还原：{os.path.join(app, rel)}")
    info("还原完成。请关闭并重新打开应用。")


# --------------------------------------------------------------------------- #
# 定位与校验
# --------------------------------------------------------------------------- #
def _hits_in_data(raw: bytes, data_start: int, needle: bytes) -> list[int]:
    return [m.start() for m in re.finditer(re.escape(needle), raw) if m.start() >= data_start]


def analyze_webview(app: str) -> dict:
    """定位开关字节。

    返回 state:
      "off" —— 官方未打补丁状态（全文件恰有 1 处 ``enable_i18n",!1)``）
      "on"  —— 已处于开启状态（0 处 !1；至少 1 处 !0 且所在文件完整性有效）
    """
    wv = os.path.join(app, WEBVIEW_REL)
    with open(wv, "rb") as f:
        js, data_start = parse_header(f)
    hdr = json.loads(js.decode("utf-8"))
    raw = open(wv, "rb").read()

    offs = _hits_in_data(raw, data_start, PATTERN_TEMPLATE % PATCH_OFF)
    if len(offs) > 1:
        fail(f"enable_i18n 开关匹配到 {len(offs)} 处（!1），该版本结构不同，补丁未执行。")

    state = "off"
    hit_abs = -1
    pattern = PATTERN_TEMPLATE % PATCH_OFF
    if len(offs) == 1:
        hit_abs = offs[0]
    else:
        # 已打补丁或该版本默认开启：用 !0 候选，要求所在节点完整性有效
        state = "on"
        pattern = PATTERN_TEMPLATE % PATCH_ON
        on_hits = _hits_in_data(raw, data_start, pattern)
        valid = []
        for h in on_hits:
            p, n = find_node_for_offset(hdr, h - data_start)
            if not n or not isinstance(n.get("integrity"), dict):
                continue
            with open(wv, "rb") as f2:
                f2.seek(data_start + int(n["offset"]))
                d = f2.read(int(n["size"]))
            if check_integrity(d, n["integrity"]):
                valid.append((h, p, n))
        if not valid:
            fail("未找到 enable_i18n 开关（既无 !1 也无完整性有效的 !0），该版本结构不同，补丁未执行。")
        # 代表节点取体积最大的那个（通常就是主 bundle）
        valid.sort(key=lambda x: int(x[2]["size"]), reverse=True)
        hit_abs, target_path, node = valid[0]
        with open(wv, "rb") as f2:
            f2.seek(data_start + int(node["offset"]))
            data = f2.read(int(node["size"]))
        return {
            "asar": wv, "raw": raw, "js": js, "data_start": data_start, "hdr": hdr,
            "node": node, "node_path": target_path, "state": "on",
            "hit_abs": hit_abs, "abs_pos": -1,
            "file_off": data_start + int(node["offset"]), "data": data,
            "size": int(node["size"]), "pattern": pattern,
        }

    rel = hit_abs - data_start
    target_path, node = find_node_for_offset(hdr, rel)
    if not node:
        fail("无法把开关字节映射到 asar 内的文件节点，补丁未执行。")
    with open(wv, "rb") as f3:
        f3.seek(data_start + int(node["offset"]))
        data = f3.read(int(node["size"]))
    integ = node.get("integrity")
    if not isinstance(integ, dict):
        fail("目标文件节点没有 integrity 字段，无法同步校验，补丁未执行。")
    if not check_integrity(data, integ):
        fail("副本当前完整性校验不通过（可能文件已被改动或损坏）。请重新复制一份官方程序再试。")
    pos_in_file = rel - int(node["offset"]) + len(pattern) - 2
    if data[pos_in_file:pos_in_file + 1] != PATCH_OFF:
        fail("目标字节与预期不符，补丁未执行。")
    return {
        "asar": wv, "raw": raw, "js": js, "data_start": data_start, "hdr": hdr,
        "node": node, "node_path": target_path, "state": "off",
        "hit_abs": hit_abs, "abs_pos": hit_abs + len(pattern) - 2,
        "file_off": data_start + int(node["offset"]), "data": data,
        "size": int(node["size"]), "pattern": pattern,
    }


def find_exe_manifest(exe_path: str, old_header_hash: str) -> tuple[bytearray, int]:
    with open(exe_path, "rb") as f:
        exe = bytearray(f.read())
    pat = re.compile(
        rb'\{"file":"resources\\\\webview\.asar","alg":"SHA256","value":"([0-9a-f]{64})"\}'
    )
    ms = list(pat.finditer(bytes(exe)))
    if len(ms) != 1:
        fail(f"在 {EXE_NAME} 中定位完整性清单失败（匹配到 {len(ms)} 处）。该版本结构不同，补丁未执行。")
    m = ms[0]
    found = m.group(1).decode()
    if found != old_header_hash:
        fail("exe 内嵌哈希与 asar 头哈希不一致，副本不是原始状态。请用 --restore 或重新复制。")
    return exe, m.start(1)


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def do_verify(app: str) -> int:
    wv = os.path.join(app, WEBVIEW_REL)
    if not os.path.isfile(wv):
        fail(f"找不到 {wv}")
    with open(wv, "rb") as f:
        js, data_start = parse_header(f)
        hdr = json.loads(js.decode("utf-8"))
    # 重新用完整读取做定位（与 analyze 相同但只读）
    try:
        a = analyze_webview(app)
    except SystemExit as e:
        print(f"[校验] 未通过：{e}", flush=True)
        return 2
    state = "已开启中文（!0）" if a["state"] == "on" else "未打补丁（!1）"
    info(f"开关状态：{state}；目标文件：{a['node_path']}")
    # 校验当前完整性
    integ_ok = check_integrity(a["data"], a["node"].get("integrity", {}))
    info(f"文件完整性：{'通过' if integ_ok else '不通过'}；asar 头哈希：{sha256_hex(js)}")
    exe = os.path.join(app, EXE_NAME)
    with open(exe, "rb") as f:
        exe_data = f.read()
    header_ok = sha256_hex(js).encode() in exe_data
    info(f"exe 内嵌 asar 头哈希：{'匹配' if header_ok else '不匹配'}")
    if state == "已开启中文（!0）" and integ_ok and header_ok:
        info("结论：补丁完整有效。")
        return 0
    if state == "未打补丁（!1）" and integ_ok and header_ok:
        info("结论：原始未打补丁状态。")
        return 1
    warn("结论：状态不一致，建议 --restore 或重新复制后再打补丁。")
    return 2


def do_patch(app: str, backup: str, dry_run: bool) -> int:
    a = analyze_webview(app)
    if a["state"] == "on":
        info("副本已是中文补丁状态，跳过写入。")
        return do_verify(app)

    data = bytearray(a["data"])
    rel_pos = a["abs_pos"] - a["file_off"]
    data[rel_pos] = 0x30  # '0'
    block = int(a["node"]["integrity"].get("blockSize") or BLOCK)
    new_hash, new_blocks = calc_integrity(bytes(data), block)
    old_integ = a["node"]["integrity"]
    old_hash = old_integ["hash"]
    old_blocks = list(old_integ.get("blocks") or [])
    if len(old_blocks) != len(new_blocks):
        fail("分块数量变化，不符合等长约束，补丁未执行。")

    # 定位并替换：旧哈希 -> 新哈希（在 asar 头 JSON 中必须唯一或可安全映射）
    js = a["js"]
    if old_hash != new_hash:
        if js.count(old_hash.encode()) != 1:
            fail("asar 头中文件哈希不唯一，补丁未执行。")
    for i, (ob, nb) in enumerate(zip(old_blocks, new_blocks)):
        if js.count(ob.encode()) != 1:
            fail(f"asar 头中第 {i} 个分块哈希不唯一，补丁未执行。")
    # 用一次正则替换完成映射，避免新旧值互相覆盖
    mapping = {}
    mapping[old_hash] = new_hash
    for ob, nb in zip(old_blocks, new_blocks):
        mapping[ob] = nb

    def repl(m: re.Match) -> bytes:
        tok = m.group(0).decode()
        return mapping.get(tok, tok).encode()

    new_js = re.sub(rb"[0-9a-f]{64}", repl, js)
    if len(new_js) != len(js):
        fail("asar 头长度变化，停止。")
    new_header_hash = sha256_hex(new_js)
    info(f"asar 头哈希：{sha256_hex(js)}  ->  {new_header_hash}")

    exe_path = os.path.join(app, EXE_NAME)
    exe, pos = find_exe_manifest(exe_path, sha256_hex(js))
    info(f"exe 完整性清单位置：偏移 {pos}，值：{sha256_hex(js)}  ->  {new_header_hash}")

    if dry_run:
        info("dry-run：未写入任何文件。")
        return 0

    # 备份 + 写入 asar
    backup_once(app, backup)
    with open(a["asar"], "r+b") as f:
        f.seek(16)
        f.write(new_js)
        f.seek(a["abs_pos"])
        f.write(b"0")
    # 写入 exe
    exe[pos:pos + 64] = new_header_hash.encode()
    with open(exe_path, "wb") as f:
        f.write(exe)
    info("已写入 webview.asar 与 ChatGPT.exe")

    # 复核
    with open(a["asar"], "rb") as f:
        js2, ds2 = parse_header(f)
        hdr2 = json.loads(js2.decode("utf-8"))
        node2 = hdr2
        for seg in a["node_path"].split("/"):
            node2 = node2["files"][seg]
        f.seek(ds2 + int(node2["offset"]))
        d2 = f.read(int(node2["size"]))
    if sha256_hex(js2) != new_header_hash:
        fail("复核失败：asar 头哈希不一致")
    if not check_integrity(d2, node2["integrity"]):
        fail("复核失败：文件完整性不通过")
    with open(exe_path, "rb") as f:
        if new_header_hash.encode() not in f.read():
            fail("复核失败：exe 清单未更新")
    info("复核通过：补丁完整有效。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Codex 桌面版中文界面补丁（可回滚副本）")
    ap.add_argument("--source", help="官方 app 目录（默认自动查找已安装的 OpenAI.Codex）")
    ap.add_argument("--dest", default=default_dest(), help=f"副本目录（默认 {default_dest()}）")
    ap.add_argument("--verify-only", action="store_true", help="只校验副本，不修改")
    ap.add_argument("--dry-run", action="store_true", help="只分析，不写入")
    ap.add_argument("--restore", action="store_true", help="用备份还原副本")
    ap.add_argument("--refresh-copy", action="store_true", help="重新从官方目录复制副本（会覆盖副本目录）")
    ap.add_argument("--keep-old-copy", action="store_true", help="配合 --refresh-copy：先把旧副本改名为 .old-时间戳")
    args = ap.parse_args()

    if os.name != "nt":
        fail("本脚本只支持 Windows。")

    dest = os.path.abspath(args.dest)
    app = os.path.join(dest, "app")
    backup = os.path.join(dest, "backup")

    if args.verify_only:
        return do_verify(app)

    if args.restore:
        restore(app, backup)
        return 0

    src = os.path.abspath(args.source) if args.source else detect_source()
    if not (os.path.isfile(os.path.join(src, EXE_NAME)) and os.path.isfile(os.path.join(src, WEBVIEW_REL))):
        fail(f"source 目录不像 Codex app 目录（缺 {EXE_NAME} 或 {WEBVIEW_REL}）：{src}")
    ver = source_version(src)
    info(f"官方版本目录：{src}（解析版本：{ver}）")
    info(f"副本目录：{dest}")

    if args.refresh_copy and os.path.isdir(app):
        free = shutil.disk_usage(os.path.dirname(dest) or dest).free
        if free < SIZE_LIMIT_WARN:
            fail(f"磁盘剩余空间不足（{free / 1024 ** 3:.1f} GB），为安全起见不重新复制。")
        if args.keep_old_copy:
            old = app + ".old-" + time.strftime("%Y%m%d-%H%M%S")
            os.rename(app, old)
            info(f"旧副本已改名：{old}")
        else:
            shutil.rmtree(app)

    if not os.path.isdir(app):
        free = shutil.disk_usage(os.path.dirname(dest) or dest).free
        if free < 2 * 1024 ** 3:
            warn("磁盘剩余空间不足 2 GB，复制可能失败。")
        copy_app(src, app)
    else:
        info("副本已存在，沿用现有副本（要重新复制请加 --refresh-copy）。")

    rc = do_patch(app, backup, args.dry_run)
    if rc == 0 and not args.dry_run:
        info("完成。下一步：运行 scripts/make_shortcut.py 创建桌面快捷方式，然后从快捷方式启动。")
    return rc


if __name__ == "__main__":
    sys.exit(main())
