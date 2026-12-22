import os
import tempfile
import uuid
from unittest.mock import patch

import httpx
import pymupdf
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.security import create_access_token, encrypt_secret, get_password_hash
from app.database.session import SessionLocal
from app.main import app
from app.models.all_models import (
    Document,
    DocumentChunk,
    DocumentStatus,
    PlatformSetting,
    User,
    UserRole,
)
from app.services.ai_engine.provider import (
    GeminiProvider,
    get_ai_engine,
    resolve_ai_configuration,
)


def _create_final_report_with_wesad_page_25(path: str) -> None:
    """Create a multi-page final_report.pdf where page 25 has the exact WESAD subject details."""
    doc = pymupdf.open()
    for p in range(1, 27):
        page = doc.new_page()
        if p == 25:
            body = (
                "4.2 WESAD Dataset Composition & Subject Usability\n\n"
                "The Multimodal Stress & Affect Detection module evaluates recordings from the WESAD dataset. "
                "WESAD contains recordings from 17 subjects in total, of whom 15 are usable "
                "(subjects S2-S11 and S13-S17); S1 and S12 were discarded due to sensor malfunction."
            )
        elif p == 10:
            body = "Baseline System Fusion Weights: Physiological 40%, Spatial 25%, Environmental 35%."
        else:
            body = f"Final Report Section {p}: General campus monitoring architecture and experimental workflow notes."
        page.insert_textbox(pymupdf.Rect(54, 54, 540, 780), body, fontsize=11)
    doc.save(path)
    doc.close()


def _make_admin_and_project(client: TestClient, db):
    owner = User(
        name="Gemini Acceptance Admin",
        email=f"gemadmin_{uuid.uuid4().hex[:6]}@continuum.ai",
        password_hash=get_password_hash("GemTestPass123!"),
        role=UserRole.ADMIN.value,
        is_active=True,
    )
    db.add(owner)
    db.commit()
    db.refresh(owner)
    token = create_access_token({"sub": str(owner.id), "role": owner.role})
    headers = {"Authorization": f"Bearer {token}"}
    resp = client.post(
        "/api/projects",
        json={"name": f"WESAD Eval {uuid.uuid4().hex[:5]}", "description": "Gemini RAG evaluation"},
        headers=headers,
    )
    assert resp.status_code in (200, 201), resp.text
    return owner, headers, resp.json()["id"]


def test_env_precedence_and_gemini_exclusivity(monkeypatch):
    """Environment vars strictly override stale DB demo settings, and non-Gemini providers are rejected."""
    db = SessionLocal()
    client = TestClient(app)
    owner = User(
        name="Env Precedence Admin",
        email=f"envadm_{uuid.uuid4().hex[:6]}@continuum.ai",
        password_hash=get_password_hash("EnvPass123!"),
        role=UserRole.ADMIN.value,
        is_active=True,
    )
    db.add(owner)
    db.commit()
    db.refresh(owner)
    headers = {"Authorization": f"Bearer {create_access_token({'sub': str(owner.id), 'role': owner.role})}"}

    orig_prov, orig_key, orig_model = settings.AI_PROVIDER, settings.AI_API_KEY, settings.AI_MODEL
    try:
        # Stale DB says demo + local-minilm-v2
        db.query(PlatformSetting).delete()
        db.add(PlatformSetting(setting_key="ai_provider", setting_value="demo", is_secret=False))
        db.add(PlatformSetting(setting_key="ai_model", setting_value="local-minilm-v2", is_secret=False))
        db.add(PlatformSetting(setting_key="ai_api_key", setting_value=encrypt_secret("db-stale-key-999"), is_secret=True))
        db.commit()

        monkeypatch.setenv("AI_PROVIDER", "demo")
        monkeypatch.setenv("AI_API_KEY", "AIzaEnvWinningKey123456")
        monkeypatch.setenv("AI_MODEL", "gemini-2.5-flash")

        cfg = resolve_ai_configuration(db)
        assert cfg["provider"] == "gemini"
        assert cfg["api_key"] == "AIzaEnvWinningKey123456"
        assert cfg["model"] == "gemini-2.5-flash"
        assert cfg["config_source"] == "environment"

        # Non-Gemini provider updates must be rejected cleanly (Google Gemini exclusively)
        bad_upd = client.put(
            "/api/settings",
            json={"ai_provider": "groq", "ai_model": "llama-3.3-70b-versatile"},
            headers=headers,
        )
        assert bad_upd.status_code == 400
        assert "gemini" in bad_upd.json()["detail"].lower()
    finally:
        settings.AI_PROVIDER, settings.AI_API_KEY, settings.AI_MODEL = orig_prov, orig_key, orig_model
        db.query(PlatformSetting).delete()
        db.delete(owner)
        db.commit()
        db.close()


def test_gemini_error_classifications_retries_and_diagnostics(monkeypatch):
    """Verify live probe + exact error classifications, bounded retries, and key redaction."""
    db = SessionLocal()
    client = TestClient(app)
    owner = User(
        name="Diag Admin",
        email=f"diagadm_{uuid.uuid4().hex[:6]}@continuum.ai",
        password_hash=get_password_hash("DiagPass123!"),
        role=UserRole.ADMIN.value,
        is_active=True,
    )
    db.add(owner)
    db.commit()
    db.refresh(owner)
    headers = {"Authorization": f"Bearer {create_access_token({'sub': str(owner.id), 'role': owner.role})}"}

    orig_prov, orig_key, orig_model = settings.AI_PROVIDER, settings.AI_API_KEY, settings.AI_MODEL
    try:
        monkeypatch.delenv("AI_API_KEY", raising=False)
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.delenv("AI_MODEL", raising=False)
        monkeypatch.delenv("GEMINI_MODEL", raising=False)
        db.query(PlatformSetting).delete()
        db.commit()

        # 1. Missing configuration -> provider_not_configured
        settings.AI_PROVIDER = "demo"
        settings.AI_API_KEY = ""
        diag_missing = client.get("/api/settings/diagnostics?verify=true", headers=headers).json()
        assert diag_missing["ok"] is False
        assert diag_missing["error_code"] == "provider_not_configured"
        assert diag_missing["api_key_configured"] is False

        secret_key = "AIzaSecretLeakCheckKey12345"
        monkeypatch.setenv("AI_API_KEY", secret_key)
        monkeypatch.setenv("AI_MODEL", "gemini-2.5-flash")

        # 2. Invalid credentials (HTTP 401/403 or API_KEY_INVALID) -> invalid_api_key, NEVER misreported as unconfigured
        with patch("app.services.ai_engine.provider.httpx.Client") as mock_cls:
            mock_cls.return_value.__enter__.return_value.post.return_value = httpx.Response(
                400,
                json={"error": {"status": "INVALID_ARGUMENT", "message": f"API key not valid for key={secret_key}"}},
                request=httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"),
            )
            res_bad = client.post("/api/settings/test-gemini", headers=headers).json()
            assert res_bad["ok"] is False
            assert res_bad["error_code"] == "invalid_api_key"
            assert res_bad["api_key_configured"] is True
            assert secret_key not in str(res_bad)

        # 3. Unavailable model (HTTP 404) -> model_unavailable
        with patch("app.services.ai_engine.provider.httpx.Client") as mock_cls:
            mock_cls.return_value.__enter__.return_value.post.return_value = httpx.Response(
                404,
                json={"error": {"message": "models/gemini-nonexistent is not found for API version v1beta"}},
                request=httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/models/gemini-nonexistent:generateContent"),
            )
            res_404 = client.post("/api/settings/test-gemini", headers=headers).json()
            assert res_404["ok"] is False
            assert res_404["error_code"] == "model_unavailable"

        # 4. Transient 503 then recovery on retry with exponential backoff
        with patch("app.services.ai_engine.provider.time.sleep") as mock_sleep, \
             patch("app.services.ai_engine.provider.httpx.Client") as mock_cls:
            mock_cls.return_value.__enter__.return_value.post.side_effect = [
                httpx.Response(503, json={"error": {"message": "Service temporarily overloaded"}}),
                httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "OK"}]}}]}),
            ]
            res_retry = client.post("/api/settings/test-gemini", headers=headers).json()
            assert res_retry["ok"] is True
            assert res_retry["connection_status"] == "connected"
            assert mock_sleep.call_count == 1

        # 5. Persistent timeout -> request_timeout
        with patch("app.services.ai_engine.provider.time.sleep"), \
             patch("app.services.ai_engine.provider.httpx.Client") as mock_cls:
            mock_cls.return_value.__enter__.return_value.post.side_effect = httpx.ReadTimeout("timed out")
            gp = GeminiProvider(api_key=secret_key, model="gemini-2.5-flash")
            assert gp.synthesize_chat("sys", [{"role": "user", "content": "hi"}]) is None
            assert gp.last_error_code == "request_timeout"
            assert gp.last_call_status == "error"
            assert gp.last_attempts == 3

        # 6. Empty API response -> empty_api_response
        with patch("app.services.ai_engine.provider.httpx.Client") as mock_cls:
            mock_cls.return_value.__enter__.return_value.post.return_value = httpx.Response(
                200,
                json={"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]},
            )
            gp = GeminiProvider(api_key=secret_key, model="gemini-2.5-flash")
            assert gp.synthesize_chat("sys", [{"role": "user", "content": "hi"}]) is None
            assert gp.last_error_code == "empty_api_response"

        # 7. Response parsing failure -> response_parsing_failure
        with patch("app.services.ai_engine.provider.httpx.Client") as mock_cls:
            mock_cls.return_value.__enter__.return_value.post.return_value = httpx.Response(
                200,
                content=b"<<<not-valid-json>>>",
            )
            gp = GeminiProvider(api_key=secret_key, model="gemini-2.5-flash")
            assert gp.synthesize_chat("sys", [{"role": "user", "content": "hi"}]) is None
            assert gp.last_error_code == "response_parsing_failure"
    finally:
        settings.AI_PROVIDER, settings.AI_API_KEY, settings.AI_MODEL = orig_prov, orig_key, orig_model
        db.query(PlatformSetting).delete()
        db.delete(owner)
        db.commit()
        db.close()


def test_wesad_acceptance_gemini_rag_dedup_and_fallback(monkeypatch):
    """
    Acceptance test:
    'How many subjects are in the WESAD dataset, and how many are usable?'
    -> Synthesized by Gemini citing final_report.pdf p. 25 (17 subjects, 15 usable S2-S11, S13-S17),
    deduplicating chunks, excluding unrelated noise, and distinguishing Gemini failure fallback cleanly.
    """
    client = TestClient(app)
    db = SessionLocal()
    owner, headers, pid = None, {}, None
    tmp_pdf = tempfile.NamedTemporaryFile(suffix="_final_report.pdf", delete=False)
    tmp_pdf_path = tmp_pdf.name
    tmp_pdf.close()

    orig_prov, orig_key, orig_model = settings.AI_PROVIDER, settings.AI_API_KEY, settings.AI_MODEL
    try:
        owner, headers, pid = _make_admin_and_project(client, db)
        _create_final_report_with_wesad_page_25(tmp_pdf_path)

        with open(tmp_pdf_path, "rb") as f:
            up = client.post(
                f"/api/projects/{pid}/documents",
                files={"files": ("final_report.pdf", f, "application/pdf")},
                headers=headers,
            )
        assert up.status_code in (200, 201), up.text

        # Inject a deliberate duplicate chunk on page 25 AND an unrelated code doc chunk to verify deduplication & pruning
        main_doc = db.query(Document).filter(Document.project_id == pid, Document.filename == "final_report.pdf").first()
        assert main_doc is not None
        assert main_doc.processing_status == DocumentStatus.PROCESSED.value
        dup_chunk = DocumentChunk(
            project_id=pid,
            document_id=main_doc.id,
            page_number=25,
            chunk_index=999,
            section_title="Duplicate Chunk",
            extracted_text=(
                "4.2 WESAD Dataset Composition & Subject Usability\n\n"
                "The Multimodal Stress & Affect Detection module evaluates recordings from the WESAD dataset. "
                "WESAD contains recordings from 17 subjects in total, of whom 15 are usable "
                "(subjects S2-S11 and S13-S17); S1 and S12 were discarded due to sensor malfunction."
            ),
        )
        noise_doc = Document(
            project_id=pid,
            uploaded_by=owner.id,
            filename="[GitHub] utils/unrelated_helper.py",
            file_type="code",
            storage_path="github://repo/utils/unrelated_helper.py",
            processing_status=DocumentStatus.PROCESSED.value,
        )
        db.add(dup_chunk)
        db.add(noise_doc)
        db.commit()
        db.refresh(noise_doc)
        db.add(
            DocumentChunk(
                project_id=pid,
                document_id=noise_doc.id,
                page_number=1,
                chunk_index=0,
                section_title="Unrelated Utility",
                extracted_text="def compute_unrelated_margin(price, tax): return price + tax",
            )
        )
        db.commit()

        wesad_q = "How many subjects are in the WESAD dataset, and how many are usable?"
        monkeypatch.setenv("AI_PROVIDER", "gemini")
        monkeypatch.setenv("AI_API_KEY", "AIzaFakeLiveTestKey99999")
        monkeypatch.setenv("AI_MODEL", "gemini-2.5-flash")

        # Part A: Gemini live synthesis succeeds
        captured_prompts = []

        def _mock_post(url, headers=None, json=None):
            captured_prompts.append(json)
            assert ":generateContent" in url
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": (
                                            "WESAD contains recordings from **17 subjects**, of whom **15 are usable** "
                                            "(S2–S11 and S13–S17) `[CONFIRMED]` (Source: final_report.pdf, p. 25).\n\n"
                                            "Two subjects (S1 and S12) were excluded due to sensor malfunction."
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                },
            )

        with patch("app.services.ai_engine.provider.httpx.Client") as mock_cls:
            mock_cls.return_value.__enter__.return_value.post.side_effect = _mock_post
            res = client.post(
                "/api/ai/ask",
                json={"project_id": pid, "question": wesad_q, "role_scope": "ALL"},
                headers=headers,
            )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["evidence_coverage"]["llm_provider"] == "gemini"
        assert data["evidence_coverage"]["llm_model"] == "gemini-2.5-flash"
        assert data["evidence_coverage"]["llm_request_status"] == "success"
        assert data["evidence_coverage"]["llm_error_code"] is None
        assert "17 subjects" in data["answer"]
        assert "15" in data["answer"] and "s2" in data["answer"].lower() and "s17" in data["answer"].lower()
        assert data["citations"]
        assert all(c["title"] == "final_report.pdf" for c in data["citations"])
        assert any(c["reference"] == "Page 25" for c in data["citations"])
        # Ensure duplicate chunk was deduplicated and unrelated utility was excluded
        assert len(data["citations"]) == len({(c["title"], c["reference"], c["quote_snippet"][:40]) for c in data["citations"]})
        prompt_blob = str(captured_prompts[0])
        assert "unrelated_helper.py" not in prompt_blob
        assert "[CODE COMPONENTS" not in prompt_blob

        # Part B: Quota exceeded triggers extractive fallback WITH exact error reason, NEVER saying unconfigured
        with patch("app.services.ai_engine.provider.time.sleep"), \
             patch("app.services.ai_engine.provider.httpx.Client") as mock_cls:
            mock_cls.return_value.__enter__.return_value.post.return_value = httpx.Response(
                429,
                json={"error": {"message": "Resource has been exhausted (e.g. check quota)."}},
            )
            res_fb = client.post(
                "/api/ai/ask",
                json={"project_id": pid, "question": wesad_q, "role_scope": "ALL"},
                headers=headers,
            )
        assert res_fb.status_code == 200
        fb = res_fb.json()
        assert fb["evidence_coverage"]["llm_provider"] == "gemini"
        assert fb["evidence_coverage"]["llm_error_code"] == "quota_exceeded"
        assert "not configured" not in (fb["missing_evidence_notice"] or "").lower()
        assert "quota_exceeded" in (fb["missing_evidence_notice"] or "").lower()
        assert "17 subjects" in fb["answer"]
        assert fb["citations"] and fb["citations"][0]["title"] == "final_report.pdf"
        assert any(c["reference"] == "Page 25" for c in fb["citations"])

        # Part C: 404 model_unavailable or 503 provider_temporarily_unavailable triggers live v1beta/models discovery cleanly
        with patch("app.services.ai_engine.provider.time.sleep"), \
             patch("app.services.ai_engine.provider.httpx.Client") as mock_cls:
            inst = mock_cls.return_value.__enter__.return_value
            inst.post.side_effect = [
                httpx.Response(404, json={"error": {"message": "models/gemini-2.5-flash is not found"}}),
                httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "WESAD has **17 subjects** (15 usable: S2–S11 and S13–S17) (Source: final_report.pdf, p. 25)."}]}}]}),
            ]
            inst.get.return_value = httpx.Response(
                200,
                json={"models": [{"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]}]},
            )
            res_disc = client.post(
                "/api/ai/ask",
                json={"project_id": pid, "question": wesad_q, "role_scope": "ALL"},
                headers=headers,
            )
        assert res_disc.status_code == 200
        disc = res_disc.json()
        assert disc["evidence_coverage"]["llm_request_status"] == "success"
        assert disc["evidence_coverage"]["llm_model"] == "gemini-3.8-flash"
        assert "17 subjects" in disc["answer"]

        # Part D: Configured model returning HTTP 503 discovers and succeeds on stable gemini-2.5-flash
        monkeypatch.setenv("AI_MODEL", "gemini-3.8-flash")
        with patch("app.services.ai_engine.provider.time.sleep"), \
             patch("app.services.ai_engine.provider.httpx.Client") as mock_cls:
            inst = mock_cls.return_value.__enter__.return_value
            inst.post.side_effect = [
                httpx.Response(503, json={"error": {"message": "Service temporarily unavailable"}}),
                httpx.Response(503, json={"error": {"message": "Service temporarily unavailable"}}),
                httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "WESAD includes **17 subjects**, with **15 usable** (Source: final_report.pdf, p. 25)."}]}}]}),
            ]
            inst.get.return_value = httpx.Response(
                200,
                json={
                    "models": [
                        {"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]},
                        {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
                    ]
                },
            )
            res_503_rec = client.post(
                "/api/ai/ask",
                json={"project_id": pid, "question": wesad_q, "role_scope": "ALL"},
                headers=headers,
            )
        assert res_503_rec.status_code == 200
        rec_503 = res_503_rec.json()
        assert rec_503["evidence_coverage"]["llm_request_status"] == "success"
        assert rec_503["evidence_coverage"]["llm_model"] == "gemini-2.5-flash"
        assert "17 subjects" in rec_503["answer"]
    finally:
        settings.AI_PROVIDER, settings.AI_API_KEY, settings.AI_MODEL = orig_prov, orig_key, orig_model
        if os.path.exists(tmp_pdf_path):
            os.remove(tmp_pdf_path)
        if pid:
            try:
                client.delete(f"/api/projects/{pid}", headers=headers)
            except Exception:
                pass
        if owner:
            try:
                db.delete(owner)
                db.commit()
            except Exception:
                db.rollback()
        db.close()
