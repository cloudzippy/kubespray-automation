"""Render inventory and firewall examples entirely in memory."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import jinja2
import yaml

ROOT = Path(__file__).resolve().parents[1]
ROLE = ROOT / "access/roles/api_proxy"
ENV = jinja2.Environment(undefined=jinja2.StrictUndefined, keep_trailing_newline=True)


class Templates(unittest.TestCase):
    def test_all_gateways(self):
        template = ENV.from_string((ROLE / "templates/haproxy.cfg.j2").read_text())
        files = sorted((ROOT / "access").glob("*.example.yml"))
        self.assertEqual({p.stem for p in files}, {"allowlist.example", "ha.example", "single.example"})
        for path in files:
            group = yaml.safe_load(path.read_text())["all"]["children"]["api_gateways"]
            for hostname, host in group["hosts"].items():
                with self.subTest(inventory=path.name, gateway=hostname):
                    data = {**group["vars"], **host}
                    config = template.render(**data)
                    lines = [line.strip() for line in config.splitlines()]
                    self.assertIn("mode tcp", lines)
                    self.assertIn(f"bind {data['bind_ip']}:8443", lines)
                    self.assertIn("acl approved src " + " ".join(data["admin_sources"]), lines)
                    self.assertIn("tcp-request connection reject unless approved", lines)
                    self.assertIn("option httpchk GET /readyz", lines)
                    self.assertIn("http-check expect status 200", lines)
                    self.assertEqual([line for line in lines if line.startswith("server ")], [
                        f"server cp{i} {addr}:6443 check check-ssl verify none inter 3s fall 3 rise 2"
                        for i, addr in enumerate(data["api_backends"], 1)
                    ])
                    if shutil.which("haproxy"):
                        with tempfile.NamedTemporaryFile("w") as cfg:
                            cfg.write(config)
                            cfg.flush()
                            subprocess.run(["haproxy", "-c", "-f", cfg.name], check=True)

    def test_package_default_guard(self):
        tasks = yaml.safe_load((ROLE / "tasks/main.yml").read_text())
        check = next(t for t in tasks if t["name"].startswith("Inspect existing"))
        predicate = check["block"][-1]["block"][-1]["ansible.builtin.assert"]["that"][-1]
        matches = ENV.compile_expression(predicate)
        for path, digest, accepted in [
            ("/etc/haproxy/haproxy.cfg", "a" * 32, True),
            ("/etc/haproxy/haproxy.cfg", "b" * 32, False),
            ("/elsewhere", "a" * 32, False),
        ]:
            self.assertEqual(matches(package_cfg={"stat": {"checksum": "a" * 32}},
                                     conffiles={"stdout_lines": [f" {path} {digest}"]}), accepted)

    def test_calico_profiles(self):
        tasks = yaml.safe_load((ROOT / "kubespray-prep/network.yml").read_text())[0]["tasks"]
        ufw = next(t for t in tasks if t.get("name", "").startswith("Allow Calico"))
        block = next(t for t in tasks if t.get("name", "").startswith("Manage IP-in-IP"))
        env = ENV.overlay(trim_blocks=True)
        env.filters["difference"] = lambda a, b: list(set(a) - set(b))
        hosts = {f"n{i}": {"ip": f"10.0.0.{i}"} for i in range(1, 4)}
        allow_port = env.compile_expression(ufw["when"])
        allow_ipip = env.compile_expression(block["when"])
        self.assertTrue(allow_port(firewall_mode="configure"))
        self.assertFalse(allow_port(firewall_mode="configure", calico_network_backend="none"))
        self.assertFalse(allow_ipip(firewall_mode="configure", calico_backend="bird"))
        self.assertTrue(allow_ipip(firewall_mode="configure", calico_network_backend="bird",
                                   calico_ipip_mode="Always"))
        validation = next(t["ansible.builtin.assert"]["that"] for t in tasks
                          if t.get("name", "").startswith("Validate scope"))
        valid = [env.compile_expression(rule) for rule in validation if "calico_" in rule]
        self.assertEqual(len(valid), 2)
        for mode in ("audit", "configure", "disable"):
            for backend in ("vxlan", "bird", "none", "ipip", "bgp"):
                for ipip_mode in ("Never", "Always", "CrossSubnet", "invalid"):
                    active = dict(calico_backend=backend, firewall_mode=mode, calico_ipip_mode=ipip_mode)
                    self.assertEqual(all(rule(**active) for rule in valid),
                                     backend in ("vxlan", "bird", "none") and ipip_mode != "invalid")
                    self.assertEqual(allow_port(**active),
                                     mode == "configure" and backend in ("vxlan", "bird"))
                    self.assertEqual(allow_ipip(**active), mode == "configure" and backend == "bird"
                                     and ipip_mode in ("Always", "CrossSubnet"))
        for name, host in hosts.items():
            data = dict(hostvars=hosts, members=list(hosts), inventory_hostname=name,
                        ip=host["ip"], dev={"stdout": "eth1\n"})
            peers = env.compile_expression(ufw["loop"][2:-2].strip())(**data)
            self.assertCountEqual(peers, set(hosts) - {name})
            ipip = env.from_string(block["block"][1]["ansible.builtin.blockinfile"]["block"]).render(**data)
            self.assertEqual(len(ipip.strip().splitlines()), 2)
            for peer in peers:
                src = hosts[peer]["ip"]
                self.assertIn(f"-i eth1 -s {src}/32 -d {host['ip']}/32 -p 4 -j ACCEPT", ipip)
                for backend, port in [("vxlan", "4789 proto udp"), ("bird", "179 proto tcp")]:
                    cmd = " ".join(ufw["ansible.builtin.command"]["argv"])
                    actual = env.from_string(cmd).render(**data, item=peer, calico_backend=backend)
                    self.assertEqual(actual, f"ufw allow in on eth1 from {src} to {host['ip']} port {port}")
