"""Compare the controller dependency with the isolated ansible-lint environment."""
import os
from pathlib import Path
import re
import sys
import unittest

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import kubespray


class VersionAlignment(unittest.TestCase):
    def test_ansible_matches_pinned_kubespray(self):
        version, sha = kubespray.pins()
        try:
            checkout = kubespray.resolve(kubespray.cache_dir(), version, sha, offline=True)
        except ValueError as exc:
            if str(exc) != f"Offline cache miss for {version}-{sha}":
                raise
            message = f"{exc}. Run python3 scripts/kubespray.py first."
            if "CI" in os.environ:
                self.fail(message)
            self.skipTest(message)

        lines = (checkout / "requirements.txt").read_text().splitlines()
        upstream = [line.strip() for line in lines if line.strip().startswith("ansible==")]
        self.assertEqual(len(upstream), 1, f"Expected one Ansible pin in Kubespray {version}")
        self.assertRegex(upstream[0], r"^ansible==[0-9]+\.[0-9]+\.[0-9]+$")
        repos = yaml.safe_load((kubespray.ROOT / ".pre-commit-config.yaml").read_text())["repos"]
        hooks = [hook for repo in repos for hook in repo["hooks"] if hook["id"] == "ansible-lint"]
        self.assertEqual(len(hooks), 1, "Expected one ansible-lint hook")
        deps = hooks[0].get("additional_dependencies", [])
        pins = [dep for dep in deps if re.match(r"(?i)^ansible\b(?!-)", dep)]
        self.assertEqual(pins, upstream, f"Update ansible-lint additional_dependencies for {version}")
