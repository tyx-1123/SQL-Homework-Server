"""The built-in rubric and per-period overrides. Points are the weights."""
from pydantic import BaseModel, ConfigDict, Field, model_validator

VERSION = "practice-85-v1"
GOALS = (
    ("数据库分析与设计能力", (
        ("需求分析的完整性与详细程度", 10), ("数据字典的完整性与正确性", 5),
        ("概念结构设计与 E-R 图", 10), ("逻辑结构设计与表结构", 10), ("索引与约束", 5))),
    ("数据分析和处理能力", (
        ("多表数据查询", 5), ("分组统计", 5), ("视图", 5), ("存储过程", 5),
        ("触发器", 5), ("事务", 5), ("游标", 5))),
    ("管理与维护能力", (("权限分配及用户权限的合理性", 5),)),
    ("报告书规范性", (("报告书是否规范", 5),)),
)
MAX_SCORE = sum(n for _, criteria in GOALS for _, n in criteria)

CUSTOM_VERSION = "practice-custom-v1"


class Rule(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    maximum: int = Field(strict=True, ge=1, le=100)
    description: str = Field(default="", max_length=500)


class Rubric(BaseModel):
    items: list[Rule] = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def distinct_names(self):
        if len({item.name.casefold() for item in self.items}) != len(self.items):
            raise ValueError("评分项名称不能重复")
        return self


def default_items():
    return [dict(name=name, maximum=n, description="") for _, group in GOALS for name, n in group]


def maximum(rubric):
    return sum(item["maximum"] for item in rubric["items"]) if rubric else MAX_SCORE


def snapshot(rubric):
    if not rubric:
        return {"rubricVersion": VERSION, "maxScore": MAX_SCORE}
    return {"rubricVersion": CUSTOM_VERSION, "maxScore": maximum(rubric), "rubric": rubric}


def grading_plan(rubric):
    """Retain the existing evidence checks and item indices when reweighting a standard."""
    rules = rubric["items"] if rubric else default_items()
    remaining = {item["name"]: item for item in rules}
    groups = []
    for index, (title, group) in enumerate(GOALS):
        entries = []
        for position, (name, _) in enumerate(group):
            # The local format check only tests the five original conditions.
            if name in remaining and not (index == 3 and remaining[name].get("description")):
                entries.append((position, remaining.pop(name)))
        if entries:
            groups.append((index, title, entries))
    if remaining:
        groups.append((4, "教师自定义评分项", list(enumerate(remaining.values()))))
    return groups
