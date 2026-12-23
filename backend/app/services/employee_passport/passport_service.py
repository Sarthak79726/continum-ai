from typing import Dict, Any, List, Optional
from datetime import datetime, timezone
import logging
import re
from sqlalchemy.orm import Session

from app.core.dependencies import is_demo_account, get_effective_project_role
from app.models.all_models import (
    EmployeeProfile, EmployeeHandover, CommitRecord, PullRequestRecord,
    APIEndpointRecord, DatabaseSchemaRecord, BugDebtItem,
    BlockerItem, KnowledgeGapItem, WorkTimelineEvent,
    ContinuationActionItem, ConflictItem, Task, Decision,
    Dependency, Risk, DocumentChunk, HandoverReport, HandoverLifecycleStatus, HandoverSnapshot,
    ReportStatus, BugClassification, PriorityLevel, VerificationStatus, Project,
    SourceConnection, User, UserRole, ProjectMembership, Review
)
from app.schemas.all_schemas import (
    EmployeePassportResponse,
    EmployeeProfileResponse,
    EmployeeHandoverResponse,
    HandoverResponse,
    ReviewResponse,
    normalize_foreign_keys,
)
from app.services.sources.github_service import _infer_modules_from_files

logger = logging.getLogger("continuum.passport")

class EmployeePassportService:
    """
    Intelligent knowledge reconstruction service that assembles an employee's
    complete technical handover dossier from project artifacts, commits, code,
    and decisions.
    """

    def reconstruct_employee_knowledge(self, employee_id: int, db: Session) -> Dict[str, Any]:
        """
        Reconstruct the full technical profile and contributions for an employee
        atomically. If any step or schema validation fails, rolls back all changes
        so existing passport records and handover_status are never corrupted.
        """
        employee = db.query(EmployeeProfile).filter(EmployeeProfile.id == employee_id).first()
        if not employee:
            raise ValueError(f"Employee with ID {employee_id} not found")

        project = db.query(Project).filter(Project.id == employee.project_id).first()
        project_id = employee.project_id
        now_str = datetime.now(timezone.utc).isoformat()
        original_status = employee.handover_status

        is_rahul_demo = bool(
            project and project.is_demo and "rahul" in (employee.name or "").lower()
        )

        try:
            if is_rahul_demo:
                if db.query(APIEndpointRecord).filter(
                    APIEndpointRecord.project_id == project_id,
                    APIEndpointRecord.employee_id == employee_id,
                ).count() == 0:
                    self._seed_employee_api_inventory(employee, db)

                if db.query(DatabaseSchemaRecord).filter(
                    DatabaseSchemaRecord.project_id == project_id,
                    DatabaseSchemaRecord.employee_id == employee_id,
                ).count() == 0:
                    self._seed_employee_schema_records(employee, db)

                if db.query(BugDebtItem).filter(
                    BugDebtItem.project_id == project_id,
                    BugDebtItem.employee_id == employee_id,
                ).count() == 0:
                    self._seed_employee_bugs_and_debt(employee, db)

                if db.query(BlockerItem).filter(
                    BlockerItem.project_id == project_id,
                    BlockerItem.employee_id == employee_id,
                ).count() == 0:
                    self._seed_employee_blockers(employee, db)

                if db.query(KnowledgeGapItem).filter(
                    KnowledgeGapItem.project_id == project_id,
                    KnowledgeGapItem.employee_id == employee_id,
                ).count() == 0:
                    self._seed_employee_knowledge_gaps(employee, db)

                if db.query(ContinuationActionItem).filter(
                    ContinuationActionItem.project_id == project_id,
                    ContinuationActionItem.departing_employee_id == employee_id,
                ).count() == 0:
                    self._seed_continuation_actions(employee, db)

                if db.query(ConflictItem).filter(ConflictItem.project_id == project_id).count() == 0:
                    self._seed_project_conflicts(project_id, db)
            else:
                # Reconstruct strictly from real database records attributed to this employee/project
                self._reconstruct_from_project_artifacts(employee, db)

            # Advance lifecycle status ONLY from un-initiated reconstruction states;
            # NEVER overwrite explicit HANDOVER_INITIATED, APPROVED, ACKNOWLEDGED, or COMPLETED states.
            advancing_from = {
                HandoverLifecycleStatus.ACTIVE.value,
                HandoverLifecycleStatus.ANALYSING.value,
            }
            if original_status in advancing_from:
                employee.handover_status = HandoverLifecycleStatus.EVIDENCE_REVIEW.value
            employee.last_activity_date = now_str

            db.flush()
            try:
                from app.services.graph_builder import graph_builder
                graph_builder.rebuild_project_graph(project_id, db)
                db.flush()
            except Exception as graph_err:
                logger.warning("Knowledge Graph rebuild notice during reconstruct: %s", type(graph_err).__name__)
            passport_payload = self.get_full_passport(employee_id, db)
            # Validate output against Pydantic response schema BEFORE committing
            EmployeePassportResponse.model_validate(passport_payload)
            db.commit()
            return passport_payload
        except Exception:
            db.rollback()
            raise

    def _reconstruct_from_project_artifacts(self, employee: EmployeeProfile, db: Session) -> None:
        """
        Derives responsibilities, APIs, schemas, decisions, bugs/tech debt, blockers,
        knowledge gaps, dependencies, and continuation actions solely from genuine
        ingested repository and project records attributed to this employee/project.
        Never fabricates unrelated demo data; marks inferred attributions explicitly.
        """
        project_id = employee.project_id
        name_parts = (employee.name or "").strip().split()
        first_name = name_parts[0] if name_parts else ""

        emp_tasks = (
            db.query(Task)
            .filter(Task.project_id == project_id, Task.owner.ilike(f"%{first_name}%"))
            .all()
            if first_name
            else []
        )
        emp_commits = (
            db.query(CommitRecord)
            .filter(CommitRecord.project_id == project_id, CommitRecord.employee_id == employee.id)
            .order_by(CommitRecord.timestamp.desc())
            .all()
        )
        emp_prs = db.query(PullRequestRecord).filter(
            PullRequestRecord.project_id == project_id,
            PullRequestRecord.employee_id == employee.id,
        ).all()
        project_risks = db.query(Risk).filter(Risk.project_id == project_id).all()
        github_conn = db.query(SourceConnection).filter(
            SourceConnection.project_id == project_id,
            SourceConnection.source_type == "github",
        ).first()
        conn_meta = (github_conn.metadata_json or {}) if github_conn else {}
        code_inventory = conn_meta.get("code_inventory") or {}
        tree_paths: List[str] = conn_meta.get("tree_paths") or []
        all_employees = db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project_id).all()

        # Gather verified touched files and modules for this contributor
        touched_files: List[str] = []
        seen_files = set()
        touched_modules: List[str] = []
        seen_modules = set()
        for c in emp_commits:
            for f in (c.changed_files or []):
                if f and f not in seen_files:
                    seen_files.add(f)
                    touched_files.append(f)
            for mod in (c.affected_modules or []):
                if mod and mod.lower() not in seen_modules:
                    seen_modules.add(mod.lower())
                    touched_modules.append(mod)

        # Update honest contribution summary & responsibilities derived from commits/PRs/tasks
        if emp_commits or emp_prs or emp_tasks:
            summary_bits = [
                f"[VERIFIED] {len(emp_commits)} commits, {len(emp_prs)} PRs, {len(emp_tasks)} assigned tasks imported."
            ]
            if touched_files:
                summary_bits.append(f"Observed file ownership across {len(touched_files)} files: {', '.join(touched_files[:6])}.")
            elif touched_modules:
                summary_bits.append(f"[INFERRED from commit subjects] Primary focus areas: {', '.join(touched_modules[:5])}.")
            employee.contribution_summary = " ".join(summary_bits)
            if touched_modules and not employee.responsibilities:
                employee.responsibilities = touched_modules[:6]
            if not employee.role_title or employee.role_title == "Repository Contributor":
                if any(f.endswith(".py") for f in touched_files) or any("ml" in m.lower() or "nlp" in m.lower() or "api" in m.lower() for m in touched_modules):
                    employee.role_title = "Backend / ML Contributor"

        # 1. Timeline entries for assigned tasks if not already captured
        existing_event_refs = {
            ev.source_reference
            for ev in db.query(WorkTimelineEvent).filter(WorkTimelineEvent.employee_id == employee.id).all()
            if ev.source_reference
        }
        for t in emp_tasks:
            ref = f"Task #{t.id}"
            if ref not in existing_event_refs:
                db.add(WorkTimelineEvent(
                    project_id=project_id,
                    employee_id=employee.id,
                    timestamp=(t.created_at.isoformat() if t.created_at else datetime.now(timezone.utc).isoformat()),
                    event_type="task_completed" if t.status == "completed" else "task_started",
                    title=f"Task ({t.status}): {t.title}",
                    description=t.description or "Extracted from project task records.",
                    source_reference=ref,
                    verification_status=VerificationStatus.VERIFIED.value if t.source_reference else VerificationStatus.NEEDS_REVIEW.value,
                ))

        # 2. Traceable API endpoints observed in fetched repository AST analysis
        repo_endpoints = code_inventory.get("endpoints") or []
        active_git_contributors = [
            e for e in all_employees
            if db.query(CommitRecord).filter(
                CommitRecord.project_id == project_id,
                CommitRecord.employee_id == e.id,
            ).count() > 0
        ]
        if repo_endpoints and db.query(APIEndpointRecord).filter(
            APIEndpointRecord.project_id == project_id,
            APIEndpointRecord.employee_id == employee.id,
        ).count() == 0:
            seen_ep_sigs: Set[Tuple[str, str, str]] = set()
            for ep in repo_endpoints[:80]:
                mod_path = ep.get("backend_module") or ep.get("file_path") or ""
                ep_path = (ep.get("endpoint_path") or ep.get("path") or "/").strip().rstrip("/") or "/"
                method_u = (ep.get("method") or "GET").upper()[:10]
                sig_ep = (method_u, ep_path, mod_path)
                if sig_ep in seen_ep_sigs:
                    continue
                seen_ep_sigs.add(sig_ep)
                handler_name = (ep.get("handler") or "").lower()
                verified_owner = (
                    mod_path in seen_files
                    or (handler_name and any(handler_name in (c.message or "").lower() for c in emp_commits))
                )
                single_or_top_owner = len(active_git_contributors) <= 2 and len(emp_commits) > 0
                if not verified_owner and not single_or_top_owner:
                    continue
                attribution_note = "[VERIFIED AST + commit attribution]" if verified_owner else "[AI-INFERRED repository attribution]"
                src_ref = ep.get("source_reference") or (f"{mod_path}:{ep.get('line_number')}" if ep.get("line_number") else mod_path)
                db.add(APIEndpointRecord(
                    project_id=project_id,
                    employee_id=employee.id,
                    method=method_u,
                    endpoint_path=ep_path[:255],
                    description=f"{attribution_note} {ep.get('description') or ''}".strip(),
                    backend_module=mod_path[:100] or "repository",
                    request_params=ep.get("request_params") or {},
                    request_body=ep.get("request_body") or {},
                    response_structure=ep.get("response_structure") or {},
                    auth_required=bool(ep.get("auth_required", False)),
                    permissions_required="Authenticated (Depends)" if ep.get("auth_required") else "Public / Unspecified",
                    database_tables=ep.get("database_tables") or [],
                    test_coverage_status=(ep.get("test_coverage_status") or "MISSING_TESTS")[:50],
                    implementation_status=(ep.get("implementation_status") or "COMPLETED")[:50],
                    source_reference=(src_ref or mod_path)[:255],
                ))

        # 3. Database schemas ONLY if real SQLAlchemy / SQL models were detected in repo files
        repo_schemas = code_inventory.get("schemas") or []
        if repo_schemas and db.query(DatabaseSchemaRecord).filter(
            DatabaseSchemaRecord.project_id == project_id,
            DatabaseSchemaRecord.employee_id == employee.id,
        ).count() == 0:
            for sc in repo_schemas[:15]:
                db.add(DatabaseSchemaRecord(
                    project_id=project_id,
                    employee_id=employee.id,
                    model_name=(sc.get("model_name") or "Model")[:100],
                    table_name=(sc.get("table_name") or "table")[:100],
                    description=sc.get("description"),
                    columns=sc.get("columns") or [],
                    relationships=sc.get("relationships") or [],
                    foreign_keys=normalize_foreign_keys(sc.get("foreign_keys") or [], drop_malformed=True),
                    indexes=sc.get("indexes") or [],
                    migration_script=sc.get("migration_script"),
                    is_pending=bool(sc.get("is_pending", False)),
                    dependent_modules=sc.get("dependent_modules") or [],
                ))

        # 4. Architectural Decisions grounded in README sections or commit history (no invented rationale)
        existing_decision_titles = {
            d.title.lower() for d in db.query(Decision).filter(Decision.project_id == project_id).all()
        }
        for dec in (code_inventory.get("decisions") or [])[:6]:
            title = (dec.get("title") or "").strip()[:255]
            if title and title.lower() not in existing_decision_titles:
                existing_decision_titles.add(title.lower())
                db.add(Decision(
                    project_id=project_id,
                    title=title,
                    description=dec.get("description") or title,
                    reasoning="Documented in repository README; extended rationale not separately recorded.",
                    source_reference=f"[VERIFIED] {dec.get('source_reference') or 'README.md'}",
                ))
        for c in emp_commits[:20]:
            first_line = (c.message or "").splitlines()[0].strip()
            if re.match(r"^(arch|feat|refactor)\b", first_line, re.I) or any(
                kw in first_line.lower() for kw in ("fastapi", "model", "tfidf", "vercel", "pipeline", "api", "migrate")
            ):
                clean_title = first_line[:220]
                if clean_title.lower() not in existing_decision_titles and len(existing_decision_titles) < 6:
                    existing_decision_titles.add(clean_title.lower())
                    db.add(Decision(
                        project_id=project_id,
                        title=clean_title,
                        description=f"[AI-INFERRED from commit] Author {employee.name} recorded architectural/implementation change: {c.message[:350]}",
                        reasoning="Inferred from commit history; explicit written ADR rationale not found in repo.",
                        source_reference=f"Commit {c.commit_hash[:12]}",
                    ))

        # 5. Technical debt / needs-investigation findings grounded in AST analysis, commits & tests
        existing_bugs = db.query(BugDebtItem).filter(
            BugDebtItem.project_id == project_id,
            BugDebtItem.employee_id == employee.id,
        ).count()
        if existing_bugs == 0:
            code_idx = 0
            seen_debt_sigs: Set[Tuple[str, str]] = set()
            file_cov_map: Dict[str, str] = code_inventory.get("file_test_coverage") or {}

            # 5A. Incomplete stubs (NotImplementedError / empty pass) in contributor-owned or small-team files
            for stub in (code_inventory.get("incomplete_stubs") or [])[:2]:
                spath = stub.get("file_path") or ""
                if (spath in seen_files or (len(all_employees) <= 2 and len(emp_commits) > 0)) and code_idx < 4:
                    code_idx += 1
                    db.add(BugDebtItem(
                        project_id=project_id,
                        employee_id=employee.id,
                        issue_code=f"DEBT-{employee.id}-{code_idx}",
                        title=f"Incomplete stub in {stub.get('symbol', 'function')} ({spath}:{stub.get('line_number', '?')})",
                        description=f"[VERIFIED AST scan] `{stub.get('symbol')}` is an unimplemented stub (`pass` / `NotImplementedError`).",
                        classification=BugClassification.TECH_DEBT.value,
                        severity=PriorityLevel.HIGH.value,
                        priority="high",
                        affected_module=(_infer_modules_from_files([spath]) or ["Codebase"])[0],
                        file_path=spath[:255],
                        line_number=stub.get("line_number"),
                        evidence_snippet=f"AST detected empty/stub implementation at {spath}:{stub.get('line_number')}.",
                        why_unresolved="Function body contains only pass or NotImplementedError.",
                        recommended_next_action=f"Implement or deprecate `{stub.get('symbol')}` in {spath}.",
                        confidence_level="HIGH",
                    ))

            # 5B. Explicit TODO / FIXME / HACK comments in contributor's files
            for td in (code_inventory.get("todos") or [])[:4]:
                tpath = td.get("file_path") or ""
                if (tpath in seen_files or (len(all_employees) <= 2 and len(emp_commits) > 0)) and code_idx < 4:
                    code_idx += 1
                    db.add(BugDebtItem(
                        project_id=project_id,
                        employee_id=employee.id,
                        issue_code=f"DEBT-{employee.id}-{code_idx}",
                        title=f"{td.get('tag', 'TODO')} in {tpath}: {(td.get('text') or '')[:120]}",
                        description=f"[VERIFIED AST/comment scan] Source code marker found at `{tpath}:{td.get('line_number')}`.",
                        classification=BugClassification.TECH_DEBT.value,
                        severity=PriorityLevel.MEDIUM.value if td.get("tag") != "FIXME" else PriorityLevel.HIGH.value,
                        priority="medium",
                        affected_module=(_infer_modules_from_files([tpath]) or ["Codebase"])[0],
                        file_path=tpath[:255],
                        line_number=td.get("line_number"),
                        evidence_snippet=f"{td.get('tag')}: {(td.get('text') or '')[:200]}",
                        why_unresolved="Inline TODO/FIXME comment remains unresolved in source code.",
                        recommended_next_action=f"Review line {td.get('line_number')} in {tpath} and resolve or ticket it.",
                        confidence_level="HIGH",
                    ))

            # 5C. Fix/hotfix commits lacking automated test changes (excluding pure docs from blame)
            for c in emp_commits:
                msg_line = (c.message or "").splitlines()[0]
                if re.search(r"\b(fix|bug|workaround|hack|todo|hotfix)\b", msg_line, re.I) and not c.has_tests and code_idx < 4:
                    code_changed = [
                        f for f in (c.changed_files or [])
                        if not f.lower().endswith((".md", ".txt", ".rst"))
                    ]
                    first_file = (code_changed[0] if code_changed else (c.changed_files[0] if c.changed_files else None))
                    debt_sig = ("fix_commit", f"{first_file or ''}:{msg_line.lower()[:60]}")
                    if debt_sig in seen_debt_sigs:
                        continue
                    seen_debt_sigs.add(debt_sig)
                    code_idx += 1
                    affected_mods = _infer_modules_from_files(code_changed, msg_line) if code_changed else (c.affected_modules or ["Repository"])
                    db.add(BugDebtItem(
                        project_id=project_id,
                        employee_id=employee.id,
                        issue_code=f"DEBT-{employee.id}-{code_idx}",
                        title=f"Verify regression coverage for fix commit: {msg_line[:160]}",
                        description=(
                            f"[AI-INFERRED from commit {c.commit_hash[:8]}] Contributor committed a fix without accompanying automated test changes."
                        ),
                        classification=BugClassification.NEEDS_INVESTIGATION.value,
                        severity=PriorityLevel.MEDIUM.value,
                        priority="medium",
                        affected_module=affected_mods[0] if affected_mods else "Repository",
                        file_path=first_file[:255] if first_file else None,
                        evidence_snippet=f"Commit {c.commit_hash[:12]}: {msg_line}",
                        why_unresolved="No automated test update recorded in commit diff.",
                        recommended_next_action="Verify existing test suite assertions cover this change path.",
                        confidence_level="MEDIUM",
                    ))

            # 5D. Untested code files verified via AST test-suite inspection (avoids false positives on tested suites)
            has_any_test_in_repo = any("test" in p.lower() for p in tree_paths)
            for fpath in touched_files[:6]:
                low_f = fpath.lower()
                if low_f.endswith((".py", ".ts", ".tsx", ".js")) and "test" not in low_f and code_idx < 4:
                    debt_sig = ("coverage", fpath.lower())
                    if debt_sig in seen_debt_sigs:
                        continue
                    ast_cov = file_cov_map.get(fpath)
                    if ast_cov in ("COVERED", "PARTIALLY_TESTED"):
                        continue
                    matching_test = any(
                        "test" in tp.lower() and fpath.rsplit("/", 1)[-1].split(".")[0].lower() in tp.lower()
                        for tp in tree_paths
                    )
                    if not matching_test:
                        seen_debt_sigs.add(debt_sig)
                        code_idx += 1
                        db.add(BugDebtItem(
                            project_id=project_id,
                            employee_id=employee.id,
                            issue_code=f"DEBT-{employee.id}-{code_idx}",
                            title=f"Verify automated test coverage for {fpath}",
                            description=(
                                f"[VERIFIED repo/AST scan] Contributor modified `{fpath}`, and no direct module test import or matching test file was detected"
                                + (" (general test suite exists in repo)." if has_any_test_in_repo else ".")
                            ),
                            classification=BugClassification.NEEDS_INVESTIGATION.value,
                            severity=PriorityLevel.LOW.value if has_any_test_in_repo else PriorityLevel.MEDIUM.value,
                            priority="medium",
                            affected_module=(_infer_modules_from_files([fpath]) or ["Codebase"])[0],
                            file_path=fpath[:255],
                            evidence_snippet=f"Touched in contributor commits; coverage status: {ast_cov or 'UNVERIFIED'} ({len(tree_paths)} files scanned).",
                            why_unresolved="Direct automated test coverage for this file could not be confirmed statically.",
                            recommended_next_action=f"Verify or add automated tests covering functions/routes in {fpath}.",
                            confidence_level="LOW" if has_any_test_in_repo else "MEDIUM",
                        ))

        # 6. Grounded blockers ONLY from genuinely blocked tasks / open unmerged PRs
        if db.query(BlockerItem).filter(
            BlockerItem.project_id == project_id,
            BlockerItem.employee_id == employee.id,
        ).count() == 0:
            for t in emp_tasks:
                if (t.status or "").lower() in ("blocked", "pending"):
                    db.add(BlockerItem(
                        project_id=project_id,
                        employee_id=employee.id,
                        title=t.title,
                        description=t.description or f"Task currently marked '{t.status}' for {employee.name}.",
                        external_dependency=t.source_reference or "Project task board",
                        required_assistance="Review task status and unblock dependencies during handover.",
                        status="active",
                    ))
            for pr in emp_prs:
                if not pr.is_merged:
                    db.add(BlockerItem(
                        project_id=project_id,
                        employee_id=employee.id,
                        title=f"Open unmerged PR #{pr.pr_number}: {pr.title[:180]}",
                        description=pr.review_notes or pr.description or f"Pull request from {pr.source_branch} -> {pr.target_branch} remains open.",
                        external_dependency=pr.source_url or f"PR #{pr.pr_number}",
                        required_assistance="Complete PR review and merge before concluding handover.",
                        status="active",
                    ))

        # 7. Grounded Knowledge Gaps
        if db.query(KnowledgeGapItem).filter(
            KnowledgeGapItem.project_id == project_id,
            KnowledgeGapItem.employee_id == employee.id,
        ).count() == 0:
            for pr in [p for p in emp_prs if not p.has_tests]:
                db.add(KnowledgeGapItem(
                    project_id=project_id,
                    employee_id=employee.id,
                    title=f"PR #{pr.pr_number} ({pr.title[:140]}) lacks test evidence",
                    category="code_without_tests",
                    description=pr.review_notes or f"Pull request on '{pr.source_branch}' showed no modified test files.",
                    affected_component=pr.source_branch[:100],
                    severity="medium",
                ))
            if emp_commits:
                focus_area = ", ".join(touched_modules[:3]) if touched_modules else (employee.department or "Repository")
                db.add(KnowledgeGapItem(
                    project_id=project_id,
                    employee_id=employee.id,
                    title=f"Concentration & handover risk across {focus_area}",
                    category="unclear_ownership",
                    description=(
                        f"[VERIFIED] {employee.name} authored {len(emp_commits)} synced commits"
                        + (f" ({len(touched_files)} inspected files)" if touched_files else "")
                        + f". Pair walkthrough recommended to verify implicit operational assumptions."
                    ),
                    affected_component=focus_area[:100],
                    severity="medium" if len(emp_commits) >= 10 else "low",
                ))
                # Domain-specific tacit ML/NLP artifact retraining gap
                ml_signals = [
                    p for p in [*touched_files, *tree_paths]
                    if p.lower().endswith((".pkl", ".joblib", ".pt", ".pth", ".h5", ".onnx"))
                    or any(k in p.lower() for k in ("ml_trainer", "model", "nlp", "vectorizer"))
                ]
                has_ml_docs = any(
                    any(k in p.lower() for k in ("train", "retrain", "dataset", "ml.md"))
                    for p in tree_paths
                )
                if ml_signals and not has_ml_docs and (
                    any(any(k in m.lower() for k in ("ml", "nlp", "model", "train")) for m in touched_modules)
                    or any(any(k in f.lower() for k in ("ml", "nlp", "model", "train")) for f in touched_files)
                ):
                    db.add(KnowledgeGapItem(
                        project_id=project_id,
                        employee_id=employee.id,
                        title="ML/NLP model artifacts & retraining procedure not separately documented",
                        category="missing_documentation",
                        description=(
                            f"[VERIFIED repo evidence] ML/NLP files or artifacts ({', '.join(ml_signals[:4])}) are maintained by {employee.name}, "
                            "but exact dataset versions, preprocessing steps, acceptance metrics, and model regeneration checks are not documented. "
                            "Ask: (1) Which dataset version & preprocessing pipeline generated the artifacts? (2) What evaluation threshold is required before deployment?"
                        ),
                        affected_component="ML / NLP Pipeline",
                        severity="high",
                    ))
                # Missing .env.example documentation for code env vars
                code_env_vars = code_inventory.get("env_vars") or []
                env_example_keys = set(code_inventory.get("env_example_keys") or [])
                undoc_env_vars = [k for k in code_env_vars if k not in env_example_keys]
                if undoc_env_vars and len(all_employees) <= 2:
                    db.add(KnowledgeGapItem(
                        project_id=project_id,
                        employee_id=employee.id,
                        title=f"Undocumented environment variable names ({len(undoc_env_vars)} detected)",
                        category="missing_documentation",
                        description=(
                            f"[VERIFIED AST scan] Code references environment keys ({', '.join(undoc_env_vars[:6])}) that were not found in .env.example. "
                            "Confirm required values and provisioning sources with the departing contributor."
                        ),
                        affected_component="Configuration & Deployment",
                        severity="medium",
                    ))
                if conn_meta.get("partial_sync") and conn_meta.get("sync_warning"):
                    db.add(KnowledgeGapItem(
                        project_id=project_id,
                        employee_id=employee.id,
                        title="Incomplete commit file diffs due to unauthenticated GitHub rate limit",
                        category="missing_documentation",
                        description=conn_meta["sync_warning"],
                        affected_component="GitHub Integration",
                        severity="low",
                    ))
            elif not emp_prs and not emp_tasks:
                doc_count = db.query(DocumentChunk).filter(DocumentChunk.project_id == project_id).count()
                db.add(KnowledgeGapItem(
                    project_id=project_id,
                    employee_id=employee.id,
                    title=f"Limited attributed repository/task records for {employee.name}",
                    category="missing_documentation",
                    description=(
                        f"Scanned {doc_count} project document chunks, 0 authored commits, and 0 assigned tasks for {employee.name}."
                    ),
                    affected_component=employee.department or "Engineering",
                    severity="low",
                ))

        # 8. Grounded Dependencies from requirements/manifest if project has none yet
        deps_list = code_inventory.get("dependencies") or []
        if deps_list and db.query(Dependency).filter(Dependency.project_id == project_id).count() == 0:
            top_pkgs = ", ".join(deps_list[:8])
            db.add(Dependency(
                project_id=project_id,
                source_title=(github_conn.connection_name if github_conn else "Application Runtime"),
                target_title=f"Runtime Packages ({len(deps_list)})",
                description=f"[VERIFIED manifest] Project depends on: {top_pkgs}.",
                evidence="requirements.txt / package manifest",
            ))

        # 9. Personalized Grounded Continuation Action Plan (idempotent enrichment per category)
        existing_actions = db.query(ContinuationActionItem).filter(
            ContinuationActionItem.project_id == project_id,
            ContinuationActionItem.departing_employee_id == employee.id,
        ).all()
        existing_titles = {a.title for a in existing_actions if a.title}
        for act in existing_actions:
            if employee.assigned_successor_id and act.successor_id != employee.assigned_successor_id:
                act.successor_id = employee.assigned_successor_id

        def _add_action_if_missing(
            phase: str,
            title: str,
            description: str,
            priority: str,
            relevant_files: Optional[List[str]] = None,
            evidence_snippet: Optional[str] = None,
        ) -> None:
            clean_title = title[:255]
            if clean_title in existing_titles:
                return
            existing_titles.add(clean_title)
            db.add(ContinuationActionItem(
                project_id=project_id,
                departing_employee_id=employee.id,
                successor_id=employee.assigned_successor_id,
                phase=phase,
                title=clean_title,
                description=description,
                priority=priority,
                is_completed=False,
                relevant_files=relevant_files or [],
                evidence_snippet=evidence_snippet,
            ))

        docs_in_tree = [p for p in tree_paths if p.lower().endswith(".md")][:3]
        resp_list = employee.responsibilities if isinstance(employee.responsibilities, list) else []
        modules_label = ", ".join(resp_list[:5]) if resp_list else (employee.role_title or "Assigned Modules")
        _add_action_if_missing(
            phase="DAY_1",
            title=f"Audit {employee.name}'s responsibilities ({modules_label[:120]})",
            description=(
                f"Review {len(emp_commits)} imported commits by {employee.name} covering {modules_label}"
                + (f"; inspect documentation ({', '.join(docs_in_tree)})." if docs_in_tree else ".")
            ),
            priority="high",
            relevant_files=touched_files[:6] or docs_in_tree,
            evidence_snippet=f"{len(emp_commits)} commits in repository history; areas: {modules_label}",
        )

        # Every unresolved Bug/Tech Debt item belonging to departing employee creates an onboarding task
        emp_bugs = db.query(BugDebtItem).filter(
            BugDebtItem.project_id == project_id,
            BugDebtItem.employee_id == employee.id,
            BugDebtItem.classification != BugClassification.RESOLVED.value,
        ).all()
        for bug in emp_bugs[:8]:
            _add_action_if_missing(
                phase="DAY_2_3",
                title=f"Investigate [{bug.issue_code}]: {bug.title[:180]}",
                description=(bug.recommended_next_action or bug.description or "")[:800],
                priority="high" if (bug.severity or "").lower() in ("critical", "high") else "medium",
                relevant_files=[bug.file_path] if bug.file_path else [],
                evidence_snippet=bug.evidence_snippet or f"{bug.issue_code} ({bug.affected_module})",
            )

        # Active blockers belonging to departing employee
        emp_blockers = db.query(BlockerItem).filter(
            BlockerItem.project_id == project_id,
            BlockerItem.employee_id == employee.id,
            BlockerItem.status == "active",
        ).all()
        for blk in emp_blockers[:5]:
            _add_action_if_missing(
                phase="DAY_2_3",
                title=f"Resolve blocker: {blk.title[:190]}",
                description=blk.required_assistance or blk.description,
                priority="critical",
                relevant_files=[],
                evidence_snippet=blk.external_dependency or "Active handover blocker",
            )

        for t in emp_tasks:
            if (t.status or "").lower() != "completed":
                _add_action_if_missing(
                    phase="DAY_2_3" if (t.priority or "").lower() in ("critical", "high") else "WEEK_1",
                    title=f"Continue task: {t.title[:200]}",
                    description=t.description or f"Assigned to {employee.name} (status: {t.status}).",
                    priority=(t.priority or "medium").lower() if (t.priority or "").lower() in ("critical", "high", "medium") else "medium",
                    relevant_files=[],
                    evidence_snippet=t.source_reference or "Project task board",
                )

        for pr in emp_prs:
            if not pr.is_merged:
                _add_action_if_missing(
                    phase="DAY_2_3",
                    title=f"Review and merge open PR #{pr.pr_number}: {pr.title[:140]}",
                    description=pr.review_notes or pr.description or f"Open PR from {pr.source_branch} to {pr.target_branch}.",
                    priority="high",
                    relevant_files=[],
                    evidence_snippet=f"Pull Request #{pr.pr_number}",
                )

        # Owned API endpoints belonging to departing employee
        emp_apis = db.query(APIEndpointRecord).filter(
            APIEndpointRecord.project_id == project_id,
            APIEndpointRecord.employee_id == employee.id,
        ).all()
        if emp_apis:
            ep_summary = ", ".join(f"{a.method} {a.endpoint_path}" for a in emp_apis[:5])
            _add_action_if_missing(
                phase="WEEK_1",
                title=f"Verify {employee.name}'s API endpoints ({len(emp_apis)})",
                description=f"Test and review request/auth behavior for: {ep_summary}.",
                priority="medium",
                relevant_files=list(dict.fromkeys([a.backend_module for a in emp_apis if a.backend_module]))[:5],
                evidence_snippet=emp_apis[0].source_reference or ep_summary,
            )

        # Knowledge gaps belonging to departing employee
        emp_gaps = db.query(KnowledgeGapItem).filter(
            KnowledgeGapItem.project_id == project_id,
            KnowledgeGapItem.employee_id == employee.id,
        ).all()
        for gap in emp_gaps[:5]:
            _add_action_if_missing(
                phase="WEEK_1",
                title=f"Close knowledge gap: {gap.title[:180]}",
                description=gap.description,
                priority="high" if (gap.severity or "").lower() == "high" else "medium",
                relevant_files=touched_files[:4],
                evidence_snippet=f"Knowledge Gap ({gap.affected_component or gap.category})",
            )

        if touched_files:
            # Identify peer collaborators who also modified the same files (avoid claiming exclusive ownership)
            other_commits = db.query(CommitRecord).filter(
                CommitRecord.project_id == project_id,
                CommitRecord.employee_id != employee.id,
            ).all()
            touched_set = {f.lower() for f in touched_files}
            shared_files_found: List[str] = []
            co_authors: Dict[int, set] = {}
            for oc in other_commits:
                overlap = [f for f in (oc.changed_files or []) if (f or "").lower() in touched_set]
                if overlap and oc.employee_id:
                    co_authors.setdefault(oc.employee_id, set()).update(overlap)
                    for ov in overlap:
                        if ov not in shared_files_found:
                            shared_files_found.append(ov)

            if co_authors:
                co_emp_rows = db.query(EmployeeProfile).filter(EmployeeProfile.id.in_(list(co_authors.keys()))).all()
                peer_names = ", ".join(p.name for p in co_emp_rows[:4])
                _add_action_if_missing(
                    phase="DAY_2_3",
                    title=f"Review shared module handoff with co-contributors ({peer_names[:100]})",
                    description=(
                        f"{employee.name} co-edited {len(shared_files_found)} file(s) ({', '.join(shared_files_found[:5])}) alongside {peer_names}. "
                        "Coordinate on active branches and ownership boundaries."
                    ),
                    priority="medium",
                    relevant_files=shared_files_found[:6],
                    evidence_snippet=f"Shared file commit overlap with {peer_names}",
                )

            deploy_files = [
                d.get("file_path") for d in (code_inventory.get("deployments") or [])
                if d.get("file_path") and d.get("file_path").lower() in touched_set
            ]
            if deploy_files:
                _add_action_if_missing(
                    phase="DAY_1",
                    title=f"Verify deployment & runtime configuration ({', '.join(deploy_files[:3])})",
                    description=(
                        f"{employee.name} modified deployment/environment config files ({', '.join(deploy_files[:4])}). "
                        "Confirm build triggers, environment variables, and rollback procedures."
                    ),
                    priority="high",
                    relevant_files=deploy_files[:6],
                    evidence_snippet="Deployment configuration modified in contributor commit history",
                )

            _add_action_if_missing(
                phase="WEEK_1",
                title=f"Walk through modified files associated with {employee.name}",
                description=f"Inspect implementation details and edge cases in: {', '.join(touched_files[:6])}.",
                priority="medium",
                relevant_files=touched_files[:6],
                evidence_snippet="Git commit diff history",
            )

        for risk in project_risks[:1]:
            _add_action_if_missing(
                phase="DAY_30",
                title=f"Mitigate project risk: {risk.title}",
                description=risk.suggested_resolution or risk.description,
                priority="medium",
                relevant_files=[],
                evidence_snippet=risk.source_reference or "Project risk register",
            )

    def get_full_passport(self, employee_id: int, db: Session) -> Dict[str, Any]:
        """Compile complete passport response for an employee."""
        employee = db.query(EmployeeProfile).filter(EmployeeProfile.id == employee_id).first()
        if not employee:
            raise ValueError(f"Employee {employee_id} not found")

        successor = None
        if employee.assigned_successor_id:
            successor = db.query(EmployeeProfile).filter(
                EmployeeProfile.id == employee.assigned_successor_id,
                EmployeeProfile.project_id == employee.project_id,
            ).first()

        employee_resp = EmployeeProfileResponse.model_validate(employee)
        employee_resp.successor_name = successor.name if successor else None
        successor_resp = EmployeeProfileResponse.model_validate(successor) if successor else None

        timeline = db.query(WorkTimelineEvent).filter(
            WorkTimelineEvent.employee_id == employee_id
        ).order_by(WorkTimelineEvent.timestamp.desc()).all()

        commits = db.query(CommitRecord).filter(
            CommitRecord.employee_id == employee_id
        ).all()

        prs = db.query(PullRequestRecord).filter(
            PullRequestRecord.employee_id == employee_id
        ).all()

        apis = db.query(APIEndpointRecord).filter(
            APIEndpointRecord.employee_id == employee_id
        ).all()

        schemas = [
            self._serialize_schema_record(rec)
            for rec in db.query(DatabaseSchemaRecord).filter(
                DatabaseSchemaRecord.employee_id == employee_id
            ).all()
        ]

        bugs = db.query(BugDebtItem).filter(
            BugDebtItem.employee_id == employee_id
        ).all()

        blockers = db.query(BlockerItem).filter(
            BlockerItem.employee_id == employee_id
        ).all()

        gaps = db.query(KnowledgeGapItem).filter(
            KnowledgeGapItem.employee_id == employee_id
        ).all()

        name_parts = (employee.name or "").strip().split()
        first_name = name_parts[0] if name_parts else ""
        tasks = (
            db.query(Task).filter(
                Task.project_id == employee.project_id,
                Task.owner.ilike(f"%{first_name}%")
            ).all()
            if first_name
            else []
        )

        decisions = db.query(Decision).filter(
            Decision.project_id == employee.project_id
        ).all()

        actions = db.query(ContinuationActionItem).filter(
            ContinuationActionItem.project_id == employee.project_id,
            ContinuationActionItem.departing_employee_id == employee_id
        ).all()

        return {
            "employee": employee_resp,
            "successor": successor_resp,
            "timeline": timeline,
            "commits": commits,
            "pull_requests": prs,
            "api_endpoints": apis,
            "schema_records": schemas,
            "bugs_and_debt": bugs,
            "blockers": blockers,
            "knowledge_gaps": gaps,
            "tasks": tasks,
            "decisions": decisions,
            "continuation_plan": actions
        }

    def _serialize_handover(
        self,
        handover: EmployeeHandover,
        db: Session,
        *,
        emp_map: Optional[Dict[int, EmployeeProfile]] = None,
        commits_by_emp: Optional[Dict[int, int]] = None,
        bugs_by_emp: Optional[Dict[int, int]] = None,
        gaps_by_emp: Optional[Dict[int, int]] = None,
    ) -> Dict[str, Any]:
        """Serializes an explicit directional EmployeeHandover with departing/successor metadata."""
        if emp_map is not None:
            departing = emp_map.get(handover.departing_employee_id)
            successor = emp_map.get(handover.successor_employee_id) if handover.successor_employee_id else None
        else:
            departing = db.query(EmployeeProfile).filter(EmployeeProfile.id == handover.departing_employee_id).first()
            successor = (
                db.query(EmployeeProfile).filter(EmployeeProfile.id == handover.successor_employee_id).first()
                if handover.successor_employee_id
                else None
            )
        if commits_by_emp is not None:
            commits_count = int(commits_by_emp.get(handover.departing_employee_id, 0))
        else:
            commits_count = db.query(CommitRecord).filter(
                CommitRecord.project_id == handover.project_id,
                CommitRecord.employee_id == handover.departing_employee_id,
            ).count()
        if bugs_by_emp is not None:
            bugs_count = int(bugs_by_emp.get(handover.departing_employee_id, 0))
        else:
            bugs_count = db.query(BugDebtItem).filter(
                BugDebtItem.project_id == handover.project_id,
                BugDebtItem.employee_id == handover.departing_employee_id,
            ).count()
        if gaps_by_emp is not None:
            gaps_count = int(gaps_by_emp.get(handover.departing_employee_id, 0))
        else:
            gaps_count = db.query(KnowledgeGapItem).filter(
                KnowledgeGapItem.project_id == handover.project_id,
                KnowledgeGapItem.employee_id == handover.departing_employee_id,
            ).count()

        return EmployeeHandoverResponse(
            id=handover.id,
            project_id=handover.project_id,
            departing_employee_id=handover.departing_employee_id,
            successor_employee_id=handover.successor_employee_id,
            departing_employee_name=departing.name if departing else f"Employee #{handover.departing_employee_id}",
            departing_role_title=departing.role_title if departing else None,
            successor_employee_name=successor.name if successor else None,
            successor_role_title=successor.role_title if successor else None,
            status=handover.status,
            initiation_notes=handover.initiation_notes,
            evidence_reviewed_at=handover.evidence_reviewed_at,
            acknowledged_at=handover.acknowledged_at,
            acknowledged_by_name=handover.acknowledged_by_name,
            acknowledgement_comments=handover.acknowledgement_comments,
            completed_at=handover.completed_at,
            created_at=handover.created_at,
            updated_at=handover.updated_at,
            commits_count=commits_count,
            bugs_count=bugs_count,
            knowledge_gaps_count=gaps_count,
        ).model_dump()

    def _ensure_legacy_handovers_synced(self, project_id: int, db: Session) -> None:
        """
        Backfills explicit EmployeeHandover rows for any existing EmployeeProfile that already
        had assigned_successor_id set before the employee_handovers table was added.
        Never promotes profiles whose handover_status is merely EVIDENCE_REVIEW with no successor.
        """
        legacy_departing = (
            db.query(EmployeeProfile)
            .filter(
                EmployeeProfile.project_id == project_id,
                EmployeeProfile.assigned_successor_id.isnot(None),
            )
            .all()
        )
        created_any = False
        for emp in legacy_departing:
            if emp.assigned_successor_id == emp.id:
                continue
            existing = (
                db.query(EmployeeHandover)
                .filter(
                    EmployeeHandover.project_id == project_id,
                    EmployeeHandover.departing_employee_id == emp.id,
                    EmployeeHandover.successor_employee_id == emp.assigned_successor_id,
                )
                .first()
            )
            if not existing:
                ack_event = (
                    db.query(WorkTimelineEvent)
                    .filter(
                        WorkTimelineEvent.project_id == project_id,
                        WorkTimelineEvent.employee_id == emp.id,
                        WorkTimelineEvent.event_type == "handover_acknowledged",
                    )
                    .order_by(WorkTimelineEvent.id.desc())
                    .first()
                )
                succ = db.query(EmployeeProfile).filter(EmployeeProfile.id == emp.assigned_successor_id).first()
                is_ack_state = emp.handover_status in (
                    HandoverLifecycleStatus.ACKNOWLEDGED.value,
                    HandoverLifecycleStatus.COMPLETED.value,
                )
                effective_status = (
                    emp.handover_status
                    if emp.handover_status != HandoverLifecycleStatus.EVIDENCE_REVIEW.value
                    else HandoverLifecycleStatus.HANDOVER_INITIATED.value
                )
                handover = EmployeeHandover(
                    project_id=project_id,
                    departing_employee_id=emp.id,
                    successor_employee_id=emp.assigned_successor_id,
                    status=effective_status,
                    initiation_notes="Migrated from existing handover assignment.",
                    evidence_reviewed_at=datetime.now(timezone.utc),
                    acknowledged_at=(ack_event.created_at if ack_event else (datetime.now(timezone.utc) if is_ack_state else None)),
                    acknowledged_by_name=(succ.name if (is_ack_state and succ) else None),
                    acknowledgement_comments=(ack_event.description if ack_event else None),
                    completed_at=(datetime.now(timezone.utc) if emp.handover_status == HandoverLifecycleStatus.COMPLETED.value else None),
                )
                db.add(handover)
                created_any = True
        if created_any:
            db.commit()

    def list_project_handovers(self, project_id: int, db: Session) -> List[Dict[str, Any]]:
        """List explicit directional handovers for a project using batched aggregations."""
        self._ensure_legacy_handovers_synced(project_id, db)
        handovers = (
            db.query(EmployeeHandover)
            .filter(EmployeeHandover.project_id == project_id)
            .order_by(EmployeeHandover.updated_at.desc(), EmployeeHandover.id.desc())
            .all()
        )
        if not handovers:
            return []
        from sqlalchemy import func
        emp_map = {
            e.id: e
            for e in db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project_id).all()
        }
        commits_by_emp = dict(
            db.query(CommitRecord.employee_id, func.count(CommitRecord.id))
            .filter(CommitRecord.project_id == project_id)
            .group_by(CommitRecord.employee_id)
            .all()
        )
        bugs_by_emp = dict(
            db.query(BugDebtItem.employee_id, func.count(BugDebtItem.id))
            .filter(BugDebtItem.project_id == project_id)
            .group_by(BugDebtItem.employee_id)
            .all()
        )
        gaps_by_emp = dict(
            db.query(KnowledgeGapItem.employee_id, func.count(KnowledgeGapItem.id))
            .filter(KnowledgeGapItem.project_id == project_id)
            .group_by(KnowledgeGapItem.employee_id)
            .all()
        )
        return [
            self._serialize_handover(
                h,
                db,
                emp_map=emp_map,
                commits_by_emp=commits_by_emp,
                bugs_by_emp=bugs_by_emp,
                gaps_by_emp=gaps_by_emp,
            )
            for h in handovers
        ]

    def get_incoming_workspace(
        self,
        project_id: int,
        db: Session,
        handover_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Builds the Incoming Workspace strictly from the departing employee's reconstructed
        knowledge for the selected directional handover (never the successor's commits/profile).
        """
        self._ensure_legacy_handovers_synced(project_id, db)

        query = db.query(EmployeeHandover).filter(EmployeeHandover.project_id == project_id)
        if handover_id is not None:
            handover = query.filter(EmployeeHandover.id == handover_id).first()
            if not handover:
                raise ValueError("Handover record not found in this project.")
        else:
            handover = query.order_by(EmployeeHandover.updated_at.desc(), EmployeeHandover.id.desc()).first()

        if not handover:
            return {
                "handover": None,
                "passport": None,
                "approved_reports": [],
            }

        # Strictly compile the DEPARTING employee's knowledge passport
        passport = self.get_full_passport(handover.departing_employee_id, db)

        # Scope approved formal handover reports to departing employee (or project-wide fallback)
        from sqlalchemy.orm import selectinload
        project = db.query(Project).filter(Project.id == project_id).first()
        reports = (
            db.query(HandoverReport)
            .options(
                selectinload(HandoverReport.creator),
                selectinload(HandoverReport.reviews).selectinload(Review.reviewer),
            )
            .filter(
                HandoverReport.project_id == project_id,
                HandoverReport.status == ReportStatus.APPROVED.value,
                (HandoverReport.departing_employee_id == handover.departing_employee_id)
                | (HandoverReport.departing_employee_id.is_(None)),
            )
            .order_by(HandoverReport.version.desc())
            .all()
        )
        scoped_approved_reports = [
            r for r in reports if r.departing_employee_id == handover.departing_employee_id
        ]
        approved_reports = [
            HandoverResponse(
                id=r.id,
                project_id=r.project_id,
                project_name=project.name if project else None,
                created_by=r.created_by,
                creator_name=r.creator.name if r.creator else "Unknown",
                title=r.title,
                report_content=r.report_content,
                status=r.status,
                version=r.version,
                view_mode=r.view_mode,
                created_at=r.created_at,
                updated_at=r.updated_at,
                departing_employee_id=r.departing_employee_id,
                successor_id=r.successor_id,
                reviews=[
                    ReviewResponse(
                        id=rev.id,
                        report_id=rev.report_id,
                        reviewer_id=rev.reviewer_id,
                        reviewer_name=rev.reviewer.name if rev.reviewer else "Unknown",
                        action=rev.action,
                        comments=rev.comments,
                        created_at=rev.created_at,
                    )
                    for rev in r.reviews
                ],
            ).model_dump()
            for r in reports
        ]

        latest_snapshot = (
            db.query(HandoverSnapshot)
            .filter(HandoverSnapshot.handover_id == handover.id)
            .order_by(HandoverSnapshot.id.desc())
            .first()
        )

        tasks_total = len(passport.get("continuation_plan") or [])
        tasks_completed = len([a for a in (passport.get("continuation_plan") or []) if getattr(a, "is_completed", False)])
        task_pct = round((tasks_completed / tasks_total) * 100) if tasks_total > 0 else 0
        has_ack = bool(handover.acknowledged_at)
        has_approved = len(scoped_approved_reports) > 0 or handover.status in (
            HandoverLifecycleStatus.APPROVED.value,
            HandoverLifecycleStatus.COMPLETED.value,
        )
        ack_pts = 25 if has_ack else 0
        app_pts = 25 if has_approved else 0
        overall_pct = min(100, round(task_pct * 0.5) + ack_pts + app_pts)

        return {
            "handover": self._serialize_handover(handover, db),
            "passport": passport,
            "approved_reports": approved_reports,
            "snapshot": {
                "id": latest_snapshot.id,
                "snapshot_reason": latest_snapshot.snapshot_reason,
                "created_at": latest_snapshot.created_at.isoformat() if latest_snapshot.created_at else None,
            } if latest_snapshot else None,
            "readiness": {
                "tasks_completed": tasks_completed,
                "tasks_total": tasks_total,
                "task_completion_pct": task_pct,
                "has_acknowledged": has_ack,
                "has_approved_handover": has_approved,
                "bugs_count": len(passport.get("bugs_and_debt") or []),
                "knowledge_gaps_count": len(passport.get("knowledge_gaps") or []),
                "overall_readiness_pct": overall_pct,
                "calculation_formula": "50% continuation checklist completion + 25% explicit successor acknowledgment + 25% manager approval/approved report",
            },
        }

    def initiate_handover(
        self,
        project_id: int,
        departing_id: int,
        successor_id: Optional[int],
        notes: Optional[str],
        db: Session,
        initiated_by_user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Manager initiates explicit directional handover from departing_id -> successor_id."""
        emp = db.query(EmployeeProfile).filter(
            EmployeeProfile.id == departing_id,
            EmployeeProfile.project_id == project_id,
        ).first()
        if not emp:
            raise ValueError("Departing employee not found in this project")

        if successor_id:
            succ = db.query(EmployeeProfile).filter(
                EmployeeProfile.id == successor_id,
                EmployeeProfile.project_id == project_id,
            ).first()
            if not succ:
                raise ValueError("Designated successor must belong to the same project")
            if successor_id == departing_id:
                raise ValueError("Departing employee and successor must be different profiles")
            emp.assigned_successor_id = successor_id

        now_dt = datetime.now(timezone.utc)
        emp.handover_status = HandoverLifecycleStatus.HANDOVER_INITIATED.value
        emp.handover_initiation_date = now_dt.isoformat()

        # Upsert explicit directional EmployeeHandover record (never swapping departing/successor)
        handover = (
            db.query(EmployeeHandover)
            .filter(
                EmployeeHandover.project_id == project_id,
                EmployeeHandover.departing_employee_id == departing_id,
                EmployeeHandover.successor_employee_id == successor_id,
                EmployeeHandover.status != HandoverLifecycleStatus.COMPLETED.value,
            )
            .first()
        )
        if not handover:
            handover = EmployeeHandover(
                project_id=project_id,
                departing_employee_id=departing_id,
                successor_employee_id=successor_id,
                initiated_by_user_id=initiated_by_user_id,
                status=HandoverLifecycleStatus.HANDOVER_INITIATED.value,
                initiation_notes=notes,
                evidence_reviewed_at=now_dt,
            )
            db.add(handover)
        else:
            handover.initiation_notes = notes or handover.initiation_notes
            handover.evidence_reviewed_at = now_dt
            if handover.status in (
                HandoverLifecycleStatus.ACTIVE.value,
                HandoverLifecycleStatus.ANALYSING.value,
                HandoverLifecycleStatus.EVIDENCE_REVIEW.value,
            ):
                handover.status = HandoverLifecycleStatus.HANDOVER_INITIATED.value

        # Timeline event on departing employee
        event = WorkTimelineEvent(
            project_id=project_id,
            employee_id=departing_id,
            timestamp=now_dt.isoformat(),
            event_type="handover_initiated",
            title="Handover Initiated by Management",
            description=notes or "Official transition handover process initiated.",
            source_reference="Management Governance Action",
            verification_status=VerificationStatus.VERIFIED.value,
        )
        db.add(event)
        db.flush()

        # Reconstruct departing employee's passport (preserving HANDOVER_INITIATED state and enriching onboarding plan)
        passport_payload = self.reconstruct_employee_knowledge(departing_id, db)
        handover.evidence_reviewed_at = datetime.now(timezone.utc)

        # Persist immutable handover snapshot
        try:
            def _attr(obj: Any, key: str, default: Any = None) -> Any:
                if obj is None:
                    return default
                return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)

            snap_emp = passport_payload.get("employee")
            snapshot_body = {
                "departing_employee": {
                    "id": _attr(snap_emp, "id"),
                    "name": _attr(snap_emp, "name"),
                    "role_title": _attr(snap_emp, "role_title"),
                    "responsibilities": _attr(snap_emp, "responsibilities", []),
                    "contribution_summary": _attr(snap_emp, "contribution_summary", ""),
                } if snap_emp else {},
                "commits_count": len(passport_payload.get("commits") or []),
                "prs_count": len(passport_payload.get("pull_requests") or []),
                "apis": [
                    {
                        "method": _attr(a, "method", "GET"),
                        "path": _attr(a, "endpoint_path", ""),
                        "module": _attr(a, "backend_module", ""),
                        "description": _attr(a, "description", ""),
                    }
                    for a in (passport_payload.get("api_endpoints") or [])
                ],
                "schemas": [
                    {"model": _attr(s, "model_name", ""), "table": _attr(s, "table_name", "")}
                    for s in (passport_payload.get("schema_records") or [])
                ],
                "bugs_and_debt": [
                    {
                        "code": _attr(b, "issue_code", ""),
                        "title": _attr(b, "title", ""),
                        "classification": _attr(b, "classification", ""),
                        "severity": _attr(b, "severity", ""),
                    }
                    for b in (passport_payload.get("bugs_and_debt") or [])
                ],
                "knowledge_gaps": [
                    {
                        "title": _attr(g, "title", ""),
                        "category": _attr(g, "category", ""),
                        "severity": _attr(g, "severity", ""),
                    }
                    for g in (passport_payload.get("knowledge_gaps") or [])
                ],
                "captured_at": datetime.now(timezone.utc).isoformat(),
            }
            db.add(
                HandoverSnapshot(
                    handover_id=handover.id,
                    project_id=project_id,
                    departing_employee_id=departing_id,
                    successor_id=successor_id,
                    snapshot_reason="handover_initiated",
                    snapshot_json=snapshot_body,
                    created_by=initiated_by_user_id,
                )
            )
        except Exception as snap_err:
            logger.warning("HandoverSnapshot creation notice: %s", type(snap_err).__name__)

        db.commit()
        try:
            from app.services.graph_builder import graph_builder
            graph_builder.rebuild_project_graph(project_id, db)
            db.commit()
        except Exception as graph_err:
            logger.warning("Knowledge Graph rebuild notice after completion: %s", type(graph_err).__name__)
        db.refresh(handover)

        passport_payload["handover"] = self._serialize_handover(handover, db)
        return passport_payload

    def acknowledge_handover(
        self,
        employee_id: int,
        comments: Optional[str],
        db: Session,
        handover_id: Optional[int] = None,
        actor_user: Optional[User] = None,
    ) -> Dict[str, Any]:
        """Authorized successor or manager explicitly acknowledges receipt of handover."""
        emp = db.query(EmployeeProfile).filter(EmployeeProfile.id == employee_id).first()
        if not emp:
            raise ValueError("Employee not found")

        handover = None
        if handover_id is not None:
            handover = (
                db.query(EmployeeHandover)
                .filter(
                    EmployeeHandover.id == handover_id,
                    EmployeeHandover.project_id == emp.project_id,
                )
                .first()
            )
            if not handover:
                raise ValueError("Specified handover record not found in this project")
            if handover.departing_employee_id != employee_id:
                raise ValueError("Handover does not belong to the specified departing employee")
        else:
            self._ensure_legacy_handovers_synced(emp.project_id, db)
            handover = (
                db.query(EmployeeHandover)
                .filter(
                    EmployeeHandover.project_id == emp.project_id,
                    EmployeeHandover.departing_employee_id == employee_id,
                )
                .order_by(EmployeeHandover.updated_at.desc(), EmployeeHandover.id.desc())
                .first()
            )

        if not handover and emp.handover_status == HandoverLifecycleStatus.ACTIVE.value and not emp.assigned_successor_id:
            raise ValueError("Cannot acknowledge handover before handover has been initiated")

        # Verify explicit project-scoped authorization when an actor user is present
        if actor_user is not None:
            project = db.query(Project).filter(Project.id == emp.project_id).first()
            eff_role = get_effective_project_role(emp.project_id, actor_user, db)
            is_demo_mismatch = bool(is_demo_account(actor_user) and project and not project.is_demo and project.owner_id != actor_user.id)
            if is_demo_mismatch:
                raise PermissionError("Demo account cannot acknowledge private user handovers.")
            is_privileged = bool(
                (eff_role in (UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value))
                or (project and project.owner_id == actor_user.id)
            )
            if not is_privileged:
                succ_id = handover.successor_employee_id if handover else emp.assigned_successor_id
                succ = (
                    db.query(EmployeeProfile).filter(
                        EmployeeProfile.id == succ_id,
                        EmployeeProfile.project_id == emp.project_id,
                    ).first()
                    if succ_id
                    else None
                )
                is_designated_successor = bool(succ and succ.user_id == actor_user.id)
                if succ and succ.user_id:
                    if not is_designated_successor:
                        raise PermissionError("Only the designated successor or project manager can acknowledge this handover.")
                else:
                    is_authorized_incoming = eff_role in (UserRole.PROJECT_MANAGER.value, UserRole.INCOMING_MEMBER.value)
                    if not is_authorized_incoming:
                        raise PermissionError("Only the designated successor or project manager can acknowledge this handover.")

        now_dt = datetime.now(timezone.utc)
        ack_name = actor_user.name if actor_user else "Authorized Successor"
        if handover:
            handover.status = HandoverLifecycleStatus.ACKNOWLEDGED.value
            handover.acknowledged_at = now_dt
            handover.acknowledged_by_user_id = actor_user.id if actor_user else None
            handover.acknowledged_by_name = ack_name
            handover.acknowledgement_comments = comments

        emp.handover_status = HandoverLifecycleStatus.ACKNOWLEDGED.value

        event = WorkTimelineEvent(
            project_id=emp.project_id,
            employee_id=employee_id,
            timestamp=now_dt.isoformat(),
            event_type="handover_acknowledged",
            title="Handover Acknowledged by Successor",
            description=comments or "Incoming developer confirmed receipt of handover dossier and continuation checklist.",
            source_reference="Successor Portal Sign-off",
            verification_status=VerificationStatus.VERIFIED.value,
        )
        db.add(event)
        db.commit()
        try:
            from app.services.graph_builder import graph_builder
            graph_builder.rebuild_project_graph(emp.project_id, db)
            db.commit()
        except Exception as graph_err:
            logger.warning("Knowledge Graph rebuild notice after ack: %s", type(graph_err).__name__)

        return {
            "status": "success",
            "handover_status": emp.handover_status,
            "acknowledged_at": now_dt.isoformat(),
            "acknowledged_by": ack_name,
            "handover_id": handover.id if handover else None,
        }

    def complete_handover(
        self,
        handover_id: int,
        project_id: int,
        comments: Optional[str],
        db: Session,
        actor_user: Optional[User] = None,
    ) -> Dict[str, Any]:
        """Explicitly finalizes an acknowledged handover as COMPLETED."""
        handover = (
            db.query(EmployeeHandover)
            .filter(
                EmployeeHandover.id == handover_id,
                EmployeeHandover.project_id == project_id,
            )
            .first()
        )
        if not handover:
            raise ValueError("Handover not found in this project")
        if handover.status not in (
            HandoverLifecycleStatus.ACKNOWLEDGED.value,
            HandoverLifecycleStatus.COMPLETED.value,
        ):
            raise ValueError("Handover must be formally acknowledged by successor before marking completed")

        now_dt = datetime.now(timezone.utc)
        handover.status = HandoverLifecycleStatus.COMPLETED.value
        handover.completed_at = handover.completed_at or now_dt

        emp = db.query(EmployeeProfile).filter(EmployeeProfile.id == handover.departing_employee_id).first()
        if emp:
            emp.handover_status = HandoverLifecycleStatus.COMPLETED.value

        db.add(
            WorkTimelineEvent(
                project_id=project_id,
                employee_id=handover.departing_employee_id,
                timestamp=now_dt.isoformat(),
                event_type="handover_completed",
                title="Handover Formally Completed",
                description=comments or "Onboarding sign-off and knowledge transition completed.",
                source_reference=f"Handover #{handover.id}",
                verification_status=VerificationStatus.VERIFIED.value,
            )
        )
        db.commit()
        try:
            from app.services.graph_builder import graph_builder
            graph_builder.rebuild_project_graph(project_id, db)
            db.commit()
        except Exception as graph_err:
            logger.warning("Knowledge Graph rebuild notice after completion: %s", type(graph_err).__name__)
        db.refresh(handover)
        return self._serialize_handover(handover, db)

    def transition_handover(
        self,
        handover_id: int,
        project_id: int,
        action: str,
        comments: Optional[str],
        db: Session,
        actor_user: Optional[User] = None,
    ) -> Dict[str, Any]:
        """Validated lifecycle state machine transition for an explicit EmployeeHandover."""
        handover = (
            db.query(EmployeeHandover)
            .filter(EmployeeHandover.id == handover_id, EmployeeHandover.project_id == project_id)
            .first()
        )
        if not handover:
            raise ValueError("Handover not found in this project")

        act_norm = (action or "").strip().lower()
        target_map = {
            "submit_review": HandoverLifecycleStatus.PENDING_APPROVAL.value,
            "approve": HandoverLifecycleStatus.APPROVED.value,
            "request_changes": HandoverLifecycleStatus.EVIDENCE_REVIEW.value,
            "reopen": HandoverLifecycleStatus.HANDOVER_INITIATED.value,
            "cancel": "CANCELLED",
        }
        if act_norm not in target_map:
            raise ValueError(f"Unsupported transition action '{action}'. Allowed: {sorted(target_map.keys())}")
        if handover.status == HandoverLifecycleStatus.COMPLETED.value and act_norm != "reopen":
            raise ValueError("Completed handovers can only be transitioned via 'reopen'.")

        new_status = target_map[act_norm]
        now_dt = datetime.now(timezone.utc)
        handover.status = new_status
        if new_status == HandoverLifecycleStatus.EVIDENCE_REVIEW.value:
            handover.evidence_reviewed_at = now_dt

        emp = db.query(EmployeeProfile).filter(EmployeeProfile.id == handover.departing_employee_id).first()
        if emp and emp.handover_status != HandoverLifecycleStatus.COMPLETED.value and new_status != "CANCELLED":
            emp.handover_status = new_status

        actor_name = actor_user.name if actor_user else "Project Manager"
        db.add(
            WorkTimelineEvent(
                project_id=project_id,
                employee_id=handover.departing_employee_id,
                timestamp=now_dt.isoformat(),
                event_type=f"handover_{act_norm}",
                title=f"Handover status -> {new_status}",
                description=comments or f"{actor_name} executed lifecycle transition '{act_norm}'.",
                source_reference=f"Handover #{handover.id}",
                verification_status=VerificationStatus.VERIFIED.value,
            )
        )
        db.commit()
        try:
            from app.services.graph_builder import graph_builder
            graph_builder.rebuild_project_graph(project_id, db)
            db.commit()
        except Exception as graph_err:
            logger.warning("Knowledge Graph rebuild notice after completion: %s", type(graph_err).__name__)
        db.refresh(handover)
        return self._serialize_handover(handover, db)

    def _seed_employee_api_inventory(self, employee: EmployeeProfile, db: Session):
        """Seed API inventory attributed to backend developer."""
        apis = [
            {
                "method": "POST",
                "endpoint_path": "/api/auth/login",
                "description": "Authenticates student/staff credentials and returns JWT bearer access token.",
                "backend_module": "Authentication",
                "request_params": {},
                "request_body": {"email": "string", "password": "string"},
                "response_structure": {"access_token": "string", "token_type": "bearer", "user": "object"},
                "auth_required": False,
                "permissions_required": "Public",
                "database_tables": ["users"],
                "frontend_callers": ["LoginPage.tsx", "Navbar.tsx"],
                "test_coverage_status": "COVERED",
                "implementation_status": "COMPLETED",
                "source_reference": "backend/app/api/auth.py (Commit a1b2c3d4)",
                "last_modified": "2025-10-24"
            },
            {
                "method": "POST",
                "endpoint_path": "/api/auth/register",
                "description": "Registers new user profile with bcrypt password hash and role assignment.",
                "backend_module": "Authentication",
                "request_params": {},
                "request_body": {"name": "string", "email": "string", "password": "string", "role": "string"},
                "response_structure": {"id": "int", "name": "string", "email": "string"},
                "auth_required": False,
                "permissions_required": "Public",
                "database_tables": ["users"],
                "frontend_callers": ["LoginPage.tsx"],
                "test_coverage_status": "COVERED",
                "implementation_status": "COMPLETED",
                "source_reference": "backend/app/api/auth.py (Commit a1b2c3d4)",
                "last_modified": "2025-10-24"
            },
            {
                "method": "GET",
                "endpoint_path": "/api/users/me",
                "description": "Retrieves the currently authenticated session profile.",
                "backend_module": "Authentication",
                "request_params": {},
                "request_body": {},
                "response_structure": {"id": "int", "name": "string", "email": "string", "role": "string"},
                "auth_required": True,
                "permissions_required": "Authenticated",
                "database_tables": ["users"],
                "frontend_callers": ["AuthContext.tsx"],
                "test_coverage_status": "COVERED",
                "implementation_status": "COMPLETED",
                "source_reference": "backend/app/api/auth.py",
                "last_modified": "2025-10-24"
            },
            {
                "method": "POST",
                "endpoint_path": "/api/payments/checkout",
                "description": "Initiates campus fee payment session with third-party gateway.",
                "backend_module": "Payment",
                "request_params": {},
                "request_body": {"student_id": "int", "amount": "float", "fee_type": "string"},
                "response_structure": {"session_id": "string", "checkout_url": "string"},
                "auth_required": True,
                "permissions_required": "STUDENT, ADMIN",
                "database_tables": ["fee_records", "payment_transactions"],
                "frontend_callers": ["FeePaymentModal.tsx"],
                "test_coverage_status": "MISSING_TESTS",
                "implementation_status": "PARTIALLY_IMPLEMENTED",
                "source_reference": "backend/app/api/payments.py (PR #51 - Draft)",
                "last_modified": "2025-10-22"
            },
            {
                "method": "POST",
                "endpoint_path": "/api/payments/webhook",
                "description": "Receives Stripe/gateway payment notifications and marks fees settled.",
                "backend_module": "Payment",
                "request_params": {},
                "request_body": {"event": "object"},
                "response_structure": {"status": "success"},
                "auth_required": False,
                "permissions_required": "Signature Verified",
                "database_tables": ["payment_transactions", "audit_logs"],
                "frontend_callers": [],
                "test_coverage_status": "MISSING_TESTS",
                "implementation_status": "NEEDS_TESTING",
                "source_reference": "backend/app/api/payments.py (Commit j9k0l1m2)",
                "last_modified": "2025-10-22"
            },
            {
                "method": "POST",
                "endpoint_path": "/api/auth/forgot-password",
                "description": "Dispatches secure password reset token via SMTP campus mail.",
                "backend_module": "Authentication",
                "request_params": {},
                "request_body": {"email": "string"},
                "response_structure": {"message": "Reset link sent"},
                "auth_required": False,
                "permissions_required": "Public",
                "database_tables": ["users", "password_resets"],
                "frontend_callers": ["ForgotPasswordModal.tsx"],
                "test_coverage_status": "MISSING_TESTS",
                "implementation_status": "NOT_IMPLEMENTED",
                "source_reference": "Sprint task board TSK-103",
                "last_modified": "2025-10-20"
            }
        ]

        for item in apis:
            rec = APIEndpointRecord(
                project_id=employee.project_id,
                employee_id=employee.id,
                method=item["method"],
                endpoint_path=item["endpoint_path"],
                description=item["description"],
                backend_module=item["backend_module"],
                request_params=item["request_params"],
                request_body=item["request_body"],
                response_structure=item["response_structure"],
                auth_required=item["auth_required"],
                permissions_required=item["permissions_required"],
                database_tables=item["database_tables"],
                frontend_callers=item["frontend_callers"],
                test_coverage_status=item["test_coverage_status"],
                implementation_status=item["implementation_status"],
                source_reference=item["source_reference"],
                last_modified=item["last_modified"]
            )
            db.add(rec)

    def _serialize_schema_record(self, rec: DatabaseSchemaRecord) -> Dict[str, Any]:
        """Normalizes DB schema records (including legacy string or malformed foreign_keys) without mutating DB."""
        raw_fk = rec.foreign_keys
        normalized_fks = normalize_foreign_keys(raw_fk, drop_malformed=True)
        if isinstance(raw_fk, list):
            non_empty_raw = sum(
                1 for item in raw_fk
                if item is not None and not (isinstance(item, str) and not item.strip())
            )
            if len(normalized_fks) < non_empty_raw:
                logger.warning(
                    "Dropped %s malformed legacy foreign_key entries on schema_record id=%s",
                    non_empty_raw - len(normalized_fks),
                    rec.id,
                )
        return {
            "id": rec.id,
            "project_id": rec.project_id,
            "employee_id": rec.employee_id,
            "model_name": rec.model_name,
            "table_name": rec.table_name,
            "description": rec.description,
            "columns": rec.columns if rec.columns is not None else [],
            "relationships": rec.relationships if rec.relationships is not None else [],
            "foreign_keys": normalized_fks,
            "indexes": rec.indexes if rec.indexes is not None else [],
            "migration_script": rec.migration_script,
            "is_pending": bool(rec.is_pending) if rec.is_pending is not None else False,
            "dependent_modules": rec.dependent_modules if rec.dependent_modules is not None else [],
        }

    def _seed_employee_schema_records(self, employee: EmployeeProfile, db: Session):
        """Seed database schema models developed by employee."""
        schemas = [
            {
                "model_name": "User",
                "table_name": "users",
                "description": "Core authentication identity and role permissions table.",
                "columns": [
                    {"name": "id", "type": "Integer", "nullable": False, "primary_key": True},
                    {"name": "name", "type": "String(100)", "nullable": False},
                    {"name": "email", "type": "String(120)", "unique": True, "nullable": False},
                    {"name": "password_hash", "type": "String(255)", "nullable": False},
                    {"name": "role", "type": "String(50)", "default": "TEAM_MEMBER"}
                ],
                "relationships": [{"target": "projects", "type": "one-to-many"}, {"target": "memberships", "type": "one-to-many"}],
                "foreign_keys": [],
                "indexes": ["ix_users_email", "ix_users_id"],
                "migration_script": "alembic/versions/7d4760ba951b_initial_schema.py",
                "is_pending": False,
                "dependent_modules": ["Authentication", "Projects", "Permissions"]
            },
            {
                "model_name": "StudentProfile",
                "table_name": "student_profiles",
                "description": "Student academic enrolment and department affiliation records.",
                "columns": [
                    {"name": "id", "type": "Integer", "primary_key": True},
                    {"name": "user_id", "type": "Integer", "foreign_key": "users.id"},
                    {"name": "matric_number", "type": "String(50)", "unique": True},
                    {"name": "department_id", "type": "Integer", "foreign_key": "departments.id"},
                    {"name": "year_of_study", "type": "Integer"}
                ],
                "relationships": [{"target": "user", "type": "many-to-one"}, {"target": "department", "type": "many-to-one"}],
                "foreign_keys": [
                    {
                        "column": "user_id",
                        "target_table": "users",
                        "target_column": "id",
                        "references": "users.id",
                    },
                    {
                        "column": "department_id",
                        "target_table": "departments",
                        "target_column": "id",
                        "references": "departments.id",
                    },
                ],
                "indexes": ["ix_students_matric"],
                "migration_script": "alembic/versions/init_schema.py",
                "is_pending": False,
                "dependent_modules": ["Students", "Courses", "FeeManagement"]
            },
            {
                "model_name": "PaymentTransaction",
                "table_name": "payment_transactions",
                "description": "Records gateway checkout attempts, payment statuses, and transaction reference codes.",
                "columns": [
                    {"name": "id", "type": "Integer", "primary_key": True},
                    {"name": "student_id", "type": "Integer", "foreign_key": "student_profiles.id"},
                    {"name": "amount", "type": "Float", "nullable": False},
                    {"name": "gateway_ref", "type": "String(100)", "unique": True},
                    {"name": "status", "type": "String(50)", "default": "PENDING"}
                ],
                "relationships": [{"target": "student", "type": "many-to-one"}],
                "foreign_keys": [
                    {
                        "column": "student_id",
                        "target_table": "student_profiles",
                        "target_column": "id",
                        "references": "student_profiles.id",
                    },
                ],
                "indexes": ["ix_payments_gateway_ref"],
                "migration_script": "Draft in PR #51",
                "is_pending": True,
                "dependent_modules": ["FeeCollection", "FinanceOffice"]
            }
        ]

        for s in schemas:
            rec = DatabaseSchemaRecord(
                project_id=employee.project_id,
                employee_id=employee.id,
                model_name=s["model_name"],
                table_name=s["table_name"],
                description=s["description"],
                columns=s["columns"],
                relationships=s["relationships"],
                foreign_keys=s["foreign_keys"],
                indexes=s["indexes"],
                migration_script=s["migration_script"],
                is_pending=s["is_pending"],
                dependent_modules=s["dependent_modules"]
            )
            db.add(rec)

    def _seed_employee_bugs_and_debt(self, employee: EmployeeProfile, db: Session):
        """Seed unresolved bugs and technical debt items."""
        bugs = [
            {
                "issue_code": "BUG-201",
                "title": "Payment Gateway Sandbox Webhook Fails HMAC Verification",
                "description": "Incoming test webhooks fail signature validation because merchant secret key is missing from environment config.",
                "classification": BugClassification.CONFIRMED_UNRESOLVED.value,
                "severity": PriorityLevel.CRITICAL.value,
                "priority": PriorityLevel.CRITICAL.value,
                "affected_module": "Payment",
                "file_path": "backend/app/api/payments.py",
                "line_number": 88,
                "evidence_snippet": "meeting_notes.txt: 'Quote from Rahul: We cannot test simulated credit card or UPI transactions until finance provides test keys.'",
                "investigation_performed": "Validated HMAC hashing algorithm with mock secret. Algorithm works; actual merchant secret key is blocked by finance office.",
                "fixes_attempted": "Created mock verification bypass for local testing; removed before production staging.",
                "why_unresolved": "Blocked waiting for finance office to provision merchant portal test credentials.",
                "recommended_next_action": "Contact Sarah (PM) to follow up with finance director for merchant portal credentials.",
                "confidence_level": "HIGH"
            },
            {
                "issue_code": "BUG-202",
                "title": "Token Expiry Discrepancy on UTC vs Local Timezone in Auth Middleware",
                "description": "JWT bearer tokens generated on local machine occasionally report 'expired' immediately on servers running UTC time.",
                "classification": BugClassification.RESOLVED.value,
                "severity": PriorityLevel.HIGH.value,
                "priority": PriorityLevel.HIGH.value,
                "affected_module": "Authentication",
                "file_path": "backend/app/core/security.py",
                "line_number": 42,
                "evidence_snippet": "Commit n3o4p5q6: 'fix(auth): fix token expiration calculation on timezone mismatch'",
                "investigation_performed": "Traced expiration timestamp to datetime.utcnow() versus datetime.now(timezone.utc).",
                "fixes_attempted": "Standardized all token creation timestamps on datetime.now(timezone.utc).",
                "why_unresolved": "Resolved and verified in backend test suite.",
                "recommended_next_action": "Verify in automated staging regression test.",
                "confidence_level": "HIGH"
            },
            {
                "issue_code": "BUG-203",
                "title": "Password Reset Email Service Lacks SMTP Credentials & Template",
                "description": "Forgot password endpoint exists as an empty stub; SMTP server configuration raises ConnectionRefusedError.",
                "classification": BugClassification.NEEDS_INVESTIGATION.value,
                "severity": PriorityLevel.HIGH.value,
                "priority": PriorityLevel.HIGH.value,
                "affected_module": "Authentication",
                "file_path": "backend/app/api/auth.py",
                "line_number": 145,
                "evidence_snippet": "technical_updates.docx: 'Password Recovery Dispatch depends on Campus SMTP Server Access.'",
                "investigation_performed": "Tested local mailcatcher; production campus SMTP relay host is not whitelisted for dev IP.",
                "fixes_attempted": "None yet. Endpoint stubbed.",
                "why_unresolved": "Rahul had scheduled SMTP relay whitelisting for Sprint 5 prior to departure.",
                "recommended_next_action": "Request campus IT network team to whitelist backend container IP on port 587.",
                "confidence_level": "HIGH"
            },
            {
                "issue_code": "DEBT-101",
                "title": "Missing Automated Unit Tests for Student Department Hierarchy",
                "description": "Student model migration has 100% test pass for CRUD, but nested department permissions lack integration tests.",
                "classification": BugClassification.POTENTIAL_BUG.value,
                "severity": PriorityLevel.MEDIUM.value,
                "priority": PriorityLevel.MEDIUM.value,
                "affected_module": "Database / Models",
                "file_path": "backend/tests/test_students.py",
                "line_number": 1,
                "evidence_snippet": "task_status.csv TSK-104 evidence reference.",
                "investigation_performed": "Test coverage tool indicates 62% line coverage on student queries.",
                "fixes_attempted": "None.",
                "why_unresolved": "Deprioritized during sprint 4 in favor of JWT authentication completion.",
                "recommended_next_action": "Write 4 parameterized unit tests verifying cross-department access restrictions.",
                "confidence_level": "MEDIUM"
            }
        ]

        for b in bugs:
            rec = BugDebtItem(
                project_id=employee.project_id,
                employee_id=employee.id,
                issue_code=b["issue_code"],
                title=b["title"],
                description=b["description"],
                classification=b["classification"],
                severity=b["severity"],
                priority=b["priority"],
                affected_module=b["affected_module"],
                file_path=b["file_path"],
                line_number=b["line_number"],
                evidence_snippet=b["evidence_snippet"],
                investigation_performed=b["investigation_performed"],
                fixes_attempted=b["fixes_attempted"],
                why_unresolved=b["why_unresolved"],
                recommended_next_action=b["recommended_next_action"],
                confidence_level=b["confidence_level"]
            )
            db.add(rec)

    def _seed_employee_blockers(self, employee: EmployeeProfile, db: Session):
        """Seed blocker items."""
        blockers = [
            {
                "title": "Payment Gateway Merchant Sandbox Keys Awaited from Finance",
                "description": "Unable to test credit card / net banking transactions without live gateway sandbox credentials.",
                "failed_attempts": "Attempted using mock card numbers; gateway SDK rejected mock payload without valid client ID.",
                "external_dependency": "Campus Bursar / Finance Office",
                "required_assistance": "Sarah (PM) to follow up with campus finance director.",
                "status": "active"
            },
            {
                "title": "Campus SMTP Server Whitelisting for Password Reset",
                "description": "Connection to mail.campus.edu:587 refused from development IP.",
                "failed_attempts": "Attempted port 465 with SSL; port blocked by campus firewall.",
                "external_dependency": "Campus IT Infrastructure Team",
                "required_assistance": "Submit IP whitelisting ticket to Campus Network Admin.",
                "status": "active"
            }
        ]

        for blk in blockers:
            rec = BlockerItem(
                project_id=employee.project_id,
                employee_id=employee.id,
                title=blk["title"],
                description=blk["description"],
                failed_attempts=blk["failed_attempts"],
                external_dependency=blk["external_dependency"],
                required_assistance=blk["required_assistance"],
                status=blk["status"]
            )
            db.add(rec)

    def _seed_employee_knowledge_gaps(self, employee: EmployeeProfile, db: Session):
        """Seed knowledge gaps."""
        gaps = [
            {
                "title": "Stripe Webhook Event Signature Secret Undocumented",
                "category": "api_without_specs",
                "description": "The exact webhook header key and signature verification secret rotation policy are not documented in README or Wiki.",
                "affected_component": "Payment Gateway",
                "severity": "high"
            },
            {
                "title": "Student Department Deletion Cascade Policy Undocumented",
                "category": "undocumented_dependency",
                "description": "If a department is deleted in administrative portal, behavior on enrolled students is unverified in code comments.",
                "affected_component": "Database / Schema",
                "severity": "medium"
            },
            {
                "title": "SMTP Production Credentials Ownership Unassigned",
                "category": "unclear_ownership",
                "description": "Sprint notes record question: 'Who will manage production SMTP server keys once Rahul departs?' Ownership remains unassigned.",
                "affected_component": "Authentication / Mail",
                "severity": "high"
            }
        ]

        for g in gaps:
            rec = KnowledgeGapItem(
                project_id=employee.project_id,
                employee_id=employee.id,
                title=g["title"],
                category=g["category"],
                description=g["description"],
                affected_component=g["affected_component"],
                severity=g["severity"]
            )
            db.add(rec)

    def _seed_continuation_actions(self, employee: EmployeeProfile, db: Session):
        """Generate structured Day 1, Day 2-3, Week 1, and 30/60/90 continuation action items for successor."""
        actions = [
            # DAY 1
            {
                "phase": "DAY_1",
                "title": "Inspect JWT Authentication & Core Security Middleware",
                "description": "Review backend/app/api/auth.py and backend/app/core/security.py. Understand token signing and claims structure.",
                "priority": "critical",
                "relevant_files": ["backend/app/api/auth.py", "backend/app/core/security.py"],
                "evidence_snippet": "Verified in commit a1b2c3d4 and meeting notes."
            },
            {
                "phase": "DAY_1",
                "title": "Review SQLite and Alembic Database Schema Models",
                "description": "Examine users, student_profiles, and project tables. Verify foreign keys are enabled via PRAGMA.",
                "priority": "high",
                "relevant_files": ["backend/app/models/all_models.py", "backend/alembic/versions/7d4760ba951b_initial_schema.py"],
                "evidence_snippet": "Alembic migration 7d4760ba951b."
            },
            # DAY 2-3
            {
                "phase": "DAY_2_3",
                "title": "Investigate Payment Gateway Integration Stub in PR #51",
                "description": "Open PR #51. Review backend/app/api/payments.py. Check the draft webhook verification method and identify where sandbox keys inject.",
                "priority": "critical",
                "relevant_files": ["backend/app/api/payments.py"],
                "evidence_snippet": "PR #51 title and notes in meeting_notes.txt."
            },
            {
                "phase": "DAY_2_3",
                "title": "Coordinate with Sarah (PM) on Merchant Sandbox Keys",
                "description": "Check in with Sarah Chen to confirm whether campus finance released the payment gateway merchant sandbox keys.",
                "priority": "high",
                "relevant_files": ["data/sample_documents/meeting_notes.txt"],
                "evidence_snippet": "meeting_notes.txt Action Item: Sarah to follow up with campus finance director."
            },
            # WEEK 1
            {
                "phase": "WEEK_1",
                "title": "Complete Payment Webhook Integration & Merge PR #51",
                "description": "Once test keys arrive, write automated test cases for webhook HMAC verification and merge PR #51 to main.",
                "priority": "critical",
                "relevant_files": ["backend/app/api/payments.py", "backend/tests/test_payments.py"],
                "evidence_snippet": "Technical brief section on Payment API dependencies."
            },
            {
                "phase": "WEEK_1",
                "title": "Implement Forgot-Password SMTP Email Dispatch",
                "description": "Resolve BUG-203 by integrating FastAPI background task with campus SMTP server credentials.",
                "priority": "high",
                "relevant_files": ["backend/app/api/auth.py"],
                "evidence_snippet": "Task TSK-103 in task_status.csv."
            },
            # 30-DAY PLAN
            {
                "phase": "DAY_30",
                "title": "Execute Production PostgreSQL Migration on AWS/Cloud",
                "description": "Validate migration scripts against real PostgreSQL instance; configure production connection pooling.",
                "priority": "medium",
                "relevant_files": ["backend/alembic.ini", "backend/app/database/session.py"],
                "evidence_snippet": "Architecture decision recorded in meeting_notes.txt."
            },
            # 60-DAY PLAN
            {
                "phase": "DAY_60",
                "title": "Implement Automated Student Fee Payment Reconciliation",
                "description": "Build end-of-day automated reconciliation job comparing settled gateway charges against campus ledger.",
                "priority": "medium",
                "relevant_files": ["backend/app/services/reconciliation.py"],
                "evidence_snippet": "Project overview document scope."
            },
            # 90-DAY PLAN
            {
                "phase": "DAY_90",
                "title": "Annual Campus Student Data Privacy Audit & Hardening",
                "description": "Conduct annual penetration test, enforce row-level access control on student grades, and archive logs.",
                "priority": "high",
                "relevant_files": ["backend/app/core/security.py"],
                "evidence_snippet": "Task TSK-106 in task_status.csv."
            }
        ]

        for act in actions:
            rec = ContinuationActionItem(
                project_id=employee.project_id,
                departing_employee_id=employee.id,
                successor_id=employee.assigned_successor_id,
                phase=act["phase"],
                title=act["title"],
                description=act["description"],
                priority=act["priority"],
                is_completed=False,
                relevant_files=act["relevant_files"],
                evidence_snippet=act["evidence_snippet"]
            )
            db.add(rec)

    def _seed_project_conflicts(self, project_id: int, db: Session):
        """Seed contradictory statements detected across project artifacts."""
        conflicts = [
            {
                "title": "Password Reset Task Status Mismatch (Sprint Board vs Code)",
                "statement_a": "Sprint Task Board (TSK-103) lists Password Recovery & Reset Modal as 'Ready for QA / In Progress'.",
                "source_a": "task_status.csv (TSK-103)",
                "statement_b": "Technical Architecture Brief and meeting notes state Password Recovery is blocked because SMTP email dispatch service is completely unconfigured.",
                "source_b": "meeting_notes.txt (Oct 24 Retrospective)",
                "conflict_type": "status_mismatch",
                "resolution_status": "open",
                "resolution_notes": "Pending PM audit confirmation."
            },
            {
                "title": "Payment Integration Task Status vs PR State",
                "statement_a": "Architecture Overview reports Payment Gateway Webhook Verification is approved for testing.",
                "source_a": "project_overview.pdf (Section 3)",
                "statement_b": "GitHub PR #51 is marked as unmerged Draft with 3 unresolved review comments noting sandbox keys are missing.",
                "source_b": "GitHub PR #51 & Commit j9k0l1m2",
                "conflict_type": "unmerged_pr_vs_done",
                "resolution_status": "open",
                "resolution_notes": "Identified by Continuum AI conflict detection engine."
            }
        ]

        for c in conflicts:
            rec = ConflictItem(
                project_id=project_id,
                title=c["title"],
                statement_a=c["statement_a"],
                source_a=c["source_a"],
                statement_b=c["statement_b"],
                source_b=c["source_b"],
                conflict_type=c["conflict_type"],
                resolution_status=c["resolution_status"],
                resolution_notes=c["resolution_notes"]
            )
            db.add(rec)

passport_service = EmployeePassportService()

