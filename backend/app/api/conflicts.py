import re
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel

from app.database.session import get_db
from app.core.dependencies import get_current_user, check_project_access
from app.models.all_models import (
    AuditLog, User, UserRole, ConflictItem, SourceConnection, Document, DocumentChunk,
    Task, PullRequestRecord, APIEndpointRecord, ProjectMembership, Project
)
from app.schemas.all_schemas import ConflictItemResponse

router = APIRouter(prefix="/conflicts", tags=["Conflict & Uncertainty Intelligence"])

class ConflictResolveRequest(BaseModel):
    resolution_notes: str


class ConflictAssignRequest(BaseModel):
    assigned_to_user_id: Optional[int] = None


class ConflictDismissRequest(BaseModel):
    reason: str


class ConflictUpdateRequest(BaseModel):
    title: Optional[str] = None
    statement_a: Optional[str] = None
    statement_b: Optional[str] = None
    resolution_notes: Optional[str] = None
    resolution_status: Optional[str] = None

@router.get("/project/{project_id}", response_model=List[ConflictItemResponse])
def list_project_conflicts(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Retrieve all detected conflicting claims across project artifacts and code repositories."""
    check_project_access(project_id, current_user, db)
    conflicts = db.query(ConflictItem).filter(ConflictItem.project_id == project_id).all()
    return conflicts

@router.post("/project/{project_id}/scan", response_model=List[ConflictItemResponse])
def scan_project_conflicts(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Cross-reference documented claims, tasks, open PRs, and AST source inventories
    to flag genuine cross-source contradictions without fabricating conflicts.
    """
    check_project_access(
        project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value, UserRole.TEAM_MEMBER.value],
    )
    existing_titles = {
        c.title.lower() for c in db.query(ConflictItem).filter(ConflictItem.project_id == project_id).all()
    }

    # 1. Completed tasks vs unmerged PRs mentioning similar keywords
    tasks = db.query(Task).filter(Task.project_id == project_id).all()
    open_prs = db.query(PullRequestRecord).filter(
        PullRequestRecord.project_id == project_id,
        PullRequestRecord.is_merged == False,
    ).all()
    for t in tasks:
        if t.status != "completed":
            continue
        t_words = {w for w in re.findall(r"[a-z0-9]{4,}", (t.title or "").lower())}
        for pr in open_prs:
            pr_words = {w for w in re.findall(r"[a-z0-9]{4,}", (pr.title or "").lower())}
            if len(t_words & pr_words) >= 2:
                title = f"Completed task overlaps unmerged PR #{pr.pr_number}: {t.title[:120]}"
                if title.lower() not in existing_titles:
                    existing_titles.add(title.lower())
                    db.add(ConflictItem(
                        project_id=project_id,
                        title=title[:255],
                        statement_a=f"Task '{t.title}' is marked completed.",
                        source_a=t.source_reference or "Continuity Blueprint",
                        statement_b=f"Pull Request #{pr.pr_number} ('{pr.title}') remains unmerged.",
                        source_b=pr.source_url or f"PR #{pr.pr_number}",
                        conflict_type="unmerged_pr_vs_done",
                        resolution_status="open",
                    ))

    # 2. Code AST env vars absent from .env.example docs
    sources = db.query(SourceConnection).filter(SourceConnection.project_id == project_id).all()
    actual_paths = {a.endpoint_path for a in db.query(APIEndpointRecord).filter(APIEndpointRecord.project_id == project_id).all()}
    for src in sources:
        inv = (src.metadata_json or {}).get("code_inventory") or {}
        for ep in inv.get("endpoints") or []:
            if ep.get("endpoint_path"):
                actual_paths.add(ep["endpoint_path"])
        env_vars = inv.get("env_vars") or []
        env_ex = set(inv.get("env_example_keys") or [])
        missing_env = [k for k in env_vars if k not in env_ex]
        if missing_env and env_ex:
            title = f"Config vs docs mismatch: {len(missing_env)} code env key(s) missing from .env.example"
            if title.lower() not in existing_titles:
                existing_titles.add(title.lower())
                db.add(ConflictItem(
                    project_id=project_id,
                    title=title[:255],
                    statement_a=f"Source code references {', '.join(missing_env[:5])}.",
                    source_a=f"AST scan ({src.connection_name})",
                    statement_b=".env.example does not list these required configuration keys.",
                    source_b=".env.example",
                    conflict_type="code_doc_conflict",
                    resolution_status="open",
                ))

    # 3. Documented /api/... routes not observed in AST routes (across md/txt/pdf/docx docs)
    if actual_paths:
        chunks = db.query(DocumentChunk).filter(DocumentChunk.project_id == project_id).all()
        doc_map = {d.id: d.filename for d in db.query(Document).filter(Document.project_id == project_id).all()}
        for ch in chunks:
            fname = doc_map.get(ch.document_id, "")
            if not fname.lower().endswith((".md", ".txt", ".pdf", ".docx")):
                continue
            for doc_route in re.findall(r"(?:GET|POST|PUT|DELETE|PATCH)\s+(/api/[A-Za-z0-9_/{}-]+)", ch.extracted_text or ""):
                norm_doc = re.sub(r"\{[^}]+\}", "{}", doc_route)
                if not any(re.sub(r"\{[^}]+\}", "{}", p) == norm_doc for p in actual_paths):
                    title = f"Documented endpoint `{doc_route[:100]}` not detected in AST source scan"
                    if title.lower() not in existing_titles:
                        existing_titles.add(title.lower())
                        db.add(ConflictItem(
                            project_id=project_id,
                            title=title[:255],
                            statement_a=f"Documentation mentions route `{doc_route}`.",
                            source_a=fname or "Documentation",
                            statement_b="Route was not observed in inspected Python/JS API handlers.",
                            source_b="AST API Discovery",
                            conflict_type="code_doc_conflict",
                            resolution_status="open",
                        ))

    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=project_id,
            action="CONFLICT_SCAN_EXECUTED",
            details=f"Executed cross-artifact conflict scan across project {project_id}.",
        )
    )
    db.commit()
    return db.query(ConflictItem).filter(ConflictItem.project_id == project_id).all()

@router.post("/{conflict_id}/resolve", response_model=ConflictItemResponse)
def resolve_conflict(
    conflict_id: int,
    req: ConflictResolveRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Allow an authorized reviewer to resolve an artifact conflict with recorded justification."""
    conflict = db.query(ConflictItem).filter(ConflictItem.id == conflict_id).first()
    if not conflict:
        raise HTTPException(status_code=404, detail="Conflict record not found")

    check_project_access(
        conflict.project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value]
    )
    if not req.resolution_notes or not req.resolution_notes.strip():
        raise HTTPException(status_code=400, detail="Resolution justification notes cannot be empty.")

    conflict.resolution_status = "resolved"
    conflict.resolved_by = current_user.name
    conflict.resolution_notes = req.resolution_notes.strip()
    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=conflict.project_id,
            action="CONFLICT_RESOLVED",
            details=f"Resolved conflict '{conflict.title[:120]}' with notes.",
        )
    )
    db.commit()
    db.refresh(conflict)
    return conflict

@router.post("/{conflict_id}/reopen", response_model=ConflictItemResponse)
def reopen_conflict(
    conflict_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Reopen a previously resolved conflict for re-verification."""
    conflict = db.query(ConflictItem).filter(ConflictItem.id == conflict_id).first()
    if not conflict:
        raise HTTPException(status_code=404, detail="Conflict record not found")
    check_project_access(
        conflict.project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value],
    )
    conflict.resolution_status = "open"
    conflict.resolved_by = None
    conflict.resolution_notes = None
    conflict.dismissal_reason = None
    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=conflict.project_id,
            action="CONFLICT_REOPENED",
            details=f"Reopened conflict '{conflict.title[:120]}'.",
        )
    )
    db.commit()
    db.refresh(conflict)
    return conflict


@router.post("/{conflict_id}/assign", response_model=ConflictItemResponse)
def assign_conflict_reviewer(
    conflict_id: int,
    req: ConflictAssignRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conflict = db.query(ConflictItem).filter(ConflictItem.id == conflict_id).first()
    if not conflict:
        raise HTTPException(status_code=404, detail="Conflict record not found")
    project = check_project_access(
        conflict.project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value, UserRole.TEAM_MEMBER.value],
    )
    if req.assigned_to_user_id is None:
        conflict.assigned_to_user_id = None
        conflict.assigned_to_name = None
        if conflict.resolution_status == "investigating":
            conflict.resolution_status = "open"
    else:
        assignee = db.query(User).filter(User.id == req.assigned_to_user_id).first()
        if not assignee:
            raise HTTPException(status_code=404, detail="Assigned user not found")
        if assignee.id != project.owner_id:
            mem = db.query(ProjectMembership).filter(
                ProjectMembership.project_id == project.id,
                ProjectMembership.user_id == assignee.id,
            ).first()
            if not mem and assignee.role != UserRole.ADMIN.value:
                raise HTTPException(status_code=400, detail="Assigned user is not a member of this project.")
        conflict.assigned_to_user_id = assignee.id
        conflict.assigned_to_name = assignee.name
        if conflict.resolution_status == "open":
            conflict.resolution_status = "investigating"

    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=conflict.project_id,
            action="CONFLICT_ASSIGNED",
            details=f"Assigned conflict '{conflict.title[:100]}' to {conflict.assigned_to_name or 'Unassigned'}.",
        )
    )
    db.commit()
    db.refresh(conflict)
    return conflict


@router.post("/{conflict_id}/dismiss", response_model=ConflictItemResponse)
def dismiss_conflict(
    conflict_id: int,
    req: ConflictDismissRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conflict = db.query(ConflictItem).filter(ConflictItem.id == conflict_id).first()
    if not conflict:
        raise HTTPException(status_code=404, detail="Conflict record not found")
    check_project_access(
        conflict.project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value],
    )
    reason = (req.reason or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="Dismissal justification reason cannot be empty.")
    conflict.resolution_status = "dismissed"
    conflict.resolved_by = current_user.name
    conflict.dismissal_reason = reason
    conflict.resolution_notes = f"Dismissed: {reason}"
    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=conflict.project_id,
            action="CONFLICT_DISMISSED",
            details=f"Dismissed conflict '{conflict.title[:100]}': {reason[:160]}",
        )
    )
    db.commit()
    db.refresh(conflict)
    return conflict


@router.put("/{conflict_id}", response_model=ConflictItemResponse)
def update_conflict_record(
    conflict_id: int,
    req: ConflictUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conflict = db.query(ConflictItem).filter(ConflictItem.id == conflict_id).first()
    if not conflict:
        raise HTTPException(status_code=404, detail="Conflict record not found")
    check_project_access(
        conflict.project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value],
    )
    if req.title is not None and req.title.strip():
        conflict.title = req.title.strip()[:255]
    if req.statement_a is not None and req.statement_a.strip():
        conflict.statement_a = req.statement_a.strip()
    if req.statement_b is not None and req.statement_b.strip():
        conflict.statement_b = req.statement_b.strip()
    if req.resolution_notes is not None:
        conflict.resolution_notes = req.resolution_notes.strip() or None
    if req.resolution_status in ("open", "investigating", "resolved", "dismissed"):
        conflict.resolution_status = req.resolution_status
    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=conflict.project_id,
            action="CONFLICT_UPDATED",
            details=f"Updated conflict record '{conflict.title[:100]}'.",
        )
    )
    db.commit()
    db.refresh(conflict)
    return conflict

