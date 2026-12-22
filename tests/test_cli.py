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


if __name__ == "__main__":
    unittest.main()
