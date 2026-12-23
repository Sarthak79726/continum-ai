import os
import tempfile
import uuid
from unittest.mock import patch

import httpx
import pymupdf
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.security import create_access_token, get_password_hash
from app.database.session import SessionLocal
from app.main import app
from app.models.all_models import (
    BugClassification,
    BugDebtItem,
    Document,
    DocumentChunk,
    DocumentStatus,
    PriorityLevel,
    SourceConnection,
    User,
    UserRole,
)
from app.services.ai_engine.ask_project_ai import _normalize_endpoint_items
from app.services.ai_engine.provider import GeminiProvider
from app.services.code_analysis.analyzer import analyze_repository_files
from app.services.sources.github_service import extract_static_code_signals


def _build_smart_review_report_pdf(path: str) -> None:
    """Creates a concise PDF report reflecting Smart Review Analyzer project docs."""
    pages = [
        (
            "Page 1 — Executive Purpose",
            "Smart Review Analyzer v3.0 is an AI-powered NLP and Machine Learning platform designed to transform "
            "unstructured customer reviews into structured sentiment intelligence, multi-format document summaries, "
            "and exportable CSV/PDF reports."
        ),
        (
            "Page 3 — System Architecture",
            "The documented architecture combines a FastAPI backend API layer with an NLP sentiment engine "
            "(VADER and TextBlob), supervised Scikit-Learn models (Logistic Regression and Naive Bayes trained with TF-IDF), "
            "a multi-format document parser, SQLite review history persistence, and ReportLab PDF reporting."
        ),
        (
            "Page 5 — Single Review & Persistence Workflows",
            "Single-review analysis evaluates an individual customer review text and returns sentiment labels, "
            "compound scores, polarity, and persistence into SQLite analysis history for historical dashboard review. "
            "Future enterprise deployment roadmap also proposes optional Redis job queues and PostgreSQL scaling."
        ),
    ]
    doc = pymupdf.open()
    for heading, body in pages:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(54, 54, 540, 780), f"{heading}\n\n{body}", fontsize=11)
    doc.save(path)
    doc.close()


def test_gemini_fast_failover_on_timeout_and_ask_ai_synthesis_six_questions(monkeypatch):
    """
    Verifies:
    1. GeminiProvider discovers stable fallback model on TimeoutException without burning a second full read timeout.
    2. Grouped source assembly + verified AST line numbers + contradiction detection + adaptive prompts.
    3. All 6 Smart Review Analyzer evaluation questions produce clean, grounded answers and accurate citations.
    """
    # 1. Fast discovery failover on TimeoutException when allow_dynamic_model_discovery=True
    with patch("app.services.ai_engine.provider.httpx.Client") as mock_cls:
        inst = mock_cls.return_value.__enter__.return_value
        inst.post.side_effect = [
            httpx.ReadTimeout("primary model timed out"),
            httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "Recovered cleanly."}]}}]}),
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
        gp = GeminiProvider(api_key="AIzaTimeoutTestKey12345", model="gemini-3.8-flash")
        reply = gp.synthesize_chat(
            "sys",
            [{"role": "user", "content": "test"}],
            allow_dynamic_model_discovery=True,
        )
        assert reply == "Recovered cleanly."
        assert gp.model == "gemini-2.5-flash"
        assert inst.post.call_count == 2  # Did NOT waste another timeout retry on hung primary

    # 2. Seed Smart Review Analyzer project evidence (PDF + synced source files + AST inventory)
    db = SessionLocal()
    client = TestClient(app)
    owner = User(
        name="QA Lead",
        email=f"sra_qa_{uuid.uuid4().hex[:6]}@continuum.ai",
        password_hash=get_password_hash("StrongPass!123"),
        role=UserRole.ADMIN.value,
        is_active=True,
    )
    db.add(owner)
    db.commit()
    db.refresh(owner)
    headers = {"Authorization": f"Bearer {create_access_token({'sub': str(owner.id), 'role': owner.role})}"}

    tmp_pdf = tempfile.NamedTemporaryFile(suffix="_Smart_Review_Analyzer_Project_Report.pdf", delete=False)
    tmp_pdf_path = tmp_pdf.name
    tmp_pdf.close()

    orig_prov, orig_key, orig_model = settings.AI_PROVIDER, settings.AI_API_KEY, settings.AI_MODEL
    proj_id = None
    try:
        _build_smart_review_report_pdf(tmp_pdf_path)
        pr = client.post(
            "/api/projects",
            json={"name": "Smart Review Analyzer", "description": "NLP sentiment intelligence repo"},
            headers=headers,
        )
        assert pr.status_code in (200, 201), pr.text
        proj_id = pr.json()["id"]

        with open(tmp_pdf_path, "rb") as f:
            up = client.post(
                f"/api/projects/{proj_id}/documents",
                files={"files": ("Smart_Review_Analyzer_Project_Report_With_Team.pdf", f, "application/pdf")},
                headers=headers,
            )
        assert up.status_code in (200, 201), up.text

        # Authentic code snippets modeled on Smart-Review-Analyzer modules
        repo_files = {
            "README.md": (
                "# Smart Review Analyzer v3.0\n\n"
                "AI-powered Natural Language Processing and Machine Learning platform transforming customer reviews into sentiment intelligence.\n"
                "Integrates VADER, TextBlob, TF-IDF + Logistic Regression / Naive Bayes, FastAPI REST endpoints, SQLite persistence, and ReportLab PDF exports.\n"
            ),
            "main.py": "\n".join([
                "import sqlite3",
                "from fastapi import FastAPI",
                "app = FastAPI()",
                "",
                "def init_sqlite_db(db_path=None):",
                "    with sqlite3.connect(db_path or 'reviews.db') as conn:",
                "        conn.execute('CREATE TABLE IF NOT EXISTS review_history (id INTEGER PRIMARY KEY, review_text TEXT, sentiment TEXT)')",
                "",
                "def save_review_to_history(review_text, sentiment):",
                "    with sqlite3.connect('reviews.db') as conn:",
                "        conn.execute('INSERT INTO review_history (review_text, sentiment) VALUES (?, ?)', (review_text, sentiment))",
                "",
                "@app.post('/analyze/single')",
                "def analyze_single_review(review_text: str):",
                "    result = {'sentiment': 'Positive', 'compound': 0.82}",
                "    save_review_to_history(review_text, result['sentiment'])",
                "    return result",
            ]),
            "nlp_engine.py": "\n".join([
                "from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer",
                "from textblob import TextBlob",
                "",
                "sia = SentimentIntensityAnalyzer()",
                "",
                "def analyze_sentiment_lexicon(text: str):",
                "    vader_scores = sia.polarity_scores(text)",
                "    blob = TextBlob(text)",
                "    return {'compound': vader_scores['compound'], 'polarity': blob.sentiment.polarity}",
            ]),
            "ml_trainer.py": "\n".join([
                "from sklearn.feature_extraction.text import TfidfVectorizer",
                "from sklearn.linear_model import LogisticRegression",
                "from sklearn.naive_bayes import MultinomialNB",
                "",
                "def train_sentiment_models(texts, labels):",
                "    vec = TfidfVectorizer()",
                "    lr = LogisticRegression().fit(vec.fit_transform(texts), labels)",
                "    nb = MultinomialNB().fit(vec.transform(texts), labels)",
                "    return lr, nb, vec",
            ]),
        }

        for path, code in repo_files.items():
            d = Document(
                project_id=proj_id,
                uploaded_by=owner.id,
                filename=f"[GitHub] {path}",
                file_type=path.rsplit(".", 1)[-1].lower(),
                file_size=len(code.encode("utf-8")),
                storage_path=f"github://{path}",
                processing_status=DocumentStatus.PROCESSED.value,
            )
            db.add(d)
            db.flush()
            db.add(
                DocumentChunk(
                    project_id=proj_id,
                    document_id=d.id,
                    page_number=1,
                    chunk_index=0,
                    section_title=path,
                    extracted_text=code,
                    token_count=len(code.split()),
                )
            )

        ast_res = analyze_repository_files(repo_files, list(repo_files.keys()))
        db.add(
            SourceConnection(
                project_id=proj_id,
                source_type="github",
                connection_name="surajsingh4507-del/Smart-Review-Analyzer",
                branch="main",
                sync_status="synced",
                metadata_json={
                    "owner": "surajsingh4507-del",
                    "repo": "Smart-Review-Analyzer",
                    "code_inventory": {
                        "endpoints": ast_res["api_endpoints"],
                        "schemas": ast_res["schema_records"],
                        "db_engines": ast_res["db_engines"],
                        "decisions": ast_res["architectural_decisions"],
                        "components": ast_res["components"],
                        "functions": ast_res["functions"],
                        "classes": ast_res["classes"],
                        "ml_models": ast_res["ml_models"],
                        "todos": ast_res["todos"],
                        "incomplete_stubs": ast_res["incomplete_stubs"],
                    },
                },
            )
        )
        db.commit()

        monkeypatch.setenv("AI_PROVIDER", "gemini")
        monkeypatch.setenv("AI_API_KEY", "AIzaFakeSynthesisKey12345")
        monkeypatch.setenv("AI_MODEL", "gemini-2.5-flash")

        captured_payloads = []

        def _synth_mock_post(url, headers=None, json=None):
            captured_payloads.append(json)
            user_text = json["contents"][-1]["parts"][0]["text"]
            q_line = next((ln for ln in user_text.splitlines() if ln.startswith("Question:")), "")
            q_low = q_line.lower()
            if "purpose" in q_low:
                body = (
                    "**Smart Review Analyzer v3.0** transforms unstructured customer reviews into structured sentiment "
                    "intelligence, document summaries, and downloadable CSV/PDF reports (`README.md`).\n\n"
                    "### Sources\n- `Smart_Review_Analyzer_Project_Report_With_Team.pdf` — Page 1"
                )
            elif "single-review" in q_low:
                body = (
                    "## Single Review Analysis\n\n"
                    "The `analyze_single_review` endpoint processes an individual review, computes sentiment scores, "
                    "and persists the result to SQLite (`main.py:14`).\n\n"
                    "### How it works\n"
                    "1. Accepts review text at `POST /analyze/single` (`main.py:13`).\n"
                    "2. Scores sentiment via VADER and TextBlob (`nlp_engine.py:6`).\n"
                    "3. Saves history into `review_history` via `save_review_to_history` (`main.py:9`).\n\n"
                    "### Sources\n- `main.py` — main.py:9, 14\n- `nlp_engine.py` — nlp_engine.py:6"
                )
            elif "architecture" in q_low:
                body = (
                    "## Complete Architecture\n\n"
                    "Smart Review Analyzer pairs a FastAPI service (`main.py`) with lexicon NLP (`nlp_engine.py`), "
                    "scikit-learn training (`ml_trainer.py`), and SQLite storage (`review_history`).\n\n"
                    "### Sources\n- `main.py` — main.py:5\n- `ml_trainer.py` — ml_trainer.py:5"
                )
            elif "technique" in q_low:
                body = (
                    "Implemented sentiment techniques include **VADER** (`SentimentIntensityAnalyzer`) and **TextBlob** "
                    "for lexicon/polarity scoring (`nlp_engine.py:6`), plus **TF-IDF**, **Logistic Regression**, and "
                    "**Multinomial Naive Bayes** (`ml_trainer.py:5`).\n\n"
                    "### Sources\n- `nlp_engine.py` — nlp_engine.py:6\n- `ml_trainer.py` — ml_trainer.py:5"
                )
            elif "persist" in q_low:
                body = (
                    "**Yes.** Single-review results are persisted locally in SQLite using `init_sqlite_db` and "
                    "`save_review_to_history`, which inserts rows into the `review_history` table (`main.py:5, 9`).\n\n"
                    "### Sources\n- `main.py` — main.py:5, 9"
                )
            else:
                body = (
                    "While the PDF report mentions a future roadmap with Redis queues and PostgreSQL scaling "
                    "(`Smart_Review_Analyzer_Project_Report_With_Team.pdf`, p. 5), the current repository implementation "
                    "uses synchronous FastAPI routes backed exclusively by local SQLite (`main.py:5`).\n\n"
                    "### Sources\n- `Smart_Review_Analyzer_Project_Report_With_Team.pdf` — Page 5\n- `main.py` — main.py:5"
                )
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": body}]}}]})

        questions = [
            "What is the purpose of this project?",
            "Explain how single-review analysis works.",
            "Explain the complete architecture.",
            "Which sentiment-analysis techniques are actually implemented?",
            "Does the system persist review results? Show evidence.",
            "What are the differences between the documented features and actual implementation?",
        ]

        with patch("app.services.ai_engine.provider.httpx.Client") as mock_cls:
            mock_cls.return_value.__enter__.return_value.post.side_effect = _synth_mock_post
            for q in questions:
                r = client.post(
                    "/api/ai/ask",
                    json={"project_id": proj_id, "question": q, "role_scope": "ALL"},
                    headers=headers,
                )
                assert r.status_code == 200, f"Failed for {q}: {r.text}"
                payload = r.json()
                assert payload["evidence_coverage"]["llm_request_status"] == "success"
                assert payload["citations"], f"Expected citations for: {q}"
                assert "[E1]" not in payload["answer"]
                assert "Score:" not in payload["answer"]
                assert "Chunk ID" not in payload["answer"]

        # Verify grouped prompts never leaked raw internal retrieval metadata (`[E1]`, `Score:`, `Chunk ID`)
        for sent in captured_payloads:
            prompt_text = sent["contents"][-1]["parts"][0]["text"]
            assert "[E1]" not in prompt_text
            assert "Chunk ID:" not in prompt_text
            assert "Score:" not in prompt_text

        # Verify AST line numbers appear in single-review and persistence prompts & citations
        single_prompt = captured_payloads[1]["contents"][-1]["parts"][0]["text"]
        assert "analyze_single_review" in single_prompt
        assert ":14" in single_prompt or "line 14" in single_prompt

        persist_prompt = captured_payloads[4]["contents"][-1]["parts"][0]["text"]
        assert "save_review_to_history" in persist_prompt
        assert "SQLite" in persist_prompt or "sqlite" in persist_prompt.lower()

        # Verify clean fallback formatting (no broken docstring delimiters or literal `(Confirmed in ...)` boilerplate)
        with patch("app.services.ai_engine.provider.time.sleep"), \
             patch("app.services.ai_engine.provider.httpx.Client") as mock_cls:
            mock_cls.return_value.__enter__.return_value.post.return_value = httpx.Response(
                429,
                json={"error": {"message": "Quota exceeded"}},
            )
            fb_res = client.post(
                "/api/ai/ask",
                json={"project_id": proj_id, "question": "Does the system persist review results? Show evidence.", "role_scope": "ALL"},
                headers=headers,
            ).json()
            assert "*(Confirmed in" not in fb_res["answer"]
            assert "**Supporting Evidence:**" not in fb_res["answer"]
            assert "### Sources" in fb_res["answer"]
            assert any(c["title"] == "main.py" and "main.py:" in c["reference"] for c in fb_res["citations"])

        # 3. Verify API endpoint AST normalization & trailing-slash deduplication (never 'GET None in None:309')
        multi_alias_files = {
            "main.py": "\n".join([
                "from fastapi import FastAPI",
                "app = FastAPI()",
                "@app.get('/health')",
                "@app.get('/health/')",
                "@app.get('/api/health')",
                "@app.get('/api/health/')",
                "def health_check():",
                "    return {'ok': True}",
            ])
        }
        signals = extract_static_code_signals(multi_alias_files, ["main.py"])
        assert len(signals["endpoints"]) == 2  # /health and /api/health collapsed cleanly without trailing-slash duplicates
        norm_eps = _normalize_endpoint_items(signals["endpoints"])
        assert len(norm_eps) == 1
        assert norm_eps[0]["method"] == "GET"
        assert norm_eps[0]["paths"] == ["/health", "/api/health"]
        assert norm_eps[0]["file_path"] == "main.py"

        # Seed repetitive test coverage debt + real bug + alias AST endpoints into project to inspect long handover prompt
        from sqlalchemy.orm.attributes import flag_modified
        conn_row = db.query(SourceConnection).filter(SourceConnection.project_id == proj_id).first()
        conn_meta = dict(conn_row.metadata_json or {})
        new_inv = dict(conn_meta.get("code_inventory") or {})
        new_inv["endpoints"] = [
            {"method": "GET", "endpoint_path": "/health", "backend_module": "main.py", "handler": "health_check", "line_number": 309},
            {"method": "GET", "endpoint_path": "/health/", "backend_module": "main.py", "handler": "health_check", "line_number": 309},
            {"method": "GET", "endpoint_path": None, "backend_module": None, "line_number": 309},
            {"method": "POST", "endpoint_path": "/analyze/single", "backend_module": "main.py", "handler": "analyze_single_review", "line_number": 332},
        ]
        conn_meta["code_inventory"] = new_inv
        conn_row.metadata_json = conn_meta
        flag_modified(conn_row, "metadata_json")
        db.add_all([
            BugDebtItem(
                project_id=proj_id,
                issue_code="DEBT-10",
                title="Verify automated test coverage for main.py",
                description="Coverage check",
                classification=BugClassification.NEEDS_INVESTIGATION.value,
                severity=PriorityLevel.LOW.value,
                file_path="main.py",
                affected_module="Backend",
            ),
            BugDebtItem(
                project_id=proj_id,
                issue_code="DEBT-11",
                title="Verify automated test coverage for ml_trainer.py",
                description="Coverage check",
                classification=BugClassification.NEEDS_INVESTIGATION.value,
                severity=PriorityLevel.LOW.value,
                file_path="ml_trainer.py",
                affected_module="ML",
            ),
            BugDebtItem(
                project_id=proj_id,
                issue_code="BUG-1",
                title="Batch CSV upload fails on UTF-16 BOM encoding",
                description="Confirmed parser failure on UTF-16 files.",
                classification=BugClassification.CONFIRMED_UNRESOLVED.value,
                severity=PriorityLevel.HIGH.value,
                affected_module="Document Ingestion",
                file_path="main.py",
                line_number=531,
                evidence_snippet="UnicodeDecodeError observed on UTF-16 CSV upload",
            ),
        ])
        db.commit()

        long_handover_q = (
            "Provide a complete technical handover for Smart Review Analyzer: explain the overall architecture, "
            "all verified API endpoints, how SQLite persistence works, which NLP and ML techniques are implemented, "
            "confirmed bugs vs technical debt, and Day-1 successor onboarding priorities."
        )
        long_prompts = []

        def _long_mock_post(url, headers=None, json=None):
            long_prompts.append(json)
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": (
                                            "## Smart Review Analyzer Handover\n\n"
                                            "### Architecture\n"
                                            "```mermaid\nflowchart TD\n  API[\"FastAPI main.py\"] --> NLP[\"nlp_engine.py\"]\n```\n\n"
                                            "### Verified API Endpoints\n- `GET /health` (`main.py:309`)\n- `POST /analyze/single` (`main.py:332`)\n\n"
                                            "### Confirmed Bugs vs Investigation Tasks\n"
                                            "- **Confirmed:** Batch CSV UTF-16 BOM failure (`main.py:531`).\n"
                                            "- **Coverage check (not a bug):** Direct test mapping for `main.py` and `ml_trainer.py`.\n\n"
                                            "### Sources\n- `main.py` — main.py:309, 332, 531"
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                },
            )

        with patch("app.services.ai_engine.provider.httpx.Client") as mock_cls:
            mock_cls.return_value.__enter__.return_value.post.side_effect = _long_mock_post
            long_res = client.post(
                "/api/ai/ask",
                json={"project_id": proj_id, "question": long_handover_q, "role_scope": "ALL"},
                headers=headers,
            ).json()

        assert long_res["evidence_coverage"]["llm_request_status"] == "success"
        assert len(long_res["evidence_coverage"]["subtopics_evaluated"]) >= 3
        long_prompt_blob = long_prompts[0]["contents"][-1]["parts"][0]["text"]
        assert "GET None in None" not in long_prompt_blob
        assert "/health" in long_prompt_blob and "main.py:309" in long_prompt_blob
        assert "[CONFIRMED UNRESOLVED BUGS]" in long_prompt_blob
        assert "[UNVERIFIED TEST COVERAGE (NOT CONFIRMED APPLICATION BUGS)]" in long_prompt_blob
    finally:
        settings.AI_PROVIDER, settings.AI_API_KEY, settings.AI_MODEL = orig_prov, orig_key, orig_model
        try:
            db.rollback()
        except Exception:
            pass
        if os.path.exists(tmp_pdf_path):
            os.remove(tmp_pdf_path)
        db.close()
        if proj_id:
            try:
                client.delete(f"/api/projects/{proj_id}", headers=headers)
            except Exception:
                pass
        db2 = SessionLocal()
        try:
            u = db2.query(User).filter(User.id == owner.id).first()
            if u:
                db2.delete(u)
                db2.commit()
        except Exception:
            db2.rollback()
        finally:
            db2.close()
