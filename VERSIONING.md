# Kubespray pins and automation releases

The dependency manager reads [KUBESPRAY_VERSION](KUBESPRAY_VERSION) and [KUBESPRAY_COMMIT](KUBESPRAY_COMMIT). The repository contains our automation and two pins. A standard clone is sufficient. Git fetches the exact official tag on first use and checks its full commit before checkout. No floating latest branch is used.

| Identifier | Example | Scope |
|---|---|---|
| Kubespray tag | v2.32.0 | Upstream playbooks and Python requirements |
| Automation tag | kubespray-v2.32.0-r1 | First released automation revision using that pin |
| Next wrapper change | kubespray-v2.32.0-r2 | Same upstream version, newer automation |
| Kubernetes version | Inventory kube_version | Cluster software, independently validated against Kubespray |

## Cache and offline use

```bash
# Run from the automation repository root
KS=$(python3 scripts/kubespray.py) || exit 1
export KS
python3 scripts/kubespray.py --offline
python3 scripts/version.py
```

The resolver prints the absolute checkout path on stdout. Override the default `~/.cache/kubespray-automation` with `KUBESPRAY_CACHE` before running. Use a trusted local directory owned by the invoking user and not writable by others. Each tag and commit pair gets its own directory. A per-pin file lock and same-filesystem rename prevent partial concurrent downloads. Every reuse checks Git objects, HEAD, tag, source layout and working tree including ignored files. A cache hit needs no upstream connection. The local machine and its Git configuration must be trusted.

If the cache is dirty, stop jobs using that pin, inspect the changes and move the affected checkout outside the cache before retrying. No automatic deletion occurs. Keep inventory, virtual environments and generated outputs elsewhere. Use a separate environment per pin as shown in the README. Never place secrets in the checkout.

Offline mode requires prewarmed source. Python wheels, OS packages, images and Kubernetes binaries need their own mirrors or offline bundle. To reproduce a published release, check out its automation tag and rerun the controller setup. With older submodule-based checkouts, use a fresh clone and retain your old inventory securely.

## Update the upstream dependency

Bump the ansible-lint hook’s `ansible==X.Y.Z` in `.pre-commit-config.yaml` together with the Kubespray pin to match the new requirements.txt. Warm the cache and run `python3 -m unittest discover -s tests -p test_versions.py -v` before committing. A missing cache skips this comparison locally and fails it in CI.

Use a clean feature branch. Read the official release notes, compare requirements and supported Kubernetes versions, and verify the exact release commit on the official repository. For an annotated tag use the peeled commit, not the tag object.

```bash
read -r -p 'Reviewed upstream tag (vX.Y.Z): ' NEXT
git ls-remote https://github.com/kubernetes-sigs/kubespray.git "refs/tags/$NEXT" "refs/tags/$NEXT^{}"
```

After verifying the commit independently, set both pins. Stop if validation fails.

```bash
read -r -p 'Verified 40-character commit: ' SHA
printf '%s\n' "$NEXT" > KUBESPRAY_VERSION
printf '%s\n' "$SHA" > KUBESPRAY_COMMIT
python3 scripts/kubespray.py
python3 scripts/version.py
git diff -- KUBESPRAY_VERSION KUBESPRAY_COMMIT
```

Update versioned documentation links, build a fresh virtual environment and run the checks in AGENTS.md. Exercise a disposable install, rerun and upgrade before release. Commit both pins together. Changing the dependency does not upgrade a live cluster.

## Publish an automation release

After review, testing and merge, fetch main and existing tags. Choose the next unused positive revision starting at 1 for each Kubespray tag. Preview and create separately.

```bash
git switch main
git pull --ff-only origin main
git fetch origin --tags
python3 scripts/kubespray.py
git tag --list "kubespray-$(cat KUBESPRAY_VERSION)-r*"
REV=1
python3 scripts/version.py --revision "$REV"
```

Only after the preview and release checks succeed, create an annotated tag locally. Inspect it before explicitly publishing that one tag.

```bash
python3 scripts/version.py --revision "$REV" --create-local-tag
TAG="kubespray-$(cat KUBESPRAY_VERSION)-r$REV"
git show --no-patch "$TAG"
```

Publish with `git push origin "refs/tags/$TAG"`. Do not reuse a failed or previously published revision. Record the automation tag, upstream commit, supported Kubernetes versions, test results and migration steps in release notes. Returning to a previous automation tag only restores code. Cluster recovery is a separate operation.
