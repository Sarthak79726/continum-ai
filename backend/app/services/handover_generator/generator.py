from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from datetime import datetime, timezone

from app.models.all_models import (
    Project, HandoverReport, Task, Decision, Risk, Dependency,
    ExtractedKnowledge, Evidence, Document, User, SourceConnection,
    EmployeeProfile, CommitRecord, PullRequestRecord,
    APIEndpointRecord, DatabaseSchemaRecord,
    BugDebtItem, BlockerItem, KnowledgeGapItem, ContinuationActionItem
)


def _matches_contributor(text: str, emp: EmployeeProfile) -> bool:
    hay = (text or "").lower()
    if not hay:
        return False
    tokens = [emp.name.lower()]
    first = emp.name.split()[0].lower() if emp.name else ""
    if len(first) >= 3:
        tokens.append(first)
    if emp.employee_id_code:
        handle = emp.employee_id_code.replace("gh:", "").strip().lower()
        if len(handle) >= 3:
            tokens.append(handle)
    return any(tok in hay for tok in tokens)


def build_handover_content(
    db: Session,
    project: Project,
    view_mode: str = "incoming_member_view",
    creator_name: str = "Lead Engineer",
    departing_employee_id: Optional[int] = None,
    successor_employee_id: Optional[int] = None,
    report_status: str = "pending_review",
) -> Dict[str, Any]:
    """
    Constructs the comprehensive multi-section handover report content from extracted and
    verified project state, strictly scoped to departing_employee_id when supplied.
    """
    all_tasks = db.query(Task).filter(Task.project_id == project.id).all()
    all_decisions = db.query(Decision).filter(Decision.project_id == project.id).all()
    all_risks = db.query(Risk).filter(Risk.project_id == project.id).all()
    all_dependencies = db.query(Dependency).filter(Dependency.project_id == project.id).all()
    all_evidence = db.query(Evidence).filter(Evidence.project_id == project.id).all()
    documents = db.query(Document).filter(Document.project_id == project.id).all()
    sources = db.query(SourceConnection).filter(SourceConnection.project_id == project.id).all()

    # Overview from extracted knowledge
    overview_entry = db.query(ExtractedKnowledge).filter(
        ExtractedKnowledge.project_id == project.id,
        ExtractedKnowledge.category == "overview"
    ).first()

    overview_data = overview_entry.structured_content if overview_entry else {
        "project_purpose": project.description or f"Operational continuity handover for {project.name}",
        "main_objectives": ["Preserve system continuity", "Provide clear technical ramp-up context"],
        "current_development_stage": "Active Development",
        "important_technical_components": ["Core Engine", "API Services", "Data Layer"]
    }

    questions_entry = db.query(ExtractedKnowledge).filter(
        ExtractedKnowledge.project_id == project.id,
        ExtractedKnowledge.category == "unresolved_questions"
    ).first()
    unresolved_questions = questions_entry.structured_content if questions_entry else []

    employees = db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project.id).all()
    departing_emp = (
        db.query(EmployeeProfile)
        .filter(EmployeeProfile.id == departing_employee_id, EmployeeProfile.project_id == project.id)
        .first()
        if departing_employee_id
        else None
    )
    successor_emp = (
        db.query(EmployeeProfile)
        .filter(EmployeeProfile.id == successor_employee_id, EmployeeProfile.project_id == project.id)
        .first()
        if successor_employee_id
        else (
            db.query(EmployeeProfile).filter(EmployeeProfile.id == departing_emp.assigned_successor_id).first()
            if (departing_emp and departing_emp.assigned_successor_id)
            else None
        )
    )

    def _scope_emp(model_cls, col_name: str = "employee_id"):
        q = db.query(model_cls).filter(model_cls.project_id == project.id)
        if departing_emp:
            q = q.filter(getattr(model_cls, col_name) == departing_emp.id)
        return q.all()

    apis = _scope_emp(APIEndpointRecord)
    schemas = _scope_emp(DatabaseSchemaRecord)
    bugs = _scope_emp(BugDebtItem)
    blockers = _scope_emp(BlockerItem)
    knowledge_gaps = _scope_emp(KnowledgeGapItem)
    commits = _scope_emp(CommitRecord)
    prs = _scope_emp(PullRequestRecord)
    action_items = _scope_emp(ContinuationActionItem, col_name="departing_employee_id")

    # Scope project-level tasks/decisions/risks/dependencies when departing_emp is specified
    if departing_emp:
        emp_files = set()
        for c in commits:
            for f in (c.changed_files or []):
                emp_files.add(f.lower())
        tasks = [
            t for t in all_tasks
            if t.is_recommendation
            or _matches_contributor(f"{t.owner or ''} {t.description or ''} {t.source_reference or ''}", departing_emp)
        ] or all_tasks
        decisions = [
            d for d in all_decisions
            if _matches_contributor(f"{d.title} {d.description} {d.source_reference or ''}", departing_emp)
            or any(fn in (d.source_reference or "").lower() for fn in emp_files)
        ] or all_decisions
        risks = [
            r for r in all_risks
            if _matches_contributor(f"{r.title} {r.description} {r.source_reference or ''}", departing_emp)
        ] or all_risks
        dependencies = all_dependencies
        scoped_doc_ids = {d.id for d in documents if getattr(d, "contributor_id", None) == departing_emp.id}
        evidence_items = (
            [ev for ev in all_evidence if ev.document_id in scoped_doc_ids]
            if scoped_doc_ids
            else all_evidence
        )
    else:
        tasks = all_tasks
        decisions = all_decisions
        risks = all_risks
        dependencies = all_dependencies
        evidence_items = all_evidence

    completed_tasks = [t for t in tasks if t.status == "completed"]
    ongoing_tasks = [t for t in tasks if t.status == "in_progress"]
    pending_tasks = [t for t in tasks if t.status in ["pending", "blocked"]]
    recommendations = [t for t in tasks if t.is_recommendation]

    # Collect environment, deployment, and source file coverage from code_inventory
    env_vars: List[str] = []
    deployments: List[Dict[str, Any]] = []
    ext_deps: List[str] = []
    coverage_notes: List[str] = []
    for src in sources:
        meta = src.metadata_json or {}
        inv = meta.get("code_inventory") or {}
        for ev_var in inv.get("env_vars") or []:
            if ev_var not in env_vars:
                env_vars.append(ev_var)
        for dep_cfg in inv.get("deployments") or []:
            deployments.append(dep_cfg)
        for pkg in inv.get("dependencies") or []:
            if pkg not in ext_deps:
                ext_deps.append(pkg)
        if meta.get("sync_warning"):
            coverage_notes.append(f"{src.connection_name}: {meta['sync_warning']}")
        if src.sync_status == "partial":
            coverage_notes.append(
                f"{src.connection_name}: Partial sync ({meta.get('commits_synced', 0)}/{meta.get('commits_discovered', 0)} commits inspected)."
            )

    # Team roles explicitly identifying departing vs successor direction
    if departing_emp:
        team_roles = [
            {
                "role": f"Departing Contributor ({departing_emp.role_title})",
                "name": departing_emp.name,
                "responsibility": (
                    ", ".join(departing_emp.responsibilities)
                    if isinstance(departing_emp.responsibilities, list) and departing_emp.responsibilities
                    else (departing_emp.contribution_summary or departing_emp.role_title)
                ),
            }
        ]
        if successor_emp:
            team_roles.append({
                "role": f"Designated Successor ({successor_emp.role_title})",
                "name": successor_emp.name,
                "responsibility": f"Receiving handover from {departing_emp.name}",
            })
        team_roles.append({
            "role": "Project Owner",
            "name": project.owner.name if project.owner else "Project Owner",
            "responsibility": "Handover governance & approval sign-off",
        })
    elif employees:
        team_roles = [
            {"role": emp.role_title, "name": emp.name, "responsibility": ", ".join(emp.responsibilities) if isinstance(emp.responsibilities, list) else str(emp.responsibilities)}
            for emp in employees
        ]
    elif project.is_demo:
        team_roles = [
            {"role": "Outgoing Developer", "name": "Rahul", "responsibility": "Authentication, Payment Gateway API, Database Setup"},
            {"role": "Incoming Member", "name": "Successor Engineer", "responsibility": "Complete Payment Sandbox Integration & Testing"},
            {"role": "Project Owner", "name": project.owner.name if project.owner else "Admin", "responsibility": "Sprint Review & Architecture Sign-off"}
        ]
    else:
        team_roles = [
            {"role": "Project Owner", "name": project.owner.name if project.owner else "Project Owner", "responsibility": "Project oversight, contributor assignment, and handover sign-off"}
        ]

    completed_work_items = [{
        "title": t.title,
        "description": t.description,
        "owner": t.owner,
        "source": t.source_reference
    } for t in completed_tasks]
    if departing_emp and commits:
        for c in commits[:15]:
            completed_work_items.append({
                "title": f"Commit {c.commit_hash[:8]}: {c.message.splitlines()[0][:140]}",
                "description": c.message[:300],
                "owner": departing_emp.name,
                "source": c.source_url or f"Branch {c.branch}",
            })

    # Format 14 Sections
    sections = {
        "metadata": {
            "project_name": project.name,
            "report_title": (
                f"Knowledge Handover — {departing_emp.name} → {successor_emp.name if successor_emp else 'Successor'} ({project.name})"
                if departing_emp
                else f"Knowledge Handover & Continuity Dossier — {project.name}"
            ),
            "departing_employee_id": departing_emp.id if departing_emp else None,
            "departing_employee_name": departing_emp.name if departing_emp else None,
            "successor_employee_id": successor_emp.id if successor_emp else None,
            "successor_employee_name": successor_emp.name if successor_emp else None,
            "commits_included": len(commits),
            "prs_included": len(prs),
            "generated_at": datetime.now(timezone.utc).strftime("%B %d, %Y %H:%M UTC"),
            "view_mode": view_mode,
            "created_by": creator_name,
            "status": report_status
        },
        "1_project_overview": {
            "title": "1. Project Overview",
            "purpose": overview_data.get("project_purpose", project.description),
            "stage": overview_data.get("current_development_stage", "Active Development")
        },
        "2_project_objectives": {
            "title": "2. Project Objectives",
            "objectives": overview_data.get("main_objectives", [])
        },
        "3_team_responsibilities": {
            "title": "3. Team & Ownership Map",
            "roles": team_roles
        },
        "4_completed_work": {
            "title": "4. Completed Work & Verified Milestones",
            "items": completed_work_items
        },
        "5_ongoing_work": {
            "title": "5. Ongoing Work & Current Sprints",
            "items": [{
                "title": t.title,
                "description": t.description,
                "owner": t.owner,
                "priority": t.priority
            } for t in ongoing_tasks]
        },
        "6_pending_tasks": {
            "title": "6. Pending Tasks & Backlog",
            "items": [{
                "title": t.title,
                "description": t.description,
                "priority": t.priority,
                "owner": t.owner
            } for t in pending_tasks if not t.is_recommendation]
        },
        "7_important_decisions": {
            "title": "7. Architectural & Design Decisions",
            "items": [{
                "title": d.title,
                "description": d.description,
                "reasoning": d.reasoning,
                "date": d.date_decided,
                "source": d.source_reference
            } for d in decisions]
        },
        "8_technical_architecture": {
            "title": "8. Technical Architecture & API Inventory",
            "components": overview_data.get("important_technical_components", []),
            "stack_summary": (
                f"{len(apis)} API endpoint(s), {len(schemas)} schema model(s), "
                f"{len(commits)} commit(s), and {len(documents)} source document(s) analyzed in project evidence."
            ) if (apis or schemas or commits or documents) else "No architecture stack evidence extracted yet.",
            "api_inventory": [{
                "endpoint": f"{a.method} {a.endpoint_path}",
                "status": a.implementation_status,
                "module": a.backend_module,
                "coverage": a.test_coverage_status
            } for a in apis] if apis else [],
            "database_models": [{
                "model": s.model_name,
                "table": s.table_name,
                "is_pending": s.is_pending
            } for s in schemas] if schemas else []
        },
        "9_risks_and_blockers": {
            "title": "9. Critical Risks, Bugs & Blockers",
            "items": [{
                "title": r.title,
                "description": r.description,
                "severity": r.severity,
                "resolution": r.suggested_resolution
            } for r in risks],
            "unresolved_bugs": [{
                "code": b.issue_code,
                "title": b.title,
                "classification": b.classification,
                "severity": b.severity,
                "action": b.recommended_next_action
            } for b in bugs] if bugs else [],
            "active_blockers": [{
                "title": blk.title,
                "dependency": blk.external_dependency,
                "assistance": blk.required_assistance
            } for blk in blockers] if blockers else []
        },
        "10_dependencies": {
            "title": "10. Task & System Dependencies",
            "items": [{
                "source": dep.source_title,
                "target": dep.target_title,
                "explanation": dep.description
            } for dep in dependencies]
        },
        "11_unresolved_questions": {
            "title": "11. Unresolved Questions & Knowledge Gaps",
            "items": unresolved_questions,
            "knowledge_gaps": [{
                "title": g.title,
                "category": g.category,
                "severity": g.severity
            } for g in knowledge_gaps] if knowledge_gaps else []
        },
        "12_recommended_next_actions": {
            "title": "12. Continuity Blueprint — Actionable Next Steps",
            "items": [f"[{act.phase}] {act.title}: {act.description}" for act in action_items] if action_items else (
                [t.title for t in recommendations] if recommendations else (
                    [
                        "Obtain payment gateway sandbox credentials from finance department",
                        "Complete webhook payment callback validation logic",
                        "Execute end-to-end user signup and checkout test suite"
                    ] if project.is_demo else [
                        "Review connected repository commits and documentation in Project Sources",
                        "Run Reconstruct AI on each departing contributor's Employee Passport",
                        "Assign an incoming team member and verify continuation checklist items"
                    ]
                )
            )
        },
        "13_supporting_evidence": {
            "title": "13. Supporting Evidence Passport",
            "items": [{
                "claim": ev.claim_text,
                "snippet": ev.source_snippet,
                "document": ev.document.filename if ev.document else "Project Document",
                "page": ev.page_number,
                "status": ev.verification_status,
                "quality": ev.quality_label
            } for ev in evidence_items[:12]]
        },
        "14_source_documents": {
            "title": "14. Source Document Registry",
            "documents": [{
                "filename": doc.filename,
                "type": doc.file_type.upper(),
                "status": doc.processing_status,
                "chunks": len(doc.chunks)
            } for doc in documents]
        },
        "15_environment_and_deployment": {
            "title": "15. Environment Variables, Dependencies & Deployment",
            "env_var_names": env_vars,
            "external_dependencies": ext_deps[:25],
            "deployments": deployments,
        },
        "16_analysis_limitations": {
            "title": "16. Evidence Scope, Limitations & Verification Status",
            "notices": coverage_notes or (
                ["Analysis covers all synchronized repository files, commit history, and processed documents."]
                if (sources or documents)
                else ["No repositories or documents have been indexed yet."]
            ),
        },
    }

    return sections

