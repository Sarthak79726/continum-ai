from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import Dict, Any

from app.database.session import get_db
from app.core.dependencies import get_current_user
from app.models.all_models import User, UserRole, AuditLog
from app.services.sample_data.generator import load_sample_dataset, purge_sample_dataset

router = APIRouter(prefix="/demo", tags=["Demonstration Dataset"])

@router.post("/load", status_code=status.HTTP_201_CREATED)
def load_demo(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """
    Initializes the synthetic demonstration project:
    'SMART CAMPUS MANAGEMENT SYSTEM' (Departing lead developer: Rahul)
    Loads 4 realistic documents (.pdf, .txt, .csv, .docx),
    runs vector indexing in ChromaDB, and performs structured AI reconstruction.
    """
    if current_user.role == UserRole.INCOMING_MEMBER.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Incoming members cannot load or purge demonstration datasets."
        )
    proj = load_sample_dataset(db, current_user)
    db.add(AuditLog(user_id=current_user.id, project_id=proj.id, action="DEMO_DATASET_LOADED", details=f"Loaded isolated demo dataset '{proj.name}'."))
    db.commit()
    return {
        "status": "success",
        "message": "Sample demonstration project 'Smart Campus Management System (DEMO)' loaded successfully.",
        "project_id": proj.id,
        "project_name": proj.name
    }

@router.delete("/purge")
def purge_demo(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """
    Removes the synthetic demonstration project and clears its vector index.
    """
    if current_user.role == UserRole.INCOMING_MEMBER.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Incoming members cannot load or purge demonstration datasets."
        )
    from app.services.project_deletion_service import ProjectDeletionError
    try:
        purge_sample_dataset(db, current_user)
    except ProjectDeletionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    db.add(AuditLog(user_id=current_user.id, action="DEMO_DATASET_PURGED", details=f"Purged demo datasets owned by {current_user.email}."))
    db.commit()
    return {
        "status": "success",
        "message": "Demonstration dataset removed."
    }

