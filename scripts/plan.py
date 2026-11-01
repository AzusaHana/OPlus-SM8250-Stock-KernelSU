#!/usr/bin/env python3
"""Group the selected models into kernel builds.

Models that need the same Image (same kernel commit, vendor commit, stock
config, module-signing certificate and patches) are merged into one build;
only the boot.img packaging differs.

    python3 scripts/plan.py --device oneplus-8t --model all
    python3 scripts/plan.py --device all --model all > matrix.json
"""
import argparse
import json
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import catalog
from common import log


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="all",
                        help="all 或 config/devices/*.json 里的 id")
    parser.add_argument("--model", default="all",
                        help="all、单个型号，或逗号分隔的多个型号（如 KB2001,KB2003）")
    parser.add_argument("--json", action="store_true", help="只输出矩阵 JSON")
    args = parser.parse_args()

    models = () if args.model.strip().lower() in ("", "all") else [
        item.strip() for item in args.model.split(",") if item.strip()]
    selected = catalog.select(args.device, "all", models)

    groups = {}
    for item in selected:
        key = catalog.kernel_key(item["device"], item["variant"])
        group = groups.setdefault(key, {
            "key": key,
            "device": item["device_id"],
            "os": item["os"],
            "branch": item["device"]["kernel"]["branch"],
            "commit": item["device"]["kernel"]["commit"],
            "models": [],
        })
        group["models"].append(item["model"])

    entries = []
    for key in sorted(groups, key=lambda k: sorted(groups[k]["models"])):
        group = groups[key]
        group["models"] = sorted(group["models"])
        group["name"] = "-".join(group["models"])
        entries.append({
            "key": group["key"],
            "device": group["device"],
            "os": group["os"],
            "branch": group["branch"],
            "commit": group["commit"],
            "models": ",".join(group["models"]),
            "name": group["name"],
        })

    if args.json:
        print(json.dumps({"include": entries}))
        return

    print("%d 个型号 -> %d 次内核编译" % (len(selected), len(entries)))
    for group in entries:
        print("  %-18s %-12s %-9s %s" % (group["name"], group["device"], group["os"],
                                         group["branch"]))
    if args.model.strip().lower() in ("", "all"):
        print()
        print("提示: 一加 8 与 8 Pro 的 ColorOS 共用同一份镜像；同一系统的不同型号"
              "（如 8T 的 KB2001/KB2003）也会合并，只有 boot.img 不同。")


if __name__ == "__main__":
    main()
