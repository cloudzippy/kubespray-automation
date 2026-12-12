# HAProxy access to the Kubernetes API

> [!IMPORTANT]
> **All IP addresses, CIDRs, DNS names, interfaces and usernames in this repository are examples.** Replace them with values from your own network, including VPN peers, trusted administrator egress IPs, inventory hosts and certificate names. Check for overlapping routes. Never commit real keys, kubeconfigs or live inventory.

[Cluster installation](../README.md) · [WireGuard](#wireguard) · [Source IP restriction](#source-ip-restriction) · [Deploy](#deploy) · [Verify](#verify) · [Failover](#failover)

The Ansible role installs HAProxy on Ubuntu or Debian with systemd. It owns the host's HAProxy configuration and refuses to overwrite an unrelated installation. Use clean gateways. An interrupted installation can resume if the unmarked file exactly matches the dpkg conffile checksum. Unknown, edited or symlinked configurations are refused. WireGuard setup below is manual. Run the play after Kubespray brings up the API servers.

```mermaid
flowchart TD
    A["Administrator"] --> B{"Select one path"}
    B -->|"UDP 51820"| W["WireGuard on gateway"]
    B -->|"TCP 8443 from trusted /32"| F["Cloud firewall"]
    W --> P["HAProxy on VPN IP · 8443"]
    F --> Q["HAProxy on restricted IP · 8443"]
    P --> T["TLS passthrough"]
    Q --> T
    T --> S["Single backend or three private API servers · 6443"]
```

| Topology | Deployment | Failure behavior |
|---|---|---|
| Single control plane | One HAProxy instance on the control plane or a separate gateway. Port 8443 avoids a collision with kube-apiserver. | Loss of the sole API server interrupts administration. |
| HA control plane | Two dedicated gateways on separate hosts. Each connects to all three private API servers. | HTTPS readiness checks remove unready API backends. Operators switch gateways explicitly unless a separate resilient frontend is provided. |

The role leaves kubelet, kube-proxy, etcd and Kubespray discovery endpoints unchanged. It does not manage cloud rules, UFW, WireGuard, DNS, VIPs or certificates. Use the existing private API path for nodes. Keep a separate recovery session open during changes.

## Before deployment

1. From each gateway allow TCP to every private API backend on 6443. Allow the corresponding inbound traffic on control planes from gateway private IPs, alongside required cluster traffic. Check the firewall on every interface, including IPv6. Block public access to backend 6443. Keep management SSH restricted.
2. Decide how kubectl will verify the API server. For a new cluster, include a shared DNS name such as `api.k8s.example.com` in `supplementary_addresses_in_ssl_keys` on every control plane before installation. You can use this name for TLS verification while connecting to different IPs. For an existing single control plane, use an existing verified private IP SAN, for example `10.51.96.3`. Check the actual serving certificates first.
3. Use a dedicated SSH account with sudo and Python 3 on the gateways. Load the key into your agent. Run commands from the repository root using the Kubespray virtual environment. Keep the working inventory outside the repository.

```bash
mkdir -p "$HOME/.config/kubespray-access"
chmod 700 "$HOME/.config/kubespray-access"
export GW="$HOME/.config/kubespray-access/gateways.yml"
# Pick ONE template and copy it once. Edit every address before deploying.
cp -n access/single.example.yml "$GW"  # Or ha.example.yml or allowlist.example.yml
vi "$GW"
```

## WireGuard

Choose `access_mode: vpn`. The role verifies that the listener address is assigned to wg0. The gateway only needs to receive UDP 51820 from approved clients on its public interface. Allow TCP 8443 on wg0 from the client tunnel IP. Keep public TCP 8443 closed. No forwarding or NAT is required for a local HAProxy listener.

**Existing VPN** — if the tunnel is already working, keep its keys. Verify `sudo wg show`, the client's route to the gateway VPN IP and `systemctl is-enabled wg-quick@wg0` on the gateway. Skip key generation and go to [Deploy](#deploy). A client route to the private API IP bypasses HAProxy. After successful cutover remove that route if unused and enforce the intended access policy on the gateway. Client routes alone cannot enforce access.

**New tunnel** — install on both gateway and laptop. For HA, each gateway has its own wg0 and unique keys. Use wg0 and wg1 on the laptop with distinct subnets and keys. Never overwrite existing configurations.

```bash
sudo apt-get update
sudo apt-get install -y wireguard
sudo install -d -m 700 /etc/wireguard
# Set IF=wg1 only for the laptop's second tunnel.
IF=wg0
sudo sh -eu -c '
  umask 077
  cd /etc/wireguard
  test ! -e "$1.key" && test ! -e "$1.conf" || exit 1
  wg genkey > "$1.key"
  wg pubkey < "$1.key" > "$1.pub"
  cat "$1.pub"
' sh "$IF"
```

Exchange only the printed public keys. Install the following templates using `sudoedit /etc/wireguard/wg0.conf` on the respective machines. Replace the private key placeholder locally with the contents of that machine's key file. Use mode 0600 before starting the service.

**Gateway 1**

```ini
[Interface]
Address = 10.200.0.1/24
ListenPort = 51820
PrivateKey = <gateway-private-key>

[Peer]
PublicKey = <laptop-public-key>
AllowedIPs = 10.200.0.2/32
```

**Laptop**

```ini
[Interface]
Address = 10.200.0.2/32
PrivateKey = <laptop-private-key>

[Peer]
PublicKey = <gateway-public-key>
Endpoint = 203.0.113.10:51820
AllowedIPs = 10.200.0.1/32
PersistentKeepalive = 25
```

On each machine run the following for the selected interface. On laptops that should connect only on demand, use `sudo wg-quick up "$IF"` instead of enabling the service.

```bash
sudo chmod 600 "/etc/wireguard/$IF.conf"
sudo systemctl enable --now "wg-quick@$IF"
sudo wg show "$IF"
```

On the laptop check `ip route get 10.200.0.1` and look for a recent handshake after initiating traffic. For gateway 2 repeat with the second gateway's public endpoint, gateway address `10.201.0.1/24`, client `10.201.0.2/32` and client route `10.201.0.1/32`. Add a unique peer and matching HAProxy /32 entry per administrator. Revoke both when access ends.

## Source IP restriction

Choose `access_mode: allowlist` when using a stable administrator egress IP. Start with [allowlist.example.yml](allowlist.example.yml). For HA, use both hosts and all backends from [ha.example.yml](ha.example.yml), switch the group mode to allowlist and replace **both** hosts' bind addresses and source lists.

1. At the provider firewall, permit TCP 8443 only from the approved egress IPv4 /32 addresses. Apply the same policy at the OS firewall where enabled. Deny all other sources and public backend 6443. No WireGuard service is needed.
2. Set each `bind_ip` to an IPv4 address actually assigned on that gateway. With provider NAT use the mapped local IP and connect to its public address. Preserve client source IPs end to end. Do not allowlist a shared proxy that hides untrusted clients.
3. Set `admin_sources` to the observed trusted client addresses, one /32 per entry. The role rejects broad networks and empty lists. HAProxy checks sources before sending traffic to the backend. Kubernetes credentials and RBAC remain mandatory.

## Readiness prerequisite

The gateway must be able to read `/readyz` anonymously on each API server. This is normally allowed by the default Kubernetes public information role and the pinned Kubespray anonymous authentication defaults. Hardened RBAC or authentication policies may return 401 or 403 and leave all backends DOWN. Verify before rollout from each disposable gateway using the cluster CA and a certificate SAN. Do not broaden anonymous access to other paths. If anonymous readiness is prohibited, plan an authenticated health check before using this role.

```bash
curl --noproxy '*' --cacert "$CLUSTER_CA" -sS -o /dev/null -w '%{http_code}\n' https://10.51.96.11:6443/readyz
```

HAProxy sends checks over TLS every three seconds, removes a backend after three failures and restores it after two successes. The requested `check-ssl verify none` encrypts only the check connection without authenticating the backend certificate. Keep the probe path on a trusted private network. Client TLS on 8443 still passes through to the API server with kubectl CA and hostname verification. No client credentials are sent in checks.

## Deploy

```bash
ansible-inventory -i "$GW" --graph
ansible-playbook -i "$GW" access/deploy.yml --syntax-check
ansible-playbook -i "$GW" -b access/deploy.yml
ansible api_gateways -i "$GW" -b -m command -a 'haproxy -c -f /etc/haproxy/haproxy.cfg'
```

Use `-K` if sudo prompts. The role checks every backend, validates the rendered config with HAProxy before replacement, backs up previous files and applies changes serially. The listener uses raw TCP and forwards encrypted traffic unchanged. Before installing or updating HAProxy, the gateway makes a direct anonymous HTTPS GET to every private backend with a five-second timeout. No proxy, redirects, netrc credentials or certificate validation are used for this diagnostic. Any response other than 200, including a timeout, stops deployment before templating. This check also runs in Ansible check mode. HAProxy then requires HTTPS GET /readyz to return 200 from each eligible backend. Verify API readiness separately. If a gateway fails, review `journalctl -u haproxy` and the generated backup before proceeding.

## Verify

Use a dedicated copy of an authorized kubeconfig containing the cluster CA. The server name must be a SAN shared by all API backends. The following changes only the named file. For allowlist access, replace the VPN address with the gateway's reachable restricted address.

```bash
export KUBECONFIG="$HOME/.kube/kubespray-proxy.yaml"
test -s "$KUBECONFIG" || { echo "Provision a dedicated kubeconfig first"; exit 1; }
chmod 600 "$KUBECONFIG"
CLUSTER=$(kubectl config view --minify -o jsonpath='{.clusters[0].name}')
TLS_NAME=api.k8s.example.com
GATEWAY=10.200.0.1
kubectl config set-cluster "$CLUSTER" --server="https://$GATEWAY:8443" --tls-server-name="$TLS_NAME"
kubectl get --raw='/readyz'
kubectl get nodes -o wide
```

Confirm the kubeconfig has TLS verification enabled. Verify an unapproved source cannot access the proxy. For VPN mode, check that both public TCP 8443 and 6443 are unreachable. Retain private worker access to 6443.

## Failover

In HA, repeat the verification with `GATEWAY=10.201.0.1` and rerun the set-cluster and kubectl commands. Keep two verified kubeconfig copies for quick switching. Existing streams may need to reconnect. Test each gateway before planned maintenance. Automatic gateway failover requires a separate redundant VIP or provider-supported frontend that preserves source restrictions. The role does not provision one.

To roll back, switch to the previous verified private kubeconfig first. Restore the previous HAProxy backup, validate it with `haproxy -c` and reload the service. For a first-time installation, close external TCP 8443 and stop the dedicated proxy if unused. Do not remove a VPN that provides your only management path.

[WireGuard quick start](https://www.wireguard.com/quickstart/) · [HAProxy configuration](https://docs.haproxy.org/2.8/configuration.html) · [Kubernetes API access](https://kubernetes.io/docs/concepts/security/controlling-access/)
