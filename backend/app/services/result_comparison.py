"""Compare a teacher-confirmed result table with the SQL executor output."""

from collections import Counter
from decimal import Decimal, InvalidOperation


def validate_result(result: dict | None) -> dict | None:
    if result is None:
        return None
    columns, rows = result.get("columns"), result.get("rows")
    if not isinstance(columns, list) or not columns or len(columns) > 100:
        raise ValueError("预期结果需要 1 至 100 个列名")
    if any(not isinstance(column, str) or not column.strip() for column in columns):
        raise ValueError("预期结果的列名不能为空")
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError("预期结果最多 100 行")
    for index, row in enumerate(rows, 1):
        if not isinstance(row, list) or len(row) != len(columns):
            raise ValueError(f"预期结果第 {index} 行的单元格数与列数不一致")
        if any(value is not None and not isinstance(value, (str, int, float, bool)) for value in row):
            raise ValueError(f"预期结果第 {index} 行含不支持的值")
    return {"columns": [column.strip() for column in columns], "rows": rows}


def _cell(value: object) -> tuple[str, str | Decimal]:
    if value is None or isinstance(value, str) and value.strip().upper() == "NULL":
        return "null", ""
    if isinstance(value, bool):
        return "number", Decimal(int(value))
    text = str(value).strip()
    try:
        number = Decimal(text)
        if number.is_finite():
            return "number", number
    except InvalidOperation:
        pass
    return "text", text


def compare_results(expected: dict, actual: dict, *, ignore_row_order: bool = False) -> tuple[bool, str]:
    if expected.get("truncated") or actual.get("truncated"):
        raise ValueError("执行结果超过 100 行，预览不完整，无法自动判定")
    expected = validate_result(expected)
    try:
        actual = validate_result(actual)
    except ValueError as exc:
        return False, f"执行结果不完整或不可比对：{exc}"
    if expected is None or actual is None:
        return False, "预期结果或执行结果缺失"
    expected_columns = [name.casefold() for name in expected["columns"]]
    actual_columns = [name.casefold() for name in actual["columns"]]
    if expected_columns != actual_columns:
        return False, f"列名或列顺序不同：预期 {expected['columns']}，实际 {actual['columns']}"
    if len(expected["rows"]) != len(actual["rows"]):
        return False, f"行数不同：预期 {len(expected['rows'])} 行，实际 {len(actual['rows'])} 行"
    if ignore_row_order:
        def counts(rows):
            return Counter(tuple(map(_cell, row)) for row in rows)

        if counts(expected["rows"]) == counts(actual["rows"]):
            return True, "列名、行数和单元格均一致（忽略行顺序）"
        return False, "行数据与预期不同；已忽略行顺序，重复行仍按次数比较"

    for index, (left, right) in enumerate(zip(expected["rows"], actual["rows"]), 1):
        for name, wanted, got in zip(expected["columns"], left, right):
            if _cell(wanted) != _cell(got):
                return False, f"第 {index} 行“{name}”不一致：预期 {wanted!r}，实际 {got!r}"
    return True, "列名、行顺序、行数和单元格均一致"
