from pathlib import Path

from django.test import SimpleTestCase

from submissions.parsing import parse_document

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
CASES = {
    "sample.md": ("md", "utf-8", []),
    "sample-gb18030.txt": ("txt", "gb18030", []),
    "sample.docx": ("docx", "", []),
    "sample.pdf": ("pdf", "", []),
    "sample-mixed.pdf": ("pdf", "", [2]),
}


class SampleFileTests(SimpleTestCase):
    def test_fictional_samples_parse_with_expected_metadata(self):
        for filename, (file_format, encoding, no_text_pages) in CASES.items():
            with self.subTest(filename=filename):
                parsed = parse_document(filename, (SAMPLES / filename).read_bytes())
                self.assertEqual(parsed.original_name, filename)
                self.assertEqual(parsed.file_format, file_format)
                self.assertEqual(parsed.encoding, encoding)
                self.assertEqual(parsed.no_text_pages, no_text_pages)
                self.assertTrue(parsed.segments)
                self.assertEqual(
                    [segment["index"] for segment in parsed.segments],
                    list(range(1, len(parsed.segments) + 1)),
                )
