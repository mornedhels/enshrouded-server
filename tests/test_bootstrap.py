# SPDX-License-Identifier: MIT
"""Exercises Bash bootstrap without installing packages or a game server.

Run from the repository root with:
    python3 -m unittest discover -s tests -v
"""

import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

_REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _run_bootstrap(
    variant: str, module_available: bool
) -> tuple[subprocess.CompletedProcess[str], str]:
    """Runs the real bootstrap with isolated filesystem and command fixtures.

    Args:
        variant: The runtime script to exercise, either proton or wine.
        module_available: Whether the fixture permits importing a2s.

    Returns:
        The bootstrap process result and the external commands it invoked.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = pathlib.Path(directory)
        scripts = root / "scripts"
        scripts.mkdir()
        for name in ("common", "defaults", "enshrouded-bootstrap-shared"):
            shutil.copy2(
                _REPOSITORY_ROOT / "scripts/default" / name, scripts / name
            )
        shutil.copy2(
            _REPOSITORY_ROOT / "scripts" / variant / "enshrouded-bootstrap",
            scripts / "enshrouded-bootstrap",
        )
        # Keep the real bootstrap and dependency check; isolate unrelated
        # filesystem/configuration changes and cron installation.
        with (scripts / "enshrouded-bootstrap-shared").open(
            "a", encoding="utf-8"
        ) as stream:
            stream.write("""
prepareEnshroudedAppFolders() { :; }
updateOrCreateEnshroudedServerConfig() { :; }
initCrontab() { :; }
bootstrapHook() { :; }
""")
        modules = root / "modules"
        modules.mkdir()
        (modules / "a2s.py").write_text(
            ""
            if module_available
            else "raise ImportError('a2s unavailable')\n",
            encoding="utf-8",
        )
        commands = root / "bin"
        commands.mkdir()
        trace = root / "commands.log"
        for name in ("pip3", "supervisorctl", "winecfg", "wineboot", "wine"):
            command = commands / name
            command.write_text(
                '#!/bin/sh\nprintf "%s\\n" "$0 $*" >> "$COMMAND_TRACE"\n'
                + ("exit 42\n" if name == "pip3" else "exit 0\n"),
                encoding="utf-8",
            )
            command.chmod(0o755)
        home = root / "home"
        home.mkdir()
        environment = {
            **os.environ,
            "HOME": str(home),
            "PATH": os.pathsep.join((str(commands), os.environ["PATH"])),
            "PYTHONPATH": str(modules),
            "PYTHONNOUSERSITE": "1",
            "COMMAND_TRACE": str(trace),
        }
        result = subprocess.run(
            ["bash", str(scripts / "enshrouded-bootstrap")],
            env=environment,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return (
            result,
            trace.read_text(encoding="utf-8") if trace.exists() else "",
        )


class BootstrapDependencyTests(unittest.TestCase):
    """Runs each bootstrap scenario against both Wine and Proton."""

    def test_bootstrap_does_not_install_packages_at_startup(self):
        for variant in ("proton", "wine"):
            with self.subTest(variant=variant):
                result, commands = _run_bootstrap(
                    variant, module_available=True
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("pip3", commands)
                self.assertIn(
                    "supervisorctl start enshrouded-updater", commands
                )
                self.assertIn("Bootstrap complete", result.stdout)

    def test_unimportable_dependency_stops_bootstrap_before_updater(self):
        for variant in ("proton", "wine"):
            with self.subTest(variant=variant):
                result, commands = _run_bootstrap(
                    variant, module_available=False
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("python-a2s", result.stderr)
                self.assertNotIn("supervisorctl", commands)
                self.assertNotIn("Bootstrap complete", result.stdout)
                self.assertNotIn("pip3", commands)


if __name__ == "__main__":
    unittest.main()
