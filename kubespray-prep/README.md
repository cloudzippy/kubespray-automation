# Three-node Kubespray lab
Use fresh systemd servers with 2 vCPUs and 8 GB each. The 7000 MiB visible RAM check is a lab policy. Supported here are Ubuntu 22.04/24.04, Debian 12/13 and RHEL, Rocky or AlmaLinux 9. Use containerd. Provide working package repositories, SSH, sudo and the ip command. RHEL needs enabled repositories. Use an existing trusted SSH account, verify host keys, and edit the external inventory (both IP fields per host). If using worker1 as controller, configure SSH to itself too.

## Use the verified checkout

Follow [controller setup](../README.md#set-up-the-controller) first. Start in the automation repository root. Keep the version-specific Python environment outside the cache. **Nothing may be written inside $KS**, including inventory, generated assets or local modifications. The resolver refuses a modified cache.

```bash
export AUTOMATION_HOME="$(git rev-parse --show-toplevel)"
export LAB="$HOME/kubespray-cluster"
export PREP="$AUTOMATION_HOME/kubespray-prep"
KS=$(python3 "$AUTOMATION_HOME/scripts/kubespray.py") || exit 1
export KS
export INV="$LAB/inventory/mycluster/hosts.yml"
export PYTHONDONTWRITEBYTECODE=1
source "$LAB/venvs/$(basename "$KS")/bin/activate"
cd "$PREP"
```

For a fresh lab only, create the inventory once. On existing installations set INV to the actual inventory path and skip preparation.

```bash
umask 077
mkdir -p "$LAB/inventory"
if [ ! -e "$LAB/inventory/mycluster" ]; then
  cp -a "$KS/inventory/sample" "$LAB/inventory/mycluster" &&
    cp "$PREP/hosts.yml" "$INV"
fi
vi "$INV"
ansible-playbook -i "$INV" prepare.yml --tags preflight -K
ansible-playbook -i "$INV" prepare.yml -K
```

Omit -K for passwordless sudo. A single -K prompt assumes a common become password. Use per-host Vault secrets if these differ.

Use preflight instead of --check on machines without Python. The full run changes hostnames, installs packages including Chrony (potentially replacing another time daemon), updates /etc/hosts and disables swap. Resolve conflicting DNS/hosts entries first. Review cloud-init hostname persistence and any separate swap units. Reboot when convenient and verify hostname, chronyc tracking and swapon --show before cluster installation. Firewall changes require explicit options below. SELinux stays unchanged. Check downloads separately.

Optional on fresh nodes only, use -e create_kubespray_user=true with the full run to grant passwordless root via sudo to kubespray using ~/.ssh/id_ed25519.pub from the controller. Override with -e public_key_path=/absolute/path/key.pub. Do not enable for an existing account. Verify SSH before switching ansible_user. No automatic rollback. Keep the inventory in your own secured project.

After reviewing the cluster settings, follow the [installation steps](../README.md#install) with the external inventory. Do not rerun this preparation on joined nodes.

## Network checks for one control plane and two workers

From this folder point INV to your real inventory. Do not overwrite an existing inventory with hosts.yml. Set each ip to its RFC1918 address. ansible_host is for management. The Vultr example uses master 10.51.96.3 and workers .4 and .5 on enp8s0. network.yml requires Python 3, iproute2, root or sudo, and either ping or reachable SSH on TCP 22 between peers. Add -K if required. No public IP tests.

    cd "$PREP"
    ansible-playbook -i "$INV" network.yml -e private_interface=enp8s0 -e network_stage=join

Use network.yml on existing or incomplete clusters. prepare.yml is for fresh machines only. It now reports firewalls before preparation and runs network.yml after preparation. Its --tags preflight only inspects prerequisites and firewall state. By default network.yml audits without changing firewall settings. It reports UFW status, systemd service states, nft tables and iptables default policies where available. This does not parse all custom rules or detect Vultr perimeter policy.

Every source tests both peers over private IPs, including both worker directions. Inspect ICMP and TCP 22 separately. Either proves basic reachability. To require ICMP add -e require_ping=true. A blocked pair fails even if your policy intentionally restricts SSH and ICMP. No SSH login is attempted. Fix routing or your test policy instead of opening public ports.

* bootstrap reports unavailable Kubernetes services as PENDING. Closed ports before installation cannot prove firewall readiness.
* join requires both workers to fetch the public cluster-info ConfigMap on TCP 6443 using direct HTTPS. HTTP errors are distinct from timeouts. No TLS verification or credentials are used for this reachability check. kubeadm must still verify identity.
* cluster also requires master to both workers on kubelet TCP 10250.
* auto (default) selects join when the master API manifest exists and bootstrap otherwise. Use explicit cluster after installation.

## Optional firewall changes

Back up existing rules and keep Vultr console access available. Changes persist even if later tests fail. The following commands are alternatives.

    ansible-playbook -i "$INV" network.yml -e private_interface=enp8s0 -e firewall_mode=configure -e network_stage=join

Configure requires active UFW on all three nodes. SSH, WireGuard, public interface policy and forwarding are unchanged.

| Firewall profile | Private inbound traffic |
|---|---|
| All profiles | Workers to API TCP 6443 and control plane to worker kubelets TCP 10250 |
| `vxlan` (default) | UDP 4789 from each of the other two node IPs |
| `bird` with `calico_ipip_mode=Never` (default mode) | TCP 179 from both peers |
| `bird` with `Always` or `CrossSubnet` | TCP 179 plus IPv4 protocol 4 from both peers via the UFW before.rules input block |
| `none` | No additional Calico rules |

Audit is the default. For active UFW, choose one profile using e.g. `-e firewall_mode=configure -e calico_backend=vxlan`. The profile only configures firewall inputs. Match the actual CNI settings. The lab option `calico_backend` defaults to the inventory's Kubespray `calico_network_backend`, then to `vxlan`. For BGP and IPIP together, use `-e calico_backend=bird -e calico_ipip_mode=CrossSubnet` in one run. The old `bgp` and `ipip` profile names are invalid. Only `bird` uses the IPIP setting. Profiles are additive. Switching to none does not remove previous rules. Only the route-validated private NIC and individual peer addresses are targeted. Confirm the selected NIC is private before applying.

Save the original rules and retain console access. To roll back, compare `ufw status numbered` with the baseline and delete only the new entries in descending order. IPIP uses the standard Ubuntu loopback rule as an insertion anchor and requires iptables-restore. Remove only the KUBESPRAY CALICO IPIP block from /etc/ufw/before.rules or restore the backup if no other edits occurred. Validate with `sudo iptables-restore --test /etc/ufw/before.rules` before `sudo ufw reload`. Check SSH, VPN, cross-node pod traffic and DNS from a disposable lab. A UFW reload can affect other firewall managers. Earlier drops or denied forwarding may still prevent pod traffic.

Calico cautions against competing firewall managers. If choosing disable, FIRST verify equivalent protection on every public IPv4 and IPv6 interface including workers. Test restricted SSH and VPN access, block public Kubernetes ports and confirm VPC isolation. The flag is your confirmation, not an automated perimeter check.

    ansible-playbook -i "$INV" network.yml -e private_interface=enp8s0 -e firewall_mode=disable -e external_firewall_verified=true -e network_stage=join

Disable runs ufw --force disable on active UFW or stops and disables active firewalld. Inactive managers are skipped. Mixed active managers on one host or active standalone firewall services require manual review. No blanket iptables/nft flush. To restore use ufw enable or systemctl enable --now firewalld only after reviewing SSH access and prior service state. Recheck VPN and worker connectivity.

    ansible-playbook -i "$INV" network.yml -e private_interface=enp8s0 -e network_stage=cluster

References
https://kubernetes.io/docs/reference/networking/ports-and-protocols/
https://docs.tigera.io/calico/latest/getting-started/kubernetes/requirements
