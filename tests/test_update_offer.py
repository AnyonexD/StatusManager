import logging
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import status_manager as app


class UpdateOfferTests(unittest.TestCase):
    def test_ignores_restored_release_and_offers_its_successor(self):
        with tempfile.TemporaryDirectory() as temp:
            executable = Path(temp) / "StatusManager.exe"
            state_dir = app.updates.directory(executable)
            state_dir.mkdir()
            app.updates.write_state(state_dir, {"restored": True, "skipped": ["2.4.0"]})
            logger = logging.getLogger("test-statusmanager-update")
            close = Mock()

            def release(version):
                return {
                    "tag_name": version, "prerelease": False, "draft": False,
                    "assets": [{"name": "StatusManager.exe", "browser_download_url": "unused.exe"}],
                }

            with (
                patch.object(app.sys, "executable", str(executable)),
                patch.object(app.threading, "Thread",
                             side_effect=lambda *, target, daemon: SimpleNamespace(start=target)),
                patch.object(app, "_request_json", side_effect=[release("v2.4.0"), release("v2.4.1")]) as get,
                patch.object(app.py, "confirm", return_value="Depois") as confirm,
            ):
                app.verificar_atualizacao_em_background(logger, close)
                confirm.assert_not_called()
                app.verificar_atualizacao_em_background(logger, close)
                confirm.assert_called_once()
                self.assertIn("v2.4.1", confirm.call_args.kwargs["text"])
                self.assertEqual([call.args[0] for call in get.call_args_list], [app.GITHUB_LATEST_RELEASE_API] * 2)
            close.assert_not_called()

    def test_prerelease_is_never_offered_automatically(self):
        with patch.object(app, "_request_json", return_value={
            "tag_name": "v2.4.0-rc.1", "prerelease": True,
            "assets": [{"name": "StatusManager.exe", "browser_download_url": "unused.exe"}],
        }):
            with self.assertRaisesRegex(ValueError, "estáveis"):
                app.buscar_release_mais_recente()


if __name__ == "__main__":
    unittest.main()
