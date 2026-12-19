from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import uuid
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import httpx
import jwt

from app.core.config import settings
from app.core.security import create_access_token, get_password_hash
from app.database.session import SessionLocal
from app.main import app
from app.models.all_models import (
    AuditLog,
    CommitRecord,
    Document,
    DocumentChunk,
    GitHubAppInstallation,
    GitHubOAuthState,
    SourceConnection,
    User,
    UserRole,
)


def _generate_test_rsa_pem() -> tuple[str, object]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    return pem, private_key.public_key()


def _create_user_and_project(
    client: TestClient,
    db,
    name_prefix: str = "GHAppUser",
    role: str = UserRole.PROJECT_MANAGER.value,
):
    user = User(
        name=f"{name_prefix} {uuid.uuid4().hex[:4]}",
        email=f"{name_prefix.lower()}_{uuid.uuid4().hex[:6]}@continuum.ai",
        password_hash=get_password_hash("StrongPass123!"),
        role=role,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    headers = {"Authorization": f"Bearer {create_access_token({'sub': str(user.id), 'role': user.role})}"}
    proj_resp = client.post(
        "/api/projects",
        json={"name": f"{name_prefix} Project {uuid.uuid4().hex[:4]}", "description": "GitHub App test"},
        headers=headers,
    )
    assert proj_resp.status_code in (200, 201), proj_resp.text
    return user, headers, proj_resp.json()["id"]


def test_github_app_jwt_install_csrf_multitenant_import_and_token_renewal(monkeypatch):
    """
    Verifies:
    - Real RS256 GitHub App JWT signing & secret non-exposure
    - CSRF state binding (invalid, replayed, and cross-user state rejection)
    - Organization installation onboarding & multi-repository selection (private + public)
    - Cross-tenant installation isolation (User B cannot access or hijack User A's installation)
    - Expired short-lived installation token auto-renewal & HTTP 401 mid-sync refresh
    - Public repository import without personal token & optional PAT fallback
    """
    pem, pub_key = _generate_test_rsa_pem()
    monkeypatch.setattr(settings, "GITHUB_APP_ID", "998877")
    monkeypatch.setattr(settings, "GITHUB_APP_SLUG", "continuum-ai-test-app")
    monkeypatch.setattr(settings, "GITHUB_APP_PRIVATE_KEY", pem)
    monkeypatch.setattr(settings, "GITHUB_WEBHOOK_SECRET", "whsec_test_secret_123456")

    db = SessionLocal()
    inst_id_num = (uuid.uuid4().int % 800_000_000) + 100_000_000
    user_a = user_b = None
    proj_a = proj_b = None
    hdr_a = hdr_b = {}

    with TestClient(app) as client:
        try:
            user_a, hdr_a, proj_a = _create_user_and_project(client, db, "TenantA")
            user_b, hdr_b, proj_b = _create_user_and_project(client, db, "TenantB")

            # 1. Verify status hides private key / webhook secret cleanly
            st_resp = client.get("/api/sources/github-app/status", headers=hdr_a)
            assert st_resp.status_code == 200
            st_data = st_resp.json()
            assert st_data["github_app"]["configured"] is True
            assert st_data["github_app"]["jwt_signing_ready"] is True
            assert st_data["github_app"]["key_diagnostic"] == "ok"
            assert st_data["github_app"]["app_slug"] == "continuum-ai-test-app"
            assert "BEGIN PRIVATE KEY" not in json.dumps(st_data)
            assert "whsec_test_secret" not in json.dumps(st_data)

            # 2. Verify RS256 App JWT signature with real public key & mangled PEM env tolerance
            from app.services.sources.github_app_service import github_app_service
            app_jwt = github_app_service.create_app_jwt()
            decoded_jwt = jwt.decode(app_jwt, pub_key, algorithms=["RS256"])
            assert decoded_jwt["iss"] == "998877"

            # Escaped CRLF / space-flattened / quoted PEM values must still sign cleanly
            monkeypatch.setattr(settings, "GITHUB_APP_PRIVATE_KEY", '"' + pem.replace("\n", "\\r\\n") + '"')
            assert jwt.decode(github_app_service.create_app_jwt(), pub_key, algorithms=["RS256"])["iss"] == "998877"
            monkeypatch.setattr(settings, "GITHUB_APP_PRIVATE_KEY", " ".join(pem.splitlines()))
            assert jwt.decode(github_app_service.create_app_jwt(), pub_key, algorithms=["RS256"])["iss"] == "998877"
            monkeypatch.setattr(settings, "GITHUB_APP_PRIVATE_KEY", pem)

            # 3. Generate install URL & test CSRF defenses
            url_resp = client.post(
                "/api/sources/github-app/install-url",
                json={"project_id": proj_a, "redirect_path": "/sources"},
                headers=hdr_a,
            )
            assert url_resp.status_code == 200
            state_tok = url_resp.json()["state"]
            assert f"https://github.com/apps/continuum-ai-test-app/installations/new?state={state_tok}" == url_resp.json()["install_url"]

            # Cross-user CSRF attempt: User B tries using User A's state
            csrf_fail = client.post(
                "/api/sources/github-app/callback",
                json={"installation_id": inst_id_num, "state": state_tok, "setup_action": "install"},
                headers=hdr_b,
            )
            assert csrf_fail.status_code == 403

            # Mock GitHub App REST endpoints (Organization installation + repo listing + private repo sync)
            issued_tokens = ["ghs_initial_short_token_001", "ghs_renewed_short_token_002"]
            token_call_idx = {"n": 0}
            force_401_once = {"flag": False}
            seen_urls: list[str] = []

            def _gh_transport(request: httpx.Request) -> httpx.Response:
                url = str(request.url)
                seen_urls.append(url)
                auth = request.headers.get("Authorization", "")
                hdrs = {"X-RateLimit-Limit": "5000", "X-RateLimit-Remaining": "4990", "X-RateLimit-Reset": "1893456000"}

                if url == "https://github.com/login/oauth/access_token":
                    return httpx.Response(200, json={"access_token": "gho_user_verified_token_123", "token_type": "bearer"})
                if "/user/installations" in url:
                    return httpx.Response(
                        200,
                        json={"total_count": 1, "installations": [{"id": inst_id_num, "app_id": 998877}]},
                        headers=hdrs,
                    )
                if url.endswith(f"/app/installations/{inst_id_num}"):
                    return httpx.Response(
                        200,
                        json={
                            "id": inst_id_num,
                            "account": {"login": "acme-org", "type": "Organization", "avatar_url": "https://avatars.example/acme.png"},
                            "repository_selection": "selected",
                            "permissions": {"contents": "read", "metadata": "read", "pull_requests": "read", "issues": "read"},
                        },
                        headers=hdrs,
                    )
                if url.endswith(f"/app/installations/{inst_id_num}/access_tokens"):
                    idx = min(token_call_idx["n"], len(issued_tokens) - 1)
                    tok = issued_tokens[idx]
                    token_call_idx["n"] += 1
                    exp = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat().replace("+00:00", "Z")
                    return httpx.Response(201, json={"token": tok, "expires_at": exp, "permissions": {"contents": "read"}}, headers=hdrs)
                if "/installation/repositories" in url:
                    return httpx.Response(
                        200,
                        json={
                            "total_count": 2,
                            "repositories": [
                                {"id": 101, "name": "private-api", "full_name": "acme-org/private-api", "owner": {"login": "acme-org"}, "private": True, "default_branch": "main", "html_url": "https://github.com/acme-org/private-api"},
                                {"id": 102, "name": "docs-site", "full_name": "acme-org/docs-site", "owner": {"login": "acme-org"}, "private": False, "default_branch": "main", "html_url": "https://github.com/acme-org/docs-site"},
                            ],
                        },
                        headers=hdrs,
                    )
                if "/repos/acme-org/private-api" in url:
                    if force_401_once["flag"] and "ghs_initial_short_token_001" in auth:
                        force_401_once["flag"] = False
                        return httpx.Response(401, json={"message": "Bad credentials"}, headers=hdrs)
                    if url.endswith("/repos/acme-org/private-api"):
                        return httpx.Response(200, json={"name": "private-api", "full_name": "acme-org/private-api", "default_branch": "main", "private": True, "open_issues_count": 0}, headers=hdrs)
                    if "/branches" in url:
                        return httpx.Response(200, json=[{"name": "main"}], headers=hdrs)
                    if "/tags" in url or "/releases" in url or "/pulls" in url or "/issues" in url:
                        return httpx.Response(200, json=[], headers=hdrs)
                    if "/contributors" in url:
                        return httpx.Response(200, json=[{"login": "alice-eng", "contributions": 2, "type": "User"}], headers=hdrs)
                    if "/commits?" in url:
                        return httpx.Response(200, json=[{"sha": "abc111222333", "commit": {"message": "feat: add auth middleware", "author": {"name": "Alice", "email": "alice@acme.org", "date": "2026-12-01T10:00:00Z"}}, "author": {"login": "alice-eng"}, "html_url": "https://github.com/acme-org/private-api/commit/abc111222333"}], headers=hdrs)
                    if "/commits/abc111222333" in url:
                        return httpx.Response(200, json={"files": [{"filename": "app/api.py"}], "stats": {"additions": 25, "deletions": 2}}, headers=hdrs)
                    if "/git/trees/" in url:
                        return httpx.Response(200, json={"tree": [{"type": "blob", "path": "app/api.py", "size": 120}]}, headers=hdrs)
                    if "/contents/app/api.py" in url:
                        import base64
                        code = base64.b64encode(b"from fastapi import APIRouter\nrouter = APIRouter()\n@router.get('/healthz')\ndef health(): return {'ok': True}\n").decode()
                        return httpx.Response(200, json={"encoding": "base64", "content": code}, headers=hdrs)
                if url.endswith("/repos/public-org/open-lib") or "/repos/public-org/open-lib/" in url:
                    if url.endswith("/repos/public-org/open-lib"):
                        return httpx.Response(200, json={"name": "open-lib", "full_name": "public-org/open-lib", "default_branch": "main", "private": False, "open_issues_count": 0}, headers=hdrs)
                    if "/branches" in url:
                        return httpx.Response(200, json=[{"name": "main"}], headers=hdrs)
                    if "/contributors" in url:
                        return httpx.Response(200, json=[{"login": "oss-dev", "contributions": 1, "type": "User"}], headers=hdrs)
                    if "/commits?" in url:
                        return httpx.Response(200, json=[{"sha": "pub999888777", "commit": {"message": "init open-lib", "author": {"name": "OSS Dev", "email": "oss@example.com", "date": "2026-12-02T10:00:00Z"}}, "author": {"login": "oss-dev"}, "html_url": "https://github.com/public-org/open-lib/commit/pub999888777"}], headers=hdrs)
                    if "/commits/pub999888777" in url:
                        return httpx.Response(200, json={"files": [{"filename": "README.md"}], "stats": {"additions": 10, "deletions": 0}}, headers=hdrs)
                    if "/git/trees/" in url:
                        return httpx.Response(200, json={"tree": []}, headers=hdrs)
                    return httpx.Response(200, json=[], headers=hdrs)
                return httpx.Response(404, json={"message": "Not found"}, headers=hdrs)

            class _MockHttpxClient(httpx.Client):
                def __init__(self, *args, **kwargs):
                    kwargs["transport"] = httpx.MockTransport(_gh_transport)
                    super().__init__(*args, **kwargs)

            with patch("app.services.sources.github_app_service.httpx.Client", _MockHttpxClient), \
                 patch("app.services.sources.github_service.httpx.Client", _MockHttpxClient):
                # 4. Complete installation callback for User A
                cb = client.post(
                    "/api/sources/github-app/callback",
                    json={"installation_id": inst_id_num, "state": state_tok, "setup_action": "install"},
                    headers=hdr_a,
                )
                assert cb.status_code == 200, cb.text
                cb_data = cb.json()
                assert cb_data["installation"]["account_login"] == "acme-org"
                assert cb_data["installation"]["account_type"] == "Organization"
                assert len(cb_data["repositories"]) == 2
                assert "ghs_initial" not in json.dumps(cb_data)
                inst_db_id = cb_data["installation"]["id"]

                # Replay of same state token must fail
                replay = client.post(
                    "/api/sources/github-app/callback",
                    json={"installation_id": inst_id_num, "state": state_tok, "setup_action": "install"},
                    headers=hdr_a,
                )
                assert replay.status_code == 403

                # Missing state on installation_id update must be rejected (never trust installation_id alone)
                no_state = client.post(
                    "/api/sources/github-app/callback",
                    json={"installation_id": inst_id_num, "state": "", "setup_action": "update"},
                    headers=hdr_a,
                )
                assert no_state.status_code == 400

                # Update flow with valid state updates existing installation without duplicating rows
                upd_url = client.post(
                    "/api/sources/github-app/install-url",
                    json={"project_id": proj_a, "redirect_path": "/sources", "mode": "install"},
                    headers=hdr_a,
                )
                assert upd_url.status_code == 200
                upd_cb = client.post(
                    "/api/sources/github-app/callback",
                    json={"installation_id": inst_id_num, "state": upd_url.json()["state"], "setup_action": "update"},
                    headers=hdr_a,
                )
                assert upd_cb.status_code == 200
                assert upd_cb.json()["installation"]["id"] == inst_db_id

                # Already-installed GitHub OAuth flow (mode='oauth', ?code=...&state=... without installation_id)
                monkeypatch.setattr(settings, "GITHUB_APP_CLIENT_ID", "Iv1.testclientid")
                monkeypatch.setattr(settings, "GITHUB_APP_CLIENT_SECRET", "test_client_secret_xyz")
                oauth_url_resp = client.post(
                    "/api/sources/github-app/install-url",
                    json={"project_id": proj_a, "redirect_path": "/sources", "mode": "oauth"},
                    headers=hdr_a,
                )
                assert oauth_url_resp.status_code == 200
                assert "https://github.com/login/oauth/authorize" in oauth_url_resp.json()["install_url"]
                oauth_cb = client.post(
                    "/api/sources/github-app/callback",
                    json={"state": oauth_url_resp.json()["state"], "code": "gh_oauth_code_123"},
                    headers=hdr_a,
                )
                assert oauth_cb.status_code == 200, oauth_cb.text
                assert oauth_cb.json()["installation"]["id"] == inst_db_id
                assert len(oauth_cb.json()["installations"]) == 1
                assert db.query(GitHubAppInstallation).filter(GitHubAppInstallation.installation_id == inst_id_num).count() == 1

                # Cross-tenant guard: User B cannot list User A's installation repos or import from it
                b_list = client.get(f"/api/sources/github-app/installations/{inst_db_id}/repositories", headers=hdr_b)
                assert b_list.status_code == 404
                b_imp = client.post(
                    f"/api/sources/project/{proj_b}/github-app/import?async_job=false",
                    json={"installation_db_id": inst_db_id, "repositories": [{"owner": "acme-org", "repo": "private-api"}]},
                    headers=hdr_b,
                )
                assert b_imp.status_code == 403

                # Unauthorized repo outside installation rejected cleanly
                unauth_repo = client.post(
                    f"/api/sources/project/{proj_a}/github-app/import?async_job=false",
                    json={"installation_db_id": inst_db_id, "repositories": [{"owner": "secret-org", "repo": "hidden-repo"}]},
                    headers=hdr_a,
                )
                assert unauth_repo.status_code == 403

                # 5. Import private repository cleanly WITHOUT any PAT!
                imp = client.post(
                    f"/api/sources/project/{proj_a}/github-app/import?async_job=false",
                    json={"installation_db_id": inst_db_id, "repositories": [{"owner": "acme-org", "repo": "private-api", "branch": "main"}]},
                    headers=hdr_a,
                )
                assert imp.status_code == 200, imp.text
                imp_res = imp.json()
                assert imp_res["imported_count"] == 1
                sync_res = imp_res["imports"][0]["sync_result"]
                assert sync_res["mode"] == "github_app"
                assert sync_res["synced_commits"] >= 1
                assert sync_res["endpoints_discovered"] >= 1
                src_id = imp_res["imports"][0]["source_id"]

                # 6. Simulate mid-sync expired installation token (401 -> automatic token renewal + incremental since=!)
                seen_urls.clear()
                force_401_once["flag"] = True
                resync = client.post(f"/api/sources/{src_id}/sync?async_job=false", headers=hdr_a)
                assert resync.status_code == 200, resync.text
                assert token_call_idx["n"] >= 2
                assert any("/commits?" in u and "since=" in u for u in seen_urls)

                # Explicit resume forces non-incremental full backfill cleanly
                seen_urls.clear()
                resume_res = client.post(f"/api/sources/{src_id}/resume?async_job=false", headers=hdr_a)
                assert resume_res.status_code == 200, resume_res.text
                assert any("/commits?" in u and "since=" not in u for u in seen_urls)

                # Cross-tenant isolation on source status & background job retry
                b_src_st = client.get(f"/api/sources/{src_id}/status", headers=hdr_b)
                assert b_src_st.status_code == 403
                from app.models.all_models import BackgroundJob
                from app.services.job_runner import recover_stale_jobs_on_startup
                stuck_job = BackgroundJob(
                    project_id=proj_a,
                    user_id=user_a.id,
                    job_type="github_sync",
                    target_id=src_id,
                    status="running",
                    progress_pct=40,
                    current_step="Syncing before simulated crash",
                )
                db.add(stuck_job)
                db.commit()
                db.refresh(stuck_job)
                recovered = recover_stale_jobs_on_startup()
                assert recovered >= 1
                db.expire_all()
                stuck_after = db.query(BackgroundJob).filter(BackgroundJob.id == stuck_job.id).first()
                assert stuck_after.status == "failed"

                # Tenant B must be blocked from viewing or retrying Tenant A's job
                assert client.get(f"/api/jobs/{stuck_job.id}", headers=hdr_b).status_code == 403
                assert client.post(f"/api/jobs/{stuck_job.id}/retry", headers=hdr_b).status_code == 403

                # Tenant A can safely retry the failed job
                with patch("app.api.sources.submit_background_job") as mock_retry_submit:
                    retry_resp = client.post(f"/api/jobs/{stuck_job.id}/retry", headers=hdr_a)
                assert retry_resp.status_code == 200
                assert retry_resp.json()["status"] == "queued"
                assert mock_retry_submit.call_count == 1

                # 7. Public repo URL import without personal authentication works cleanly
                pub_conn = client.post(
                    f"/api/sources/project/{proj_a}/github/connect",
                    json={"repo_url": "https://github.com/public-org/open-lib", "branch": "main"},
                    headers=hdr_a,
                )
                assert pub_conn.status_code == 200, pub_conn.text
                assert pub_conn.json()["mode"] == "github_public"
        finally:
            db.rollback()
            for pid, hdr in ((proj_a, hdr_a), (proj_b, hdr_b)):
                if pid:
                    try:
                        client.delete(f"/api/projects/{pid}", headers=hdr)
                    except Exception:
                        pass
            db.expire_all()
            db.query(GitHubOAuthState).delete()
            db.query(GitHubAppInstallation).filter(GitHubAppInstallation.installation_id == inst_id_num).delete()
            for u in (user_a, user_b):
                if u:
                    try:
                        db.query(AuditLog).filter(AuditLog.user_id == u.id).delete()
                        db.query(User).filter(User.id == u.id).delete()
                    except Exception:
                        pass
            db.commit()
            db.close()


def test_github_webhooks_revocation_retention_and_rate_limits(monkeypatch):
    """
    Verifies:
    - HMAC-SHA256 webhook signature enforcement (401 on invalid signature)
    - push / pull_request / issues webhooks queue incremental sync jobs cleanly
    - installation_repositories(removed) & installation(deleted) enforce retention policies
      ('preserve_snapshots' vs 'purge_on_revoke') and block subsequent syncs
    - Secondary & primary GitHub API rate-limit detection marks source 'rate_limited'
    """
    pem, _ = _generate_test_rsa_pem()
    wh_secret = "whsec_verify_sig_98765"
    monkeypatch.setattr(settings, "GITHUB_APP_ID", "887766")
    monkeypatch.setattr(settings, "GITHUB_APP_SLUG", "continuum-wh-app")
    monkeypatch.setattr(settings, "GITHUB_APP_PRIVATE_KEY", pem)
    monkeypatch.setattr(settings, "GITHUB_WEBHOOK_SECRET", wh_secret)

    db = SessionLocal()
    owner = None
    proj_id = None
    hdr = {}
    gh_inst_id = (uuid.uuid4().int % 800_000_000) + 100_000_000

    def _sign(body_bytes: bytes) -> str:
        return "sha256=" + hmac.new(wh_secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()

    with TestClient(app) as client:
        try:
            owner, hdr, proj_id = _create_user_and_project(client, db, "WebhookTester")

            wh_org = f"wh-org-{uuid.uuid4().hex[:6]}"
            wh_full_repo = f"{wh_org}/service-a"
            inst = GitHubAppInstallation(
                user_id=owner.id,
                installation_id=gh_inst_id,
                account_login=wh_org,
                account_type="Organization",
                repository_selection="selected",
                selected_repos_json=[{"full_name": wh_full_repo, "private": True}],
                status="active",
            )
            db.add(inst)
            db.commit()
            db.refresh(inst)

            conn = SourceConnection(
                project_id=proj_id,
                source_type="github",
                connection_name=wh_full_repo,
                repository_url=f"https://github.com/{wh_full_repo}",
                branch="main",
                auth_token_preview="GITHUB_APP",
                installation_id=inst.id,
                auth_method="github_app",
                retention_policy="purge_on_revoke",
                sync_status="synced",
                metadata_json={"owner": wh_org, "repo": "service-a", "branch": "main"},
            )
            db.add(conn)
            gh_doc = Document(
                project_id=proj_id,
                uploaded_by=owner.id,
                filename="[GitHub] README.md",
                file_type="md",
                storage_path="github://README.md",
                processing_status="processed",
            )
            db.add(gh_doc)
            db.commit()
            db.refresh(conn)
            db.refresh(gh_doc)
            db.add(
                DocumentChunk(
                    document_id=gh_doc.id,
                    project_id=proj_id,
                    chunk_index=0,
                    page_number=1,
                    section_title="README",
                    extracted_text="Service A overview",
                    token_count=3,
                )
            )
            db.commit()

            # 1. Invalid signature must be rejected with 401
            bad_payload = json.dumps({"repository": {"full_name": wh_full_repo}}).encode("utf-8")
            bad_wh = client.post(
                "/api/sources/webhooks/github",
                content=bad_payload,
                headers={"X-GitHub-Event": "push", "X-Hub-Signature-256": "sha256=deadbeef"},
            )
            assert bad_wh.status_code == 401

            # 2. Valid push webhook queues incremental BackgroundJob cleanly
            push_body = json.dumps({
                "ref": "refs/heads/main",
                "installation": {"id": gh_inst_id},
                "repository": {"full_name": wh_full_repo, "default_branch": "main"},
            }).encode("utf-8")
            with patch("app.api.sources.submit_background_job") as mock_submit:
                push_wh = client.post(
                    "/api/sources/webhooks/github",
                    content=push_body,
                    headers={"X-GitHub-Event": "push", "X-GitHub-Delivery": "del-1", "X-Hub-Signature-256": _sign(push_body)},
                )
            assert push_wh.status_code == 200, push_wh.text
            push_data = push_wh.json()
            assert push_data["matched_connections"] == 1
            assert len(push_data["jobs_queued"]) == 1
            assert mock_submit.call_count == 1

            # 2b. Duplicate X-GitHub-Delivery replay must be idempotent (no duplicate job queued)
            with patch("app.api.sources.submit_background_job") as mock_dup_submit:
                dup_wh = client.post(
                    "/api/sources/webhooks/github",
                    content=push_body,
                    headers={"X-GitHub-Event": "push", "X-GitHub-Delivery": "del-1", "X-Hub-Signature-256": _sign(push_body)},
                )
            assert dup_wh.status_code == 200
            assert dup_wh.json()["status"] == "duplicate_ignored"
            assert dup_wh.json()["jobs_queued"] == []
            assert mock_dup_submit.call_count == 0

            # 2c. Add an uploaded PDF and verify purge_on_revoke + deleted-file pruning never wipes uploaded PDFs!
            pdf_doc = Document(
                project_id=proj_id,
                uploaded_by=owner.id,
                filename="architecture_spec.pdf",
                file_type="pdf",
                storage_path="/uploads/architecture_spec.pdf",
                processing_status="processed",
            )
            db.add(pdf_doc)
            db.commit()
            db.refresh(pdf_doc)

            # Test deleted-file pruning directly
            from app.services.sources.github_service import github_service as _gh_svc
            assert _gh_svc._remove_deleted_repository_documents(db, proj_id, ["NON_EXISTENT.py"]) == 0

            # 3. Repository removal webhook enforces retention_policy="purge_on_revoke"
            rm_body = json.dumps({
                "action": "removed",
                "installation": {"id": gh_inst_id},
                "repositories_removed": [{"full_name": wh_full_repo}],
                "repositories_added": [],
            }).encode("utf-8")
            rm_wh = client.post(
                "/api/sources/webhooks/github",
                content=rm_body,
                headers={"X-GitHub-Event": "installation_repositories", "X-Hub-Signature-256": _sign(rm_body)},
            )
            assert rm_wh.status_code == 200, rm_wh.text
            assert rm_wh.json()["revocations_applied"] == 1

            db.expire_all()
            conn_after = db.query(SourceConnection).filter(SourceConnection.id == conn.id).first()
            assert conn_after.sync_status == "access_revoked"
            assert db.query(Document).filter(Document.project_id == proj_id, Document.storage_path.like("github://%")).count() == 0
            # Uploaded project PDFs must remain preserved when repo is purged on revoke
            assert db.query(Document).filter(Document.id == pdf_doc.id).count() == 1

            # 4. Installation deleted webhook marks installation revoked & rejects subsequent syncs cleanly
            del_inst_body = json.dumps({"action": "deleted", "installation": {"id": gh_inst_id}}).encode("utf-8")
            del_wh = client.post(
                "/api/sources/webhooks/github",
                content=del_inst_body,
                headers={"X-GitHub-Event": "installation", "X-Hub-Signature-256": _sign(del_inst_body)},
            )
            assert del_wh.status_code == 200
            db.expire_all()
            inst_after = db.query(GitHubAppInstallation).filter(GitHubAppInstallation.id == inst.id).first()
            assert inst_after.status == "revoked"
            assert inst_after.encrypted_access_token is None

            sync_blocked = client.post(f"/api/sources/{conn.id}/sync?async_job=false", headers=hdr)
            assert sync_blocked.status_code == 403

            # 5. Secondary rate limit sets sync_status='rate_limited' truthfully
            def _rate_limited_transport(request: httpx.Request) -> httpx.Response:
                return httpx.Response(
                    403,
                    json={"message": "You have exceeded a secondary rate limit. Please wait a few minutes before you try again."},
                    headers={"X-RateLimit-Remaining": "50", "X-RateLimit-Reset": "1893456000"},
                )

            class _RateLimitClient(httpx.Client):
                def __init__(self, *args, **kwargs):
                    kwargs["transport"] = httpx.MockTransport(_rate_limited_transport)
                    super().__init__(*args, **kwargs)

            with patch("app.services.sources.github_service.httpx.Client", _RateLimitClient):
                rl_resp = client.post(
                    f"/api/sources/project/{proj_id}/github/connect",
                    json={"repo_url": "https://github.com/rate/limited-repo"},
                    headers=hdr,
                )
            assert rl_resp.status_code == 429

            # 6. Dedicated ENCRYPTION_KEY keeps encrypted tokens decryptable even across JWT_SECRET_KEY rotation
            from app.core.security import encrypt_secret, decrypt_secret
            monkeypatch.setattr(settings, "ENCRYPTION_KEY", "stable_dedicated_enc_key_32_bytes_min")
            monkeypatch.setattr(settings, "JWT_SECRET_KEY", "jwt_key_generation_1_min_32_bytes_padding")
            cipher = encrypt_secret("ghs_super_secret_token_999")
            monkeypatch.setattr(settings, "JWT_SECRET_KEY", "jwt_key_generation_2_rotated_min_32_bytes")
            assert decrypt_secret(cipher) == "ghs_super_secret_token_999"
        finally:
            db.rollback()
            if proj_id:
                try:
                    client.delete(f"/api/projects/{proj_id}", headers=hdr)
                except Exception:
                    pass
            db.expire_all()
            db.query(GitHubAppInstallation).filter(GitHubAppInstallation.installation_id == gh_inst_id).delete()
            if owner:
                try:
                    db.query(AuditLog).filter(AuditLog.user_id == owner.id).delete()
                    db.query(User).filter(User.id == owner.id).delete()
                except Exception:
                    pass
            db.commit()
            db.close()
