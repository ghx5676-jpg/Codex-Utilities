import unittest,tempfile
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import engine as e
from core import save_document_result

class Regression(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.q=q=e.Queue(self.root)
        q.accounts=[e.Account("A"),e.Account("B")]
        self.add(0,1,2,3)
        q.begin()

    def add(self,*ids):
        for i in ids:
            p=self.root/f"{i}.pdf"
            p.touch()
            self.q.add([p])

    def test_append_barrier(self):
        q=self.q
        for _ in range(2):
            for a,b in q.dispatch(1): q.finish(a,b,"retry","",1)
        q.dispatch(2)
        x,y=q.dispatch(62)
        self.add(4)
        q.finish(*x,"ok","",63)
        new=q.dispatch(64)[0]
        self.assertEqual(new[1].attempt,0)
        q.finish(*y,"ok","",65)
        self.assertFalse(q.dispatch(66))
        q.finish(*new,"ok","",67)
        self.assertEqual(len(q.dispatch(68)),2)

    def test_failed_only_after_stop(self):
        q=self.q
        q.books[0].state=e.FAIL
        q.books[1].state=e.WAIT
        q.mode="已停止"
        q.begin(True)
        q.save(self.root/"state")
        q=e.Queue.load(self.root/"state")
        pairs=q.dispatch(2)
        self.assertEqual(len(pairs),1)
        q.finish(*pairs[0],"ok","",3)
        self.assertFalse(q.dispatch(4))
        self.assertEqual(q.mode,"完成")
        self.assertEqual(q.books[1].state,e.WAIT)

    def test_numbers_in_error(self):
        for s in ["request id 12001","timeout: 429.pdf","page 413","task 403"]:
            with self.subTest(s=s): self.assertEqual(e.classify(Exception(s)),"retry")

    def test_business_200(self):
        r=Mock(status_code=200)
        r.json.return_value={"code":12001}
        with self.assertRaises(e.ServerCode): e.preserve_code(r)

    def test_account_collision(self):
        self.q.accounts[1].name="A"
        self.assertEqual(len(self.q.dispatch(1)),1)

    def test_existing_after_dispatch(self):
        q=self.q
        for a in q.accounts:a.until=1000
        for b in q.books:Path(b.out).touch()
        q.dispatch(2)
        self.assertEqual(q.mode,"完成")

    def save(self,callback):
        page=NS(markdown_text="![x](x.png)",markdown_images={"x.png":"https://example.test/x.png"})
        return save_document_result(NS(save_resource=callback),NS(pages=[page]),self.root/"x.md",True,False)

    def test_race(self):
        target=self.root/"x.md"
        def save(url,d):
            target.write_text("original")
            raise IOError()
        try:self.save(save)
        except FileExistsError:pass
        self.assertEqual(target.read_text(),"original")

    def test_stale_dir(self):
        stale=self.root/"x_assets/page_001/.download_001"
        stale.mkdir(parents=True)
        f=stale/"keep"
        f.touch()
        self.save(lambda *a:None)
        self.assertTrue(f.exists())

    def test_wrong_return_path(self):
        outside=self.root/"existing.png"
        outside.touch()
        self.save(lambda *a:outside)
        self.assertTrue(outside.exists())

    def test_asset_permission(self):
        (self.root/"x_assets").touch()
        result=self.save(lambda *a:None)
        self.assertTrue(result.warnings)
        self.assertIn("https://",result.markdown_path.read_text())

    def test_submit_failure(self):
        from paddle_client import parse_pdf
        c=Mock()
        c.submit_document_parsing.side_effect=TimeoutError()
        with patch("paddle_client.build_options"),self.assertRaises(TimeoutError):
            parse_pdf(c,self.root/"0.pdf","PP-StructureV3",True,True,True)
        self.assertEqual((c.submit_document_parsing.call_count,c.wait_document_parsing_result.call_count),(1,0))


    def test_after_midnight_and_rate(self):
        from datetime import datetime
        q=self.q
        t=datetime(2026,12,24,23,55).timestamp()
        for pair in q.dispatch(t): q.finish(*pair,"quota","",t)
        for pair in q.dispatch(t+600): q.finish(*pair,"quota","",t+600)
        self.assertFalse(q.dispatch(t+2399))
        x,y=q.dispatch(t+2400)
        q.finish(*x,"quota","",t+2400)
        q.finish(*y,"rate","",t+2400)
        self.assertEqual(x[0].until,t+6000)
        self.assertFalse(q.dispatch(t+2459))
        a,b=q.dispatch(t+2460)[0]
        self.assertEqual((a.name,b.attempt),("B",0))
        q.finish(a,b,"ok","",t+2461)
        self.assertEqual(q.dispatch(t+2462)[0][0].name,"B")

    def test_countdown(self):
        q=self.q
        for b in q.books:b.state=e.WAIT
        q.dispatch(1)
        self.assertIn("60 秒",q.message)

    def test_two_batches(self):
        q=self.q
        original=self.root/"0.md"
        original.write_text("original")
        stamp=original.stat().st_mtime_ns
        q.books=q.books[:1]
        for _ in range(2):
            q.begin()
            self.assertFalse(q.dispatch(1))
        other=self.root/"other"
        other.mkdir()
        p=other/"0.pdf"
        p.touch()
        q.add([p])
        q.begin()
        a,b=q.dispatch(1)[0]
        q.finish(a,b,"retry","",2)
        q.dispatch(3)
        self.assertEqual(Path(q.dispatch(63)[0][1].out).name,"0_2.md")
        new=e.Queue(self.root)
        new.add([p])
        self.assertEqual(new.books[0].state,e.SKIP)
        self.assertEqual((original.read_text(),original.stat().st_mtime_ns),("original",stamp))

    def test_legacy_fields(self):
        import json
        q=self.q
        q.books[0].state=e.FAIL
        q.begin(True)
        q.save(self.root/"state")
        self.assertNotIn("deferred",json.loads((self.root/"state").read_text("utf8"))["books"][1])

    def test_client_cleanup(self):
        client=Mock()
        with patch("engine.reveal",return_value="marker"),patch("engine.create_client",return_value=client),patch("engine.parse_pdf",side_effect=TimeoutError("marker")):
            kind,msg=e.convert("",self.root/"0.pdf",self.root/"0.md",{})
        self.assertEqual(kind,"retry")
        self.assertNotIn("marker",msg)
        client.close.assert_called_once()
