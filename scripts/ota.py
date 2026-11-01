#!/usr/bin/env python3
"""Extract one partition (boot.img) from a local OTA zip or a remote URL.

Remote packages are read with HTTP range requests, so a multi-GB OTA is never
downloaded in full.  Two package shapes are handled:

* ``payload.bin`` inside the zip (A/B packages) - delegated to
  `payload_dumper <https://github.com/5ec1cff/payload-dumper>`_
  (``pip install git+https://github.com/5ec1cff/payload-dumper``);
* ``boot.img`` stored directly in the zip (A-only packages) - read through
  :class:`HttpRangeFile` + ``zipfile``.

    python3 scripts/ota.py --url <OTA链接> --partition boot --out boot/
"""
import argparse
import io
import os
import pathlib
import shutil
import subprocess
import sys
import urllib.request
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from common import ROOT, log, sha256

PAYLOAD_DUMPER = "payload_dumper"
INSTALL_HINT = "pip install git+https://github.com/5ec1cff/payload-dumper"

MAGISKBOOT = {
    "version": "v31.1",
    "url": "https://github.com/topjohnwu/Magisk/releases/download/v31.1/Magisk-v31.1.apk",
    "sha256": "89cefac0a318afa39fb3880c45c87b036c05bc1ebf02a7a715b7f8d7c26ac6e7",
    "member": "lib/x86_64/libmagiskboot.so",
}


def is_url(source):
    return source.startswith(("http://", "https://"))


def _dumper_env():
    """Environment for payload_dumper.

    It uses httpx, which rejects ``socks://`` ALL_PROXY values and bracketed
    IPv6 NO_PROXY entries; drop those so running behind a local proxy works.
    """
    env = dict(os.environ)
    for key in ("ALL_PROXY", "all_proxy"):
        if env.get(key, "").lower().startswith("socks"):
            env.pop(key, None)
    for key in ("NO_PROXY", "no_proxy"):
        value = env.get(key)
        if not value:
            continue
        entries = [item.strip() for item in value.split(",")
                   if item.strip() and not item.strip().startswith("[")]
        if entries:
            env[key] = ",".join(entries)
        else:
            env.pop(key, None)
    return env


class HttpRangeFile(io.RawIOBase):
    """Minimal read-only file over HTTP range requests (works with zipfile)."""

    def __init__(self, url, timeout=300):
        self.url = url
        self.timeout = timeout
        self._position = 0
        request = urllib.request.Request(url, headers={"Range": "bytes=0-0"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            content_range = response.headers.get("Content-Range")
            if content_range and "/" in content_range:
                self._size = int(content_range.rsplit("/", 1)[1])
            else:
                length = response.headers.get("Content-Length")
                if not length:
                    raise RuntimeError("Cannot determine the size of " + url)
                self._size = int(length)

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self._position

    def seek(self, offset, whence=io.SEEK_SET):
        if whence == io.SEEK_SET:
            position = offset
        elif whence == io.SEEK_CUR:
            position = self._position + offset
        elif whence == io.SEEK_END:
            position = self._size + offset
        else:
            raise ValueError("invalid whence")
        if position < 0:
            raise ValueError("negative seek position")
        self._position = position
        return position

    def _fetch(self, start, count):
        end = min(start + count, self._size) - 1
        request = urllib.request.Request(
            self.url, headers={"Range": "bytes=%d-%d" % (start, end)})
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            if start > 0 and response.status != 206:
                raise RuntimeError("Server ignores range requests: " + self.url)
            return response.read()

    def readinto(self, buffer):
        if not buffer:
            return 0
        remaining = self._size - self._position
        if remaining <= 0:
            return 0
        data = self._fetch(self._position, min(len(buffer), remaining))
        buffer[:len(data)] = data
        self._position += len(data)
        return len(data)


def _open_zip(source):
    if is_url(source):
        handle = HttpRangeFile(source)
        return zipfile.ZipFile(handle), handle
    return zipfile.ZipFile(source), None


def _names(source):
    archive, handle = _open_zip(source)
    try:
        return archive.namelist()
    finally:
        archive.close()
        if handle is not None:
            handle.close()


def _extract_member(source, member, target):
    archive, handle = _open_zip(source)
    try:
        with archive.open(member) as src, open(target, "wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 20)
    finally:
        archive.close()
        if handle is not None:
            handle.close()


def extract_boot(source, partition="boot", destination=None):
    """Extract ``<partition>.img`` from a local zip or a remote URL."""
    source = str(source)
    destination = pathlib.Path(destination or (ROOT / ".work" / "ota" / "extract"))
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / (partition + ".img")
    if target.exists():
        target.unlink()

    names = _names(source)
    wanted = partition + ".img"
    direct = sorted((name for name in names
                     if pathlib.PurePosixPath(name).name == wanted), key=len)
    if direct:
        log("extracting %s from %s" % (direct[0], "remote zip" if is_url(source) else source))
        _extract_member(source, direct[0], target)
    else:
        payloads = [name for name in names
                    if pathlib.PurePosixPath(name).name == "payload.bin"]
        if not payloads:
            raise SystemExit("OTA 里既没有 %s 也没有 payload.bin: %s" % (wanted, source))
        binary = shutil.which(PAYLOAD_DUMPER)
        if binary is None:
            raise SystemExit("需要 payload_dumper：%s" % INSTALL_HINT)
        log("%s --partitions %s %s" % (PAYLOAD_DUMPER, partition, source))
        result = subprocess.run([binary, "--out", str(destination),
                                 "--partitions", partition, source],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, env=_dumper_env())
        if result.returncode != 0 or not target.is_file():
            raise SystemExit("payload_dumper 失败 (%d):\n%s"
                             % (result.returncode, (result.stdout or "")[-2000:]))
    log("%s: %d bytes, sha256 %s" % (target.name, target.stat().st_size, sha256(target)))
    return target


def magiskboot():
    cache = ROOT / ".work" / "tools"
    cache.mkdir(parents=True, exist_ok=True)
    binary = cache / "magiskboot"
    if binary.is_file():
        return binary
    apk = cache / ("Magisk-%s.apk" % MAGISKBOOT["version"])
    if not apk.is_file() or sha256(apk) != MAGISKBOOT["sha256"]:
        from common import download
        download(MAGISKBOOT["url"], apk)
    if sha256(apk) != MAGISKBOOT["sha256"]:
        raise SystemExit("Magisk checksum mismatch")
    with zipfile.ZipFile(apk) as archive:
        binary.write_bytes(archive.read(MAGISKBOOT["member"]))
    binary.chmod(0o755)
    return binary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--url", help="远程 OTA 链接")
    source.add_argument("--zip", type=pathlib.Path, help="本地 OTA 包")
    parser.add_argument("--partition", default="boot")
    parser.add_argument("--out", type=pathlib.Path)
    args = parser.parse_args()
    print(extract_boot(args.url or str(args.zip), args.partition, args.out))


if __name__ == "__main__":
    main()
