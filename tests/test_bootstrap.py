# SPDX-License-Identifier: MIT
"""Exercises Bash bootstrap without installing packages or a game server.

Run from the repository root with:
    python3 -m unittest discover -s tests -v
"""

import os
import pathlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

_REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _run_bootstrap(
    variant: str,
    module_available: bool,
    *,
    bootstrap_hook: str = "",
    settings: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess[str], str]:
    """Runs the real bootstrap with isolated filesystem and command fixtures.

    Args:
        variant: The runtime script to exercise, either proton or wine.
        module_available: Whether the fixture permits importing a2s.
        bootstrap_hook: Optional shell command used to exercise command guards.
        settings: Player-check settings to pass to the bootstrap.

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
            if bootstrap_hook:
                stream.write(f"\nbootstrapHook() {{ {bootstrap_hook}; }}\n")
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
        python_version = f"{sys.version_info.major}.{sys.version_info.minor}"
        installer_guard = (
            'printf "PACKAGE_INSTALL_ATTEMPT: %s\\n" "$0 $*" '
            '>> "$COMMAND_TRACE"\nexit 42\n'
        )
        for name in (
            "pip",
            "pip3",
            f"pip{python_version}",
            "python",
            "python3",
            f"python{python_version}",
            "supervisorctl",
            "winecfg",
            "wineboot",
            "wine",
        ):
            command = commands / name
            if name.startswith("pip"):
                body = installer_guard
            elif name.startswith("python"):
                body = (
                    'if [ "$1" = "-m" ] && [ "$2" = "pip" ]; then\n'
                    + installer_guard
                    + "fi\n"
                    + f'exec {shlex.quote(sys.executable)} "$@"\n'
                )
            else:
                body = 'printf "%s\\n" "$0 $*" >> "$COMMAND_TRACE"\n'
            command.write_text("#!/bin/sh\n" + body, encoding="utf-8")
            command.chmod(0o755)
        home = root / "home"
        home.mkdir()
        environment = {
            **{
                key: value
                for key, value in os.environ.items()
                if key
                not in (
                    "UPDATE_CHECK_PLAYERS",
                    "RESTART_CHECK_PLAYERS",
                    "RESTART_CRON",
                    "STEAM_API_PUBLIC_IP",
                    "STEAM_API_KEY",
                )
            },
            "HOME": str(home),
            "PATH": os.pathsep.join((str(commands), os.environ["PATH"])),
            "PYTHONPATH": str(modules),
            "PYTHONNOUSERSITE": "1",
            "COMMAND_TRACE": str(trace),
            **(settings or {}),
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
                    variant,
                    module_available=True,
                    settings={"UPDATE_CHECK_PLAYERS": "true"},
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("PACKAGE_INSTALL_ATTEMPT:", commands)
                self.assertIn(
                    "supervisorctl start enshrouded-updater", commands
                )
                self.assertIn("Bootstrap complete", result.stdout)
            python_version = (
                f"{sys.version_info.major}.{sys.version_info.minor}"
            )
            installers = (
                "pip",
                "pip3",
                f"pip{python_version}",
                "python -m pip",
                "python3 -m pip",
                f"python{python_version} -m pip",
            )
            for installer in installers:
                with self.subTest(variant=variant, installer=installer):
                    _, commands = _run_bootstrap(
                        variant,
                        module_available=True,
                        settings={"UPDATE_CHECK_PLAYERS": "true"},
                        bootstrap_hook=(
                            f"{installer} install --no-index --no-deps "
                            "/nonexistent/bootstrap-test-package"
                        ),
                    )
                    self.assertIn("PACKAGE_INSTALL_ATTEMPT:", commands)

    def test_missing_dependency_allows_bootstrap_without_player_checks(self):
        configurations = (
            {},
            {"UPDATE_CHECK_PLAYERS": "false", "RESTART_CHECK_PLAYERS": "false"},
            {"STEAM_API_PUBLIC_IP": "192.0.2.1"},
            {"STEAM_API_KEY": "test-key"},
            {"RESTART_CRON": "0 4 * * *", "RESTART_CHECK_PLAYERS": "false"},
        )
        for variant in ("proton", "wine"):
            for settings in configurations:
                with self.subTest(variant=variant, settings=settings):
                    result, commands = _run_bootstrap(
                        variant, module_available=False, settings=settings
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(
                        "supervisorctl start enshrouded-updater", commands
                    )
                    self.assertIn("Bootstrap complete", result.stdout)
                    self.assertNotIn("python-a2s", result.stderr)
                    self.assertNotIn("PACKAGE_INSTALL_ATTEMPT:", commands)

    def test_unimportable_dependency_stops_player_aware_bootstrap(self):
        configurations = (
            {"UPDATE_CHECK_PLAYERS": "true"},
            {"RESTART_CHECK_PLAYERS": "true"},
            {"RESTART_CRON": "0 4 * * *"},
            {"RESTART_CRON": "0 4 * * *", "RESTART_CHECK_PLAYERS": "true"},
            {
                "UPDATE_CHECK_PLAYERS": "false",
                "RESTART_CHECK_PLAYERS": "false",
                "STEAM_API_PUBLIC_IP": "192.0.2.1",
                "STEAM_API_KEY": "test-key",
            },
        )
        for variant in ("proton", "wine"):
            for settings in configurations:
                with self.subTest(variant=variant, settings=settings):
                    result, commands = _run_bootstrap(
                        variant, module_available=False, settings=settings
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("python-a2s", result.stderr)
                    self.assertNotIn("supervisorctl", commands)
                    self.assertNotIn("Bootstrap complete", result.stdout)
                    self.assertNotIn("PACKAGE_INSTALL_ATTEMPT:", commands)


if __name__ == "__main__":
    unittest.main()
