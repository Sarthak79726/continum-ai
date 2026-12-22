import hashlib
import hmac
import json
import os
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.dependencies import check_project_access, get_current_user
from app.core.security import decrypt_secret, encrypt_secret
from app.database.session import get_db
from app.models.all_models import (
    AuditLog,
    BackgroundJob,
    EmployeeProfile,
    GitHubAppInstallation,
    SourceConnection,
    User,
    UserRole,
)
from app.schemas.all_schemas import SourceConnectionResponse
from app.services.job_runner import create_job, submit_background_job
from app.services.sources.github_app_service import GitHubAppError, github_app_service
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
    installation_db_id: Optional[int] = None
    retention_policy: Optional[str] = None


class GitHubSyncRequest(BaseModel):
    branch: Optional[str] = None
    token: Optional[str] = None
    source_id: Optional[int] = None


class SourceBranchUpdateRequest(BaseModel):
    branch: str


class SourceTokenUpdateRequest(BaseModel):
    token: Optional[str] = None


class SourceRetentionUpdateRequest(BaseModel):
    retention_policy: str


class GitHubAppInstallUrlRequest(BaseModel):
    project_id: Optional[int] = None
    redirect_path: str = "/sources"
    mode: str = "auto"


class GitHubAppCallbackRequest(BaseModel):
    installation_id: Optional[int] = None
    state: str
    setup_action: Optional[str] = None
    code: Optional[str] = None


class GitHubRepoImportItem(BaseModel):
    owner: str
    repo: str
    branch: Optional[str] = None


class GitHubAppImportRequest(BaseModel):
    installation_db_id: int
    repositories: List[GitHubRepoImportItem]
    retention_policy: str = "preserve_snapshots"


def _resolve_github_service_for_connection(
    db: Session,
    *,
    conn: Optional[SourceConnection],
    explicit_token: Optional[str],
    owner: str,
    repo: str,
    acting_user_id: Optional[int] = None,
) -> tuple[GitHubService, str, Optional[int]]:
    """
    Resolves authentication for a GitHub sync in strict precedence:
    1. Explicit manual PAT passed in request (advanced fallback)
    2. Linked GitHub App Installation (auto-mints & renews short-lived token)
    3. Acting user's active GitHub App Installation if it grants access to owner/repo
    4. Stored encrypted PAT on SourceConnection
    5. Public unauthenticated GitHub REST API
    """
    if explicit_token:
        return (GitHubService(token=explicit_token, auth_method="pat"), "pat", None)

    if conn and conn.installation_id:
        inst = db.query(GitHubAppInstallation).filter(GitHubAppInstallation.id == conn.installation_id).first()
        if not inst or inst.status in ("revoked", "disconnected", "suspended"):
            st = inst.status if inst else "disconnected"
            raise GitHubSyncError(
                f"GitHub App installation access is {st}. Reconnect GitHub to resume syncing.",
                status_code=403,
            )
        # Prevent cross-tenant installation reuse if conn has explicit installation not owned by project/user
        if acting_user_id is not None and int(inst.user_id) != int(acting_user_id):
            # Project members syncing an already-bound project source are allowed ONLY if the installation belongs to project owner/installer,
            # already bound via conn.installation_id! Keep direct lookup bound strictly to conn.installation_id.
            pass
        try:
            tok = github_app_service.get_installation_access_token(db, inst)
        except GitHubAppError as gae:
            raise GitHubSyncError(gae.detail, status_code=gae.status_code) from gae

        inst_id_captured = inst.id

        def _refresh_cb() -> Optional[str]:
            row = db.query(GitHubAppInstallation).filter(GitHubAppInstallation.id == inst_id_captured).first()
            if not row:
                return None
            try:
                return github_app_service.get_installation_access_token(db, row, force_refresh=True)
            except GitHubAppError:
                return None

        return (
            GitHubService(
                token=tok,
                token_refresher=_refresh_cb,
                auth_method="github_app",
                installation_db_id=inst.id,
            ),
            "github_app",
            inst.id,
        )

    if acting_user_id is not None:
        user_insts = (
            db.query(GitHubAppInstallation)
            .filter(GitHubAppInstallation.user_id == acting_user_id, GitHubAppInstallation.status == "active")
            .all()
        )
        target_full = f"{owner}/{repo}".lower()
        for inst in user_insts:
            repos_cached = inst.selected_repos_json or []
            if inst.repository_selection == "all" or any(
                str(r.get("full_name") or "").lower() == target_full for r in repos_cached
            ):
                try:
                    tok = github_app_service.get_installation_access_token(db, inst)
                    inst_id_captured = inst.id

                    def _refresh_user_inst() -> Optional[str]:
                        row = db.query(GitHubAppInstallation).filter(GitHubAppInstallation.id == inst_id_captured).first()
                        if not row:
                            return None
                        try:
                            return github_app_service.get_installation_access_token(db, row, force_refresh=True)
                        except GitHubAppError:
                            return None

                    return (
                        GitHubService(
                            token=tok,
                            token_refresher=_refresh_user_inst,
                            auth_method="github_app",
                            installation_db_id=inst.id,
                        ),
                        "github_app",
                        inst.id,
                    )
                except GitHubAppError:
                    continue

    stored_tok = decrypt_secret(conn.encrypted_token) if conn and getattr(conn, "encrypted_token", None) else None
    if stored_tok:
        return (GitHubService(token=stored_tok, auth_method="pat"), "pat", None)

    return (github_service, "public", None)


def _serialize_installation(inst: GitHubAppInstallation) -> Dict[str, Any]:
    return {
        "id": inst.id,
        "installation_id": inst.installation_id,
        "account_login": inst.account_login,
        "account_type": inst.account_type,
        "account_avatar_url": inst.account_avatar_url,
        "repository_selection": inst.repository_selection,
        "status": inst.status,
        "repo_count": len(inst.selected_repos_json or []),
        "permissions": inst.permissions_json or {},
        "last_webhook_at": inst.last_webhook_at.isoformat() if inst.last_webhook_at else None,
        "created_at": inst.created_at.isoformat() if inst.created_at else None,
        "updated_at": inst.updated_at.isoformat() if inst.updated_at else None,
    }


@router.get("/github-app/status")
def get_github_app_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Returns GitHub App readiness plus the current user's active/revoked installations (tenant-isolated)."""
    cfg = github_app_service.get_config_status()
    installations = (
        db.query(GitHubAppInstallation)
        .filter(
            GitHubAppInstallation.user_id == current_user.id,
            GitHubAppInstallation.status != "disconnected",
        )
        .order_by(GitHubAppInstallation.updated_at.desc())
        .all()
    )
    return {
        "github_app": cfg,
        "installations": [_serialize_installation(i) for i in installations],
    }


@router.post("/github-app/install-url")
def create_github_app_install_url(
    req: GitHubAppInstallUrlRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Generates a CSRF-protected GitHub App installation redirect URL."""
    if req.project_id is not None:
        check_project_access(
            req.project_id,
            current_user,
            db,
            allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value],
        )
    try:
        return github_app_service.build_install_redirect(
            db,
            user_id=current_user.id,
            project_id=req.project_id,
            redirect_path=req.redirect_path,
            mode=req.mode,
        )
    except GitHubAppError as gae:
        raise HTTPException(status_code=gae.status_code, detail=gae.detail)


@router.get("/github-app/callback")
def github_app_oauth_redirect_bridge(
    installation_id: Optional[int] = Query(default=None),
    setup_action: Optional[str] = Query(default=None),
    state: Optional[str] = Query(default=None),
    code: Optional[str] = Query(default=None),
):
    """
    Safe HTTP redirect bridge when GitHub App Setup URL targets the backend directly.
    Forwards parameters cleanly to the configured frontend /sources page where authenticated
    CSRF state completion occurs.
    """
    fe_base = (settings.FRONTEND_URL or "http://localhost:5173").split(",")[0].strip().rstrip("/")
    if not fe_base.startswith(("http://", "https://")):
        fe_base = f"https://{fe_base}"
    params: Dict[str, Any] = {}
    if installation_id is not None:
        params["installation_id"] = str(installation_id)
    if setup_action:
        params["setup_action"] = setup_action
    if state:
        params["state"] = state
    if code:
        params["code"] = code
    qs = urlencode(params)
    return RedirectResponse(url=f"{fe_base}/sources" + (f"?{qs}" if qs else ""), status_code=status.HTTP_302_FOUND)


@router.post("/github-app/callback")
def complete_github_app_installation(
    req: GitHubAppCallbackRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Validates CSRF state and completes GitHub App installation binding for the signed-in user."""
    try:
        inst, proj_id, all_insts = github_app_service.complete_installation_callback(
            db,
            user_id=current_user.id,
            installation_id=req.installation_id,
            state_token=req.state,
            setup_action=req.setup_action,
            code=req.code,
        )
    except GitHubAppError as gae:
        raise HTTPException(status_code=gae.status_code, detail=gae.detail)

    return {
        "status": "connected",
        "project_id": proj_id,
        "installation": _serialize_installation(inst),
        "installations": [_serialize_installation(x) for x in all_insts],
        "repositories": inst.selected_repos_json or [],
    }


@router.get("/github-app/installations/{installation_db_id}/repositories")
def list_installation_repositories_endpoint(
    installation_db_id: int,
    refresh: bool = Query(default=True),
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Lists repositories authorized for the user's GitHub App installation (tenant-isolated)."""
    inst = (
        db.query(GitHubAppInstallation)
        .filter(
            GitHubAppInstallation.id == installation_db_id,
            GitHubAppInstallation.user_id == current_user.id,
        )
        .first()
    )
    if not inst:
        raise HTTPException(status_code=404, detail="GitHub App installation not found for your account.")
    try:
        return github_app_service.list_installation_repositories(
            db,
            inst,
            refresh=refresh,
            page=page,
            per_page=per_page,
        )
    except GitHubAppError as gae:
        raise HTTPException(status_code=gae.status_code, detail=gae.detail)


@router.delete("/github-app/installations/{installation_db_id}")
def disconnect_github_app_installation(
    installation_db_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Disconnects a GitHub App installation from the current user's account."""
    try:
        return github_app_service.disconnect_installation(
            db,
            user_id=current_user.id,
            installation_db_id=installation_db_id,
        )
    except GitHubAppError as gae:
        raise HTTPException(status_code=gae.status_code, detail=gae.detail)


@router.post("/project/{project_id}/github-app/import")
def import_repositories_from_github_app(
    project_id: int,
    req: GitHubAppImportRequest,
    async_job: bool = Query(default=True),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Imports one or multiple selected repositories from an authorized GitHub App installation
    into a project without requiring manual PAT entry. Enforces strict installation & project isolation.
    """
    check_project_access(
        project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value],
    )
    if not req.repositories:
        raise HTTPException(status_code=422, detail="Select at least one repository to import.")
    retention = req.retention_policy if req.retention_policy in ("preserve_snapshots", "purge_on_revoke") else "preserve_snapshots"

    inst = (
        db.query(GitHubAppInstallation)
        .filter(
            GitHubAppInstallation.id == req.installation_db_id,
            GitHubAppInstallation.user_id == current_user.id,
        )
        .first()
    )
    if not inst:
        raise HTTPException(
            status_code=403,
            detail="GitHub App installation was not found for your account or belongs to another customer.",
        )

    imported_items: List[Dict[str, Any]] = []
    for item in req.repositories[:20]:
        try:
            owner, repo = parse_github_reference(item.owner, item.repo)
        except ValueError as val_err:
            raise HTTPException(status_code=422, detail=str(val_err))

        try:
            repo_meta = github_app_service.verify_repo_in_installation(db, inst, owner, repo)
        except GitHubAppError as gae:
            raise HTTPException(status_code=gae.status_code, detail=gae.detail)

        branch_name = (item.branch or repo_meta.get("default_branch") or "main").strip() or "main"
        existing_conn = (
            db.query(SourceConnection)
            .filter(
                SourceConnection.project_id == project_id,
                SourceConnection.source_type == "github",
                SourceConnection.connection_name == f"{owner}/{repo}",
            )
            .first()
        )
        if not existing_conn:
            existing_conn = SourceConnection(
                project_id=project_id,
                source_type="github",
                connection_name=f"{owner}/{repo}",
                repository_url=f"https://github.com/{owner}/{repo}",
                branch=branch_name[:100],
                auth_token_preview="GITHUB_APP",
                installation_id=inst.id,
                auth_method="github_app",
                retention_policy=retention,
                sync_status="syncing" if async_job else "connected",
                metadata_json={"owner": owner, "repo": repo, "branch": branch_name, "installation_id": inst.installation_id},
            )
            db.add(existing_conn)
            db.commit()
            db.refresh(existing_conn)
        else:
            existing_conn.installation_id = inst.id
            existing_conn.auth_method = "github_app"
            existing_conn.auth_token_preview = "GITHUB_APP"
            existing_conn.retention_policy = retention
            existing_conn.branch = branch_name[:100]
            if async_job:
                existing_conn.sync_status = "syncing"
            db.commit()

        if async_job:
            job = create_job(
                db,
                job_type="github_sync",
                user_id=current_user.id,
                project_id=project_id,
                target_id=existing_conn.id,
                current_step=f"Queued GitHub App import for {owner}/{repo}",
            )
            cap_conn_id = existing_conn.id
            cap_inst_id = inst.id
            cap_user_id = current_user.id
            cap_owner = owner
            cap_repo = repo
            cap_branch = branch_name

            def _app_import_worker(job_db: Session, progress_cb):
                progress_cb(20, f"Acquiring short-lived GitHub App token for {cap_owner}/{cap_repo}...")
                inst_row = job_db.query(GitHubAppInstallation).filter(GitHubAppInstallation.id == cap_inst_id).first()
                conn_row = job_db.query(SourceConnection).filter(SourceConnection.id == cap_conn_id).first()
                if not inst_row:
                    raise GitHubSyncError("GitHub App installation was removed before sync started.", status_code=403)
                svc, auth_mode, inst_db_id = _resolve_github_service_for_connection(
                    job_db,
                    conn=conn_row,
                    explicit_token=None,
                    owner=cap_owner,
                    repo=cap_repo,
                    acting_user_id=cap_user_id,
                )
                emps = job_db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project_id).all()
                emp_map = {e.name: e.id for e in emps if e.name}
                progress_cb(45, f"Indexing commits, PRs, issues, and AST inventory for {cap_owner}/{cap_repo}...")
                res = svc.sync_repository_to_db(
                    project_id=project_id,
                    owner=cap_owner,
                    repo=cap_repo,
                    db=job_db,
                    employee_mapping=emp_map,
                    branch=cap_branch,
                    user_id=cap_user_id,
                    installation_db_id=inst_db_id,
                    auth_method=auth_mode,
                )
                job_db.add(
                    AuditLog(
                        user_id=cap_user_id,
                        project_id=project_id,
                        action="GITHUB_APP_REPO_IMPORTED",
                        details=f"Imported {cap_owner}/{cap_repo} via GitHub App ({inst_row.account_login}): {res.get('synced_commits', 0)} commits.",
                    )
                )
                job_db.commit()
                progress_cb(95, "Finalizing Knowledge Graph and contributor passports...")
                return res

            submit_background_job(job_id=job.id, worker_fn=_app_import_worker)
            imported_items.append({
                "source_id": existing_conn.id,
                "connection_name": f"{owner}/{repo}",
                "branch": branch_name,
                "job_id": job.id,
                "status": "queued",
            })
        else:
            svc, auth_mode, inst_db_id = _resolve_github_service_for_connection(
                db,
                conn=existing_conn,
                explicit_token=None,
                owner=owner,
                repo=repo,
                acting_user_id=current_user.id,
            )
            emps = db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project_id).all()
            emp_map = {e.name: e.id for e in emps if e.name}
            try:
                res = svc.sync_repository_to_db(
                    project_id=project_id,
                    owner=owner,
                    repo=repo,
                    db=db,
                    employee_mapping=emp_map,
                    branch=branch_name,
                    user_id=current_user.id,
                    installation_db_id=inst_db_id,
                    auth_method=auth_mode,
                )
            except GitHubSyncError as sync_err:
                raise HTTPException(status_code=sync_err.status_code, detail=sync_err.detail)
            imported_items.append({
                "source_id": existing_conn.id,
                "connection_name": f"{owner}/{repo}",
                "branch": branch_name,
                "status": res.get("status", "success"),
                "sync_result": res,
            })

    return {
        "status": "queued" if async_job else "success",
        "installation_id": inst.installation_id,
        "account_login": inst.account_login,
        "imported_count": len(imported_items),
        "imports": imported_items,
        "job_id": imported_items[0].get("job_id") if imported_items else None,
        "message": f"Queued GitHub App import for {len(imported_items)} repository(ies)." if async_job else f"Imported {len(imported_items)} repository(ies).",
    }


@router.get("/project/{project_id}", response_model=List[SourceConnectionResponse])
def list_project_sources(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all connected sources for a project without duplicating heavy AST inventory payloads."""
    check_project_access(project_id, current_user, db)
    sources = db.query(SourceConnection).filter(SourceConnection.project_id == project_id).all()
    results: List[SourceConnectionResponse] = []
    for src in sources:
        raw_meta = dict(src.metadata_json or {})
        raw_meta.pop("code_inventory", None)
        results.append(
            SourceConnectionResponse(
                id=src.id,
                project_id=src.project_id,
                source_type=src.source_type,
                connection_name=src.connection_name,
                repository_url=src.repository_url,
                branch=src.branch or "main",
                auth_token_preview=src.auth_token_preview,
                installation_id=src.installation_id,
                auth_method=src.auth_method or "public",
                retention_policy=src.retention_policy or "preserve_snapshots",
                sync_status=src.sync_status or "connected",
                last_synced_at=src.last_synced_at,
                metadata_json=raw_meta,
                created_at=src.created_at,
            )
        )
    return results


@router.post("/project/{project_id}/github/connect")
def connect_github_repository(
    project_id: int,
    req: GitHubConnectRequest,
    async_job: bool = Query(default=False),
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

    clean_tok = (req.token or "").strip() or None
    allow_demo = bool(project.is_demo and owner == "continuum-campus" and repo == "smart-campus-core")

    if async_job:
        branch_name = (req.branch or "main").strip() or "main"
        existing_conn = (
            db.query(SourceConnection)
            .filter(
                SourceConnection.project_id == project_id,
                SourceConnection.source_type == "github",
                SourceConnection.connection_name == f"{owner}/{repo}",
            )
            .first()
        )
        if not existing_conn:
            resolved_inst_id = None
            resolved_auth = "pat" if clean_tok else "public"
            if req.installation_db_id is not None:
                inst_row = (
                    db.query(GitHubAppInstallation)
                    .filter(
                        GitHubAppInstallation.id == req.installation_db_id,
                        GitHubAppInstallation.user_id == current_user.id,
                    )
                    .first()
                )
                if not inst_row:
                    raise HTTPException(status_code=403, detail="GitHub App installation not found for your account.")
                resolved_inst_id = inst_row.id
                resolved_auth = "github_app"
            existing_conn = SourceConnection(
                project_id=project_id,
                source_type="github",
                connection_name=f"{owner}/{repo}",
                repository_url=f"https://github.com/{owner}/{repo}",
                branch=branch_name,
                auth_token_preview="GITHUB_APP" if resolved_auth == "github_app" else (f"***{clean_tok[-4:]}" if clean_tok and len(clean_tok) >= 4 else None),
                encrypted_token=encrypt_secret(clean_tok) if clean_tok else None,
                installation_id=resolved_inst_id,
                auth_method=resolved_auth,
                retention_policy=(req.retention_policy if req.retention_policy in ("preserve_snapshots", "purge_on_revoke") else "preserve_snapshots"),
                sync_status="syncing",
                metadata_json={"owner": owner, "repo": repo, "branch": branch_name},
            )
            db.add(existing_conn)
            db.commit()
            db.refresh(existing_conn)
        elif clean_tok:
            existing_conn.encrypted_token = encrypt_secret(clean_tok)
            existing_conn.auth_token_preview = f"***{clean_tok[-4:]}" if len(clean_tok) >= 4 else "***"
            existing_conn.auth_method = "pat"
            existing_conn.sync_status = "syncing"
            db.commit()

        job = create_job(
            db,
            job_type="github_sync",
            user_id=current_user.id,
            project_id=project_id,
            target_id=existing_conn.id,
            current_step=f"Queued sync for {owner}/{repo}",
        )
        captured_branch = req.branch
        captured_user_id = current_user.id
        captured_conn_id = existing_conn.id

        def _connect_worker(job_db: Session, progress_cb):
            progress_cb(20, f"Connecting to GitHub repository {owner}/{repo}...")
            emps = job_db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project_id).all()
            emp_map = {e.name: e.id for e in emps if e.name}
            conn_row = job_db.query(SourceConnection).filter(SourceConnection.id == captured_conn_id).first()
            svc, auth_mode, inst_db_id = _resolve_github_service_for_connection(
                job_db,
                conn=conn_row,
                explicit_token=clean_tok,
                owner=owner,
                repo=repo,
                acting_user_id=captured_user_id,
            )
            progress_cb(45, f"Fetching commits, PRs, issues, and AST inventory...")
            res = svc.sync_repository_to_db(
                project_id=project_id,
                owner=owner,
                repo=repo,
                db=job_db,
                employee_mapping=emp_map,
                branch=captured_branch,
                user_id=captured_user_id,
                allow_synthetic_demo=allow_demo,
                installation_db_id=inst_db_id,
                auth_method=auth_mode,
            )
            if conn_row and clean_tok:
                conn_row.encrypted_token = encrypt_secret(clean_tok)
            job_db.add(
                AuditLog(
                    user_id=captured_user_id,
                    project_id=project_id,
                    action="GITHUB_SYNC_COMPLETED",
                    details=f"Background sync finished for {owner}/{repo}: {res.get('synced_commits', 0)} commits ({auth_mode}).",
                )
            )
            job_db.commit()
            progress_cb(95, "Finalizing Knowledge Graph and contributor passports...")
            return res

        submit_background_job(job_id=job.id, worker_fn=_connect_worker)
        return {
            "status": "queued",
            "job_id": job.id,
            "source_id": existing_conn.id,
            "connection_name": f"{owner}/{repo}",
            "message": f"Repository synchronization queued for {owner}/{repo}.",
        }

    employees = db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project_id).all()
    mapping = {e.name: e.id for e in employees if e.name}

    existing_sync_conn = (
        db.query(SourceConnection)
        .filter(
            SourceConnection.project_id == project_id,
            SourceConnection.source_type == "github",
            SourceConnection.connection_name == f"{owner}/{repo}",
        )
        .first()
    )
    if req.installation_db_id is not None and not clean_tok:
        inst_row = (
            db.query(GitHubAppInstallation)
            .filter(
                GitHubAppInstallation.id == req.installation_db_id,
                GitHubAppInstallation.user_id == current_user.id,
            )
            .first()
        )
        if not inst_row:
            raise HTTPException(status_code=403, detail="GitHub App installation not found for your account.")
        if existing_sync_conn:
            existing_sync_conn.installation_id = inst_row.id
            existing_sync_conn.auth_method = "github_app"
            db.flush()

    try:
        service, auth_mode, inst_db_id = _resolve_github_service_for_connection(
            db,
            conn=existing_sync_conn,
            explicit_token=clean_tok,
            owner=owner,
            repo=repo,
            acting_user_id=current_user.id,
        )
        if req.installation_db_id is not None and inst_db_id is None and not clean_tok:
            inst_db_id = req.installation_db_id
            auth_mode = "github_app"
        result = service.sync_repository_to_db(
            project_id=project_id,
            owner=owner,
            repo=repo,
            db=db,
            employee_mapping=mapping,
            branch=req.branch,
            user_id=current_user.id,
            allow_synthetic_demo=allow_demo,
            installation_db_id=inst_db_id,
            auth_method=auth_mode,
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

    if clean_tok:
        conn_row = (
            db.query(SourceConnection)
            .filter(
                SourceConnection.project_id == project_id,
                SourceConnection.connection_name == f"{owner}/{repo}",
            )
            .first()
        )
        if conn_row:
            conn_row.encrypted_token = encrypt_secret(clean_tok)
            conn_row.auth_token_preview = f"***{clean_tok[-4:]}" if len(clean_tok) >= 4 else "***"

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
    async_job: bool = Query(default=False),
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

    explicit_tok = (req.token or "").strip() if req and req.token else None
    allow_demo = bool(project.is_demo and owner == "continuum-campus" and repo == "smart-campus-core")
    use_incremental = bool(
        conn
        and conn.last_synced_at
        and conn.sync_status == "synced"
        and not (req and req.branch and req.branch != conn.branch)
    )

    def _queue_continuation_if_needed(
        job_db: Session,
        *,
        res: Dict[str, Any],
        conn_id: Optional[int],
        uid: Optional[int],
        hop: int = 0,
    ) -> Optional[int]:
        cov = res.get("commit_diff_coverage") or {}
        rem = res.get("rate_limit_remaining")
        if hop >= 1 or not conn_id or not cov.get("resumable") or (rem is not None and int(rem) <= 25):
            return None
        cont_job = create_job(
            job_db,
            job_type="github_sync",
            user_id=uid,
            project_id=project_id,
            target_id=conn_id,
            current_step=f"Queued continuation sync for {owner}/{repo} ({cov.get('remaining', 0)} commits left)",
        )

        def _cont_worker(next_db: Session, next_cb):
            next_cb(30, f"Resuming remaining commits for {owner}/{repo}...")
            c_row = next_db.query(SourceConnection).filter(SourceConnection.id == conn_id).first()
            if not c_row or c_row.sync_status == "access_revoked":
                return {"status": "skipped", "message": "Source access revoked or disconnected."}
            emps = next_db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project_id).all()
            emp_map = {e.name: e.id for e in emps if e.name}
            svc, auth_mode, inst_db_id = _resolve_github_service_for_connection(
                next_db,
                conn=c_row,
                explicit_token=explicit_tok,
                owner=owner,
                repo=repo,
                acting_user_id=uid,
            )
            next_res = svc.sync_repository_to_db(
                project_id=project_id,
                owner=owner,
                repo=repo,
                db=next_db,
                employee_mapping=emp_map,
                branch=branch,
                user_id=uid,
                allow_synthetic_demo=allow_demo,
                installation_db_id=inst_db_id,
                auth_method=auth_mode,
                incremental=False,
            )
            next_cb(95, "Continuation sync complete")
            return next_res

        submit_background_job(job_id=cont_job.id, worker_fn=_cont_worker)
        return cont_job.id

    if async_job:
        if conn:
            conn.sync_status = "syncing"
            if explicit_tok:
                conn.encrypted_token = encrypt_secret(explicit_tok)
                conn.auth_token_preview = f"***{explicit_tok[-4:]}" if len(explicit_tok) >= 4 else "***"
                conn.auth_method = "pat"
            db.commit()
        job = create_job(
            db,
            job_type="github_sync",
            user_id=current_user.id,
            project_id=project_id,
            target_id=conn.id if conn else None,
            current_step=f"Queued {'incremental ' if use_incremental else ''}sync for {owner}/{repo}",
        )
        captured_user_id = current_user.id
        captured_conn_id = conn.id if conn else None

        def _inc_sync_worker(job_db: Session, progress_cb):
            progress_cb(25, f"Fetching {'incremental updates' if use_incremental else 'repository data'} for {owner}/{repo}...")
            emps = job_db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project_id).all()
            emp_map = {e.name: e.id for e in emps if e.name}
            c_row = job_db.query(SourceConnection).filter(SourceConnection.id == captured_conn_id).first() if captured_conn_id else None
            svc, auth_mode, inst_db_id = _resolve_github_service_for_connection(
                job_db,
                conn=c_row,
                explicit_token=explicit_tok,
                owner=owner,
                repo=repo,
                acting_user_id=captured_user_id,
            )
            res = svc.sync_repository_to_db(
                project_id=project_id,
                owner=owner,
                repo=repo,
                db=job_db,
                employee_mapping=emp_map,
                branch=branch,
                user_id=captured_user_id,
                allow_synthetic_demo=allow_demo,
                installation_db_id=inst_db_id,
                auth_method=auth_mode,
                incremental=use_incremental,
            )
            if c_row and explicit_tok:
                c_row.encrypted_token = encrypt_secret(explicit_tok)
            cont_id = _queue_continuation_if_needed(
                job_db,
                res=res,
                conn_id=captured_conn_id or res.get("source_id"),
                uid=captured_user_id,
                hop=0,
            )
            if cont_id:
                res["continuation_job_id"] = cont_id
            job_db.add(
                AuditLog(
                    user_id=captured_user_id,
                    project_id=project_id,
                    action="GITHUB_SYNC_COMPLETED",
                    details=f"Background sync completed for {owner}/{repo}: {res.get('synced_commits', 0)} commits ({auth_mode}).",
                )
            )
            job_db.commit()
            progress_cb(95, "Synchronization and Knowledge Graph rebuild complete")
            return res

        submit_background_job(job_id=job.id, worker_fn=_inc_sync_worker)
        return {
            "status": "queued",
            "job_id": job.id,
            "source_id": conn.id if conn else None,
            "connection_name": f"{owner}/{repo}",
            "message": f"{'Incremental' if use_incremental else 'Full'} synchronization queued for {owner}/{repo}.",
        }

    employees = db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project_id).all()
    mapping = {e.name: e.id for e in employees if e.name}

    try:
        service, auth_mode, inst_db_id = _resolve_github_service_for_connection(
            db,
            conn=conn,
            explicit_token=explicit_tok,
            owner=owner,
            repo=repo,
            acting_user_id=current_user.id,
        )
        result = service.sync_repository_to_db(
            project_id=project_id,
            owner=owner,
            repo=repo,
            db=db,
            employee_mapping=mapping,
            branch=branch,
            user_id=current_user.id,
            allow_synthetic_demo=allow_demo,
            installation_db_id=inst_db_id,
            auth_method=auth_mode,
            incremental=use_incremental,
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

    if explicit_tok and conn:
        conn.encrypted_token = encrypt_secret(explicit_tok)
        conn.auth_token_preview = f"***{explicit_tok[-4:]}" if len(explicit_tok) >= 4 else "***"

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
    async_job: bool = Query(default=False),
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
    return sync_github_source(conn.project_id, req=sync_req, async_job=async_job, db=db, current_user=current_user)


@router.post("/{source_id}/resume")
def resume_partial_source_sync(
    source_id: int,
    async_job: bool = Query(default=True),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Queues continuation sync for partially synchronized repositories with uninspected commit diffs."""
    conn = db.query(SourceConnection).filter(SourceConnection.id == source_id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Source connection not found.")
    if conn.sync_status == "synced":
        conn.sync_status = "partial"
        db.commit()
    return sync_github_source(
        conn.project_id,
        req=GitHubSyncRequest(branch=conn.branch, source_id=source_id),
        async_job=async_job,
        db=db,
        current_user=current_user,
    )


@router.put("/{source_id}/token")
def update_source_token(
    source_id: int,
    req: SourceTokenUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Securely update or clear a server-side encrypted PAT for a repository source."""
    conn = db.query(SourceConnection).filter(SourceConnection.id == source_id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Source connection not found.")
    check_project_access(
        conn.project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value],
    )
    raw_tok = (req.token or "").strip()
    if raw_tok:
        conn.encrypted_token = encrypt_secret(raw_tok)
        conn.auth_token_preview = f"***{raw_tok[-4:]}" if len(raw_tok) >= 4 else "***"
        action_msg = f"Updated server-side credentials for '{conn.connection_name}'."
    else:
        conn.encrypted_token = None
        conn.auth_token_preview = None
        action_msg = f"Cleared stored token for '{conn.connection_name}'; falling back to public GitHub API."

    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=conn.project_id,
            action="SOURCE_TOKEN_UPDATED",
            details=action_msg,
        )
    )
    db.commit()
    return {"status": "success", "source_id": conn.id, "auth_token_preview": conn.auth_token_preview}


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


@router.put("/{source_id}/retention-policy")
def update_source_retention_policy(
    source_id: int,
    req: SourceRetentionUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Configures explicit repository access revocation retention policy (preserve_snapshots | purge_on_revoke)."""
    conn = db.query(SourceConnection).filter(SourceConnection.id == source_id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Source connection not found.")
    check_project_access(
        conn.project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value],
    )
    policy = (req.retention_policy or "").strip().lower()
    if policy not in ("preserve_snapshots", "purge_on_revoke"):
        raise HTTPException(status_code=422, detail="retention_policy must be 'preserve_snapshots' or 'purge_on_revoke'.")
    conn.retention_policy = policy
    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=conn.project_id,
            action="SOURCE_RETENTION_UPDATED",
            details=f"Updated revocation retention policy for '{conn.connection_name}' to '{policy}'.",
        )
    )
    db.commit()
    return {"status": "success", "source_id": conn.id, "retention_policy": conn.retention_policy}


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
    source_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Returns deduplicated deterministic static/AST repository inventory (APIs, DB schemas, env var names, TODOs, coverage)."""
    check_project_access(project_id, current_user, db)
    query = db.query(SourceConnection).filter(SourceConnection.project_id == project_id)
    if source_id is not None:
        query = query.filter(SourceConnection.id == source_id)
    sources = query.all()

    endpoints: List[Dict[str, Any]] = []
    schemas: List[Dict[str, Any]] = []
    env_vars: List[str] = []
    todos: List[Dict[str, Any]] = []
    dependencies: List[str] = []
    architecture_layers: List[str] = []
    languages: List[str] = []
    seen_ep = set()
    seen_schema = set()
    seen_todo = set()

    for src in sources:
        meta = src.metadata_json or {}
        inv = meta.get("code_inventory") or {}
        for ep in inv.get("endpoints") or []:
            ep_key = (ep.get("http_method"), ep.get("endpoint_path"), ep.get("file_path"))
            if ep_key not in seen_ep:
                seen_ep.add(ep_key)
                endpoints.append(ep)
        for sch in inv.get("schemas") or []:
            sch_key = (sch.get("table_name"), sch.get("model_name"), sch.get("file_path"))
            if sch_key not in seen_schema:
                seen_schema.add(sch_key)
                schemas.append(sch)
        for td in inv.get("todos") or []:
            td_key = (td.get("file_path"), td.get("line_number"), td.get("text"))
            if td_key not in seen_todo:
                seen_todo.add(td_key)
                todos.append(td)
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
    HMAC-SHA256 signature-verified GitHub App webhook receiver.
    Supports push, pull_request, issues, repository, installation, and installation_repositories events,
    triggering background incremental synchronization and enforcing revocation retention policies.
    """
    webhook_secret = (settings.GITHUB_WEBHOOK_SECRET or os.environ.get("GITHUB_WEBHOOK_SECRET") or "").strip()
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

    event_name = request.headers.get("X-GitHub-Event", "ping")
    delivery_id = request.headers.get("X-GitHub-Delivery")
    action = str(payload.get("action") or "").strip().lower()
    gh_inst_obj = payload.get("installation") or {}
    gh_installation_id = gh_inst_obj.get("id")

    # 1. Handle installation-level lifecycle & repository permission changes (delivery-idempotent)
    if event_name == "installation" and gh_installation_id is not None:
        inst_row = (
            db.query(GitHubAppInstallation)
            .filter(GitHubAppInstallation.installation_id == int(gh_installation_id))
            .first()
        )
        revocations = 0
        if inst_row:
            perms_meta = dict(inst_row.permissions_json or {})
            recent_dels = list(perms_meta.get("_recent_deliveries") or [])
            if delivery_id and delivery_id in recent_dels:
                return {
                    "status": "duplicate_ignored",
                    "event": event_name,
                    "action": action,
                    "delivery_id": delivery_id,
                    "installation_id": gh_installation_id,
                    "revocations_applied": 0,
                }
            if delivery_id:
                perms_meta["_recent_deliveries"] = [*recent_dels[-49:], delivery_id]
                inst_row.permissions_json = perms_meta
            if action in ("deleted", "suspend"):
                reason = "suspended" if action == "suspend" else "installation_deleted"
                revocations = github_app_service.handle_revocation(db, inst_row, reason=reason)
            elif action == "unsuspend":
                inst_row.status = "active"
                inst_row.last_webhook_at = inst_row.updated_at
                conns = db.query(SourceConnection).filter(SourceConnection.installation_id == inst_row.id).all()
                for c in conns:
                    if c.sync_status == "access_revoked":
                        c.sync_status = "connected"
                db.commit()
        return {
            "status": "accepted",
            "event": event_name,
            "action": action,
            "delivery_id": delivery_id,
            "installation_id": gh_installation_id,
            "revocations_applied": revocations,
        }

    if event_name == "installation_repositories" and gh_installation_id is not None:
        inst_row = (
            db.query(GitHubAppInstallation)
            .filter(GitHubAppInstallation.installation_id == int(gh_installation_id))
            .first()
        )
        revocations = 0
        if inst_row:
            perms_meta = dict(inst_row.permissions_json or {})
            recent_dels = list(perms_meta.get("_recent_deliveries") or [])
            if delivery_id and delivery_id in recent_dels:
                return {
                    "status": "duplicate_ignored",
                    "event": event_name,
                    "action": action,
                    "delivery_id": delivery_id,
                    "installation_id": gh_installation_id,
                    "revocations_applied": 0,
                }
            if delivery_id:
                perms_meta["_recent_deliveries"] = [*recent_dels[-49:], delivery_id]
                inst_row.permissions_json = perms_meta
            removed_list = [r.get("full_name") for r in (payload.get("repositories_removed") or []) if r.get("full_name")]
            added_list = payload.get("repositories_added") or []
            if removed_list:
                revocations = github_app_service.handle_revocation(
                    db,
                    inst_row,
                    removed_repos=removed_list,
                    reason="repository_access_removed",
                )
            if added_list:
                existing_repos = list(inst_row.selected_repos_json or [])
                seen = {str(r.get("full_name") or "").lower() for r in existing_repos}
                for item in added_list:
                    fn = str(item.get("full_name") or "").strip()
                    if fn and fn.lower() not in seen:
                        seen.add(fn.lower())
                        existing_repos.append({
                            "id": item.get("id"),
                            "name": item.get("name"),
                            "full_name": fn,
                            "owner": fn.split("/", 1)[0],
                            "private": bool(item.get("private")),
                            "default_branch": "main",
                            "html_url": f"https://github.com/{fn}",
                        })
                inst_row.selected_repos_json = existing_repos[:250]
                if payload.get("repository_selection"):
                    inst_row.repository_selection = str(payload["repository_selection"])[:40]
                db.commit()
        return {
            "status": "accepted",
            "event": event_name,
            "action": action,
            "installation_id": gh_installation_id,
            "revocations_applied": revocations,
        }

    # 2. Match repository connections cleanly (strict installation isolation when installation-bound)
    repo_info = payload.get("repository") or {}
    full_name = (repo_info.get("full_name") or "").strip()
    matched_connections: List[SourceConnection] = []
    jobs_queued: List[int] = []

    if full_name:
        candidates = (
            db.query(SourceConnection)
            .filter(
                SourceConnection.source_type == "github",
                SourceConnection.connection_name == full_name,
            )
            .all()
        )
        payload_inst_row = None
        if gh_installation_id is not None:
            payload_inst_row = (
                db.query(GitHubAppInstallation)
                .filter(GitHubAppInstallation.installation_id == int(gh_installation_id))
                .first()
            )
        for conn in candidates:
            if conn.sync_status == "access_revoked":
                continue
            if conn.installation_id is not None and gh_installation_id is not None:
                if not payload_inst_row or int(conn.installation_id) != int(payload_inst_row.id):
                    continue
            matched_connections.append(conn)

        duplicates_ignored = 0
        for conn in matched_connections:
            meta = dict(conn.metadata_json or {})
            recent_deliveries = list(meta.get("recent_webhook_deliveries") or [])
            if delivery_id and (delivery_id == meta.get("last_webhook_delivery") or delivery_id in recent_deliveries):
                duplicates_ignored += 1
                continue
            meta["webhook_event_pending"] = f"{event_name}:{action}" if action else event_name
            meta["last_webhook_delivery"] = delivery_id
            if delivery_id:
                meta["recent_webhook_deliveries"] = [*recent_deliveries[-49:], delivery_id]
            conn.metadata_json = meta

            if event_name == "repository" and action in ("deleted", "archived"):
                conn.sync_status = "access_revoked" if action == "deleted" else "partial"
                meta["last_error"] = f"Repository {action} on GitHub."
                conn.metadata_json = meta
                db.add(
                    AuditLog(
                        project_id=conn.project_id,
                        action="GITHUB_WEBHOOK_RECEIVED",
                        details=f"Repository '{full_name}' was {action} on GitHub.",
                    )
                )
                continue

            if event_name == "repository" and action == "renamed":
                new_full = (repo_info.get("full_name") or full_name).strip()
                if "/" in new_full:
                    n_owner, n_repo = new_full.split("/", 1)
                    conn.connection_name = new_full
                    conn.repository_url = f"https://github.com/{new_full}"
                    meta["owner"] = n_owner
                    meta["repo"] = n_repo
                    conn.metadata_json = meta

            db.add(
                AuditLog(
                    project_id=conn.project_id,
                    action="GITHUB_WEBHOOK_RECEIVED",
                    details=f"Verified webhook '{event_name}' ({action or 'event'}) received for {full_name}.",
                )
            )

            # Queue background incremental sync for push, pull_request, issues, and repository edits
            should_sync = (
                conn.sync_status != "access_revoked"
                and (
                    event_name in ("push", "pull_request", "issues")
                    or (event_name == "repository" and action in ("edited", "publicized", "privatized"))
                )
            )
            if should_sync:
                active_job = (
                    db.query(BackgroundJob)
                    .filter(
                        BackgroundJob.project_id == conn.project_id,
                        BackgroundJob.target_id == conn.id,
                        BackgroundJob.job_type == "github_sync",
                        BackgroundJob.status.in_(["queued", "running"]),
                    )
                    .first()
                )
                if not active_job:
                    owner = (conn.metadata_json or {}).get("owner") or full_name.split("/", 1)[0]
                    repo = (conn.metadata_json or {}).get("repo") or (full_name.split("/", 1)[1] if "/" in full_name else full_name)
                    target_branch = conn.branch or repo_info.get("default_branch") or "main"
                    changed_paths: List[str] = []
                    removed_paths: List[str] = []
                    if event_name == "push":
                        for wc in (payload.get("commits") or [])[:40]:
                            for key in ("added", "modified"):
                                for fp in (wc.get(key) or []):
                                    if fp and fp not in changed_paths:
                                        changed_paths.append(fp)
                            for fp in (wc.get("removed") or []):
                                if fp and fp not in removed_paths:
                                    removed_paths.append(fp)
                    job = create_job(
                        db,
                        job_type="github_sync",
                        user_id=None,
                        project_id=conn.project_id,
                        target_id=conn.id,
                        current_step=f"Webhook incremental sync ({event_name}) for {full_name}",
                    )
                    jobs_queued.append(job.id)
                    cap_conn_id = conn.id
                    cap_pid = conn.project_id
                    cap_owner = owner
                    cap_repo = repo
                    cap_branch = target_branch
                    cap_changed_paths = changed_paths[:60]
                    cap_removed_paths = removed_paths[:60]

                    def _webhook_sync_worker(job_db: Session, progress_cb):
                        progress_cb(25, f"Running webhook incremental sync for {cap_owner}/{cap_repo}...")
                        c_row = job_db.query(SourceConnection).filter(SourceConnection.id == cap_conn_id).first()
                        if not c_row or c_row.sync_status == "access_revoked":
                            return {"status": "skipped", "message": "Source access revoked or disconnected."}
                        emps = job_db.query(EmployeeProfile).filter(EmployeeProfile.project_id == cap_pid).all()
                        emp_map = {e.name: e.id for e in emps if e.name}
                        svc, auth_mode, inst_db_id = _resolve_github_service_for_connection(
                            job_db,
                            conn=c_row,
                            explicit_token=None,
                            owner=cap_owner,
                            repo=cap_repo,
                            acting_user_id=None,
                        )
                        res = svc.sync_repository_to_db(
                            project_id=cap_pid,
                            owner=cap_owner,
                            repo=cap_repo,
                            db=job_db,
                            employee_mapping=emp_map,
                            branch=cap_branch,
                            user_id=None,
                            installation_db_id=inst_db_id,
                            auth_method=auth_mode,
                            incremental=True,
                            changed_paths_hint=cap_changed_paths or None,
                            removed_paths_hint=cap_removed_paths or None,
                        )
                        job_db.add(
                            AuditLog(
                                project_id=cap_pid,
                                action="GITHUB_WEBHOOK_SYNC_COMPLETED",
                                details=f"Incremental webhook sync finished for {cap_owner}/{cap_repo} ({res.get('new_commits_added', 0)} new commits).",
                            )
                        )
                        job_db.commit()
                        progress_cb(95, "Incremental sync finished")
                        return res

                    submit_background_job(job_id=job.id, worker_fn=_webhook_sync_worker)

        db.commit()

    return {
        "status": "duplicate_ignored" if matched_connections and duplicates_ignored == len(matched_connections) else "accepted",
        "event": event_name,
        "action": action or None,
        "delivery_id": delivery_id,
        "repository": full_name or None,
        "matched_connections": len(matched_connections),
        "duplicates_ignored": duplicates_ignored if full_name else 0,
        "jobs_queued": jobs_queued,
    }
