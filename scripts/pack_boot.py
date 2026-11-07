#!/usr/bin/env python3
"""Repack a compiled Image into the stock boot.img of one or more models.

The kernel is built once per "kernel identity" (see plan.py); this script turns
that single Image into the per-model boot images:

  1. ``boot/<MODEL>-boot.img`` in the repository is used when present;
  2. otherwise the model's ``ota_url`` is read over HTTP range requests and
     only the ``boot`` partition is extracted (payload_dumper for A/B packages,
     direct zip entry for A-only packages);
  3. otherwise that model is skipped.

    python3 scripts/pack_boot.py --image out/IN2020/Image --models IN2020
    python3 scripts/pack_boot.py --image out/KB2001-KB2003/Image --models KB2001,KB2003
"""
import argparse
import os
import pathlib
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import catalog
import ota
from common import ROOT, load_json, log, save_json, sha256

WORK = ROOT / ".work"
# Android boots locked by default; the fingerprint HAL only works when the
# cmdline says the device is unlocked.
UNLOCK_FLAG = "androidboot.vbmeta.device_state=unlocked"
CMDLINE_LIMIT = 512


def boot_header_version(path):
    with open(path, "rb") as stream:
        data = stream.read(44)
    if len(data) != 44 or data[:8] != b"ANDROID!":
        raise SystemExit("Not an Android boot image: " + str(path))
    return int.from_bytes(data[40:44], "little")


def local_boot(boot_dir, model):
    if not boot_dir.is_dir():
        return None
    existing = {entry.name.lower(): entry for entry in boot_dir.iterdir() if entry.is_file()}
    return existing.get((model + "-boot.img").lower())


def force_unlocked(work):
    """Write androidboot.vbmeta.device_state=unlocked into the boot cmdline."""
    header = work / "header"
    if not header.is_file():
        raise SystemExit("magiskboot 没有生成 header，无法写入 " + UNLOCK_FLAG)
    lines = header.read_text(encoding="utf-8").splitlines()
    if not any(line.startswith("cmdline=") for line in lines):
        lines.append("cmdline=" + UNLOCK_FLAG)
        header.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return True
    for index, line in enumerate(lines):
        if not line.startswith("cmdline="):
            continue
        tokens = [token for token in line[len("cmdline="):].split()
                  if not token.startswith("androidboot.vbmeta.device_state=")]
        tokens.append(UNLOCK_FLAG)
        cmdline = " ".join(tokens)
        if len(cmdline) > CMDLINE_LIMIT:
            raise SystemExit("boot cmdline 超过 %d 字节，无法追加 %s（当前 %d）"
                             % (CMDLINE_LIMIT, UNLOCK_FLAG, len(cmdline)))
        lines[index] = "cmdline=" + cmdline
        header.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return True
    return False


def check_stock(path, model, entry, variant, strict):
    expected_sha = entry.get("stock_boot_sha256") or variant.get("stock_boot_sha256")
    expected_size = entry.get("stock_boot_size") or variant.get("stock_boot_size")
    actual_sha, actual_size = sha256(path), path.stat().st_size
    matches = (actual_sha == expected_sha) if expected_sha else None
    log("stock boot %s: %d bytes, sha256 %s" % (path.name, actual_size, actual_sha))
    if expected_sha and not matches:
        message = ("%s boot image does not match the registered %s image (sha256 %s)"
                   % (model, variant["build_id"], expected_sha))
        if strict:
            raise SystemExit(message + "\nRefusing to package (strict mode).")
        log("WARNING: " + message)
    if expected_size and actual_size != expected_size:
        log("WARNING: %s boot size %d != registered %d (different OTA builds are common)"
            % (model, actual_size, expected_size))
    if boot_header_version(path) not in (0, 1, 2, 3, 4):
        raise SystemExit("Unsupported boot header version in " + str(path))
    return {"size": actual_size, "sha256": actual_sha,
            "registered_sha256": expected_sha, "matches_registered": matches}


def repack(magiskboot, stock, image, target, work):
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    version = boot_header_version(stock)
    result = subprocess.run([str(magiskboot), "unpack", "-h", str(stock)], cwd=work,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if result.returncode != 0:
        raise SystemExit("magiskboot unpack failed (%d) for %s:\n%s"
                         % (result.returncode, stock.name, result.stdout))
    if not (work / "kernel").is_file():
        raise SystemExit("magiskboot produced no kernel component for " + stock.name)
    unlocked = force_unlocked(work)
    shutil.copyfile(image, work / "kernel")
    target.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run([str(magiskboot), "repack", str(stock), str(target)], cwd=work,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if result.returncode != 0 or not target.is_file():
        raise SystemExit("magiskboot repack failed (%d) for %s:\n%s"
                         % (result.returncode, target.name, result.stdout))
    verify = work / "verify"
    verify.mkdir()
    check = subprocess.run([str(magiskboot), "unpack", "-h", str(target)], cwd=verify,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if check.returncode != 0:
        raise SystemExit("repacked image is not a valid boot image:\n" + check.stdout)
    if sha256(verify / "kernel") != sha256(image):
        raise SystemExit("Repacked kernel bytes differ from the compiled Image")
    if boot_header_version(target) != version:
        raise SystemExit("Boot header version changed during repack")
    if target.read_bytes()[:8] != b"ANDROID!":
        raise SystemExit("Repacked image lost the Android boot magic")
    if unlocked:
        header = verify / "header"
        if not header.is_file() or UNLOCK_FLAG not in header.read_text(encoding="utf-8"):
            raise SystemExit("Repacked boot lost " + UNLOCK_FLAG)
        if UNLOCK_FLAG.encode() not in target.read_bytes():
            raise SystemExit("Repacked boot image does not contain " + UNLOCK_FLAG)
    return {"header_version": version, "size": target.stat().st_size,
            "sha256": sha256(target), "unlocked_cmdline": unlocked}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=pathlib.Path, required=True)
    parser.add_argument("--models", required=True, help="逗号分隔的型号")
    parser.add_argument("--out", type=pathlib.Path,
                        help="输出目录（默认与 Image 同目录）")
    parser.add_argument("--boot-dir", type=pathlib.Path,
                        default=pathlib.Path(os.environ.get("GITHUB_WORKSPACE") or ROOT) / "boot")
    parser.add_argument("--url", action="append", default=[], metavar="MODEL=URL",
                        help="覆盖某个型号的 OTA 链接，可重复")
    parser.add_argument("--tag", default="",
                        help="文件名后缀，例如 -KSU 输出 IN2020-KSU-boot.img")
    parser.add_argument("--strict", action="store_true",
                        help="boot 与原厂登记校验值不一致时直接失败")
    args = parser.parse_args()

    image = args.image.resolve()
    if not image.is_file():
        raise SystemExit("Compiled kernel missing: %s" % image)
    outdir = (args.out or image.parent).resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    models = [item.strip() for item in args.models.split(",") if item.strip()]
    if not models:
        raise SystemExit("--models is empty")

    overrides = {}
    for item in args.url:
        if "=" not in item:
            raise SystemExit("--url expects MODEL=URL, got " + item)
        model, url = item.split("=", 1)
        overrides[model.strip()] = url.strip()

    table = catalog.index()
    unknown = [model for model in models if model not in table]
    if unknown:
        raise SystemExit("Unknown model(s) %s. Available: %s"
                         % (", ".join(unknown), ", ".join(sorted(table))))

    log("kernel image: %s (%d bytes)" % (image, image.stat().st_size))
    log("boot directory: %s" % args.boot_dir)

    resolved, skipped = {}, {}
    for model in models:
        item = table[model]
        entry, variant = item["entry"], item["variant"]
        local = local_boot(args.boot_dir, model)
        if local is not None:
            resolved[model] = (local, "local", item)
            continue
        url = overrides.get(model) or entry.get("ota_url")
        if not url:
            skipped[model] = "no boot/%s-boot.img and no OTA url" % model
            log("%s: skipped (%s)" % (model, skipped[model]))
            continue
        boot = ota.extract_boot(url, "boot", WORK / "ota" / model)
        resolved[model] = (boot, "ota:" + url, item)

    if not resolved:
        save_json(outdir / "boot-skipped.json", {
            "reason": "no local boot image and no usable OTA package for the selected model(s)",
            "models": skipped,
            "hint": "把 <型号>-boot.img 放进 boot/，或在 config/devices/<机型>.json 里配置 ota_url",
        })
        log("no boot image available: skipping boot packaging")
        return 0

    magiskboot = ota.magiskboot()
    report = {"image": {"path": str(image), "sha256": sha256(image)},
              "boots": {}, "skipped": skipped}
    for model in sorted(resolved):
        stock, source, item = resolved[model]
        variant = item["variant"]
        info = check_stock(stock, model, item["entry"], variant, args.strict)
        target = outdir / (model + args.tag + "-boot.img")
        log("repacking %s (%s, %s) with %s" % (model, item["device_id"], item["os"], stock.name))
        packed = repack(magiskboot, stock, image, target, WORK / "boot" / model)
        report["boots"][model] = {"device": item["device_id"], "os": item["os"],
                                  "source": source, "stock": info,
                                  "output": dict(packed, path=str(target))}
        log("  -> %s (%d bytes)" % (target, packed["size"]))

    stale = outdir / "boot-skipped.json"
    if stale.exists():
        stale.unlink()
    save_json(outdir / "boot-report.json", report)
    log("boot images: " + ", ".join(sorted(path.name for path in outdir.glob("*-boot.img"))))


if __name__ == "__main__":
    main()
