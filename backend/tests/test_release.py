import unittest

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.services import langgraph_flow, login_guard


class ReleaseChecks(unittest.TestCase):
    def test_production_rejects_local_configuration(self):
        settings = Settings(environment="production", demo_mode=True)
        with self.assertRaisesRegex(RuntimeError, "DEMO_MODE"):
            settings.validate_release()

    def test_production_rejects_example_jwt(self):
        settings = Settings(environment="production", demo_mode=False,
                            database_url="mysql+pymysql://db/test",
                            jwt_secret="replace-with-a-long-random-string")
        with self.assertRaisesRegex(RuntimeError, "JWT_SECRET"):
            settings.validate_release()

    def test_health_and_database_readiness(self):
        with TestClient(app) as client:
            self.assertEqual(client.get("/api/v1/health").status_code, 200)
            self.assertEqual(client.get("/api/v1/ready").status_code, 200)

    def test_login_guard(self):
        key = "release-test:unknown"
        login_guard.succeeded(key)
        for _ in range(5):
            login_guard.failed(key)
        self.assertTrue(login_guard.blocked(key))
        login_guard.succeeded(key)
        self.assertFalse(login_guard.blocked(key))

    def test_graph_rejects_unconfirmed_evaluation(self):
        def judge(schema, system, content, vision=False):
            if schema is langgraph_flow.SqlAudit:
                return {"has_error": False, "report": "通过"}
            if schema is langgraph_flow.RequirementAudit:
                return {"matches": True, "report": "通过", "checks": [
                {"criterion": "返回一行", "met": True, "evidence": "第 1 行"},
                ]}
            return {"verdict": "matched", "report": "图片一致"}

        def executor(path, payload):
            return {"status": "failed"}

        graph = langgraph_flow.build_graph(judge=judge, executor=executor, image_data=lambda _: "data:image/png;base64,AA==")
        with self.assertRaisesRegex(Exception, "未确认独立评估成功"):
            graph.invoke({"sql": "SELECT 1;", "requirement": "返回 1", "reference_image": "x", "student_context": "x"})

    def test_graph_branches(self):
        calls = []

        def executor(path, payload):
            calls.append(path)
            return {"status": "evaluated", "result_preview": {"columns": ["n"], "rows": [[1]]}}

        def invoke(sql_error=False, requirement_match=True, image_match=True, execution_error=False):
            calls.clear()

            def judge(schema, system, content, vision=False):
                if schema is langgraph_flow.SqlAudit:
                    return {"has_error": sql_error, "report": "SQL 结论"}
                if schema is langgraph_flow.RequirementAudit:
                    return {"matches": requirement_match, "report": "要求结论", "checks": [
                        {"criterion": "返回一行", "met": True, "evidence": "第 1 行"},
                        {"criterion": "结果正确", "met": requirement_match, "evidence": "第 1 行"},
                    ]}
                return {"verdict": "matched" if image_match else "mismatched", "report": "图片结论"}

            def run_executor(path, payload):
                if execution_error:
                    raise langgraph_flow.SqlExecutionError("SQL 执行失败")
                return executor(path, payload)

            graph = langgraph_flow.build_graph(judge=judge, executor=run_executor, image_data=lambda _: "data:image/png;base64,AA==")
            return graph.invoke({"sql": "SELECT 1;", "requirement": "返回 1", "reference_image": "x", "student_context": "x"})

        self.assertEqual(invoke(sql_error=True)["score"], 0)
        self.assertEqual(calls, [])
        failed_requirement = invoke(requirement_match=False)
        self.assertEqual(failed_requirement["status"], "failed_requirement")
        self.assertLess(failed_requirement["score"], 60)
        self.assertEqual(failed_requirement["outputs"]["score_breakdown"]["requirement"], 22)
        self.assertEqual(calls, [])
        failed_execution = invoke(execution_error=True)
        self.assertEqual((failed_execution["status"], failed_execution["score"]), ("failed_execution", 55))
        passed = invoke(image_match=True)
        self.assertEqual((passed["status"], passed["score"]), ("passed", 100))
        self.assertEqual(calls, ["/evaluate"])
        needs_review = invoke(image_match=False)
        self.assertEqual((needs_review["status"], needs_review["score"]), ("needs_review", 59))
        self.assertEqual(needs_review["outputs"]["score_before_cap"], 80)
        self.assertEqual(needs_review["outputs"]["review_score_cap"], 59)
        self.assertEqual(needs_review["outputs"]["score_total"], 59)
        self.assertEqual(calls, ["/evaluate"])

    def test_requirement_score_requires_evidence_and_caps_failure(self):
        audit = {"matches": True, "checks": []}
        self.assertEqual(langgraph_flow._requirement_score(audit), (False, 0, 0, 0))
        audit["checks"] = [{"met": True}, {"met": False}]
        self.assertEqual(langgraph_flow._requirement_score(audit), (False, 22, 1, 2))


if __name__ == "__main__":
    unittest.main()
