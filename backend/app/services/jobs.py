"""Submission and its grading task share a transaction and a frozen assignment."""
import hashlib
import json

from ..config import get_settings
from ..models import GradingTask, SystemSetting


def snapshot(assignment, system=None):
    settings = get_settings()
    data = {key: getattr(assignment, key) for key in (
        "title", "requirement", "reference_sql", "expected_result", "ignore_row_order",
        "reference_image", "grading_config",
    )}
    if not data["grading_config"]:
        data["grading_config"] = {"weights": {"sql_audit": 10, "requirement": 45, "execution": 25,
                                               "image_match": 20, "quality": 0}, "fixtures": []}
    data.update(model=settings.llm_model, vision_model=settings.llm_vision_model,
                rubric_version=2 if assignment.grading_config else 1)
    data.update(pass_score=system.pass_score if system else 60,
                sandbox_timeout_ms=system.sandbox_timeout_ms if system else 5000)
    data["version"] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:16]
    return data


def enqueue(db, submission, assignment, original=None):
    data = original or snapshot(assignment, db.get(SystemSetting, 1))
    task = GradingTask(submission_id=submission.id, snapshot=data, status="queued")
    submission.status = "queued"
    db.add(task)
    db.flush()
    return task
