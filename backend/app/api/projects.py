import os
import shutil
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.session import get_db
from app.core.dependencies import get_current_user, check_project_access, require_role, is_demo_account
from app.models.all_models import (
    Project, ProjectMembership, Document, Task, Risk, User, UserRole, AuditLog,
    EmployeeProfile, EmployeeHandover
)
from app.schemas.all_schemas import ProjectCreate, ProjectUpdate, ProjectResponse
from app.services.vector_store.chroma_service import vector_store

router = APIRouter(prefix="/projects", tags=["Projects"])

@router.get("", response_model=List[ProjectResponse])
def list_projects(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.role == UserRole.ADMIN.value and not is_demo_account(current_user):
        projects = db.query(Project).all()
    elif is_demo_account(current_user):
        member_proj_ids = [
            m.project_id for m in db.query(ProjectMembership).filter(ProjectMembership.user_id == current_user.id).all()
        ]
        projects = db.query(Project).filter(
            (Project.owner_id == current_user.id) | (Project.id.in_(member_proj_ids)) | (Project.is_demo == True)
        ).all()
    else:
        # Projects owned or memberships
        member_proj_ids = [
            m.project_id for m in db.query(ProjectMembership).filter(ProjectMembership.user_id == current_user.id).all()
        ]
        projects = db.query(Project).filter(
            (Project.owner_id == current_user.id) | (Project.id.in_(member_proj_ids))
        ).all()

    result = []
    for p in projects:
        doc_count = db.query(Document).filter(Document.project_id == p.id).count()
        task_count = db.query(Task).filter(Task.project_id == p.id).count()
        risk_count = db.query(Risk).filter(Risk.project_id == p.id).count()
        
        resp = ProjectResponse(
            id=p.id,
            name=p.name,
            description=p.description,
            status=p.status,
            owner_id=p.owner_id,
            is_demo=p.is_demo,
            created_at=p.created_at,
            updated_at=p.updated_at,
            owner_name=p.owner.name if p.owner else "Unknown",
            document_count=doc_count,
            task_count=task_count,
            risk_count=risk_count
        )
        result.append(resp)
    return result

@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    project_in: ProjectCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.role == UserRole.INCOMING_MEMBER.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Incoming team members cannot create new projects."
        )
    project = Project(
        name=project_in.name.strip(),
        description=project_in.description.strip() if project_in.description else None,
        status=project_in.status or "active",
        owner_id=current_user.id,
        is_demo=False
    )
    db.add(project)
    db.commit()
    db.refresh(project)

    # Add owner membership
    membership = ProjectMembership(
        project_id=project.id,
        user_id=current_user.id,
        role=UserRole.PROJECT_MANAGER.value
    )
    db.add(membership)

    audit = AuditLog(
        user_id=current_user.id,
        project_id=project.id,
        action="PROJECT_CREATED",
        details=f"Project '{project.name}' initialized."
    )
    db.add(audit)
    db.commit()

    return ProjectResponse(
        id=project.id,
        name=project.name,
        description=project.description,
        status=project.status,
        owner_id=project.owner_id,
        is_demo=project.is_demo,
        created_at=project.created_at,
        updated_at=project.updated_at,
        owner_name=current_user.name,
        document_count=0,
        task_count=0,
        risk_count=0
    )

@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = check_project_access(project_id, current_user, db)
    doc_count = db.query(Document).filter(Document.project_id == project.id).count()
    task_count = db.query(Task).filter(Task.project_id == project.id).count()
    risk_count = db.query(Risk).filter(Risk.project_id == project.id).count()

    return ProjectResponse(
        id=project.id,
        name=project.name,
        description=project.description,
        status=project.status,
        owner_id=project.owner_id,
        is_demo=project.is_demo,
        created_at=project.created_at,
        updated_at=project.updated_at,
        owner_name=project.owner.name if project.owner else "Unknown",
        document_count=doc_count,
        task_count=task_count,
        risk_count=risk_count
    )

@router.put("/{project_id}", response_model=ProjectResponse)
def update_project(
    project_id: int,
    project_in: ProjectUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = check_project_access(
        project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value]
    )

    if project_in.name is not None:
        project.name = project_in.name.strip()
    if project_in.description is not None:
        project.description = project_in.description.strip()
    if project_in.status is not None:
        project.status = project_in.status

    db.commit()
    db.refresh(project)

    doc_count = db.query(Document).filter(Document.project_id == project.id).count()
    task_count = db.query(Task).filter(Task.project_id == project.id).count()
    risk_count = db.query(Risk).filter(Risk.project_id == project.id).count()

    return ProjectResponse(
        id=project.id,
        name=project.name,
        description=project.description,
        status=project.status,
        owner_id=project.owner_id,
        is_demo=project.is_demo,
        created_at=project.created_at,
        updated_at=project.updated_at,
        owner_name=project.owner.name if project.owner else "Unknown",
        document_count=doc_count,
        task_count=task_count,
        risk_count=risk_count
    )

@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = check_project_access(
        project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value]
    )

    # Clean up ChromaDB collection and project upload folder
    vector_store.delete_project_collection(project.id)
    upload_root = os.path.abspath(settings.UPLOAD_DIRECTORY)
    proj_upload_dir = os.path.abspath(os.path.join(upload_root, f"project_{project.id}"))
    if os.path.commonpath([upload_root, proj_upload_dir]) == upload_root and os.path.isdir(proj_upload_dir):
        shutil.rmtree(proj_upload_dir, ignore_errors=True)

    # Clean up audit logs and directional handover pointers before cascade project delete
    db.query(AuditLog).filter(AuditLog.project_id == project.id).delete()
    db.query(EmployeeHandover).filter(EmployeeHandover.project_id == project.id).delete()
    db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project.id).update(
        {"assigned_successor_id": None}
    )

    db.delete(project)
    db.commit()
    return None

@router.get("/{project_id}/audit-logs")
def get_project_audit_logs(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = check_project_access(
        project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value]
    )
    logs = db.query(AuditLog).filter(
        AuditLog.project_id == project.id
    ).order_by(AuditLog.created_at.desc()).all()

    return [{
        "id": log.id,
        "action": log.action,
        "details": log.details,
        "user_id": log.user_id,
        "user_name": log.user.name if log.user else "System",
        "created_at": log.created_at
    } for log in logs]

@router.get("/audit-logs/all")
def get_global_audit_logs(
    page: int = 1,
    page_size: int = 50,
    action: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role([UserRole.ADMIN.value]))
):
    """Retrieve global system audit logs with pagination (Admin only)."""
    query = db.query(AuditLog)
    if is_demo_account(current_user):
        demo_or_owned_ids = [
            p.id for p in db.query(Project).filter(
                (Project.owner_id == current_user.id) | (Project.is_demo == True)
            ).all()
        ]
        query = query.filter(
            (AuditLog.user_id == current_user.id) | (AuditLog.project_id.in_(demo_or_owned_ids))
        )
    if action:
        query = query.filter(AuditLog.action == action)
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    total = query.count()
    logs = query.order_by(AuditLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [{
            "id": log.id,
            "action": log.action,
            "details": log.details,
            "user_id": log.user_id,
            "user_name": log.user.name if log.user else "System",
            "project_id": log.project_id,
            "created_at": log.created_at
        } for log in logs]
    }

