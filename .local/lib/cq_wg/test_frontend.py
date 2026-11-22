import contextlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from textual.widgets import Button, DataTable, Static
from typer.testing import CliRunner

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cq_wg import backend, cli
from cq_wg.dashboard import ConfirmAction, WireGuardApp


STATUS = {
    "profiles": {"home": "wg-home", "full": "wg-full"},
    "desired": "home", "active": ["wg-home"], "source": "automatic",
    "level": "ok", "detail": "latest handshake 9s ago", "fresh": True, "age_seconds": 2,
}


class CliTest(unittest.TestCase):
    def test_help_and_subcommand_dispatch(self):
        with patch.object(backend, "command", return_value=["fixture"]) as command, patch(
            "subprocess.run", return_value=subprocess.CompletedProcess([], 2)
        ) as run:
            self.assertIn("reconnect", CliRunner().invoke(cli.app, []).stdout)
            command.assert_not_called()
            result = CliRunner().invoke(cli.app, ["reset", "wg-full", "--dry-run", "--target", "10.1.0.1", "--ping-count", "2"])
            self.assertEqual(result.exit_code, 2)
            command.assert_called_once_with("reset", "wg-full", "--dry-run", "--target", "10.1.0.1",
                                            "--ping-count", "2")
            run.assert_called_once_with(["fixture"])

    def test_config_dispatch(self):
        with patch.object(cli, "run") as run:
            self.assertEqual(CliRunner().invoke(cli.app, ["config"]).exit_code, 0)
            run.assert_called_once_with("config")

    def test_status_builds_no_sudo_command(self):
        with patch.object(Path, "is_file", return_value=True), patch.object(os, "geteuid", return_value=1000):
            self.assertEqual(backend.command("status", "--json"), [str(backend.CONTROLLER), "status", "--json"])
            self.assertEqual(backend.command("config"), [str(backend.CONTROLLER), "config"])
            self.assertEqual(backend.command("full"), ["sudo", str(backend.CONTROLLER), "full"])

    def test_missing_controller_is_actionable(self):
        with patch.object(Path, "is_file", return_value=False):
            result = CliRunner().invoke(cli.app, ["status"])
        self.assertEqual(result.exit_code, 1)
        self.assertIn(backend.INSTALL, result.stderr)

    def test_legacy_portal_entry_points_to_shared_workflow(self):
        path = Path(__file__).resolve().parents[3] / ".config/zsh/.zshrc"
        self.assertIn('"$HOME/.local/lib/cq-wg/portal" "$@"', path.read_text())
        with patch.object(Path, "is_file", return_value=True):
            self.assertEqual(backend.command("portal", "--url", "http://example.test"),
                             [str(backend.PORTAL), "--url", "http://example.test"])

    def test_portal_cleans_up_after_submission_or_interrupt(self):
        for key in (b"\n", b"\x03"):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as folder:
                import pty

                directory = Path(folder)
                sudo = directory / "sudo"
                sudo.write_text('#!/bin/sh\nprintf "%s\\n" "$2 ${3:-}" >> "$TEST_LOG"\n'
                                '[ "$2" != portal-start ] || echo test-token\n')
                opener = directory / "xdg-open"
                opener.write_text("#!/bin/sh\nexit 0\n")
                for command in (sudo, opener):
                    command.chmod(0o755)
                log = directory / "log"
                pid, terminal = pty.fork()
                if pid == 0:
                    os.execve(str(backend.PORTAL), [str(backend.PORTAL), "--url", "http://example.test"],
                              {**os.environ, "PATH": f"{directory}:{os.environ['PATH']}", "TEST_LOG": str(log)})
                try:
                    import select

                    output = b""
                    deadline = time.monotonic() + 4
                    while b"Press Enter" not in output:
                        readable, _, _ = select.select([terminal], [], [], max(0, deadline - time.monotonic()))
                        self.assertTrue(readable, output)
                        output += os.read(terminal, 4096)
                    os.write(terminal, key)
                    while True:
                        child, _ = os.waitpid(pid, os.WNOHANG)
                        if child:
                            pid = None
                            break
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(0.02)
                    self.assertEqual(log.read_text().splitlines(), ["portal-start ", "portal-end test-token"])
                finally:
                    os.close(terminal)
                    if pid:
                        import signal
                        os.kill(pid, signal.SIGKILL)
                        os.waitpid(pid, 0)


class DashboardTest(unittest.IsolatedAsyncioTestCase):
    async def test_cached_status_and_cancel(self):
        for size in ((116, 32), (80, 24)):
            with self.subTest(size=size), patch.object(backend, "status", return_value=STATUS), patch.object(
                backend, "command"
            ) as command:
                app = WireGuardApp()
                async with app.run_test(size=size) as pilot:
                    self.assertEqual(app.query_one(DataTable).row_count, 2)
                    await pilot.press("down")
                    self.assertEqual(app.selected, "full")
                    await pilot.press("r")
                    self.assertEqual(app.selected, "full")
                    app.request_action("repair")
                    await pilot.pause()
                    self.assertIsInstance(app.screen, ConfirmAction)
                    self.assertEqual(app.screen.focused.id, "cancel")
                    app.action_refresh()
                    await pilot.press("escape")
                    await pilot.pause()
                    self.assertNotIsInstance(app.screen, ConfirmAction)
                    command.assert_not_called()

    async def test_confirmation_and_failed_output_return_to_dashboard(self):
        result = subprocess.CompletedProcess([], 1, stdout="Endpoint route blocked")
        with patch.object(backend, "status", return_value=STATUS), patch.object(
            backend, "command", return_value=["fixture"]
        ) as command:
            app = WireGuardApp()
            async with app.run_test() as pilot:
                app.request_action("full")
                await pilot.pause()
                with patch.object(app, "suspend", side_effect=contextlib.nullcontext), patch(
                    "subprocess.run", return_value=result
                ):
                    await pilot.click("#confirm")
                    await pilot.pause()
                self.assertNotIsInstance(app.screen, ConfirmAction)
                self.assertIn("Endpoint route blocked", app.last_output)
                command.assert_called_once_with("full")
                with patch.object(app, "suspend", side_effect=contextlib.nullcontext), patch(
                    "subprocess.run", side_effect=KeyboardInterrupt
                ):
                    await pilot.press("d")
                self.assertIn("Exit 130", app.last_output)

    async def test_unavailable_snapshot_disables_profile_actions(self):
        with patch.object(backend, "status", side_effect=backend.ControllerError(backend.INSTALL)):
            app = WireGuardApp()
            async with app.run_test():
                self.assertIn(backend.INSTALL, app.query_one("#output", Static).render().plain)
                self.assertTrue(app.query_one("#diagnose", Button).disabled)


if __name__ == "__main__":
    unittest.main()
