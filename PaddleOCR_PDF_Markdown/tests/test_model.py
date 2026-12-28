from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import gui
from config import DEFAULT_CONFIG
from engine import Queue


class ModelTests(unittest.TestCase):
    def test_defaults_and_upgrade(self):
        app = gui.QApplication.instance() or gui.QApplication([])
        with tempfile.TemporaryDirectory() as d, patch.object(gui, "FILE", Path(d)/"queue.json"):
            q = Queue(d)
            q.options = dict(DEFAULT_CONFIG, model="PaddleOCR-VL-1.6")
            q.save(gui.FILE)
            w = gui.App()
            try:
                self.assertEqual(w.model.currentText(), "PaddleOCR-VL-1.8")
                self.assertEqual(w.q.options["model"], "PaddleOCR-VL-1.8")
                self.assertNotIn("vl18_checked", w.q.options)
                w.model.setCurrentText("PaddleOCR-VL-1.6")
                self.assertTrue(w.save_settings())
            finally:
                w.close()
            w = gui.App()
            try:
                self.assertEqual(w.model.currentText(), "PaddleOCR-VL-1.6")
            finally:
                w.close()

    def test_unfinished_queue(self):
        app = gui.QApplication.instance() or gui.QApplication([])
        with tempfile.TemporaryDirectory() as d, patch.object(gui, "FILE", Path(d)/"queue.json"):
            p = Path(d)/"a.pdf"
            p.touch()
            q = Queue(d)
            q.options = dict(DEFAULT_CONFIG, model="PaddleOCR-VL-1.6")
            q.add([p])
            q.save(gui.FILE)
            w = gui.App()
            try:
                self.assertEqual(w.model.currentText(), "PaddleOCR-VL-1.6")
                self.assertGreaterEqual(w.model.findText("PaddleOCR-VL-1.8"), 0)
            finally:
                w.close()
