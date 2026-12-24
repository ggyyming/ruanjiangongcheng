from io import BytesIO

from django.test import SimpleTestCase
from docx import Document

from submissions.parsing import MAX_FILE_SIZE, InvalidSubmission, clean_filename, parse_document

from .helpers import (
    make_docx,
    make_docx_at_size,
    make_encrypted_pdf,
    make_pdf,
    make_pdf_at_size,
    zip_bytes,
)


class TextParsingTests(SimpleTestCase):
    def test_utf8_lines_keep_physical_line_numbers_for_all_newlines(self):
        expected = [
            {"index": 1, "location": "第 1 行", "text": "标题"},
            {"index": 2, "location": "第 3 行", "text": "正文"},
        ]
        for data in (
            "标题\r\n\r\n正文".encode(),
            "标题\r\r正文".encode(),
            "标题\n\n正文".encode(),
        ):
            with self.subTest(data=data):
                parsed = parse_document("规格.MD", data)
                self.assertEqual(parsed.file_format, "md")
                self.assertEqual(parsed.encoding, "utf-8")
                self.assertEqual(parsed.segments, expected)

    def test_trailing_newline_is_not_an_extra_line(self):
        parsed = parse_document("spec.txt", b"a\n\n\nb\n")
        self.assertEqual(
            parsed.segments,
            [
                {"index": 1, "location": "第 1 行", "text": "a"},
                {"index": 2, "location": "第 4 行", "text": "b"},
            ],
        )

    def test_utf8_bom_and_gb18030_are_recorded(self):
        bom = parse_document("spec.txt", b"\xef\xbb\xbf" + "标题\n正文".encode())
        self.assertEqual(bom.encoding, "utf-8-sig")
        self.assertEqual(bom.segments[0]["text"], "标题")

        gb = parse_document("spec.md", "标题\n正文".encode("gb18030"))
        self.assertEqual(gb.encoding, "gb18030")
        self.assertEqual([segment["text"] for segment in gb.segments], ["标题", "正文"])

    def test_blank_nul_invalid_and_disguised_text_are_rejected(self):
        cases = [
            (b" \r\n\t", "空白|正文"),
            (b"a\x00b", "空字节"),
            (b"\xff\xff", "解码"),
            ("文本".encode("utf-16"), "编码"),
            (b"\xef\xbb\xbf", "正文"),
            (make_pdf([["text"]]), "不符"),
            (zip_bytes({"word/document.xml": "<x/>"}), "不符"),
        ]
        for data, message in cases:
            with self.subTest(data=data[:20]):
                with self.assertRaisesRegex(InvalidSubmission, message):
                    parse_document("spec.txt", data)

    def test_legacy_word_extension_is_rejected_as_unsupported(self):
        with self.assertRaisesRegex(InvalidSubmission, "仅支持"):
            parse_document("legacy.doc", b"legacy word bytes")

    def test_filename_is_stripped_and_truncated(self):
        self.assertEqual(clean_filename("..\\..\\说明.TXT"), "说明.TXT")
        long_name = clean_filename("a" * 300 + ".txt")
        self.assertEqual(len(long_name), 255)
        self.assertTrue(long_name.endswith(".txt"))

        parsed = parse_document("目录/子目录/说明.txt", b"content")
        self.assertEqual(parsed.original_name, "说明.txt")


class DocxParsingTests(SimpleTestCase):
    def test_paragraphs_and_table_cells_follow_body_reading_order(self):
        data = make_docx(
            [
                ("p", "标题"),
                ("table", [["A1", "B1", "C1"], ["A2", "B2", "C2"]]),
                ("p", "正文"),
            ]
        )
        parsed = parse_document("spec.docx", data)
        self.assertEqual(parsed.file_format, "docx")
        self.assertEqual(parsed.encoding, "")
        self.assertEqual(
            [segment["location"] for segment in parsed.segments],
            [
                "第 1 段",
                "第 1 表第 1 行第 1 列",
                "第 1 表第 1 行第 2 列",
                "第 1 表第 1 行第 3 列",
                "第 1 表第 2 行第 1 列",
                "第 1 表第 2 行第 2 列",
                "第 1 表第 2 行第 3 列",
                "第 2 段",
            ],
        )
        self.assertEqual(parsed.segments[6]["text"], "C2")
        self.assertEqual([segment["index"] for segment in parsed.segments], list(range(1, 9)))

    def test_merged_cells_are_emitted_once(self):
        document = Document()
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).merge(table.cell(0, 1)).text = "合并内容"
        output = BytesIO()
        document.save(output)

        parsed = parse_document("merged.docx", output.getvalue())
        self.assertEqual(len(parsed.segments), 1)
        self.assertEqual(parsed.segments[0]["location"], "第 1 表第 1 行第 1 列")
        self.assertEqual(parsed.segments[0]["text"], "合并内容")

    def test_empty_docx_is_rejected(self):
        with self.assertRaisesRegex(InvalidSubmission, "没有可提取"):
            parse_document("empty.docx", make_docx([]))

    def test_disguised_corrupt_legacy_and_encrypted_docx_are_rejected(self):
        valid = make_docx([("p", "Hello")])
        cases = [
            (b"plain text", "不符"),
            (b"PK\x03\x04broken", "损坏"),
            (zip_bytes({"hello.txt": "Hello"}), "不是有效"),
            (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64, "加密|旧版"),
            (self._mark_zip_encrypted(valid), "加密"),
        ]
        for data, message in cases:
            with self.subTest(data=data[:12]):
                with self.assertRaisesRegex(InvalidSubmission, message):
                    parse_document("spec.docx", data)

    def test_pdf_content_renamed_docx_is_rejected(self):
        with self.assertRaisesRegex(InvalidSubmission, "不符"):
            parse_document("spec.docx", make_pdf([["text"]]))

    @staticmethod
    def _mark_zip_encrypted(data):
        marked = bytearray(data)
        position = 0
        while True:
            position = marked.find(b"PK\x01\x02", position)
            if position < 0:
                break
            flags = int.from_bytes(marked[position + 8 : position + 10], "little") | 1
            marked[position + 8 : position + 10] = flags.to_bytes(2, "little")
            position += 4
        return bytes(marked)


class PdfParsingTests(SimpleTestCase):
    def test_pages_use_page_and_extracted_text_line_numbers(self):
        parsed = parse_document(
            "spec.pdf",
            make_pdf([["First line", "Second line"], ["Third page line"]]),
        )
        self.assertEqual(parsed.file_format, "pdf")
        self.assertEqual(parsed.no_text_pages, [])
        self.assertEqual(
            parsed.segments,
            [
                {"index": 1, "location": "第 1 页第 1 行", "text": "First line"},
                {"index": 2, "location": "第 1 页第 2 行", "text": "Second line"},
                {"index": 3, "location": "第 2 页第 1 行", "text": "Third page line"},
            ],
        )

    def test_mixed_pdf_keeps_no_text_page_list_and_global_index(self):
        parsed = parse_document("mixed.pdf", make_pdf([["Readable line"], [], ["Later line"]]))
        self.assertEqual(parsed.no_text_pages, [2])
        self.assertEqual([segment["index"] for segment in parsed.segments], [1, 2])
        self.assertEqual(parsed.segments[1]["location"], "第 3 页第 1 行")

    def test_blank_scanned_encrypted_corrupt_and_disguised_pdf_are_rejected(self):
        valid = make_pdf([["Text"]])
        cases = [
            (make_pdf([[]]), "不做 OCR"),
            (make_encrypted_pdf([["Secret"]]), "加密"),
            (b"%PDF-1.7\nnot a document", "损坏"),
            (b"plain text", "不符"),
            (zip_bytes({"x": "y"}), "不符"),
            (b"%PDF-1.7\n" + valid[:-8], "损坏"),
        ]
        for data, message in cases:
            with self.subTest(data=data[:12]):
                with self.assertRaisesRegex(InvalidSubmission, message):
                    parse_document("spec.pdf", data)

    def test_pdf_content_renamed_text_is_rejected(self):
        with self.assertRaisesRegex(InvalidSubmission, "不符"):
            parse_document("spec.txt", make_pdf([["Text"]]))


class SizeBoundaryTests(SimpleTestCase):
    def test_exact_limit_accepted_and_one_byte_over_rejected_for_every_format(self):
        limit = MAX_FILE_SIZE
        text_exact = b"a" * (limit - 1) + b"\n"
        samples = {
            "spec.md": text_exact,
            "spec.txt": text_exact,
            "spec.docx": make_docx_at_size("Padded DOCX", limit),
            "spec.pdf": make_pdf_at_size([["Padded PDF"]], limit),
        }
        for name, data in samples.items():
            with self.subTest(name=name):
                self.assertEqual(len(data), limit)
                parsed = parse_document(name, data)
                self.assertGreaterEqual(len(parsed.segments), 1)
                with self.assertRaisesRegex(InvalidSubmission, "20 MiB"):
                    parse_document(name, data + b"x")
