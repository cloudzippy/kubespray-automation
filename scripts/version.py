"""Check the cached Kubespray source and optionally tag a clean local release."""
import argparse
import re
import subprocess

from kubespray import ROOT, cache_dir, pins, resolve


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", help="positive automation revision, e.g. 1")
    parser.add_argument("--create-local-tag", action="store_true")
    args = parser.parse_args()
    version, pin = pins()
    resolve(cache_dir(), version, pin, offline=True)
    print(f"Kubespray {version} at {pin}")
    if args.revision is None:
        require(not args.create_local_tag, "Supply --revision for a release")
        return
    require(re.fullmatch(r"[1-9][0-9]*", args.revision), "Expected a positive revision")
    tag = f"kubespray-{version}-r{args.revision}"
    require(not git("tag", "--list", tag), f"Tag {tag} already exists")
    print(tag)
    if args.create_local_tag:
        require(git("branch", "--show-current") == "main", "Release from main only")
        require(not git("status", "--porcelain"), "Release from a clean checkout")
        require(git("rev-parse", "HEAD") == git("rev-parse", "refs/remotes/origin/main"),
                "Fetch and synchronize main first")
        git("tag", "-a", tag, "-m", f"{tag} using upstream {pin}", "HEAD")
        print("Created local annotated tag. No remote changes.")


if __name__ == "__main__":
    main()
