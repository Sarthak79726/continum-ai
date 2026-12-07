import asyncio
import json
import uuid
from unittest.mock import patch

import httpx
import pytest

from app.core.security import create_access_token, get_password_hash
from app.database.session import SessionLocal
from app.main import app
from app.models.all_models import (
    BugDebtItem,
    CommitRecord,
    EmployeeProfile,
    HandoverLifecycleStatus,
    HandoverReport,
    Project,
    ProjectMembership,
    PullRequestRecord,
    Task,
    User,
    UserRole,
)
from app.schemas.all_schemas import EmployeePassportResponse
from app.services.sources.github_service import parse_github_reference


def test_parse_github_reference_variants():
    assert parse_github_reference(
        repo_url="https://github.com/surajsingh4507-del/Smart-Review-Analyzer"
    ) == ("surajsingh4507-del", "Smart-Review-Analyzer")
    assert parse_github_reference(
        repo_url="https://github.com/surajsingh4507-del/Smart-Review-Analyzer.git"
    ) == ("surajsingh4507-del", "Smart-Review-Analyzer")
    assert parse_github_reference(owner="surajsingh4507-del", repo="Smart-Review-Analyzer") == (
        "surajsingh4507-del",
        "Smart-Review-Analyzer",
    )
    with pytest.raises(ValueError):
        parse_github_reference(repo_url="https://gitlab.com/org/repo")


def _make_mock_github_transport(page_split: int = 20, total_commits: int = 34, fail_rate_limit: bool = False):
    """Creates a realistic GitHub REST API mock transport supporting pagination, rate limits, PRs, issues, and tree."""
    readme_text = (
        "# Smart Review Analyzer\n\n"
        "## Architecture\n"
        "Uses FastAPI for REST inference with TF-IDF and Logistic Regression sentiment models.\n"
    )
    main_py_text = (
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n"
        "@app.get('/health')\n"
        "def health():\n    return {'status': 'ok'}\n\n"
        "@app.post('/analyze')\n"
        "def analyze():\n    return {'label': 'positive'}\n"
    )
    reqs_text = "fastapi\nuvicorn\nscikit-learn\n"

    all_commits = []
    for idx in range(total_commits):
        is_sarthak = idx < 19
        login = "Sarthak79726" if is_sarthak else "surajsingh4507-del"
        name = "Sarthak Gaware" if is_sarthak else "Suraj Singh"
        email = "sarthak@example.com" if is_sarthak else "suraj@example.com"
        sha = f"{idx:08x}" + "a" * 32
        all_commits.append(
            {
                "sha": sha,
                "html_url": f"https://github.com/surajsingh4507-del/Smart-Review-Analyzer/commit/{sha}",
                "commit": {
                    "message": f"feat(nlp): update analyzer step {idx + 1}" if idx % 3 else f"fix(api): handle empty review {idx + 1}",
                    "author": {
                        "name": name,
                        "email": email,
                        "date": f"2026-10-{(idx % 28) + 1:02d}T10:00:00Z",
                    },
                },
                "author": {"login": login},
            }
        )

    def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        headers_ok = {"X-RateLimit-Remaining": "55", "X-RateLimit-Reset": "1893456000"}

        if fail_rate_limit:
            return httpx.Response(
                403,
                json={"message": "API rate limit exceeded"},
                headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1893456000"},
            )

        if "raw.githubusercontent.com" in url:
            if url.endswith("README.md"):
                return httpx.Response(200, text=readme_text)
            if url.endswith("main.py"):
                return httpx.Response(200, text=main_py_text)
            if url.endswith("requirements.txt"):
                return httpx.Response(200, text=reqs_text)
            return httpx.Response(404, text="Not Found")

        if url.endswith("/repos/surajsingh4507-del/Smart-Review-Analyzer"):
            return httpx.Response(
                200,
                json={
                    "name": "Smart-Review-Analyzer",
                    "full_name": "surajsingh4507-del/Smart-Review-Analyzer",
                    "default_branch": "main",
                    "private": False,
                    "open_issues_count": 1,
                },
                headers=headers_ok,
            )

        if "/branches" in url:
            return httpx.Response(200, json=[{"name": "main"}, {"name": "sarthak-backup"}], headers=headers_ok)

        if "/contributors" in url:
            return httpx.Response(
                200,
                json=[
                    {"login": "Sarthak79726", "contributions": 19, "type": "User"},
                    {"login": "surajsingh4507-del", "contributions": 15, "type": "User"},
                ],
                headers=headers_ok,
            )

        if "/commits?" in url:
            if "page=2" in url:
                return httpx.Response(200, json=all_commits[page_split:], headers=headers_ok)
            return httpx.Response(
                200,
                json=all_commits[:page_split],
                headers={
                    **headers_ok,
                    "Link": '<https://api.github.com/repos/surajsingh4507-del/Smart-Review-Analyzer/commits?sha=main&per_page=100&page=2>; rel="next"',
                },
            )

        if "/commits/" in url:
            sha_part = url.rsplit("/", 1)[-1]
            idx_val = int(sha_part[:8], 16)
            files = ["main.py", "nlp_engine.py"] if idx_val < 19 else ["ml_trainer.py"]
            return httpx.Response(
                200,
                json={
                    "sha": sha_part,
                    "files": [{"filename": f} for f in files],
                    "stats": {"additions": 25, "deletions": 4},
                },
                headers=headers_ok,
            )

        if "/pulls" in url:
            return httpx.Response(200, json=[], headers=headers_ok)

        if "/issues" in url:
            return httpx.Response(
                200,
                json=[
                    {
                        "number": 7,
                        "title": "Fix sentiment crash on empty CSV row",
                        "body": "Empty CSV row triggers ValueError in parser.",
                        "state": "open",
                        "labels": [{"name": "bug"}],
                        "user": {"login": "Sarthak79726"},
                        "assignee": {"login": "Sarthak79726"},
                        "html_url": "https://github.com/surajsingh4507-del/Smart-Review-Analyzer/issues/7",
                    }
                ],
                headers=headers_ok,
            )

        if "/git/trees/" in url:
            return httpx.Response(
                200,
                json={
                    "tree": [
                        {"path": "README.md", "type": "blob", "size": len(readme_text)},
                        {"path": "main.py", "type": "blob", "size": len(main_py_text)},
                        {"path": "requirements.txt", "type": "blob", "size": len(reqs_text)},
                        {"path": "nlp_engine.py", "type": "blob", "size": 1200},
                        {"path": "ml_trainer.py", "type": "blob", "size": 1200},
                        {"path": "models/sentiment_lr_model.pkl", "type": "blob", "size": 5000000},
                    ]
                },
                headers=headers_ok,
            )

        return httpx.Response(404, json={"message": "Not found"})

    return httpx.MockTransport(_handler)


def test_team_member_github_sync_contributor_discovery_handover_and_isolation():
    """
    End-to-end mocked GitHub REST workflow for a TEAM_MEMBER owner:
    1. Multi-page commit ingestion (34 commits across 2 pages), contributor deduplication,
       bug issue import, zero Smart Campus leakage.
    2. Repeat sync is strictly idempotent (zero duplicate EmployeeProfile or CommitRecord).
    3. Employee Passport & Reconstruct AI return evidence-grounded results.
    4. Invite/create incoming successor, initiate handover, generate & approve report,
       verify Incoming Workspace access, and verify unrelated project isolation.
    """
    db = SessionLocal()
    owner_user = User(
        name="Repo Owner Member",
        email=f"member_{uuid.uuid4().hex[:6]}@example.com",
        password_hash=get_password_hash("StrongPass!123"),
        role=UserRole.TEAM_MEMBER.value,
        is_active=True,
    )
    incoming_user = User(
        name="Incoming Engineer User",
        email=f"incoming_{uuid.uuid4().hex[:6]}@example.com",
        password_hash=get_password_hash("StrongPass!123"),
        role=UserRole.INCOMING_MEMBER.value,
        is_active=True,
    )
    outsider_user = User(
        name="Unrelated User",
        email=f"outsider_{uuid.uuid4().hex[:6]}@example.com",
        password_hash=get_password_hash("StrongPass!123"),
        role=UserRole.TEAM_MEMBER.value,
        is_active=True,
    )
    db.add_all([owner_user, incoming_user, outsider_user])
    db.commit()
    db.refresh(owner_user)
    db.refresh(incoming_user)
    db.refresh(outsider_user)

    owner_token = create_access_token({"sub": str(owner_user.id)})
    incoming_token = create_access_token({"sub": str(incoming_user.id)})
    outsider_token = create_access_token({"sub": str(outsider_user.id)})
    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    incoming_headers = {"Authorization": f"Bearer {incoming_token}"}
    outsider_headers = {"Authorization": f"Bearer {outsider_token}"}

    project_id = None
    mock_transport = _make_mock_github_transport(page_split=20, total_commits=34)

    class _PatchedClient(httpx.Client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = mock_transport
            super().__init__(*args, **kwargs)

    async def _run():
        nonlocal project_id
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # 1. TEAM_MEMBER creates project
            p_resp = await client.post(
                "/api/projects",
                json={"name": "Smart Review Analyzer", "description": "Real repo workflow"},
                headers=owner_headers,
            )
            assert p_resp.status_code == 201, p_resp.text
            project_id = p_resp.json()["id"]

            # 2. Connect real GitHub URL
            with patch("app.services.sources.github_service.httpx.Client", _PatchedClient):
                conn_resp = await client.post(
                    f"/api/sources/project/{project_id}/github/connect",
                    json={"repo_url": "https://github.com/surajsingh4507-del/Smart-Review-Analyzer", "branch": "main"},
                    headers=owner_headers,
                )
            assert conn_resp.status_code == 200, conn_resp.text
            conn_data = conn_resp.json()
            assert conn_data["synced_commits"] == 34
            assert conn_data["synced_pull_requests"] == 0
            assert conn_data["contributors_discovered"] == 2
            assert set(conn_data["branches"]) == {"main", "sarthak-backup"}

            # 3. Verify idempotent re-sync creates zero duplicates
            with patch("app.services.sources.github_service.httpx.Client", _PatchedClient):
                resync_resp = await client.post(
                    f"/api/sources/project/{project_id}/github/sync",
                    headers=owner_headers,
                )
            assert resync_resp.status_code == 200
            assert resync_resp.json()["new_commits_added"] == 0
            assert resync_resp.json()["contributors_discovered"] == 2

            # 4. Discovered contributors appear under Employee Passports without login privileges
            emps_resp = await client.get(f"/api/employees/project/{project_id}", headers=owner_headers)
            assert emps_resp.status_code == 200
            emps = emps_resp.json()
            assert len(emps) == 2
            assert all(e["user_id"] is None for e in emps)
            sarthak = next(e for e in emps if "sarthak" in e["name"].lower())

            # 5. Reconstruct AI on Sarthak builds real evidence without Smart Campus hallucinations
            rec_resp = await client.post(f"/api/employees/{sarthak['id']}/reconstruct", headers=owner_headers)
            assert rec_resp.status_code == 200, rec_resp.text
            passport = EmployeePassportResponse.model_validate(rec_resp.json())
            assert len(passport.commits) == 19
            assert len(passport.schema_records) == 0  # Repo has no DB schemas
            assert any(ep.endpoint_path == "/analyze" for ep in passport.api_endpoints)
            assert not any("payments.py" in (b.file_path or "") for b in passport.bugs_and_debt)

            # 6. Add incoming user as project member + successor employee profile
            add_mem = await client.post(
                f"/api/projects/{project_id}/members",
                json={"email": incoming_user.email, "role": UserRole.INCOMING_MEMBER.value},
                headers=owner_headers,
            )
            assert add_mem.status_code == 201, add_mem.text

            succ_resp = await client.post(
                f"/api/employees/project/{project_id}",
                json={
                    "project_id": project_id,
                    "user_id": incoming_user.id,
                    "name": incoming_user.name,
                    "role_title": "Incoming ML Engineer",
                    "department": "Engineering",
                },
                headers=owner_headers,
            )
            assert succ_resp.status_code == 201 or succ_resp.status_code == 200, succ_resp.text
            succ_id = succ_resp.json()["id"]

            # 7. Initiate handover, generate handover report, review & approve
            init_resp = await client.post(
                f"/api/employees/{sarthak['id']}/handover/initiate",
                json={"successor_id": succ_id, "notes": "Transferring sentiment NLP pipeline"},
                headers=owner_headers,
            )
            assert init_resp.status_code == 200, init_resp.text

            rep_resp = await client.post(
                f"/api/projects/{project_id}/handovers",
                json={"title": "Smart Review Analyzer Handover v1", "view_mode": "incoming_member_view"},
                headers=owner_headers,
            )
            assert rep_resp.status_code == 201, rep_resp.text
            report_id = rep_resp.json()["id"]

            # Incoming user cannot access unapproved handover reports yet
            pre_inc = await client.get(f"/api/projects/{project_id}/handovers", headers=incoming_headers)
            assert pre_inc.status_code == 200
            assert len(pre_inc.json()) == 0

            app_resp = await client.post(
                f"/api/handovers/{report_id}/approve",
                json={"action": "approved", "comments": "Verified against repo commits."},
                headers=owner_headers,
            )
            assert app_resp.status_code == 200, app_resp.text

            # Now incoming user sees approved handover AND reconstructed passport AND can acknowledge
            post_inc = await client.get(f"/api/projects/{project_id}/handovers", headers=incoming_headers)
            assert post_inc.status_code == 200
            assert len(post_inc.json()) == 1

            ack_resp = await client.post(
                f"/api/employees/{sarthak['id']}/handover/acknowledge",
                json={"comments": "Reviewed commits and accepted ownership."},
                headers=incoming_headers,
            )
            assert ack_resp.status_code == 200
            assert ack_resp.json()["handover_status"] == HandoverLifecycleStatus.ACKNOWLEDGED.value

            # 8. Unrelated outsider cannot access project sources, employees, or reports
            assert (await client.get(f"/api/sources/project/{project_id}", headers=outsider_headers)).status_code == 403
            assert (await client.get(f"/api/employees/project/{project_id}", headers=outsider_headers)).status_code == 403
            assert (await client.get(f"/api/employees/{sarthak['id']}/passport", headers=outsider_headers)).status_code == 403

    try:
        asyncio.run(_run())
    finally:
        db_cleanup = SessionLocal()
        try:
            if project_id:
                p = db_cleanup.query(Project).filter(Project.id == project_id).first()
                if p:
                    db_cleanup.delete(p)
            for uid in (owner_user.id, incoming_user.id, outsider_user.id):
                u = db_cleanup.query(User).filter(User.id == uid).first()
                if u:
                    db_cleanup.delete(u)
            db_cleanup.commit()
        finally:
            db_cleanup.close()


def test_github_rate_limit_marks_source_failed_not_synced():
    """
    Verifies rate-limit / HTTP failure during GitHub sync marks SourceConnection.sync_status='failed'
    and returns HTTP 429 without reporting 'synced' or mutating contributor data.
    """
    db = SessionLocal()
    user = User(
        name="Rate Limit Tester",
        email=f"rl_{uuid.uuid4().hex[:6]}@example.com",
        password_hash=get_password_hash("StrongPass!123"),
        role=UserRole.TEAM_MEMBER.value,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    proj = Project(
        name=f"RateLimit Proj {uuid.uuid4().hex[:4]}",
        description="Rate limit verification",
        owner_id=user.id,
        is_demo=False,
    )
    db.add(proj)
    db.commit()
    db.refresh(proj)
    proj_id = proj.id
    user_id = user.id
    token = create_access_token({"sub": str(user_id)})
    db.close()

    rl_transport = _make_mock_github_transport(fail_rate_limit=True)

    class _RateLimitedClient(httpx.Client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = rl_transport
            super().__init__(*args, **kwargs)

    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            with patch("app.services.sources.github_service.httpx.Client", _RateLimitedClient):
                resp = await client.post(
                    f"/api/sources/project/{proj_id}/github/connect",
                    json={"owner": "surajsingh4507-del", "repo": "Smart-Review-Analyzer"},
                    headers={"Authorization": f"Bearer {token}"},
                )
            assert resp.status_code == 429
            assert "rate limit" in resp.json()["detail"].lower()

            sources_resp = await client.get(
                f"/api/sources/project/{proj_id}",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert sources_resp.status_code == 200
            conns = sources_resp.json()
            assert len(conns) == 1
            assert conns[0]["sync_status"] in ("rate_limited", "failed")
            assert "rate limit" in conns[0]["metadata_json"]["last_error"].lower()

    try:
        asyncio.run(_run())
    finally:
        db_cleanup = SessionLocal()
        try:
            p = db_cleanup.query(Project).filter(Project.id == proj_id).first()
            if p:
                db_cleanup.delete(p)
            u = db_cleanup.query(User).filter(User.id == user_id).first()
            if u:
                db_cleanup.delete(u)
            db_cleanup.commit()
        finally:
            db_cleanup.close()
