"""Offline regression fixtures for evidence-based project grading."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.schemas import Weights
from app.services import langgraph_flow as flow, practice_grading, project_checks, project_grading, project_review
from executor.real_backend import probe_query


SUCCESS = {"result_preview": {"columns": ["id"], "rows": [[1]]}, "views": False}
ORDER = """START TRANSACTION;
INSERT INTO Orders VALUES (1);
INSERT INTO OrderDetails VALUES (1, 5);
COMMIT;
SELECT id FROM Orders;"""
PROCEDURE = """DELIMITER //
CREATE PROCEDURE reviews_for(IN book_id INT)
BEGIN
 SELECT r.id FROM Reviews r WHERE r.BookID = book_id;
END //
DELIMITER ;
CALL reviews_for(1);"""
CURSOR = """CREATE PROCEDURE totals() BEGIN
 DECLARE cur CURSOR FOR SELECT UserID, Username FROM Users;
 OPEN cur; CLOSE cur;
END;"""


class EvidenceChecks(unittest.TestCase):
    def grade(self, sql, requirement, execution, audit=None, *, syntax_error=False, version=2):
        def judge(schema, system, content, **kwargs):
            if schema is flow.SqlAudit:
                if version == 2 and project_checks.confirmed(execution):
                    self.fail("An independently executed question must not be vetoed by a second syntax check")
                return {"has_error": syntax_error, "issues": []}
            if schema is flow.RequirementAudit:
                return audit or {"matches": True, "quality": 10, "checks": [
                    {"met": True, "criterion": "按要求写入", "evidence": "已插入"}]}
            self.fail("Unexpected judge")
        graph = flow.build_graph(judge=judge, executor=lambda *_: self.fail("No SQL replay"))
        part = dict(title="任务", requirement=requirement, sql=sql, practice=True, images=[])
        snapshot = dict(weights=Weights().model_dump(), models=["stub", "stub"], diagnosticVersion=version, **{"pass":60})
        with patch.object(flow, "_grading_graph", return_value=graph), patch.object(flow, "is_configured", return_value=True), \
                patch.object(practice_grading, "compare_practice", return_value=dict(verdict="matched", report="一致")):
            return project_grading.grade_part(part, execution, "", snapshot, None)

    def test_transaction_rollback_is_a_requirement(self):
        result = self.grade(ORDER + "\n-- ROLLBACK", "确保订单和明细同时成功或失败", SUCCESS)
        self.assertEqual(result["reason"], "failed_requirement")
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["score"], 45)
        self.assertEqual([s["ok"] for s in result["stages"]], [True, False, True])
        self.assertIn("回滚", result["stages"][1]["report"])
        self.assertIn("执行成功", result["verification"])
        self.assertFalse(project_checks.transaction_gap(ORDER, "插入两条记录并提交"))
        self.assertFalse(project_checks.transaction_gap(ORDER, "只验证提交，无需显式回滚"))
        self.assertFalse(project_checks.transaction_gap("INSERT INTO t VALUES(1); BEGIN; UPDATE t SET id=2; COMMIT;", "原子性"))
        self.assertFalse(project_checks.transaction_gap("START TRANSACTION; SELECT 1; COMMIT;", "原子性"))

    def test_legacy_flow_stops_at_static_failure(self):
        result = self.grade(ORDER, "事务", SUCCESS, syntax_error=True, version=1)
        self.assertEqual((result["reason"], result["score"]), ("failed_sql", 0))

    def test_table_case_does_not_lose_quality_points(self):
        audit = {"quality": 9, "quality_issues": [
            {"location": "查询", "problem": "表名 Books 与 books 大小写不同", "fix": "改成小写"}],
            "matches": True, "checks": [{"met": True, "criterion": "查询", "evidence": "第1行"}]}
        result = self.grade("SELECT id FROM Books", "查询编号", SUCCESS, audit)
        self.assertEqual((result["status"], result["score"]), ("passed", 100))
        self.assertEqual(result["stages"][-1]["deducted"], 0)

    def test_runtime_error_is_not_success(self):
        result = self.grade("SELECT id FROM Books", "查询编号", {"error":"Statement 1 failed: (1146, missing table)"})
        self.assertEqual(result["reason"], "failed_execution")
        self.assertIn("1146", result["stages"][-1]["report"])
        with self.assertRaises(flow.FlowError):
            self.grade("SELECT 1", "查询", {})

    def test_procedure_and_cursor_probe_only(self):
        seen = []
        def run(statements):
            seen.extend(statements)
            return SUCCESS["result_preview"]
        for sql, kind in [(PROCEDURE, "procedure"), (CURSOR, "cursor")]:
            part = {"sql": sql, "practice": True, "documentOnly": True}
            payload = project_checks.question_payload(part, 2)
            self.assertIsNone(project_checks.question_payload(part, 1))
            result = probe_query(payload, {}, run)
            self.assertTrue(result["documentOnly"])
            self.assertEqual(result["probe"], kind)
            question = self.grade(sql, "展示结果", result)
            self.assertEqual((question["score"], question["status"]), (100, "needs_review"))
            self.assertNotIn("execution", [s["stage"] for s in question["stages"]])
        self.assertEqual(len(seen), 2)
        self.assertIn("r.BookID = 1", seen[0])
        self.assertTrue(seen[1].endswith("LIMIT 0"))
        self.assertTrue(all(stmt.startswith("SELECT ") for stmt in seen))
        self.assertIsNone(project_checks.question_payload(dict(part, sql="CALL totals();"), 2))

    def test_case_and_rollback_corrections_preserve_original_review(self):
        job = SimpleNamespace(id="a" * 32, student_id="student", review=None,
            report=dict(prefix="p_"+"a"*12+"_", score=64, questions=[
                dict(score=0, stages=[], reason="failed_sql"),
                dict(score=80, stages=[], reason="passed")]))
        flags = {"results": [{"number": 1, "verified": True}, {"number": 2, "documentOnly": True}]}
        with patch.object(project_review.student_context, "build", return_value="test"), \
                patch.object(flow, "_executor", return_value=flags) as executor:
            report = project_review.effective_report(job)
            self.assertEqual(executor.call_args.args[0], "/project/evidence")
            self.assertIn("冲突", report["questions"][0]["verification"])
            self.assertIn("未运行", report["questions"][1]["verification"])
            self.assertNotIn("verification", job.report["questions"][0])
            self.assertEqual(report["score"], 64)
            executor.side_effect = flow.TransientError("offline")
            self.assertEqual(project_review.effective_report(job), job.report)
