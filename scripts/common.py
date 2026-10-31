"""Shared helpers for the OnePlus 8 Pro kernel workflow.

Everything is stdlib only; downloads go through ``curl`` so the HTTPS proxy of
the runner (HTTPS_PROXY) is honoured automatically.
"""
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]


def log(message=""):
    print(message, flush=True)


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(*args, cwd=None, env=None, quiet=False):
    command = [str(item) for item in args]
    if not quiet:
        log("+ " + " ".join(command))
    subprocess.run(command, cwd=cwd, env=env, check=True)


def download(url, destination, retries=6):
    """Download ``url`` to ``destination`` with resume and retries."""
    destination = pathlib.Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, retries + 1):
        code = subprocess.call([
            "curl", "-L", "-sS", "--fail", "--retry", "3", "--retry-delay", "3",
            "--connect-timeout", "30", "-C", "-", "-o", str(destination), url,
        ])
        if code == 0:
            log("downloaded %s (%d bytes)" % (destination.name, destination.stat().st_size))
            return destination
        log("download attempt %d/%d failed (exit %d): %s" % (attempt, retries, code, url))
        time.sleep(5 * attempt)
    raise RuntimeError("Unable to download: " + url)


def fetch_source(repository, commit, destination):
    """Fetch a pinned GitHub tree as tarball (no .git, no history)."""
    destination = pathlib.Path(destination)
    marker = destination / ".source-commit"
    if marker.is_file() and marker.read_text(encoding="utf-8").strip() == commit:
        log("source cached: %s @ %s" % (destination, commit[:12]))
        return destination
    archive = ROOT / ".work" / "dl" / (repository.replace("/", "_") + "-" + commit + ".tar.gz")
    if not archive.is_file() or archive.stat().st_size == 0:
        download("https://codeload.github.com/%s/tar.gz/%s" % (repository, commit), archive)
    staging = destination.parent / (destination.name + ".extract")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    run("tar", "-xzf", archive, "-C", staging, "--strip-components=1")
    shutil.rmtree(destination, ignore_errors=True)
    staging.rename(destination)
    marker.write_text(commit + "\n", encoding="utf-8")
    log("source ready: %s @ %s" % (destination, commit[:12]))
    return destination


def apply_patch(patch, cwd):
    """Apply a patch once; safe when the tree is already patched."""
    forward = subprocess.run(["git", "apply", "--check", str(patch)], cwd=cwd,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if forward.returncode == 0:
        run("git", "apply", str(patch), cwd=cwd)
        return "applied"
    reverse = subprocess.run(["git", "apply", "--reverse", "--check", str(patch)], cwd=cwd,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if reverse.returncode == 0:
        log("patch already applied: " + patch.name)
        return "already-applied"
    raise RuntimeError("Patch does not apply: %s\n%s" % (patch, forward.stderr.decode(errors="replace")))


def save_json(path, data):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_json(path):
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def env_flag(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")
