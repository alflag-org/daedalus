import importlib.util
import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "roles/components/mysql_router/files/mysql-router-status.py"
SPEC = importlib.util.spec_from_file_location("mysql_router_status", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class MySQLRouterStatusTests(unittest.TestCase):
    def test_monitor_emits_only_one_health_bit(self):
        with (
            mock.patch("themis.mysql.router.Router") as router,
            mock.patch.object(sys, "path", sys.path.copy()),
            mock.patch.object(sys, "argv", ["probe", "monitor"]),
            redirect_stdout(io.StringIO()) as output,
            redirect_stderr(io.StringIO()) as error,
        ):
            router.return_value.status.side_effect = [
                mock.Mock(healthy=True),
                RuntimeError("private diagnostic"),
            ]
            MODULE.main()
            MODULE.main()
        self.assertEqual(output.getvalue(), "1\n0\n")
        self.assertEqual(error.getvalue(), "")

    def test_monitor_refuses_extra_arguments_before_querying(self):
        with (
            mock.patch("themis.mysql.router.Router") as router,
            mock.patch.object(sys, "path", sys.path.copy()),
            mock.patch.object(sys, "argv", ["probe", "monitor", "--user", "root"]),
            redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit),
        ):
            MODULE.main()
        router.assert_not_called()
