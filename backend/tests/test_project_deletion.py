import os
import sys
import uuid
import asyncio
import subprocess
import tempfile
from unittest.mock import patch

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.config import settings
from app.core.security import get_password_hash, create_access_token
from app.database.session import Base, SessionLocal, engine
from app.models.all_models import (
    AskAIConversation,
    AskAIMessage,
    AuditLog,
    BackgroundJob,
    ContinuationActionItem,
    ContinuationTaskComment,
    Document,
    DocumentChunk,
    EmployeeHandover,
    EmployeeProfile,
    Evidence,
    ExtractedKnowledge,
    HandoverReport,
    HandoverReviewComment,
    HandoverSnapshot,
    KnowledgeGraphEdge,
    KnowledgeGraphNode,
    Project,
    ProjectMembership,
    Review,
    Task,
    User,
    UserRole,
)
from app.services.project_deletion_service import (
    DELETION_ENTITY_ORDER,
    ProjectDeletionError,
    delete_project_transactional,
)
from app.services.sample_data.generator import load_sample_dataset, purge_sample_dataset


def _make_user(db, role: str, prefix: str = "del") -> User:
    u = User(
        name=f"{prefix} {role}",
        email=f"{prefix}_{uuid.uuid4().hex[:8]}@continuum.ai",
        password_hash=get_password_hash("Password123!"),
        role=role,
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _seed_full_project_graph(db, owner: User, *, name: str, is_demo: bool = False) -> dict:
    proj = Project(
        name=name,
        description="Full FK dependency test project",
        owner_id=owner.id,
        status="active",
        is_demo=is_demo,
    )
    db.add(proj)
    db.commit()
    db.refresh(proj)

    db.add(ProjectMembership(project_id=proj.id, user_id=owner.id, role=UserRole.PROJECT_MANAGER.value))

    emp_dep = EmployeeProfile(
        project_id=proj.id,
        user_id=owner.id,
        name="Departing Dev",
        role_title="Backend Engineer",
        handover_status="HANDOVER_INITIATED",
    )
    emp_succ = EmployeeProfile(
        project_id=proj.id,
        name="Incoming Successor",
        role_title="Incoming Engineer",
        handover_status="ACTIVE",
    )
    db.add_all([emp_dep, emp_succ])
    db.commit()
    db.refresh(emp_dep)
    db.refresh(emp_succ)
    emp_dep.assigned_successor_id = emp_succ.id

    doc = Document(
        project_id=proj.id,
        uploaded_by=owner.id,
        filename="arch.md",
        file_type="md",
        file_size=128,
        storage_path=os.path.join(settings.UPLOAD_DIRECTORY, f"project_{proj.id}", "arch.md"),
        processing_status="processed",
        contributor_id=emp_dep.id,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    chunk = DocumentChunk(
        document_id=doc.id,
        project_id=proj.id,
        chunk_index=0,
        page_number=1,
        extracted_text="Authentication service uses FastAPI + PostgreSQL.",
        token_count=7,
    )
    knowledge = ExtractedKnowledge(
        project_id=proj.id,
        category="overview",
        structured_content={"summary": "FastAPI service"},
    )
    db.add_all([chunk, knowledge])
    db.commit()
    db.refresh(chunk)
    db.refresh(knowledge)

    ev = Evidence(
        knowledge_id=knowledge.id,
        document_id=doc.id,
        chunk_id=chunk.id,
        project_id=proj.id,
        claim_text="Auth uses FastAPI + PostgreSQL",
        source_snippet="Authentication service uses FastAPI + PostgreSQL.",
        page_number=1,
    )
    db.add(ev)
    db.commit()
    db.refresh(ev)

    task = Task(
        project_id=proj.id,
        title="Verify DB failover",
        evidence_id=ev.id,
    )
    handover = EmployeeHandover(
        project_id=proj.id,
        departing_employee_id=emp_dep.id,
        successor_employee_id=emp_succ.id,
        initiated_by_user_id=owner.id,
    )
    report = HandoverReport(
        project_id=proj.id,
        created_by=owner.id,
        title="Handover Package v1",
        report_content={"summary": "ok"},
        departing_employee_id=emp_dep.id,
        successor_id=emp_succ.id,
    )
    action = ContinuationActionItem(
        project_id=proj.id,
        departing_employee_id=emp_dep.id,
        successor_id=emp_succ.id,
        phase="DAY_1",
        title="Inspect auth.py",
    )
    conv = AskAIConversation(
        project_id=proj.id,
        user_id=owner.id,
        employee_id=emp_dep.id,
        title="Onboarding Q&A",
    )
    db.add_all([task, handover, report, action, conv])
    db.commit()
    db.refresh(handover)
    db.refresh(report)
    db.refresh(action)
    db.refresh(conv)

    db.add_all([
        Review(report_id=report.id, reviewer_id=owner.id, action="approved", comments="Looks solid"),
        HandoverReviewComment(report_id=report.id, author_id=owner.id, author_name=owner.name, comment="LGTM"),
        HandoverSnapshot(
            handover_id=handover.id,
            project_id=proj.id,
            departing_employee_id=emp_dep.id,
            successor_id=emp_succ.id,
            snapshot_json={"captured": True},
            created_by=owner.id,
        ),
        ContinuationTaskComment(
            action_id=action.id,
            project_id=proj.id,
            author_id=owner.id,
            author_name=owner.name,
            comment="Checked line 42",
        ),
        AskAIMessage(conversation_id=conv.id, role="user", content="How does auth work?"),
        KnowledgeGraphNode(
            project_id=proj.id,
            node_key=f"proj:{proj.id}",
            node_type="project",
            display_name=name,
        ),
        KnowledgeGraphEdge(
            project_id=proj.id,
            edge_key=f"e:{proj.id}",
            source_key=f"proj:{proj.id}",
            target_key=f"proj:{proj.id}",
            relationship_type="CONTAINS",
        ),
        BackgroundJob(project_id=proj.id, user_id=owner.id, job_type="sync", status="completed"),
        AuditLog(user_id=owner.id, project_id=proj.id, action="PROJECT_CREATED", details=f"Created {name}"),
    ])
    db.commit()

    return {
        "project": proj,
        "document": doc,
        "chunk": chunk,
        "evidence": ev,
        "task": task,
        "handover": handover,
        "report": report,
    }


def test_alembic_postgres_fk_constraints_migration_and_deletion_order():
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    with tempfile.TemporaryDirectory() as tmpdir:
        fresh_db = os.path.join(tmpdir, "fk_upgrade.db").replace("\\", "/")
        env = {**os.environ, "DATABASE_URL": f"sqlite:///{fresh_db}"}
        res = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=repo_root,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert res.returncode == 0, res.stderr

    # Verify PostgreSQL offline DDL for the FK fix migration
    env_pg = {**os.environ, "DATABASE_URL": "postgresql+psycopg2://user:pass@localhost:5432/neondb"}
    sql_res = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "d4e7f2a8b1c3:e9a4c2d1f8b0", "--sql"],
        cwd=repo_root,
        env=env_pg,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert sql_res.returncode == 0, sql_res.stderr
    assert "evidence_chunk_id_fkey" in sql_res.stdout
    assert "ON DELETE SET NULL" in sql_res.stdout
    assert "tasks_evidence_id_fkey" in sql_res.stdout

    # Verify static topological ordering guarantees leaf-before-parent on PostgreSQL
    idx = {tbl: i for i, tbl in enumerate(DELETION_ENTITY_ORDER)}
    assert idx["tasks"] < idx["evidence"]
    assert idx["evidence"] < idx["document_chunks"]
    assert idx["document_chunks"] < idx["documents"]
    assert idx["evidence"] < idx["extracted_knowledge"]
    assert idx["reviews"] < idx["handover_reports"]
    assert idx["handover_review_comments"] < idx["handover_reports"]
    assert idx["handover_snapshots"] < idx["employee_handovers"]
    assert idx["continuation_task_comments"] < idx["continuation_action_items"]
    assert idx["ask_ai_messages"] < idx["ask_ai_conversations"]
    assert idx["commit_records"] < idx["employee_profiles"]
    assert idx["employee_profiles"] < idx["projects"]


def test_delete_demo_project_with_evidence_chunks_passports_and_statement_order():
    from app.main import app, vector_store

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    owner = None
    try:
        owner = _make_user(db, UserRole.ADMIN.value, prefix="demo_del")
        # Seed full synthetic demo dataset containing Evidence(chunk_id=...) + Task(evidence_id=...)
        demo_proj = load_sample_dataset(db, owner)
        demo_id = demo_proj.id
        assert db.query(Evidence).filter(Evidence.project_id == demo_id, Evidence.chunk_id.isnot(None)).count() > 0

        # Also create a real project with chunk-linked evidence to verify zero cross-project impact
        real_bundle = _seed_full_project_graph(db, owner, name="Smart-Review-Analyzer-Real", is_demo=False)
        real_id = real_bundle["project"].id

        # Record exact DELETE SQL table sequence emitted during HTTP DELETE /api/projects/{demo_id}
        delete_statements = []

        def _capture_sql(conn, cursor, statement, parameters, context, executemany):
            stmt_u = statement.strip().upper()
            if stmt_u.startswith("DELETE FROM "):
                tbl = stmt_u.split("DELETE FROM ", 1)[1].split()[0].strip('"`').lower()
                delete_statements.append(tbl)

        event.listen(engine, "before_cursor_execute", _capture_sql)
        try:
            headers = {"Authorization": f"Bearer {create_access_token({'sub': str(owner.id), 'role': owner.role})}"}

            async def _run():
                with patch.object(vector_store, "delete_project_collection") as mock_vec_del:
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=app),
                        base_url="http://testserver",
                    ) as client:
                        res = await client.delete(f"/api/projects/{demo_id}", headers=headers)
                        assert res.status_code == 204, res.text
                    mock_vec_del.assert_called_once_with(demo_id)

            asyncio.run(_run())
        finally:
            event.remove(engine, "before_cursor_execute", _capture_sql)

        # Evidence MUST be deleted strictly before document_chunks (prevents evidence_chunk_id_fkey)
        assert "evidence" in delete_statements and "document_chunks" in delete_statements
        assert delete_statements.index("evidence") < delete_statements.index("document_chunks")
        assert delete_statements.index("tasks") < delete_statements.index("evidence")
        assert delete_statements.index("document_chunks") < delete_statements.index("documents")
        assert delete_statements.index("projects") == len(delete_statements) - 1

        # Verify demo project gone & real project untouched
        db.expire_all()
        assert db.query(Project).filter(Project.id == demo_id).first() is None
        assert db.query(DocumentChunk).filter(DocumentChunk.project_id == demo_id).count() == 0
        assert db.query(Evidence).filter(Evidence.project_id == demo_id).count() == 0
        assert db.query(User).filter(User.id == owner.id).first() is not None

        assert db.query(Project).filter(Project.id == real_id).first() is not None
        assert db.query(Evidence).filter(Evidence.project_id == real_id).count() == 1
        assert db.query(DocumentChunk).filter(DocumentChunk.project_id == real_id).count() == 1

        # Required audit logs preserved (detached PROJECT_DELETED & DEMO_PROJECT_DELETED)
        del_audit = (
            db.query(AuditLog)
            .filter(AuditLog.user_id == owner.id, AuditLog.action == "PROJECT_DELETED")
            .order_by(AuditLog.id.desc())
            .first()
        )
        assert del_audit is not None

        # Cleanup real test project cleanly too
        real_proj = db.query(Project).filter(Project.id == real_id).first()
        with patch.object(vector_store, "delete_project_collection"):
            delete_project_transactional(db, real_proj, actor_user=owner)
        assert db.query(Project).filter(Project.id == real_id).first() is None
    finally:
        if owner is not None:
            for leftover in db.query(Project).filter(Project.owner_id == owner.id).all():
                delete_project_transactional(db, leftover, actor_user=owner)
            db.query(AuditLog).filter(AuditLog.user_id == owner.id).delete()
            db.commit()
            db.delete(owner)
            db.commit()
        db.close()


def test_transaction_rollback_and_unauthorized_deletion_rejection():
    from app.main import app, vector_store

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    owner = None
    member = None
    outsider = None
    try:
        owner = _make_user(db, UserRole.PROJECT_MANAGER.value, prefix="own")
        member = _make_user(db, UserRole.TEAM_MEMBER.value, prefix="mem")
        outsider = _make_user(db, UserRole.PROJECT_MANAGER.value, prefix="out")

        bundle = _seed_full_project_graph(db, owner, name="Rollback Integrity Project", is_demo=False)
        pid = bundle["project"].id
        db.add(ProjectMembership(project_id=pid, user_id=member.id, role=UserRole.TEAM_MEMBER.value))
        db.commit()

        # 1. Unauthorized role (TEAM_MEMBER) and outsider PM rejected with 403
        mem_headers = {"Authorization": f"Bearer {create_access_token({'sub': str(member.id), 'role': member.role})}"}
        out_headers = {"Authorization": f"Bearer {create_access_token({'sub': str(outsider.id), 'role': outsider.role})}"}

        async def _check_unauth():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
            ) as client:
                r1 = await client.delete(f"/api/projects/{pid}", headers=mem_headers)
                r2 = await client.delete(f"/api/projects/{pid}", headers=out_headers)
                assert r1.status_code == 403
                assert r2.status_code == 403

        asyncio.run(_check_unauth())
        assert db.query(Project).filter(Project.id == pid).first() is not None

        # 2. Failure mid-transaction rolls back ALL deletes & never calls external vector cleanup
        proj = db.query(Project).filter(Project.id == pid).first()
        with patch(
            "app.services.project_deletion_service._delete_single_project_in_tx",
            side_effect=IntegrityError("DELETE FROM document_chunks", None, Exception("evidence_chunk_id_fkey")),
        ), patch.object(vector_store, "delete_project_collection") as mock_vec:
            with pytest.raises(ProjectDeletionError) as exc_info:
                delete_project_transactional(db, proj, actor_user=owner)
            assert exc_info.value.status_code == 409
            mock_vec.assert_not_called()

        # Confirm zero rows were lost
        db.expire_all()
        assert db.query(Project).filter(Project.id == pid).first() is not None
        assert db.query(Evidence).filter(Evidence.project_id == pid).count() == 1
        assert db.query(DocumentChunk).filter(DocumentChunk.project_id == pid).count() == 1

        # Now delete cleanly so test user can be removed
        with patch.object(vector_store, "delete_project_collection"):
            delete_project_transactional(db, db.query(Project).filter(Project.id == pid).first(), actor_user=owner)
    finally:
        for u in (owner, member, outsider):
            if u is not None:
                db.query(AuditLog).filter(AuditLog.user_id == u.id).delete()
                db.commit()
                db.delete(u)
                db.commit()
        db.close()


def test_repeated_demo_purge_reload_and_no_auto_reseed():
    from app.main import _run_background_demo_seed, _startup_state, vector_store

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    owner = None
    try:
        owner = _make_user(db, UserRole.ADMIN.value, prefix="rep_demo")
        real_bundle = _seed_full_project_graph(db, owner, name="Preserved Real Project", is_demo=False)
        real_id = real_bundle["project"].id

        with patch.object(vector_store, "delete_project_collection"), patch.object(vector_store, "add_chunks"):
            # Cycle 1: Load -> Purge -> Verify real untouched -> Reload
            d1 = load_sample_dataset(db, owner)
            d1_id = d1.id
            assert d1.is_demo is True
            assert purge_sample_dataset(db, owner) is True
            assert db.query(Project).filter(Project.id == d1_id).first() is None
            assert db.query(Project).filter(Project.id == real_id).first() is not None

            # Cycle 2: Can still reload explicitly after purge!
            db.add(AuditLog(user_id=owner.id, action="DEMO_DATASET_LOADED", details="Reloaded demo manually"))
            db.commit()
            d2 = load_sample_dataset(db, owner)
            d2_id = d2.id
            assert d2.is_demo is True and d2_id is not None
            assert db.query(Evidence).filter(Evidence.project_id == d2_id, Evidence.chunk_id.isnot(None)).count() > 0
            assert purge_sample_dataset(db, owner) is True
            assert db.query(Project).filter(Project.id == d2_id).first() is None

            # Verify background auto-seed respects DEMO_PROJECT_DELETED when DB has 0 projects
            delete_project_transactional(db, db.query(Project).filter(Project.id == real_id).first(), actor_user=owner)
            # Test auto-seed suppression cleanly even if prior suite tests created other projects
            with patch.object(db, "query", wraps=db.query):
                from sqlalchemy.orm import sessionmaker as sa_sm
                import tempfile as tf
                with tf.TemporaryDirectory() as tdir:
                    from sqlalchemy import create_engine as sa_ce
                    iso_eng = sa_ce(f"sqlite:///{tdir}/iso.db")
                    Base.metadata.create_all(bind=iso_eng)
                    IsoSess = sa_sm(bind=iso_eng)
                    with patch("app.main.SessionLocal", IsoSess):
                        iso_db = IsoSess()
                        iso_db.add(AuditLog(action="DEMO_PROJECT_DELETED", details="Deleted demo"))
                        iso_db.commit()
                        iso_db.close()
                        _run_background_demo_seed(force=True)
                        assert _startup_state["background_seed"] == "skipped_previously_deleted"
                    iso_eng.dispose()
    finally:
        if owner is not None:
            for leftover in db.query(Project).filter(Project.owner_id == owner.id).all():
                delete_project_transactional(db, leftover, actor_user=owner)
            db.query(AuditLog).filter(AuditLog.user_id == owner.id).delete()
            db.commit()
            db.delete(owner)
            db.commit()
        db.close()


@pytest.mark.skipif(not os.environ.get("TEST_POSTGRES_URL"), reason="Live TEST_POSTGRES_URL not configured locally")
def test_live_postgresql_project_deletion_end_to_end():
    """Runs real PostgreSQL FK constraint validation when TEST_POSTGRES_URL is supplied."""
    from sqlalchemy import create_engine as sa_create_engine
    from sqlalchemy.orm import sessionmaker as sa_sessionmaker

    pg_engine = sa_create_engine(os.environ["TEST_POSTGRES_URL"])
    Base.metadata.create_all(bind=pg_engine)
    PgSession = sa_sessionmaker(bind=pg_engine)
    pg_db = PgSession()
    owner = None
    try:
        owner = _make_user(pg_db, UserRole.ADMIN.value, prefix="pg")
        bundle = _seed_full_project_graph(pg_db, owner, name="Postgres Real Deletion Verification", is_demo=True)
        pid = bundle["project"].id
        delete_project_transactional(pg_db, bundle["project"], actor_user=owner)
        assert pg_db.query(Project).filter(Project.id == pid).first() is None
        assert pg_db.query(Evidence).filter(Evidence.project_id == pid).count() == 0
        assert pg_db.query(DocumentChunk).filter(DocumentChunk.project_id == pid).count() == 0
    finally:
        if owner is not None:
            pg_db.query(AuditLog).filter(AuditLog.user_id == owner.id).delete()
            pg_db.commit()
            pg_db.delete(owner)
            pg_db.commit()
        pg_db.close()
        pg_engine.dispose()
