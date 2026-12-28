from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

from core import (
    build_markdown_text,
    choose_markdown_path,
    safe_stem,
    save_document_result,
    validate_pdf_paths,
)


class FakeClient:
    def __init__(self):
        self.saved = []

    def save_resource(self, resource_url, destination):
        path = Path(destination) / "downloaded.png"
        path.write_bytes(b"fake-image")
        self.saved.append((resource_url, path))
        return str(path)


class CoreTests(unittest.TestCase):
    def test_safe_stem_handles_invalid_and_reserved_names(self):
        self.assertEqual(safe_stem("a/b:c"), "a_b_c")
        self.assertEqual(safe_stem("CON"), "_CON")
        self.assertEqual(safe_stem("  ...  "), "converted_document")

    def test_validate_pdf_paths_deduplicates_and_checks_extension(self):
        with tempfile.TemporaryDirectory() as temp:
            pdf = Path(temp) / "a.pdf"
            pdf.write_bytes(b"%PDF-test")
            result = validate_pdf_paths([pdf, pdf])
            self.assertEqual(result, [pdf.resolve()])
            with self.assertRaises(ValueError):
                validate_pdf_paths([Path(temp) / "a.txt"])

    def test_choose_markdown_path_avoids_existing_file(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "same.md").write_text("existing", encoding="utf-8")
            reserved = set()
            output = choose_markdown_path(folder, Path("same.pdf"), reserved, False)
            self.assertEqual(output.name, "same.md")
            second = choose_markdown_path(folder, Path("same-copy.pdf"), reserved, True)
            self.assertEqual(second.name, "same-copy.md")
            duplicate = choose_markdown_path(folder, Path("same.pdf"), reserved, True)
            self.assertEqual(duplicate.name, "same_2.md")

    def test_build_markdown_text_joins_pages(self):
        pages = [
            SimpleNamespace(markdown_text="# Page 1"),
            SimpleNamespace(markdown_text=""),
            SimpleNamespace(markdown_text="Page 2"),
        ]
        self.assertEqual(build_markdown_text(pages), "# Page 1\n\nPage 2")

    def test_save_document_result_downloads_and_rewrites_image_reference(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "document.md"
            page = SimpleNamespace(
                markdown_text="# Title\n\n![figure](./imgs/figure.png)",
                markdown_images={"./imgs/figure.png": "https://example.test/figure.png"},
            )
            result = SimpleNamespace(pages=[page])
            client = FakeClient()
            outcome = save_document_result(client, result, output, True, False)
            saved_text = output.read_text(encoding="utf-8")
            self.assertIn("document_assets/page_001/page_001_001_figure.png", saved_text)
            self.assertEqual(outcome.page_count, 1)
            self.assertEqual(outcome.image_count, 1)
            self.assertTrue((Path(temp) / "document_assets" / "page_001" / "page_001_001_figure.png").exists())


    def test_existing_markdown_is_not_overwritten_or_preceded_by_image_download(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "document.md"
            output.write_text("existing", encoding="utf-8")
            page = SimpleNamespace(
                markdown_text="![figure](figure.png)",
                markdown_images={"figure.png": "https://example.test/figure.png"},
            )
            result = SimpleNamespace(pages=[page])
            client = FakeClient()
            with self.assertRaises(FileExistsError):
                save_document_result(client, result, output, True, False)
            self.assertEqual(client.saved, [])
            self.assertEqual(output.read_text(encoding="utf-8"), "existing")

    def test_save_document_result_refuses_overwrite_by_default(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "document.md"
            output.write_text("keep", encoding="utf-8")
            result = SimpleNamespace(pages=[SimpleNamespace(markdown_text="new content", markdown_images={})])
            with self.assertRaises(FileExistsError):
                save_document_result(FakeClient(), result, output, False, False)
            self.assertEqual(output.read_text(encoding="utf-8"), "keep")


if __name__ == "__main__":
    unittest.main()
