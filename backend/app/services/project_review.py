"""Keep machine evidence immutable. Apply the latest published revision on read."""
from copy import deepcopy
from datetime import datetime

from fastapi import HTTPException
from pydantic import BaseModel, Field, FiniteFloat

from ..models import AuditEvent
from . import langgraph_flow, project_checks, student_context


class ReviewIn(BaseModel):
    revision: int = Field(ge=0)
    scores: list[FiniteFloat] = Field(min_length=1, max_length=100)
    comment: str = Field(default="", max_length=1000)


def items(report):
    return [item for goal in report.get("chapters", []) for item in goal["items"]] if report.get("rubricVersion") else []


def publish(db, job, teacher, payload):
    if job.status not in ("passed", "needs_review"):
        raise HTTPException(409, "请等待判研完成")
    old = job.review or {}
    if old.get("revision", 0) != payload.revision:
        raise HTTPException(409, "成绩已更新，请刷新报告后重试")
    data = job.report
    fields = items(data) or [dict(score=data["score"], maximum=data.get("maxScore", 100))]
    scores = payload.scores
    if len(scores) != len(fields) or any(not 0 <= v <= f["maximum"] or round(v, 2) != v
                                        for v, f in zip(scores, fields)):
        raise HTTPException(422, "请按评分项填写范围内的分数，最多两位小数")
    original = [f["score"] for f in fields]
    comment = payload.comment.strip()
    if not comment and (scores != original or scores != old.get("scores", original)):
        raise HTTPException(422, "调整得分时请填写改分依据")
    job.score = round(sum(scores), 2)
    job.review = dict(revision=payload.revision + 1, reviewer=teacher.name,
                      time=datetime.now().isoformat(timespec="seconds"), comment=comment, scores=scores,
                      aiScore=data["score"], score=job.score)
    db.add(AuditEvent(actor=teacher.id, action="publish_project", target=job.id,
                      details={"previous": old, "published": job.review}))
    db.commit()
    return job.review


def annotate_legacy(job, report, student_no=None):
    """Show a separate cross-check. Never overwrite an archived stage or score."""
    if not report.get("questions") or report.get("prefix") != "p_" + job.id[:12] + "_":
        return
    try:
        flags = langgraph_flow._executor("/project/evidence", {
            "id": job.id, "student_context": student_context.build(job.student_id, student_no)})
    except (langgraph_flow.FlowError, ValueError):
        return
    for item in flags.get("results", []):
        number = item.get("number")
        if not isinstance(number, int) or not 1 <= number <= len(report["questions"]):
            continue
        question = report["questions"][number - 1]
        if item.get("documentOnly"):
            question["verification"] = "历史记录 · 平台未运行完整语句，原执行项零分不代表运行失败"
        elif item.get("verified"):
            label = "视图等价查询已运行" if item.get("views") else "MySQL 执行成功"
            question["verification"] = "历史记录 · " + label
            if question.get("reason") == "failed_sql":
                question["verification"] += "。旧静态判定与实测冲突，请按题意复核，不能据此认定语法错误。"
            if any(s["stage"] == "quality" and not s["ok"] and project_checks.case_only(s["report"])
                   for s in question.get("stages", [])):
                question["verification"] += "。表名大小写未影响本次实测，请核对原规范扣分。"
        elif item.get("error"):
            question["verification"] = "历史记录 · 执行器未通过"


def effective_report(job, student_no=None, *, annotate=True):
    report = deepcopy(job.report)
    if annotate and report.get("diagnosticVersion", 1) < 2:
        annotate_legacy(job, report, student_no)
    if not job.review:
        return report
    report.update(score=job.score, review=job.review, pending=0)
    for question in report["questions"]:
        question["notes"] = [note.replace("待教师复核。", "教师已复核。").replace("待复核。", "已复核。")
                             for note in question.get("notes", [])]
    if report.get("rubricVersion"):
        for item, score in zip(items(report), job.review["scores"], strict=True):
            item.update(aiScore=item["score"], score=score,
                        comment=item["comment"].replace("待教师对照原件核验。", "请参阅教师复核结论。"))
        for goal in report["chapters"]:
            goal.update(score=round(sum(i["score"] for i in goal["items"]), 2), review=False)
    return report
