import unittest

from app.services import langgraph_flow
from app.services.result_comparison import compare_results, validate_result
from app.models import Assignment
from app.serializers import assignment_out


class ResultComparisonChecks(unittest.TestCase):
    def test_student_assignment_hides_confirmed_answer(self):
        assignment = Assignment(id="example", title="题目", requirement="查询结果", class_id="room",
                                expected_result={"columns": ["n"], "rows": [[1]]},
                                reference_sql="SELECT 1 AS n",
                                ignore_row_order=False, status="open")
        teacher = assignment_out(assignment, "班级", 0, 0, None, None)
        student = assignment_out(assignment, "班级", 0, 0, None, "student-id")
        self.assertEqual(teacher["expected_result"], {"columns": ["n"], "rows": [[1]]})
        self.assertIsNone(student["expected_result"])
        self.assertTrue(student["has_expected_result"])
        self.assertEqual(teacher["reference_sql"], "SELECT 1 AS n")
        self.assertIsNone(student["reference_sql"])
        self.assertTrue(student["has_reference_sql"])

    def test_numeric_null_and_whitespace_normalization(self):
        expected = {"columns": ["id", "name", "note"], "rows": [["1.00", " Alice ", "NULL"]]}
        actual = {"columns": ["ID", "name", "note"], "rows": [[1, "Alice", None]]}
        self.assertTrue(compare_results(expected, actual)[0])

    def test_long_decimals_keep_significant_digits(self):
        expected = {"columns": ["n"], "rows": [["12345678901234567890123456789.01"]]}
        actual = {"columns": ["n"], "rows": [["12345678901234567890123456789.02"]]}
        for unordered in (False, True):
            self.assertFalse(compare_results(expected, actual, ignore_row_order=unordered)[0])

    def test_order_is_only_ignored_when_enabled_and_duplicates_count(self):
        expected = {"columns": ["n"], "rows": [[1], [2], [2]]}
        reordered = {"columns": ["n"], "rows": [[2], [1], [2]]}
        self.assertFalse(compare_results(expected, reordered)[0])
        self.assertTrue(compare_results(expected, reordered, ignore_row_order=True)[0])
        self.assertFalse(compare_results(expected, {"columns": ["n"], "rows": [[2], [1], [1]]}, ignore_row_order=True)[0])

    def test_incomplete_preview_requires_review(self):
        with self.assertRaisesRegex(ValueError, "预览不完整"):
            compare_results({"columns": ["n"], "rows": [[1]]},
                            {"columns": ["n"], "rows": [[1]], "truncated": True})
        with self.assertRaisesRegex(ValueError, "预览不完整"):
            compare_results({"columns": ["n"], "rows": [[1]], "truncated": True},
                            {"columns": ["n"], "rows": [[1]]})
        with self.assertRaisesRegex(ValueError, "单元格数"):
            validate_result({"columns": ["a", "b"], "rows": [[1]]})

    def test_confirmed_table_skips_vision(self):
        def judge(schema, system, content, vision=False):
            if schema is langgraph_flow.SqlAudit:
                return {"has_error": False, "report": "通过"}
            return {"matches": True, "report": "通过", "checks": [{"criterion": "返回结果", "met": True, "evidence": "第 1 行"}]}

        def executor(path, payload):
            return {"status": "evaluated", "result_preview": {"columns": ["n"], "rows": [[1]]}}

        graph = langgraph_flow.build_graph(judge=judge, executor=executor,
                                           image_data=lambda _: self.fail("不应调用图片模型"))
        state = {"sql": "SELECT 1", "requirement": "返回 1", "reference_image": "unused",
                 "student_context": "x", "expected_result": {"columns": ["n"], "rows": [["1"]]}}
        matched = graph.invoke(state)
        self.assertEqual((matched["status"], matched["score"]), ("passed", 100))
        self.assertEqual(matched["outputs"]["comparison_source"], "confirmed_table")
        state["expected_result"] = {"columns": ["n"], "rows": [["2"]]}
        mismatched = graph.invoke(state)
        self.assertEqual((mismatched["status"], mismatched["score"]), ("needs_review", 59))
        self.assertEqual(mismatched["outputs"]["image_verdict"], "mismatched")

    def test_reference_sql_takes_priority_and_failure_needs_review(self):
        reference_error = None
        def judge(schema, system, content, vision=False):
            if schema is langgraph_flow.SqlAudit:
                return {"has_error": False, "report": "通过"}
            return {"matches": True, "report": "通过", "checks": [{"criterion": "查询", "met": True, "evidence": "第 1 行"}]}

        def executor(path, payload):
            self.assertEqual(path, "/evaluate")
            self.assertEqual(payload["reference_sql"], "SELECT 1 AS n")
            result = {"status": "evaluated", "result_preview": {"columns": ["n"], "rows": [[1]]}}
            if reference_error:
                result["reference_error"] = reference_error
            else:
                result["reference_preview"] = {"columns": ["n"], "rows": [[1]]}
            return result

        graph = langgraph_flow.build_graph(judge=judge, executor=executor,
                                           image_data=lambda _: self.fail("不应调用图片模型"))
        state = {"sql": "SELECT 1 AS n", "requirement": "返回一行", "reference_image": "unused",
                 "student_context": "x", "expected_result": {"columns": ["n"], "rows": [[999]]},
                 "reference_sql": "SELECT 1 AS n"}
        passed = graph.invoke(state)
        self.assertEqual((passed["status"], passed["score"]), ("passed", 100))
        self.assertEqual(passed["outputs"]["comparison_source"], "reference_sql")
        reference_error = "标准脚本出错"
        unknown = graph.invoke(state)
        self.assertEqual((unknown["status"], unknown["score"]), ("needs_review", 59))
        self.assertEqual(unknown["outputs"]["image_verdict"], "unknown")

    def test_weighted_hidden_cases(self):
        def judge(schema, system, content, vision=False):
            if schema is langgraph_flow.SqlAudit:
                return {"has_error": False, "report": "ok"}
            return {"matches": True, "report": "ok", "quality": 8,
                    "quality_issues": [{"location": "第 1 行查询", "problem": "别名不清", "fix": "使用明确的别名。"}],
                    "checks": [{"criterion": "query", "met": True, "evidence": "line 1"}]}

        def executor(path, payload):
            expected = {"columns": ["n"], "rows": [[1]]}
            return {"status": "evaluated", "reference_preview": expected,
                    "result_preview": {"columns": ["n"], "rows": [[int(payload["fixture"])]]}}

        graph = langgraph_flow.build_graph(judge=judge, executor=executor)
        weights = {"sql_audit": 10, "requirement": 30, "execution": 20, "image_match": 30, "quality": 10}
        state = {"sql": "SELECT 1", "requirement": "query", "student_context": "test", "reference_sql": "SELECT 1",
                 "config": {"weights": weights, "fixtures": ["1", "2"]}}
        result = graph.invoke(state)
        self.assertEqual(result["score"], 59)
        self.assertEqual(result["outputs"]["tests_passed"], 1)
        self.assertEqual(result["outputs"]["score_breakdown"]["image_match"], 15)
        state["config"]["fixtures"] = ["1", "1"]
        self.assertEqual(graph.invoke(state)["score"], 98)

    def test_unreadable_image_is_unknown(self):
        audit = langgraph_flow._normalize_image_audit({"verdict": "mismatched", "report": "无法查看参考图片"})
        self.assertEqual(audit["verdict"], "unknown")


if __name__ == "__main__":
    unittest.main()
