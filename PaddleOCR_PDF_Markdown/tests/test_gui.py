import os, tempfile, time, unittest, threading
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import gui
from engine import Account, Queue, DONE, SKIP


class GuiTest(unittest.TestCase):
    def test_batch(self):
        app = gui.QApplication.instance() or gui.QApplication([])
        with tempfile.TemporaryDirectory() as d, patch.object(
            gui, "FILE", Path(d) / "state.json"
        ), patch.object(
            gui,
            "load_config",
            return_value=dict(
                output_dir=d,
                model="PaddleOCR-VL-1.6",
                prettify_markdown=True,
                download_images=False,
                use_chart_recognition=False,
            ),
        ):
            w = gui.App()
            w.timer.stop()
            w.show()
            app.processEvents()
            w.q.accounts = [Account("A", "A"), Account("B", "B")]
            w.checks["awake"].setChecked(False)
            for i in range(10):
                (Path(d) / f"{i}.pdf").touch()
            w.add([d])
            barrier = threading.Barrier(2)
            calls = []

            def fake(key, path, out, options):
                p = Path(path)
                calls.append((key, p.name))
                if p.stem in ("0", "1") and sum(s == p.name for _, s in calls) == 1:
                    barrier.wait(timeout=2)
                if int(p.stem) % 2 == 0 and sum(s == p.name for _, s in calls) == 1:
                    return "retry", "服务器繁忙"
                Path(out).write_text("OK")
                return "ok", "成功"

            with patch.object(gui, "convert", fake):
                w.run.click()
                w.tick()
                self.assertEqual(len(w.calls), 2)
                w.pause.click()
                w.tick()
                w.pause.click()
                p = Path(d) / "11.pdf"
                p.touch()
                w.add([str(p)])
                for _ in range(200):
                    time.sleep(0.01)
                    w.tick()
                    app.processEvents()
                    if w.q.due:
                        w.now.click()
                    if w.q.mode == "完成":
                        break
                self.assertEqual(len(calls), 16)
                self.assertEqual(len(set(n for _, n in calls[:11])), 11)
                self.assertTrue(all(b.state == DONE for b in w.q.books))
                for btn in w.nav:
                    btn.click()
                    app.processEvents()
                w.run.click()
                w.tick()
                self.assertTrue(all(b.state == SKIP for b in w.q.books))
                self.assertEqual(len(calls), 16)
                w.close()
