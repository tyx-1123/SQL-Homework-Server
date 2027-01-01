"""评分阶段共用的简短结论和逐项修改建议。"""

import re


PASSED = {
    "sql_audit": "SQL 静态检查通过。",
    "requirement": "已满足全部题目要求。",
    "execution": "SQL 执行成功。",
    "image_match": "结果比对通过。",
    "quality": "代码规范检查通过。",
}

_SCORE = re.compile(r"^(\d+)\s*/\s*(\d+)\s*分(?:。|，|\r?\n|$)")
_NUMBER = re.compile(r"^\s*\d+[.、)]\s+")
_IMPROVEMENTS = re.compile(r"(?:扣分原因|不足之处|存在的问题|(?:可|需|建议)?(?:小幅)?改进(?:之处|处|建议)?)[：:]")
_NO_REASON = "原报告未记录具体扣分原因，请联系教师复核。"


def corrections(issues: list[dict]) -> list[str]:
    return [f"{item['location']}，{item['problem'].rstrip('。')}。{item['fix']}" for item in issues]


def format_feedback(stage: str, ok: bool, score: str, items: list[str]) -> str:
    if ok:
        return f"{score}，{PASSED[stage]}" if score else PASSED[stage]
    lines = [score] if score else []
    unique = dict.fromkeys(_NUMBER.sub("", " ".join(item.split())) for item in items if item.strip())
    for index, item in enumerate(unique, 1):
        lines.append(f"{index}. {item}")
    return "\n".join(lines)


def _archived_reasons(text: str) -> list[str]:
    # 有明确的改进段落时只摘录该段，不推算每条建议的分值。
    marker = _IMPROVEMENTS.search(text)
    if marker:
        text = text[marker.end():]
        text = re.split(r"(?<=。)(?:整体|总体|总的来说|综上)", text, maxsplit=1)[0]
    text = text.strip()
    if not text or text.rstrip("。") in {"通过", "检查通过", "无", "无问题", "代码规范检查通过"} or text in PASSED.values():
        return [_NO_REASON]
    return [part.strip() for part in re.split(r"[；\n]+", text) if part.strip()]


def display_feedback(stage: str, ok: bool, report: str, student_view: bool) -> dict:
    match = _SCORE.match(report)
    score = f"{match[1]}/{match[2]} 分" if match else ""
    deducted = max(0, int(match[2]) - int(match[1])) if match else 0
    archived = bool(ok and deducted)
    ok = ok and not deducted
    reason = report[match.end():] if match else report
    if student_view and stage == "image_match":
        # 仅返回诊断类型对应的建议，避免向学生暴露标准结果或隐藏用例。
        reason = _NUMBER.sub("", reason)
        if reason.startswith("列名或列顺序不同"):
            hint = "列名或列顺序不符，请调整 SELECT 的列顺序，并用 AS 指定正确的列名。"
        elif reason.startswith("行数不同"):
            hint = "结果行数不符，请检查 WHERE 的筛选范围和 JOIN 是否造成重复或遗漏。"
        elif reason.startswith("隐藏测试通过"):
            hint = "未通过全部隐藏测试，请检查查询在不同输入数据下的结果。"
        elif reason.startswith(("第 ", "行数据")):
            hint = "查询返回的数据与预期不符，请检查筛选条件、计算方式和排序。"
        elif reason.startswith(("教师", "参考图", "图片", "结果截断", "执行结果超过", "标准 SQL")):
            hint = "系统暂时无法核验结果，请等待教师复核。"
        else:
            hint = "查询结果未能通过比对，请核对列名、筛选条件和排序。"
        report = format_feedback(stage, ok, score, [hint])
    elif match and stage in PASSED:
        if ok:
            report = format_feedback(stage, True, score, [])
        elif archived or not reason.startswith("1. "):
            report = format_feedback(stage, False, score, _archived_reasons(reason))
    return {"stage": stage, "ok": ok, "report": report, "deducted": deducted, "archived_feedback": archived}


def execution_hint(error: str) -> str:
    hints = {
        "1050": "请检查是否重复建表，合并同名表的创建语句。",
        "1054": "请对照表结构检查字段名和表别名。",
        "1062": "请检查插入数据中的主键或唯一键是否重复。",
        "1064": "请检查报错位置附近的关键字、括号、引号和逗号。",
        "1136": "请逐行核对 VALUES 的值数量与 INSERT 列数。",
        "1146": "请核对表名，确保引用前已建表。",
    }
    code = re.search(r"\((\d{4}),", error)
    hint = hints.get(code[1] if code else "", "请单独运行出错语句，按报错信息修改后再提交。")
    return f"{error.rstrip('。')}。{hint}"
