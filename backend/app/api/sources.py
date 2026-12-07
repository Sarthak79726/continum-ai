from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Depends, HTTPException, Body
from sqlalchemy.orm import Session
from pydantic import BaseModel

from app.database.session import get_db
from app.core.dependencies import get_current_user, check_project_access
from app.models.all_models import User, UserRole, SourceConnection, EmployeeProfile, AuditLog
from app.schemas.all_schemas import SourceConnectionResponse
from app.services.sources.github_service import (
    GitHubService,
    GitHubSyncError,
    github_service,
    parse_github_reference,
)

router = APIRouter(prefix="/sources", tags=["Source Integrations"])


class GitHubConnectRequest(BaseModel):
    owner: Optional[str] = None
    repo: Optional[str] = None
    repo_url: Optional[str] = None
    branch: Optional[str] = None
    token: Optional[str] = None


class GitHubSyncRequest(BaseModel):
    branch: Optional[str] = None
    token: Optional[str] = None


@router.get("/project/{project_id}", response_model=List[SourceConnectionResponse])
def list_project_sources(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all connected sources for a project (GitHub, Docs, Jira, Slack)."""
    check_project_access(project_id, current_user, db)
    sources = db.query(SourceConnection).filter(SourceConnection.project_id == project_id).all()
    return sources


@router.post("/project/{project_id}/github/connect")
def connect_github_repository(
    project_id: int,
    req: GitHubConnectRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Connect a real GitHub repository and synchronize contributors, commits, PRs, issues, and docs."""
    project = check_project_access(
        project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value],
    )

    try:
        owner, repo = parse_github_reference(req.owner, req.repo, req.repo_url)
    except ValueError as val_err:
        raise HTTPException(status_code=422, detail=str(val_err))

    employees = db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project_id).all()
    mapping = {e.name: e.id for e in employees if e.name}

    service = GitHubService(token=req.token) if req.token else github_service
    allow_demo = bool(project.is_demo and owner == "continuum-campus" and repo == "smart-campus-core")

    try:
        result = service.sync_repository_to_db(
            project_id=project_id,
            owner=owner,
            repo=repo,
            db=db,
            employee_mapping=mapping,
            branch=req.branch,
            user_id=current_user.id,
            allow_synthetic_demo=allow_demo,
        )
    except GitHubSyncError as sync_err:
        db.add(
            AuditLog(
                user_id=current_user.id,
                project_id=project_id,
                action="GITHUB_SYNC_FAILED",
                details=f"GitHub sync failed for {owner}/{repo}: {sync_err.detail[:300]}",
            )
        )
        db.commit()
        raise HTTPException(status_code=sync_err.status_code, detail=sync_err.detail)

    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=project_id,
            action="GITHUB_SYNC_COMPLETED",
            details=(
                f"Connected {owner}/{repo} ({result.get('branch', 'main')}): "
                f"{result.get('synced_commits', 0)} commits, {result.get('contributors_discovered', 0)} contributors."
            ),
        )
    )
    db.commit()
    return result


@router.post("/project/{project_id}/github/sync")
def sync_github_source(
    project_id: int,
    req: Optional[GitHubSyncRequest] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Trigger incremental sync for an already-connected GitHub repository."""
    project = check_project_access(
        project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value],
    )
    conn = (
        db.query(SourceConnection)
        .filter(SourceConnection.project_id == project_id, SourceConnection.source_type == "github")
        .first()
    )

    if not conn or not conn.metadata_json:
        if project.is_demo:
            owner = "continuum-campus"
            repo = "smart-campus-core"
            branch = "main"
        else:
            raise HTTPException(
                status_code=400,
                detail="No GitHub repository is connected to this project yet.",
            )
    else:
        owner = conn.metadata_json.get("owner")
        repo = conn.metadata_json.get("repo")
        branch = (req.branch if req and req.branch else None) or conn.branch or conn.metadata_json.get("branch")
        if not owner or not repo:
            raise HTTPException(
                status_code=400,
                detail="Connected source is missing GitHub owner/repository metadata.",
            )

    employees = db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project_id).all()
    mapping = {e.name: e.id for e in employees if e.name}

    token = req.token if req and req.token else None
    service = GitHubService(token=token) if token else github_service
    allow_demo = bool(project.is_demo and owner == "continuum-campus" and repo == "smart-campus-core")

    try:
        result = service.sync_repository_to_db(
            project_id=project_id,
            owner=owner,
            repo=repo,
            db=db,
            employee_mapping=mapping,
            branch=branch,
            user_id=current_user.id,
            allow_synthetic_demo=allow_demo,
        )
    except GitHubSyncError as sync_err:
        raise HTTPException(status_code=sync_err.status_code, detail=sync_err.detail)

    return result
