import hashlib
import hmac
import json
import os
from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Depends, HTTPException, Body, Request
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
    source_id: Optional[int] = None


class SourceBranchUpdateRequest(BaseModel):
    branch: str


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
    if req and req.source_id is not None:
        conn = (
            db.query(SourceConnection)
            .filter(
                SourceConnection.id == req.source_id,
                SourceConnection.project_id == project_id,
                SourceConnection.source_type == "github",
            )
            .first()
        )
        if not conn:
            raise HTTPException(status_code=404, detail="Specified GitHub source connection not found in this project.")
    else:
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
                f"Synchronized {owner}/{repo} ({result.get('branch', 'main')}): "
                f"{result.get('synced_commits', 0)} commits, {result.get('contributors_discovered', 0)} contributors."
            ),
        )
    )
    db.commit()
    return result


@router.post("/{source_id}/sync")
def sync_specific_source(
    source_id: int,
    req: Optional[GitHubSyncRequest] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Synchronize a specific GitHub SourceConnection by its ID (multi-repo safe)."""
    conn = db.query(SourceConnection).filter(SourceConnection.id == source_id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Source connection not found.")
    sync_req = GitHubSyncRequest(
        branch=req.branch if req else None,
        token=req.token if req else None,
        source_id=source_id,
    )
    return sync_github_source(conn.project_id, req=sync_req, db=db, current_user=current_user)


@router.put("/{source_id}/branch")
def update_source_branch(
    source_id: int,
    req: SourceBranchUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update the target branch for a connected source repository."""
    conn = db.query(SourceConnection).filter(SourceConnection.id == source_id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Source connection not found.")
    check_project_access(
        conn.project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value],
    )
    new_branch = req.branch.strip()
    if not new_branch:
        raise HTTPException(status_code=400, detail="Branch name cannot be empty.")
    conn.branch = new_branch[:100]
    meta = dict(conn.metadata_json or {})
    meta["branch"] = new_branch
    conn.metadata_json = meta
    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=conn.project_id,
            action="SOURCE_BRANCH_UPDATED",
            details=f"Updated branch for '{conn.connection_name}' to '{new_branch}'.",
        )
    )
    db.commit()
    return {"status": "success", "source_id": conn.id, "branch": conn.branch}


@router.get("/{source_id}/status")
def get_source_sync_status(
    source_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return truthful current synchronization stage, coverage metrics, and last error."""
    conn = db.query(SourceConnection).filter(SourceConnection.id == source_id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Source connection not found.")
    check_project_access(conn.project_id, current_user, db)
    meta = conn.metadata_json or {}
    return {
        "id": conn.id,
        "project_id": conn.project_id,
        "source_type": conn.source_type,
        "connection_name": conn.connection_name,
        "branch": conn.branch,
        "sync_status": conn.sync_status,
        "last_synced_at": conn.last_synced_at,
        "commits_discovered": meta.get("commits_discovered", meta.get("commits_synced", 0)),
        "commits_synced": meta.get("commits_synced", 0),
        "prs_discovered": meta.get("prs_discovered", meta.get("prs_synced", 0)),
        "prs_synced": meta.get("prs_synced", 0),
        "issues_discovered": meta.get("issues_discovered", meta.get("issues_synced", 0)),
        "issues_synced": meta.get("issues_synced", 0),
        "files_discovered": meta.get("files_discovered", meta.get("tree_file_count", 0)),
        "files_analyzed": meta.get("code_files_analyzed", 0),
        "rate_limit_remaining": meta.get("rate_limit_remaining"),
        "rate_limit_reset": meta.get("rate_limit_reset"),
        "warning": meta.get("sync_warning"),
        "last_error": meta.get("last_error"),
    }


@router.delete("/{source_id}")
def disconnect_source(
    source_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Disconnect a source integration cleanly from a project."""
    conn = db.query(SourceConnection).filter(SourceConnection.id == source_id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Source connection not found.")
    check_project_access(
        conn.project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value],
    )
    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=conn.project_id,
            action="SOURCE_DISCONNECTED",
            details=f"Disconnected source '{conn.connection_name}' ({conn.source_type}).",
        )
    )
    db.delete(conn)
    db.commit()
    return {"status": "success", "message": f"Disconnected {conn.connection_name}."}


@router.get("/project/{project_id}/inventory")
def get_project_code_inventory(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Returns deterministic static/AST repository inventory (APIs, DB schemas, env var names, TODOs, coverage)."""
    check_project_access(project_id, current_user, db)
    sources = db.query(SourceConnection).filter(SourceConnection.project_id == project_id).all()

    endpoints: List[Dict[str, Any]] = []
    schemas: List[Dict[str, Any]] = []
    env_vars: List[str] = []
    todos: List[Dict[str, Any]] = []
    dependencies: List[str] = []
    architecture_layers: List[str] = []
    languages: List[str] = []

    for src in sources:
        meta = src.metadata_json or {}
        inv = meta.get("code_inventory") or {}
        endpoints.extend(inv.get("endpoints") or [])
        schemas.extend(inv.get("schemas") or [])
        todos.extend(inv.get("todos") or [])
        for ev in inv.get("env_vars") or []:
            if ev not in env_vars:
                env_vars.append(ev)
        for dep in inv.get("dependencies") or []:
            if dep not in dependencies:
                dependencies.append(dep)
        for layer in inv.get("architecture_layers") or []:
            if layer not in architecture_layers:
                architecture_layers.append(layer)
        for lang in inv.get("analyzed_languages") or []:
            if lang not in languages:
                languages.append(lang)

    return {
        "project_id": project_id,
        "endpoints": endpoints,
        "schemas": schemas,
        "env_vars": env_vars,
        "todos": todos,
        "dependencies": dependencies,
        "architecture_layers": architecture_layers,
        "analyzed_languages": languages,
        "has_database_schema": len(schemas) > 0,
        "database_notice": None if schemas else "No supported database schema detected in the inspected files.",
    }


@router.post("/webhooks/github")
async def github_webhook_receiver(request: Request, db: Session = Depends(get_db)):
    """
    HMAC-SHA256 signature-verified GitHub webhook receiver for push / pull_request / issues events.
    Marks matching connected repository metadata as stale/update_available so reviewers see
    truthful freshness without silently mutating approved handover dossiers.
    """
    webhook_secret = (os.environ.get("GITHUB_WEBHOOK_SECRET") or "").strip()
    if not webhook_secret:
        raise HTTPException(
            status_code=503,
            detail="GitHub webhook receiver is not configured (GITHUB_WEBHOOK_SECRET is unset).",
        )

    raw_body = await request.body()
    sig_header = request.headers.get("X-Hub-Signature-256", "")
    expected_sig = "sha256=" + hmac.new(
        webhook_secret.encode("utf-8"), raw_body, hashlib.sha256
    ).hexdigest()
    if not sig_header or not hmac.compare_digest(sig_header, expected_sig):
        raise HTTPException(status_code=401, detail="Invalid GitHub webhook signature.")

    try:
        payload = json.loads(raw_body.decode("utf-8") or "{}")
    except Exception:
        raise HTTPException(status_code=400, detail="Malformed webhook JSON payload.")

    repo_info = payload.get("repository") or {}
    full_name = (repo_info.get("full_name") or "").strip()
    event_name = request.headers.get("X-GitHub-Event", "ping")

    matched_connections = []
    if full_name:
        matched_connections = (
            db.query(SourceConnection)
            .filter(
                SourceConnection.source_type == "github",
                SourceConnection.connection_name == full_name,
            )
            .all()
        )
        for conn in matched_connections:
            meta = dict(conn.metadata_json or {})
            meta["webhook_event_pending"] = event_name
            meta["last_webhook_delivery"] = request.headers.get("X-GitHub-Delivery")
            conn.metadata_json = meta
            db.add(
                AuditLog(
                    project_id=conn.project_id,
                    action="GITHUB_WEBHOOK_RECEIVED",
                    details=f"Verified webhook '{event_name}' received for {full_name}. Re-sync recommended.",
                )
            )
        db.commit()

    return {
        "status": "accepted",
        "event": event_name,
        "repository": full_name or None,
        "matched_connections": len(matched_connections),
    }
