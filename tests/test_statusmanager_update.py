import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import statusmanager_update as updates


class VersionSwitchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.target = self.root / "StatusManager.exe"
        self.source = self.root / "Pilot.exe"
        self.sheet = self.root / "Dados.xlsx"
        self.target.write_bytes(b"production")
        self.source.write_bytes(b"pilot")
        self.sheet.write_bytes(b"original workbook")
        self.wait = lambda target: None

    def install(self):
        updates.change_version(self.source, self.target, "2.4.0-rc.1", wait=self.wait)

    def restore(self):
        updates.change_version(updates.recovery_exe(self.target), self.target,
                               "2.4.0-rc.1", rollback=True, wait=self.wait)

    def test_install_and_rollback_preserve_data_and_skip_only_reverted_release(self):
        self.install()
        self.assertEqual(self.target.read_bytes(), b"pilot")
        self.assertTrue(updates.can_rollback(self.target))
        self.restore()
        self.assertEqual(self.target.read_bytes(), b"production")
        self.assertEqual(self.sheet.read_bytes(), b"original workbook")
        self.assertFalse(updates.can_rollback(self.target))
        self.assertFalse(updates.is_new_update(self.target, "2.1.9", "v2.4.0-rc.1"))
        self.assertTrue(updates.is_new_update(self.target, "2.1.9", "v2.4.0"))

    def test_failed_replacement_leaves_current_installation_and_previous_backup(self):
        self.install()
        before = updates.read_state(self.target)
        self.source.write_bytes(b"another build")
        copy = updates.atomic_copy

        def fail_on_final_replacement(source, target, expected):
            if target == self.target:
                raise PermissionError("simulated locked executable")
            copy(source, target, expected)

        with patch.object(updates, "atomic_copy", side_effect=fail_on_final_replacement):
            with self.assertRaises(PermissionError):
                self.install()
        self.assertEqual(self.target.read_bytes(), b"pilot")
        self.assertEqual(updates.read_state(self.target), before)
        self.restore()
        self.assertEqual(self.target.read_bytes(), b"production")

    def test_corrupt_backup_cannot_replace_running_version(self):
        self.install()
        backup = updates.read_state(self.target)["previous"]
        (updates.directory(self.target) / f"{backup}.exe").write_bytes(b"damaged")
        with self.assertRaises(ValueError):
            self.restore()
        self.assertEqual(self.target.read_bytes(), b"pilot")

    def test_active_installation_is_left_untouched(self):
        def busy(target):
            raise OSError("simulated active app")

        with self.assertRaises(OSError):
            updates.change_version(self.source, self.target, "2.4.0-rc.1", wait=busy)
        self.assertEqual(self.target.read_bytes(), b"production")
        self.assertFalse(updates.recovery_exe(self.target).exists())

    def test_version_order(self):
        self.assertLess(updates.version_key("v2.4.0-rc.1"), updates.version_key("2.4.0"))
        self.assertLess(updates.version_key("v2.4.0-rc.2"), updates.version_key("2.4.0-rc.10"))


if __name__ == "__main__":
    unittest.main()
