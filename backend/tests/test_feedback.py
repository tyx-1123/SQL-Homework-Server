import unittest

from app.models import GradingStage
from app.serializers import stage_out
from app.services import langgraph_flow as flow
from app.services.feedback import execution_hint


class FeedbackChecks(unittest.TestCase):
    def setUp(self):
        self.issues = [
            {"location": "第 1 行建表", "problem": "字段名重复", "fix": "将第二个 id 改为 course_id。"},
            {"location": "第 2 行插入", "problem": "列数与值数不同", "fix": "补齐第二列的值。"},
        ]
        self.sql = {"has_error": False, "issues": []}
        self.audit = {"matches": True, "quality": 10, "quality_issues": [], "checks": [
            {"criterion": "返回编号", "met": True, "evidence": "第 3 行", "fix": ""},
        ]}
        table = {"columns": ["id"], "rows": [[1]]}
        self.state = {"sql": "SELECT 1 AS id", "student_context": "test", "requirement": "返回编号",
                      "expected_result": table, "config": {"weights": {"requirement": 35, "quality": 10}}}

        def judge(schema, system, content):
            return schema.model_validate(self.sql if schema is flow.SqlAudit else self.audit).model_dump()

        def execute(path, payload):
            return {"status": "evaluated", "result_preview": table}

        self.graph = flow.build_graph(judge=judge, executor=execute)

    def test_passes_have_one_sentence_even_for_archived_reports(self):
        result = self.graph.invoke(self.state)
        self.assertEqual(result["score"], 100)
        for stage in result["stages"]:
            self.assertTrue(stage["ok"])
            self.assertEqual(stage["report"].count("。"), 1)
            self.assertNotIn("\n", stage["report"])
        previous = GradingStage(stage="quality", ok=True, report="10/10 分。可读性良好。")
        for student in (True, False):
            self.assertEqual(stage_out(previous, student)["report"], "10/10 分，代码规范检查通过。")
        self.assertIn("可读性", previous.report)

    def test_legacy_pass_flag_does_not_hide_deductions(self):
        previous = GradingStage(stage="quality", ok=True, report=(
            "9/10 分。可读性良好。可小幅改进处：INSERT 建议写出列名；ORDER BY 可标注 ASC。整体质量较高。"))
        for student in (True, False):
            item = stage_out(previous, student)
            self.assertFalse(item["ok"])
            self.assertEqual(item["deducted"], 1)
            self.assertTrue(item["archived_feedback"])
            self.assertEqual(item["report"].splitlines(), [
                "9/10 分", "1. INSERT 建议写出列名", "2. ORDER BY 可标注 ASC。"])
        self.assertTrue(previous.ok)
        self.assertIn("可读性", previous.report)
        previous.report = "9/10 分，代码规范检查通过。"
        self.assertIn("原报告未记录具体扣分原因", stage_out(previous, True)["report"])

    def test_missing_reason_requires_review_without_capping_score(self):
        for issues in ([], [{"location": "第 1 行", "problem": " ", "fix": "改进"}]):
            self.audit.update(quality=9, quality_issues=issues)
            result = self.graph.invoke(self.state)
            self.assertEqual((result["status"], result["score"]), ("needs_review", 99))
            self.assertTrue(result["outputs"]["missing_deduction_reason"])
            self.assertIsNone(result["outputs"]["review_score_cap"])
            self.assertIn("教师复核批注", result["stages"][-1]["report"])

    def test_multiple_sql_errors_have_numbered_fixes_and_stop_execution(self):
        self.sql.update(has_error=True, issues=self.issues)
        result = self.graph.invoke(self.state)
        self.assertEqual((result["score"], result["status"]), (0, "failed_sql"))
        self.assertEqual(result["stages"][0]["report"].splitlines(), [
            "0/10 分", "1. 第 1 行建表，字段名重复。将第二个 id 改为 course_id。",
            "2. 第 2 行插入，列数与值数不同。补齐第二列的值。",
        ])

    def test_show_only_missing_requirements(self):
        self.audit["matches"] = False
        self.audit["checks"].append({"criterion": "按编号排序", "met": False,
                                     "evidence": "查询未排序", "fix": "添加 ORDER BY id。"})
        result = self.graph.invoke(self.state)
        self.assertLess(result["score"], 60)
        report = result["stages"][-1]["report"]
        self.assertNotIn("返回编号", report)
        self.assertIn("1. 按编号排序，查询未排序。添加 ORDER BY id。", report)

    def test_quality_deduction_does_not_fail_the_assignment(self):
        self.audit.update(quality=9, quality_issues=[
            {"location": "第 1 行查询", "problem": "别名含义不清", "fix": "将 n 改为 student_count。"}])
        result = self.graph.invoke(self.state)
        self.assertEqual((result["status"], result["score"]), ("passed", 99))
        item = result["stages"][-1]
        self.assertFalse(item["ok"])
        self.assertEqual(item["report"], "9/10 分\n1. 第 1 行查询，别名含义不清。将 n 改为 student_count。")
        self.assertEqual(stage_out(GradingStage(**item), True)["report"], item["report"])

    def test_execution_and_comparison_hints(self):
        hint = execution_hint("Statement 1 failed: (1054, 'Unknown column')")
        self.assertIn("字段名", hint)
        item = GradingStage(stage="image_match", ok=False, report="0/30 分\n1. 私有标准数据")
        student = stage_out(item, True)["report"]
        self.assertNotIn("私有标准数据", student)
        self.assertTrue(student.startswith("0/30 分\n1. "))
        item.report = "0/30 分\n1. 列名或列顺序不同：预期 ['secret']"
        student = stage_out(item, True)["report"]
        self.assertNotIn("secret", student)
        self.assertIn("AS", student)
        item.report = "0/30 分。教师标准 SQL 执行失败"
        self.assertIn("等待教师复核", stage_out(item, True)["report"])
