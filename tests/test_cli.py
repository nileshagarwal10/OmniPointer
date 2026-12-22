import contextlib
import io
import sys
import types
import unittest
from unittest import mock

from omnipointer import cli


@unittest.skipUnless(sys.platform == "darwin", "macOS permissions")
class MacPermissionTests(unittest.TestCase):
    def permissions_command(self, accessibility, input_monitoring):
        from omnipointer.platforms import macos

        quartz = types.SimpleNamespace(CGPreflightListenEventAccess=lambda: input_monitoring,
                                       CGRequestListenEventAccess=mock.Mock())
        ax_trusted = mock.Mock(return_value=accessibility)
        out, code = io.StringIO(), 0
        with mock.patch.object(macos, "Q", quartz), mock.patch.object(macos, "_ax_trusted", ax_trusted), \
                mock.patch.object(cli.logging, "basicConfig"), contextlib.redirect_stdout(out):
            try:
                cli.main(["permissions"])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), ax_trusted, quartz.CGRequestListenEventAccess

    def test_missing_permissions_are_requested_and_explained(self):
        code, out, ax_trusted, request_listen = self.permissions_command(False, False)
        self.assertEqual(code, 1)  # the installer opens System Settings when this fails
        ax_trusted.assert_called_once_with(prompt=True)
        request_listen.assert_called_once_with()
        self.assertIn("Device Control and Data Access", out)
        self.assertIn("Input Monitoring", out)

    def test_granted_permissions_are_not_requested_again(self):
        code, out, _, request_listen = self.permissions_command(True, True)
        self.assertEqual(code, 0)
        request_listen.assert_not_called()
        self.assertNotIn("missing", out)


class PermissionCheckFailureTests(unittest.TestCase):
    """Runs everywhere: macOS is simulated, so the check failing can't crash host/join."""

    def test_failed_check_explains_and_exits_nonzero(self):
        backend = types.ModuleType("omnipointer.platforms.macos")
        backend.missing_permissions = mock.Mock(side_effect=KeyError("AXIsProcessTrustedWithOptions"))
        backend.permissions_help = lambda missing: "HELP " + ", ".join(missing)
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {"omnipointer.platforms.macos": backend}), \
                mock.patch.object(cli.sys, "platform", "darwin"), \
                mock.patch.object(cli.logging, "basicConfig"), contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as cm:
                cli.main(["permissions"])
        self.assertEqual(cm.exception.code, 1)   # the installer then opens System Settings
        self.assertIn("Couldn't check the macOS permissions", out.getvalue())
        self.assertIn("HELP Accessibility, Input Monitoring", out.getvalue())


if __name__ == "__main__":
    unittest.main()
