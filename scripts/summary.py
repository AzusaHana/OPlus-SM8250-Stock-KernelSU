#!/usr/bin/env python3
"""Render markdown summaries for $GITHUB_STEP_SUMMARY.

    python3 scripts/summary.py --dir out/IN2020                  # kernel job
    python3 scripts/summary.py --dir out --kernel-dir kernel     # boot job

Everything it finds is rendered: ``build.json`` (kernel), ``boot-report.json``
and ``boot-skipped.json`` (boot packaging).  When the kernel was built with
KernelSU, a KernelSU summary is appended.
"""
import argparse
import json
import pathlib


def kernelsu_section(data, directory):
    info = data.get("kernelsu")
    if not info:
        return
    print("### KernelSU")
    print()
    print("- 仓库：`%s` @ `%s`" % (info.get("repository", "?"), info.get("ref", "?")))
    print("- 提交：`%s`" % info.get("commit", "?"))
    if info.get("setup_script"):
        print("- 安装脚本：`%s`" % info["setup_script"])
    options = info.get("config") or []
    if options:
        print("- 追加配置：")
        for option in options:
            print("  - `%s`" % option)
    print()


def kernel_section(data, directory):
    print("### kernel / %s" % "-".join(data.get("models") or [data.get("device", "")]))
    print()
    print("| 项目 | 值 |")
    print("| --- | --- |")
    print("| 机型 / 系统 | %s / %s |" % (data["device"], data["os"]))
    print("| 固件 | `%s` |" % data["firmware"])
    print("| 内核 release | `%s` |" % data["kernel_release"])
    print("| Image | %d 字节 / `%s` |" % (data["image_size"], data["image_sha256"]))
    print("| 内核分支 | `%s@%s` |" % (data["kernel"]["branch"], data["kernel"]["commit"][:12]))
    print("| 编译器 | %s |" % data["compiler"])
    trust = data.get("module_trust_verification") or {}
    print("| 模块签名信任 | %s |" % ("通过" if trust.get("passed") else "失败"))
    print()
    kernelsu_section(data, directory)


def boot_section(data):
    for model, entry in sorted(data["boots"].items()):
        print("### boot / %s" % model)
        print()
        print("| 项目 | 值 |")
        print("| --- | --- |")
        print("| 机型 / 系统 | %s / %s |" % (entry["device"], entry["os"]))
        print("| 内核 Image | `%s` |" % data["image"]["sha256"][:32])
        print("| stock 来源 | %s |" % entry["source"])
        print("| 校验 | %s |" % ("匹配原厂登记值"
                                  if entry["stock"].get("matches_registered")
                                  else "未匹配（仅警告）"))
        print("| 输出 | `%s` |" % pathlib.Path(entry["output"]["path"]).name)
        print("| 大小 / SHA-256 | %d 字节 / `%s` |" % (entry["output"]["size"],
                                                     entry["output"]["sha256"]))
        print("| vbmeta device_state | %s |" % ("unlocked（已写入 boot cmdline）"
                                                if entry["output"].get("unlocked_cmdline")
                                                else "未修改"))
        print()
    for model, reason in sorted(data.get("skipped", {}).items()):
        print("### boot / %s" % model)
        print()
        print("跳过：%s" % reason)
        print()


def skipped_section(data):
    print("### boot / 跳过")
    print()
    print(data.get("reason", "no boot image available"))
    print()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=pathlib.Path, default=pathlib.Path("out"))
    parser.add_argument("--kernel-dir", type=pathlib.Path,
                        help="boot job: 下载到的内核产物目录（含 build.json）")
    args = parser.parse_args()

    for name, render in (("build.json", kernel_section),
                         ("boot-report.json", boot_section),
                         ("boot-skipped.json", skipped_section)):
        path = args.dir / name
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if render is kernel_section:
                render(data, args.dir)
            else:
                render(data)

    if args.kernel_dir is not None:
        manifest = args.kernel_dir / "build.json"
        if manifest.is_file():
            kernelsu_section(json.loads(manifest.read_text(encoding="utf-8")),
                             args.kernel_dir)


if __name__ == "__main__":
    main()
