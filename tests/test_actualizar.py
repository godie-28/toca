"""«Actualizar app» (2026-11-30): GitHub Releases are simulated here; nothing goes to the network."""
import hashlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pulso import actualizar


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def release(tag="v9.0.0", body=b"MZ" + b"\0" * 4000, digest=True, name="Toca.exe", **extra):
    asset = {"name": name, "size": len(body), "browser_download_url": "https://github.com/u/r/releases/download/x/Toca.exe"}
    if digest:
        asset["digest"] = "sha256:" + hashlib.sha256(body).hexdigest()
    return {"tag_name": tag, "body": "Novedades", "html_url": "https://github.com/u/r/releases/tag/" + tag, "assets": [asset], **extra}, body


def fake_get(rel, body):
    def get(url, timeout):
        return FakeResp(json.dumps(rel).encode()) if "api.github.com" in url else FakeResp(body)
    return get


class Versions(unittest.TestCase):
    def test_compare(self):
        self.assertTrue(actualizar.newer("v1.2.0", "1.1.9"))
        self.assertTrue(actualizar.newer("2.0", "1.9.9"))
        self.assertFalse(actualizar.newer("v1.1.0", "1.1.0"))
        self.assertFalse(actualizar.newer("basura", "1.0.0"))

    def test_repo_is_validated(self):
        with mock.patch.dict(os.environ, {"BARRERAPP_REPO": "usuario/barrerapp"}):
            self.assertEqual(actualizar.repo(), "usuario/barrerapp")
        with mock.patch.dict(os.environ, {"BARRERAPP_REPO": "../../etc"}):
            self.assertIsNone(actualizar.repo())

    def test_only_github_addresses(self):
        with self.assertRaises(ValueError):
            actualizar._get("https://evil.example.com/Toca.exe", 1)


class CheckAndApply(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"BARRERAPP_REPO": "usuario/barrerapp"})
        self.env.start()
        self.tmp = Path(tempfile.mkdtemp())
        self.exe = self.tmp / "Toca.exe"
        self.exe.write_bytes(b"MZ-old-version")

    def tearDown(self):
        self.env.stop()

    def test_newer_release_is_offered_and_installed(self):
        rel, body = release()
        with mock.patch.object(actualizar, "_get", fake_get(rel, body)):
            info = actualizar.check()
            self.assertTrue(info["available"])
            self.assertEqual((info["latest"], info["size"]), ("9.0.0", len(body)))
            actualizar.apply(info, self.exe)
        self.assertEqual(self.exe.read_bytes(), body)                                   # new version in place
        self.assertEqual((self.tmp / actualizar.OLD_NAME).read_bytes(), b"MZ-old-version")  # old one kept aside
        actualizar.cleanup(self.exe)
        self.assertFalse((self.tmp / actualizar.OLD_NAME).exists())

    def test_same_or_older_version_is_not_offered(self):
        rel, body = release(tag="v" + actualizar.VERSION)
        with mock.patch.object(actualizar, "_get", fake_get(rel, body)):
            self.assertFalse(actualizar.check()["available"])

    def test_drafts_and_releases_without_the_file_are_ignored(self):
        for rel, body in (release(draft=True), release(prerelease=True), release(name="otro.zip")):
            with mock.patch.object(actualizar, "_get", fake_get(rel, body)):
                self.assertFalse(actualizar.check()["available"])

    def test_a_corrupt_download_never_replaces_the_app(self):
        rel, body = release()
        with mock.patch.object(actualizar, "_get", fake_get(rel, body[:-10] + b"x" * 10)):   # same size, other bytes
            info = actualizar.check()
            with self.assertRaises(ValueError):
                actualizar.apply(info, self.exe)
        self.assertEqual(self.exe.read_bytes(), b"MZ-old-version")
        self.assertFalse((self.tmp / actualizar.NEW_NAME).exists())

    def test_not_a_windows_program_is_refused(self):
        rel, body = release(body=b"<html>no</html>", digest=False)
        with mock.patch.object(actualizar, "_get", fake_get(rel, body)):
            with self.assertRaises(ValueError):
                actualizar.apply(actualizar.check(), self.exe)
        self.assertEqual(self.exe.read_bytes(), b"MZ-old-version")

    def test_offline_is_quiet(self):
        def boom(url, timeout):
            raise OSError("sin conexión")
        with mock.patch.object(actualizar, "_get", boom):
            info = actualizar.check()
        self.assertFalse(info["available"])
        self.assertIn("sin conexión", info["error"])


if __name__ == "__main__":
    unittest.main()
