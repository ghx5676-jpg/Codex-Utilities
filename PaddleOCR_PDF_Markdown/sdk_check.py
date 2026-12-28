from unittest.mock import patch
from pathlib import Path
from config import MODELS
import tempfile, engine, requests, paddleocr
from paddleocr._api_client._poller import Poller

with tempfile.TemporaryDirectory() as td, patch(
    "engine.reveal", return_value="dummy-token"
):
    p = Path(td) / "test.pdf"
    p.write_bytes(b"x")
    for model in MODELS:
        o = dict(
            model=model,
            prettify_markdown=True,
            download_images=True,
            use_chart_recognition=True,
        )
        for status, code, expected in [
            (200, 12001, "quota"),
            (200, 12002, "rate"),
            (200, 10006, "file"),
            (429, 0, "rate"),
            (413, 0, "file"),
            (403, 12001, "quota"),
            (429, 12002, "rate"),
            (400, 10003, "file"),
            (403, 999, "auth"),
            (200, 0, "ok"),
        ]:
            r = requests.Response()
            r.status_code = status
            r._content = (
                '{"code":%s,"msg":"error","data":{"jobId":"1"}}' % code
            ).encode()
            result = [
                dict(
                    result=dict(layoutParsingResults=[dict(markdown=dict(text="正文"))])
                )
            ]
            with patch(
                "requests.adapters.HTTPAdapter.send", return_value=r
            ) as send, patch.object(Poller, "poll_until_done", return_value=(result, None)):
                a = engine.convert("", p, p.with_suffix(".md"), o)
                body = send.call_args.args[0].body
                assert b'name="model"\r\n\r\n' + model.encode() + b'\r\n' in body
                print(model, code, a)
                assert a[0] == expected
        p.with_suffix(".md").unlink()
