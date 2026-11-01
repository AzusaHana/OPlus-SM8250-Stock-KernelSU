#!/usr/bin/env python3
"""Build one oplus-sm8250 device kernel.

Kernel sources are never stored in this repository: they are downloaded at
build time from OnePlusOSS at the pinned branch/commit of the selected device.

    python3 scripts/build_kernel.py --device oneplus-8-pro --os coloros

The vendor overlay, the protobuf protocol restore, the module ABI compat patch
and the stock module-signing trust are applied so the original signed vendor
modules keep loading.
"""
import argparse
import datetime
import os
import pathlib
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from common import (ROOT, apply_patch, fetch_source, load_json, log, run,
                    save_json, sha256)
import protocol
import trust

WORK = ROOT / ".work"
OUT = ROOT / "out"


def load_device(name):
    candidates = sorted((ROOT / "config" / "devices").glob("*.json"))
    devices = [load_json(path) for path in candidates]
    for data in devices:
        if data["id"] == name:
            return data
    raise SystemExit("Unknown device %r. Available: %s"
                     % (name, ", ".join(item["id"] for item in devices)))


def overlay_copy(overlay, kernel_dir):
    """Copy the vendor techpack tree over the kernel tree without clobbering."""
    if not overlay.is_dir():
        raise RuntimeError("Vendor overlay missing: " + str(overlay))
    copied = 0
    for item in overlay.rglob("*"):
        if item.is_dir() and not item.is_symlink():
            continue
        target = kernel_dir / item.relative_to(overlay)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() or target.is_symlink():
            if item.is_symlink() and target.is_symlink() and os.readlink(item) == os.readlink(target):
                continue
            if not item.is_symlink() and not target.is_symlink() and sha256(item) == sha256(target):
                continue
            raise RuntimeError("Vendor overlay conflicts with kernel source: " + str(target))
        if item.is_symlink():
            target.symlink_to(os.readlink(item))
        else:
            shutil.copyfile(item, target)
        copied += 1
    log("vendor overlay files copied: %d" % copied)
    return copied


def git_marker(kernel_dir):
    """Turn the tree into a tagless git checkout so setlocalversion adds "+".

    Official prebuilt kernels report e.g. ``4.19.157-perf+``: CONFIG_LOCALVERSION
    only carries ``-perf`` and the trailing ``+`` comes from
    scripts/setlocalversion when the source tree is a git repository without an
    exact tag, which is how OnePlus builds it.  Reproducing that keeps the stock
    config untouched *and* the module vermagic identical.
    """
    if not (kernel_dir / ".git").exists():
        for command in (["git", "init", "--quiet", "."],
                        ["git", "config", "user.email", "build@localhost"],
                        ["git", "config", "user.name", "kernel-build"],
                        ["git", "commit", "--quiet", "--allow-empty", "-m", "build tree"]):
            subprocess.run(command, cwd=kernel_dir, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def build_env(kernel_dir):
    env = dict(os.environ)
    clang_dir = env.get("CLANG_BIN_DIR")
    if clang_dir:
        env["PATH"] = clang_dir + os.pathsep + env["PATH"]
    env["ARCH"] = "arm64"
    env["SUBARCH"] = "arm64"
    features = {}
    feature_file = kernel_dir / "oplus_native_features.mk"
    for line in feature_file.read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"([A-Z][A-Z0-9_]*)=(.*)", line.strip())
        if match:
            features[match[1]] = match[2]
    if not features:
        raise ValueError("Official native feature assignments are missing")
    env.update(features)
    return env, features


KERNELSU_SETUP = "https://raw.githubusercontent.com/backslashxx/KernelSU/master/kernel/setup.sh"
# KSU itself and its other features default to y once the Kconfig is in
# place; only the branch-link hack has to be enabled explicitly.
KERNELSU_CONFIG = ("CONFIG_KSU_HACK_ARM64_BRANCH_LINK=y",)


def integrate_kernelsu(kernel_dir, env=None):
    """Clone backslashxx/KernelSU into the tree with its own setup script."""
    run("bash", "-c",
        "set -o pipefail; curl -fLSs %s | bash -s master" % KERNELSU_SETUP,
        cwd=kernel_dir, env=env)
    if not (kernel_dir / "drivers" / "kernelsu").exists():
        raise RuntimeError("KernelSU setup did not create drivers/kernelsu")
    commit = subprocess.check_output(
        ["git", "-C", str(kernel_dir / "KernelSU"), "rev-parse", "HEAD"],
        text=True).strip()
    log("KernelSU integrated: %s (%s)" % (commit[:12], "master"))
    return {"repository": "backslashxx/KernelSU", "ref": "master", "commit": commit,
            "setup_script": KERNELSU_SETUP, "config": list(KERNELSU_CONFIG)}


def make_options(kernel_dir, obj):
    return ["make", "-C", str(kernel_dir), "O=" + str(obj), "ARCH=arm64",
            "CC=clang", "LD=aarch64-linux-gnu-ld", "AR=llvm-ar", "NM=llvm-nm",
            "OBJCOPY=aarch64-linux-gnu-objcopy", "OBJDUMP=llvm-objdump", "STRIP=llvm-strip",
            "CLANG_TRIPLE=aarch64-linux-gnu-", "CROSS_COMPILE=aarch64-linux-gnu-",
            "CROSS_COMPILE_ARM32=arm-linux-gnueabi-",
            "OPLUS_FEATURE_SECURE_GUARD=yes", "OPLUS_FEATURE_SECURE_ROOTGUARD=no",
            "OPLUS_FEATURE_SECURE_MOUNTGUARD=no", "OPLUS_FEATURE_SECURE_EXECGUARD=no",
            "OPLUS_FEATURE_SECURE_KEYINTERFACESGUARD=no",
            "KCFLAGS=-gdwarf-4", "BRAND_SHOW_FLAG=oneplus"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True)
    parser.add_argument("--os", required=True, choices=("coloros", "oxygenos"))
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 2)
    parser.add_argument("--clean", action="store_true", help="rebuild the object tree from scratch")
    parser.add_argument("--out", type=pathlib.Path,
                        help="artifact directory (default out/<设备>/<系统>)")
    parser.add_argument("--models", default="",
                        help="逗号分隔的型号，仅写入 build.json 溯源")
    parser.add_argument("--kernelsu", action="store_true",
                        help="integrate backslashxx/KernelSU into the kernel tree")
    parser.add_argument("--prepare-only", action="store_true",
                        help="stop after configuration/patches (no Image)")
    args = parser.parse_args()

    device = load_device(args.device)
    variant = device["variants"][args.os]
    work = WORK / device["id"]
    kernel_dir = work / "kernel" / "msm-4.19"
    modules_dir = work / "modules"
    obj = work / ("obj-" + args.os)
    dest = args.out or (OUT / device["id"] / args.os)

    stock_config = ROOT / variant["config"]
    if sha256(stock_config) != variant["config_sha256"]:
        raise ValueError("Stock config checksum mismatch: " + str(stock_config))

    fetch_source(device["kernel"]["repository"], device["kernel"]["commit"], kernel_dir)
    fetch_source(device["vendor"]["repository"], device["vendor"]["commit"], modules_dir)
    git_marker(kernel_dir)

    vendor_patch = ROOT / device["patches"]["vendor"]
    if vendor_patch.exists():
        apply_patch(vendor_patch, modules_dir)
    kernelsu = None
    if args.kernelsu:
        kernelsu = integrate_kernelsu(kernel_dir, env=build_env(kernel_dir)[0])

    trust_result = trust.install(variant, kernel_dir)
    protocol_result = protocol.prepare(modules_dir, device)

    link = work / "vendor"
    if not link.is_symlink():
        link.symlink_to(modules_dir / "vendor", target_is_directory=True)
    overlay_copy(modules_dir / "kernel" / "msm-4.19", kernel_dir)
    apply_patch(ROOT / device["patches"]["compat"], kernel_dir)

    if args.clean:
        shutil.rmtree(obj, ignore_errors=True)
    obj.mkdir(parents=True, exist_ok=True)
    env, features = build_env(kernel_dir)
    options = make_options(kernel_dir, obj)

    shutil.copyfile(stock_config, obj / ".config")
    fragment = (ROOT / "config" / "extra.config").read_text(encoding="utf-8")
    with (obj / ".config").open("a", encoding="utf-8") as stream:
        stream.write("\n" + fragment.rstrip() + "\n")
        if args.kernelsu:
            stream.write("\n".join(KERNELSU_CONFIG) + "\n")
        if trust_result:
            stream.write('CONFIG_SYSTEM_TRUSTED_KEYS="certs/stock-trusted.pem"\n')

    run(*options, "olddefconfig", env=env)
    lines = (obj / ".config").read_text(encoding="utf-8").splitlines()
    leaked = [line for line in lines if re.match(r"^CONFIG_KSU", line)]
    if not args.kernelsu and leaked:
        raise RuntimeError("KernelSU options leaked into the config: " + ", ".join(leaked))
    required = ["CONFIG_KALLSYMS_ALL=y", "CONFIG_MODVERSIONS=y",
                'CONFIG_SYSTEM_TRUSTED_KEYS="certs/stock-trusted.pem"']
    if args.kernelsu:
        required += ["CONFIG_KSU=y", "CONFIG_KSU_HACK_ARM64_BRANCH_LINK=y"]
    for option in required:
        if option not in lines:
            raise RuntimeError("Kconfig dropped required option: " + option)

    if args.prepare_only:
        release = subprocess.check_output(list(options) + ["-s", "kernelrelease"], env=env,
                                          text=True).strip()
        log("prepared %s/%s, kernel release %s" % (device["id"], args.os, release))
        if release != variant["stock_kernel_release"]:
            raise RuntimeError("Kernel release %r differs from the stock release %r"
                               % (release, variant["stock_kernel_release"]))
        return

    log("building %s/%s Image with %d jobs" % (device["id"], args.os, args.jobs))
    run(*options, "-j%d" % args.jobs, "Image", env=env)

    release = (obj / "include" / "config" / "kernel.release").read_text(encoding="utf-8").strip()
    if release != variant["stock_kernel_release"]:
        raise RuntimeError("Kernel release %r differs from the stock release %r"
                           % (release, variant["stock_kernel_release"]))
    image = obj / "arch" / "arm64" / "boot" / "Image"
    if not image.is_file() or image.stat().st_size < 1024:
        raise RuntimeError("Kernel image missing")

    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(image, dest / "Image")
    shutil.copyfile(obj / ".config", dest / "kernel.config")
    for name in ("Module.symvers", "System.map"):
        if (obj / name).is_file():
            shutil.copyfile(obj / name, dest / name)

    verification = None
    try:
        verification = trust.verify_embedded(variant, dest)
    except Exception as error:  # keep the artifact, record the failed check
        verification = {"passed": False, "error": str(error)}

    compiler = subprocess.check_output(["clang", "--version"], text=True, env=env).splitlines()[0]
    linker = subprocess.check_output(["aarch64-linux-gnu-ld", "--version"],
                                     text=True).splitlines()[0]
    save_json(dest / "build.json", {
        "device": device["id"],
        "codename": device["codename"],
        "models": [item.strip() for item in args.models.split(",") if item.strip()],
        "os": args.os,
        "firmware": variant["build_id"],
        "layout": variant["layout"],
        "kernel_release": release,
        "kernelsu": kernelsu,
        "kernel": device["kernel"],
        "vendor": device["vendor"],
        "patch_sha256": {name: sha256(ROOT / path) for name, path in device["patches"].items()},
        "config_sha256": sha256(obj / ".config"),
        "image_sha256": sha256(image),
        "image_size": image.stat().st_size,
        "compiler": compiler,
        "linker": linker,
        "native_features_count": len(features),
        "stock_protocol": protocol_result,
        "module_trust": trust_result,
        "module_trust_verification": verification,
        "built_at": datetime.datetime.now().isoformat(timespec="seconds"),
    })
    log("kernel release: " + release)
    log("image: %s (%d bytes, sha256 %s)" % (dest / "Image", image.stat().st_size,
                                             sha256(image)[:16]))
    if not (verification or {}).get("passed"):
        raise RuntimeError("Embedded module trust verification failed: " + str(verification))


if __name__ == "__main__":
    main()
