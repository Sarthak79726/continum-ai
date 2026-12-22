import os
import shutil
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.database.session import get_db
from app.core.dependencies import get_current_user, check_project_access, require_role, is_demo_account
from app.models.all_models import (
    Project, ProjectMembership, Document, Task, Risk, User, UserRole, AuditLog,
    EmployeeProfile, EmployeeHandover, SourceConnection, APIEndpointRecord, Evidence, KnowledgeGraphNode
)
from app.schemas.all_schemas import ProjectCreate, ProjectUpdate, ProjectResponse
from app.services.project_deletion_service import delete_project_transactional, ProjectDeletionError
from app.services.vector_store.chroma_service import vector_store

router = APIRouter(prefix="/projects", tags=["Projects"])

VALID_PROJECT_STATUSES = {"active", "completed", "archived"}

@router.get("", response_model=List[ProjectResponse])
def list_projects(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if current_user.role == UserRole.ADMIN.value and not is_demo_account(current_user):
        projects = db.query(Project).options(selectinload(Project.owner)).order_by(Project.updated_at.desc()).all()
    else:
        member_proj_ids = [
            m[0] for m in db.query(ProjectMembership.project_id).filter(ProjectMembership.user_id == current_user.id).all()
        ]
        projects = (
            db.query(Project)
            .options(selectinload(Project.owner))
            .filter((Project.owner_id == current_user.id) | (Project.id.in_(member_proj_ids)))
            .order_by(Project.updated_at.desc())
            .all()
        )

    if not projects:
        return []

    pids = [p.id for p in projects]
    doc_counts = dict(db.query(Document.project_id, func.count(Document.id)).filter(Document.project_id.in_(pids)).group_by(Document.project_id).all())
    task_counts = dict(db.query(Task.project_id, func.count(Task.id)).filter(Task.project_id.in_(pids)).group_by(Task.project_id).all())
    risk_counts = dict(db.query(Risk.project_id, func.count(Risk.id)).filter(Risk.project_id.in_(pids)).group_by(Risk.project_id).all())
    src_counts = dict(db.query(SourceConnection.project_id, func.count(SourceConnection.id)).filter(SourceConnection.project_id.in_(pids)).group_by(SourceConnection.project_id).all())
    emp_counts = dict(db.query(EmployeeProfile.project_id, func.count(EmployeeProfile.id)).filter(EmployeeProfile.project_id.in_(pids)).group_by(EmployeeProfile.project_id).all())
    api_counts = dict(db.query(APIEndpointRecord.project_id, func.count(APIEndpointRecord.id)).filter(APIEndpointRecord.project_id.in_(pids)).group_by(APIEndpointRecord.project_id).all())

    return [
        ProjectResponse(
            id=p.id,
            name=p.name,
            description=p.description,
            status=p.status,
            owner_id=p.owner_id,
            is_demo=p.is_demo,
            archived_at=p.archived_at,
            created_at=p.created_at,
            updated_at=p.updated_at,
            owner_name=p.owner.name if p.owner else "Unknown",
            document_count=int(doc_counts.get(p.id, 0)),
            task_count=int(task_counts.get(p.id, 0)),
            risk_count=int(risk_counts.get(p.id, 0)),
            source_count=int(src_counts.get(p.id, 0)),
            employee_count=int(emp_counts.get(p.id, 0)),
            api_count=int(api_counts.get(p.id, 0)),
        )
        for p in projects
    ]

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
    if project_in.status and project_in.status not in VALID_PROJECT_STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid project status. Allowed: {sorted(VALID_PROJECT_STATUSES)}")

    parsed_repo = None
    if project_in.github_repo_url and project_in.github_repo_url.strip():
        from app.services.sources.github_service import parse_github_reference
        try:
            parsed_repo = parse_github_reference(None, None, project_in.github_repo_url.strip())
        except ValueError as ve:
            raise HTTPException(status_code=422, detail=str(ve))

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

    sync_job_id = None
    if parsed_repo:
        owner_name, repo_name = parsed_repo
        from app.core.security import encrypt_secret
        from app.services.job_runner import create_job, submit_background_job
        from app.services.sources.github_service import GitHubService

        raw_tok = (project_in.github_token or "").strip() or None
        branch = (project_in.github_branch or "main").strip() or "main"
        conn = SourceConnection(
            project_id=project.id,
            source_type="github",
            connection_name=f"{owner_name}/{repo_name}",
            repository_url=f"https://github.com/{owner_name}/{repo_name}",
            branch=branch,
            auth_token_preview=f"***{raw_tok[-4:]}" if raw_tok and len(raw_tok) >= 4 else None,
            encrypted_token=encrypt_secret(raw_tok) if raw_tok else None,
            sync_status="queued" if project_in.auto_sync else "connected",
            metadata_json={"owner": owner_name, "repo": repo_name, "branch": branch},
        )
        db.add(conn)
        db.commit()
        db.refresh(conn)

        if project_in.auto_sync:
            job = create_job(
                db,
                job_type="github_sync",
                user_id=current_user.id,
                project_id=project.id,
                target_id=conn.id,
                current_step=f"Queued GitHub analysis for {owner_name}/{repo_name}",
            )
            sync_job_id = job.id
            captured_proj_id = project.id
            captured_user_id = current_user.id

            def _sync_worker(job_db: Session, progress_cb):
                progress_cb(25, f"Fetching {owner_name}/{repo_name} from GitHub...")
                from app.api.sources import _resolve_github_service_for_connection
                c_row = job_db.query(SourceConnection).filter(SourceConnection.project_id == captured_proj_id, SourceConnection.connection_name == f"{owner_name}/{repo_name}").first()
                svc, auth_mode, inst_db_id = _resolve_github_service_for_connection(
                    job_db,
                    conn=c_row,
                    explicit_token=raw_tok,
                    owner=owner_name,
                    repo=repo_name,
                    acting_user_id=captured_user_id,
                )
                res = svc.sync_repository_to_db(
                    project_id=captured_proj_id,
                    owner=owner_name,
                    repo=repo_name,
                    db=job_db,
                    employee_mapping={},
                    branch=branch,
                    user_id=captured_user_id,
                    installation_db_id=inst_db_id,
                    auth_method=auth_mode,
                )
                progress_cb(95, "Synchronized repository and rebuilt Knowledge Graph")
                return res

            submit_background_job(job_id=job.id, worker_fn=_sync_worker)

    return ProjectResponse(
        id=project.id,
        name=project.name,
        description=project.description,
        status=project.status,
        owner_id=project.owner_id,
        is_demo=project.is_demo,
        archived_at=project.archived_at,
        created_at=project.created_at,
        updated_at=project.updated_at,
        owner_name=current_user.name,
        document_count=0,
        task_count=0,
        risk_count=0,
        source_count=1 if parsed_repo else 0,
        employee_count=0,
        api_count=0,
        sync_job_id=sync_job_id,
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
        clean_st = project_in.status.strip().lower()
        if clean_st not in VALID_PROJECT_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid project status. Allowed: {sorted(VALID_PROJECT_STATUSES)}")
        project.status = clean_st
        project.archived_at = datetime.now(timezone.utc) if clean_st == "archived" else None

    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=project.id,
            action="PROJECT_UPDATED",
            details=f"Updated project '{project.name}' (status={project.status}).",
        )
    )
    db.commit()
    db.refresh(project)

    doc_count = db.query(func.count(Document.id)).filter(Document.project_id == project.id).scalar() or 0
    task_count = db.query(func.count(Task.id)).filter(Task.project_id == project.id).scalar() or 0
    risk_count = db.query(func.count(Risk.id)).filter(Risk.project_id == project.id).scalar() or 0

    return ProjectResponse(
        id=project.id,
        name=project.name,
        description=project.description,
        status=project.status,
        owner_id=project.owner_id,
        is_demo=project.is_demo,
        archived_at=project.archived_at,
        created_at=project.created_at,
        updated_at=project.updated_at,
        owner_name=project.owner.name if project.owner else "Unknown",
        document_count=int(doc_count),
        task_count=int(task_count),
        risk_count=int(risk_count),
    )


@router.post("/{project_id}/archive", response_model=ProjectResponse)
def archive_project(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return update_project(project_id, ProjectUpdate(status="archived"), db=db, current_user=current_user)


@router.post("/{project_id}/unarchive", response_model=ProjectResponse)
def unarchive_project(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return update_project(project_id, ProjectUpdate(status="active"), db=db, current_user=current_user)


@router.get("/{project_id}/overview")
def get_project_overview_bundle(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """Consolidated architecture, stack, deployment, repositories, and coverage snapshot for a project."""
    project = check_project_access(project_id, current_user, db)
    sources = db.query(SourceConnection).filter(SourceConnection.project_id == project.id).all()
    comp_nodes = (
        db.query(KnowledgeGraphNode)
        .filter(KnowledgeGraphNode.project_id == project.id, KnowledgeGraphNode.node_type.in_(["component", "service", "deployment"]))
        .all()
    )
    overview_counts = db.execute(
        select(
            select(func.count(EmployeeProfile.id)).where(EmployeeProfile.project_id == project.id).scalar_subquery().label("employees"),
            select(func.count(APIEndpointRecord.id)).where(APIEndpointRecord.project_id == project.id).scalar_subquery().label("apis"),
            select(func.count(Risk.id)).where(Risk.project_id == project.id).scalar_subquery().label("risks"),
            select(func.count(EmployeeHandover.id)).where(EmployeeHandover.project_id == project.id).scalar_subquery().label("handovers"),
            select(func.count(Evidence.id)).where(Evidence.project_id == project.id).scalar_subquery().label("ev_total"),
            select(func.count(Evidence.id)).where(Evidence.project_id == project.id, Evidence.verification_status == "VERIFIED").scalar_subquery().label("ev_verified"),
        )
    ).one()
    employees_cnt = int(overview_counts.employees or 0)
    apis_cnt = int(overview_counts.apis or 0)
    risks_cnt = int(overview_counts.risks or 0)
    handovers_cnt = int(overview_counts.handovers or 0)
    ev_total = int(overview_counts.ev_total or 0)
    ev_verified = int(overview_counts.ev_verified or 0)

    languages: List[str] = []
    dependencies: List[str] = []
    deployments: List[Dict[str, Any]] = []
    components: List[str] = []
    for src in sources:
        inv = (src.metadata_json or {}).get("code_inventory") or {}
        for l in inv.get("analyzed_languages") or []:
            if l not in languages:
                languages.append(l)
        for d in inv.get("dependencies") or []:
            if d not in dependencies:
                dependencies.append(d)
        for dep_cfg in inv.get("deployments") or []:
            deployments.append(dep_cfg)
        for c in inv.get("components") or []:
            if isinstance(c, dict) and c.get("name") and c["name"] not in components:
                components.append(c["name"])

    for cn in comp_nodes:
        if cn.node_type != "deployment" and cn.display_name not in components:
            components.append(cn.display_name)

    return {
        "project_id": project.id,
        "name": project.name,
        "description": project.description,
        "status": project.status,
        "languages": languages,
        "dependencies": dependencies[:30],
        "components": components,
        "deployments": deployments,
        "connected_repos": [
            {
                "id": s.id,
                "name": s.connection_name,
                "branch": s.branch,
                "sync_status": s.sync_status,
                "url": s.repository_url,
                "last_synced_at": s.last_synced_at.isoformat() if s.last_synced_at else None,
            }
            for s in sources
        ],
        "contributors_count": employees_cnt,
        "apis_count": apis_cnt,
        "risks_count": risks_cnt,
        "handovers_count": handovers_cnt,
        "evidence_total": ev_total,
        "evidence_verified": ev_verified,
        "evidence_coverage_pct": round((ev_verified / ev_total) * 100, 1) if ev_total > 0 else 0.0,
    }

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

    try:
        delete_project_transactional(db, project, actor_user=current_user)
    except ProjectDeletionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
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
            p.id for p in db.query(Project).filter(Project.owner_id == current_user.id).all()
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

