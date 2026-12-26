import codecs
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import ZipFile

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader

MAX_FILE_SIZE = 20 * 1024 * 1024
MAX_DOCX_UNCOMPRESSED = 128 * 1024 * 1024

_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_OTHER_BOMS = (
    codecs.BOM_UTF16_LE,
    codecs.BOM_UTF16_BE,
    codecs.BOM_UTF32_LE,
    codecs.BOM_UTF32_BE,
)
_EXTENSION_FORMATS = {".md": "md", ".txt": "txt", ".docx": "docx", ".pdf": "pdf"}


class InvalidSubmission(ValueError):
    pass


@dataclass
class ParsedDocument:
    original_name: str
    file_format: str
    encoding: str = ""
    segments: list[dict] = field(default_factory=list)
    no_text_pages: list[int] = field(default_factory=list)


def clean_filename(raw_name):
    name = (raw_name or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(char for char in name if char >= " " and char != "\x7f").strip()
    if not name:
        raise InvalidSubmission("请选择一个文件。")
    if len(name) > 255:
        suffix = PurePosixPath(name).suffix
        if len(suffix) > 20:
            suffix = ""
        stem = name[: -len(suffix)] if suffix else name
        name = stem[: 255 - len(suffix)] + suffix
    return name


def parse_document(raw_name, data):
    data = bytes(data)
    if len(data) > MAX_FILE_SIZE:
        raise InvalidSubmission("文件不能超过 20 MiB（20,971,520 字节，含上限）。")
    if not data:
        raise InvalidSubmission("文件为空，请重新选择。")

    name = clean_filename(raw_name)
    extension = PurePosixPath(name).suffix.lower()
    file_format = _EXTENSION_FORMATS.get(extension)
    if file_format is None:
        raise InvalidSubmission("仅支持 .md、.txt、.docx 和 .pdf 四种文件。")
    if file_format in {"md", "txt"}:
        return _parse_text(data, name, file_format)
    if file_format == "docx":
        return _parse_docx(data, name)
    return _parse_pdf(data, name)


def _parse_text(data, name, file_format):
    if data.startswith((b"%PDF-", b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08", _OLE_MAGIC)):
        raise InvalidSubmission("文件内容与纯文本扩展名不符。")

    text, encoding = _decode_text(data)
    if "\x00" in text:
        raise InvalidSubmission("纯文本不能包含空字节。")
    if not text.strip():
        raise InvalidSubmission("文件没有可读正文。")

    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    if normalized.endswith("\n"):
        lines.pop()
    segments = []
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        segments.append(
            {"index": len(segments) + 1, "location": f"第 {line_number} 行", "text": line}
        )
    return ParsedDocument(
        original_name=name, file_format=file_format, encoding=encoding, segments=segments
    )


def _decode_text(data):
    if data.startswith(codecs.BOM_UTF8):
        try:
            return data.decode("utf-8-sig"), "utf-8-sig"
        except UnicodeDecodeError:
            raise InvalidSubmission("文本不是有效的 UTF-8（带 BOM）编码。") from None
    if data.startswith(_OTHER_BOMS):
        raise InvalidSubmission("文本编码仅支持 UTF-8（可带 BOM）或 GB18030。")
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        try:
            return data.decode("gb18030"), "gb18030"
        except UnicodeDecodeError:
            raise InvalidSubmission(
                "无法解码文本，请使用 UTF-8（可带 BOM）或 GB18030 编码。"
            ) from None


def _parse_docx(data, name):
    if data.startswith(_OLE_MAGIC):
        raise InvalidSubmission("文件已加密或为旧版 Word 格式，请提交未加密的 .docx。")
    if not data.startswith(b"PK"):
        raise InvalidSubmission("文件内容与 .docx 扩展名不符。")
    try:
        with ZipFile(BytesIO(data)) as archive:
            infos = archive.infolist()
            if any(info.flag_bits & 0x1 for info in infos):
                raise InvalidSubmission("DOCX 已加密，无法读取。")
            if sum(info.file_size for info in infos) > MAX_DOCX_UNCOMPRESSED:
                raise InvalidSubmission("DOCX 解压后的内容过大，无法安全读取。")
            names = set(archive.namelist())
            if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                raise InvalidSubmission("文件内容不是有效的 DOCX 文档。")
    except InvalidSubmission:
        raise
    except Exception:
        raise InvalidSubmission("DOCX 已损坏或不是有效的 Word 文档。") from None

    try:
        document = Document(BytesIO(data))
        segments = _extract_docx(document)
    except InvalidSubmission:
        raise
    except Exception:
        raise InvalidSubmission("DOCX 已损坏、已加密或无法读取正文。") from None
    if not segments:
        raise InvalidSubmission("文档没有可提取的正文段落或表格文字。")
    return ParsedDocument(original_name=name, file_format="docx", encoding="", segments=segments)


def _extract_docx(document):
    segments = []
    paragraph_number = 0
    table_number = 0
    for child in document.element.body.iterchildren():
        if child.tag == qn("w:p"):
            paragraph = Paragraph(child, document)
            text = _paragraph_text(paragraph)
            if not text:
                continue
            paragraph_number += 1
            _append_segment(segments, f"第 {paragraph_number} 段", text)
            style = paragraph.style.name if paragraph.style else ""
            if style.startswith(("Heading", "标题")):
                segments[-1]["heading"] = True
            elif (
                style.startswith(("List Bullet", "List Number"))
                or child.find(qn("w:pPr") + "/" + qn("w:numPr")) is not None
            ):
                segments[-1]["list_item"] = True
        elif child.tag == qn("w:tbl"):
            table_number += 1
            _extract_table(Table(child, document), table_number, segments)
    return segments


def _paragraph_text(paragraph):
    return paragraph.text.replace("\r\n", "\n").replace("\r", "\n").strip()


def _extract_table(table, table_number, segments):
    seen_cells = set()
    for row_number, row in enumerate(table.rows, start=1):
        for column_number, cell in enumerate(row.cells, start=1):
            cell_element = cell._tc
            if cell_element in seen_cells:
                continue
            seen_cells.add(cell_element)
            text = "\n".join(
                text for paragraph in cell.paragraphs if (text := _paragraph_text(paragraph))
            )
            if text:
                _append_segment(
                    segments,
                    f"第 {table_number} 表第 {row_number} 行第 {column_number} 列",
                    text,
                )


def _append_segment(segments, location, text):
    segments.append({"index": len(segments) + 1, "location": location, "text": text})


def _parse_pdf(data, name):
    if b"%PDF-" not in data[:1024]:
        raise InvalidSubmission("文件内容与 .pdf 扩展名不符。")
    try:
        reader = PdfReader(BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise InvalidSubmission("PDF 已加密，无法读取。")
        pages = reader.pages
        page_count = len(pages)
    except InvalidSubmission:
        raise
    except Exception:
        raise InvalidSubmission("PDF 已损坏或无法读取。") from None
    if page_count == 0:
        raise InvalidSubmission("PDF 没有页面。")

    segments = []
    no_text_pages = []
    for page_number in range(1, page_count + 1):
        try:
            extracted = pages[page_number - 1].extract_text() or ""
        except Exception:
            raise InvalidSubmission("PDF 内容损坏或受保护，无法提取文字。") from None
        normalized = extracted.replace("\r\n", "\n").replace("\r", "\n")
        lines = [line.strip() for line in normalized.split("\n") if line.strip()]
        if not lines:
            no_text_pages.append(page_number)
            continue
        for line_number, line in enumerate(lines, start=1):
            _append_segment(segments, f"第 {page_number} 页第 {line_number} 行", line)
    if not segments:
        raise InvalidSubmission("PDF 没有可提取文字（纯扫描件或空白），系统不做 OCR。")
    return ParsedDocument(
        original_name=name,
        file_format="pdf",
        encoding="",
        segments=segments,
        no_text_pages=no_text_pages,
    )
