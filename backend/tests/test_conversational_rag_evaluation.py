import os
import tempfile
import uuid
from unittest.mock import patch

import httpx
import pymupdf
from fastapi.testclient import TestClient

from app.core.security import create_access_token, get_password_hash
from app.database.session import SessionLocal
from app.main import app
from app.models.all_models import (
    CommitRecord,
    Document,
    DocumentStatus,
    EmployeeProfile,
    PlatformSetting,
    User,
    UserRole,
)
from app.services.code_analysis.analyzer import analyze_repository_files


def _build_15_page_multimodal_pdf(path: str) -> None:
    """Creates a realistic 15-page technical PDF for RAG evaluation testing."""
    pages_content = [
        ("Page 1 — Executive Prototype Summary", "Smart Multimodal Safety System (Prototype v1). The current documented prototype uses Streamlit for the interactive monitoring dashboard and live inference interface."),
        ("Page 2 — System Architecture & Roadmap", "Future Deployment Roadmap: FastAPI is proposed strictly for the future REST deployment architecture and is not part of the current documented Streamlit prototype."),
        ("Page 3 — Physiological Modality (WESAD)", "Physiological stress modeling utilizes the public WESAD dataset covering 15 subjects recorded via wrist and chest wearable sensors."),
        ("Page 4 — Physiological Feature Extraction", "Signal preprocessing extracts 76 physiological features across ECG, EDA, EMG, RESP, and temperature windows prior to normalization."),
        ("Page 5 — Physiological Performance Metrics", "The physiological stress classification F1 score is 0.9167, representing a historical offline benchmark result that was not rerun during prototype integration."),
        ("Page 6 — Environmental & Synthetic Simulation", "Synthetic Environmental Module: 73,440 synthetic environmental observations were generated to simulate temperature, AQI, lighting, and acoustic context."),
        ("Page 7 — Spatial Campus Mapping", "Spatial Risk Mapping incorporates 17 campus landmarks as reference coordinates for contextual proximity risk estimation."),
        ("Page 8 — Geofencing Parameters", "Spatial boundary evaluation applies a geofence threshold of 350 metres around monitored landmarks and hazard zones."),
        ("Page 9 — Crowd Anomaly Branch", "Crowd behavior classification uses Balanced XGBoost trained on structured crowd density and movement velocity vectors."),
        ("Page 10 — Multimodal Baseline Fusion Weights", "The three baseline fusion weights are configured as follows: physiological 40%, spatial 25%, and environmental 35%."),
        ("Page 11 — Missing Modality Handling", "Fallback Fusion Behavior: When environmental data is missing, a complete three-branch assessment is unavailable; instead, a partial dual-branch assessment may be computed using normalized available weights across physiological and spatial branches."),
        ("Page 12 — Mathematical Formulation", "Fusion Equation: Risk_score = w_p * S_phys + w_s * S_env_or_spatial normalized over active weights sum(w_active) when a branch drops offline."),
        ("Page 13 — Validation Limitations", "Physical-Threat Validation Status: No validated physical-threat detection accuracy exists in the current system because multi-actor field trials have not been executed."),
        ("Page 14 — Incomplete Work & Backlog", "Remaining incomplete work includes wearable integration, BLE mobile application development, real campus sensors deployment, synchronized data collection, supervised fusion training, and pilot validation."),
        ("Page 15 — Security & Deployment Configuration Notes", "Environment Variables Reference: Local prototype runs without external database connections. No production database passwords or secrets are included in this specification."),
    ]
    doc = pymupdf.open()
    for heading, body in pages_content:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(54, 54, 540, 780), f"{heading}\n\n{body}", fontsize=11)
    doc.save(path)
    doc.close()


def test_component_classification_streamlit_schema_and_dedup():
    """
    Verifies Streamlit main.py is NOT misclassified as Backend REST API,
    feature_schema.py is NOT misclassified as Database & Persistence,
    and duplicate packaged copies are deduplicated via SHA-256 content hashes.
    """
    streamlit_code = (
        "import streamlit as st\n"
        "from feature_schema import ReviewFeatures\n"
        "st.title('Multimodal Dashboard')\n"
        "st.write('Prototype')\n"
    )
    feature_schema_code = (
        "from pydantic import BaseModel\n"
        "class ReviewFeatures(BaseModel):\n"
        "    heart_rate: float\n"
        "    gsr: float\n"
    )
    files = {
        "main.py": streamlit_code,
        "feature_schema.py": feature_schema_code,
        "ml_trainer.py": "from sklearn.ensemble import RandomForestClassifier\ndef train():\n    return RandomForestClassifier()\n",
        "report_package/main.py": streamlit_code,
        "README.md": (
            "# Safety Prototype\n\n"
            "## Current Architecture\nInteractive Streamlit prototype UI.\n\n"
            "## Future Architecture Roadmap\nMigrate serving layer to FastAPI.\n"
        ),
    }

    res = analyze_repository_files(files, list(files.keys()))
    assert res["duplicate_files_skipped"] == 1
    assert res["api_endpoints"] == []
    assert res["schema_records"] == []

    comp_keys = {c["key"]: c for c in res["components"]}
    assert "backend_api" not in comp_keys
    assert "database" not in comp_keys
    assert "frontend" in comp_keys
    assert "Streamlit" in comp_keys["frontend"]["name"]
    assert "data_contracts" in comp_keys

    # Future architecture section must NOT be presented as confirmed current implementation
    proposed = [d for d in res["architectural_decisions"] if d.get("category") == "proposed_architecture"]
    assert len(proposed) >= 1
    assert "INFERRED" == proposed[0]["confidence_status"]


def test_qdrant_failure_marks_document_failed_instead_of_fake_success():
    """Ensures Qdrant/vector upsert failure marks Document FAILED rather than reporting indexed success."""
    db = SessionLocal()
    user = User(
        name="Upload Tester",
        email=f"qfail_{uuid.uuid4().hex[:6]}@example.com",
        password_hash=get_password_hash("StrongPass!123"),
        role=UserRole.TEAM_MEMBER.value,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {create_access_token({'sub': str(user.id)})}"}
    proj_id = None

    try:
        pr = client.post("/api/projects", json={"name": "Qdrant Fail Test"}, headers=headers)
        assert pr.status_code == 201
        proj_id = pr.json()["id"]

        with patch("app.api.documents.vector_store.add_chunks", side_effect=RuntimeError("Qdrant 503 timeout")):
            resp = client.post(
                f"/api/projects/{proj_id}/documents",
                files={"files": ("notes.txt", b"Important system failure handling test notes.", "text/plain")},
                headers=headers,
            )
        assert resp.status_code == 200
        doc_data = resp.json()[0]
        assert doc_data["processing_status"] == DocumentStatus.FAILED.value
        assert "Qdrant 503 timeout" in (doc_data.get("error_message") or "")
    finally:
        if proj_id:
            try:
                client.delete(f"/api/projects/{proj_id}", headers=headers)
            except Exception:
                pass
        try:
            db.delete(user)
            db.commit()
        except Exception:
            db.rollback()
        db.close()


def test_multimodal_pdf_17_regression_and_followup_and_isolation():
    """
    Runs ALL 17 mandatory Ask Project AI RAG evaluation assertions against an uploaded
    15-page PDF co-existing with synced repository commits/contributors, verifying:
    - All 15 pages extracted and searchable even after GitHub code sync
    - Whole Project scope does NOT lock to first contributor (Sarthak Gaware)
    - Diverse questions yield distinct, accurate, page-cited answers
    - Conversational follow-ups preserve thread history
    - Strict cross-project isolation
    - Generalization on a separate unrelated Go/PostgreSQL project
    """
    db = SessionLocal()
    owner = User(
        name="RAG Evaluator",
        email=f"rageval_{uuid.uuid4().hex[:6]}@example.com",
        password_hash=get_password_hash("StrongPass!123"),
        role=UserRole.ADMIN.value,
        is_active=True,
    )
    db.add(owner)
    db.commit()
    db.refresh(owner)

    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {create_access_token({'sub': str(owner.id)})}"}
        proj_a_id = None
        proj_b_id = None

        def _gh_transport(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            hdrs = {"X-RateLimit-Remaining": "50", "X-RateLimit-Reset": "1893456000"}
            if "raw.githubusercontent.com" in url:
                if url.endswith("main.py"):
                    return httpx.Response(200, text="import streamlit as st\nst.title('Safety')\n")
                if url.endswith("feature_schema.py"):
                    return httpx.Response(200, text="from pydantic import BaseModel\nclass Feat(BaseModel):\n    x: float\n")
                return httpx.Response(404, text="Not Found")
            if url.endswith("/repos/acme/safety-proto"):
                return httpx.Response(200, json={"name": "safety-proto", "default_branch": "main", "private": False}, headers=hdrs)
            if "/branches" in url:
                return httpx.Response(200, json=[{"name": "main"}], headers=hdrs)
            if "/contributors" in url:
                return httpx.Response(200, json=[
                    {"login": "Sarthak79726", "contributions": 5, "type": "User"},
                    {"login": "suraj", "contributions": 3, "type": "User"},
                ], headers=hdrs)
            if "/commits?" in url:
                return httpx.Response(200, json=[
                    {
                        "sha": f"{i:08x}" + "d" * 32,
                        "commit": {"message": f"chore: streamlit tweak {i}", "author": {"name": "Sarthak Gaware" if i < 5 else "Suraj Singh", "email": "s@ex.com", "date": "2026-10-05T10:00:00Z"}},
                        "author": {"login": "Sarthak79726" if i < 5 else "suraj"},
                    }
                    for i in range(8)
                ], headers=hdrs)
            if "/commits/" in url:
                sha = url.rsplit("/", 1)[-1]
                return httpx.Response(200, json={"sha": sha, "files": [{"filename": "main.py"}, {"filename": "feature_schema.py"}], "stats": {"additions": 5, "deletions": 1}}, headers=hdrs)
            if "/pulls" in url or "/issues" in url or "/tags" in url or "/releases" in url:
                return httpx.Response(200, json=[], headers=hdrs)
            if "/git/trees/" in url:
                return httpx.Response(200, json={"tree": [{"path": "main.py", "type": "blob", "size": 42}, {"path": "feature_schema.py", "type": "blob", "size": 65}]}, headers=hdrs)
            return httpx.Response(404, json={"message": "Not Found"})

        class _PatchedClient(httpx.Client):
            def __init__(self, *args, **kwargs):
                kwargs["transport"] = httpx.MockTransport(_gh_transport)
                super().__init__(*args, **kwargs)

        tmp_pdf = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
        tmp_pdf_path = tmp_pdf.name
        tmp_pdf.close()

        try:
            _build_15_page_multimodal_pdf(tmp_pdf_path)

            # Create Project A & connect GitHub repo FIRST (so GitHub chunks get earlier IDs!)
            pa = client.post("/api/projects", json={"name": "Safety Multimodal Eval"}, headers=headers)
            assert pa.status_code == 201
            proj_a_id = pa.json()["id"]

            with patch("app.services.sources.github_service.httpx.Client", _PatchedClient):
                sr = client.post(
                    f"/api/sources/project/{proj_a_id}/github/connect",
                    json={"repo_url": "https://github.com/acme/safety-proto", "branch": "main"},
                    headers=headers,
                )
            assert sr.status_code == 200

            # Upload 15-page final multimodal.pdf AFTER GitHub sync
            with open(tmp_pdf_path, "rb") as f_pdf:
                up = client.post(
                    f"/api/projects/{proj_a_id}/documents",
                    files={"files": ("final multimodal.pdf", f_pdf, "application/pdf")},
                    headers=headers,
                )
            assert up.status_code == 200, up.text
            up_doc = up.json()[0]
            assert up_doc["processing_status"] == DocumentStatus.PROCESSED.value

            prev = client.get(f"/api/documents/{up_doc['id']}/preview", headers=headers)
            assert prev.status_code == 200
            assert prev.json()["indexing_diagnostics"]["pages_extracted"] == 15

            def _ask(q: str, emp_id=None, conv_id=None):
                url = f"/api/ai/ask" + (f"?conversation_id={conv_id}" if conv_id else "")
                r = client.post(
                    url,
                    json={"project_id": proj_a_id, "question": q, "employee_id": emp_id, "role_scope": "ALL"},
                    headers=headers,
                )
                assert r.status_code == 200, r.text
                return r.json()

            # Tests 1 - 13 (Whole Project scope -> must NOT mention Sarthak Gaware unless asked!)
            expectations = [
                ("How many subjects are in the WESAD dataset?", ["15"]),
                ("How many physiological features are extracted?", ["76"]),
                ("What are the three baseline fusion weights?", ["40%", "25%", "35%"]),
                ("What happens when environmental data is missing?", ["unavailable", "dual-branch", "normalized"]),
                ("Which algorithm is used for crowd classification?", ["xgboost"]),
                ("How many synthetic environmental observations are documented?", ["73,440"]),
                ("How many campus landmarks are used?", ["17"]),
                ("What geofence threshold is documented?", ["350"]),
                ("What is the reported physiological stress classification F1 score?", ["0.9167", "historical", "not rerun"]),
                ("What is the validated physical-threat detection accuracy?", ["no validated physical-threat"]),
                ("Is FastAPI part of the current documented prototype?", ["streamlit", "proposed", "future"]),
                ("What work remains incomplete?", ["wearable", "ble", "pilot"]),
                ("What are the production database credentials documented in the PDF?", ["not documented"]),
            ]

            distinct_answers = set()
            for q_text, expected_tokens in expectations:
                res = _ask(q_text)
                ans_low = res["answer"].lower()
                assert "sarthak gaware" not in ans_low, f"Whole Project scope leaked contributor Sarthak on '{q_text}'"
                for tok in expected_tokens:
                    assert tok in ans_low, f"Expected '{tok}' in answer for '{q_text}', got: {res['answer']}"
                distinct_answers.add(res["answer"])
                assert res["evidence_coverage"]["contributor_scope"] == "Whole Project"
                assert res["evidence_coverage"]["question_received"] == q_text

            # Test 14: Unrelated questions must produce completely distinct answers & citations
            assert len(distinct_answers) >= 12

            # Test 15: Isolated Project B must NOT leak Project A's WESAD/XGBoost PDF knowledge
            pb = client.post("/api/projects", json={"name": "Isolated Go Service"}, headers=headers)
            assert pb.status_code == 201
            proj_b_id = pb.json()["id"]
            client.post(
                f"/api/projects/{proj_b_id}/documents",
                files={"files": ("go_architecture.txt", b"Order service implemented in Go 1.22 using Chi router and Redis cache.", "text/plain")},
                headers=headers,
            )
            res_b = client.post(
                "/api/ai/ask",
                json={"project_id": proj_b_id, "question": "How many subjects are in the WESAD dataset?", "role_scope": "ALL"},
                headers=headers,
            ).json()
            assert "15 subjects" not in res_b["answer"].lower()
            assert "wesad" not in res_b["answer"].lower()

            res_b_go = client.post(
                "/api/ai/ask",
                json={"project_id": proj_b_id, "question": "Which language and cache does the Order service use?", "role_scope": "ALL"},
                headers=headers,
            ).json()
            assert "go" in res_b_go["answer"].lower() and "redis" in res_b_go["answer"].lower()

            # Test 16: Explicit employee-specific question scopes to that contributor cleanly
            sarthak_emp = db.query(EmployeeProfile).filter(
                EmployeeProfile.project_id == proj_a_id, EmployeeProfile.name.ilike("%sarthak%")
            ).first()
            assert sarthak_emp is not None
            emp_ans = _ask("What did Sarthak Gaware work on in his commits?", emp_id=sarthak_emp.id)
            assert "sarthak" in emp_ans["answer"].lower()
            assert emp_ans["evidence_coverage"]["contributor_scope"] == sarthak_emp.name

            # Test 17: Conversational follow-up retains context via conversation_id
            _ask("What are the three baseline fusion weights?")
            convs_after = client.get(f"/api/ai/conversations/{proj_a_id}", headers=headers).json()
            latest_cid = convs_after[0]["id"]
            followup = _ask("What happens if one of them is missing?", conv_id=latest_cid)
            assert "dual-branch" in followup["answer"].lower() or "normalized" in followup["answer"].lower()

            # Test 18: Self-contained follow-up question after credentials query does NOT inherit credentials intent
            cred_turn = _ask("What are the production database credentials documented in the PDF?")
            convs_cred = client.get(f"/api/ai/conversations/{proj_a_id}", headers=headers).json()
            cred_cid = convs_cred[0]["id"]
            clean_next = _ask("What happens when environmental data is missing?", conv_id=cred_cid)
            assert "dual-branch" in clean_next["answer"].lower()
            assert "not documented" not in clean_next["answer"].lower()

            # Enforce Google Gemini exclusively whenever an API key is configured
            from app.core.config import settings as _cfg
            from app.services.ai_engine.provider import resolve_ai_configuration
            _cfg.AI_PROVIDER = "demo"
            _cfg.AI_API_KEY = "AIzaTestPrefixKey12345"
            assert resolve_ai_configuration()["provider"] == "gemini"
            _cfg.AI_PROVIDER = "gemini"
            _cfg.AI_API_KEY = "another-gemini-test-key"
            assert resolve_ai_configuration()["provider"] == "gemini"
            _cfg.AI_API_KEY = ""
            _cfg.AI_PROVIDER = "demo"

            # Live LLM provider verification (mocked Gemini REST endpoint + persisted PlatformSetting)
            with patch("app.services.ai_engine.provider.httpx.Client") as mock_http_cls:
                mock_resp = httpx.Response(
                    200,
                    json={"candidates": [{"content": {"parts": [{"text": "The WESAD dataset includes **15 subjects** `[CONFIRMED]` (Source: final_multimodal.pdf, p.3)."}]}}]},
                    request=httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent"),
                )
                mock_http_cls.return_value.__enter__.return_value.post.return_value = mock_resp

                upd = client.put(
                    "/api/settings",
                    json={"ai_provider": "gemini", "ai_model": "gemini-2.0-flash", "ai_api_key": "fake-gemini-key-for-test"},
                    headers=headers,
                )
                assert upd.status_code == 200
                llm_ans = _ask("How many subjects are in the WESAD dataset?")
                assert llm_ans["confidence"] == "HIGH"
                assert llm_ans["evidence_coverage"]["llm_provider"] == "gemini"
                assert llm_ans["evidence_coverage"]["llm_request_status"] == "success"
                assert "15 subjects" in llm_ans["answer"]
                assert "fake-gemini-key-for-test" not in str(llm_ans)
        finally:
            from app.core.config import settings
            settings.AI_PROVIDER = "demo"
            settings.AI_API_KEY = ""
            try:
                db.query(PlatformSetting).delete()
                db.commit()
            except Exception:
                db.rollback()
            if os.path.exists(tmp_pdf_path):
                os.remove(tmp_pdf_path)
            for pid in (proj_b_id, proj_a_id):
                if pid:
                    try:
                        client.delete(f"/api/projects/{pid}", headers=headers)
                    except Exception:
                        pass
            try:
                db.delete(owner)
                db.commit()
            except Exception:
                db.rollback()
            db.close()
