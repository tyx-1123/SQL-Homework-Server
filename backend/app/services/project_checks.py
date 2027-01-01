"""Project grading rules that can be established without a model."""
import re

import sqlglot
import sqlparse
from sqlglot import exp
from sqlparse import tokens


_PROCEDURE = re.compile(
    r"(?:DELIMITER\s+(?P<sep>//|\$\$)\s+)?CREATE\s+PROCEDURE\s+(?P<name>\w+)\s*"
    r"\(\s*(?:(?:IN\s+)?(?P<param>\w+)\s+(?:INT|INTEGER))?\s*\)\s*"
    r"BEGIN\s+(?P<select>SELECT\s+[^;]+);\s*END\s*(?(sep)(?P=sep)\s*DELIMITER\s*;|;)"
    r"\s*CALL\s+(?P=name)\s*\(\s*(?P<arg>\d{1,9})?\s*\)\s*;?\s*", re.I)
_CURSOR = re.compile(r"\bDECLARE\s+\w+\s+CURSOR\s+FOR\s+(SELECT\s+[^;]+);", re.I)


def question_payload(part, version):
    """Verify a narrow query fragment without installing student routines or granting privileges."""
    if not part.get("documentOnly"):
        return part["sql"]
    if version < 2 or not part.get("practice"):
        return None
    try:
        sql = sqlparse.format(part["sql"], strip_comments=True).strip()
    except (sqlparse.exceptions.SQLParseError, RecursionError):
        return None
    proc = _PROCEDURE.fullmatch(sql)
    cursor = _CURSOR.search(sql)
    if not proc and not cursor:
        return None
    if proc and bool(proc["param"]) != bool(proc["arg"]):
        return None
    try:
        query = sqlglot.parse_one(proc["select"] if proc else cursor[1], read="mysql")
        if not isinstance(query, exp.Select) or query.find(exp.Into, exp.Lock, exp.Parameter, exp.Anonymous):
            return None
        if proc and proc["param"]:
            refs = [col for col in query.find_all(exp.Column)
                    if not col.table and col.name.casefold() == proc["param"].casefold()]
            if not refs:
                return None
            for col in refs:
                col.replace(exp.Literal.number(int(proc["arg"])))
        if not proc:
            # A cursor source can only establish that the referenced columns resolve.
            if not all(isinstance(e, exp.Column) for e in query.expressions):
                return None
            query = query.limit(0)
        return {"probe": "procedure" if proc else "cursor", "sql": query.sql(dialect="mysql")}
    except (sqlglot.errors.SqlglotError, RecursionError, ValueError):
        return None


def confirmed(run):
    preview = run.get("result_preview")
    return (not run.get("error") and not run.get("documentOnly")
            and isinstance(preview, dict) and isinstance(preview.get("columns"), list)
            and isinstance(preview.get("rows"), list))


def verification(run):
    """Return only the evidence label. Never include student data or SQL result rows."""
    if run.get("documentOnly"):
        if run.get("probeFailed"):
            return "局部查询未能验证，仅核对材料"
        if run.get("probe") == "procedure":
            return "过程内查询已验证，未运行完整存储过程"
        if run.get("probe") == "cursor":
            return "游标数据源已验证，未运行循环"
        return "仅核对材料，平台未执行"
    if run.get("error"):
        return "执行器未通过" if run.get("rejected") else "SQL 执行失败"
    if confirmed(run):
        return "视图等价查询已执行" if run.get("views") else "MySQL 执行成功"
    return "缺少执行记录"


def transaction_gap(sql, requirement):
    """A successful commit cannot prove that an explicitly required failure path exists."""
    if re.search(r"(?:不要求|无需|不用|不需要|不考虑)(?:异常|失败|手动|显式|执行|处理|时|的|\s)*回滚", requirement):
        return False
    if not re.search(r"回滚|原子性|同时成功或失败|同时成功或同时失败|要么.*成功.*要么.*失败|全部成功.*全部失败", requirement):
        return False
    code = " ".join(value for token, value in sqlparse.lexer.tokenize(sql)
                    if token not in tokens.Comment and token not in tokens.Literal.String
                    and token not in tokens.Whitespace)
    for transaction in re.findall(r"\b(?:START\s+TRANSACTION|BEGIN)\b(.*?)\b(?:COMMIT|ROLLBACK)\b", code, re.I):
        if len(re.findall(r"(?:^|;)\s*(?:INSERT|UPDATE|DELETE|REPLACE)\b", transaction, re.I)) >= 2:
            return not re.search(r"\bROLLBACK\b", code, re.I)
    return False


def case_only(text):
    """Table-name portability is not a defect when this submission ran successfully."""
    return (bool(re.search(r"表名|表结构|lower_case_table_names|表的大小写", text, re.I))
            and bool(re.search(r"大小写|大写|小写|lower_case_table_names", text, re.I))
            and not re.search(r"字段顺序|缺少关联|缺少条件|笛卡尔积|字符串比较|列值|排序规则", text))


def reconcile(audit, project):
    if not confirmed(project["run"]):
        return audit
    checks = list(audit.get("checks", []))
    issues = audit.get("quality_issues", [])
    retained = [issue for issue in issues if not case_only(issue.get("problem", "") + issue.get("fix", ""))]
    if issues and len(retained) != len(issues):
        audit = {**audit, "quality_issues": retained}
        if not retained:
            audit["quality"] = 10
        else:
            # No per-issue breakdown was returned. Preserve other reasons for human review.
            audit["mixed_quality"] = True
    if project.get("transactionGap"):
        gap = dict(criterion="多步写入失败时整体回滚", met=False,
                   evidence="正常提交已实测成功，但没有处理写入异常的回滚路径，后续写入失败时无法保证整体撤销。",
                   fix="在应用异常分支执行 ROLLBACK，或在存储过程中声明 SQLEXCEPTION 退出处理器并回滚。")
        failed = next((i for i, check in enumerate(checks) if not check["met"] and
                       re.search("回滚|原子性|同时成功或失败", check["criterion"] + check["evidence"])), None)
        if failed is not None:
            checks[failed] = gap
        else:
            checks.append(gap)
        audit = {**audit, "checks": checks, "matches": False}
    return audit
