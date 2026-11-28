import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class BootstrapDependencyTests(unittest.TestCase):
    def run_bootstrap(self, variant, module_available):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scripts = root / "scripts"
            scripts.mkdir()
            for name in ("common", "defaults", "enshrouded-bootstrap-shared"):
                shutil.copy2(ROOT / "scripts/default" / name, scripts / name)
            shutil.copy2(
                ROOT / "scripts" / variant / "enshrouded-bootstrap",
                scripts / "enshrouded-bootstrap",
            )
            # Keep the real bootstrap and dependency check; isolate unrelated
            # filesystem/configuration changes and cron installation.
            with (scripts / "enshrouded-bootstrap-shared").open("a") as stream:
                stream.write("""
prepareEnshroudedAppFolders() { :; }
updateOrCreateEnshroudedServerConfig() { :; }
initCrontab() { :; }
bootstrapHook() { :; }
""")
            modules = root / "modules"
            modules.mkdir()
            (modules / "a2s.py").write_text(
                "" if module_available else "raise ImportError('a2s unavailable')\n"
            )
            commands = root / "bin"
            commands.mkdir()
            trace = root / "commands.log"
            for name in ("pip3", "supervisorctl", "winecfg", "wineboot", "wine"):
                command = commands / name
                command.write_text(
                    '#!/bin/sh\nprintf "%s\\n" "$0 $*" >> "$COMMAND_TRACE"\n'
                    + ("exit 42\n" if name == "pip3" else "exit 0\n")
                )
                command.chmod(0o755)
            home = root / "home"
            home.mkdir()
            environment = {
                **os.environ,
                "HOME": str(home),
                "PATH": f"{commands}:{os.environ['PATH']}",
                "PYTHONPATH": str(modules),
                "PYTHONNOUSERSITE": "1",
                "COMMAND_TRACE": str(trace),
            }
            result = subprocess.run(
                ["bash", str(scripts / "enshrouded-bootstrap")],
                env=environment,
                capture_output=True,
                text=True,
                timeout=10,
            )
            return result, trace.read_text() if trace.exists() else ""

    def test_bootstrap_does_not_install_packages_at_startup(self):
        for variant in ("proton", "wine"):
            with self.subTest(variant=variant):
                result, commands = self.run_bootstrap(variant, True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("pip3", commands)
                self.assertIn("supervisorctl start enshrouded-updater", commands)
                self.assertIn("Bootstrap complete", result.stdout)

    def test_unimportable_dependency_stops_bootstrap_before_updater(self):
        for variant in ("proton", "wine"):
            with self.subTest(variant=variant):
                result, commands = self.run_bootstrap(variant, False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("python-a2s", result.stderr)
                self.assertNotIn("supervisorctl", commands)
                self.assertNotIn("Bootstrap complete", result.stdout)
                self.assertNotIn("pip3", commands)


if __name__ == "__main__":
    unittest.main()
