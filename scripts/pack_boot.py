#!/usr/bin/env python3
"""Repack the compiled Image into the stock boot.img of every model.

For each model of the device/OS variant:

  1. ``boot/<MODEL>-boot.img`` in the repository is used when present;
  2. otherwise the model's OTA URL (config/devices/*.json, overridable with
     ``--url MODEL=URL``) is downloaded and the single ``boot`` partition is
     extracted with payload-dumper-go (or taken directly from the zip for
     A-only packages);
  3. otherwise that model is skipped.

If no model can be resolved, boot packaging is skipped entirely and
``boot-skipped.json`` explains why; the kernel Image stays available.
"""
import argparse
import os
import pathlib
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from common import ROOT, load_json, log, save_json, sha256
import ota

WORK = ROOT / ".work"


def load_device(name):
    devices = [load_json(path) for path in sorted((ROOT / "config" / "devices").glob("*.json"))]
    for data in devices:
        if data["id"] == name:
            return data
    raise SystemExit("Unknown device %r. Available: %s"
                     % (name, ", ".join(item["id"] for item in devices)))


def boot_header_version(path):
    with open(path, "rb") as stream:
        data = stream.read(44)
    if len(data) != 44 or data[:8] != b"ANDROID!":
        raise SystemExit("Not an Android boot image: " + str(path))
    return int.from_bytes(data[40:44], "little")


def local_boots(boot_dir, models):
    found = {}
    if not boot_dir.is_dir():
        return found
    existing = {entry.name.lower(): entry for entry in boot_dir.iterdir() if entry.is_file()}
    for model in models:
        entry = existing.get((model + "-boot.img").lower())
        if entry is not None:
            found[model] = entry
    return found


def resolve_boot(model, entry, variant, overrides, boot_dir):
    """Return (path, source description) for one model, or (None, reason)."""
    local = local_boots(boot_dir, [model]).get(model)
    if local is not None:
        return local, "local"
    url = overrides.get(model) or entry.get("ota_url")
    if not url:
        return None, "no boot/%s-boot.img and no OTA url" % model
    package = ota.fetch_package(url)
    image = ota.extract_boot(package, "boot", WORK / "ota" / model)
    return image, "ota:" + url


def check_stock(path, model, entry, variant, strict):
    """Compare with the registered stock boot; returns a report dict."""
    expected_sha = entry.get("stock_boot_sha256") or variant.get("stock_boot_sha256")
    expected_size = entry.get("stock_boot_size") or variant.get("stock_boot_size")
    actual_sha, actual_size = sha256(path), path.stat().st_size
    registered = expected_sha is not None
    matches = (actual_sha == expected_sha) if registered else None
    log("stock boot %s: %d bytes, sha256 %s" % (path.name, actual_size, actual_sha))
    if registered and not matches:
        message = ("%s boot image does not match the registered %s image "
                   "(sha256 %s)" % (model, variant["build_id"], expected_sha))
        if strict:
            raise SystemExit(message + "\nRefusing to package (strict mode).")
        log("WARNING: " + message)
    if expected_size and actual_size != expected_size:
        log("WARNING: %s boot size %d != registered %d (OTA builds can differ)"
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
    return {"header_version": version, "size": target.stat().st_size, "sha256": sha256(target)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True)
    parser.add_argument("--os", required=True, choices=("coloros", "oxygenos"))
    parser.add_argument("--models", default="", help="逗号分隔，限制要封装的型号")
    parser.add_argument("--url", action="append", default=[], metavar="MODEL=URL",
                        help="覆盖/补充某个型号的 OTA 链接，可重复")
    parser.add_argument("--strict", action="store_true",
                        help="boot 与原厂登记校验值不一致时直接失败")
    parser.add_argument("--boot-dir", type=pathlib.Path,
                        default=pathlib.Path(os.environ.get("GITHUB_WORKSPACE") or ROOT) / "boot")
    args = parser.parse_args()

    device = load_device(args.device)
    variant = device["variants"][args.os]
    outdir = ROOT / "out" / device["id"] / args.os
    image = outdir / "Image"
    if not image.is_file():
        raise SystemExit("Compiled kernel missing: %s (run build_kernel.py first)" % image)

    overrides = {}
    for item in args.url:
        if "=" not in item:
            raise SystemExit("--url expects MODEL=URL, got " + item)
        model, url = item.split("=", 1)
        overrides[model.strip()] = url.strip()

    selected = [model.strip() for model in args.models.split(",") if model.strip()]
    candidates = list(variant["models"])
    if selected:
        unknown = [model for model in selected if model not in candidates]
        if unknown:
            raise SystemExit("Unknown model(s) %s for %s/%s; known: %s"
                             % (", ".join(unknown), device["id"], args.os, ", ".join(candidates)))
        candidates = selected

    log("device %s (%s) / %s / %s" % (device["id"], device["name"], args.os, variant["build_id"]))
    log("boot directory: %s" % args.boot_dir)

    resolved, skipped = {}, {}
    for model in candidates:
        entry = variant["models"][model]
        path, source = resolve_boot(model, entry, variant, overrides, args.boot_dir)
        if path is None:
            skipped[model] = source
            log("%s: skipped (%s)" % (model, source))
            continue
        resolved[model] = (path, source, entry)

    if not resolved:
        save_json(outdir / "boot-skipped.json", {
            "reason": "no local boot image and no usable OTA package for any model",
            "models": skipped,
            "hint": "把 <型号>-boot.img 放进 boot/，或在 config/devices/%s.json 里配置 ota_url"
                    % device["id"],
        })
        log("no boot image available for %s/%s: skipping boot packaging" % (device["id"], args.os))
        return 0

    magiskboot = ota.magiskboot()
    report = {"device": device["id"], "os": args.os, "firmware": variant["build_id"],
              "image": {"path": str(image), "sha256": sha256(image)},
              "boots": {}, "skipped": skipped}
    for model in sorted(resolved):
        stock, source, entry = resolved[model]
        info = check_stock(stock, model, entry, variant, args.strict)
        target = outdir / (model + "-boot.img")
        log("repacking %s (%s) with %s" % (model, source, stock.name))
        packed = repack(magiskboot, stock, image, target, WORK / "boot" / device["id"] / model)
        report["boots"][model] = {"source": source, "stock": info,
                                  "output": dict(packed, path=str(target))}
        log("  -> %s (%d bytes)" % (target, packed["size"]))

    stale = outdir / "boot-skipped.json"
    if stale.exists():
        stale.unlink()
    save_json(outdir / "boot-report.json", report)
    log("boot images: " + ", ".join(sorted(path.name for path in outdir.glob("*-boot.img"))))


if __name__ == "__main__":
    main()
