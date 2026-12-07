import asyncio
import uuid

import httpx

from app.core.security import create_access_token, get_password_hash
from app.database.session import SessionLocal
from app.main import app
from app.models.all_models import (
    BugClassification,
    BugDebtItem,
    CommitRecord,
    EmployeeHandover,
    EmployeeProfile,
    HandoverLifecycleStatus,
    KnowledgeGapItem,
    PriorityLevel,
    Project,
    ProjectMembership,
    User,
    UserRole,
)
from app.schemas.all_schemas import EmployeePassportResponse, IncomingWorkspaceResponse


def _seed_smart_review_like_project(db):
    owner = User(
        name="Project Team Owner",
        email=f"owner_dir_{uuid.uuid4().hex[:6]}@example.com",
        password_hash=get_password_hash("StrongPass!123"),
        role=UserRole.TEAM_MEMBER.value,
        is_active=True,
    )
    new_joiner_user = User(
        name="Aria New Joiner",
        email=f"aria_inc_{uuid.uuid4().hex[:6]}@example.com",
        password_hash=get_password_hash("StrongPass!123"),
        role=UserRole.INCOMING_MEMBER.value,
        is_active=True,
    )
    outsider = User(
        name="Outsider Member",
        email=f"out_dir_{uuid.uuid4().hex[:6]}@example.com",
        password_hash=get_password_hash("StrongPass!123"),
        role=UserRole.TEAM_MEMBER.value,
        is_active=True,
    )
    db.add_all([owner, new_joiner_user, outsider])
    db.commit()
    db.refresh(owner)
    db.refresh(new_joiner_user)
    db.refresh(outsider)

    proj = Project(
        name=f"Smart Review Analyzer Test {uuid.uuid4().hex[:4]}",
        description="Handover direction regression project",
        owner_id=owner.id,
        is_demo=False,
    )
    db.add(proj)
    db.commit()
    db.refresh(proj)

    db.add(ProjectMembership(project_id=proj.id, user_id=new_joiner_user.id, role=UserRole.INCOMING_MEMBER.value))

    # Deliberately insert Sarthak (19 commits) FIRST so list order matches production bug condition
    sarthak = EmployeeProfile(
        project_id=proj.id,
        name="Sarthak Gaware",
        employee_id_code="gh:Sarthak79726",
        role_title="Backend Developer",
        department="Engineering",
        responsibilities=["Main", "Api"],
        handover_status=HandoverLifecycleStatus.ACTIVE.value,
    )
    suraj = EmployeeProfile(
        project_id=proj.id,
        name="surajsingh4507-del",
        employee_id_code="gh:surajsingh4507-del",
        role_title="ML / NLP Developer",
        department="Engineering",
        responsibilities=["ML Trainer", "Models", "NLP Engine"],
        handover_status=HandoverLifecycleStatus.ACTIVE.value,
    )
    db.add_all([sarthak, suraj])
    db.commit()
    db.refresh(sarthak)
    db.refresh(suraj)

    # 19 commits for Sarthak
    for idx in range(19):
        db.add(
            CommitRecord(
                project_id=proj.id,
                employee_id=sarthak.id,
                commit_hash=f"sarthak_{idx:04d}" + "1" * 24,
                message=f"feat(api): Sarthak UI/API work #{idx + 1}",
                branch="main",
                changed_files=["main.py", "api/index.py"],
                affected_modules=["Main", "Api"],
                timestamp=f"2026-10-{(idx % 28) + 1:02d}T12:00:00Z",
            )
        )

    # 15 commits for Suraj across ML Trainer, Models, NLP Engine
    suraj_files = ["ml_trainer.py", "models/sentiment_lr_model.pkl", "nlp_engine.py"]
    for idx in range(15):
        db.add(
            CommitRecord(
                project_id=proj.id,
                employee_id=suraj.id,
                commit_hash=f"suraj_{idx:04d}" + "2" * 26,
                message=f"feat(ml): Suraj NLP/ML training step #{idx + 1}",
                branch="main",
                changed_files=suraj_files,
                affected_modules=["ML Trainer", "Models", "NLP Engine"],
                timestamp=f"2026-10-{(idx % 28) + 1:02d}T09:00:00Z",
            )
        )

    # Suraj's 4 potential bug/debt findings & 1 knowledge gap
    for b_idx in range(1, 5):
        db.add(
            BugDebtItem(
                project_id=proj.id,
                employee_id=suraj.id,
                issue_code=f"DEBT-{suraj.id}-{b_idx}",
                title=f"Suraj ML finding #{b_idx}",
                description=f"Verified debt finding #{b_idx} on Suraj module.",
                classification=BugClassification.POTENTIAL_BUG.value,
                severity=PriorityLevel.MEDIUM.value,
                priority="medium",
                affected_module="ML Trainer" if b_idx <= 2 else "NLP Engine",
                file_path="ml_trainer.py" if b_idx <= 2 else "nlp_engine.py",
                evidence_snippet=f"Commit suraj_000{b_idx}",
                recommended_next_action=f"Add targeted tests for Suraj finding #{b_idx}",
            )
        )
    db.add(
        KnowledgeGapItem(
            project_id=proj.id,
            employee_id=suraj.id,
            title="Concentration & handover risk across ML Trainer, Models, NLP Engine",
            category="unclear_ownership",
            description="Suraj authored all 15 commits across ML training and NLP engine pipelines.",
            affected_component="ML Trainer / NLP Engine",
            severity="medium",
        )
    )
    db.commit()
    return owner, new_joiner_user, outsider, proj, sarthak, suraj


def test_handover_direction_suraj_to_sarthak_never_swaps_and_scopes_reports_and_ai():
    """
    Reproduces exact Smart Review Analyzer production scenario:
    1. Sarthak (19 commits) is reconstructed FIRST -> Sarthak is in EVIDENCE_REVIEW.
    2. Handover is initiated from surajsingh4507-del (15 commits, 4 bugs, 1 gap) -> Sarthak.
    3. Verifies Incoming Workspace displays Suraj's 15 commits, ML Trainer/Models/NLP Engine
       responsibilities, 4 bugs, 1 gap, and personalized onboarding checklist — NEVER Sarthak's 19 commits.
    4. Verifies Ask AI & Formal Handover Report contain Suraj's data, not Sarthak's.
    5. Verifies no automatic acknowledgment occurs and cross-project IDOR returns 403.
    """
    db = SessionLocal()
    owner, new_joiner_user, outsider, proj, sarthak, suraj = _seed_smart_review_like_project(db)
    owner_id, inc_id, out_id = owner.id, new_joiner_user.id, outsider.id
    proj_id, sarthak_id, suraj_id = proj.id, sarthak.id, suraj.id
    db.close()

    owner_h = {"Authorization": f"Bearer {create_access_token({'sub': str(owner_id)})}"}
    out_h = {"Authorization": f"Bearer {create_access_token({'sub': str(out_id)})}"}

    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # Step 1: Reconstruct Sarthak FIRST (puts Sarthak into EVIDENCE_REVIEW)
            s_rec = await client.post(f"/api/employees/{sarthak_id}/reconstruct", headers=owner_h)
            assert s_rec.status_code == 200, s_rec.text
            assert s_rec.json()["employee"]["handover_status"] == HandoverLifecycleStatus.EVIDENCE_REVIEW.value

            # Step 2: Initiate handover Suraj -> Sarthak
            init_resp = await client.post(
                f"/api/employees/{suraj_id}/handover/initiate",
                json={"departing_employee_id": suraj_id, "successor_id": sarthak_id, "notes": "ML pipeline transfer"},
                headers=owner_h,
            )
            assert init_resp.status_code == 200, init_resp.text
            init_data = init_resp.json()["data"]
            handover_id = init_data["handover"]["id"]
            assert init_data["handover"]["departing_employee_id"] == suraj_id
            assert init_data["handover"]["successor_employee_id"] == sarthak_id
            assert init_data["handover"]["status"] == HandoverLifecycleStatus.HANDOVER_INITIATED.value
            assert init_data["handover"]["acknowledged_at"] is None  # Never auto-acknowledged

            # Step 3: Incoming Workspace MUST return Suraj's 15 commits, NOT Sarthak's 19 commits
            ws_resp = await client.get(
                f"/api/employees/project/{proj_id}/incoming-workspace",
                params={"handover_id": handover_id},
                headers=owner_h,
            )
            assert ws_resp.status_code == 200, ws_resp.text
            ws = IncomingWorkspaceResponse.model_validate(ws_resp.json())
            assert ws.handover is not None
            assert ws.handover.departing_employee_id == suraj_id
            assert ws.handover.successor_employee_id == sarthak_id
            assert ws.handover.departing_employee_name == "surajsingh4507-del"
            assert ws.handover.successor_employee_name == "Sarthak Gaware"
            assert ws.passport is not None
            assert ws.passport.employee.id == suraj_id
            assert len(ws.passport.commits) == 15
            assert all("Suraj NLP/ML" in c.message for c in ws.passport.commits)
            assert {"ML Trainer", "Models", "NLP Engine"}.issubset(set(ws.passport.employee.responsibilities))
            assert len(ws.passport.bugs_and_debt) == 4
            assert len(ws.passport.knowledge_gaps) == 1
            # Personalized onboarding checklist includes Suraj's bugs, gap, and modules
            plan_titles = [item.title for item in ws.passport.continuation_plan]
            assert any("ML Trainer" in t or "Suraj" in t for t in plan_titles)
            assert any("DEBT-" in t for t in plan_titles)
            assert any("knowledge gap" in t.lower() for t in plan_titles)

            # Step 4: Scoped Ask AI uses Suraj's evidence, not Sarthak's
            ask_resp = await client.post(
                "/api/ai/ask",
                json={
                    "project_id": proj_id,
                    "employee_id": suraj_id,
                    "question": "What bugs, responsibilities, and commits did the departing contributor leave?",
                },
                headers=owner_h,
            )
            assert ask_resp.status_code == 200, ask_resp.text
            ask_body = ask_resp.json()
            assert "15 commits" in ask_body["answer"]
            assert "ML Trainer" in ask_body["answer"]
            assert "Sarthak UI/API work" not in ask_body["answer"]

            # Step 5: Formal Handover Report scoped to Suraj -> Sarthak
            rep_resp = await client.post(
                f"/api/projects/{proj_id}/handovers",
                json={"title": "Suraj to Sarthak Dossier", "handover_id": handover_id},
                headers=owner_h,
            )
            assert rep_resp.status_code == 201, rep_resp.text
            rep = rep_resp.json()
            assert rep["departing_employee_id"] == suraj_id
            assert rep["successor_id"] == sarthak_id
            content = rep["report_content"]
            assert content["metadata"]["departing_employee_id"] == suraj_id
            assert content["metadata"]["commits_included"] == 15
            assert len(content["9_risks_and_blockers"]["unresolved_bugs"]) == 4
            assert len(content["11_unresolved_questions"]["knowledge_gaps"]) == 1

            # Step 6: Unrelated outsider is blocked (403)
            assert (
                await client.get(f"/api/employees/project/{proj_id}/incoming-workspace", headers=out_h)
            ).status_code == 403
            assert (
                await client.get(f"/api/employees/project/{proj_id}/handovers", headers=out_h)
            ).status_code == 403

    try:
        asyncio.run(_run())
    finally:
        db_clean = SessionLocal()
        try:
            for orphan in db_clean.query(Project).filter(Project.name.like("Smart Review Analyzer Test %")).all():
                db_clean.query(EmployeeHandover).filter(EmployeeHandover.project_id == orphan.id).delete()
                db_clean.query(EmployeeProfile).filter(EmployeeProfile.project_id == orphan.id).update(
                    {"assigned_successor_id": None}
                )
                db_clean.delete(orphan)
            for uid in (owner_id, inc_id, out_id):
                u = db_clean.query(User).filter(User.id == uid).first()
                if u:
                    db_clean.delete(u)
            db_clean.commit()
        finally:
            db_clean.close()


def test_zero_commit_successor_explicit_ack_completion_and_legacy_backfill():
    """
    Tests:
    1. Newly joined successor with ZERO GitHub commits receives Suraj's complete handover.
    2. Handover lifecycle cleanly separates initiation, acknowledgment (authorized explicit
       action only, returning 400 if completed before ack), and final completion.
    3. Legacy EmployeeProfile rows with assigned_successor_id backfill into EmployeeHandover
       while ignoring profiles that only have EVIDENCE_REVIEW.
    """
    db = SessionLocal()
    owner, new_joiner_user, outsider, proj, sarthak, suraj = _seed_smart_review_like_project(db)

    # Newly joined successor with 0 GitHub commits linked to new_joiner_user
    zero_succ = EmployeeProfile(
        project_id=proj.id,
        user_id=new_joiner_user.id,
        name=new_joiner_user.name,
        role_title="Incoming ML Engineer",
        department="Engineering",
        handover_status=HandoverLifecycleStatus.ACTIVE.value,
    )
    db.add(zero_succ)
    db.commit()
    db.refresh(zero_succ)

    owner_id, inc_id, out_id = owner.id, new_joiner_user.id, outsider.id
    proj_id, sarthak_id, suraj_id, zero_succ_id = proj.id, sarthak.id, suraj.id, zero_succ.id
    db.close()

    owner_h = {"Authorization": f"Bearer {create_access_token({'sub': str(owner_id)})}"}
    inc_h = {"Authorization": f"Bearer {create_access_token({'sub': str(inc_id)})}"}

    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # Initiate Suraj -> Zero-Commit New Joiner
            init_r = await client.post(
                f"/api/employees/{suraj_id}/handover/initiate",
                json={"successor_id": zero_succ_id, "notes": "Onboarding zero-commit joiner"},
                headers=owner_h,
            )
            assert init_r.status_code == 200, init_r.text
            h_id = init_r.json()["data"]["handover"]["id"]

            ws_r = await client.get(
                f"/api/employees/project/{proj_id}/incoming-workspace",
                params={"handover_id": h_id},
                headers=inc_h,
            )
            assert ws_r.status_code == 200, ws_r.text
            ws = ws_r.json()
            assert ws["handover"]["successor_employee_id"] == zero_succ_id
            assert ws["handover"]["departing_employee_id"] == suraj_id
            assert len(ws["passport"]["commits"]) == 15
            assert len(ws["passport"]["bugs_and_debt"]) == 4
            assert len(ws["passport"]["knowledge_gaps"]) == 1
            assert all(item["successor_id"] == zero_succ_id for item in ws["passport"]["continuation_plan"])

            # Cannot complete before explicit acknowledgment
            early_complete = await client.post(
                f"/api/employees/handovers/{h_id}/complete",
                headers=owner_h,
            )
            assert early_complete.status_code == 400

            # Cannot acknowledge un-initiated employee (Sarthak has no handover initiated)
            bad_ack = await client.post(
                f"/api/employees/{sarthak_id}/handover/acknowledge",
                json={"comments": "Invalid"},
                headers=inc_h,
            )
            assert bad_ack.status_code == 400

            # Explicit authorized acknowledgment by incoming user
            ack_r = await client.post(
                f"/api/employees/{suraj_id}/handover/acknowledge",
                json={"handover_id": h_id, "comments": "Verified Suraj's 15 commits and 4 debt items."},
                headers=inc_h,
            )
            assert ack_r.status_code == 200, ack_r.text
            assert ack_r.json()["handover_status"] == HandoverLifecycleStatus.ACKNOWLEDGED.value
            assert ack_r.json()["acknowledged_by"] == "Aria New Joiner"

            # Explicit final completion by project owner
            comp_r = await client.post(
                f"/api/employees/handovers/{h_id}/complete",
                json={"comments": "Completed Day-1 takeover"},
                headers=owner_h,
            )
            assert comp_r.status_code == 200, comp_r.text
            assert comp_r.json()["status"] == HandoverLifecycleStatus.COMPLETED.value
            assert comp_r.json()["completed_at"] is not None

            # Verify legacy backfill: delete EmployeeHandover rows and simulate pre-migration Neon DB state
            db_mig = SessionLocal()
            try:
                db_mig.query(EmployeeHandover).filter(EmployeeHandover.project_id == proj_id).delete()
                s_row = db_mig.query(EmployeeProfile).filter(EmployeeProfile.id == sarthak_id).first()
                s_row.handover_status = HandoverLifecycleStatus.EVIDENCE_REVIEW.value
                s_row.assigned_successor_id = None
                sur_row = db_mig.query(EmployeeProfile).filter(EmployeeProfile.id == suraj_id).first()
                sur_row.handover_status = HandoverLifecycleStatus.EVIDENCE_REVIEW.value
                sur_row.assigned_successor_id = sarthak_id
                db_mig.commit()
            finally:
                db_mig.close()

            legacy_ws = await client.get(
                f"/api/employees/project/{proj_id}/incoming-workspace",
                headers=owner_h,
            )
            assert legacy_ws.status_code == 200, legacy_ws.text
            lws = legacy_ws.json()
            assert lws["handover"]["departing_employee_id"] == suraj_id
            assert lws["handover"]["successor_employee_id"] == sarthak_id
            assert lws["passport"]["employee"]["id"] == suraj_id
            assert len(lws["passport"]["commits"]) == 15

    try:
        asyncio.run(_run())
    finally:
        db_clean = SessionLocal()
        try:
            for orphan in db_clean.query(Project).filter(Project.name.like("Smart Review Analyzer Test %")).all():
                db_clean.query(EmployeeHandover).filter(EmployeeHandover.project_id == orphan.id).delete()
                db_clean.query(EmployeeProfile).filter(EmployeeProfile.project_id == orphan.id).update(
                    {"assigned_successor_id": None}
                )
                db_clean.delete(orphan)
            for uid in (owner_id, inc_id, out_id):
                u = db_clean.query(User).filter(User.id == uid).first()
                if u:
                    db_clean.delete(u)
            db_clean.commit()
        finally:
            db_clean.close()
