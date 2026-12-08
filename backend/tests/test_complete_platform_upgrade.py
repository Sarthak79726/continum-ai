import os
import sys
import uuid
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.main import app
from app.database.session import SessionLocal, Base, engine
from app.models.all_models import (
    User,
    UserRole,
    Project,
    ProjectMembership,
    EmployeeProfile,
    BugDebtItem,
    BugClassification,
    PriorityLevel,
    ConflictItem,
    Document,
    DocumentChunk,
    Evidence,
    VerificationStatus,
    SourceConnection,
)
from app.core.security import get_password_hash, create_access_token, decrypt_secret, encrypt_secret


client = TestClient(app)


def _auth_headers(user: User) -> dict:
    token = create_access_token({"sub": str(user.id), "email": user.email, "role": user.role})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def isolated_env():
    db = SessionLocal()
    try:
        uid = uuid.uuid4().hex[:8]
        pm = User(
            name=f"PM {uid}",
            email=f"pm_{uid}@continuum.ai",
            password_hash=get_password_hash("password123"),
            role=UserRole.PROJECT_MANAGER.value,
            is_active=True,
        )
        successor = User(
            name=f"Successor {uid}",
            email=f"succ_{uid}@continuum.ai",
            password_hash=get_password_hash("password123"),
            role=UserRole.INCOMING_MEMBER.value,
            is_active=True,
        )
        outsider = User(
            name=f"Outsider {uid}",
            email=f"out_{uid}@continuum.ai",
            password_hash=get_password_hash("password123"),
            role=UserRole.TEAM_MEMBER.value,
            is_active=True,
        )
        demo_user = db.query(User).filter(User.email == "demo@continuum.ai").first()
        if not demo_user:
            demo_user = User(
                name="Demo User",
                email="demo@continuum.ai",
                password_hash=get_password_hash("password123"),
                role=UserRole.ADMIN.value,
                is_active=True,
            )
            db.add(demo_user)

        db.add_all([pm, successor, outsider])
        db.commit()
        db.refresh(pm)
        db.refresh(successor)
        db.refresh(outsider)
        db.refresh(demo_user)

        project = Project(
            name=f"UpgradeVerify-{uid}",
            description="Automated verification project",
            status="active",
            owner_id=pm.id,
            is_demo=False,
        )
        db.add(project)
        db.commit()
        db.refresh(project)

        db.add(
            ProjectMembership(
                project_id=project.id,
                user_id=successor.id,
                role=UserRole.INCOMING_MEMBER.value,
            )
        )
        db.commit()

        yield {
            "db": db,
            "pm": pm,
            "successor": successor,
            "outsider": outsider,
            "demo_user": demo_user,
            "project": project,
            "uid": uid,
        }
    finally:
        db.close()


def test_demo_isolation_and_outsider_blocked(isolated_env):
    env = isolated_env
    proj_id = env["project"].id

    # Outsider cannot read private project
    res_out = client.get(f"/api/projects/{proj_id}", headers=_auth_headers(env["outsider"]))
    assert res_out.status_code == 403

    # demo@continuum.ai cannot access a non-demo project it does not own or belong to
    res_demo = client.get(f"/api/projects/{proj_id}", headers=_auth_headers(env["demo_user"]))
    assert res_demo.status_code == 403


def test_project_overview_archive_and_analytics(isolated_env):
    env = isolated_env
    proj_id = env["project"].id
    headers = _auth_headers(env["pm"])

    ov = client.get(f"/api/projects/{proj_id}/overview", headers=headers)
    assert ov.status_code == 200
    assert ov.json()["project_id"] == proj_id

    arch = client.post(f"/api/projects/{proj_id}/archive", headers=headers)
    assert arch.status_code == 200
    assert arch.json()["status"] == "archived"

    unarch = client.post(f"/api/projects/{proj_id}/unarchive", headers=headers)
    assert unarch.status_code == 200
    assert unarch.json()["status"] == "active"

    analytics = client.get(f"/api/analytics?project_id={proj_id}", headers=headers)
    assert analytics.status_code == 200
    body = analytics.json()
    assert "handover_readiness_pct" in body
    assert "evidence_coverage_pct" in body


def test_document_upload_rejects_legacy_doc_and_supports_preview_and_reindex(isolated_env):
    env = isolated_env
    proj_id = env["project"].id
    headers = _auth_headers(env["pm"])

    # Reject binary .doc
    bad_upload = client.post(
        f"/api/projects/{proj_id}/documents",
        headers=headers,
        files=[("files", ("legacy.doc", b"\xd0\xcf\x11\xe0dummy", "application/msword"))],
    )
    assert bad_upload.status_code == 400

    # Accept .md with category & preview
    good_upload = client.post(
        f"/api/projects/{proj_id}/documents?category=architecture",
        headers=headers,
        files=[
            (
                "files",
                (
                    "architecture.md",
                    b"# Architecture\nFastAPI backend serves /api/auth/login using PostgreSQL and SQLAlchemy.",
                    "text/markdown",
                ),
            )
        ],
    )
    assert good_upload.status_code == 200
    doc_id = good_upload.json()[0]["id"]

    prev = client.get(f"/api/documents/{doc_id}/preview", headers=headers)
    assert prev.status_code == 200
    assert "FastAPI backend" in prev.json()["preview_text"]

    upd = client.put(
        f"/api/documents/{doc_id}",
        headers=headers,
        json={"category": "runbook"},
    )
    assert upd.status_code == 200
    assert upd.json()["category"] == "runbook"

    reidx = client.post(f"/api/documents/{doc_id}/reindex", headers=headers)
    assert reidx.status_code == 200


def test_evidence_reverify_flag_and_review_queue(isolated_env):
    env = isolated_env
    db = env["db"]
    proj_id = env["project"].id
    headers = _auth_headers(env["pm"])

    doc = Document(
        project_id=proj_id,
        uploaded_by=env["pm"].id,
        filename="notes.md",
        file_type=".md",
        file_size=120,
        storage_path="/tmp/notes.md",
        processing_status="processed",
        preview_text="Redis rate limiter protects auth endpoints.",
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    chunk = DocumentChunk(
        document_id=doc.id,
        project_id=proj_id,
        chunk_index=0,
        page_number=1,
        extracted_text="Redis rate limiter protects /api/auth/login endpoints from brute force traffic.",
    )
    db.add(chunk)
    db.commit()
    db.refresh(chunk)

    ev = Evidence(
        project_id=proj_id,
        document_id=doc.id,
        chunk_id=chunk.id,
        claim_text="Redis rate limiter protects login endpoints.",
        source_snippet="Redis rate limiter protects /api/auth/login endpoints",
        verification_status=VerificationStatus.NEEDS_REVIEW.value,
        quality_label="Inferred",
    )
    db.add(ev)
    db.commit()
    db.refresh(ev)

    rev = client.post(f"/api/evidence/{ev.id}/reverify", headers=headers)
    assert rev.status_code == 200
    assert rev.json()["verification_status"] == "VERIFIED"

    flg = client.post(
        f"/api/evidence/{ev.id}/flag",
        headers=headers,
        json={"reason": "Verify Redis cluster mode config"},
    )
    assert flg.status_code == 200
    assert flg.json()["flagged"] is True

    queue = client.get(f"/api/reviews?project_id={proj_id}", headers=headers)
    assert queue.status_code == 200
    assert any(item["id"] == ev.id for item in queue.json().get("flagged_evidence", []))


def test_conflicts_assign_dismiss_update_reopen(isolated_env):
    env = isolated_env
    db = env["db"]
    proj_id = env["project"].id
    headers = _auth_headers(env["pm"])

    c = ConflictItem(
        project_id=proj_id,
        title="Auth Token Expiry Mismatch",
        statement_a="JWT expires in 24h",
        source_a="PRD.md",
        statement_b="ACCESS_TOKEN_EXPIRE_MINUTES = 60",
        source_b="config.py",
        conflict_type="DOCUMENTATION_VS_CODE",
        resolution_status="open",
    )
    db.add(c)
    db.commit()
    db.refresh(c)

    assigned = client.post(
        f"/api/conflicts/{c.id}/assign",
        headers=headers,
        json={"assigned_to_user_id": env["successor"].id},
    )
    assert assigned.status_code == 200
    assert assigned.json()["assigned_to_user_id"] == env["successor"].id

    edited = client.put(
        f"/api/conflicts/{c.id}",
        headers=headers,
        json={"title": "Updated Auth Token Expiry Mismatch"},
    )
    assert edited.status_code == 200
    assert edited.json()["title"] == "Updated Auth Token Expiry Mismatch"

    dismissed = client.post(
        f"/api/conflicts/{c.id}/dismiss",
        headers=headers,
        json={"reason": "PRD reflects legacy v1 design"},
    )
    assert dismissed.status_code == 200
    assert dismissed.json()["resolution_status"] == "dismissed"

    reopened = client.post(f"/api/conflicts/{c.id}/reopen", headers=headers)
    assert reopened.status_code == 200
    assert reopened.json()["resolution_status"] == "open"


def test_tech_debt_passport_async_job_snapshot_and_reports(isolated_env):
    env = isolated_env
    db = env["db"]
    proj_id = env["project"].id
    pm_headers = _auth_headers(env["pm"])
    succ_headers = _auth_headers(env["successor"])

    departing = EmployeeProfile(
        project_id=proj_id,
        employee_id_code=f"EMP-{env['uid']}",
        name="Departing Lead",
        role_title="Backend Architect",
        department="Engineering",
        responsibilities=["API Gateway", "Auth"],
        contribution_summary="Built core backend services.",
    )
    incoming = EmployeeProfile(
        project_id=proj_id,
        user_id=env["successor"].id,
        employee_id_code=f"INC-{env['uid']}",
        name=env["successor"].name,
        role_title="Incoming Software Engineer",
        department="Engineering",
        responsibilities=["Onboarding"],
        contribution_summary="New joiner inheriting codebase.",
    )
    db.add_all([departing, incoming])
    db.commit()
    db.refresh(departing)
    db.refresh(incoming)

    db.add(
        BugDebtItem(
            project_id=proj_id,
            employee_id=departing.id,
            issue_code="DEBT-01",
            title="Refactor monolithic parser",
            description="Parser function exceeds 200 lines.",
            classification=BugClassification.TECH_DEBT.value,
            severity=PriorityLevel.MEDIUM.value,
            priority="medium",
            affected_module="parser.py",
        )
    )
    db.commit()

    # Background reconstruct async job creation
    async_res = client.post(f"/api/employees/{departing.id}/reconstruct/async", headers=pm_headers)
    assert async_res.status_code == 200
    job_id = async_res.json()["job_id"]

    job_status = client.get(f"/api/jobs/{job_id}", headers=pm_headers)
    assert job_status.status_code == 200
    assert job_status.json()["id"] == job_id

    # Initiate handover creates immutable HandoverSnapshot
    init_res = client.post(
        f"/api/employees/{departing.id}/handover/initiate",
        headers=pm_headers,
        json={"departing_employee_id": departing.id, "successor_id": incoming.id, "notes": "Verify webhooks"},
    )
    assert init_res.status_code == 200
    handovers_list = client.get(f"/api/employees/project/{proj_id}/handovers", headers=pm_headers)
    assert handovers_list.status_code == 200
    handover_id = handovers_list.json()[0]["id"]

    snap_res = client.get(f"/api/employees/handovers/{handover_id}/snapshot", headers=succ_headers)
    assert snap_res.status_code == 200
    assert snap_res.json()["handover_id"] == handover_id

    # Generate 25-point handover dossier & export JSON + PDF + request-changes + comment
    rep_res = client.post(
        f"/api/projects/{proj_id}/handovers",
        headers=pm_headers,
        json={
            "title": "Dossier v1",
            "view_mode": "incoming_member_view",
            "departing_employee_id": departing.id,
            "successor_employee_id": incoming.id,
            "handover_id": handover_id,
        },
    )
    assert rep_res.status_code in (200, 201)
    report_id = rep_res.json()["id"]
    content = rep_res.json()["report_content"]
    assert "15_environment_and_deployment" in content
    assert "16_analysis_limitations" in content

    json_dl = client.get(f"/api/handovers/{report_id}/json", headers=pm_headers)
    assert json_dl.status_code == 200

    pdf_dl = client.get(f"/api/handovers/{report_id}/pdf", headers=pm_headers)
    assert pdf_dl.status_code == 200
    assert pdf_dl.content.startswith(b"%PDF")

    cmt = client.post(
        f"/api/handovers/{report_id}/comments",
        headers=pm_headers,
        json={"comment": "Checked TECH_DEBT coverage."},
    )
    assert cmt.status_code in (200, 201)

    req_chg = client.post(
        f"/api/handovers/{report_id}/request-changes",
        headers=pm_headers,
        json={"action": "changes_requested", "comments": "Add env var doc"},
    )
    assert req_chg.status_code == 200
    assert req_chg.json()["status"] == "rejected"


def test_ask_ai_conversations_global_search_team_and_encrypted_source(isolated_env):
    env = isolated_env
    db = env["db"]
    proj_id = env["project"].id
    pm_headers = _auth_headers(env["pm"])
    outsider_headers = _auth_headers(env["outsider"])

    # Ask AI thread persistence + <untrusted_evidence> escaping safety
    ask1 = client.post(
        "/api/ai/ask",
        headers=pm_headers,
        json={"project_id": proj_id, "question": "What bugs or APIs exist in this project?", "role_scope": "BACKEND"},
    )
    assert ask1.status_code == 200

    threads = client.get(f"/api/ai/conversations/{proj_id}", headers=pm_headers)
    assert threads.status_code == 200
    assert len(threads.json()) >= 1
    conv_id = threads.json()[0]["id"]

    del_conv = client.delete(f"/api/ai/conversations/{conv_id}", headers=pm_headers)
    assert del_conv.status_code == 200

    # Global Search project isolation
    search_pm = client.get(f"/api/search?q={env['project'].name[:10]}", headers=pm_headers)
    assert search_pm.status_code == 200
    assert search_pm.json()["total"] >= 1

    search_out = client.get(f"/api/search?q={env['project'].name}", headers=outsider_headers)
    assert search_out.status_code == 200
    assert all(r["project_id"] != proj_id for r in search_out.json()["results"])

    # Team invite + role update JSON + audit log
    invite_email = f"new_dev_{env['uid']}@continuum.ai"
    inv = client.post(
        f"/api/projects/{proj_id}/members/invite",
        headers=pm_headers,
        json={
            "name": "Invited Dev",
            "email": invite_email,
            "password": "Password123!",
            "role": "INCOMING_MEMBER",
            "create_employee_profile": True,
        },
    )
    assert inv.status_code in (200, 201)
    invited_uid = inv.json()["member"]["user_id"]

    role_upd = client.put(
        f"/api/projects/{proj_id}/members/{invited_uid}",
        headers=pm_headers,
        json={"role": "TEAM_MEMBER"},
    )
    assert role_upd.status_code == 200
    assert role_upd.json()["role"] == "TEAM_MEMBER"

    audit = client.get(f"/api/projects/{proj_id}/members/audit", headers=pm_headers)
    assert audit.status_code == 200
    assert len(audit.json()) >= 1

    # Encrypted GitHub token round-trip
    sc = SourceConnection(
        project_id=proj_id,
        source_type="github",
        connection_name="org/repo",
        repository_url="https://github.com/org/repo",
        branch="main",
        auth_token_preview="ghp_****9999",
        encrypted_token=encrypt_secret("ghp_secretvalue_12349999"),
        sync_status="connected",
    )
    db.add(sc)
    db.commit()
    db.refresh(sc)
    assert decrypt_secret(sc.encrypted_token) == "ghp_secretvalue_12349999"

    tok_upd = client.put(
        f"/api/sources/{sc.id}/token",
        headers=pm_headers,
        json={"token": "ghp_rotatedtoken_8888"},
    )
    assert tok_upd.status_code == 200
    assert "8888" in tok_upd.json()["auth_token_preview"]
    assert "ghp_rotatedtoken_8888" not in str(tok_upd.json())
