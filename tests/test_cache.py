import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import kubespray as ks


class CacheTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.cache = root / "cache"
        self.origin = root / "origin"
        self.origin.mkdir()
        self.version = "v1.2.3"
        ks.git(self.origin, "init", "-q")
        for name in ["inventory/sample/hosts", "requirements.txt", "cluster.yml", ".gitignore"]:
            path = self.origin / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("ignored-file\n" if name == ".gitignore" else "fixture\n")
        ks.git(self.origin, "add", ".")
        ks.git(self.origin, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
               "commit", "-qm", "fixture")
        ks.git(self.origin, "tag", self.version)
        self.sha = ks.git(self.origin, "rev-parse", "HEAD")
        self.args = (self.cache, self.version, self.sha)
        mock = patch.object(ks, "UPSTREAM", self.origin.as_uri())
        mock.start()
        self.addCleanup(mock.stop)

    def test_reuse_without_remote(self):
        source = ks.resolve(*self.args)
        self.origin.rename(self.cache.parent / "disconnected")
        self.assertEqual(ks.resolve(*self.args), source)
        self.assertEqual(ks.resolve(*self.args, offline=True), source)

    def test_bad_pin_and_offline_miss(self):
        with self.assertRaisesRegex(ValueError, "Offline cache miss"):
            ks.resolve(*self.args, offline=True)
        with self.assertRaisesRegex(ValueError, "does not match"):
            ks.resolve(self.cache, self.version, "0" * 40)
        self.assertFalse(any(p.is_dir() for p in self.cache.iterdir()))

    def test_modified_files(self):
        path = ks.resolve(*self.args)
        for name in ("ignored-file", "unexpected", "cluster.yml"):
            with self.subTest(name=name):
                (path / name).write_text("changed")
                with self.assertRaisesRegex(ValueError, "Modified cache"):
                    ks.resolve(*self.args)
                (path / name).unlink()

    def test_concurrent_first_use(self):
        code = ("import kubespray as k; k.UPSTREAM=" + repr(self.origin.as_uri()) +
                "; print(k.resolve(k.Path(" + repr(str(self.cache)) + "), 'v1.2.3', " +
                repr(self.sha) + "))")
        jobs = [subprocess.Popen([sys.executable, "-c", code], cwd=ks.ROOT / "scripts",
                                 stdout=subprocess.PIPE) for _ in range(3)]
        paths = [job.communicate()[0] for job in jobs]
        self.assertTrue(all(job.returncode == 0 for job in jobs))
        self.assertEqual(len(set(paths)), 1)
