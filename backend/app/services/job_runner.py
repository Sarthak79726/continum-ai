import logging
import threading
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional
from sqlalchemy.orm import Session

from app.database.session import SessionLocal
from app.models.all_models import BackgroundJob

logger = logging.getLogger("continuum.jobs")


class JobCancelledError(Exception):
    """Raised when a queued or running background job is cancelled by the user."""


def serialize_job(job: BackgroundJob) -> Dict[str, Any]:
    return {
        "id": job.id,
        "project_id": job.project_id,
        "user_id": job.user_id,
        "job_type": job.job_type,
        "target_id": job.target_id,
        "status": job.status,
        "progress_pct": int(job.progress_pct or 0),
        "current_step": job.current_step or "",
        "cancel_requested": bool(job.cancel_requested),
        "result_json": job.result_json or {},
        "error_message": job.error_message,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "updated_at": job.updated_at.isoformat() if job.updated_at else None,
    }


def create_job(
    db: Session,
    *,
    job_type: str,
    user_id: Optional[int],
    project_id: Optional[int] = None,
    target_id: Optional[int] = None,
    current_step: str = "Queued",
) -> BackgroundJob:
    job = BackgroundJob(
        project_id=project_id,
        user_id=user_id,
        job_type=job_type,
        target_id=target_id,
        status="queued",
        progress_pct=5,
        current_step=current_step,
        cancel_requested=False,
        result_json={},
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def update_job_progress(
    db: Session,
    job_id: int,
    *,
    progress_pct: Optional[int] = None,
    current_step: Optional[str] = None,
    status: Optional[str] = None,
    result_json: Optional[Dict[str, Any]] = None,
    error_message: Optional[str] = None,
    check_cancel: bool = True,
) -> Optional[BackgroundJob]:
    job = db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()
    if not job:
        return None
    if check_cancel and job.cancel_requested:
        job.status = "cancelled"
        job.current_step = "Cancelled by user"
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        raise JobCancelledError("Job cancelled by user request.")

    if status is not None:
        job.status = status
        if status == "running" and not job.started_at:
            job.started_at = datetime.now(timezone.utc)
        if status in ("completed", "partial", "failed", "cancelled"):
            job.completed_at = datetime.now(timezone.utc)
    if progress_pct is not None:
        job.progress_pct = max(0, min(100, int(progress_pct)))
    if current_step is not None:
        job.current_step = str(current_step)[:195]
    if result_json is not None:
        job.result_json = result_json
    if error_message is not None:
        job.error_message = error_message
    db.commit()
    return job


def submit_background_job(
    *,
    job_id: int,
    worker_fn: Callable[[Session, Callable[[int, str], None]], Dict[str, Any]],
) -> None:
    """
    Runs a durable job worker on a daemon thread using an isolated SQLAlchemy session,
    recording progress, partial status, failures, and cancellation in PostgreSQL/SQLite.
    """
    def _runner():
        db = SessionLocal()
        try:
            def _progress(pct: int, step: str) -> None:
                update_job_progress(db, job_id, status="running", progress_pct=pct, current_step=step)

            update_job_progress(db, job_id, status="running", progress_pct=10, current_step="Starting job...")
            result = worker_fn(db, _progress) or {}
            final_status = "partial" if str(result.get("status") or "").lower() == "partial" else "completed"
            final_step = result.get("message") or ("Completed with partial warnings" if final_status == "partial" else "Completed")
            update_job_progress(
                db,
                job_id,
                status=final_status,
                progress_pct=100,
                current_step=str(final_step)[:195],
                result_json=result,
                check_cancel=False,
            )
        except JobCancelledError:
            db.rollback()
            update_job_progress(
                db,
                job_id,
                status="cancelled",
                current_step="Cancelled by user",
                check_cancel=False,
            )
        except Exception as exc:
            db.rollback()
            err_text = f"{type(exc).__name__}: {str(exc)[:500]}"
            logger.warning(f"Background job {job_id} failed: {err_text}")
            update_job_progress(
                db,
                job_id,
                status="failed",
                current_step="Job failed",
                error_message=str(exc)[:1000] or type(exc).__name__,
                check_cancel=False,
            )
        finally:
            db.close()

    thread = threading.Thread(target=_runner, name=f"continuum-job-{job_id}", daemon=True)
    thread.start()


def recover_stale_jobs_on_startup() -> int:
    """
    Marks any queued/running jobs left behind by a container restart or crash as failed
    and resets interrupted SourceConnection sync statuses so the frontend can safely retry.
    """
    db = SessionLocal()
    try:
        from app.models.all_models import SourceConnection
        stale = (
            db.query(BackgroundJob)
            .filter(BackgroundJob.status.in_(["queued", "running"]))
            .all()
        )
        now = datetime.now(timezone.utc)
        for job in stale:
            job.status = "failed"
            job.current_step = "Interrupted by server restart"
            job.error_message = "Worker restarted before job completion; safe to retry."
            job.completed_at = now

        stuck_sources = (
            db.query(SourceConnection)
            .filter(
                SourceConnection.sync_status.in_([
                    "queued", "syncing", "fetching_metadata", "importing_contributors",
                    "importing_commits", "importing_pull_requests", "importing_issues",
                    "analyzing_source_files", "indexing_evidence",
                ])
            )
            .all()
        )
        for conn in stuck_sources:
            conn.sync_status = "failed"
            meta = dict(conn.metadata_json or {})
            meta["last_error"] = "Synchronization interrupted by server restart; click Synchronize Now or Resume to retry."
            conn.metadata_json = meta

        if stale or stuck_sources:
            db.commit()
        return len(stale)
    except Exception as exc:
        logger.debug(f"Stale job cleanup skipped: {type(exc).__name__}")
        return 0
    finally:
        db.close()
