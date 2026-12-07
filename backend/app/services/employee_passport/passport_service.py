from typing import Dict, Any, List, Optional
from datetime import datetime, timezone
import logging
from sqlalchemy.orm import Session

from app.models.all_models import (
    EmployeeProfile, CommitRecord, PullRequestRecord,
    APIEndpointRecord, DatabaseSchemaRecord, BugDebtItem,
    BlockerItem, KnowledgeGapItem, WorkTimelineEvent,
    ContinuationActionItem, ConflictItem, Task, Decision,
    Risk, DocumentChunk, HandoverReport, HandoverLifecycleStatus,
    BugClassification, PriorityLevel, VerificationStatus, Project
)
from app.schemas.all_schemas import (
    EmployeePassportResponse,
    EmployeeProfileResponse,
    normalize_foreign_keys,
)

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

            # Advance lifecycle status ONLY after reconstruction succeeds and never regress later stages
            advancing_from = {
                HandoverLifecycleStatus.ACTIVE.value,
                HandoverLifecycleStatus.HANDOVER_INITIATED.value,
                HandoverLifecycleStatus.ANALYSING.value,
            }
            if original_status in advancing_from:
                employee.handover_status = HandoverLifecycleStatus.EVIDENCE_REVIEW.value
            employee.last_activity_date = now_str

            db.flush()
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
        Derives timeline events, blockers, knowledge gaps, and continuation actions
        solely from genuine database records (tasks, commits, PRs, risks, responsibilities)
        for non-Rahul or real project employees without fabricating unrelated data.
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
        emp_commits = db.query(CommitRecord).filter(
            CommitRecord.project_id == project_id,
            CommitRecord.employee_id == employee.id,
        ).all()
        emp_prs = db.query(PullRequestRecord).filter(
            PullRequestRecord.project_id == project_id,
            PullRequestRecord.employee_id == employee.id,
        ).all()
        project_risks = db.query(Risk).filter(Risk.project_id == project_id).all()

        # 1. Ensure timeline entries exist for employee's own tasks if no timeline events exist yet
        existing_events = db.query(WorkTimelineEvent).filter(
            WorkTimelineEvent.employee_id == employee.id
        ).count()
        if existing_events == 0:
            for t in emp_tasks:
                db.add(WorkTimelineEvent(
                    project_id=project_id,
                    employee_id=employee.id,
                    timestamp=(t.created_at.isoformat() if t.created_at else datetime.now(timezone.utc).isoformat()),
                    event_type="task_completed" if t.status == "completed" else "task_started",
                    title=f"Task ({t.status}): {t.title}",
                    description=t.description or "Extracted from project task records.",
                    source_reference=t.source_reference or "Project Tasks",
                    verification_status=VerificationStatus.VERIFIED.value if t.source_reference else VerificationStatus.UNVERIFIED.value,
                ))

        # 2. Ground blockers in blocked tasks owned by employee (if none exist yet)
        existing_blockers = db.query(BlockerItem).filter(
            BlockerItem.project_id == project_id,
            BlockerItem.employee_id == employee.id,
        ).count()
        if existing_blockers == 0:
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

        # 3. Ground knowledge gaps in missing test/doc evidence for employee commits/PRs/responsibilities
        existing_gaps = db.query(KnowledgeGapItem).filter(
            KnowledgeGapItem.project_id == project_id,
            KnowledgeGapItem.employee_id == employee.id,
        ).count()
        if existing_gaps == 0:
            untested_prs = [pr for pr in emp_prs if not pr.has_tests]
            for pr in untested_prs:
                db.add(KnowledgeGapItem(
                    project_id=project_id,
                    employee_id=employee.id,
                    title=f"PR #{pr.pr_number} ({pr.title}) lacks automated test coverage",
                    category="code_without_tests",
                    description=pr.review_notes or f"Pull request '{pr.title}' on branch '{pr.source_branch}' has no recorded tests.",
                    affected_component=pr.source_branch,
                    severity="medium",
                ))
            if not emp_commits and not emp_prs and not emp_tasks:
                doc_count = db.query(DocumentChunk).filter(DocumentChunk.project_id == project_id).count()
                db.add(KnowledgeGapItem(
                    project_id=project_id,
                    employee_id=employee.id,
                    title=f"Limited attributed repository/task records for {employee.name}",
                    category="missing_documentation",
                    description=(
                        f"Scanned {doc_count} project document chunks, 0 authored commits, and 0 assigned tasks for {employee.name} "
                        f"({employee.role_title}). Connect a repository or upload role documentation to enrich evidence."
                    ),
                    affected_component=employee.department or "Engineering",
                    severity="low",
                ))

        # 4. Generate grounded continuation checklist items if none exist yet
        existing_actions = db.query(ContinuationActionItem).filter(
            ContinuationActionItem.project_id == project_id,
            ContinuationActionItem.departing_employee_id == employee.id,
        ).count()
        if existing_actions == 0:
            for t in emp_tasks:
                if (t.status or "").lower() != "completed":
                    db.add(ContinuationActionItem(
                        project_id=project_id,
                        departing_employee_id=employee.id,
                        successor_id=employee.assigned_successor_id,
                        phase="DAY_1" if (t.priority or "").lower() in ("critical", "high") else "WEEK_1",
                        title=f"Continue: {t.title}",
                        description=t.description or f"Assigned to {employee.name} (status: {t.status}).",
                        priority=(t.priority or "medium").lower() if (t.priority or "").lower() in ("critical", "high", "medium") else "medium",
                        is_completed=False,
                        relevant_files=[],
                        evidence_snippet=t.source_reference or "Project task board",
                    ))
            for pr in emp_prs:
                if not pr.is_merged:
                    db.add(ContinuationActionItem(
                        project_id=project_id,
                        departing_employee_id=employee.id,
                        successor_id=employee.assigned_successor_id,
                        phase="DAY_2_3",
                        title=f"Review and resolve open PR #{pr.pr_number}: {pr.title}",
                        description=pr.review_notes or pr.description or f"Open pull request from {pr.source_branch} to {pr.target_branch}.",
                        priority="high",
                        is_completed=False,
                        relevant_files=[],
                        evidence_snippet=f"Pull Request #{pr.pr_number}",
                    ))
            if not emp_tasks and not emp_prs:
                resps = employee.responsibilities or []
                scope_text = ", ".join(resps) if resps else employee.role_title
                db.add(ContinuationActionItem(
                    project_id=project_id,
                    departing_employee_id=employee.id,
                    successor_id=employee.assigned_successor_id,
                    phase="DAY_1",
                    title=f"Review handover scope for {employee.name} ({employee.role_title})",
                    description=f"Verify operational ownership and documentation covering: {scope_text}.",
                    priority="medium",
                    is_completed=False,
                    relevant_files=[],
                    evidence_snippet=f"Employee profile {employee.employee_id_code or employee.id}",
                ))

            # Surface high-severity project risks once if relevant
            for risk in project_risks[:1]:
                db.add(ContinuationActionItem(
                    project_id=project_id,
                    departing_employee_id=employee.id,
                    successor_id=employee.assigned_successor_id,
                    phase="DAY_30",
                    title=f"Mitigate project risk: {risk.title}",
                    description=risk.suggested_resolution or risk.description,
                    priority="medium",
                    is_completed=False,
                    relevant_files=[],
                    evidence_snippet=risk.source_reference or "Project risk register",
                ))

    def get_full_passport(self, employee_id: int, db: Session) -> Dict[str, Any]:
        """Compile complete passport response for an employee."""
        employee = db.query(EmployeeProfile).filter(EmployeeProfile.id == employee_id).first()
        if not employee:
            raise ValueError(f"Employee {employee_id} not found")

        successor = None
        if employee.assigned_successor_id:
            successor = db.query(EmployeeProfile).filter(EmployeeProfile.id == employee.assigned_successor_id).first()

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

    def initiate_handover(self, project_id: int, departing_id: int, successor_id: Optional[int], notes: Optional[str], db: Session) -> Dict[str, Any]:
        """Manager initiates handover for an employee."""
        emp = db.query(EmployeeProfile).filter(EmployeeProfile.id == departing_id).first()
        if not emp:
            raise ValueError("Departing employee not found")

        emp.handover_status = HandoverLifecycleStatus.HANDOVER_INITIATED.value
        emp.handover_initiation_date = datetime.now(timezone.utc).isoformat()
        if successor_id:
            emp.assigned_successor_id = successor_id

        # Timeline event
        event = WorkTimelineEvent(
            project_id=project_id,
            employee_id=departing_id,
            timestamp=datetime.now(timezone.utc).isoformat(),
            event_type="handover_initiated",
            title="Handover Initiated by Management",
            description=notes or "Official transition handover process initiated.",
            source_reference="Management Governance Action",
            verification_status=VerificationStatus.VERIFIED.value
        )
        db.add(event)
        db.commit()

        # Run automatic knowledge reconstruction
        return self.reconstruct_employee_knowledge(departing_id, db)

    def acknowledge_handover(self, employee_id: int, comments: Optional[str], db: Session) -> Dict[str, Any]:
        """Successor acknowledges receipt of handover."""
        emp = db.query(EmployeeProfile).filter(EmployeeProfile.id == employee_id).first()
        if not emp:
            raise ValueError("Employee not found")

        emp.handover_status = HandoverLifecycleStatus.ACKNOWLEDGED.value

        event = WorkTimelineEvent(
            project_id=emp.project_id,
            employee_id=employee_id,
            timestamp=datetime.now(timezone.utc).isoformat(),
            event_type="handover_acknowledged",
            title="Handover Acknowledged by Successor",
            description=comments or "Incoming developer confirmed receipt of handover dossier and continuation checklist.",
            source_reference="Successor Portal Sign-off",
            verification_status=VerificationStatus.VERIFIED.value
        )
        db.add(event)
        db.commit()

        return {"status": "success", "handover_status": emp.handover_status, "acknowledged_at": datetime.now(timezone.utc).isoformat()}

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

