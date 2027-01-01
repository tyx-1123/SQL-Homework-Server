"""Leased MySQL queue. Each job has a unique claim token, renewed by the coordinator."""
import logging
import os
from pathlib import Path
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy import or_

from .config import get_settings
from .database import SessionLocal
from .models import ExportJob, GradingTask, Project, Submission, WorkerStatus
from .services import exporter, grading, project_grading

log = logging.getLogger("sql-homework.worker")


def recover_stale():
    cutoff = datetime.now() - timedelta(seconds=120)
    with SessionLocal.begin() as db:
        for model in (GradingTask, Project, ExportJob):
            stale = (db.query(model).filter(model.status == "running",
                     or_(model.heartbeat < cutoff, model.heartbeat.is_(None)))
                     .with_for_update(skip_locked=True).all())
            for job in stale:
                job.owner = None
                job.status = "error"
                if model is Project:
                    job.progress = "判研进程中断，可重新判研"
                if model is GradingTask:
                    job.error = "判研进程心跳超时，请教师核对并重试"
                    job.finished_at = datetime.now()
                    submission = db.get(Submission, job.submission_id)
                    if submission and submission.status in ("queued", "grading"):
                        submission.status = "error"


def claim(model):
    with SessionLocal.begin() as db:
        now = datetime.now()
        candidates = (db.query(model.id).filter(model.status == "queued",
                      or_(model.available_at.is_(None), model.available_at <= now))
                      .order_by(model.created_at, model.id).limit(16).all())
        # Lock one primary key at a time. A sorted locking scan can lock the entire queue.
        for key, in candidates:
            job = (db.query(model).filter_by(id=key, status="queued")
                   .with_for_update(skip_locked=True).one_or_none())
            if job is None or (job.available_at and job.available_at > now):
                continue
            job.status = "running"
            job.owner = uuid4().hex
            job.heartbeat = now
            job.attempts += 1
            return job.id, job.owner
        return None


def maintain(active, worker_id, capacity):
    with SessionLocal.begin() as db:
        db.merge(WorkerStatus(id=worker_id, heartbeat=datetime.now(), capacity=capacity,
                              project_capacity=get_settings().project_concurrency))
        db.query(WorkerStatus).filter(WorkerStatus.heartbeat < datetime.now()-timedelta(days=1)).delete()
        for future, (model, key, owner) in list(active.items()):
            if future.done():
                active.pop(future)
                if future.exception():
                    log.error("Job %s failed: %s", key, type(future.exception()).__name__)
            else:
                db.query(model).filter_by(id=key, owner=owner, status="running").update(
                    {"heartbeat": datetime.now()}, synchronize_session=False)


def run_forever():
    logging.basicConfig(level=logging.INFO)
    get_settings().validate_release()
    capacity = max(1, min(8, get_settings().grading_concurrency))
    projects = get_settings().project_concurrency
    heartbeat_path = os.environ.get("WORKER_HEARTBEAT_FILE")
    active = {}
    worker_id = uuid4().hex
    last_check = -10
    log.info("Worker started with %d grading slots, %d project slots and 1 export slot", capacity, projects)
    with ThreadPoolExecutor(max_workers=capacity + projects + 1) as pool:
        while True:
            try:
                if time.monotonic() - last_check >= 10 or any(f.done() for f in active):
                    maintain(active, worker_id, capacity)
                    recover_stale()
                    if heartbeat_path:
                        Path(heartbeat_path).touch()
                    last_check = time.monotonic()
                for model, handler, slots in [(GradingTask, grading.process, capacity),
                                              (Project, project_grading.process, projects), (ExportJob, exporter.process, 1)]:
                    busy = sum(m is model for m, *_ in active.values())
                    for _ in range(slots - busy):
                        ticket = claim(model)
                        if ticket is None:
                            break
                        active[pool.submit(handler, *ticket)] = (model, *ticket)
            except Exception:
                log.exception("Queue unavailable, retrying")
            time.sleep(2)


if __name__ == "__main__":
    run_forever()
