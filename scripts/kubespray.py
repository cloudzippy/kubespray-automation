"""Resolve a verified, per-user Kubespray checkout on Linux. Python standard library only."""
import argparse
import fcntl
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = "https://github.com/kubernetes-sigs/kubespray.git"


def pins():
    version, sha = ((ROOT / ("KUBESPRAY_" + name)).read_text().strip()
                    for name in ("VERSION", "COMMIT"))
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", version) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("Expected a vX.Y.Z tag and full lowercase Git commit SHA")
    return version, sha


def git(path, *args):
    return subprocess.check_output(
        ["git", "--no-replace-objects", "-c", "core.hooksPath=/dev/null", *args],
        cwd=path, text=True).strip()


def verify(path, version, sha):
    if path.is_symlink() or not (path / ".git").is_dir():
        raise ValueError(f"Invalid checkout at {path}")
    if git(path, "rev-parse", "HEAD") != sha or git(
            path, "rev-parse", f"refs/tags/{version}^{{commit}}") != sha:
        raise ValueError(f"Unexpected revision at {path}")
    git(path, "fsck", "--no-dangling", "--no-progress")
    if git(path, "status", "--porcelain", "--ignored", "--untracked-files=all"):
        raise ValueError(f"Modified cache at {path}. Inspect and move it aside before retrying.")
    for name in ("requirements.txt", "cluster.yml", "inventory/sample"):
        if not (path / name).exists():
            raise ValueError(f"Missing {name} in {path}")


def resolve(cache, version, sha, offline=False):
    cache = cache.expanduser().absolute()
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    if cache.is_symlink() or cache.stat().st_uid != os.getuid() or cache.stat().st_mode & 0o022:
        raise ValueError("Use a personal cache directory that others cannot write to")
    key = f"{version}-{sha}"
    dest = cache / key
    ref = f"refs/tags/{version}"
    with (cache / (key + ".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if dest.exists() or dest.is_symlink():
            verify(dest, version, sha)
        elif offline:
            raise ValueError(f"Offline cache miss for {key}")
        else:
            with tempfile.TemporaryDirectory(dir=cache) as tmp:
                path = Path(tmp) / "source"
                path.mkdir()
                git(path, "init", "-q")
                git(path, "fetch", "--quiet", "--depth=1", "--no-tags", UPSTREAM, f"{ref}:{ref}")
                if git(path, "rev-parse", ref + "^{commit}") != sha:
                    raise ValueError(f"Upstream {version} does not match KUBESPRAY_COMMIT")
                git(path, "checkout", "--quiet", "--detach", sha)
                verify(path, version, sha)
                path.rename(dest)
    return dest


def cache_dir():
    return Path(os.environ.get("KUBESPRAY_CACHE", "~/.cache/kubespray-automation"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="require an existing verified checkout")
    args = parser.parse_args()
    try:
        print(resolve(cache_dir(), *pins(), offline=args.offline))
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"Kubespray: {error}")
