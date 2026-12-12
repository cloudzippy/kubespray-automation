"""Check the committed Kubespray gitlink and optionally tag a clean local release."""
import argparse
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SUB = "vendor/kubespray"
URL = "https://github.com/kubernetes-sigs/kubespray.git"


def git(*args, sub=False):
    return subprocess.check_output(["git", *args], cwd=ROOT / SUB if sub else ROOT,
                                   text=True).strip()


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", help="positive automation revision, e.g. 1")
    parser.add_argument("--create-local-tag", action="store_true")
    args = parser.parse_args()
    version = (ROOT / "KUBESPRAY_VERSION").read_text().strip()
    require(re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", version), "Invalid Kubespray version")
    require(git("config", "-f", ".gitmodules", "--get", f"submodule.{SUB}.url") == URL,
            "Unexpected upstream URL")
    entry = git("ls-tree", "HEAD", "--", SUB).split()
    require(entry[:2] == ["160000", "commit"], "Missing committed Kubespray submodule")
    require((ROOT / SUB / ".git").exists(), "Run git submodule update --init --checkout")
    pin = entry[2]
    require(git("rev-parse", "HEAD", sub=True) == pin, "Checkout differs from committed pin")
    require(git("rev-parse", "--verify", f"refs/tags/{version}^{{commit}}", sub=True) == pin,
            "Upstream tag does not match committed pin")
    require(not git("status", "--porcelain", sub=True), "Upstream checkout contains local changes")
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
