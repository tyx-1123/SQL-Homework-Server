"""Parse the six-chapter database practice report, keeping evidence local."""
import base64
import re
from collections import defaultdict

from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

from .docx_import import IMAGE_TYPES

CHAPTERS = ("数据建模", "建立数据库和关系表", "数据插入", "数据查询与统计", "权限设计", "总结与反思")
NUMBER = re.compile(r"^([1-6](?:\.\d+){0,2})[.、)）:：\s]*([A-Za-z\u4e00-\u9fff].*)$")
SQL = re.compile(r"^(?:CREATE\s+(?:TABLE|INDEX|UNIQUE\s+INDEX)|INSERT\s+INTO)\b", re.I)
RESTRICTED = re.compile(r"(?im)^\s*(?:DELIMITER\b|CALL\b|CREATE\s+(?:PROCEDURE|TRIGGER|FUNCTION|USER|ROLE|DATABASE)\b|GRANT\b|USE\b)")
GUIDE = re.compile(r"^[（(](?:分析该数据库|此处应包括|按照由实体|包括|在设计改?该?数据库).*[）)]$")
SENSITIVE = re.compile(r"(?i)(?:用户(?:表|信息)|账户|账号|密码|user(?:name|s)?\b|password|email|phone|address)")


def heading(text):
    m = NUMBER.match(text.strip().replace("．", "."))
    if not m:
        return None
    key, name = m.groups()
    if "." not in key and not re.match(r"(?:数据建模|建[立设]?数据库|创建数据库|数据插入|插入数据|数据查询|查询与统计|权限设计|总结|反思)", name):
        return None
    return key, name.strip()


def is_practice(doc):
    headings = [p.text.strip() for p in doc.paragraphs if len(p.text) <= 80]
    return (any("综合实践报告" in re.sub(r"\s", "", t) for t in headings)
            or (any(re.match(r"4[.．]\d+[.．]1\s*任务描述", t) for t in headings)
                and any("数据建模" in t or "数据查询与统计" in t for t in headings)))


def _setup(blocks):
    # Chapter 2.1 (server database names), 2.3 (triggers) and 5 never enter the executor.
    result = []
    for key, lines in blocks.items():
        if not (key == "2.2" or key.startswith("2.2.") or key.split(".")[0] == "3"):
            continue
        pending = []
        for line in lines:
            if not pending and not SQL.match(line):
                continue
            pending.append(line)
            if re.search(r";\s*(?:--.*)?$", line):
                result.append("\n".join(pending))
                pending = []
        if pending:
            result.append("\n".join(pending))
    return "\n".join(result)


def parse_practice(doc, title, limit, max_questions):
    blocks, pictures, tasks = defaultdict(list), defaultdict(list), {}
    key, total, count = "", 0, 0
    warnings = []
    headings = []
    has_project_name = False
    placeholders = 0
    for element in doc.element.body:
        if element.tag == qn("w:p"):
            p = Paragraph(element, doc)
            text = p.text.strip()
            if re.match(r"^项目名称\s*[:：]", text):
                name = re.split("[:：]", text, 1)[1].strip()
                if name and "*" not in name:
                    title = name[:160]
                    has_project_name = True
                continue
            section = heading(text) if "\n" not in text and len(text) < 180 else None
            if section and ("." not in section[0]
                            or section[0].split(".")[0] == key.split(".")[0]
                            or (p.style and p.style.name.startswith("Heading"))):
                key, name = section
                headings.append(key)
                if "数据字典" in name:
                    blocks[key].append("数据字典")
                if key.startswith("4."):
                    task = ".".join(key.split(".")[:2])
                    entry = tasks.setdefault(task, {"title": task, "requirement": [], "sql": [], "images": [],
                                                   "description": "", "er": []})
                    if key == task:
                        cleaned = re.sub(r"^任务\s*\d+\s*[:：]?\s*", "", name)
                        entry["title"] = task + " " + (cleaned or name)
                    else:
                        tail = re.sub(r"^任务(?:描述|实现)\s*[:：]?\s*", "", name)
                        if tail and tail != name:
                            blocks[key].append(tail)
                continue
            if key and text and GUIDE.match(text):
                if not key.startswith("4."):
                    placeholders += 1
            elif key and text:
                for line in text.splitlines():
                    line = line.strip()
                    if line:
                        blocks[key].append(line)
        elif element.tag == qn("w:tbl") and key:
            for row in element.xpath("./w:tr"):
                cells = ["".join(t.text or "" for t in c.xpath(".//w:t")).strip() for c in row.xpath("./w:tc")]
                if key == "1.1" and len(cells) >= 4:
                    if cells[1] in ("", "任务"):
                        continue
                    cells = cells[1:3] + ["已分配" if cells[3] else "未分配"]
                if any(cells):
                    blocks[key].append(" | ".join(cells))
        if not key:
            continue
        for blip in element.xpath(".//a:blip"):
            image = doc.part.related_parts.get(blip.get(qn("r:embed")))
            if not image or image.content_type not in IMAGE_TYPES:
                warnings.append(f"{key} 有图片无法识别，请改用内嵌 PNG 或 JPG。")
                continue
            total += len(image.blob)
            count += 1
            if total > limit or count > 80:
                raise ValueError("综合实践报告最多 80 张图片，图片合计不超过 15 MB")
            pictures[key].append(f"data:{image.content_type};base64," + base64.b64encode(image.blob).decode())
    if sum(len(t) for lines in blocks.values() for t in lines) > 300000:
        raise ValueError("报告文字过长，请精简至 30 万字以内")
    questions = []
    for task, part in tasks.items():
        desc = blocks.get(task + ".1", [])
        implementation = blocks.get(task + ".2", [])
        part["requirement"] = "\n".join(desc)
        part["sql"] = "\n".join(line for line in implementation if not re.fullmatch(
            r"(?:创建|调用|执行|查询|验证)[\u4e00-\u9fff\s]*[:：]", line))
        part["images"] = [pic for k, vals in pictures.items() if k == task or k.startswith(task + ".") for pic in vals]
        if not part["requirement"] and not part["sql"] and not part["images"] and re.fullmatch(
                r"4\.\d+\s*任务\s*\d*", part["title"]):
            continue
        if not part["requirement"] or not part["sql"]:
            raise ValueError(f"{task} 请补全「任务描述」和「任务实现」中的 SQL")
        if len(part["sql"]) > 80000 or len(part["requirement"]) > 12000:
            raise ValueError(f"{task} 任务描述或 SQL 过长")
        if not part["images"]:
            warnings.append(f"{task} 缺少运行截图，本题将待复核。")
        part["documentOnly"] = bool(RESTRICTED.search(part["sql"]))
        part["practice"] = True
        questions.append(part)
    if not 1 <= len(questions) <= max_questions:
        raise ValueError(f"请在第 4 章填写 1 至 {max_questions} 项任务，每项包含任务描述、任务实现和运行结果。空白模板不计提交。")
    summaries = []
    for i, name in enumerate(CHAPTERS, 1):
        lines = sum(len(v) for k, v in blocks.items() if k.split(".")[0] == str(i))
        images = sum(len(v) for k, v in pictures.items() if k.split(".")[0] == str(i))
        summaries.append(dict(title=name, lines=lines, images=images))
        if not lines:
            warnings.append(f"第 {i} 章「{name}」未识别到正文，请核对相关评分材料。")
    return dict(format="practice", title=title, questions=questions, setupSql=_setup(blocks),
                warnings=warnings, chapters=summaries, _blocks=dict(blocks), _pictures=dict(pictures),
                _headings=headings, _placeholders=placeholders, _hasProjectName=has_project_name)
