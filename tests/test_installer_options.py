"""The command line options and the installed data folder that the Setup program relies on."""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
# rc_manager picks its data folder once, at its first import. This module is often the first to import it (it sorts
# first in discover), so without this every later test would read and write the real hosts.json next to rc_manager.py.
os.environ.setdefault("RC_DATA_DIR", tempfile.mkdtemp(prefix="rc_installer_test_"))
import rc_manager  # noqa: E402


class ParseArgsTests(unittest.TestCase):
    def test_normal_start(self):
        self.assertEqual(rc_manager.parse_args([]), (None, None))

    def test_drive_pick_modes(self):
        self.assertEqual(rc_manager.parse_args(["--drive-pick", "map"]), ("drive-pick", "map"))
        self.assertEqual(rc_manager.parse_args(["--drive-pick", "disconnect"]), ("drive-pick", "disconnect"))

    def test_drive_pick_rejects_unknown_mode(self):
        self.assertEqual(rc_manager.parse_args(["--drive-pick", "format"]), (None, None))
        self.assertEqual(rc_manager.parse_args(["--drive-pick"]), (None, None))

    def test_local_dir_existing_folder(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(rc_manager.parse_args(["--local-dir", d]), ("local-dir", os.path.abspath(d)))
            self.assertEqual(rc_manager.parse_args(["--local-dir", f'"{d}"']), ("local-dir", os.path.abspath(d)))

    def test_local_dir_missing_folder_is_ignored(self):
        self.assertEqual(rc_manager.parse_args(["--local-dir", r"C:\no\such\folder\here"]), (None, None))

    def test_unknown_options_are_ignored(self):
        self.assertEqual(rc_manager.parse_args(["--whatever", "x"]), (None, None))


class InstalledDataFolderTests(unittest.TestCase):
    """An installed RC.exe reads rc_data_dir.txt (written by Setup) to find where servers and logins live."""

    def app_dir(self, exe_folder, env=None):
        code = ("import sys; sys.frozen = True; sys.executable = r'%s'; sys.path.insert(0, r'%s'); "
                "import rc_manager; print(rc_manager.APP_DIR)" % (os.path.join(exe_folder, "RC.exe"), ROOT))
        environ = {k: v for k, v in os.environ.items() if k != "RC_DATA_DIR"}
        environ.update(env or {})
        out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, env=environ, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.strip().splitlines()[-1]

    def test_data_folder_file_is_used_and_created(self):
        with tempfile.TemporaryDirectory() as d:
            data = os.path.join(d, "my data")
            with open(os.path.join(d, "rc_data_dir.txt"), "w", encoding="utf-8") as f:
                f.write(data + "\n")
            self.assertEqual(os.path.normcase(self.app_dir(d)), os.path.normcase(data))
            self.assertTrue(os.path.isdir(data))

    def test_no_file_keeps_data_next_to_the_exe(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(os.path.normcase(self.app_dir(d)), os.path.normcase(d))

    def test_environment_variable_wins(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as other:
            with open(os.path.join(d, "rc_data_dir.txt"), "w", encoding="utf-8") as f:
                f.write(os.path.join(d, "data"))
            self.assertEqual(os.path.normcase(self.app_dir(d, {"RC_DATA_DIR": other})), os.path.normcase(other))

    def test_environment_variables_in_the_path_are_expanded(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "rc_data_dir.txt"), "w", encoding="utf-8") as f:
                f.write(r"%RC_TEST_BASE%\RC")
            base = os.path.join(d, "base")
            got = self.app_dir(d, {"RC_TEST_BASE": base})
            self.assertEqual(os.path.normcase(got), os.path.normcase(os.path.join(base, "RC")))


if __name__ == "__main__":
    unittest.main()
