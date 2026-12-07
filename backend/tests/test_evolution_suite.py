import hashlib
import hmac
import os
import sys
import uuid
import pytest
import httpx
from datetime import datetime, timezone
from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.main import app
from app.database.session import SessionLocal
from app.models.all_models import (
    User,
    UserRole,
    Project,
    ProjectMembership,
    EmployeeProfile,
    EmployeeHandover,
    HandoverReport,
    ReportStatus,
    Document,
    DocumentChunk,
    Evidence,
    VerificationStatus,
    Task,
    PullRequestRecord,
    APIEndpointRecord,
    SourceConnection,
    HandoverLifecycleStatus,
)
from app.core.security import get_password_hash, create_access_token, hash_token
from app.services.code_analysis.analyzer import analyze_repository_files
from app.services.ai_engine.provider import DeterministicLocalExtractor
from app.services.handover_generator.pdf_exporter import generate_handover_pdf


def test_python_ast_js_sql_analyzer_routes_models_env_and_test_coverage():
    files = {
        "backend/routes/items.py": '''
from fastapi import APIRouter, Depends
router = APIRouter(prefix="/items")

def get_current_user():
    return None

@router.get("/list")
def list_items(limit: int = 10, user=Depends(get_current_user)):
    """Lists active items."""
    return []

@router.post("/todo-stub")
def unimplemented_stub():
    # TODO: finish implementation before prod
    raise NotImplementedError()
''',
        "backend/app/main.py": '''
import os
from fastapi import FastAPI
from backend.routes.items import router as items_router
app = FastAPI()
app.include_router(items_router, prefix="/api/v1")
DB_HOST = os.getenv("CUSTOM_DATABASE_HOST", "localhost")
''',
        "backend/models.py": '''
from sqlalchemy import Column, Integer, String, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
class Base: pass

class Account(Base):
    __tablename__ = "accounts"
    id = Column(Integer, primary_key=True)
    email = Column(String(120), nullable=False)
    org_id: Mapped[int] = mapped_column(ForeignKey("orgs.id"))
''',
        "db/init.sql": '''
CREATE TABLE audit_events (
    id INT PRIMARY KEY,
    account_id INT NOT NULL,
    FOREIGN KEY (account_id) REFERENCES accounts(id)
);
''',
        "tests/test_items.py": '''
from backend.routes.items import list_items
def test_list_items_route():
    assert list_items() == []
''',
        "requirements.txt": "fastapi==0.115.0\nsqlalchemy>=2.0\n",
        ".env.example": "OTHER_KEY=123\n",
    }

    res = analyze_repository_files(files, list(files.keys()))

    assert "Python" in res["analyzed_languages"]
    assert "SQL" in res["analyzed_languages"]

    route_paths = {(r["method"], r["path"]): r for r in res["api_endpoints"]}
    assert ("GET", "/api/v1/items/list") in route_paths
    assert route_paths[("GET", "/api/v1/items/list")]["auth_required"] is True
    assert route_paths[("GET", "/api/v1/items/list")]["test_coverage_status"] == "COVERED"
    assert ("POST", "/api/v1/items/todo-stub") in route_paths
    assert route_paths[("POST", "/api/v1/items/todo-stub")]["implementation_status"] == "PARTIALLY_IMPLEMENTED"

    # Non-generic stub and TODO detection
    assert any("unimplemented_stub" in s["symbol"] for s in res["incomplete_stubs"])
    assert any(td["tag"] == "TODO" for td in res["todos"])
    assert "CUSTOM_DATABASE_HOST" in res["env_vars"]

    # SQLAlchemy + SQL schema extraction with canonical dict FKs
    tables = {s["table_name"]: s for s in res["schema_records"]}
    assert "accounts" in tables
    assert "audit_events" in tables
    assert tables["accounts"]["foreign_keys"][0]["target_table"] == "orgs"
    assert tables["audit_events"]["foreign_keys"][0]["references"] == "accounts.id"

    # Real test import coverage prevents false positive missing test on items.py
    assert res["file_test_coverage"]["backend/routes/items.py"] == "COVERED"


def test_deterministic_extractor_never_leaks_hardcoded_demo_data():
    ext = DeterministicLocalExtractor()
    out = ext.generate_structured_reconstruction(
        context="Empty custom workspace notes.",
        project_name="Acme Internal Billing",
        chunks=[],
    )
    serialized = str(out).lower()
    assert "rahul" not in serialized
    assert "smart campus" not in serialized
    assert "payment gateway sandbox" not in serialized
    assert "university billing office" not in serialized
    assert out["completed_tasks"] == []
    assert out["pending_tasks"] == []


def test_pdf_exporter_escapes_xml_brackets_safely():
    payload = {
        "metadata": {
            "project_name": "Project <script> & Co",
            "report_title": "Handover <Suraj & Sarthak>",
            "generated_at": "2026-12-07",
            "view_mode": "incoming_member_view",
        },
        "1_project_overview": {
            "title": "1. Project Overview <Test>",
            "purpose": "Handles <input> & output",
            "stage": "Production <v2>",
        },
        "2_project_objectives": {
            "objectives": ["Verify <A & B> handling"],
        },
    }
    pdf_buf = generate_handover_pdf(payload)
    raw = pdf_buf.read()
    assert raw.startswith(b"%PDF")


def test_evolution_security_rbac_handover_lifecycle_conflicts_and_webhooks():
    db = SessionLocal()
    tag = uuid.uuid4().hex[:6]

    pm = User(
        name="PM Manager",
        email=f"pm_{tag}@continuum.ai",
        password_hash=get_password_hash("ValidPass123!"),
        role=UserRole.PROJECT_MANAGER.value,
        is_active=True,
    )
    team_member_as_incoming = User(
        name="Reassigned Incoming",
        email=f"reassigned_{tag}@continuum.ai",
        password_hash=get_password_hash("ValidPass123!"),
        role=UserRole.TEAM_MEMBER.value,
        is_active=True,
    )
    other_incoming = User(
        name="Other Incoming",
        email=f"other_inc_{tag}@continuum.ai",
        password_hash=get_password_hash("ValidPass123!"),
        role=UserRole.INCOMING_MEMBER.value,
        is_active=True,
    )
    real_admin = User(
        name="System Admin",
        email=f"sysadmin_{tag}@continuum.ai",
        password_hash=get_password_hash("ValidPass123!"),
        role=UserRole.ADMIN.value,
        is_active=True,
    )
    db.add_all([pm, team_member_as_incoming, other_incoming, real_admin])
    db.commit()
    db.refresh(pm)
    db.refresh(team_member_as_incoming)
    db.refresh(other_incoming)
    db.refresh(real_admin)

    proj = Project(name=f"Evo Project {tag}", owner_id=pm.id, status="active", is_demo=False)
    other_proj = Project(name=f"Other Project {tag}", owner_id=real_admin.id, status="active", is_demo=False)
    db.add_all([proj, other_proj])
    db.commit()
    db.refresh(proj)
    db.refresh(other_proj)

    db.add_all([
        ProjectMembership(project_id=proj.id, user_id=team_member_as_incoming.id, role=UserRole.INCOMING_MEMBER.value),
        ProjectMembership(project_id=proj.id, user_id=other_incoming.id, role=UserRole.INCOMING_MEMBER.value),
    ])
    departing_emp = EmployeeProfile(
        project_id=proj.id,
        name="Departing Dev",
        role_title="Backend Engineer",
        handover_status=HandoverLifecycleStatus.ACTIVE.value,
    )
    other_proj_emp = EmployeeProfile(
        project_id=other_proj.id,
        name="Other Project Emp",
        role_title="Engineer",
        handover_status=HandoverLifecycleStatus.ACTIVE.value,
    )
    # Document + Evidence + Stale Evidence setup
    doc = Document(
        project_id=proj.id,
        uploaded_by=pm.id,
        filename="README.md",
        file_type="md",
        file_size=120,
        storage_path="./README.md",
        processing_status="processed",
    )
    db.add_all([departing_emp, other_proj_emp, doc])
    db.commit()
    db.refresh(departing_emp)
    db.refresh(other_proj_emp)
    db.refresh(doc)

    db.add(DocumentChunk(
        project_id=proj.id,
        document_id=doc.id,
        chunk_index=0,
        page_number=1,
        extracted_text="Active route documentation: GET /api/legacy/missing-handler and verified chunk phrase here.",
    ))
    db.add_all([
        Evidence(
            project_id=proj.id,
            document_id=doc.id,
            claim_text="Still valid claim",
            source_snippet="verified chunk phrase here",
            verification_status=VerificationStatus.VERIFIED.value,
            quality_label="Direct Citation",
        ),
        Evidence(
            project_id=proj.id,
            document_id=doc.id,
            claim_text="Removed stale claim",
            source_snippet="deleted function xyz no longer in document",
            verification_status=VerificationStatus.VERIFIED.value,
            quality_label="Direct Citation",
        ),
        APIEndpointRecord(
            project_id=proj.id,
            employee_id=departing_emp.id,
            method="GET",
            endpoint_path="/api/items/list",
            backend_module="items.py",
        ),
        Task(
            project_id=proj.id,
            title="Implement sentiment analyzer cache",
            status="completed",
            priority="high",
            owner="Departing Dev",
        ),
        PullRequestRecord(
            project_id=proj.id,
            employee_id=departing_emp.id,
            pr_number=7,
            title="Implement sentiment analyzer cache improvements",
            source_branch="feat/cache",
            target_branch="main",
            is_merged=False,
        ),
        SourceConnection(
            project_id=proj.id,
            source_type="github",
            connection_name=f"org/evo-{tag}",
            branch="main",
            sync_status="synced",
        ),
    ])
    db.commit()

    pm_id, inc_id, other_inc_id = pm.id, team_member_as_incoming.id, other_incoming.id
    proj_id, dep_id, other_emp_id = proj.id, departing_emp.id, other_proj_emp.id
    reassigned_email = team_member_as_incoming.email
    db.close()

    pm_h = {"Authorization": f"Bearer {create_access_token({'sub': str(pm_id)})}"}
    inc_h = {"Authorization": f"Bearer {create_access_token({'sub': str(inc_id)})}"}
    other_inc_h = {"Authorization": f"Bearer {create_access_token({'sub': str(other_inc_id)})}"}

    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # 1. Cross-project assigned_successor_id IDOR rejected
            bad_upd = await client.put(
                f"/api/employees/{dep_id}",
                json={"assigned_successor_id": other_emp_id},
                headers=pm_h,
            )
            assert bad_upd.status_code == 400

            # 2. Onboard zero-commit successor by work email without GitHub history
            succ_r = await client.post(
                f"/api/employees/project/{proj_id}",
                json={
                    "name": "Zero Commit Developer C",
                    "email": reassigned_email,
                    "role_title": "Incoming Developer C",
                    "project_role": "INCOMING_MEMBER",
                },
                headers=pm_h,
            )
            assert succ_r.status_code == 200, succ_r.text
            succ_id = succ_r.json()["id"]
            assert succ_r.json()["user_id"] == inc_id

            # 3. Privilege escalation via Team role string blocked
            bad_role = await client.post(
                f"/api/projects/{proj_id}/members",
                json={"email": f"sysadmin_{tag}@continuum.ai", "role": "ADMIN"},
                headers=pm_h,
            )
            assert bad_role.status_code == 400

            # 4. Initiate handover Departing -> Zero Commit Developer C
            init_r = await client.post(
                f"/api/employees/{dep_id}/handover/initiate",
                json={"successor_id": succ_id, "notes": "Onboarding transfer"},
                headers=pm_h,
            )
            assert init_r.status_code == 200
            h_id = init_r.json()["data"]["handover"]["id"]

            # 5. Transition lifecycle (submit_review -> approve)
            tr1 = await client.post(
                f"/api/employees/handovers/{h_id}/transition",
                json={"action": "submit_review", "comments": "Ready for PM verification"},
                headers=pm_h,
            )
            assert tr1.status_code == 200 and tr1.json()["status"] == "PENDING_APPROVAL"
            tr2 = await client.post(
                f"/api/employees/handovers/{h_id}/transition",
                json={"action": "approve", "comments": "Verified"},
                headers=pm_h,
            )
            assert tr2.status_code == 200 and tr2.json()["status"] == "APPROVED"

            # 6. Designated successor vs unauthorized other INCOMING_MEMBER ack guard
            unauth_ack = await client.post(
                f"/api/employees/{dep_id}/handover/acknowledge",
                json={"handover_id": h_id, "comments": "Hijacking ack"},
                headers=other_inc_h,
            )
            assert unauth_ack.status_code == 403

            # 7. Explainable Readiness telemetry in Incoming Workspace
            ws_r = await client.get(
                f"/api/employees/project/{proj_id}/incoming-workspace",
                params={"handover_id": h_id},
                headers=inc_h,
            )
            assert ws_r.status_code == 200
            assert "readiness" in ws_r.json()
            assert ws_r.json()["readiness"]["has_acknowledged"] is False
            assert "calculation_formula" in ws_r.json()["readiness"]

            # 8. Project-level INCOMING_MEMBER blocked from Review Centre unapproved dossiers & generating reports
            gen_rep_blocked = await client.post(
                f"/api/projects/{proj_id}/handovers",
                json={"title": "Unauthorized Draft", "departing_employee_id": dep_id},
                headers=inc_h,
            )
            assert gen_rep_blocked.status_code == 403

            rep_r = await client.post(
                f"/api/projects/{proj_id}/handovers",
                json={"title": "Official Dossier", "departing_employee_id": dep_id, "handover_id": h_id},
                headers=pm_h,
            )
            assert rep_r.status_code == 201
            rep_id = rep_r.json()["id"]

            rev_inc = await client.get("/api/reviews", headers=inc_h)
            assert rev_inc.status_code == 200
            assert all(item["status"] == "approved" for item in rev_inc.json()["pending"])
            assert len(rev_inc.json()["pending"]) == 0

            # Markdown export respects INCOMING_MEMBER restriction before approval, works after approve + supports reopen
            md_blocked = await client.get(f"/api/handovers/{rep_id}/markdown", headers=inc_h)
            assert md_blocked.status_code == 403

            app_r = await client.post(
                f"/api/handovers/{rep_id}/approve",
                json={"action": "approved", "comments": "Looks accurate"},
                headers=pm_h,
            )
            assert app_r.status_code == 200
            md_ok = await client.get(f"/api/handovers/{rep_id}/markdown", headers=inc_h)
            assert md_ok.status_code == 200 and "# " in md_ok.text

            # Approved report is immutable via PUT unless reopened first
            immut_r = await client.put(
                f"/api/handovers/{rep_id}",
                json={"title": "Silent Tamper"},
                headers=pm_h,
            )
            assert immut_r.status_code == 400

            reopen_r = await client.post(
                f"/api/handovers/{rep_id}/reopen",
                json={"action": "reopen", "comments": "Updating scope"},
                headers=pm_h,
            )
            assert reopen_r.status_code == 200 and reopen_r.json()["status"] == "pending_review"

            # 9. Cross-artifact Conflict Scan + Resolve + Reopen
            scan_r = await client.post(f"/api/conflicts/project/{proj_id}/scan", headers=pm_h)
            assert scan_r.status_code == 200
            confs = scan_r.json()
            assert len(confs) >= 1
            cid = confs[0]["id"]
            res_c = await client.post(
                f"/api/conflicts/{cid}/resolve",
                json={"resolution_notes": "Confirmed PR #7 supersedes task mark."},
                headers=pm_h,
            )
            assert res_c.status_code == 200 and res_c.json()["resolution_status"] == "resolved"
            reopen_c = await client.post(f"/api/conflicts/{cid}/reopen", headers=pm_h)
            assert reopen_c.status_code == 200 and reopen_c.json()["resolution_status"] == "open"

            # 10. Evidence Staleness Verification
            ev_r = await client.post(f"/api/projects/{proj_id}/evidence/verify", headers=pm_h)
            assert ev_r.status_code == 200
            assert ev_r.json()["verified"] == 1
            assert ev_r.json()["stale_or_needs_review"] == 1

            # 11. Signed GitHub Webhook verification
            os.environ["GITHUB_WEBHOOK_SECRET"] = "test-webhook-secret-xyz"
            try:
                body = b'{"repository":{"full_name":"org/evo-' + tag.encode() + b'"}}'
                bad_wh = await client.post(
                    "/api/sources/webhooks/github",
                    content=body,
                    headers={"X-Hub-Signature-256": "sha256=deadbeef", "X-GitHub-Event": "push"},
                )
                assert bad_wh.status_code == 401

                good_sig = "sha256=" + hmac.new(b"test-webhook-secret-xyz", body, hashlib.sha256).hexdigest()
                good_wh = await client.post(
                    "/api/sources/webhooks/github",
                    content=body,
                    headers={"X-Hub-Signature-256": good_sig, "X-GitHub-Event": "push"},
                )
                assert good_wh.status_code == 200
                assert good_wh.json()["matched_connections"] == 1
            finally:
                del os.environ["GITHUB_WEBHOOK_SECRET"]

    import asyncio
    asyncio.run(_run())
