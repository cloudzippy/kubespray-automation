# Working on kubespray-automation

Use this guide for both review and implementation. Read the root README and the relevant playbooks before changing behavior. Check the active branch, current diff, and any narrower instructions. Preserve unrelated changes. Keep review-only requests read-only.

## Repository map

- `kubespray-prep/` prepares fresh machines. `network.yml` also diagnoses partially installed clusters. The current lab guard requires one control plane and exactly two workers. Follow the native Kubespray workflow for larger inventories until that guard and the dependent logic have tests for additional topologies.
- `access/` deploys HAProxy for administrators. Read its README for WireGuard setup, firewall ownership and manual gateway failover.
- `scripts/kubespray.py` fetches the external source pinned by KUBESPRAY_VERSION and KUBESPRAY_COMMIT into a private cache. Treat its contents as read-only. Keep customizations in this repository. Use VERSIONING.md when changing the pin or preparing a release.

## Review workflow

1. Identify the requested scope and base commit. For a branch diff, inspect the merge base and changed files, then trace inventory, playbook, role, template and probe behavior end to end.
2. Prioritize data loss, credential disclosure, unexpected public access, operator lockout, quorum loss and broken installs. Review reruns after partial failure, behavior on existing hosts, idempotence, and recovery after a failed task.
3. For each finding give severity, file and line, trigger, impact, evidence, remediation and a regression check. Distinguish observed failures from risks. If nothing is wrong, say what remains untested.
4. For implementation, fix the smallest complete path, include tests and update the corresponding commands and diagrams. Summarize what changed, what ran and what still needs a live environment.

## Operational boundaries

- Use example addresses and inventory placeholders. Keep real inventories, Vault secrets, private keys, admin.conf, kubeconfigs, facts caches and backups outside Git. Avoid logging sensitive variables.
- Default to firewall audit. Keep disable explicitly gated by operator confirmation of external protection. Test allow and deny behavior, both peer directions and the distinction between bootstrap, join and cluster stages. Never silently skip readiness checks or weaken TLS verification to make an install pass.
- Keep internal traffic on private IPs. Check worker-to-API 6443, control-plane-to-kubelet 10250, and role-specific etcd and CNI paths. A TCP check does not prove Kubernetes readiness.
- Preserve HAProxy TLS passthrough on 8443, WireGuard-only binding in VPN mode and individual trusted /32 sources. Keep public backend 6443 closed. Verify backend certificate names, failover and recovery paths.
- Use disposable test systems for changes to firewalls, SSH, VPN, routing, accounts and storage. Never run preparation, node removal, reset, cluster upgrade or release publication as a side effect of a review. For authorized live changes verify target context, backup, recovery access and maintenance scope first.

## Checks from the repository root

Activate the environment installed from the pinned requirements. Use sample inventory only for offline validation.

```bash
python3 -m unittest discover -s tests -v
python3 scripts/kubespray.py --offline
python3 scripts/version.py
python3 -m py_compile kubespray-prep/probe.py scripts/version.py
ansible-inventory -i kubespray-prep/hosts.yml --graph
ansible-playbook -i kubespray-prep/hosts.yml kubespray-prep/prepare.yml --syntax-check
ansible-playbook -i kubespray-prep/hosts.yml kubespray-prep/network.yml --syntax-check
for inventory in access/*.example.yml; do
  ansible-playbook -i "$inventory" access/deploy.yml --syntax-check || break
done
git diff --check
git diff --cached --check
```

For changes to task behavior add focused positive and negative tests. In a disposable lab test a fresh run, a second run, failed peer connectivity, absent services during bootstrap and wrong routes. For HAProxy render both modes, reject broad CIDRs, run haproxy -c and verify an authenticated request through each gateway. For lifecycle changes test node drain and disruption budgets, API failover, etcd quorum and restoration. Report skipped checks. Never claim live validation from syntax checks alone.

## Local static and security checks

Use a Python 3.12 environment with Git and a Go toolchain available for Gitleaks. Install the hooks once per clone. The initial hook environments need network access. Run from the repository root before opening a PR.

```bash
pip install pre-commit && pre-commit install
pre-commit run --all-files
```

- Gitleaks checks a private temporary snapshot of the Git index, including unchanged tracked files. Stage intended edits before the final check. It does not scan history.
- Ruff enforces E, F, W, B and UP except E501 (line length). Bandit gates medium and high severity findings under scripts/ and kubespray-prep/. Review subprocess calls manually, including low severity warnings.
- Use the repository yamllint settings and production Ansible lint profile. Keep the hook's Ansible version aligned with the verified Kubespray requirements when updating the pin.
- Zizmor checks GitHub Actions offline. Pin actions to complete release commit SHAs and keep version comments current. Dependabot reviews action pins weekly with a seven-day cooldown for version updates. The separate Monday 03:17 UTC dependency audit can also be started manually.

### Accepted security exception

**B323** applies only to the anonymous cluster-info discovery request in `kubespray-prep/probe.py`. It deliberately skips certificate verification for reachability before cluster trust is established. It sends no credentials and does not establish server identity. Never reuse that context for authentication, kubeadm trust decisions or kubectl. Keep the suppression on the single context creation line.

### Quarterly hook maintenance

Run `pre-commit autoupdate` quarterly in a dedicated pull request. Review release notes for each hook, check the resulting pins and confirm the Ansible dependency still matches Kubespray. Re-run all repository checks and `pre-commit run --all-files`. Inspect the token-scoped online zizmor results in CI before merging. The local zizmor hook stays offline and needs no token.
