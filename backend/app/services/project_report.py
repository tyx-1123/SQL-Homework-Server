"""Render a teacher's Word copy from an already completed grading record."""
from io import BytesIO
import re

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor


def _text(value):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(value))


def _table(doc, headers, rows, widths):
    table = doc.add_table(rows=0, cols=len(headers))
    table.autofit = False
    table.style = "Table Grid"
    for column, width in zip(table.columns, widths):
        column.width = Cm(width)
    for i, fields in enumerate([headers, *rows]):
        row = table.add_row()
        props = row._tr.get_or_add_trPr()
        props.append(OxmlElement("w:cantSplit"))
        if not i:
            props.append(OxmlElement("w:tblHeader"))
        for cell, field, width in zip(row.cells, fields, widths):
            cell.width = Cm(width)
            shade = OxmlElement("w:shd")
            shade.set(qn("w:fill"), "20455E" if not i else "F0F5F8" if i % 2 else "FFFFFF")
            cell._tc.get_or_add_tcPr().append(shade)
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(3)
            p.paragraph_format.space_after = Pt(3)
            run = p.add_run(_text(field))
            if not i:
                run.bold = True
                run.font.color.rgb = RGBColor.from_string("FFFFFF")


def teacher_docx(row, report):
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = section.right_margin = Cm(2)
    section.top_margin = section.bottom_margin = Cm(1.9)
    for name, size, color in (("Normal", 10, "203341"), ("Title", 20, "000000"), ("Heading 1", 13, "20455E")):
        style = doc.styles[name]
        style.font.name, style.font.size = "Arial", Pt(size)
        style.font.color.rgb = RGBColor.from_string(color)
        style.element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
        style.paragraph_format.line_spacing = 1.18
        style.paragraph_format.space_after = Pt(5)
        if name == "Title":
            for border in style.element.xpath("./w:pPr/w:pBdr"):
                border.getparent().remove(border)
    footer = section.footer.paragraphs[0]
    footer.alignment = 2
    footer.add_run("数据库设计    /    评分报告     ·     ")
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    footer._p.append(field)
    by_goal = bool(report.get("rubricVersion"))
    doc.add_paragraph("综合实践评分报告" if by_goal else "大作业评分报告", "Title")
    doc.add_paragraph(_text(row["title"])).runs[0].bold = True
    if row.get("periodName"):
        doc.add_paragraph(_text(row["periodName"]))
    doc.add_paragraph("　".join(_text(v) for v in (row["className"], row["studentName"], row["studentNo"],
                        f"第 {row['submissionCount']} 次提交", row["submittedAt"]) if v))
    review = report.get("review")
    status = "教师已发布" if review else "AI 暂定成绩，尚未发布"
    summary = doc.add_paragraph()
    summary.add_run(f"{report['score']:g} / {report.get('maxScore', 100)} 分    ").bold = True
    summary.add_run(f"{status}　共 {len(report['questions'])} 项任务，{report['pending']} 项任务待复核")
    if review:
        doc.add_paragraph(_text(f"复核教师 {review['reviewer']}　{review['time']}　版本 {review['revision']}　AI 原分 {review['aiScore']:g}"))
        if review["comment"]:
            doc.add_paragraph(_text("教师意见　" + review["comment"]))
    if by_goal:
        count = sum(len(goal["items"]) for goal in report["chapters"])
        doc.add_paragraph(f"共 {count} 项，得分直接相加。查询任务的诊断分仅用于核对实现情况。")
    elif report.get("difficultyBonus") is not None:
        doc.add_paragraph(f"AI 基础分 {report['baseScore']:g}，难度加分 {report['difficultyBonus']:g}，总分最高 100 分。")
    for i, goal in enumerate(report.get("chapters", []), 1):
        number = f"目标 {i}" if by_goal else f"第 {i} 章"
        marker = "　待复核" if goal["review"] and not review else ""
        doc.add_heading(f"{number}　{goal['title']}　{goal['score']:g} / {goal['weight']}{marker}", 1)
        if goal["items"]:
            _table(doc, ["评分项", "得分", "AI 评分依据与修改建议"],
                   [(item["name"] + ("\n" + item["description"] if item.get("description") else ""),
                     f"{item['score']:g} / {item['maximum']}",
                     (f"AI 原分 {item['aiScore']}。 " if item.get("aiScore", item["score"]) != item["score"] else "") + item["comment"])
                    for item in goal["items"]], [4.4, 1.9, 10.7])
        else:
            doc.add_paragraph("按查询任务均分折算，详见任务明细。")
    doc.add_heading("查询任务诊断" if by_goal else "任务明细", 1)
    if report.get("diagnosticVersion", 1) < 2:
        doc.add_paragraph("历史评分保留原分及评语。补充的执行记录仅供复核，未重新计分。")
    if report.get("chapters"):
        doc.add_paragraph("建库、触发器和权限操作按材料核验。存储程序仅验证可提取的局部查询。截图文字由本地识别，图形关系请对照原件。")
    details = []
    for q in report["questions"]:
        issues = [s["report"] for s in q["stages"] if not s["ok"]]
        feedback = "\n".join([*q["notes"], *issues]) if issues or q["status"] == "needs_review" else "已满足题意，结果核对通过。"
        if q.get("verification"):
            feedback = q["verification"] + "\n" + feedback
        details.append((q["title"], f"{q['score']:g} / 100", ("已复核" if review else "待复核") if q["status"] == "needs_review" else "通过",
                        feedback or "请对照原件复核。"))
    _table(doc, ["任务", "诊断分" if by_goal else "分数", "状态", "结论与依据"], details, [3.8, 2.3, 1.9, 9])
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()
