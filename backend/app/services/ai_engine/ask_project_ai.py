from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session

from app.models.all_models import (
    APIEndpointRecord,
    BugDebtItem,
    CommitRecord,
    ContinuationActionItem,
    DatabaseSchemaRecord,
    Decision,
    EmployeeProfile,
    Project,
    PullRequestRecord,
    Task,
)
from app.services.vector_store.chroma_service import vector_store


class AskProjectAIService:
    """
    Project-aware conversational RAG assistant that answers continuity and handover
    questions grounded strictly in authorized project records, commits, pull requests,
    schemas, and indexed document chunks.
    """

    def answer_question(
        self,
        project_id: int,
        question: str,
        role_scope: str,
        employee_id: Optional[int],
        db: Session,
    ) -> Dict[str, Any]:
        q_lower = (question or "").lower()
        project = db.query(Project).filter(Project.id == project_id).first()
        is_demo = bool(project and project.is_demo)

        target_emp = None
        if employee_id:
            target_emp = (
                db.query(EmployeeProfile)
                .filter(EmployeeProfile.id == employee_id, EmployeeProfile.project_id == project_id)
                .first()
            )
        if not target_emp:
            target_emp = (
                db.query(EmployeeProfile)
                .filter(EmployeeProfile.project_id == project_id)
                .order_by(EmployeeProfile.id.asc())
                .first()
            )

        citations: List[Dict[str, Any]] = []
        missing_notice: Optional[str] = None
        follow_ups: List[str] = [
            "What APIs or modules are documented in this project?",
            "Which bugs or technical debt items need attention?",
            "What tasks are on the continuation checklist?",
        ]

        # 1. Contributor / Previous Developer Work Summary
        if any(k in q_lower for k in ["working on", "work on", "previous developer", "contributed", "commits", "rahul"]):
            if not target_emp:
                return {
                    "answer": (
                        "No contributor or employee profiles have been imported for this project yet. "
                        "Connect a repository in Project Sources or create an employee profile first."
                    ),
                    "confidence": "INSUFFICIENT_EVIDENCE",
                    "citations": [],
                    "missing_evidence_notice": "Zero EmployeeProfile records exist for this project.",
                    "contradictions_noted": None,
                    "recommended_follow_ups": follow_ups,
                }

            commits = (
                db.query(CommitRecord)
                .filter(CommitRecord.project_id == project_id, CommitRecord.employee_id == target_emp.id)
                .order_by(CommitRecord.timestamp.desc())
                .all()
            )
            prs = (
                db.query(PullRequestRecord)
                .filter(PullRequestRecord.project_id == project_id, PullRequestRecord.employee_id == target_emp.id)
                .all()
            )

            if not commits and not prs and not is_demo:
                return {
                    "answer": (
                        f"Contributor profile **{target_emp.name}** ({target_emp.role_title}) currently has "
                        "0 synced commits and 0 pull requests recorded in this project."
                    ),
                    "confidence": "INSUFFICIENT_EVIDENCE",
                    "citations": [],
                    "missing_evidence_notice": f"No commits or PRs attributed to {target_emp.name}.",
                    "contradictions_noted": None,
                    "recommended_follow_ups": follow_ups,
                }

            recent_commits = commits[:5]
            commit_lines = "\n".join(
                f"- `{c.commit_hash[:8]}` ({c.timestamp or 'date n/a'}): {c.message.splitlines()[0][:140]}"
                for c in recent_commits
            )
            pr_lines = "\n".join(
                f"- **PR #{p.pr_number}**: {p.title} ({'Merged' if p.is_merged else 'Open'})"
                for p in prs[:5]
            )
            answer_sections = [
                f"**{target_emp.name}** ({target_emp.role_title}) — recorded repository activity: **{len(commits)} commits**, **{len(prs)} pull requests**."
            ]
            if target_emp.contribution_summary:
                answer_sections.append(target_emp.contribution_summary)
            if commit_lines:
                answer_sections.append("### Recent Verified Commits\n" + commit_lines)
            if pr_lines:
                answer_sections.append("### Pull Requests\n" + pr_lines)

            for c in recent_commits[:3]:
                citations.append({
                    "source_type": "CODE_COMMIT",
                    "title": f"Commit {c.commit_hash[:8]}",
                    "reference": c.source_url or c.branch or "git",
                    "quote_snippet": c.message.splitlines()[0][:140],
                })
            for p in prs[:2]:
                citations.append({
                    "source_type": "PULL_REQUEST",
                    "title": f"PR #{p.pr_number}: {p.title}",
                    "reference": f"{p.source_branch} -> {p.target_branch}",
                    "quote_snippet": (p.description or p.review_notes or p.title)[:140],
                })

            return {
                "answer": "\n\n".join(answer_sections),
                "confidence": "HIGH" if citations else "MEDIUM",
                "citations": citations,
                "missing_evidence_notice": None,
                "contradictions_noted": None,
                "recommended_follow_ups": follow_ups,
            }

        # 2. APIs / Endpoints
        elif any(k in q_lower for k in ["api", "endpoint", "route", "unfinished endpoint"]):
            apis = db.query(APIEndpointRecord).filter(APIEndpointRecord.project_id == project_id).all()
            if apis:
                bullets = "\n".join(
                    f"- **`{a.method} {a.endpoint_path}`** (`{a.implementation_status}`, module: `{a.backend_module}`) — {a.description or ''}"
                    for a in apis[:15]
                )
                answer = f"Recorded {len(apis)} API endpoints in project sources:\n\n{bullets}"
                for a in apis[:5]:
                    citations.append({
                        "source_type": "API_SPEC",
                        "title": f"{a.method} {a.endpoint_path}",
                        "reference": a.source_reference or a.backend_module,
                        "quote_snippet": (a.description or a.endpoint_path)[:140],
                    })
                confidence = "HIGH"
            else:
                answer = "No API endpoints have been extracted from connected repository files or documents for this project yet."
                missing_notice = "Zero APIEndpointRecord rows found. Sync source code and run Reconstruct AI on a contributor."
                confidence = "INSUFFICIENT_EVIDENCE"

            return {
                "answer": answer,
                "confidence": confidence,
                "citations": citations,
                "missing_evidence_notice": missing_notice,
                "contradictions_noted": None,
                "recommended_follow_ups": follow_ups,
            }

        # 3. Unresolved Bugs / Technical Debt
        elif any(k in q_lower for k in ["bug", "defect", "fail", "issue", "debt", "error"]):
            bugs = (
                db.query(BugDebtItem)
                .filter(BugDebtItem.project_id == project_id, BugDebtItem.classification != "RESOLVED")
                .all()
            )
            if bugs:
                bug_bullets = "\n".join(
                    f"- **[{b.issue_code}] {b.title}** (`{b.classification}`, Severity: {b.severity.upper()})\n"
                    f"  - *Module / File:* `{b.file_path or b.affected_module}`\n"
                    f"  - *Next Action:* {b.recommended_next_action or 'Inspect item details.'}"
                    for b in bugs[:12]
                )
                answer = f"Identified {len(bugs)} bug and technical debt items from project records:\n\n{bug_bullets}"
                for b in bugs[:5]:
                    citations.append({
                        "source_type": "CODE_COMMIT",
                        "title": f"{b.issue_code}: {b.title}",
                        "reference": b.file_path or b.affected_module,
                        "quote_snippet": (b.evidence_snippet or b.description)[:140],
                    })
                confidence = "HIGH"
            else:
                answer = "No open bugs or technical debt items are currently recorded in this project."
                missing_notice = "Zero active BugDebtItem entries found."
                confidence = "MEDIUM"

            return {
                "answer": answer,
                "confidence": confidence,
                "citations": citations,
                "missing_evidence_notice": missing_notice,
                "contradictions_noted": None,
                "recommended_follow_ups": follow_ups,
            }

        # 4. Architecture Decisions / Migrations
        elif any(k in q_lower for k in ["why", "decision", "architecture", "migration", "schema", "database"]):
            decisions = db.query(Decision).filter(Decision.project_id == project_id).all()
            schemas = db.query(DatabaseSchemaRecord).filter(DatabaseSchemaRecord.project_id == project_id).all()
            answer_parts: List[str] = []
            for d in decisions[:10]:
                answer_parts.append(
                    f"- **{d.title}:** {d.description}\n"
                    f"  - *Reasoning:* {d.reasoning or 'Decision recorded; original rationale unavailable in sources.'}\n"
                    f"  - *Source:* {d.source_reference or 'Project sources'}"
                )
                citations.append({
                    "source_type": "DOCUMENT",
                    "title": d.title,
                    "reference": d.source_reference or "Project Decisions",
                    "quote_snippet": (d.reasoning or d.description)[:140],
                })
            for sc in schemas[:5]:
                answer_parts.append(f"- **Schema `{sc.table_name}` ({sc.model_name}):** {sc.description or 'Table definition extracted'}")
                citations.append({
                    "source_type": "DATABASE_SCHEMA",
                    "title": sc.model_name,
                    "reference": sc.migration_script or sc.table_name,
                    "quote_snippet": (sc.description or sc.table_name)[:140],
                })

            if answer_parts:
                answer = "Recorded architectural decisions and schema findings from authorized project sources:\n\n" + "\n".join(answer_parts)
                confidence = "HIGH"
            else:
                answer = (
                    "No explicit architecture decisions or database schema migrations were found in the indexed sources for this project."
                )
                missing_notice = "Zero Decision or DatabaseSchemaRecord rows extracted for this project."
                confidence = "INSUFFICIENT_EVIDENCE"

            return {
                "answer": answer,
                "confidence": confidence,
                "citations": citations,
                "missing_evidence_notice": missing_notice,
                "contradictions_noted": None,
                "recommended_follow_ups": follow_ups,
            }

        # 5. Continuation Checklist / Tasks
        elif any(k in q_lower for k in ["first", "checklist", "start", "continuation", "day 1", "priority", "task"]):
            actions = db.query(ContinuationActionItem).filter(ContinuationActionItem.project_id == project_id).all()
            tasks = db.query(Task).filter(Task.project_id == project_id).all()

            if actions:
                lines = "\n".join(f"- [{a.phase}] **{a.title}:** {a.description or ''}" for a in actions[:12])
                answer = f"Recommended continuation actions grounded in project evidence:\n\n{lines}"
                citations.append({
                    "source_type": "DOCUMENT",
                    "title": "Continuation Action Plan",
                    "reference": "Employee Knowledge Passport",
                    "quote_snippet": actions[0].evidence_snippet or actions[0].title,
                })
                confidence = "HIGH"
            elif tasks:
                lines = "\n".join(f"- ({t.status.upper()}) **{t.title}** — Owner: {t.owner}" for t in tasks[:12])
                answer = f"Project tasks currently tracked:\n\n{lines}"
                citations.append({
                    "source_type": "DOCUMENT",
                    "title": "Project Task Board",
                    "reference": tasks[0].source_reference or "Tasks",
                    "quote_snippet": tasks[0].title,
                })
                confidence = "MEDIUM"
            else:
                answer = "No continuation checklist actions or tasks have been generated yet. Run Reconstruct AI on a contributor passport first."
                missing_notice = "Zero ContinuationActionItem or Task entries recorded."
                confidence = "INSUFFICIENT_EVIDENCE"

            return {
                "answer": answer,
                "confidence": confidence,
                "citations": citations,
                "missing_evidence_notice": missing_notice,
                "contradictions_noted": None,
                "recommended_follow_ups": follow_ups,
            }

        # 6. Contacts / Team Ownership
        elif any(k in q_lower for k in ["who", "contact", "person", "team", "help", "contributor"]):
            employees = db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project_id).all()
            if employees:
                emp_lines = "\n".join(
                    f"- **{e.name}** ({e.role_title}, {e.department}) — Areas: {', '.join(e.responsibilities) if isinstance(e.responsibilities, list) and e.responsibilities else 'General repository ownership'}"
                    for e in employees
                )
                answer = f"Discovered contributors and project profiles holding domain context:\n\n{emp_lines}"
                citations = [
                    {
                        "source_type": "DOCUMENT",
                        "title": e.name,
                        "reference": e.employee_id_code or f"Employee #{e.id}",
                        "quote_snippet": (e.contribution_summary or e.role_title)[:140],
                    }
                    for e in employees[:4]
                ]
                confidence = "HIGH"
            else:
                answer = "No employee profiles or repository contributors are currently registered for this project."
                missing_notice = "Zero EmployeeProfile records found."
                confidence = "INSUFFICIENT_EVIDENCE"

            return {
                "answer": answer,
                "confidence": confidence,
                "citations": citations,
                "missing_evidence_notice": missing_notice,
                "contradictions_noted": None,
                "recommended_follow_ups": follow_ups,
            }

        # 7. Semantic Vector RAG over project documents & indexed repository files
        chunks = vector_store.search(project_id=project_id, query=question, n_results=3)
        if chunks:
            excerpts = "\n\n".join(
                f"> **Source `{c['metadata'].get('filename', 'Document')}`:**\n> {c['text'][:350]}"
                for c in chunks[:2]
            )
            answer = f"Based on indexed sources for **{project.name if project else 'this project'}**:\n\n{excerpts}"
            citations = [
                {
                    "source_type": "DOCUMENT",
                    "title": c["metadata"].get("filename", "Project Document"),
                    "reference": f"Page {c['metadata'].get('page_number', 1)}",
                    "quote_snippet": c["text"][:140],
                }
                for c in chunks
            ]
            confidence = "MEDIUM"
        else:
            answer = (
                "No matching indexed repository files, commits, or documents were found to answer this question reliably. "
                "To avoid hallucination, Continuum AI only reports claims backed by ingested project sources."
            )
            confidence = "INSUFFICIENT_EVIDENCE"
            missing_notice = "No matching document chunks or repository evidence found."

        return {
            "answer": answer,
            "confidence": confidence,
            "citations": citations,
            "missing_evidence_notice": missing_notice,
            "contradictions_noted": None,
            "recommended_follow_ups": follow_ups,
        }


ask_ai_service = AskProjectAIService()
