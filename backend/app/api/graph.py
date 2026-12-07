import math
from typing import List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.core.dependencies import get_current_user, check_project_access
from app.models.all_models import (
    Project, Task, Decision, Risk, Dependency, Document, User, ExtractedKnowledge,
    EmployeeProfile, EmployeeHandover, SourceConnection, APIEndpointRecord,
    DatabaseSchemaRecord, BugDebtItem, KnowledgeGapItem, CommitRecord
)
from app.schemas.all_schemas import KnowledgeGraphResponse, GraphNode, GraphEdge, GraphNodeData

router = APIRouter(tags=["Knowledge Graph"])

@router.get("/projects/{project_id}/graph", response_model=KnowledgeGraphResponse)
def get_project_knowledge_graph(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = check_project_access(project_id, current_user, db)

    nodes: List[GraphNode] = []
    edges: List[GraphEdge] = []
    node_id_set = set()

    # 1. Project Center Node
    root_id = f"proj_{project.id}"
    nodes.append(GraphNode(
        id=root_id,
        type="project",
        data=GraphNodeData(
            label=project.name,
            type="project",
            status=project.status,
            details=project.description or "Root Project"
        ),
        position={"x": 500, "y": 300}
    ))
    node_id_set.add(root_id)

    # 2. Key Employee / Person Nodes
    tasks = db.query(Task).filter(Task.project_id == project.id).all()
    db_employees = db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project.id).all()
    person_nodes = []
    
    if db_employees:
        for i, emp in enumerate(db_employees):
            p_id = f"emp_{emp.id}"
            x = 150 + i * 220
            y = 100
            nodes.append(GraphNode(
                id=p_id,
                type="person",
                data=GraphNodeData(
                    label=emp.name,
                    type="person",
                    status=emp.handover_status,
                    details=f"{emp.role_title} ({emp.department})"
                ),
                position={"x": x, "y": y}
            ))
            node_id_set.add(p_id)
            edges.append(GraphEdge(
                id=f"e_{p_id}_{root_id}",
                source=p_id,
                target=root_id,
                label=f"Role: {emp.role_title}"
            ))
            person_nodes.append((emp.name, p_id))
    else:
        persons = set()
        for t in tasks:
            if t.owner and t.owner not in ["Unknown", "Unassigned", "Incoming Engineer"]:
                persons.add(t.owner)

        if not persons and project.owner:
            persons.add(project.owner.name)

        for i, p_name in enumerate(list(persons)):
            p_id = f"person_{i}"
            x = 200 + i * 220
            y = 120
            nodes.append(GraphNode(
                id=p_id,
                type="person",
                data=GraphNodeData(
                    label=p_name,
                    type="person",
                    details=f"Team Member / Contributor on {project.name}"
                ),
                position={"x": x, "y": y}
            ))
            node_id_set.add(p_id)
            edges.append(GraphEdge(
                id=f"e_{p_id}_{root_id}",
                source=p_id,
                target=root_id,
                label="Contributes to"
            ))
            person_nodes.append((p_name, p_id))

    # 3. Technical Component Nodes from Overview
    overview_entry = db.query(ExtractedKnowledge).filter(
        ExtractedKnowledge.project_id == project.id,
        ExtractedKnowledge.category == "overview"
    ).first()
    components = []
    if overview_entry and isinstance(overview_entry.structured_content, dict):
        components = overview_entry.structured_content.get("important_technical_components", [])

    for i, comp in enumerate(components[:4]):
        c_id = f"comp_{i}"
        angle = (i * (2 * math.pi / 4))
        x = 500 + int(320 * math.cos(angle))
        y = 300 + int(180 * math.sin(angle))
        nodes.append(GraphNode(
            id=c_id,
            type="component",
            data=GraphNodeData(
                label=comp,
                type="component",
                details="Core Architecture Subsystem"
            ),
            position={"x": x, "y": y}
        ))
        node_id_set.add(c_id)
        edges.append(GraphEdge(
            id=f"e_{root_id}_{c_id}",
            source=root_id,
            target=c_id,
            label="Component"
        ))

    # 4. Task Nodes & Connect to Owners and Components
    for i, t in enumerate(tasks[:8]):
        t_id = f"task_{t.id}"
        x = 100 + (i % 4) * 260
        y = 480 + (i // 4) * 160
        nodes.append(GraphNode(
            id=t_id,
            type="task",
            data=GraphNodeData(
                label=t.title,
                type="task",
                status=t.status,
                priority=t.priority,
                details=t.description,
                evidence=t.source_reference
            ),
            position={"x": x, "y": y}
        ))
        node_id_set.add(t_id)

        # Connect task to person if owner matches
        matched_person = False
        for p_name, p_node_id in person_nodes:
            if t.owner and p_name.lower().split()[0] in t.owner.lower():
                edges.append(GraphEdge(
                    id=f"e_{p_node_id}_{t_id}",
                    source=p_node_id,
                    target=t_id,
                    label="Assigned to"
                ))
                matched_person = True
                break
        if not matched_person:
            edges.append(GraphEdge(
                id=f"e_{root_id}_{t_id}",
                source=root_id,
                target=t_id,
                label="Task"
            ))

    # 5. API Endpoint Nodes (from APIEndpointRecord)
    db_apis = db.query(APIEndpointRecord).filter(APIEndpointRecord.project_id == project.id).all()
    for i, api in enumerate(db_apis[:12]):
        api_id = f"api_{api.id}"
        x = 320 + (i % 4) * 190
        y = 640 + (i // 4) * 110
        nodes.append(GraphNode(
            id=api_id,
            type="component",
            data=GraphNodeData(
                label=f"{api.method} {api.endpoint_path}",
                type="component",
                status=api.implementation_status,
                details=f"Module: {api.backend_module} | Auth: {api.permissions_required} | Coverage: {api.test_coverage_status}",
                evidence=api.source_reference
            ),
            position={"x": x, "y": y}
        ))
        node_id_set.add(api_id)
        if api.employee_id and f"emp_{api.employee_id}" in node_id_set:
            edges.append(GraphEdge(
                id=f"e_emp_{api.employee_id}_{api_id}",
                source=f"emp_{api.employee_id}",
                target=api_id,
                label=f"Implements ({api.implementation_status})",
                style={"stroke": "#10b981" if api.implementation_status == "COMPLETED" else "#f59e0b"}
            ))
        else:
            edges.append(GraphEdge(
                id=f"e_{root_id}_{api_id}",
                source=root_id,
                target=api_id,
                label="API Endpoint",
            ))

    # 5B. Database Schema Nodes (only when real tables/models exist)
    db_schemas = db.query(DatabaseSchemaRecord).filter(DatabaseSchemaRecord.project_id == project.id).all()
    for i, sc in enumerate(db_schemas[:10]):
        sc_id = f"schema_{sc.id}"
        x = 120 + (i % 4) * 190
        y = 820 + (i // 4) * 100
        nodes.append(GraphNode(
            id=sc_id,
            type="component",
            data=GraphNodeData(
                label=f"Table: {sc.table_name}",
                type="component",
                status="PENDING_MIGRATION" if sc.is_pending else "ACTIVE",
                details=f"Model {sc.model_name} ({len(sc.columns or [])} columns)",
                evidence=sc.migration_script or sc.description,
            ),
            position={"x": x, "y": y},
        ))
        node_id_set.add(sc_id)
        if sc.employee_id and f"emp_{sc.employee_id}" in node_id_set:
            edges.append(GraphEdge(
                id=f"e_emp_{sc.employee_id}_{sc_id}",
                source=f"emp_{sc.employee_id}",
                target=sc_id,
                label="Maintains Schema",
            ))
        else:
            edges.append(GraphEdge(
                id=f"e_{root_id}_{sc_id}",
                source=root_id,
                target=sc_id,
                label="Schema Model",
            ))

    # 5C. Source Repositories & Explicit Handover Direction Edges
    for sc in db.query(SourceConnection).filter(SourceConnection.project_id == project.id).all()[:5]:
        src_id = f"src_{sc.id}"
        nodes.append(GraphNode(
            id=src_id,
            type="component",
            data=GraphNodeData(
                label=sc.connection_name,
                type="component",
                status=sc.sync_status,
                details=f"{sc.source_type} ({sc.branch})",
                evidence=sc.repository_url,
            ),
            position={"x": 500, "y": 170},
        ))
        node_id_set.add(src_id)
        edges.append(GraphEdge(
            id=f"e_{src_id}_{root_id}",
            source=src_id,
            target=root_id,
            label="Ingests Into",
        ))

    for ho in db.query(EmployeeHandover).filter(EmployeeHandover.project_id == project.id).all():
        dep_n = f"emp_{ho.departing_employee_id}"
        suc_n = f"emp_{ho.successor_employee_id}" if ho.successor_employee_id else None
        if dep_n in node_id_set and suc_n and suc_n in node_id_set:
            edges.append(GraphEdge(
                id=f"e_ho_{ho.id}",
                source=dep_n,
                target=suc_n,
                label=f"Transfers To ({ho.status})",
                animated=True,
                style={"stroke": "#14b8a6", "strokeWidth": 2},
            ))

    # 6. Bug Debt & Knowledge Gap Nodes
    db_bugs = db.query(BugDebtItem).filter(BugDebtItem.project_id == project.id).all()
    for i, b in enumerate(db_bugs[:10]):
        b_id = f"bug_{b.id}"
        x = 760 + (i % 2) * 200
        y = 640 + (i // 2) * 110
        nodes.append(GraphNode(
            id=b_id,
            type="risk",
            data=GraphNodeData(
                label=f"[{b.issue_code}] {b.title[:28]}",
                type="risk",
                severity=b.severity,
                status=b.classification,
                details=b.description,
                evidence=b.evidence_snippet
            ),
            position={"x": x, "y": y}
        ))
        node_id_set.add(b_id)
        if b.employee_id and f"emp_{b.employee_id}" in node_id_set:
            edges.append(GraphEdge(
                id=f"e_emp_{b.employee_id}_{b_id}",
                source=f"emp_{b.employee_id}",
                target=b_id,
                label=f"Debt ({b.confidence_level or 'OBS'})",
                style={"stroke": "#ef4444", "strokeDasharray": "4 4"}
            ))
        else:
            edges.append(GraphEdge(
                id=f"e_{root_id}_{b_id}",
                source=root_id,
                target=b_id,
                label=b.classification,
            ))

    # 7. Risk Nodes
    risks = db.query(Risk).filter(Risk.project_id == project.id).all()
    for i, r in enumerate(risks[:6]):
        r_id = f"risk_{r.id}"
        x = 880
        y = 120 + i * 140
        sev_label = (r.severity or "medium").upper()
        nodes.append(GraphNode(
            id=r_id,
            type="risk",
            data=GraphNodeData(
                label=r.title,
                type="risk",
                severity=r.severity,
                details=r.description,
                evidence=r.suggested_resolution
            ),
            position={"x": x, "y": y}
        ))
        node_id_set.add(r_id)
        edges.append(GraphEdge(
            id=f"e_{root_id}_{r_id}",
            source=root_id,
            target=r_id,
            label=f"Risk ({sev_label})",
            style={"stroke": "#ef4444", "strokeDasharray": "5 5"}
        ))

    # 8. Decision & Document Nodes
    decisions = db.query(Decision).filter(Decision.project_id == project.id).all()
    for i, d in enumerate(decisions[:8]):
        d_id = f"dec_{d.id}"
        x = 80
        y = 260 + i * 120
        nodes.append(GraphNode(
            id=d_id,
            type="decision",
            data=GraphNodeData(
                label=d.title,
                type="decision",
                details=d.description,
                evidence=d.reasoning
            ),
            position={"x": x, "y": y}
        ))
        node_id_set.add(d_id)
        edges.append(GraphEdge(
            id=f"e_{d_id}_{root_id}",
            source=d_id,
            target=root_id,
            label="Documents / Decides"
        ))

    # 9. Explicit Dependencies
    deps = db.query(Dependency).filter(Dependency.project_id == project.id).all()
    for i, dep in enumerate(deps):
        src_id = None
        tgt_id = None
        for n in nodes:
            if not src_id and (dep.source_title.lower() in n.data.label.lower() or n.data.label.lower() in dep.source_title.lower()):
                src_id = n.id
            if not tgt_id and (dep.target_title.lower() in n.data.label.lower() or n.data.label.lower() in dep.target_title.lower()):
                tgt_id = n.id

        if src_id and tgt_id and src_id != tgt_id:
            edges.append(GraphEdge(
                id=f"e_dep_{i}_{src_id}_{tgt_id}",
                source=src_id,
                target=tgt_id,
                label="Depends on",
                animated=True,
                style={"stroke": "#06b6d4", "strokeWidth": 2}
            ))

    valid_edges = [e for e in edges if e.source in node_id_set and e.target in node_id_set]
    return KnowledgeGraphResponse(nodes=nodes, edges=valid_edges)

