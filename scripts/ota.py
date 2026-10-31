#!/usr/bin/env python3
"""Fetch one partition image (boot.img) from an OTA package.

The package can be a local zip or a remote URL, and either shape used by
OnePlus is supported:

* ``boot.img`` stored directly in the zip (OnePlus 9R ColorOS, A-only);
* ``payload.bin`` in the zip (A/B packages), from which only the requested
  partition is extracted with payload-dumper-go.

    python3 scripts/ota.py --url https://.../ota.zip --partition boot --out boot/
"""
import argparse
import pathlib
import shutil
import subprocess
import sys
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from common import ROOT, download, log, sha256

PAYLOAD_DUMPER = {
    "version": "2.1.0",
    "url": "https://github.com/ssut/payload-dumper-go/releases/download/2.1.0/"
           "payload-dumper-go_2.1.0_linux_amd64.tar.gz",
    "sha256": "bbbb53a71955c69272afdef7bc7e83a1bb1770f453d0c21dcaf61a3ba0463c11",
}
MAGISKBOOT = {
    "version": "v31.1",
    "url": "https://github.com/topjohnwu/Magisk/releases/download/v31.1/Magisk-v31.1.apk",
    "sha256": "89cefac0a318afa39fb3880c45c87b036c05bc1ebf02a7a715b7f8d7c26ac6e7",
    "member": "lib/x86_64/libmagiskboot.so",
}


def _tools():
    cache = ROOT / ".work" / "tools"
    cache.mkdir(parents=True, exist_ok=True)
    return cache


def _verify(archive, expected, name):
    digest = sha256(archive)
    if digest != expected:
        raise SystemExit("%s checksum mismatch:\n  expected %s\n  actual   %s"
                         % (name, expected, digest))


def payload_dumper():
    binary = _tools() / "payload-dumper-go"
    if binary.is_file():
        return binary
    archive = _tools() / ("payload-dumper-go_%s_linux_amd64.tar.gz" % PAYLOAD_DUMPER["version"])
    if not archive.is_file() or sha256(archive) != PAYLOAD_DUMPER["sha256"]:
        download(PAYLOAD_DUMPER["url"], archive)
    _verify(archive, PAYLOAD_DUMPER["sha256"], "payload-dumper-go")
    staging = _tools() / "payload-dumper.extract"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    subprocess.run(["tar", "-xzf", str(archive), "-C", str(staging)], check=True)
    shutil.move(str(staging / "payload-dumper-go"), binary)
    binary.chmod(0o755)
    return binary


def magiskboot():
    binary = _tools() / "magiskboot"
    if binary.is_file():
        return binary
    apk = _tools() / ("Magisk-%s.apk" % MAGISKBOOT["version"])
    if not apk.is_file() or sha256(apk) != MAGISKBOOT["sha256"]:
        download(MAGISKBOOT["url"], apk)
    _verify(apk, MAGISKBOOT["sha256"], "Magisk")
    with zipfile.ZipFile(apk) as archive:
        data = archive.read(MAGISKBOOT["member"])
    binary.write_bytes(data)
    binary.chmod(0o755)
    return binary


def fetch_package(url, cache_dir=None):
    """Download an OTA zip once and return the local path (cached by URL)."""
    cache_dir = pathlib.Path(cache_dir or (ROOT / ".work" / "ota"))
    cache_dir.mkdir(parents=True, exist_ok=True)
    import hashlib
    digest = hashlib.sha256(url.encode()).hexdigest()[:16]
    target = cache_dir / (digest + ".zip")
    if target.is_file() and target.stat().st_size > 0:
        log("using cached OTA package: %s" % target)
        return target
    log("downloading OTA package: " + url)
    return download(url, target)


def _entries(archive, name):
    return [entry for entry in archive.infolist()
            if pathlib.PurePosixPath(entry.filename).name == name]


def _locate(archive, partition="boot"):
    """Return (kind, member) for one zip: a direct partition image or payload."""
    images = _entries(archive, partition + ".img")
    payloads = _entries(archive, "payload.bin")
    if len(images) == 1:
        return "image", images[0]
    if len(images) > 1:
        raise SystemExit("Ambiguous OTA: more than one %s.img" % partition)
    if len(payloads) == 1:
        return "payload", payloads[0]
    if len(payloads) > 1:
        raise SystemExit("Ambiguous OTA: more than one payload.bin")
    nested = [name for name in archive.namelist() if name.lower().endswith(".zip")]
    if len(nested) == 1:
        return "nested", nested[0]
    raise SystemExit("OTA contains no %s.img, no payload.bin and no single nested zip" % partition)


def extract_boot(source, partition="boot", destination=None):
    """Extract ``partition``.img from an OTA zip; returns the local path."""
    source = pathlib.Path(source)
    destination = pathlib.Path(destination or (ROOT / ".work" / "ota" / source.stem))
    destination.mkdir(parents=True, exist_ok=True)

    package = source
    for _ in range(2):
        with zipfile.ZipFile(package) as archive:
            kind, member = _locate(archive, partition)
            if kind != "nested":
                break
        inner = destination / "inner.zip"
        log("unwrapping nested package %s" % member)
        with zipfile.ZipFile(package) as archive:
            inner.write_bytes(archive.read(member))
        package = inner
    else:
        raise SystemExit("Nested OTA package is too deep: " + str(source))

    target = destination / (partition + ".img")
    if target.is_file():
        target.unlink()
    if kind == "image":
        log("extracting %s directly from %s" % (target.name, package.name))
        with zipfile.ZipFile(package) as archive, archive.open(member) as src, \
                target.open("wb") as stream:
            shutil.copyfileobj(src, stream, 1 << 20)
    else:
        payload = destination / "payload.bin"
        log("extracting payload.bin from %s" % package.name)
        with zipfile.ZipFile(package) as archive, archive.open(member) as src, \
                payload.open("wb") as stream:
            shutil.copyfileobj(src, stream, 1 << 20)
        log("payload.bin: %d bytes" % payload.stat().st_size)
        result = subprocess.run([str(payload_dumper()), "-p", partition,
                                 "-o", str(destination), str(payload)],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        payload.unlink()
        if result.returncode != 0:
            raise SystemExit("payload-dumper-go failed (%d):\n%s"
                             % (result.returncode, result.stdout[-2000:]))
        if not target.is_file():
            raise SystemExit("payload-dumper-go produced no %s.img" % partition)
    log("%s: %d bytes, sha256 %s" % (target.name, target.stat().st_size, sha256(target)))
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--url", help="remote OTA package")
    source.add_argument("--zip", type=pathlib.Path, help="local OTA package")
    parser.add_argument("--partition", default="boot")
    parser.add_argument("--out", type=pathlib.Path)
    args = parser.parse_args()
    package = fetch_package(args.url) if args.url else args.zip
    print(extract_boot(package, args.partition, args.out))


if __name__ == "__main__":
    main()
