# Kubespray automation

[Kubespray pin](KUBESPRAY_VERSION) · [Dependency manager](scripts/kubespray.py) · [Release and upgrade policy](VERSIONING.md) · [Shared Codex and Claude guide](AGENTS.md)

> [!IMPORTANT]
> **All IP addresses, network ranges, DNS names, interfaces and usernames are examples. Replace them with your actual values before running any commands.** Check the inventories, firewall rules, VPN routes, certificate names and kubeconfig.

[HAProxy and WireGuard guide](access/README.md) · [Ansible deployment](access/deploy.yml) · [Gateway examples](access/)

Prepare three Linux hosts, diagnose private network connectivity and operate Kubernetes with Kubespray. The preparation scripts run from an Ansible controller. Kubespray installs Kubernetes and manages node membership and upgrades.

[Preparation flow](#preparation-flow) · [Single control plane](#single-control-plane) · [High availability](#high-availability) · [Install](#install) · [Add a worker](#add-a-worker) · [Remove a worker](#remove-a-worker) · [Upgrade](#upgrade) · [Troubleshooting](#troubleshooting)

| What you want to do | Where to start |
|---|---|
| Build a fresh three-node lab | [Set up the controller](#set-up-the-controller), then follow the single control plane path |
| Diagnose a worker join timeout | [Run network checks](#run-network-checks) on the existing inventory |
| Build a larger or HA cluster | [High availability](#high-availability) and the shared [installation steps](#install) |
| Change a running cluster | [Add](#add-a-worker), [remove](#remove-a-worker) or [upgrade](#upgrade) |

> [!IMPORTANT]
> The bundled `prepare.yml` and `network.yml` require **one control plane and exactly two workers**. Only use `prepare.yml` on fresh servers. Larger topologies use Kubespray directly after equivalent OS preparation. Do not run the lab playbooks against a reduced subset of a larger cluster.

## Preparation flow

```mermaid
flowchart TD
    A["prepare.yml"] --> B["Inspect firewall, OS, sudo, IPs and resources"]
    B --> C{"Preflight passed?"}
    C -->|No| D["Stop and correct the reported host"]
    C -->|Yes| E{"Preflight only?"}
    E -->|Yes| F["Review report"]
    E -->|No| G["Install OS packages and configure SSH, time, hostnames and swap"]
    G --> H["network.yml"]
    I["Existing three-node inventory"] --> H
    H --> J["Verify private source IPs and routes"]
    J --> K{"Firewall mode"}
    K -->|audit| L["Leave policies unchanged"]
    K -->|configure| M["Add scoped UFW rules"]
    K -->|disable| N["Require perimeter confirmation"]
    L --> O["Probe all six peer directions"]
    M --> O
    N --> O
    O --> P{"Required checks passed?"}
    P -->|No| Q["Inspect failed path and retry checks"]
    P -->|Yes| R["Operator runs Kubespray separately"]
```

| Package file | Function |
|---|---|
| `hosts.yml` | Example inventory. Replace the addresses and SSH user before running. |
| `prepare.yml` | Checks the lab sizing, bootstraps Python and packages, updates hostnames and local resolution, configures time sync and disables swap. |
| `audit.yml` | Reports UFW, service state, nftables tables and iptables default policies where available. |
| `network.yml` and `probe.py` | Validate private routes and run peer checks from each machine. |

## Set up the controller

Use an Ubuntu 24.04 management machine with Git, Python 3, python3-venv and SSH access to every node. Use a normal Git clone. Run these commands from the automation repository root in Bash. The first run downloads the pinned Kubespray tag and checks its commit. Later runs validate the local copy before reuse. Keep this shell open.

```bash
export AUTOMATION_HOME="$(git rev-parse --show-toplevel)"
cd "$AUTOMATION_HOME"
export LAB="$HOME/kubespray-cluster"
export PREP="$AUTOMATION_HOME/kubespray-prep"
umask 077
mkdir -p "$LAB/inventory"
KS=$(python3 scripts/kubespray.py) || exit 1
export KS
export KS_VENV="$LAB/venvs/$(basename "$KS")"
export PYTHONDONTWRITEBYTECODE=1
cd "$KS"
python3 -m venv "$KS_VENV"
source "$KS_VENV/bin/activate"
python -m pip install -r requirements.txt
python -m pip check
ansible --version
```

Run the Python environment setup once per pin. On subsequent sessions resolve KS and KS_VENV as above, activate the existing environment and skip installation. See [cache settings and offline use](VERSIONING.md). Keep generated files out of the source cache.

Stop if the pin check fails. Keep live inventories and credentials outside the repository. For an existing cluster, set INV to the real absolute inventory path and skip sample copying. Load the SSH key into your agent and verify host keys. Add `-K` when sudo needs a password. Run access playbooks from `$AUTOMATION_HOME` and Kubespray playbooks from `$KS`.

**Node prerequisites** — unique hostnames, stable private addresses, synchronized clocks, working package repositories, unrestricted access to required images or a configured mirror, and non-overlapping node, pod, service and VPN networks. The lab checks at least 2 CPUs and 7,000 MiB visible RAM per machine. Its OS allowlist covers Ubuntu 22.04/24.04, Debian 12/13 and RHEL, Rocky or AlmaLinux 9.

## Single control plane

One host runs the API server, scheduler, controllers and the only etcd member. If it fails, existing pods may continue running, but scheduling and cluster administration stop until recovery.

```mermaid
flowchart TD
    A["Administrator laptop"] -->|"WireGuard UDP 51820"| V["WireGuard + HAProxy · 8443"]
    subgraph LAN["Private network 10.51.96.0/20"]
        V -->|"Private TCP 6443"| C["cp1 · API and etcd · 10.51.96.3"]
        W1["worker1 · 10.51.96.4"] -->|"TCP 6443"| C
        W2["worker2 · 10.51.96.5"] -->|"TCP 6443"| C
        W1 <-->|"Pod network"| W2
    end
    C -->|"TCP 10250"| W1
    C -->|"TCP 10250"| W2
```

For the three-node lab, use the bundled inventory. Edit both `ansible_host` and `ip` for each machine and set the existing sudo user. The diagram uses illustrative names. Keep the original inventory names on existing nodes.

```bash
cd "$KS"
export INV="$LAB/inventory/mycluster/hosts.yml"
cp -aT --no-clobber inventory/sample "$LAB/inventory/mycluster"
cp -n "$PREP/hosts.yml" "$INV"
vi "$INV"
ansible-inventory -i "$INV" --graph
ansible-playbook -i "$INV" "$PREP/prepare.yml" --tags preflight
ansible-playbook -i "$INV" "$PREP/prepare.yml" -e network_stage=bootstrap
```

Review firewall policy before [installation](#install). A third or later worker can join through the [worker procedure](#add-a-worker). Beyond two workers, use Kubespray and direct connectivity tests.

## Run network checks

**Known limit** — the private route probe and HAProxy backend validation require RFC1918 IPv4. Carrier-grade NAT space (100.64.0.0/10) and IPv6 are unsupported.

For a partially installed lab, run from the Kubespray checkout with the current inventory. Replace `enp8s0` with the private NIC, or use `auto` to infer it from peer routes.

```bash
cd "$KS"
export INV="$LAB/inventory/mycluster/hosts.yml"
ansible-playbook -i "$INV" "$PREP/network.yml" \
  -e private_interface=enp8s0 -e firewall_mode=audit -e network_stage=join
```

| Stage | Required checks |
|---|---|
| `bootstrap` | Every directed peer pair must pass ICMP or TCP 22. Unavailable Kubernetes services are marked PENDING. |
| `join` | Also requires both workers to fetch the public cluster-info ConfigMap from the private API on TCP 6443. |
| `cluster` | Also requires control plane to each kubelet on TCP 10250. |
| `auto` | Chooses join if the API manifest exists on the master, otherwise bootstrap. |

Use `-e require_ping=true` to require ICMP. The discovery probe uses no credentials and skips TLS verification for diagnostics. Confirm identity and authorization with kubectl. These checks do not validate the pod overlay or every firewall rule.

**Optional UFW changes**

| Firewall profile | Private inbound traffic |
|---|---|
| All profiles | Workers to API TCP 6443 and control plane to worker kubelets TCP 10250 |
| `vxlan` (default) | UDP 4789 from each of the other two node IPs |
| `bird` with `calico_ipip_mode=Never` (default mode) | TCP 179 from both peers |
| `bird` with `Always` or `CrossSubnet` | TCP 179 plus IPv4 protocol 4 from both peers via the UFW before.rules input block |
| `none` | No additional Calico rules |

Audit is the default. For active UFW, choose one profile using e.g. `-e firewall_mode=configure -e calico_backend=vxlan`. The profile only configures firewall inputs. Match the actual CNI settings. The lab option `calico_backend` defaults to the inventory's Kubespray `calico_network_backend`, then to `vxlan`. For BGP and IPIP together, use `-e calico_backend=bird -e calico_ipip_mode=CrossSubnet` in one run. The old `bgp` and `ipip` profile names are invalid. Only `bird` uses the IPIP setting. Profiles are additive. Switching to none does not remove previous rules. Only the route-validated private NIC and individual peer addresses are targeted. Confirm the selected NIC is private before applying.

Save the original rules and retain console access. To roll back, compare `ufw status numbered` with the baseline and delete only the new entries in descending order. IPIP uses the standard Ubuntu loopback rule as an insertion anchor and requires iptables-restore. Remove only the KUBESPRAY CALICO IPIP block from /etc/ufw/before.rules or restore the backup if no other edits occurred. Validate with `sudo iptables-restore --test /etc/ufw/before.rules` before `sudo ufw reload`. Check SSH, VPN, cross-node pod traffic and DNS from a disposable lab. A UFW reload can affect other firewall managers. Earlier drops or denied forwarding may still prevent pod traffic.

The following command uses VXLAN on hosts with active UFW. It leaves public access, SSH, WireGuard and forwarding unchanged.

```bash
ansible-playbook -i "$INV" "$PREP/network.yml" \
  -e private_interface=enp8s0 -e firewall_mode=configure -e network_stage=join
```

> [!WARNING]
> Calico can conflict with host firewall managers. If disabling active UFW or firewalld, verify equivalent external protection on every public IPv4 and IPv6 interface, working SSH and VPN access, and console recovery first. The acknowledgement flag is an operator assertion. No cloud firewall is created. Rules persist even if later tests fail.

Only after those checks, the alternative is `-e firewall_mode=disable -e external_firewall_verified=true` in place of `-e firewall_mode=configure`. Review standalone firewall services manually. See the [preparation guide](kubespray-prep/README.md) for rollback notes.

## High availability

Use three control plane hosts with three etcd members and at least two workers. Three healthy etcd members tolerate one member failure. Spread them across failure domains with reliable low-latency links. An HA API also needs resilient administrator access and a redundant endpoint.

```mermaid
flowchart TD
    A["Administrator via VPN or trusted IP"] --> LB["Two HAProxy gateways · select either on 8443"]
    LB --> C1["cp1 · API + etcd 1"]
    LB --> C2["cp2 · API + etcd 2"]
    LB --> C3["cp3 · API + etcd 3"]
    C1 <-->|"etcd 2380"| C2
    C2 <-->|"etcd 2380"| C3
    C1 <-->|"etcd 2380"| C3
    W1["worker1"] --> P["Local API proxy on each worker"]
    W2["worker2"] --> P
    W3["worker3"] --> P
    P --> C1
    P --> C2
    P --> C3
```

This example keeps Kubespray's local worker API proxies. Each HAProxy gateway forwards administrator connections to all three private API backends. The diagram groups the gateways for clarity. Client failover between them is manual unless you provision a redundant frontend.

For a **new HA installation**, run the following instead of the lab setup. Prepare the OS on every host first. Use the same supported OS across nodes, install Python and SSH, configure time sync, disable swap and verify private routing. Use unique names and replace the example addresses.

```bash
cd "$KS"
cp -aT --no-clobber inventory/sample "$LAB/inventory/ha"
export INV="$LAB/inventory/ha/hosts.yml"
vi "$INV"
```

```yaml
all:
  vars:
    ansible_user: ubuntu
  hosts:
    cp1: {ansible_host: 10.51.96.11, ip: 10.51.96.11, access_ip: 10.51.96.11, etcd_member_name: etcd1}
    cp2: {ansible_host: 10.51.96.12, ip: 10.51.96.12, access_ip: 10.51.96.12, etcd_member_name: etcd2}
    cp3: {ansible_host: 10.51.96.13, ip: 10.51.96.13, access_ip: 10.51.96.13, etcd_member_name: etcd3}
    worker1: {ansible_host: 10.51.96.21, ip: 10.51.96.21, access_ip: 10.51.96.21}
    worker2: {ansible_host: 10.51.96.22, ip: 10.51.96.22, access_ip: 10.51.96.22}
    worker3: {ansible_host: 10.51.96.23, ip: 10.51.96.23, access_ip: 10.51.96.23}
  children:
    kube_control_plane:
      hosts: {cp1: {}, cp2: {}, cp3: {}}
    etcd:
      hosts: {cp1: {}, cp2: {}, cp3: {}}
    kube_node:
      hosts: {worker1: {}, worker2: {}, worker3: {}}
    k8s_cluster:
      children: {kube_control_plane: {}, kube_node: {}}
```

In `$LAB/inventory/ha/group_vars/k8s_cluster/k8s-cluster.yml`, update the existing SAN list before installation. Choose a shared TLS name for all API servers. With an explicit kubectl TLS server name, the connection can use the gateway IP directly.

```yaml
supplementary_addresses_in_ssl_keys:
  - "api.k8s.example.com"
```

The SAN list enables certificate validation. It does not deploy HAProxy. Apply the same certificate planning to a new single-control-plane cluster, or use an existing verified private IP SAN.

## HAProxy administrator access

Install Kubernetes first, then run the [Ansible HAProxy role](access/README.md#deploy). The gateway listens on TCP 8443 and passes TLS to private TCP 6443. Internal Kubernetes discovery stays on the private network.

| Access path | One control plane | Three control planes |
|---|---|---|
| [WireGuard VPN](access/README.md#wireguard) | [One gateway](access/single.example.yml) on the existing VPN host | [Two independent gateways](access/ha.example.yml), each with its own tunnel |
| [Trusted IPs](access/README.md#source-ip-restriction) | [Restrict TCP 8443](access/allowlist.example.yml) to administrator /32 addresses | Apply the same restrictions to both gateways and configure all three backends |

Keep public TCP 6443 closed. The role leaves WireGuard and perimeter firewalls to the operator. Use the [verification procedure](access/README.md#verify) for the proxy endpoint instead of the direct-access kubeconfig below.

## Install

Use the inventory selected above. Check `echo "$INV"` before every operation. Edit existing keys in the inventory's `group_vars` files instead of appending duplicate keys. Select containerd and Calico, review pod and service CIDRs, and verify the chosen Kubernetes version is supported by your Kubespray tag. For dual NIC hosts, select the actual private CIDR in `k8s-net-calico.yml`, for example `calico_ip_auto_method: "cidr=10.51.96.0/20"`.

| Private traffic | Direction | Purpose |
|---|---|---|
| TCP 6443 | Nodes and authorized VPN clients to API endpoints | Discovery and Kubernetes API |
| TCP 10250 | Control planes to kubelets | Logs, exec and kubelet operations |
| TCP 2379 and 2380 | Authorized etcd clients to members on 2379, members to peers on 2380 | etcd client and consensus traffic |
| TCP 179, UDP 4789 or IP protocol 4 | Between applicable Calico nodes | Enable the modes actually selected for BGP, VXLAN or IP-in-IP |
| TCP 22 | Management host to nodes | Ansible |

The lab UFW profile adds the selected Calico transport to the API and kubelet rules. Check forwarding, pod CIDRs, DNS, cloud policies and applicable CNI rules separately. Keep etcd and kubelets private.

```bash
cd "$KS"
echo "$INV"
ansible-inventory -i "$INV" --graph
ansible all -i "$INV" -b -m ping
ansible-playbook -i "$INV" -b cluster.yml --syntax-check
ansible-playbook -i "$INV" -b cluster.yml
```

### Verify the result

On a control plane, use `sudo kubectl --kubeconfig=/etc/kubernetes/admin.conf get nodes -o wide`. On your management machine, use a protected, cluster-specific kubeconfig with appropriate permissions. For direct private access only, if a trusted administrator has provisioned a dedicated copy with embedded credentials, set its external endpoint as follows.

```bash
export KUBECONFIG="$HOME/.kube/kubespray.yaml"
chmod 600 "$KUBECONFIG"
kubectl config current-context
CLUSTER=$(kubectl config view --minify -o jsonpath='{.clusters[0].name}')
API=10.51.96.3    # Direct lab access only. For HAProxy use the linked guide.
kubectl config set-cluster "$CLUSTER" --server="https://$API:6443"
kubectl get --raw='/readyz?verbose'
kubectl get nodes -o wide
kubectl get pods -A -o wide
kubectl get pdb -A
```

Expect all inventory nodes Ready with private InternalIPs, healthy CoreDNS and a ready network agent on each applicable node. Test service DNS and cross-node connectivity from application pods. For the original three-node lab, run `network.yml` with `-e network_stage=cluster`. For HA, also check all etcd endpoints and confirm both gateways serve healthy requests when one backend is taken out of rotation in a controlled test.

## Add a worker

Start from the working cluster's Kubespray checkout, virtual environment and inventory. Prepare the new host separately. Confirm SSH, sudo, unique identity, stable private IP, time, swap, API reachability and applicable firewall rules. Leave existing group membership intact.

1. Add the host under `all.hosts` and its name under `all.children.kube_node.hosts`. Do not add it to `etcd` or `kube_control_plane`.
2. Refresh facts for **all** hosts before limiting the scale operation.
3. Check node readiness, CNI and scheduling before moving workloads.

```yaml
# Merge these entries into the existing mappings
all:
  hosts:
    worker4: {ansible_host: 10.51.96.24, ip: 10.51.96.24, access_ip: 10.51.96.24}
  children:
    kube_node:
      hosts:
        worker4: {}
```

```bash
cd "$KS"
ansible-inventory -i "$INV" --graph
ansible worker4 -i "$INV" -b -m ping
ansible-playbook -i "$INV" -b playbooks/facts.yml
ansible-playbook -i "$INV" -b scale.yml --limit worker4
kubectl wait --for=condition=Ready node/worker4 --timeout=10m
kubectl get pods -A -o wide --field-selector spec.nodeName=worker4
```

For scale-out, extend private allowlists on existing nodes as needed. The original three-node UFW rules do not automatically include worker4.

## Remove a worker

This procedure is for a reachable **worker only**. Confirm the current context and inventory refer to the same cluster. Check spare capacity, local persistent volumes, emptyDir contents, replicas and disruption budgets. Migrate local data before proceeding.

```bash
cd "$KS"
NODE=worker4
kubectl config current-context
ansible-inventory -i "$INV" --graph
kubectl get pods -A -o wide --field-selector "spec.nodeName=$NODE"
kubectl get pdb -A
kubectl cordon "$NODE"
kubectl drain "$NODE" --ignore-daemonsets --timeout=15m
```

**Stop if drain fails.** Resolve protected pods or local storage deliberately. To cancel while the node is still healthy and joined, run `kubectl uncordon "$NODE"`. Do not force eviction to bypass a disruption budget.

Keep the node in the inventory for removal. Review the interactive confirmation carefully. The playbook can reset Kubernetes state on the target machine.

```bash
ansible-playbook -i "$INV" -b remove-node.yml -e "node=$NODE"
kubectl get nodes -o wide
kubectl get pods -A
```

After successful removal, delete the host from inventory and group membership, revoke obsolete firewall rules and review storage cleanup. Server termination is a separate infrastructure action.

### Control plane and etcd membership

Use the [versioned node guide](https://github.com/kubernetes-sigs/kubespray/blob/v2.32.0/docs/operations/nodes.md) for these operations. Take and verify an off-host etcd snapshot first. To add a control-plane-only host, append it to the inventory and `kube_control_plane`, then run `cluster.yml`. Do not use `scale.yml` for this role. Verify readiness before adding the backend to the API load balancer.

Replacing the first control plane or changing etcd membership requires the corresponding upstream sequence. Preserve quorum, update client endpoints, and check membership after each change. Never remove the sole control plane of a running lab. For a lab-to-HA migration, plan the stable endpoint, certificates and etcd expansion together.

## Upgrade

```mermaid
flowchart TD
    A["Record versions and review release notes"] --> B["Back up etcd, inventory, certificates and workload data"]
    B --> C["Test restore and check capacity, PDBs and deprecated APIs"]
    C --> D["Select compatible Kubespray tag and Kubernetes patch"]
    D --> E["Run upgrade-cluster.yml with serial 1"]
    E --> F{"API, etcd, nodes and workloads healthy?"}
    F -->|Yes| G["Record versions before the next hop"]
    F -->|No| H["Stop and investigate before continuing"]
```

Use a maintenance window. A single control plane can lose API availability during its upgrade. HA reduces that risk but does not guarantee application availability. An etcd snapshot does not contain persistent volume data.

1. Record `git describe --tags --always`, `kubectl version`, `kubectl get nodes -o wide` and `kubectl get pdb -A`. Verify etcd health and test backups. Check for local changes with `git status --short`. Reconcile any temporary bootstrap patches before upgrading.
2. Read [Kubespray release notes](https://github.com/kubernetes-sigs/kubespray/releases) and the [upgrade guide](https://github.com/kubernetes-sigs/kubespray/blob/v2.32.0/docs/operations/upgrades.md). Advance Kubespray one minor release at a time. Upgrade Kubernetes one minor at a time using a supported patch. Check CNI, CSI and API compatibility.
3. For a new pin, rerun the controller setup to resolve KS and create its separate KS_VENV. Copy the existing inventory securely, compare group variables with the new sample, and point `KS` and `INV` at the new checkout and inventory. Do not overwrite customized values with the sample.
4. Set the approved `kube_version` in the inventory's `group_vars/k8s_cluster/k8s-cluster.yml` using the selected release's format. Confirm the effective value and run one upgrade hop.

```bash
cd "$KS"
source "$KS_VENV/bin/activate"
ansible-inventory -i "$INV" --graph
ansible kube_control_plane -i "$INV" -m debug -a 'var=kube_version'
ansible-playbook -i "$INV" -b upgrade-cluster.yml --syntax-check
ansible-playbook -i "$INV" -b upgrade-cluster.yml -e '{"serial":1}'
```

After a successful play recap, check the expected version on every node and confirm no node remains unexpectedly cordoned.

```bash
kubectl get --raw='/readyz?verbose'
kubectl wait --for=condition=Ready nodes --all --timeout=10m
kubectl get nodes -o wide
kubectl get pods -A -o wide
kubectl get events -A --sort-by=.metadata.creationTimestamp | tail -30
```

Recheck etcd, DNS, network policy, storage and application smoke tests. Stop on any failure and preserve logs. Use the tested recovery procedure for the affected component. Changing the version back is not a safe rollback plan.

## Troubleshooting

| Symptom | First check |
|---|---|
| Worker times out fetching cluster-info | Run join checks. Verify private route, API listener on 6443, firewall policy and proxy exclusions. |
| HTTP 401 or 403 on discovery | The API answered. Review kubeadm discovery authorization and cluster-info access. |
| Node reports CNI not initialized | Check the original failed task, network plugin selection, CNI daemon logs, image pulls and /etc/cni/net.d. Avoid bypassing readiness gates. |
| VPN connects but kubectl fails | Check the route to the API, the kubeconfig context, certificate SANs and RBAC. Never disable TLS verification in kubeconfig. |
| Playbook rejects node count | Use the native Kubespray workflow for expanded inventories. |

### References

[Kubespray v2.32.0](https://github.com/kubernetes-sigs/kubespray/tree/v2.32.0) · [HA configuration](https://github.com/kubernetes-sigs/kubespray/blob/v2.32.0/docs/operations/ha-mode.md) · [Kubernetes ports](https://kubernetes.io/docs/reference/networking/ports-and-protocols/) · [Calico requirements](https://docs.tigera.io/calico/latest/getting-started/kubernetes/requirements) · [etcd backup and recovery](https://kubernetes.io/docs/tasks/administer-cluster/configure-upgrade-etcd/)
