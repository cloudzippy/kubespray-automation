"""Test the six directed peer paths without opening sockets or running ping."""
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kubespray-prep"))
import probe

MASTER, WORKER1, WORKER2 = NODES = ("10.51.96.3", "10.51.96.4", "10.51.96.5")


class Routes(unittest.TestCase):
    @patch("probe.subprocess.check_output")
    def test_non_private_source_or_peer(self, command):
        for addresses in [("192.0.2.1", WORKER1), (MASTER, "100.64.0.1")]:
            with self.subTest(addresses=addresses), self.assertRaisesRegex(SystemExit, "RFC1918"):
                probe.validate(addresses[0], "auto", addresses[1])
        command.assert_not_called()

    @patch("probe.subprocess.check_output")
    def test_reject_bad_routes(self, command):
        for dev, src, requested in [
            ("lo", MASTER, "auto"),
            ("enp8s0", WORKER1, "auto"),
            ("enp1s0", MASTER, "enp8s0"),
        ]:
            command.return_value = json.dumps([{"dev": dev, "prefsrc": src}])
            with self.subTest(dev=dev), self.assertRaisesRegex(SystemExit, "Unexpected"):
                probe.validate(MASTER, requested, WORKER1)

    @patch("probe.subprocess.check_output")
    def test_same_private_interface_required(self, command):
        def route(dev):
            return json.dumps([{"dev": dev, "prefsrc": MASTER}])

        command.side_effect = [route("eth1"), route("eth2")]
        with self.assertRaisesRegex(SystemExit, "one private interface"):
            probe.validate(MASTER, "auto", WORKER1, WORKER2)
        command.side_effect = None
        command.return_value = route("eth1")
        with redirect_stdout(io.StringIO()) as output:
            probe.validate(MASTER, "auto", WORKER1, WORKER2)
        self.assertEqual(output.getvalue().strip(), "eth1")
        command.assert_called_with(["ip", "-j", "route", "get", WORKER2])


class Matrix(unittest.TestCase):
    def check(self, stage, ports, expected, ping_ok=True, require_ping=False):
        def response(src, dst, port):
            return port in ports, "fixture"

        with patch("probe.subprocess.run") as ping, patch("probe.probe", side_effect=response) as tcp:
            ping.return_value.returncode = 0 if ping_ok else 1
            with redirect_stdout(io.StringIO()):
                result = [
                    probe.test(src, MASTER, stage, "yes" if require_ping else "no",
                               *(dst for dst in NODES if dst != src))
                    for src in NODES
                ]
            self.assertEqual(result, expected)
            self.assertEqual(ping.call_count, 6)
            self.assertCountEqual([c.args for c in tcp.call_args_list],
                                  [(s, d, 22) for s in NODES for d in NODES if s != d] +
                                  [(w, MASTER, 6443) for w in NODES[1:]] +
                                  [(MASTER, w, 10250) for w in NODES[1:]])

    def test_stages(self):
        self.check("bootstrap", set(), [0, 0, 0])
        self.check("join", {22}, [0, 1, 1])
        self.check("join", {22, 6443}, [0, 0, 0])
        self.check("cluster", {22, 6443}, [1, 0, 0])
        self.check("cluster", {22, 6443, 10250}, [0, 0, 0])

    def test_require_ping(self):
        self.check("bootstrap", {22}, [0, 0, 0], ping_ok=False)
        self.check("bootstrap", {22}, [1, 1, 1], ping_ok=False, require_ping=True)
        self.check("bootstrap", set(), [1, 1, 1], ping_ok=False)
