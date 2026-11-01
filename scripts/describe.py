#!/usr/bin/env python3
"""Print what the current CI job builds (device, source, models, boot sources)."""
import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import catalog


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True)
    parser.add_argument("--os", required=True, choices=("coloros", "oxygenos"))
    parser.add_argument("--models", required=True)
    args = parser.parse_args()

    device = catalog.device(args.device)
    variant = device["variants"][args.os]
    models = [item.strip() for item in args.models.split(",") if item.strip()]
    print("代表机型:", device["name"], "| 系统:", args.os, "| 固件:", variant["build_id"])
    print("内核源码:", device["kernel"]["repository"], device["kernel"]["branch"],
          device["kernel"]["commit"][:12])
    print("本次封装型号:", ", ".join(models))
    boot_dir = pathlib.Path.cwd() / "boot"
    present = {path.name for path in boot_dir.glob("*.img")} if boot_dir.is_dir() else set()
    print("boot/ 中现有:", ", ".join(sorted(present)) or "（空，将使用 OTA 链接）")
    table = catalog.index()
    for model in models:
        item = table[model]
        print("- %s: %s / %s -> %s" % (model, item["device_id"], item["os"],
                                       item["entry"].get("ota_url") or "本地 boot 文件"))


if __name__ == "__main__":
    main()
