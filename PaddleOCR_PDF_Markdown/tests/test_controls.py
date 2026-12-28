import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import gui
import engine as e


class Controls(unittest.TestCase):
    def setUp(self):
        self.app = gui.QApplication.instance() or gui.QApplication([])
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.enterContext(patch.object(gui, "FILE", self.root / "state"))
        self.enterContext(patch.object(gui, "load_config", return_value=dict(
            output_dir=d.name, model="PP-StructureV3", prettify_markdown=True,
            use_chart_recognition=True, download_images=False)))
        self.enterContext(patch.object(gui, "warn"))
        self.enterContext(patch.object(gui, "ask", return_value=True))
        self.shutdown = self.enterContext(patch("gui.subprocess.call", return_value=0))
        self.enterContext(patch.object(gui, "convert", return_value=("ok", "ok")))
        w = self.w = gui.App()
        w.timer.stop()
        w.checks["awake"].setChecked(False)
        self.addCleanup(w.close)
        w.q.accounts = [e.Account("A")]
        for i in range(2):
            (self.root / f"{i}.pdf").touch()
        w.add([d.name])

    def test_close_write_failure(self):
        w = self.w
        w.begin()
        event = Mock()
        with patch.object(w.q, "save", side_effect=OSError()):
            w.closeEvent(event)
        event.ignore.assert_called_once()
        self.assertTrue(w.timer.isActive())

    def test_dispatch_write_failure(self):
        w = self.w
        w.begin()
        with patch.object(w.q, "save", side_effect=OSError()):
            w.tick()
        self.assertFalse(w.calls)
        gui.warn.assert_called_once()
        self.assertEqual(w.q.mode, "暂停")
        self.assertFalse(w.q.books[0].owner)
        self.assertEqual(w.q.books[0].state, e.READY)

    def test_pool_failure(self):
        w = self.w
        w.begin()
        with patch.object(w.pool, "submit", side_effect=RuntimeError()):
            w.tick()
        self.assertEqual(w.q.mode, "暂停")
        self.assertEqual(w.q.books[0].state, e.READY)
        self.assertFalse(w.calls)

    def test_change_folder_failed_only(self):
        w = self.w
        w.q.books[0].state = e.FAIL
        w.folder.setText(str(self.root / "new"))
        w.begin(True)
        self.assertFalse(w.active())
        gui.warn.assert_called_once()

    def test_stop_remove(self):
        w = self.w
        w.begin()
        w.tick()
        w.grid.selectRow(1)
        w.remove()
        self.assertEqual(len(w.q.books), 1)
        w.halt()
        w.calls["A"][0].result(2)
        w.tick()
        self.assertFalse(w.active())
        self.assertEqual(e.Queue.load(gui.FILE).mode, "空闲")

    def test_shutdown(self):
        w = self.w
        for state, ok, armed in [(e.SKIP, 0, False), (e.FAIL, 1, False),
                                 (e.DONE, 1, True), (e.DONE, 1, True)]:
            w.shutdown.setChecked(True)
            w.begin()
            for b in w.q.books:
                b.state = state
            w.q.accounts[0].ok = ok
            with patch("gui.time.time", return_value=1800000000):
                w.tick()
            self.assertEqual(w.off_at, 1800000090 if armed else 0)
            if armed and not getattr(self, "cancelled", False):
                w.stop.click()
                self.assertFalse(w.off_at)
                self.cancelled = True
                self.shutdown.assert_not_called()
        with patch("gui.time.time", return_value=1800000091):
            w.tick()
        if os.name == "nt":
            self.shutdown.assert_called_once()

    @unittest.skipUnless(os.name == "nt", "Windows")
    def test_rejected_power(self):
        with patch.object(gui.ctypes.windll.kernel32, "SetThreadExecutionState", return_value=0):
            self.w.set_power(True)
            self.assertFalse(self.w.power)

