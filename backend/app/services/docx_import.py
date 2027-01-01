"""Read a student's Word file as data; never execute extracted SQL."""

import base64
import re
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml.ns import qn


HEADINGS = (
    ("requirements", re.compile(r"^(?:需求|要求|题目要求|任务要求|作业要求|实验要求)\s*[:：]?$")),
    ("sql", re.compile(r"^(?:SQL\s*(?:语句|代码|脚本)?|数据库语句)\s*[:：]?$", re.I)),
    ("images", re.compile(r"^(?:截图|运行截图|结果截图|执行结果|预期结果|参考图片|图片)\s*[:：]?$")),
)
SQL_START = re.compile(
    r"^\s*(?:CREATE|ALTER|DROP|TRUNCATE|INSERT|UPDATE|DELETE|SELECT|WITH|"
    r"REPLACE|MERGE|SET|USE|BEGIN|COMMIT|ROLLBACK|EXPLAIN|PRAGMA)\b", re.I
)
IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}


def read_document(content: bytes):
    try:
        with ZipFile(BytesIO(content)) as archive:
            if len(archive.infolist()) > 500 or sum(item.file_size for item in archive.infolist()) > 40 * 1024 * 1024:
                raise ValueError("Word 文档解压后过大")
        return Document(BytesIO(content))
    except (BadZipFile, KeyError, PackageNotFoundError, ValueError, RuntimeError, SyntaxError, OSError) as exc:
        if isinstance(exc, ValueError) and str(exc) == "Word 文档解压后过大":
            raise
        raise ValueError("文件不是有效的 .docx 文档") from exc


def extract_docx(content: bytes) -> dict:
    document = read_document(content)

    section = "other"
    requirements: list[str] = []
    sql: list[str] = []
    images: list[dict] = []
    warnings: list[str] = []
    location_number = 0
    image_bytes = 0

    def add_text(value: str, location: str) -> None:
        if not value.strip():
            return
        if section == "requirements":
            requirements.append(value)
        elif section == "sql":
            sql.append(value)
        elif SQL_START.match(value):
            sql.append(value)
            warnings.append(f"{location} 的 SQL 位于 SQL 标题之外，请核对。")

    def add_images(element, location: str) -> None:
        nonlocal image_bytes
        for blip in element.xpath(".//a:blip"):
            relation = blip.get(qn("r:embed"))
            part = document.part.related_parts.get(relation) if relation else None
            if part is None:
                warnings.append(f"{location} 的图片无法读取。")
                continue
            if part.content_type not in IMAGE_TYPES:
                warnings.append(f"{location} 的图片格式不支持预览。")
                continue
            blob = part.blob
            image_bytes += len(blob)
            if len(images) >= 10 or image_bytes > 8 * 1024 * 1024:
                warnings.append("图片过多或过大，只展示前面可预览的图片。")
                break
            images.append({
                "id": f"img_{len(images) + 1}",
                "purpose": "expected_result" if section == "images" else "unknown",
                "location": location,
                "dataUrl": f"data:{part.content_type};base64,{base64.b64encode(blob).decode('ascii')}",
            })
            if section != "images":
                warnings.append(f"{location} 的图片用途不明确，请人工确认。")

    for element in document.element.body:
        if element.tag == qn("w:p"):
            location_number += 1
            location = f"段落 {location_number}"
            value = "".join(node.text or "" for node in element.xpath(".//w:t"))
            heading = next((name for name, pattern in HEADINGS if pattern.fullmatch(value.strip())), None)
            if heading:
                section = heading
            else:
                add_text(value, location)
            add_images(element, location)
        elif element.tag == qn("w:tbl"):
            location_number += 1
            for index, row in enumerate(element.xpath("./w:tr"), 1):
                cells = ["".join(node.text or "" for node in cell.xpath(".//w:t")) for cell in row.xpath("./w:tc")]
                add_text(" | ".join(cells), f"表格 {location_number} 第 {index} 行")
                add_images(row, f"表格 {location_number} 第 {index} 行")

    if not requirements:
        warnings.append("未找到明确的需求段落。")
    if not sql:
        warnings.append("未提取到 SQL。")
    if not images:
        warnings.append("未找到内嵌图片。")
    if sum(item["purpose"] == "expected_result" for item in images) != 1:
        warnings.append("预期结果图片不是恰好一张，请人工核对。")
    return {
        "requirements": "\n".join(requirements).strip(),
        "sql": "\n".join(sql).strip(),
        "images": images,
        "warnings": list(dict.fromkeys(warnings)),
    }
