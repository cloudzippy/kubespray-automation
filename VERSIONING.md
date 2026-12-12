# Kubespray pins and automation releases

The superproject records the exact upstream commit as a Git submodule at `vendor/kubespray`. `KUBESPRAY_VERSION` names the corresponding upstream tag. The submodule keeps upstream history and files separate from our playbooks. Recursive checkout needs access to GitHub. GitHub source ZIP downloads omit submodule contents.

| Identifier | Example | Scope |
|---|---|---|
| Kubespray tag | v2.32.0 | Upstream playbooks and Python requirements |
| Automation tag | kubespray-v2.32.0-r1 | First released automation revision using that pin |
| Next wrapper change | kubespray-v2.32.0-r2 | Same upstream version, newer automation |
| Kubernetes version | Inventory kube_version | Cluster software, independently validated against Kubespray |

## Reproduce a release

Use an existing published tag in place of the example. To inspect an unreleased branch, clone that branch instead.

```bash
git clone --recurse-submodules --branch kubespray-v2.32.0-r1 https://github.com/cloudzippy/kubespray-automation.git
cd kubespray-automation
python3 scripts/version.py
```

For an existing checkout, after switching branches run `git submodule update --init --checkout -- vendor/kubespray`. If a shallow checkout lacks the upstream tag, run `git -C vendor/kubespray fetch origin "refs/tags/$(cat KUBESPRAY_VERSION):refs/tags/$(cat KUBESPRAY_VERSION)"`. Resolve conflicts manually. Never force-move a published tag.

## Update the upstream dependency

Use a clean feature branch. Read the upstream release notes and compare the sample inventory, supported Kubernetes versions, OS support, Python and Ansible requirements, CNI and upgrade behavior. Choose the next compatible release. Never use a floating branch or submodule update --remote.

```bash
read -r -p 'Reviewed upstream tag (vX.Y.Z): ' NEXT
git -C vendor/kubespray fetch origin "refs/tags/$NEXT:refs/tags/$NEXT"
git -C vendor/kubespray rev-parse "refs/tags/$NEXT^{commit}"
```

Confirm the printed commit against the official release before continuing. Stop on any error. Update pinned documentation links and test the new requirements in a clean environment.

```bash
git -C vendor/kubespray switch --detach "refs/tags/$NEXT"
printf '%s\n' "$NEXT" > KUBESPRAY_VERSION
git add vendor/kubespray KUBESPRAY_VERSION
git diff --cached --submodule=short
git commit -m "Pin Kubespray $NEXT"
python3 scripts/version.py
```

The checker reads the committed gitlink. Run it after committing the pin. Run AGENTS.md checks and disposable installation, rerun and upgrade tests before merging. Updating this dependency does not upgrade any cluster.

## Publish an automation release

After review, testing and merge, fetch main and existing tags. Choose the next unused positive revision starting at 1 for each Kubespray tag. Preview and create separately.

```bash
git switch main
git pull --ff-only origin main
git fetch origin --tags
git submodule update --init --checkout -- vendor/kubespray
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
