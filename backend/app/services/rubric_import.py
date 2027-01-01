"""Read rubric rows as data. The original upload is never stored."""
import csv
import re
import unicodedata
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZipFile

from docx.table import Table
from openpyxl import load_workbook
from pypdf import PdfReader

from .docx_import import read_document
from .practice_grading import redact

MAX_BYTES = 10 * 1024 * 1024
EXTENSIONS = {".docx", ".pdf", ".xlsx", ".csv", ".txt", ".md"}
NAME = {"评分项", "评分项目", "考核项", "考核内容", "指标", "评价指标", "项目", "项目名称", "名称", "评分内容", "考核指标", "评分指标", "评分点", "评分要素"}
POINTS = {"满分", "分数", "分值", "配分", "权重", "占比", "分值上限", "分值分", "标准分", "最高分"}
DETAIL = {"评分细则", "评分标准", "考核要求", "评分要求", "评分依据", "说明", "要求", "细则", "描述", "评分规则", "评价标准"}
SCORE = re.compile(r"(?<![\d.\-])([0-9]{1,3}(?:\.\d+)?)\s*(分(?!析|配|组)|%)(?!\d)")
NUMBER = re.compile(r"([0-9]{1,3}(?:\.\d+)?)\s*(?:分|%)?")
PREFIX = re.compile(r"^\s*(?:[-*#]+\s*|(?:\d+|[一二三四五六七八九十]+)[.、)\s]+|\(\d+\)\s*)")
TOTAL = re.compile(r"^(?:合计|总计|小计|满分|总分|总分值|评分标准|评分细则|总成绩|共计|共)\s*[:( ]*$")


def _lines(text):
    for line in text.splitlines():
        line = unicodedata.normalize("NFKC", line).strip().strip("|")
        if not line:
            continue
        parts = [p.strip() for p in line.split(";") if p.strip()]
        if len(parts) > 1 and all(SCORE.search(p) for p in parts):
            for part in parts:
                yield [part]
        else:
            yield re.split(r"[|\t]", line)


def _rows(ext, data):
    if ext == ".docx":
        doc = read_document(data)
        for block in doc.iter_inner_content():
            if isinstance(block, Table):
                for row in block.rows:
                    yield [cell.text for cell in row.cells]
            else:
                yield from _lines(block.text)
    elif ext == ".xlsx":
        with ZipFile(BytesIO(data)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 40 * 1024 * 1024:
                raise ValueError("表格解压后过大")
        book = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
        try:
            for sheet in book.worksheets:
                if sheet.sheet_state != "visible":
                    continue
                for row in sheet.iter_rows(max_col=min(sheet.max_column or 20, 30)):
                    values = []
                    for cell in row:
                        value = cell.value
                        if isinstance(value, (int, float)) and "%" in (cell.number_format or ""):
                            value = f"{100 * value:g}%"
                        values.append(str(value) if value is not None else "")
                    yield values
        finally:
            book.close()
    elif ext == ".pdf":
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted or len(reader.pages) > 50:
            raise ValueError("请上传未加密且不超过 50 页的文字版 PDF")
        for page in reader.pages:
            yield from _lines(page.extract_text())
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("gb18030")
        if ext == ".csv":
            yield from csv.reader(StringIO(text))
        else:
            yield from _lines(text)


def _clean(value):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value)).strip()


def _point(value):
    number = float(value)
    if not 0 < number <= 100 or not number.is_integer():
        raise ValueError("分值须为 1 至 100 的整数，请修改文件或手动设置")
    return int(number)


def _rule(name, points, description):
    name = PREFIX.sub("", name).strip(" :、,。;()【】*")
    name = re.sub(r"[ :,(]*(?:满分|占比|占|权重|分值|配分|共计|共)?[ :(]*$", "", name)
    if not name or TOTAL.fullmatch(name) or re.search(r"(?:总分|满分|合计|总计|小计|评分标准|评分细则)$", name):
        return None
    description = description.strip(" :、,。;()【】*")
    if ":" in name and not description:
        name, description = [part.strip() for part in name.split(":", 1)]
    if len(name) > 100 or len(description) > 500:
        raise ValueError("评分项名称限 100 字，细则限 500 字，请精简后重试")
    return dict(name=redact(name), maximum=_point(points), description=redact(description))


def _parse(rows):
    items, warnings, header = [], [], None
    for line, raw in enumerate(rows, 1):
        if line > 2000:
            raise ValueError("文件内容较多，请只保留评分标准部分")
        cells = [_clean(v) for v in raw]
        if not any(cells):
            continue
        if sum(map(len, cells)) > 5000:
            raise ValueError("单行过长，请将每个评分项分行列出")
        keys = [re.sub(r"\s+|\([^)]*\)|%", "", v) for v in cells]
        name_col = next((i for i, v in enumerate(keys) if v in NAME), None)
        point_col = next((i for i, v in enumerate(keys) if v in POINTS), None)
        if point_col is not None and name_col is not None:
            header = (name_col, point_col, next((i for i, v in enumerate(keys) if v in DETAIL), None))
            continue
        if not re.search(r"[\w\u4e00-\u9fff]", "".join(cells)):
            continue
        rule = None
        if re.search(r"(?:总分|合计|满分|总计|小计)\s*[:(]?\s*\d+", cells[0]) and (
                "评分标准" in cells[0] or "评分细则" in cells[0] or cells[0].startswith(("总分", "合计", "满分", "总计", "小计"))):
            continue
        if header and len(cells) > max(header[:2]):
            a, b, c = header
            if TOTAL.fullmatch(cells[a]) or TOTAL.fullmatch(cells[0]):
                continue
            score = NUMBER.fullmatch(cells[b])
            if score and cells[a]:
                rule = _rule(cells[a], score[1], cells[c] if c is not None and c < len(cells) else "")
            else:
                warnings.append(f"第 {line} 行未识别到完整的评分项与分值")
        else:
            parts = [v for v in cells if v]
            if len(parts) >= 3 and parts[0].isdigit():
                parts.pop(0)
            text = " ".join(parts)
            if TOTAL.fullmatch(parts[0]):
                continue
            col = next((j for j in range(1, len(parts)) if NUMBER.fullmatch(parts[j])), None)
            if col is not None:
                rule = _rule(parts[0], NUMBER.fullmatch(parts[col])[1],
                             " ".join(parts[1:col] + parts[col+1:]))
            elif match := SCORE.search(text):
                if len(SCORE.findall(text)) > 1:
                    warnings.append(f"第 {line} 行含多个分值，已采用第一个，请核对细则")
                before, after = text[:match.start()], text[match.end():]
                if not before.strip(" ("):
                    before, after = after, ""
                rule = _rule(before, match[1], after)
            elif match := re.fullmatch(r"(.+?)[\s:,]+(\d{1,3})", text):
                rule = _rule(match[1], match[2], "")
            elif items and not TOTAL.match(text):
                warnings.append(f"第 {line} 行未识别到分值，请核对是否有遗漏")
        if rule:
            items.append(rule)
            if len(items) > 40:
                raise ValueError("最多支持 40 个评分项，请合并细项后重试")
    if not items:
        raise ValueError("未提取到评分项。请使用带文字的文件，每行写明评分项和分值，例如“需求分析 20 分”。")
    return {"items": items, "warnings": warnings[:8]}


def extract(filename, data):
    ext = Path(filename or "").suffix.lower()
    if ext not in EXTENSIONS or not 0 < len(data) <= MAX_BYTES:
        raise ValueError("请上传 10 MB 以内的 Word、文字版 PDF、Excel、CSV、TXT 或 Markdown 文件")
    try:
        return _parse(_rows(ext, data))
    except ValueError as exc:
        if isinstance(exc, UnicodeError):
            raise ValueError("无法识别文件编码，请另存为 UTF-8 后重试") from exc
        raise
    except Exception as exc:
        raise ValueError("无法读取文件，请确认格式正确且未加密") from exc
