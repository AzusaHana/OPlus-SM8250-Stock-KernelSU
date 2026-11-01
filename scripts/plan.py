#!/usr/bin/env python3
"""Plan the build: one kernel build per identical Image, one boot job per model.

Models that need the same Image (same kernel commit, vendor commit, stock
config, module-signing certificate and patches) are merged into a single kernel
build; every model still gets its own boot.img job because the stock boot is
per model.

    python3 scripts/plan.py --device oneplus-8t --model all
    python3 scripts/plan.py --device all --model all --json --emit kernels
    python3 scripts/plan.py --device all --model all --json --emit models
"""
import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import catalog


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="all",
                        help="all 或 config/devices/*.json 里的 id")
    parser.add_argument("--model", default="all",
                        help="all、单个型号，或逗号分隔的多个型号（如 KB2001,KB2003）")
    parser.add_argument("--json", action="store_true", help="只输出矩阵 JSON")
    parser.add_argument("--emit", choices=("kernels", "models"), default="kernels",
                        help="kernels: 合并后的编译矩阵；models: 每个型号一条封装任务")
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

    kernels = []
    for key in sorted(groups, key=lambda k: sorted(groups[k]["models"])):
        group = groups[key]
        group["models"] = sorted(group["models"])
        name = "-".join(group["models"])
        kernels.append({
            "key": group["key"],
            "device": group["device"],
            "os": group["os"],
            "branch": group["branch"],
            "commit": group["commit"],
            "models": ",".join(group["models"]),
            "name": name,
        })

    if args.json and args.emit == "models":
        entries = [{"model": model, "device": kernel["device"], "os": kernel["os"],
                    "kernel": kernel["name"]}
                   for kernel in kernels for model in kernel["models"].split(",")]
        print(json.dumps({"include": entries}))
        return
    if args.json:
        print(json.dumps({"include": kernels}))
        return

    print("%d 个型号 -> %d 次内核编译 + %d 次 boot 封装" % (len(selected), len(kernels), len(selected)))
    for kernel in kernels:
        print("  kernel %-16s %-12s %-9s %s" % (kernel["name"], kernel["device"],
                                                kernel["os"], kernel["branch"]))
    for kernel in kernels:
        for model in kernel["models"].split(","):
            print("  boot   %-16s <- kernel-%s" % (model, kernel["name"]))
    if not models:
        print()
        print("提示: 一加 8 与 8 Pro 的 ColorOS 共用同一份内核镜像，但 boot.img 各自封装；"
              "同一系统的不同型号（如 8T 的 KB2001/KB2003）同理。")


if __name__ == "__main__":
    main()
