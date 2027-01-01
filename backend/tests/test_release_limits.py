"""Deterministic release checks. No outbound model or grading calls."""
import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook
from app.database import SessionLocal
from app.models import ModelUsage
from app.services import model_budget
from app.services.model_budget import reserve, BudgetExceeded
from app.services.exporter import _write_xlsx, _write_zip
from executor.real_backend import configuration, bounded_rows, State


class ReleaseTests(unittest.TestCase):
    def test_concurrent_budget(self):
        # Only this synthetic key is committed, so concurrent connections can see it.
        key = "T" + uuid4().hex[:9]
        settings = SimpleNamespace(model_daily_calls=7, model_daily_budget=0)
        def request(_):
            try:
                reserve(key, settings)
                return 1
            except BudgetExceeded:
                return 0
        try:
            with ThreadPoolExecutor(max_workers=8) as pool:
                self.assertEqual(sum(pool.map(request, range(40))), 7)
            with SessionLocal.begin() as db:
                row = db.get(ModelUsage, key)
                self.assertEqual(row.calls, 7)
                row.cost = 10
            settings.model_daily_calls, settings.model_daily_budget = 8, 10
            with self.assertRaises(BudgetExceeded):
                reserve(key, settings)
        finally:
            with SessionLocal.begin() as db:
                db.query(ModelUsage).filter_by(day=key).delete()

    def test_meter_estimates_prices_and_keeps_error_costs(self):
        from langchain_core.messages import AIMessage
        from langchain_core.outputs import ChatGeneration, LLMResult

        key = "T" + uuid4().hex[:9]
        settings = SimpleNamespace(model_daily_calls=2, model_daily_budget=10,
                                   input_price_per_million=2, output_price_per_million=4)
        class FakeModel:
            def invoke(self, messages, config):
                msg = AIMessage(content="test", response_metadata={"model_name": "stub"},
                    usage_metadata=dict(input_tokens=50, output_tokens=20, total_tokens=70))
                config["callbacks"][-1].on_llm_end(LLMResult(generations=[[ChatGeneration(message=msg)]]))
                raise ValueError("simulated output validation error")
        try:
            with patch.object(model_budget, "date") as day, patch.object(model_budget, "get_settings", return_value=settings):
                day.today.return_value.isoformat.return_value = key
                with self.assertRaises(ValueError):
                    model_budget.invoke(FakeModel(), [], None)
            with SessionLocal() as db:
                usage = db.get(ModelUsage, key)
                self.assertEqual(usage.calls, 1)
                self.assertAlmostEqual(usage.cost, 0.00018)
        finally:
            with SessionLocal.begin() as db:
                db.query(ModelUsage).filter_by(day=key).delete()

    def test_stream_result_limit_and_release(self):
        end = time.monotonic() + 5
        self.assertEqual(bounded_rows(iter([(1,), (2,)]), 1, 100, end)[:2], ([[1]], True))
        self.assertEqual(bounded_rows(iter([("大" * 100,)]), 100, 100, end)[:2], ([], True))
        with self.assertRaises(ValueError):
            bounded_rows(iter([(1,)]), 100, 100, end - 10)
        state = State({"slots": 2})
        for _ in range(400):
            state.record("evaluate")
        self.assertEqual(len(state.snapshot()["events"]), 300)
        self.assertEqual(state.snapshot()["counts"]["evaluate"], 400)
        self.assertTrue(state.slots.acquire(False))
        self.assertTrue(state.slots.acquire(False))
        self.assertFalse(state.slots.acquire(False))

    def test_production_scope_required(self):
        env = dict(ENVIRONMENT="production", MYSQL_DATABASE="test", MYSQL_USER="fixture",
                   MYSQL_PASSWORD="fixture", TEST_BACKEND_TOKEN="fixture", STUDENT_CONTEXT_SECRET="fixture")
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaisesRegex(ValueError, "MYSQL_SCOPED_ACCOUNTS"):
                configuration()
            os.environ["MYSQL_SCOPED_ACCOUNTS"] = "true"
            self.assertTrue(configuration()["scoped"])

    def test_combined_workbooks(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "grades.xlsx"
            values = [["学号", "正式得分"], ["001", 85], ["002", ""]]
            _write_xlsx([], path, combined=values)
            wb = load_workbook(path, read_only=True)
            self.assertEqual(list(wb["班级综合成绩"].values)[1], ("001", 85))
            wb.close()
            _write_zip([], path.with_suffix(".zip"), combined=values)
            with ZipFile(path.with_suffix(".zip")) as archive:
                self.assertIn("001,85", archive.read("combined-grades.csv").decode("utf-8-sig"))
                self.assertIn("grade-summary.csv", archive.namelist())
