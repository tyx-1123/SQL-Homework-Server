"""Read one student-authored, multi-question report. No SQL is executed during parsing."""
import base64
import re

import sqlglot
from sqlglot import exp
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

from .docx_import import IMAGE_TYPES, read_document
from .practice_document import is_practice, parse_practice

MAX_DOCUMENT = 15 * 1024 * 1024
MAX_QUESTIONS = 20
SETUP = re.compile(r"^(?:0+\s*[、.．]?\s*)?(?:初始化(?:数据|脚本|SQL)?|建表(?:与|和|及)初始数据|公共SQL|数据库初始化(?:SQL)?|基础数据|建表|初始数据)$", re.I)
HEADING = re.compile(r"^(?:第\s*\d+\s*题|题目\s*\d+|\d{1,2})[\s、.．:：)）-]+(.+)$")
SECTIONS = {
    "内容": "requirement", "题目内容": "requirement", "题目要求": "requirement", "需求": "requirement",
    "ER图": "er", "代码": "sql", "SQL代码": "sql", "SQL": "sql", "SQL语句": "sql",
    "图片": "images", "运行结果": "images", "运行截图": "images", "结果图": "images", "结果截图": "images",
    "结果说明": "description", "说明": "description",
}


def missing_initial_table(scripts: list[str]) -> str | None:
    """Catch obvious empty-database reads before charging a submission."""
    views = {"dual"}
    for sql in scripts:
        try:
            statements = sqlglot.parse(sql, read="mysql")
        except (sqlglot.errors.SqlglotError, RecursionError):
            return None  # Leave syntax diagnostics to the per-question grader.
        for node in statements:
            if node is None:
                continue
            if isinstance(node, exp.Create):
                if node.kind == "TABLE":
                    return None
                if node.kind == "VIEW":
                    views.add(node.this.name.casefold())
                    node = node.expression
                    if node is None:
                        continue
            aliases = views.union(cte.alias.casefold() for cte in node.find_all(exp.CTE))
            for table in node.find_all(exp.Table):
                if table.name and table.name.casefold() not in aliases:
                    return table.name
    return None


def read_practice_document(content: bytes):
    if not 0 < len(content) <= MAX_DOCUMENT:
        raise ValueError("请上传不超过 15 MB 的非空 Word 文档")
    doc = read_document(content)
    if not is_practice(doc):
        raise ValueError("大作业仅支持综合实践报告，请使用六章模板并保留第 4 章的任务编号。")
    return doc


def parse_project(content: bytes, filename: str) -> dict:
    doc = read_practice_document(content)
    return parse_practice(doc, filename.rsplit(".", 1)[0][:160], MAX_DOCUMENT, MAX_QUESTIONS)


def parse_legacy_project(content: bytes, filename: str) -> dict:
    """Only for resuming previously accepted submissions without chapter snapshots."""
    doc = read_document(content)
    title = filename.rsplit(".", 1)[0][:160]
    setup, parts, warnings = [], [], []
    current = section = None
    image_bytes = 0
    for element in doc.element.body:
        if element.tag == qn("w:tbl"):
            if current and section in ("requirement", "description", "images"):
                dest = "description" if section == "images" else section
                for row in element.xpath("./w:tr"):
                    current[dest].append(" | ".join("".join(t.text or "" for t in c.xpath(".//w:t"))
                                                   for c in row.xpath("./w:tc")))
            continue
        if element.tag != qn("w:p"):
            continue
        p = Paragraph(element, doc)
        text = p.text.strip()
        style = p.style.style_id if p.style else ""
        key = re.sub(r"[\s－—-]", "", text.rstrip("：:")).upper()
        if not parts and section is None and style == "Title" and "模板" not in text and text:
            title = text[:160]
        if not parts and section is None and re.search(r"系统$|平台$|数据库设计$", text) and len(text) <= 100:
            title = text
        if not parts and SETUP.fullmatch(re.sub(r"\s+", "", text.strip("：:"))):
            section, current = "setup", None
            continue
        if key in SECTIONS:
            if section != "setup" or SECTIONS[key] != "sql":
                section = SECTIONS[key]
            continue
        numbered = HEADING.match(text)
        if text and (style == "Heading1" or (numbered and section not in ("requirement", "sql"))):
            if "【填写题目名称】" in text:
                current = section = None
                warnings.append("已跳过空白题目模板。")
                continue
            current = dict(title=(numbered[1] if numbered else text)[:160], requirement=[], sql=[],
                           er=[], images=[], description=[])
            parts.append(current)
            section = "requirement"
            continue
        if text.startswith("【") and text.endswith("】"):
            continue
        if section == "setup":
            if text:
                setup.append(p.text)
            continue
        if not current:
            continue
        if text:
            if section in ("requirement", "sql", "description"):
                current[section].append(p.text)
            elif section == "images":
                current["description"].append(text)
        for blip in element.xpath(".//a:blip"):
            image = doc.part.related_parts.get(blip.get(qn("r:embed")))
            if not image or image.content_type not in IMAGE_TYPES:
                warnings.append(f"第 {len(parts)} 题有无法识别的图片，请换成内嵌 PNG 或 JPG。")
                continue
            field = "er" if section == "er" else "images"
            image_bytes += len(image.blob)
            if len(current[field]) >= 4 or image_bytes > MAX_DOCUMENT:
                raise ValueError("每题每类图片最多 4 张，所有图片合计不超过 15 MB")
            current[field].append(f"data:{image.content_type};base64," + base64.b64encode(image.blob).decode())
    if not 1 <= len(parts) <= MAX_QUESTIONS:
        raise ValueError(f"请按模板使用 Word「标题 1」标出 1 至 {MAX_QUESTIONS} 道题")
    for i, part in enumerate(parts, 1):
        for field in ("requirement", "sql", "description"):
            part[field] = "\n".join(part[field]).strip()
        if not part["requirement"] or not part["sql"]:
            raise ValueError(f"第 {i} 题缺少内容或 SQL，请按模板补全后重新上传")
        if len(part["sql"]) > 80000 or len(part["requirement"]) + len(part["description"]) > 12000:
            raise ValueError(f"第 {i} 题内容过长，请精简后重试")
        if not part["er"]:
            warnings.append(f"第 {i} 题缺少 E-R 图，报告会标注缺失。")
        if not part["images"]:
            warnings.append(f"第 {i} 题缺少结果图，无法核验的结果将待复核。")
    return dict(title=title, setupSql="\n".join(setup).strip(), questions=parts, warnings=warnings)
