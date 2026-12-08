from typing import List, Dict, Any, Optional
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.core.dependencies import get_current_user, check_project_access, is_demo_account
from app.models.all_models import User, UserRole, BackgroundJob, Project, ProjectMembership
from app.services.job_runner import serialize_job

router = APIRouter(prefix="/jobs", tags=["Background Jobs"])


@router.get("", response_model=List[Dict[str, Any]])
def list_workspace_jobs(
    project_id: Optional[int] = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List durable background jobs accessible to the current user."""
    query = db.query(BackgroundJob)
    if project_id is not None:
        check_project_access(project_id, current_user, db)
        query = query.filter(BackgroundJob.project_id == project_id)
    else:
        if current_user.role == UserRole.ADMIN.value and not is_demo_account(current_user):
            pass
        else:
            member_pids = [
                m[0] for m in db.query(ProjectMembership.project_id).filter(ProjectMembership.user_id == current_user.id).all()
            ]
            owner_pids = [
                p[0] for p in db.query(Project.id).filter(Project.owner_id == current_user.id).all()
            ]
            allowed_pids = list(set(member_pids + owner_pids))
            if allowed_pids:
                query = query.filter(
                    (BackgroundJob.project_id.in_(allowed_pids))
                    | ((BackgroundJob.project_id.is_(None)) & (BackgroundJob.user_id == current_user.id))
                )
            else:
                query = query.filter(BackgroundJob.user_id == current_user.id)

    jobs = query.order_by(BackgroundJob.created_at.desc(), BackgroundJob.id.desc()).limit(limit).all()
    return [serialize_job(j) for j in jobs]


@router.get("/project/{project_id}", response_model=List[Dict[str, Any]])
def list_project_jobs(
    project_id: int,
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    check_project_access(project_id, current_user, db)
    jobs = (
        db.query(BackgroundJob)
        .filter(BackgroundJob.project_id == project_id)
        .order_by(BackgroundJob.created_at.desc(), BackgroundJob.id.desc())
        .limit(limit)
        .all()
    )
    return [serialize_job(j) for j in jobs]


@router.get("/{job_id}", response_model=Dict[str, Any])
def get_job_status(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    job = db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.project_id is not None:
        check_project_access(job.project_id, current_user, db)
    elif job.user_id != current_user.id and not (current_user.role == UserRole.ADMIN.value and not is_demo_account(current_user)):
        raise HTTPException(status_code=403, detail="Not authorized to view this background job.")
    return serialize_job(job)


@router.post("/{job_id}/cancel", response_model=Dict[str, Any])
def cancel_job(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    job = db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.project_id is not None:
        check_project_access(
            job.project_id,
            current_user,
            db,
            allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value, UserRole.TEAM_MEMBER.value],
        )
    elif job.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized to cancel this job.")

    if job.status in ("completed", "partial", "failed", "cancelled"):
        return serialize_job(job)

    job.cancel_requested = True
    if job.status == "queued":
        job.status = "cancelled"
        job.current_step = "Cancelled before start"
        job.completed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(job)
    return serialize_job(job)
