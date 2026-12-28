import tempfile, unittest
from datetime import datetime
from pathlib import Path
from engine import Queue, Account, READY, BUSY, WAIT, DONE, FAIL, SKIP, classify


class Tests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.q = Queue(self.root)
        self.q.accounts = [Account("A"), Account("B")]

    def make(self, n):
        paths = []
        for i in range(n):
            p = self.root / f"{i}.pdf"
            p.write_bytes(b"PDF")
            paths.append(p)
        self.q.add(paths)
        self.q.begin()

    def test_ten_books_five_fail(self):
        self.make(10)
        q = self.q
        for i in range(5):
            pairs = q.dispatch(10)
            self.assertEqual(len(pairs), 2)
            self.assertFalse(q.dispatch(11))
            for j, (a, b) in enumerate(pairs):
                self.assertEqual(b.attempt, 0)
                q.finish(a, b, "retry" if j else "ok", "", 12)
        self.assertFalse(q.dispatch(13))
        self.assertEqual(q.due, 73)
        self.assertFalse(q.dispatch(72))
        for _ in range(3):
            for a, b in q.dispatch(73):
                self.assertEqual(b.attempt, 1)
                q.finish(a, b, "ok", "", 74)
        q.dispatch(75)
        self.assertEqual(q.mode, "完成")
        self.assertTrue(all(b.state == DONE for b in q.books))

    def test_limit(self):
        self.make(1)
        q = self.q
        t = 100
        for i in range(11):
            a, b = q.dispatch(t)[0]
            self.assertEqual(b.attempt, i)
            q.finish(a, b, "retry", "", t)
            q.dispatch(t)
            if i < 10:
                self.assertEqual(q.due, t + q.delays[i] * 60)
                t = q.due
        self.assertEqual(b.state, FAIL)
        q.begin(True)
        self.assertEqual(q.dispatch(9999)[0][1].attempt, 0)

    def test_midnight(self):
        self.make(2)
        q = self.q
        t = datetime(2026, 12, 24, 23, 55).timestamp()
        for a, b in q.dispatch(t):
            q.finish(a, b, "quota", "", t)
        self.assertFalse(q.dispatch(t + 599))
        self.assertEqual(len(q.dispatch(t + 600)), 2)
        self.assertFalse(any(b.attempt for b in q.books))

    def test_takeover(self):
        self.make(1)
        q = self.q
        a, b = q.dispatch(1)[0]
        q.finish(a, b, "auth", "", 1)
        self.assertEqual(q.dispatch(2)[0][0].name, "B")

    def test_insert(self):
        self.make(1)
        q = self.q
        a, b = q.dispatch(1)[0]
        q.finish(a, b, "retry", "", 1)
        q.dispatch(2)
        p = self.root / "more.pdf"
        p.touch()
        q.add([p, p])
        self.assertEqual(q.dispatch(3)[0][1].path, str(p))
        self.assertFalse(q.dispatch(100))

    def test_resume(self):
        self.make(2)
        q = self.q
        q.dispatch(1)
        Path(q.books[0].out).touch()
        state = self.root / "state"
        q.save(state)
        r = Queue.load(state)
        self.assertEqual(len(r.dispatch(2)), 1)
        self.assertEqual(r.books[0].state, SKIP)
        r.mode = "停止中"
        r.save(state)
        self.assertFalse(Queue.load(state).dispatch(100))

    def test_duplicates(self):
        self.make(1)
        sub = self.root / "new"
        sub.mkdir()
        p = sub / "0.pdf"
        p.touch()
        self.q.add([p, p])
        self.assertEqual(Path(self.q.books[-1].out).name, "0_2.md")

    def test_codes(self):
        for msg, result in [
            ("403 12001", "quota"),
            ("12002", "rate"),
            ("10010", "rate"),
            ("10003", "file"),
            ("10006", "file"),
            ("HTTP 503", "retry"),
            ("HTTP 401", "auth"),
        ]:
            self.assertEqual(classify(Exception(msg)), result)

    def test_quota_preserves_retry(self):
        self.make(1)
        q = self.q
        t = datetime(2026, 12, 24, 10).timestamp()
        a, b = q.dispatch(t)[0]
        q.finish(a, b, "retry", "", t + 1)
        q.dispatch(t + 2)
        a, b = q.dispatch(t + 62)[0]
        q.finish(a, b, "quota", "", t + 63)
        a, b = q.dispatch(t + 64)[0]
        self.assertEqual((a.name, b.attempt), ("B", 1))

    def test_pause_stop(self):
        self.make(3)
        q = self.q
        work = q.dispatch(1)
        q.mode = "暂停"
        for a, b in work:
            q.finish(a, b, "ok", "", 2)
        self.assertFalse(q.dispatch(3))
        q.mode = "运行"
        self.assertEqual(len(q.dispatch(4)), 1)

    def test_transient_poll(self):
        from paddle_client import parse_pdf
        from unittest.mock import Mock, patch

        client = Mock()
        err = type("NetworkError", (Exception,), {})
        client.wait_document_parsing_result.side_effect = [err(), "ok"]
        with patch("paddle_client.build_options"), patch("time.sleep"):
            self.assertEqual(
                parse_pdf(
                    client, self.root / "x.pdf", "PaddleOCR-VL-1.6", True, True, False
                ),
                "ok",
            )
        client.submit_document_parsing.assert_called_once()
        self.assertEqual(client.wait_document_parsing_result.call_count, 2)
