#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""为 Codex 中文副本创建快捷方式（.lnk），不依赖 WScript.Shell。

用法：
  python make_shortcut.py                                  # 默认副本 D:\\CodexData\\codex-zh
  python make_shortcut.py --dest "D:\\CodexData\\codex-zh"
  python make_shortcut.py --dest "D:\\CodexData\\codex-zh" --no-desktop
"""
from __future__ import annotations

import argparse
import ctypes
import os
import sys
import uuid
from ctypes import wintypes as wt

CLSID_ShellLink = "00021401-0000-0000-C000-000000000046"
IID_IShellLinkW = "000214F9-0000-0000-C000-000000000046"
IID_IPersistFile = "0000010b-0000-0000-C000-000000000046"


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wt.DWORD),
        ("Data2", wt.WORD),
        ("Data3", wt.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    def __init__(self, text: str):
        super().__init__()
        u = uuid.UUID(text)
        self.Data1, self.Data2, self.Data3 = u.fields[0], u.fields[1], u.fields[2]
        for i, b in enumerate(u.bytes[8:]):
            self.Data4[i] = b


def desktop_dir() -> str:
    """取当前用户桌面（兼容 OneDrive 重定向）。"""
    buf = ctypes.create_unicode_buffer(260)
    # CSIDL_DESKTOPDIRECTORY = 0x10
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0 and buf.value:
        return buf.value
    return os.path.join(os.path.expanduser("~"), "Desktop")


def make_lnk(path: str, target: str, args: str, workdir: str, icon: str, desc: str) -> None:
    ole32 = ctypes.oledll.ole32
    ole32.CoInitialize(None)
    p = ctypes.c_void_p()
    hr = ole32.CoCreateInstance(
        ctypes.byref(GUID(CLSID_ShellLink)), None, 1,
        ctypes.byref(GUID(IID_IShellLinkW)), ctypes.byref(p),
    )
    if hr != 0:
        raise OSError("CoCreateInstance failed: %08x" % (hr & 0xFFFFFFFF))
    vt = ctypes.cast(p, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents

    SetPath = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wt.LPCWSTR)(vt[20])
    SetArguments = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wt.LPCWSTR)(vt[11])
    SetWorkingDirectory = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wt.LPCWSTR)(vt[9])
    SetDescription = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wt.LPCWSTR)(vt[7])
    SetIconLocation = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wt.LPCWSTR, ctypes.c_int)(vt[17])

    for name, fn, argv in (
        ("SetPath", SetPath, (p, target)),
        ("SetArguments", SetArguments, (p, args)),
        ("SetWorkingDirectory", SetWorkingDirectory, (p, workdir)),
        ("SetDescription", SetDescription, (p, desc)),
        ("SetIconLocation", SetIconLocation, (p, icon, 0)),
    ):
        hr = fn(*argv)
        if hr != 0:
            raise OSError(f"{name} failed: {hr & 0xFFFFFFFF:08x}")

    ppf = ctypes.c_void_p()
    QI = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(vt[0])
    hr = QI(p, ctypes.byref(GUID(IID_IPersistFile)), ctypes.byref(ppf))
    if hr != 0:
        raise OSError("QI IPersistFile failed: %08x" % (hr & 0xFFFFFFFF))
    vt2 = ctypes.cast(ppf, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    Save = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wt.LPCWSTR, wt.BOOL)(vt2[6])
    hr = Save(ppf, path, True)
    if hr != 0:
        raise OSError("Save failed: %08x" % (hr & 0xFFFFFFFF))
    print("[信息] 已创建快捷方式：" + path)


def main() -> int:
    if os.name != "nt":
        print("[失败] 本脚本只支持 Windows。", file=sys.stderr)
        return 2
    default_dest = r"D:\CodexData\codex-zh" if os.path.isdir("D:\\") else os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "CodexZh")
    ap = argparse.ArgumentParser(description="创建 Codex 中文版快捷方式")
    ap.add_argument("--dest", default=default_dest, help="副本目录")
    ap.add_argument("--name", default="Codex 中文版", help="快捷方式名称（不带 .lnk）")
    ap.add_argument("--no-desktop", action="store_true", help="不创建桌面快捷方式")
    args = ap.parse_args()

    dest = os.path.abspath(args.dest)
    target = os.path.join(dest, "app", "ChatGPT.exe")
    if not os.path.isfile(target):
        print(f"[失败] 找不到 {target}，请先运行 patch_codex_zh.py", file=sys.stderr)
        return 2
    icon = os.path.join(dest, "app", "resources", "icon-chatgpt.ico")
    if not os.path.isfile(icon):
        icon = target
    outs = [os.path.join(dest, args.name + ".lnk")]
    if not args.no_desktop:
        outs.append(os.path.join(desktop_dir(), args.name + ".lnk"))
    for out in outs:
        make_lnk(out, target, "--lang=zh-CN", os.path.dirname(target), icon,
                 "Codex 中文版（第 3 方可回滚副本）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
