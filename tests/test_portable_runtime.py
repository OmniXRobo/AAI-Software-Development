"""Offline regression tests for V1.0.22; run with Python 3.11+."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "payload/harness"))
from aai.harness import portable_runtime as r

def make_exec(root, rel, output):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("#!/bin/sh\nprintf '%s\\n' '" + output + "'\n")
    p.chmod(0o755)
    return p

class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.runtime = self.base / "tools"
        self.runtime.mkdir()
        self.env = {"PATH": str(self.base / "system")}

    @unittest.skipIf(os.name == "nt", "POSIX fake executables")
    def test_java8_and_portable_precedence(self):
        make_exec(self.base, "system/java", 'java version "1.8.0_202"')
        self.assertEqual(r.probe("java", self.env, self.runtime)["status"], "outdated")
        make_exec(self.runtime, "jdk/jdk17/bin/java", 'openjdk version "17.0.12"')
        make_exec(self.runtime, "jdk/jdk17/bin/javac", "javac 17.0.12")
        make_exec(self.runtime, "maven/apache/bin/mvn", "Apache Maven 3.9.9\nJava version: 17.0.12")
        env, paths = r.environment(self.env, self.runtime)
        self.assertEqual(env["JAVA_HOME"], str(self.runtime / "jdk/jdk17"))
        self.assertEqual(self.env, {"PATH": str(self.base / "system")})
        self.assertEqual(r.resolve_command(["mvn", "-o", "verify"], env, paths)[1:], ["-o", "verify"])
        for exe in ("java", "javac", "mvn"):
            self.assertEqual(r.probe(exe, self.env, self.runtime)["status"], "installed")

    @unittest.skipIf(os.name == "nt", "POSIX fake executables")
    def test_maven_wrong_jvm(self):
        make_exec(self.runtime, "maven/bin/mvn", "Apache Maven 3.9.9\nJava version: 1.8.0_202")
        self.assertEqual(r.probe("mvn", self.env, self.runtime)["status"], "outdated")

    @unittest.skipIf(os.name == "nt", "POSIX fake executables")
    def test_node_dotnet_php(self):
        for path, out in (("node/node", "v22.1.0"), ("node/npm", "10.3.1"),
                          ("dotnet/dotnet", "8.0.400"), ("php/php", "PHP 8.3.12")):
            make_exec(self.runtime, path, out)
        for exe in ("node", "npm", "dotnet", "php"):
            self.assertEqual(r.probe(exe, self.env, self.runtime)["status"], "installed")
        env, paths = r.environment(self.env, self.runtime)
        self.assertEqual(env["npm_config_offline"], "true")
        self.assertEqual(env["COMPOSER_DISABLE_NETWORK"], "1")
        self.assertEqual(env["DOTNET_ROOT"], str(self.runtime / "dotnet"))

    def test_missing(self):
        self.assertEqual(r.probe("mvn", self.env, self.runtime)["status"], "missing")

    def test_required_tools(self):
        self.assertEqual(r.required_tools([["mvn", "verify"], ["npm.cmd", "test"],
                                            ["composer", "install"], ["dotnet", "test"]]),
                         ["composer", "dotnet", "java", "javac", "mvn", "node", "npm", "php"])

    def test_zip_safe(self):
        archive = self.base / "jdk.zip"
        with zipfile.ZipFile(archive, "w") as z:
            for tool in ("java", "javac"):
                info = zipfile.ZipInfo("jdk-17/bin/" + tool + (".exe" if os.name == "nt" else ""))
                info.external_attr = 0o100755 << 16
                z.writestr(info, b"test")
        with self.assertRaises(ValueError):
            r.import_zip("jdk", archive, "0" * 64, self.runtime)
        dest = r.import_zip("jdk", archive, r._sha(archive), self.runtime)
        self.assertTrue(dest.is_dir())
        with self.assertRaises(ValueError):
            r.import_zip("jdk", archive, r._sha(archive), self.runtime)

    def test_zip_traversal(self):
        for member in ("../escape", "C:/escape", "bin/evil:stream", "NUL.txt"):
            archive = self.base / "bad.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr(member, "oops")
            with self.assertRaises(ValueError):
                r.import_zip("jdk", archive, r._sha(archive), self.runtime)
            self.assertFalse((self.runtime / "jdk").exists())

    def test_batch_args_block(self):
        p = self.base / "mvn.cmd"
        p.touch()
        with self.assertRaises(ValueError):
            r.resolve_command(["mvn", "verify&echo evil"], {}, {"mvn": p})

    def test_handoff(self):
        ws = self.base / "project"; ws.mkdir()
        (ws / "app.java").write_text("class App {}")
        (ws / ".env").write_text("secret")
        listing = self.base / "files.json"; listing.write_text('["app.java"]')
        verify = self.base / "verify.json"; verify.write_text('[["mvn", "-o", "verify"]]')
        dest = self.base / "handoff.zip"
        r.handoff(ws, listing, verify, dest)
        with zipfile.ZipFile(dest) as z:
            self.assertEqual(set(z.namelist()), {"app.java", "_aai_handoff/manifest.json"})
            self.assertEqual(json.loads(z.read("_aai_handoff/manifest.json"))["status"], "UNVERIFIED")
        listing.write_text('[".env"]')
        with self.assertRaises(ValueError):
            r.handoff(ws, listing, verify, self.base / "secret.zip")

    def test_mode_per_task(self):
        with patch.object(r, "root", return_value=self.runtime):
            (self.runtime / "modes").mkdir()
            (self.runtime / "modes/28.source-only").touch()
            self.assertTrue(r.source_only(28))
            self.assertFalse(r.source_only(29))
            self.assertFalse(r.source_only(None))

if __name__ == "__main__":
    unittest.main(verbosity=2)


def test_offline_dotnet_package_does_not_wait_for_a_package_server(tmp_path):
    from aai.harness.build_recovery import failure_hint
    exe = tmp_path / "dotnet" / ("dotnet.exe" if os.name == "nt" else "dotnet")
    exe.parent.mkdir()
    exe.write_text("x")
    exe.chmod(0o755)
    assert "NUGET_ENHANCED_MAX_NETWORK_TRY_COUNT" not in r.environment({}, tmp_path)[0]  # an ordinary SDK: as it was
    (exe.parent / "library-packs").mkdir()
    assert r.environment({}, tmp_path)[0]["NUGET_ENHANCED_MAX_NETWORK_TRY_COUNT"] == "1"
    assert ".csproj" in failure_hint("error: NU1301: Unable to load the service index for source")
