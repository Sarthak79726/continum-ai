from typing import Dict, Any, List
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.database.session import get_db
from app.core.dependencies import get_current_user, check_project_access, is_demo_account
from app.models.all_models import (
    Project, Document, Task, Decision, Risk, HandoverReport, AuditLog, User, UserRole, ProjectMembership,
    SourceConnection, EmployeeProfile, CommitRecord, APIEndpointRecord, KnowledgeGraphNode,
    BugDebtItem, BlockerItem, KnowledgeGapItem, EmployeeHandover, Evidence,
    BugClassification, HandoverLifecycleStatus, ReportStatus,
)
from app.schemas.all_schemas import DashboardStats

router = APIRouter(tags=["Analytics & Dashboard"])


@router.get("/analytics", response_model=DashboardStats)
def get_dashboard_analytics(
    project_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if project_id is not None:
        proj = check_project_access(project_id, current_user, db)
        projects = [proj]
        proj_ids = [proj.id]
    elif current_user.role == UserRole.ADMIN.value and not is_demo_account(current_user):
        projects = db.query(Project).all()
        proj_ids = [p.id for p in projects]
    else:
        member_proj_ids = [
            m[0] for m in db.query(ProjectMembership.project_id).filter(ProjectMembership.user_id == current_user.id).all()
        ]
        projects = db.query(Project).filter(
            (Project.owner_id == current_user.id) | (Project.id.in_(member_proj_ids))
        ).all()
        proj_ids = [p.id for p in projects]

    if not proj_ids:
        return DashboardStats(
            total_projects=0,
            documents_processed=0,
            completed_tasks=0,
            pending_tasks=0,
            in_progress_tasks=0,
            identified_risks=0,
            handover_reports=0,
            pending_reviews=0,
            readiness_formula="Calculated from completed handover checklists and approved handover reports (requires at least one active handover).",
            coverage_formula="Percentage of extracted claims marked VERIFIED in Evidence Passport.",
            task_completion_distribution=[
                {"name": "Completed", "value": 0, "color": "#10b981"},
                {"name": "In Progress", "value": 0, "color": "#06b6d4"},
                {"name": "Pending", "value": 0, "color": "#f59e0b"},
            ],
            risk_severity_distribution=[
                {"severity": "Critical", "count": 0},
                {"severity": "High", "count": 0},
                {"severity": "Medium", "count": 0},
                {"severity": "Low", "count": 0},
            ],
        )

    active_projects = sum(1 for p in projects if (p.status or "active").lower() == "active")

    # Fetch all standalone scalar counts in ONE SQL roundtrip to minimize Neon PostgreSQL RTT
    counts_row = db.execute(
        select(
            select(func.count(SourceConnection.id))
            .where(SourceConnection.project_id.in_(proj_ids), SourceConnection.source_type == "github")
            .scalar_subquery()
            .label("connected_repos"),
            select(func.count(EmployeeProfile.id))
            .where(EmployeeProfile.project_id.in_(proj_ids))
            .scalar_subquery()
            .label("contributors"),
            select(func.count(Document.id))
            .where(Document.project_id.in_(proj_ids), Document.processing_status == "processed")
            .scalar_subquery()
            .label("total_docs"),
            select(func.count(CommitRecord.id))
            .where(CommitRecord.project_id.in_(proj_ids))
            .scalar_subquery()
            .label("synced_commits"),
            select(func.count(APIEndpointRecord.id))
            .where(APIEndpointRecord.project_id.in_(proj_ids))
            .scalar_subquery()
            .label("extracted_apis"),
            select(func.count(KnowledgeGraphNode.id))
            .where(
                KnowledgeGraphNode.project_id.in_(proj_ids),
                KnowledgeGraphNode.node_type.in_(["component", "service", "module"]),
            )
            .scalar_subquery()
            .label("identified_components"),
            select(func.count(BlockerItem.id))
            .where(BlockerItem.project_id.in_(proj_ids), BlockerItem.status != "resolved")
            .scalar_subquery()
            .label("active_blockers"),
            select(func.count(KnowledgeGapItem.id))
            .where(KnowledgeGapItem.project_id.in_(proj_ids))
            .scalar_subquery()
            .label("knowledge_gaps"),
        )
    ).one()
    connected_repos = int(counts_row.connected_repos or 0)
    contributors = int(counts_row.contributors or 0)
    total_docs = int(counts_row.total_docs or 0)
    synced_commits = int(counts_row.synced_commits or 0)
    extracted_apis = int(counts_row.extracted_apis or 0)
    identified_components = int(counts_row.identified_components or 0)
    active_blockers = int(counts_row.active_blockers or 0)
    knowledge_gaps = int(counts_row.knowledge_gaps or 0)

    bug_counts = {
        cls_val: int(cnt)
        for cls_val, cnt in db.query(BugDebtItem.classification, func.count(BugDebtItem.id))
        .filter(BugDebtItem.project_id.in_(proj_ids))
        .group_by(BugDebtItem.classification)
        .all()
    }
    confirmed_bugs = bug_counts.get(BugClassification.CONFIRMED_UNRESOLVED.value, 0)

    # SQL GROUP BY aggregations to prevent N+1 / full-table Python scans
    task_counts = {
        status_val: cnt
        for status_val, cnt in db.query(Task.status, func.count(Task.id))
        .filter(Task.project_id.in_(proj_ids))
        .group_by(Task.status)
        .all()
    }
    completed_tasks = int(task_counts.get("completed", 0))
    in_prog_tasks = int(task_counts.get("in_progress", 0))
    pending_tasks = int(task_counts.get("pending", 0)) + int(task_counts.get("blocked", 0))

    risk_counts = {
        (sev or "medium").lower(): int(cnt)
        for sev, cnt in db.query(Risk.severity, func.count(Risk.id))
        .filter(Risk.project_id.in_(proj_ids))
        .group_by(Risk.severity)
        .all()
    }
    total_risks = sum(risk_counts.values())
    crit_count = risk_counts.get("critical", 0)
    high_count = risk_counts.get("high", 0)
    med_count = risk_counts.get("medium", 0)
    low_count = risk_counts.get("low", 0)
    potential_risks = (
        total_risks
        + bug_counts.get(BugClassification.POTENTIAL_BUG.value, 0)
        + bug_counts.get(BugClassification.TECH_DEBT.value, 0)
    )

    report_counts = {
        st: int(cnt)
        for st, cnt in db.query(HandoverReport.status, func.count(HandoverReport.id))
        .filter(HandoverReport.project_id.in_(proj_ids))
        .group_by(HandoverReport.status)
        .all()
    }
    total_reports = sum(report_counts.values())
    pending_revs = report_counts.get(ReportStatus.PENDING_REVIEW.value, 0)
    approved_reports = report_counts.get(ReportStatus.APPROVED.value, 0)

    handover_counts = {
        st: int(cnt)
        for st, cnt in db.query(EmployeeHandover.status, func.count(EmployeeHandover.id))
        .filter(EmployeeHandover.project_id.in_(proj_ids))
        .group_by(EmployeeHandover.status)
        .all()
    }
    completed_handovers = handover_counts.get(HandoverLifecycleStatus.COMPLETED.value, 0)
    total_handovers = sum(handover_counts.values())
    pending_handovers = max(0, total_handovers - completed_handovers)

    # Evidence coverage (real formula: verified / total evidence claims)
    ev_counts = {
        st: int(cnt)
        for st, cnt in db.query(Evidence.verification_status, func.count(Evidence.id))
        .filter(Evidence.project_id.in_(proj_ids))
        .group_by(Evidence.verification_status)
        .all()
    }
    total_ev = sum(ev_counts.values())
    verified_ev = ev_counts.get("VERIFIED", 0)
    evidence_coverage_pct = round((verified_ev / total_ev) * 100, 1) if total_ev > 0 else 0.0

    # Handover readiness (real formula: average of completed handover ratio & approved report ratio)
    if total_handovers > 0:
        h_ratio = completed_handovers / total_handovers
        r_ratio = (approved_reports / total_reports) if total_reports > 0 else 0.0
        handover_readiness_pct = round(((h_ratio * 0.6) + (r_ratio * 0.4)) * 100, 1)
    else:
        handover_readiness_pct = 0.0

    # Batch project document/task counts for recent projects (no N+1)
    doc_counts_by_proj = dict(
        db.query(Document.project_id, func.count(Document.id))
        .filter(Document.project_id.in_(proj_ids))
        .group_by(Document.project_id)
        .all()
    )
    task_counts_by_proj = dict(
        db.query(Task.project_id, func.count(Task.id))
        .filter(Task.project_id.in_(proj_ids))
        .group_by(Task.project_id)
        .all()
    )

    recent_projects_data = [
        {
            "id": p.id,
            "name": p.name,
            "status": p.status,
            "is_demo": p.is_demo,
            "created_at": p.created_at.strftime("%Y-%m-%d") if p.created_at else "",
            "doc_count": int(doc_counts_by_proj.get(p.id, 0)),
            "task_count": int(task_counts_by_proj.get(p.id, 0)),
        }
        for p in sorted(projects, key=lambda x: x.created_at or 0, reverse=True)[:5]
    ]

    proj_name_map = {p.id: p.name for p in projects}
    docs = (
        db.query(Document)
        .filter(Document.project_id.in_(proj_ids))
        .order_by(Document.created_at.desc())
        .limit(5)
        .all()
    )
    recent_docs_data = [
        {
            "id": d.id,
            "project_id": d.project_id,
            "filename": d.filename,
            "file_type": (d.file_type or "").upper(),
            "status": d.processing_status,
            "project_name": proj_name_map.get(d.project_id, "Project"),
            "created_at": d.created_at.strftime("%Y-%m-%d %H:%M") if d.created_at else "",
        }
        for d in docs
    ]

    pending_reports = (
        db.query(HandoverReport)
        .options(selectinload(HandoverReport.creator))
        .filter(HandoverReport.project_id.in_(proj_ids), HandoverReport.status == ReportStatus.PENDING_REVIEW.value)
        .order_by(HandoverReport.created_at.desc())
        .limit(5)
        .all()
    )
    pending_revs_data = [
        {
            "id": r.id,
            "project_id": r.project_id,
            "title": r.title,
            "project_name": proj_name_map.get(r.project_id, "Project"),
            "created_by": r.creator.name if r.creator else "Unknown",
            "created_at": r.created_at.strftime("%Y-%m-%d") if r.created_at else "",
        }
        for r in pending_reports
    ]

    audits = (
        db.query(AuditLog)
        .filter(AuditLog.project_id.in_(proj_ids))
        .order_by(AuditLog.created_at.desc())
        .limit(10)
        .all()
    )
    timeline_data = [
        {
            "id": a.id,
            "project_id": a.project_id,
            "action": (a.action or "").replace("_", " ").title(),
            "details": a.details,
            "created_at": a.created_at.strftime("%b %d, %H:%M") if a.created_at else "",
        }
        for a in audits
    ]

    # Recent sync status
    recent_sources = (
        db.query(SourceConnection)
        .filter(SourceConnection.project_id.in_(proj_ids))
        .order_by(SourceConnection.last_synced_at.desc(), SourceConnection.id.desc())
        .limit(5)
        .all()
    )
    recent_syncs_data = [
        {
            "id": s.id,
            "project_id": s.project_id,
            "project_name": proj_name_map.get(s.project_id, "Project"),
            "name": s.connection_name,
            "source_type": s.source_type,
            "sync_status": s.sync_status,
            "last_synced_at": s.last_synced_at.isoformat() if s.last_synced_at else None,
        }
        for s in recent_sources
    ]

    # Upcoming handovers
    upcoming_h_rows = (
        db.query(EmployeeHandover)
        .options(selectinload(EmployeeHandover.departing_employee), selectinload(EmployeeHandover.successor_employee))
        .filter(
            EmployeeHandover.project_id.in_(proj_ids),
            EmployeeHandover.status != HandoverLifecycleStatus.COMPLETED.value,
        )
        .order_by(EmployeeHandover.updated_at.desc())
        .limit(5)
        .all()
    )
    upcoming_handovers_data = [
        {
            "id": h.id,
            "project_id": h.project_id,
            "project_name": proj_name_map.get(h.project_id, "Project"),
            "departing_employee_id": h.departing_employee_id,
            "departing_name": h.departing_employee.name if h.departing_employee else f"Employee #{h.departing_employee_id}",
            "successor_name": h.successor_employee.name if h.successor_employee else "Unassigned",
            "status": h.status,
        }
        for h in upcoming_h_rows
    ]

    # High priority risks
    high_risk_rows = (
        db.query(Risk)
        .filter(Risk.project_id.in_(proj_ids), Risk.severity.in_(["critical", "high"]))
        .order_by(Risk.id.desc())
        .limit(5)
        .all()
    )
    high_risks_data = [
        {
            "id": rk.id,
            "project_id": rk.project_id,
            "project_name": proj_name_map.get(rk.project_id, "Project"),
            "title": rk.title,
            "severity": rk.severity,
            "status": rk.status,
        }
        for rk in high_risk_rows
    ]

    # Contributor knowledge concentration (commit share)
    commit_by_emp = dict(
        db.query(CommitRecord.employee_id, func.count(CommitRecord.id))
        .filter(CommitRecord.project_id.in_(proj_ids))
        .group_by(CommitRecord.employee_id)
        .all()
    )
    emps = db.query(EmployeeProfile).filter(EmployeeProfile.project_id.in_(proj_ids)).all()
    emp_concentration = []
    for emp in emps:
        c_cnt = int(commit_by_emp.get(emp.id, 0))
        share_pct = round((c_cnt / synced_commits) * 100, 1) if synced_commits > 0 else 0.0
        emp_concentration.append({
            "employee_id": emp.id,
            "project_id": emp.project_id,
            "name": emp.name,
            "role_title": emp.role_title,
            "commits": c_cnt,
            "commit_share_pct": share_pct,
        })
    emp_concentration.sort(key=lambda x: x["commits"], reverse=True)

    # Recent architectural changes (Architecture / Dependency decisions + graph component updates)
    arch_changes = [
        {
            "id": d.id,
            "project_id": d.project_id,
            "title": d.title,
            "source_reference": d.source_reference,
            "date": d.date_decided or (d.created_at.strftime("%Y-%m-%d") if d.created_at else ""),
        }
        for d in db.query(Decision)
        .filter(Decision.project_id.in_(proj_ids))
        .order_by(Decision.id.desc())
        .limit(5)
        .all()
    ]

    return DashboardStats(
        total_projects=len(projects),
        active_projects=active_projects,
        connected_repos=int(connected_repos),
        contributors=int(contributors),
        documents_processed=int(total_docs),
        synced_commits=int(synced_commits),
        extracted_apis=int(extracted_apis),
        identified_components=int(identified_components),
        confirmed_bugs=int(confirmed_bugs),
        potential_risks=int(potential_risks),
        active_blockers=int(active_blockers),
        knowledge_gaps=int(knowledge_gaps),
        pending_handovers=int(pending_handovers),
        completed_handovers=int(completed_handovers),
        handover_readiness_pct=handover_readiness_pct,
        evidence_coverage_pct=evidence_coverage_pct,
        readiness_formula=f"60% Completed Handovers ({completed_handovers}/{total_handovers}) + 40% Approved Dossiers ({approved_reports}/{total_reports})",
        coverage_formula=f"VERIFIED claims ({verified_ev}) / Total evidence claims ({total_ev})",
        completed_tasks=completed_tasks,
        pending_tasks=pending_tasks,
        in_progress_tasks=in_prog_tasks,
        identified_risks=total_risks,
        handover_reports=total_reports,
        pending_reviews=pending_revs,
        recent_projects=recent_projects_data,
        recent_documents=recent_docs_data,
        pending_review_reports=pending_revs_data,
        activity_timeline=timeline_data,
        task_completion_distribution=[
            {"name": "Completed", "value": completed_tasks, "color": "#10b981"},
            {"name": "In Progress", "value": in_prog_tasks, "color": "#06b6d4"},
            {"name": "Pending", "value": pending_tasks, "color": "#f59e0b"},
        ],
        risk_severity_distribution=[
            {"severity": "Critical", "count": crit_count},
            {"severity": "High", "count": high_count},
            {"severity": "Medium", "count": med_count},
            {"severity": "Low", "count": low_count},
        ],
        recent_synchronizations=recent_syncs_data,
        upcoming_handovers=upcoming_handovers_data,
        high_priority_risks=high_risks_data,
        contributor_concentration=emp_concentration[:6],
        recent_architecture_changes=arch_changes,
    )

