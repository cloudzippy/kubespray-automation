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
