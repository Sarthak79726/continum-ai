from typing import Optional, Dict, Any, Annotated
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.core.dependencies import get_current_user, check_project_access
from app.models.all_models import User, UserRole
from app.schemas.all_schemas import KnowledgeGraphResponse
from app.services.graph_builder import graph_builder

router = APIRouter(tags=["Knowledge Graph"])


@router.get("/projects/{project_id}/graph", response_model=KnowledgeGraphResponse)
def get_project_knowledge_graph(
    project_id: int,
    view: Annotated[str, Query(description="Graph view mode: overview, architecture, contributors, apis, database, risks, handover, timeline, all")] = "overview",
    contributor_id: Annotated[Optional[int], Query(description="Focus graph on a specific contributor employee_id")] = None,
    node_type: Annotated[Optional[str], Query(description="Filter by node type")] = None,
    severity: Annotated[Optional[str], Query(description="Filter by severity")] = None,
    confidence: Annotated[Optional[str], Query(description="Filter by confidence level")] = None,
    search: Annotated[Optional[str], Query(description="Text search filter across nodes")] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Returns view-scoped, evidence-grounded Knowledge Graph 2.0 topology for a project."""
    check_project_access(project_id, current_user, db)
    payload = graph_builder.get_graph_view(
        project_id=project_id,
        db=db,
        view=view,
        contributor_id=contributor_id,
        node_type=node_type,
        severity=severity,
        confidence=confidence,
        search=search,
    )
    return KnowledgeGraphResponse(**payload)


@router.post("/projects/{project_id}/graph/rebuild")
def rebuild_project_knowledge_graph(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """Explicitly rebuilds and persists the structured Knowledge Graph 2.0 model from project artifacts."""
    check_project_access(
        project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value, UserRole.TEAM_MEMBER.value],
    )
    stats = graph_builder.rebuild_project_graph(project_id, db)
    db.commit()
    return {"status": "success", "project_id": project_id, **stats}


@router.get("/projects/{project_id}/graph/nodes/{node_key}")
def get_graph_node_details(
    project_id: int,
    node_key: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """Lazy-loads detailed node inspection data, evidence citations, and neighborhood links."""
    check_project_access(project_id, current_user, db)
    try:
        return graph_builder.get_node_inspection_details(project_id, node_key, db)
    except ValueError as err:
        raise HTTPException(status_code=404, detail=str(err))
