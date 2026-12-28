import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from paddle_client import build_options, create_client, parse_pdf


class FakeOptions:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


class FakePaddleClient:
    def __init__(self, **kwargs):
        self.init_kwargs = kwargs
        self.parse_calls = []

    def parse_document(self, **kwargs):
        self.parse_calls.append(kwargs)
        return {"job_id": "test-job"}


class PaddleClientAdapterTests(unittest.TestCase):
    def _fake_module(self):
        module = types.ModuleType("paddleocr")
        module.PaddleOCRClient = FakePaddleClient
        module.PaddleOCRVLOptions = FakeOptions
        module.PPStructureV3Options = FakeOptions
        return module

    def test_create_client_passes_manual_access_token(self):
        fake_module = self._fake_module()
        with patch.dict(sys.modules, {"paddleocr": fake_module}):
            client = create_client("manual-token", request_timeout=12, poll_timeout=34)
        self.assertEqual(client.init_kwargs["token"], "manual-token")
        self.assertEqual(client.init_kwargs["request_timeout"], 12)
        self.assertEqual(client.init_kwargs["poll_timeout"], 34)

    def test_parse_pdf_uses_document_parsing_sdk_with_local_file(self):
        fake_module = self._fake_module()
        with tempfile.TemporaryDirectory() as temp:
            pdf = Path(temp) / "sample.pdf"
            pdf.write_bytes(b"%PDF-test")
            client = FakePaddleClient(token="placeholder")
            with patch.dict(sys.modules, {"paddleocr": fake_module}):
                result = parse_pdf(
                    client=client,
                    pdf_path=pdf,
                    model="PaddleOCR-VL-1.6",
                    prettify_markdown=True,
                    use_chart_recognition=True,
                    download_images=True,
                )
            self.assertEqual(result["job_id"], "test-job")
            call = client.parse_calls[0]
            self.assertEqual(call["model"], "PaddleOCR-VL-1.6")
            self.assertEqual(call["file_path"], str(pdf.resolve()))
            self.assertTrue(call["options"].kwargs["prettify_markdown"])
            self.assertTrue(call["options"].kwargs["return_markdown_images"])

    def test_pp_structure_uses_its_matching_options_type(self):
        fake_module = self._fake_module()
        with patch.dict(sys.modules, {"paddleocr": fake_module}):
            options = build_options("PP-StructureV3", True, True, False)
        self.assertEqual(options.kwargs["use_table_recognition"], True)
        self.assertEqual(options.kwargs["use_formula_recognition"], True)
        self.assertFalse(options.kwargs["return_markdown_images"])


if __name__ == "__main__":
    unittest.main()
