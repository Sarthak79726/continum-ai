from typing import Optional, List, Dict
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.core.dependencies import get_current_user, check_project_access, is_demo_account
from app.models.all_models import (
    User, UserRole, Project, ProjectMembership, EmployeeProfile, Document,
    APIEndpointRecord, Decision, Risk, BugDebtItem, Evidence,
    ContinuationActionItem, Task, KnowledgeGraphNode, SourceConnection,
)
from app.schemas.all_schemas import GlobalSearchResponse, SearchResultItem

router = APIRouter(prefix="/search", tags=["Global Search"])


@router.get("", response_model=GlobalSearchResponse)
def global_search(
    q: str = Query(..., min_length=1, max_length=120),
    project_id: Optional[int] = Query(default=None),
    limit_per_category: int = Query(default=5, ge=1, le=20),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Cross-entity project-isolated global search across Projects, Contributors,
    Source Files, APIs, Functions, Components, Documents, Decisions, Issues/Bugs,
    Evidence Claims, and Handover Continuation Tasks.
    """
    query_str = q.strip()
    if not query_str:
        return GlobalSearchResponse(query="", total=0, categories={}, results=[])

    like_pat = f"%{query_str}%"
    lower_q = query_str.lower()

    # Determine authorized project IDs strictly
    if project_id is not None:
        proj = check_project_access(project_id, current_user, db)
        allowed_projects = [proj]
    elif current_user.role == UserRole.ADMIN.value and not is_demo_account(current_user):
        allowed_projects = db.query(Project).all()
    else:
        member_pids = [
            m[0] for m in db.query(ProjectMembership.project_id).filter(ProjectMembership.user_id == current_user.id).all()
        ]
        allowed_projects = db.query(Project).filter(
            (Project.owner_id == current_user.id) | (Project.id.in_(member_pids))
        ).all()

    proj_map: Dict[int, str] = {p.id: p.name for p in allowed_projects}
    allowed_ids = list(proj_map.keys())
    categories: Dict[str, List[SearchResultItem]] = {}
    flat: List[SearchResultItem] = []

    def _add(cat: str, item: SearchResultItem):
        lst = categories.setdefault(cat, [])
        if len(lst) < limit_per_category:
            lst.append(item)
            flat.append(item)

    if not allowed_ids:
        return GlobalSearchResponse(query=query_str, total=0, categories={}, results=[])

    # 1. Projects
    for p in allowed_projects:
        if lower_q in (p.name or "").lower() or lower_q in (p.description or "").lower():
            _add("projects", SearchResultItem(
                entity_type="project",
                entity_id=str(p.id),
                project_id=p.id,
                project_name=p.name,
                title=p.name,
                subtitle=p.status,
                snippet=(p.description or "")[:140],
                route=f"/projects/{p.id}",
                badge="Project",
            ))

    # 2. Contributors
    for emp in (
        db.query(EmployeeProfile)
        .filter(
            EmployeeProfile.project_id.in_(allowed_ids),
            (EmployeeProfile.name.ilike(like_pat))
            | (EmployeeProfile.role_title.ilike(like_pat))
            | (EmployeeProfile.employee_id_code.ilike(like_pat)),
        )
        .limit(limit_per_category * 2)
        .all()
    ):
        _add("contributors", SearchResultItem(
            entity_type="contributor",
            entity_id=str(emp.id),
            project_id=emp.project_id,
            project_name=proj_map.get(emp.project_id, "Project"),
            title=emp.name,
            subtitle=emp.role_title,
            snippet=emp.contribution_summary or emp.employee_id_code,
            route=f"/employees?projectId={emp.project_id}&employeeId={emp.id}",
            badge="Contributor",
        ))

    # 3. APIs
    for api in (
        db.query(APIEndpointRecord)
        .filter(
            APIEndpointRecord.project_id.in_(allowed_ids),
            (APIEndpointRecord.endpoint_path.ilike(like_pat))
            | (APIEndpointRecord.description.ilike(like_pat))
            | (APIEndpointRecord.backend_module.ilike(like_pat)),
        )
        .limit(limit_per_category * 2)
        .all()
    ):
        _add("apis", SearchResultItem(
            entity_type="api",
            entity_id=str(api.id),
            project_id=api.project_id,
            project_name=proj_map.get(api.project_id, "Project"),
            title=f"{api.method} {api.endpoint_path}",
            subtitle=api.backend_module or "API Endpoint",
            snippet=(api.description or "")[:140],
            route=f"/employees?projectId={api.project_id}&employeeId={api.employee_id}&tab=apis",
            badge=api.method,
        ))

    # 4. Graph Nodes: Files, Functions, Components
    for node in (
        db.query(KnowledgeGraphNode)
        .filter(
            KnowledgeGraphNode.project_id.in_(allowed_ids),
            KnowledgeGraphNode.node_type.in_(["file", "module", "function", "class", "component", "service", "table", "ml_model"]),
            (KnowledgeGraphNode.display_name.ilike(like_pat)) | (KnowledgeGraphNode.description.ilike(like_pat)),
        )
        .limit(limit_per_category * 4)
        .all()
    ):
        cat_key = "files" if node.node_type in ("file", "module") else ("functions" if node.node_type in ("function", "class") else "components")
        _add(cat_key, SearchResultItem(
            entity_type=node.node_type,
            entity_id=node.node_key,
            project_id=node.project_id,
            project_name=proj_map.get(node.project_id, "Project"),
            title=node.display_name,
            subtitle=node.node_type.replace("_", " ").title(),
            snippet=(node.description or "")[:140],
            route=f"/graph?projectId={node.project_id}&node={node.node_key}",
            badge=node.confidence,
        ))

    # Also search code_inventory file paths if graph has not been built yet
    if not categories.get("files"):
        for src in db.query(SourceConnection).filter(SourceConnection.project_id.in_(allowed_ids)).all():
            inv = (src.metadata_json or {}).get("code_inventory") or {}
            for fs in inv.get("file_summaries") or []:
                fpath = fs.get("file_path") or ""
                if lower_q in fpath.lower():
                    _add("files", SearchResultItem(
                        entity_type="file",
                        entity_id=fpath,
                        project_id=src.project_id,
                        project_name=proj_map.get(src.project_id, "Project"),
                        title=fpath,
                        subtitle=fs.get("component") or src.connection_name,
                        snippet=f"Classes: {len(fs.get('classes') or [])}, Functions: {len(fs.get('functions') or [])}",
                        route=f"/sources?projectId={src.project_id}",
                        badge="Source File",
                    ))

    # 5. Documents
    for doc in (
        db.query(Document)
        .filter(
            Document.project_id.in_(allowed_ids),
            (Document.filename.ilike(like_pat)) | (Document.category.ilike(like_pat)),
        )
        .limit(limit_per_category * 2)
        .all()
    ):
        _add("documents", SearchResultItem(
            entity_type="document",
            entity_id=str(doc.id),
            project_id=doc.project_id,
            project_name=proj_map.get(doc.project_id, "Project"),
            title=doc.filename,
            subtitle=f"{(doc.file_type or '').upper()} • {doc.category}",
            snippet=(doc.preview_text or "")[:140],
            route=f"/documents?projectId={doc.project_id}&docId={doc.id}",
            badge=doc.processing_status,
        ))

    # 6. Decisions
    for dec in (
        db.query(Decision)
        .filter(
            Decision.project_id.in_(allowed_ids),
            (Decision.title.ilike(like_pat)) | (Decision.description.ilike(like_pat)),
        )
        .limit(limit_per_category * 2)
        .all()
    ):
        _add("decisions", SearchResultItem(
            entity_type="decision",
            entity_id=str(dec.id),
            project_id=dec.project_id,
            project_name=proj_map.get(dec.project_id, "Project"),
            title=dec.title,
            subtitle=dec.source_reference or "Architectural Decision",
            snippet=(dec.description or "")[:140],
            route=f"/projects/{dec.project_id}?tab=decisions",
            badge="Decision",
        ))

    # 7. Issues, Bugs & Technical Debt
    for bug in (
        db.query(BugDebtItem)
        .filter(
            BugDebtItem.project_id.in_(allowed_ids),
            (BugDebtItem.title.ilike(like_pat)) | (BugDebtItem.description.ilike(like_pat)) | (BugDebtItem.file_path.ilike(like_pat)),
        )
        .limit(limit_per_category * 2)
        .all()
    ):
        _add("debt", SearchResultItem(
            entity_type="debt",
            entity_id=str(bug.id),
            project_id=bug.project_id,
            project_name=proj_map.get(bug.project_id, "Project"),
            title=bug.title,
            subtitle=f"{bug.classification} • {bug.file_path or ''}",
            snippet=(bug.description or "")[:140],
            route=f"/employees?projectId={bug.project_id}&employeeId={bug.employee_id}&tab=bugs",
            badge=bug.severity,
        ))

    for risk in (
        db.query(Risk)
        .filter(
            Risk.project_id.in_(allowed_ids),
            (Risk.title.ilike(like_pat)) | (Risk.description.ilike(like_pat)),
        )
        .limit(limit_per_category * 2)
        .all()
    ):
        _add("issues", SearchResultItem(
            entity_type="issue",
            entity_id=str(risk.id),
            project_id=risk.project_id,
            project_name=proj_map.get(risk.project_id, "Project"),
            title=risk.title,
            subtitle=f"Risk ({risk.severity})",
            snippet=(risk.description or "")[:140],
            route=f"/projects/{risk.project_id}?tab=risks",
            badge=risk.severity,
        ))

    # 8. Evidence Claims
    for ev in (
        db.query(Evidence)
        .filter(
            Evidence.project_id.in_(allowed_ids),
            (Evidence.claim_text.ilike(like_pat)) | (Evidence.source_snippet.ilike(like_pat)),
        )
        .limit(limit_per_category * 2)
        .all()
    ):
        _add("evidence", SearchResultItem(
            entity_type="evidence",
            entity_id=str(ev.id),
            project_id=ev.project_id,
            project_name=proj_map.get(ev.project_id, "Project"),
            title=ev.claim_text[:100],
            subtitle=ev.quality_label,
            snippet=(ev.source_snippet or "")[:140],
            route=f"/evidence?projectId={ev.project_id}&evidenceId={ev.id}",
            badge=ev.verification_status,
        ))

    # 9. Handover Continuation & Project Tasks
    for act in (
        db.query(ContinuationActionItem)
        .filter(
            ContinuationActionItem.project_id.in_(allowed_ids),
            (ContinuationActionItem.title.ilike(like_pat)) | (ContinuationActionItem.description.ilike(like_pat)),
        )
        .limit(limit_per_category * 2)
        .all()
    ):
        _add("tasks", SearchResultItem(
            entity_type="task",
            entity_id=str(act.id),
            project_id=act.project_id,
            project_name=proj_map.get(act.project_id, "Project"),
            title=act.title,
            subtitle=f"Continuation • {act.phase}",
            snippet=(act.description or "")[:140],
            route=f"/incoming-workspace?projectId={act.project_id}",
            badge="Completed" if act.is_completed else act.priority,
        ))

    for task in (
        db.query(Task)
        .filter(
            Task.project_id.in_(allowed_ids),
            (Task.title.ilike(like_pat)) | (Task.description.ilike(like_pat)),
        )
        .limit(limit_per_category * 2)
        .all()
    ):
        _add("tasks", SearchResultItem(
            entity_type="task",
            entity_id=f"task-{task.id}",
            project_id=task.project_id,
            project_name=proj_map.get(task.project_id, "Project"),
            title=task.title,
            subtitle=f"Blueprint ({task.owner or 'Unassigned'})",
            snippet=(task.description or "")[:140],
            route=f"/tasks?projectId={task.project_id}",
            badge=task.status,
        ))

    return GlobalSearchResponse(
        query=query_str,
        total=len(flat),
        categories=categories,
        results=flat,
    )
