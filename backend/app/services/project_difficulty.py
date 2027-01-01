"""Only reward techniques supported by both the requirement audit and executed SQL."""
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.eliminate_ctes import eliminate_ctes


def verified_techniques(sql: str) -> set[str]:
    statements = [s for s in sqlglot.parse(sql, read="mysql") if s is not None]
    query = next((s for s in reversed(statements) if isinstance(s, exp.Query)), None)
    if query is None:
        return set()
    features, views = set(), {}
    transaction = False
    writes = set()
    for stmt in statements:
        if isinstance(stmt, exp.Create) and stmt.kind == "VIEW":
            views[stmt.this.name.casefold()] = stmt.expression
        elif isinstance(stmt, exp.Transaction):
            transaction = True
            writes.clear()
        elif isinstance(stmt, (exp.Commit, exp.Rollback)):
            transaction = False
            if isinstance(stmt, exp.Rollback):
                writes.clear()
        elif isinstance(stmt, exp.Query) and any(t.name.casefold() in writes for t in stmt.find_all(exp.Table)):
            features.add("事务验证")
        elif transaction and isinstance(stmt, (exp.Insert, exp.Update, exp.Delete)):
            table = stmt.this.find(exp.Table)
            if table is not None:
                writes.add(table.name.casefold())

    # Follow only definitions read by the final result query.
    queries = [query]
    while queries:
        node = eliminate_ctes(queries.pop())
        tables = {t.name.casefold() for t in node.find_all(exp.Table)}
        for name in tables & views.keys():
            features.add("视图复用")
            queries.append(views.pop(name))
        if any(j.args.get("on") or j.args.get("using") for j in node.find_all(exp.Join)):
            features.add("关联查询")
        if any(s.args.get("group") and s.find(exp.AggFunc) for s in node.find_all(exp.Select)):
            features.add("分组聚合")
        if node.find(exp.SetOperation):
            features.add("集合运算")
        if node.find(exp.Window):
            features.add("窗口函数")
        if node.find(exp.CTE, exp.Exists, exp.Subquery) or any(
                isinstance(s.parent, (exp.In, exp.Select)) for s in node.find_all(exp.Select)):
            features.add("子查询或CTE")
    return features


def assess(sql: str, techniques: list[str], status: str) -> dict:
    if status != "passed":
        return {"level": "待复核", "points": 0, "reason": "本题未通过全部核验，不计难度加分。"}
    try:
        verified = verified_techniques(sql).intersection(techniques)
    except (sqlglot.errors.SqlglotError, RecursionError):
        return {"level": "未判定", "points": 0, "reason": "无法核实 SQL 结构，不计难度加分。"}
    if not verified:
        return {"level": "基础", "points": 0, "reason": "未核实与题目要求相关的进阶技术。"}
    advanced = len(verified) >= 2 or bool(verified & {"窗口函数", "事务验证"})
    return {"level": "综合" if advanced else "进阶", "points": 5 if advanced else 2,
            "reason": "、".join(sorted(verified))}
