"""Verify the paired archive receipt without requiring a Windows host or downloading wheels."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

path = Path(__file__).resolve().parents[1] / "prepare_windows_preview.py"
spec = importlib.util.spec_from_file_location("prepare_windows_preview", path)
preview = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preview)


class WindowsPreviewTests(unittest.TestCase):
    def make_pair(self, root, wrong_platform=False, broken_name=False):
        web = root / ("wrong.zip" if broken_name else "geospace-web-0.4.0.zip")
        runtime = root / "geospace-gis-0.32.0-win32-x64.zip"
        with zipfile.ZipFile(web, "w") as z:
            for name in ("package-lock.json", "start.cmd", "dist/server.mjs", "dist/public/index.html", "scripts/start.mjs"):
                z.writestr("geospace/" + name, "fixture")
            z.writestr("geospace/package.json", json.dumps({"version": "0.4.0"}))
        with zipfile.ZipFile(runtime, "w") as z:
            p = "runtimes/win32-x64/"
            z.writestr(p + "manifest.json", json.dumps({"format": 1, "platform": "linux-x64" if wrong_platform else "win32-x64", "development": False, "python": "python/python.exe", "backend": "backend"}))
            for name in ("distributions.json", "python/python.exe", "python/python314._pth"):
                z.writestr(p + name, "fixture")
            z.writestr(p + "backend/app/service_contract.py", "SERVICE_VERSION = '0.32.0'")
        return web, runtime

    def test_pair_reports_real_checksum_and_does_not_claim_native_verified(self):
        with tempfile.TemporaryDirectory() as tmp:
            w,r = self.make_pair(Path(tmp))
            receipt = preview.verify_pair(w,r,"a"*40)
            self.assertFalse(receipt["windows_native_verified"])
            self.assertEqual(receipt["source_commit"],"a"*40)
            self.assertEqual(len(receipt["files"]),2)
            for path, record in zip((w,r), receipt["files"]):
                self.assertEqual(path.stat().st_size,record["bytes"])
                self.assertEqual(len(record["sha256"]),64)

    def test_wrong_platform_or_name_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError,"platform|manifest"):
                preview.verify_pair(*self.make_pair(Path(tmp),wrong_platform=True), "a"*40)
            with self.assertRaisesRegex(ValueError,"name/version"):
                preview.verify_pair(*self.make_pair(Path(tmp),broken_name=True), "a"*40)

    def test_missing_or_unsafe_files_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            w,r=self.make_pair(Path(tmp))
            with zipfile.ZipFile(w,"a") as z:
                z.writestr("geospace/../bad","fixture")
            with self.assertRaisesRegex(ValueError,"Unsafe ZIP"):
                preview.verify_pair(w,r,"a"*40)


if __name__ == "__main__":
    unittest.main()
