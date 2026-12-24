"""Source launch helper regression tests; no packages downloaded or services installed."""
import importlib.util
from pathlib import Path
import socket
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

path = Path(__file__).resolve().parents[1] / "dev_web.py"
spec = importlib.util.spec_from_file_location("dev_web", path)
dev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dev)


class DevWebTests(unittest.TestCase):
    def test_existing_listener_is_not_touched(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            port = listener.getsockname()[1]
            with self.assertRaisesRegex(RuntimeError, str(port)):
                dev.require_free_port(port)
            # The original listener still works.
            with socket.create_connection(("127.0.0.1", port), timeout=2):
                conn, _ = listener.accept()
                conn.close()

    def test_registry_override_is_scoped_to_npm(self):
        with patch.object(dev, "run") as run, patch.object(dev, "PYTHON", Mock(is_file=lambda: True)):
            dev.setup("npm", "https://registry.example.test/")
            self.assertEqual(run.call_count, 4)
            for call in run.call_args_list[:3]:
                self.assertEqual(call.kwargs["env"]["npm_config_registry"], "https://registry.example.test/")
            self.assertNotIn("env", run.call_args_list[-1].kwargs)

    def test_early_exit_does_not_wait_for_full_deadline(self):
        with self.assertRaisesRegex(RuntimeError, "退出码 17"):
            dev.wait_json(Mock(poll=lambda: 17, returncode=17), "http://127.0.0.1:9999/", timeout=90)

    def test_stop_only_terminates_own_live_child(self):
        process = Mock(poll=lambda: None)
        dev.stop(process)
        process.terminate.assert_called_once()
        process.wait.assert_called_once_with(timeout=8)
        process.kill.assert_not_called()
        done = Mock(poll=lambda: 0)
        dev.stop(done)
        done.terminate.assert_not_called()

    def test_equal_ports_rejected_before_any_setup(self):
        with patch.object(sys, "argv", ["dev_web.py", "--web-port", "18780", "--gis-port", "18780"]), patch.object(dev, "setup") as setup:
            with self.assertRaises(SystemExit) as error:
                dev.main()
            self.assertEqual(error.exception.code, 2)
            setup.assert_not_called()


if __name__ == "__main__":
    unittest.main()
