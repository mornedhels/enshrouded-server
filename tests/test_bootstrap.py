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


class BootstrapDependencyTests(unittest.TestCase):
    """Runs each bootstrap scenario against both Wine and Proton."""

    def test_bootstrap_does_not_install_packages_at_startup(self):
        """Verifies startup uses a2s without installing packages."""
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

    def test_command_guards_detect_package_install_attempts(self):
        """Verifies guards detect pip launchers and Python module installs."""
        python_version = f"{sys.version_info.major}.{sys.version_info.minor}"
        installers = (
            "pip",
            "pip3",
            f"pip{python_version}",
            "python -m pip",
            "python3 -m pip",
            f"python{python_version} -m pip",
        )
        for variant in ("proton", "wine"):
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
        """Verifies startup permits missing a2s without player checks."""
        configurations = {
            "default_settings": {},
            "player_checks_disabled": {
                "UPDATE_CHECK_PLAYERS": "false",
                "RESTART_CHECK_PLAYERS": "false",
            },
            "legacy_ip_only": {"STEAM_API_PUBLIC_IP": "192.0.2.1"},
            "legacy_key_only": {"STEAM_API_KEY": "test-key"},
            "scheduled_restart_without_player_checks": {
                "RESTART_CRON": "0 4 * * *",
                "RESTART_CHECK_PLAYERS": "false",
            },
        }
        for variant in ("proton", "wine"):
            for case, settings in configurations.items():
                with self.subTest(variant=variant, case=case):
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
        """Verifies missing a2s blocks startup with player checks enabled."""
        configurations = {
            "protected_updates": {"UPDATE_CHECK_PLAYERS": "true"},
            "protected_restarts": {"RESTART_CHECK_PLAYERS": "true"},
            "scheduled_restart_with_default_player_checks": {
                "RESTART_CRON": "0 4 * * *",
            },
            "scheduled_restart_with_explicit_player_checks": {
                "RESTART_CRON": "0 4 * * *",
                "RESTART_CHECK_PLAYERS": "true",
            },
            "legacy_settings_override_disabled_checks": {
                "UPDATE_CHECK_PLAYERS": "false",
                "RESTART_CHECK_PLAYERS": "false",
                "STEAM_API_PUBLIC_IP": "192.0.2.1",
                "STEAM_API_KEY": "test-key",
            },
        }
        for variant in ("proton", "wine"):
            for case, settings in configurations.items():
                with self.subTest(variant=variant, case=case):
                    result, commands = _run_bootstrap(
                        variant, module_available=False, settings=settings
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("python-a2s", result.stderr)
                    self.assertNotIn("supervisorctl", commands)
                    self.assertNotIn("Bootstrap complete", result.stdout)
                    self.assertNotIn("PACKAGE_INSTALL_ATTEMPT:", commands)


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
        bootstrap = _prepare_scripts(root, variant, bootstrap_hook)
        _prepare_command_guards(root)
        environment = _prepare_environment(root, module_available, settings)

        result = subprocess.run(
            ["bash", str(bootstrap)],
            env=environment,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        trace = root / "commands.log"
        commands = trace.read_text(encoding="utf-8") if trace.exists() else ""
        return result, commands


def _prepare_scripts(
    root: pathlib.Path, variant: str, bootstrap_hook: str
) -> pathlib.Path:
    """Copies real bootstrap scripts and stubs unrelated setup operations.

    Args:
        root: Temporary directory containing this run's fixtures.
        variant: The runtime script to copy, either proton or wine.
        bootstrap_hook: Shell command to run as the hook, or empty for a no-op.

    Returns:
        The path to the copied bootstrap entry point.
    """
    scripts = root / "scripts"
    scripts.mkdir()
    defaults = _REPOSITORY_ROOT / "scripts/default"
    for name in ("common", "defaults", "enshrouded-bootstrap-shared"):
        shutil.copy2(defaults / name, scripts / name)
    bootstrap = scripts / "enshrouded-bootstrap"
    source = _REPOSITORY_ROOT / "scripts" / variant / bootstrap.name
    shutil.copy2(source, bootstrap)

    # Preserve the real dependency check while isolating config, cron and hooks.
    shared = scripts / "enshrouded-bootstrap-shared"
    with shared.open("a", encoding="utf-8") as stream:
        stream.write("""
prepareEnshroudedAppFolders() { :; }
updateOrCreateEnshroudedServerConfig() { :; }
initCrontab() { :; }
""")
        hook = bootstrap_hook or ":"
        stream.write(f"\nbootstrapHook() {{ {hook}; }}\n")
    return bootstrap


def _prepare_command_guards(root: pathlib.Path) -> None:
    """Creates guarded Python/pip commands and harmless runtime stand-ins.

    Args:
        root: Temporary directory in which to create the bin directory.
    """
    python_version = f"{sys.version_info.major}.{sys.version_info.minor}"
    installer_guard = """\
printf "PACKAGE_INSTALL_ATTEMPT: %s\\n" "$0 $*" >> "$COMMAND_TRACE"
exit 42
"""
    python_guard = f"""\
if [ "$1" = "-m" ] && [ "$2" = "pip" ]; then
{installer_guard}fi
exec {shlex.quote(sys.executable)} "$@"
"""
    record_command = 'printf "%s\\n" "$0 $*" >> "$COMMAND_TRACE"\n'
    pip_names = ("pip", "pip3", f"pip{python_version}")
    python_names = ("python", "python3", f"python{python_version}")
    runtime_names = ("supervisorctl", "winecfg", "wineboot", "wine")

    bodies = dict.fromkeys(pip_names, installer_guard)
    bodies.update(dict.fromkeys(python_names, python_guard))
    bodies.update(dict.fromkeys(runtime_names, record_command))
    commands = root / "bin"
    commands.mkdir()
    for name, body in bodies.items():
        command = commands / name
        command.write_text("#!/bin/sh\n" + body, encoding="utf-8")
        command.chmod(0o755)


def _prepare_environment(
    root: pathlib.Path,
    module_available: bool,
    settings: dict[str, str] | None,
) -> dict[str, str]:
    """Isolates HOME, Python imports and player-check settings from the host.

    Args:
        root: Temporary directory in which to create HOME and Python fixtures.
        module_available: Whether the fixture permits importing a2s.
        settings: Player-check overrides, or None to use bootstrap defaults.

    Returns:
        Environment variables for the bootstrap subprocess, including command
        guards on PATH and the fixture module directory on PYTHONPATH.
    """
    home = root / "home"
    home.mkdir()
    modules = root / "modules"
    modules.mkdir()
    module = ""
    if not module_available:
        module = "raise ImportError('a2s unavailable')\n"
    (modules / "a2s.py").write_text(module, encoding="utf-8")

    environment = os.environ.copy()
    for name in (
        "UPDATE_CHECK_PLAYERS",
        "RESTART_CHECK_PLAYERS",
        "RESTART_CRON",
        "STEAM_API_PUBLIC_IP",
        "STEAM_API_KEY",
    ):
        environment.pop(name, None)
    environment.update(
        {
            "HOME": str(home),
            "PATH": os.pathsep.join((str(root / "bin"), os.environ["PATH"])),
            "PYTHONPATH": str(modules),
            "PYTHONNOUSERSITE": "1",
            "COMMAND_TRACE": str(root / "commands.log"),
        }
    )
    environment.update(settings or {})
    return environment


if __name__ == "__main__":
    unittest.main()
