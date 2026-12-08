from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from typing import Dict, Any

from app.database.session import get_db
from app.core.dependencies import get_current_user, check_project_access
from app.models.all_models import Project, User, UserRole, Document, DocumentStatus
from app.services.knowledge_extractor.extractor import KnowledgeExtractor
from app.services.job_runner import create_job, submit_background_job

router = APIRouter(tags=["AI Reconstruction"])

@router.post("/projects/{project_id}/analyse")
def trigger_project_reconstruction(
    project_id: int,
    async_job: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """
    Core AI Reconstruction Endpoint:
    Processes all indexed project documents, extracts tasks, decisions, risks,
    dependencies, unresolved questions, links source evidence, and updates project knowledge.
    """
    project = check_project_access(
        project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value, UserRole.TEAM_MEMBER.value]
    )

    docs = db.query(Document).filter(
        Document.project_id == project_id,
        Document.processing_status == DocumentStatus.PROCESSED.value
    ).all()

    if not docs:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot analyze project: No processed documents available. Please upload project documents first."
        )

    if async_job:
        job = create_job(
            db,
            job_type="reconstruct_project",
            user_id=current_user.id,
            project_id=project_id,
            current_step=f"Queued AI reconstruction for {project.name}",
        )
        captured_uid = current_user.id
        captured_proj_name = project.name

        def _worker(job_db: Session, progress_cb):
            progress_cb(30, f"Extracting tasks, decisions, risks & evidence from {len(docs)} documents...")
            proj_row = job_db.query(Project).filter(Project.id == project_id).first()
            ext = KnowledgeExtractor(job_db, proj_row)
            analysis_res = ext.run_reconstruction(captured_uid)
            progress_cb(95, "Updating Knowledge Graph and Evidence Passport...")
            return {"status": "completed", "message": f"Reconstructed '{captured_proj_name}'", "analysis": analysis_res}

        submit_background_job(job_id=job.id, worker_fn=_worker)
        return {
            "status": "queued",
            "job_id": job.id,
            "message": f"Project AI reconstruction queued for '{project.name}'.",
        }

    extractor = KnowledgeExtractor(db, project)
    try:
        analysis_result = extractor.run_reconstruction(current_user.id)
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Knowledge reconstruction failed cleanly ({type(exc).__name__}).",
        )

    return {
        "status": "success",
        "message": f"Successfully reconstructed knowledge state for '{project.name}'",
        "analysis": analysis_result
    }

