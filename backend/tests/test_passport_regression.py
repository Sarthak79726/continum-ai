import asyncio
import logging
import uuid
from unittest.mock import patch

import httpx
import numpy as np
import pytest

from pydantic import ValidationError

from app.core.security import create_access_token, get_password_hash
from app.database.session import SessionLocal
from app.main import app
from app.models.all_models import (
    CommitRecord,
    DatabaseSchemaRecord,
    EmployeeProfile,
    HandoverLifecycleStatus,
    Project,
    ProjectMembership,
    Risk,
    Task,
    User,
    UserRole,
)
from app.schemas.all_schemas import (
    DatabaseSchemaRecordResponse,
    EmployeePassportResponse,
    ForeignKeyReference,
)
from app.services.sample_data.generator import load_sample_dataset


REQUIRED_PASSPORT_KEYS = {
    "employee",
    "timeline",
    "commits",
    "pull_requests",
    "api_endpoints",
    "schema_records",
    "bugs_and_debt",
    "blockers",
    "knowledge_gaps",
    "tasks",
    "decisions",
    "continuation_plan",
}


def _get_or_create_demo_admin_and_project():
    db = SessionLocal()
    try:
        admin = db.query(User).filter(User.email == "demo@continuum.ai").first()
        if not admin:
            admin = User(
                name="Demo Admin",
                email="demo@continuum.ai",
                password_hash=get_password_hash("password123"),
                role=UserRole.ADMIN.value,
                is_active=True,
            )
            db.add(admin)
            db.commit()
            db.refresh(admin)

        demo_project = db.query(Project).filter(Project.is_demo == True).first()
        if not demo_project:
            demo_project = load_sample_dataset(db, owner_id=admin.id)

        employees = (
            db.query(EmployeeProfile)
            .filter(EmployeeProfile.project_id == demo_project.id)
            .order_by(EmployeeProfile.id.asc())
            .all()
        )
        token = create_access_token(data={"sub": str(admin.id)})
        return admin.id, demo_project.id, [(e.id, e.name, e.handover_status) for e in employees], token
    finally:
        db.close()


def test_http_get_and_reconstruct_all_demo_employees():
    """
    Verifies GET /api/employees/{id}/passport and POST /api/employees/{id}/reconstruct
    succeed over HTTP (enforcing FastAPI ResponseValidationError checks) for Rahul,
    Sarah, Alex, and Maya, with zero cross-contamination of Rahul's demo artifacts.
    """
    _, demo_project_id, employee_tuples, token = _get_or_create_demo_admin_and_project()
    assert len(employee_tuples) >= 4
    headers = {"Authorization": f"Bearer {token}"}

    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            for emp_id, emp_name, _ in employee_tuples:
                get_resp = await client.get(f"/api/employees/{emp_id}/passport", headers=headers)
                assert get_resp.status_code == 200, (
                    f"GET passport failed for {emp_name} (id={emp_id}): {get_resp.text}"
                )
                get_payload = get_resp.json()
                assert REQUIRED_PASSPORT_KEYS.issubset(get_payload.keys())
                validated_get = EmployeePassportResponse.model_validate(get_payload)
                assert validated_get.employee.id == emp_id

                rec_resp = await client.post(f"/api/employees/{emp_id}/reconstruct", headers=headers)
                assert rec_resp.status_code == 200, (
                    f"POST reconstruct failed for {emp_name} (id={emp_id}): {rec_resp.text}"
                )
                rec_payload = rec_resp.json()
                assert REQUIRED_PASSPORT_KEYS.issubset(rec_payload.keys())
                validated_rec = EmployeePassportResponse.model_validate(rec_payload)
                assert validated_rec.employee.id == emp_id

                if "rahul" in emp_name.lower():
                    assert len(validated_rec.schema_records) >= 1
                    assert all(
                        isinstance(fk, ForeignKeyReference) and bool(fk.references)
                        for sr in validated_rec.schema_records
                        for fk in sr.foreign_keys
                    )
                else:
                    bug_files = [b.file_path or "" for b in validated_rec.bugs_and_debt]
                    assert not any("payments.py" in fp for fp in bug_files), (
                        f"Non-Rahul employee {emp_name} should not receive Rahul's payments.py bug items"
                    )

    try:
        asyncio.run(_run())
    finally:
        # Preserve original employee handover_status values in local DB
        db = SessionLocal()
        try:
            for emp_id, _, orig_status in employee_tuples:
                emp = db.query(EmployeeProfile).filter(EmployeeProfile.id == emp_id).first()
                if emp:
                    emp.handover_status = orig_status
            db.commit()
        finally:
            db.close()


def test_real_project_reconstruction_uses_only_real_artifacts():
    """
    Verifies reconstruction on a non-demo project derives evidence strictly from
    actual project records and does not fabricate demo bugs or schemas.
    """
    admin_id, _, _, token = _get_or_create_demo_admin_and_project()
    db = SessionLocal()
    proj = Project(
        name=f"Real Project Passport Test {uuid.uuid4().hex[:6]}",
        description="Isolated real project regression test",
        owner_id=admin_id,
        is_demo=False,
    )
    db.add(proj)
    db.commit()
    db.refresh(proj)
    proj_id = proj.id

    try:
        membership = ProjectMembership(project_id=proj.id, user_id=admin_id, role=UserRole.ADMIN.value)
        db.add(membership)
        emp = EmployeeProfile(
            project_id=proj.id,
            name="Jordan Lee",
            employee_id_code="ENG-REAL-01",
            role_title="Platform Engineer",
            department="Infrastructure",
            handover_status=HandoverLifecycleStatus.ACTIVE.value,
        )
        db.add(emp)
        db.commit()
        db.refresh(emp)

        db.add(
            Task(
                project_id=proj.id,
                title="Migrate cache cluster to TLS",
                description="Enable mutual TLS on cache nodes",
                owner="Jordan Lee",
                status="in_progress",
                priority="high",
                source_reference="infra/cache_tls.py",
            )
        )
        db.add(
            CommitRecord(
                project_id=proj.id,
                employee_id=emp.id,
                commit_hash="abc1234",
                message="Configure mTLS client certs for cache cluster",
                branch="main",
                changed_files=["infra/cache_tls.py"],
                insertions=24,
                deletions=4,
                affected_modules=["infra"],
                timestamp="2026-10-01T10:00:00Z",
            )
        )
        db.add(
            Risk(
                project_id=proj.id,
                title="Legacy cache fallback disabled in staging",
                severity="high",
                status="open",
                source_reference="infra/cache_tls.py",
                description="Staging cache restarts drop ephemeral session keys.",
            )
        )
        db.commit()
        emp_id = emp.id
    finally:
        db.close()

    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.post(
                f"/api/employees/{emp_id}/reconstruct",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert resp.status_code == 200, resp.text
            payload = resp.json()
            validated = EmployeePassportResponse.model_validate(payload)
            assert validated.employee.handover_status == HandoverLifecycleStatus.EVIDENCE_REVIEW.value
            assert any("mTLS" in c.message for c in validated.commits)
            assert any("cache cluster" in t.title.lower() for t in validated.tasks)
            assert not any("payments.py" in (b.file_path or "") for b in validated.bugs_and_debt)
            assert len(validated.schema_records) == 0

    try:
        asyncio.run(_run())
    finally:
        db = SessionLocal()
        try:
            for orphan in db.query(Project).filter(Project.name.like("Real Project Passport Test %")).all():
                db.delete(orphan)
            db.commit()
        finally:
            db.close()


def test_postgres_nullable_columns_mixed_foreign_keys_and_numpy_scalars():
    """
    Verifies EmployeePassportResponse accepts PostgreSQL NULL values in JSON list
    fields, both string and structured dict foreign_keys, and NumPy scalars/arrays.
    """
    payload = {
        "employee": {
            "id": np.int64(7),
            "project_id": np.int64(3),
            "name": "Priya Nair",
            "employee_id_code": None,
            "role_title": "Staff Backend Engineer",
            "department": None,
            "responsibilities": None,
            "date_joined": None,
            "handover_initiation_date": None,
            "assigned_successor_id": None,
            "successor_name": None,
            "handover_status": None,
            "last_activity_date": None,
            "contribution_summary": None,
            "created_at": "2026-10-01T00:00:00Z",
            "updated_at": None,
        },
        "timeline": [
            {
                "id": np.int64(1),
                "project_id": 3,
                "employee_id": 7,
                "timestamp": "2026-10-02T12:00:00Z",
                "event_type": "commit",
                "title": "Database index rollout",
                "description": None,
                "source_reference": None,
                "verification_status": None,
                "source_url": None,
                "created_at": None,
            }
        ],
        "commits": [
            {
                "id": 10,
                "project_id": 3,
                "employee_id": 7,
                "commit_hash": "deadbeef",
                "message": "Tune connection pool",
                "branch": None,
                "changed_files": np.array(["backend/app/database/session.py"]),
                "insertions": np.int64(24),
                "deletions": np.int64(4),
                "is_merged": np.bool_(True),
                "has_tests": None,
                "affected_modules": None,
                "timestamp": None,
                "source_url": None,
            }
        ],
        "pull_requests": [
            {
                "id": 11,
                "project_id": 3,
                "employee_id": 7,
                "pr_number": np.int64(142),
                "title": "Optimize query plan",
                "description": None,
                "source_branch": "perf/query-plan",
                "target_branch": None,
                "is_merged": np.bool_(True),
                "has_tests": None,
                "open_review_comments": None,
                "review_notes": None,
                "timestamp": None,
                "source_url": None,
            }
        ],
        "api_endpoints": [
            {
                "id": 12,
                "project_id": 3,
                "employee_id": 7,
                "method": "GET",
                "endpoint_path": "/api/employees/7/passport",
                "description": None,
                "backend_module": "backend/app/api/employees.py",
                "request_params": None,
                "request_body": None,
                "response_structure": None,
                "auth_required": np.bool_(True),
                "permissions_required": None,
                "database_tables": None,
                "frontend_callers": None,
                "test_coverage_status": None,
                "implementation_status": None,
                "source_reference": None,
                "last_modified": None,
            }
        ],
        "schema_records": [
            {
                "id": 13,
                "project_id": 3,
                "employee_id": 7,
                "model_name": "AuditLog",
                "table_name": "audit_logs",
                "description": None,
                "columns": None,
                "relationships": None,
                "foreign_keys": ["users.id", {"column": "project_id", "references": "projects.id"}],
                "indexes": None,
                "migration_script": None,
                "is_pending": np.bool_(False),
                "dependent_modules": None,
            }
        ],
        "bugs_and_debt": [
            {
                "id": 14,
                "project_id": 3,
                "employee_id": 7,
                "issue_code": "BUG-14",
                "title": "Retry backoff jitter",
                "description": "Add jitter to retry backoff schedule.",
                "classification": "TECH_DEBT",
                "severity": "medium",
                "priority": "P2",
                "affected_module": "services/worker",
                "file_path": None,
                "line_number": np.int64(88),
                "confidence_level": None,
                "created_at": None,
            }
        ],
        "blockers": [
            {
                "id": 15,
                "project_id": 3,
                "employee_id": 7,
                "title": "Waiting on KMS policy review",
                "description": "Awaiting Infosec approval for key policy.",
                "status": None,
                "created_at": None,
            }
        ],
        "knowledge_gaps": [
            {
                "id": 16,
                "project_id": 3,
                "employee_id": 7,
                "title": "Connection Pool Limits",
                "category": "Infrastructure",
                "description": "Production pool limits rely on worker concurrency math.",
                "severity": None,
                "created_at": None,
            }
        ],
        "tasks": [
            {
                "id": 17,
                "project_id": 3,
                "title": "Document pool sizing",
                "description": None,
                "status": None,
                "priority": None,
                "owner": None,
                "due_date": None,
                "is_recommendation": np.bool_(True),
                "created_at": "2026-10-01T00:00:00Z",
            }
        ],
        "decisions": [
            {
                "id": 18,
                "project_id": 3,
                "title": "Use NullPool on serverless workers",
                "description": "Avoid stale sockets across worker forks.",
                "reasoning": None,
                "date_decided": None,
                "source_reference": None,
                "created_at": "2026-10-01T00:00:00Z",
            }
        ],
        "continuation_plan": [
            {
                "id": 19,
                "project_id": 3,
                "departing_employee_id": 7,
                "successor_id": None,
                "phase": "DAY_60",
                "title": "Verify pool metrics under spike load",
                "description": None,
                "priority": "high",
                "is_completed": np.bool_(False),
                "completed_at": None,
                "relevant_files": None,
                "created_at": None,
            }
        ],
    }

    validated = EmployeePassportResponse.model_validate(payload)
    assert validated.employee.id == 7
    assert validated.commits[0].insertions == 24
    assert validated.commits[0].changed_files == ["backend/app/database/session.py"]
    assert isinstance(validated.schema_records[0].foreign_keys[0], ForeignKeyReference)
    assert validated.schema_records[0].foreign_keys[0].references == "users.id"
    assert validated.schema_records[0].foreign_keys[0].target_table == "users"
    assert validated.schema_records[0].foreign_keys[0].target_column == "id"
    assert validated.schema_records[0].foreign_keys[0].column is None
    assert validated.schema_records[0].foreign_keys[1].references == "projects.id"
    assert validated.schema_records[0].foreign_keys[1].column == "project_id"
    assert validated.tasks[0].is_recommendation is True
    assert validated.tasks[0].status == "pending"
    assert validated.bugs_and_debt[0].line_number == 88


def test_exact_production_foreign_keys_and_canonical_normalization():
    """
    Reproduces the exact 3 legacy PostgreSQL foreign_keys errors from production logs:
      - schema_records[1].foreign_keys = ['users.id', 'departments.id']
      - schema_records[2].foreign_keys = ['student_profiles.id']
    Verifies GET /api/employees/{id}/passport normalizes them to canonical
    ForeignKeyReference objects without DB reset, preserves dict metadata, handles
    empty/nullable/malformed legacy records safely, and produces canonical dicts on re-seed.
    """
    admin_id, _, _, token = _get_or_create_demo_admin_and_project()
    db = SessionLocal()
    proj = Project(
        name=f"Legacy FK Compat Test {uuid.uuid4().hex[:6]}",
        description="Reproduces Render production foreign_keys legacy strings and mixed records",
        owner_id=admin_id,
        is_demo=True,
    )
    db.add(proj)
    db.commit()
    db.refresh(proj)

    try:
        db.add(ProjectMembership(project_id=proj.id, user_id=admin_id, role=UserRole.ADMIN.value))
        emp = EmployeeProfile(
            project_id=proj.id,
            name="Rahul Sharma",
            employee_id_code="ENG-LEGACY-02",
            role_title="Lead Backend Engineer",
            department="Engineering",
            handover_status=HandoverLifecycleStatus.ACTIVE.value,
        )
        db.add(emp)
        db.commit()
        db.refresh(emp)

        # Index 0: empty foreign_keys
        db.add(
            DatabaseSchemaRecord(
                project_id=proj.id,
                employee_id=emp.id,
                model_name="User",
                table_name="users",
                foreign_keys=[],
            )
        )
        # Index 1: exact production error #1 & #2 ('users.id', 'departments.id')
        db.add(
            DatabaseSchemaRecord(
                project_id=proj.id,
                employee_id=emp.id,
                model_name="StudentProfile",
                table_name="student_profiles",
                foreign_keys=["users.id", "departments.id"],
            )
        )
        # Index 2: exact production error #3 ('student_profiles.id')
        db.add(
            DatabaseSchemaRecord(
                project_id=proj.id,
                employee_id=emp.id,
                model_name="PaymentTransaction",
                table_name="payment_transactions",
                foreign_keys=["student_profiles.id"],
            )
        )
        # Index 3: mixed legacy + dict with metadata + malformed legacy entries + None/empty
        db.add(
            DatabaseSchemaRecord(
                project_id=proj.id,
                employee_id=emp.id,
                model_name="Enrollment",
                table_name="enrollments",
                foreign_keys=[
                    None,
                    "",
                    12345,
                    {},
                    "courses.id",
                    {
                        "column": "term_id",
                        "references": "academic_terms.id",
                        "on_delete": "CASCADE",
                        "constraint_name": "fk_enrollment_term",
                    },
                ],
            )
        )
        # Index 4: NULL foreign_keys JSON column (PostgreSQL nullable column)
        db.add(
            DatabaseSchemaRecord(
                project_id=proj.id,
                employee_id=emp.id,
                model_name="AuditMarker",
                table_name="audit_markers",
                foreign_keys=None,
            )
        )
        db.commit()
        emp_id = emp.id
    finally:
        db.close()

    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.get(
                f"/api/employees/{emp_id}/passport",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert resp.status_code == 200, resp.text
            payload = resp.json()
            validated = EmployeePassportResponse.model_validate(payload)
            records = validated.schema_records
            assert len(records) == 5

            assert records[0].foreign_keys == []
            assert [fk.references for fk in records[1].foreign_keys] == ["users.id", "departments.id"]
            assert records[1].foreign_keys[0].target_table == "users"
            assert records[1].foreign_keys[0].target_column == "id"
            assert records[1].foreign_keys[0].column is None  # Does not invent unknown column
            assert [fk.references for fk in records[2].foreign_keys] == ["student_profiles.id"]

            assert [fk.references for fk in records[3].foreign_keys] == [
                "courses.id",
                "academic_terms.id",
            ]
            assert records[3].foreign_keys[1].column == "term_id"
            assert records[3].foreign_keys[1].on_delete == "CASCADE"
            assert records[3].foreign_keys[1].constraint_name == "fk_enrollment_term"
            assert records[4].foreign_keys == []

    try:
        asyncio.run(_run())

        # Direct schema validation: preserves dotless string without inventing column,
        # and still enforces strict Pydantic validation on invalid explicit objects.
        dotless = DatabaseSchemaRecordResponse.model_validate(
            {
                "id": 99,
                "project_id": 1,
                "model_name": "TenantLink",
                "table_name": "tenant_links",
                "foreign_keys": ["tenants"],
            }
        )
        assert dotless.foreign_keys[0].references == "tenants"
        assert dotless.foreign_keys[0].target_table is None
        assert dotless.foreign_keys[0].target_column is None

        with pytest.raises(ValidationError):
            DatabaseSchemaRecordResponse.model_validate(
                {
                    "id": 100,
                    "project_id": 1,
                    "model_name": "InvalidFK",
                    "table_name": "invalid_fk",
                    "foreign_keys": [{"references": 123}],
                }
            )
    finally:
        db = SessionLocal()
        try:
            for orphan in db.query(Project).filter(Project.name.like("Legacy FK Compat Test %")).all():
                db.delete(orphan)
            db.commit()
        finally:
            db.close()


def test_reconstruct_produces_canonical_foreign_keys_for_future_records():
    """
    Verifies newly seeded DatabaseSchemaRecord entries generated by reconstruction
    store canonical dict foreign_keys with column, target_table, target_column, references.
    """
    admin_id, _, _, token = _get_or_create_demo_admin_and_project()
    db = SessionLocal()
    proj = Project(
        name=f"Canonical FK Seed Test {uuid.uuid4().hex[:6]}",
        description="Canonical producer test",
        owner_id=admin_id,
        is_demo=True,
    )
    db.add(proj)
    db.commit()
    db.refresh(proj)

    try:
        db.add(ProjectMembership(project_id=proj.id, user_id=admin_id, role=UserRole.ADMIN.value))
        emp = EmployeeProfile(
            project_id=proj.id,
            name="Rahul Sharma",
            employee_id_code="ENG-CANON-02",
            role_title="Lead Backend Engineer",
            department="Engineering",
            handover_status=HandoverLifecycleStatus.ACTIVE.value,
        )
        db.add(emp)
        db.commit()
        db.refresh(emp)
        emp_id = emp.id
    finally:
        db.close()

    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.post(
                f"/api/employees/{emp_id}/reconstruct",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert resp.status_code == 200, resp.text
            validated = EmployeePassportResponse.model_validate(resp.json())
            assert len(validated.schema_records) == 3
            student_fks = validated.schema_records[1].foreign_keys
            assert student_fks[0].column == "user_id"
            assert student_fks[0].target_table == "users"
            assert student_fks[0].target_column == "id"
            assert student_fks[0].references == "users.id"
            assert student_fks[1].column == "department_id"
            assert student_fks[1].references == "departments.id"

    try:
        asyncio.run(_run())
        db_check = SessionLocal()
        try:
            stored = (
                db_check.query(DatabaseSchemaRecord)
                .filter(DatabaseSchemaRecord.employee_id == emp_id)
                .order_by(DatabaseSchemaRecord.id.asc())
                .all()
            )
            assert isinstance(stored[1].foreign_keys[0], dict)
            assert stored[1].foreign_keys[0]["column"] == "user_id"
            assert stored[1].foreign_keys[0]["references"] == "users.id"
        finally:
            db_check.close()
    finally:
        db = SessionLocal()
        try:
            for orphan in db.query(Project).filter(Project.name.like("Canonical FK Seed Test %")).all():
                db.delete(orphan)
            db.commit()
        finally:
            db.close()


def test_failed_reconstruction_rolls_back_atomically():
    """
    Verifies that when reconstruction fails mid-flight, the database transaction is
    rolled back atomically and handover_status is neither left in ANALYSING nor
    falsely advanced to EVIDENCE_REVIEW.
    """
    admin_id, _, _, token = _get_or_create_demo_admin_and_project()
    db = SessionLocal()
    proj = Project(
        name=f"Rollback Test Project {uuid.uuid4().hex[:6]}",
        description="Atomic rollback test",
        owner_id=admin_id,
        is_demo=False,
    )
    db.add(proj)
    db.commit()
    db.refresh(proj)
    db.add(ProjectMembership(project_id=proj.id, user_id=admin_id, role=UserRole.ADMIN.value))

    emp = EmployeeProfile(
        project_id=proj.id,
        name="Rollback Engineer",
        employee_id_code="ENG-RB-01",
        role_title="Backend Engineer",
        department="Core",
        handover_status=HandoverLifecycleStatus.ACTIVE.value,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    proj_id = proj.id
    emp_id = emp.id
    db.close()

    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            with patch(
                "app.services.employee_passport.passport_service.EmployeePassportService.get_full_passport",
                side_effect=RuntimeError("Simulated validation/assembly failure"),
            ):
                resp = await client.post(
                    f"/api/employees/{emp_id}/reconstruct",
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert resp.status_code == 500
                body = resp.json()
                assert "reconstruct" in body["detail"].lower() or "failed" in body["detail"].lower()

    try:
        asyncio.run(_run())

        db_check = SessionLocal()
        try:
            refreshed = db_check.query(EmployeeProfile).filter(EmployeeProfile.id == emp_id).first()
            assert refreshed is not None
            assert refreshed.handover_status == HandoverLifecycleStatus.ACTIVE.value
            schema_count = (
                db_check.query(DatabaseSchemaRecord)
                .filter(DatabaseSchemaRecord.employee_id == emp_id)
                .count()
            )
            assert schema_count == 0
        finally:
            db_check.close()
    finally:
        db = SessionLocal()
        try:
            p = db.query(Project).filter(Project.id == proj_id).first()
            if p:
                db.delete(p)
                db.commit()
        finally:
            db.close()


def test_safe_validation_diagnostic_logging_no_secrets(caplog):
    """
    Verifies ResponseValidationError / ValidationError diagnostic logging captures
    field paths and error types without exposing confidential payload values or secrets.
    """
    _, demo_project_id, employee_tuples, token = _get_or_create_demo_admin_and_project()
    emp_id = employee_tuples[0][0]
    secret_marker = "TOP_SECRET_CONFIDENTIAL_TOKEN_98765"

    bad_payload = {
        "employee": {
            "id": emp_id,
            "project_id": demo_project_id,
            "name": "Test Employee",
            "role_title": "Engineer",
            "department": "Engineering",
            "handover_status": "ACTIVE",
            "created_at": "2026-10-01T00:00:00Z",
        },
        "timeline": [],
        "commits": [],
        "pull_requests": [],
        "api_endpoints": [],
        "schema_records": [
            {
                "id": "invalid-non-integer-id",
                "project_id": demo_project_id,
                "employee_id": emp_id,
                "model_name": "SecretModel",
                "table_name": "secret_table",
                "description": secret_marker,
                "foreign_keys": [secret_marker],
                "migration_script": None,
                "is_pending": False,
                "dependent_modules": [],
            }
        ],
        "bugs_and_debt": [],
        "blockers": [],
        "knowledge_gaps": [],
        "tasks": [],
        "decisions": [],
        "continuation_plan": [],
    }

    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            with patch(
                "app.services.employee_passport.passport_service.EmployeePassportService.get_full_passport",
                return_value=bad_payload,
            ):
                resp = await client.get(
                    f"/api/employees/{emp_id}/passport",
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert resp.status_code == 500

    with caplog.at_level(logging.ERROR, logger="continuum.employees"):
        asyncio.run(_run())

    combined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "schema_records.0.id" in combined_logs
    assert "int_parsing" in combined_logs
    assert secret_marker not in combined_logs
