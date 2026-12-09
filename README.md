# Continuum AI
### Intelligent Knowledge Handover & Project Continuity Platform

> *"Every project should remember what its people know."*

---

## Table of Contents
1. [Executive Overview & Vision](#1-executive-overview--vision)
2. [The 5 Epistemic Stages](#2-the-5-epistemic-stages)
3. [Technology Stack](#3-technology-stack)
4. [System Architecture & Data Flow](#4-system-architecture--data-flow)
5. [Complete Application Pages & Features](#5-complete-application-pages--features)
6. [Production Readiness Audit & Technical Remediations](#6-production-readiness-audit--technical-remediations)
7. [Frontend Performance & Bundle Optimization](#7-frontend-performance--bundle-optimization)
8. [Complete REST API Reference](#8-complete-rest-api-reference)
9. [Installation & Quickstart Guide](#9-installation--quickstart-guide)
10. [Demonstration Dataset & 10-Minute Walkthrough](#10-demonstration-dataset--10-minute-walkthrough)
11. [Environment Variables & Configuration](#11-environment-variables--configuration)
12. [Repository Directory Structure](#12-repository-directory-structure)
13. [Technical Debt & Enterprise Scalability Roadmap](#13-technical-debt--enterprise-scalability-roadmap)
14. [License](#14-license)

---

## 1. Executive Overview & Vision

### The Problem
When lead engineers, architects, or core team members transition away from a project or organization, critical institutional knowledge is lost. Vital technical context is routinely fragmented across unstructured meeting notes, architecture diagrams, chat logs, pull requests, ticketing backlogs, and tacit developer memory. Successor engineers face steep ramp-up curves and frequently spend weeks attempting to reconstruct:
- **Actual vs. Planned Progress:** What technical components are truly finished versus what was merely designed.
- **Architectural Decision Context:** Why specific frameworks, schemas, or design patterns were chosen.
- **Hidden Dependencies & Prerequisites:** Undocumented third-party credentials, internal API keys, and library prerequisites.
- **Active Technical Debt & Deadlocks:** Blockers, security vulnerabilities, and pending external deliverables.

### The Solution: Continuum AI
**Continuum AI** is an enterprise-grade AI knowledge extraction, verification, and continuation platform. It continuously connects authorized project artifacts, reconstructs current system state using semantic embeddings and RAG, grounds every technical claim in direct source text citations inside an **Evidence Passport**, enforces human oversight through a **Review Centre**, and synthesizes an actionable **Continuity Blueprint** alongside an executive **ReportLab PDF Handover Dossier**.

---

## 2. The 5 Epistemic Stages

Continuum AI models knowledge handover across five rigorous epistemic stages:

```
┌─────────────┐     ┌────────────────┐     ┌──────────────┐     ┌─────────────┐     ┌──────────────┐
│  1. CONNECT │ ──> │ 2. RECONSTRUCT │ ──> │  3. VERIFY   │ ──> │  4. REVIEW  │ ──> │ 5. HANDOVER  │
└─────────────┘     └────────────────┘     └──────────────┘     └─────────────┘     └──────────────┘
  Multi-format        Semantic Chunking      Strict Grounding     Governance Queue    14-Section PDF
  Doc Ingestion       & Entity Topology      & Evidence Passport  & Immutable Audit   & Action Plan
```

1. **CONNECT — Collect & Ingest Authorized Project Artifacts:**  
   Ingests multi-format documents (PDF, DOCX, CSV, TXT) with OCR fallback for scanned pages, sliding-window chunking, and strict tenant isolation.
2. **RECONSTRUCT — Deep Neural Semantic Understanding:**  
   Calculates 384-dimensional dense semantic vectors using HuggingFace `all-MiniLM-L6-v2` and persists them in project-isolated ChromaDB collections.
3. **VERIFY — Zero-Hallucination Epistemic Grounding:**  
   Links every extracted technical claim, task, decision, and risk directly to a verified source excerpt with page number citations. Unsupported claims are downgraded to `UNVERIFIED`.
4. **REVIEW — Human Governance & Sign-off Workflows:**  
   Provides dual perspectives: **Incoming Member View** (practical continuity roadmap) and **Project Manager View** (audit telemetry). Enforces explicit sign-offs before dossiers reach `APPROVED` status.
5. **HANDOVER — Actionable Continuation Dossier:**  
   Generates a prioritized 30-60-90 day continuation plan and downloads a high-fidelity ReportLab PDF handover dossier.

---

## 3. Technology Stack

| Layer | Technology | Version | Purpose |
|---|---|---|---|
| **Frontend Framework** | React + TypeScript | 19.3 / ~7.0 | Modern declarative UI, strict type safety, zero runtime drift |
| **Build Tool & Bundler** | Vite + Rolldown | 8.3 / 1.2 | Sub-second HMR, Rust-based Rolldown code-splitting engine |
| **Styling** | Tailwind CSS v4 | 4.3.5 | Modern high-performance styling engine, zero CSS bloat |
| **State & Caching** | TanStack Query v5 | 5.x | Project-scoped SWR caching, request deduplication, hover prefetching, abort cancellation |
| **Routing & Navigation** | React Router | 7.18 | Instant client routing preserving shell & bidirectional URL state |
| **Visualizations** | Recharts | 3.10 | Telemetry donut charts and risk severity distribution charts |
| **Backend API** | Python / FastAPI | 3.11+ | Asynchronous REST endpoints, dependency injection, OpenAPI docs |
| **Relational Database** | PostgreSQL (Neon) / SQLite + SQLAlchemy | 2.0+ | Relational persistence across 30 ORM models (`PRAGMA foreign_keys=ON` locally) |
| **Database Migrations** | Alembic | 1.13+ | Additive version-controlled schema migrations (`alembic upgrade head`) |
| **Vector Database** | Qdrant Cloud / ChromaDB | Cloud REST / Local | Project-isolated 384-dim dense vector storage |
| **Semantic Embeddings** | SentenceTransformers / Low-Memory Hash | 384-dim | `all-MiniLM-L6-v2` locally, or deterministic hashing under `LOW_MEMORY_MODE=true` |
| **AI Providers** | Gemini, OpenAI, Groq, Anthropic, Ollama, Deterministic Local | Multi | Structured extraction & synthesis with strict schema validation |
| **Static Code Analysis** | Python `ast` + JS/TS/SQL Analyzers | Built-in | Safe static extraction of FastAPI/Flask/Express routes, ORM models, env keys, and test coverage |
| **Document Processing** | PyMuPDF, python-docx, pandas | Latest | Parsing PDF, DOCX, CSV, TXT, and Markdown documents |
| **Dossier Generation** | ReportLab & Markdown Export | 4.1.0+ | Server-side PDF and Markdown handover dossier generation |
| **Authentication & RBAC** | PyJWT + Bcrypt | PyJWT / Bcrypt | Project-scoped RBAC (`ADMIN`, `PROJECT_MANAGER`, `TEAM_MEMBER`, `INCOMING_MEMBER`), revocable sessions |

---

## 4. System Architecture & Data Flow

```mermaid
flowchart TD
    A["GitHub Repositories & Institutional Documents (PDF, DOCX, CSV, TXT, MD)"] --> B["Ingestion & Safe Static Code Analysis (GitHub API + Python AST / JS / SQL Parsers)"]
    B --> C["Relational Database (Neon PostgreSQL / SQLite - 30 ORM Entities)"]
    B --> D["Vector Store (Qdrant Cloud / ChromaDB - 384-dim Embeddings)"]
    C --> E["Directional Reconstruct AI & Employee Knowledge Passport Engine"]
    D --> E
    E --> F["Evidence Passport, Conflicts Radar & Interactive Knowledge Graph"]
    E --> G["Employee Handover Lifecycle (Departing -> Review/Approve -> Successor Acknowledge -> Complete)"]
    G --> H["Incoming Workspace, Continuity Blueprint & Employee-Scoped Ask AI"]
    F --> I["Handover Report Dossier (PDF / Markdown) & Review Centre"]
```

---

## 5. Complete Application Pages & Features

Continuum AI includes 17 application pages (`/login`, `/`, `/projects`, `/projects/:id`, `/documents`, `/sources`, `/employees`, `/incoming-workspace`, `/ask-ai`, `/conflicts`, `/graph`, `/evidence`, `/tasks`, `/handovers`, `/reviews`, `/team`, `/settings`):

1. **Authentication (`/login`)**:
   - Secure login and registration with bcrypt password hashing and JWT bearer tokens.
   - Pre-configured **1-Click Demo Login** (`demo@continuum.ai` / `password123`) for rapid evaluation.
2. **Executive Mission Control Dashboard (`/`)**:
   - 6 High-Density KPI Cards: Total Projects, Indexed Documents, Completed Milestones, Pending Tasks, Critical Risks, Handover Dossiers.
   - Recharts visual telemetry: Donut chart for task completion status and bar chart for risk severity distribution.
   - Live system activity timeline and recent document tracking.
3. **Project Management Studio (`/projects`)**:
   - Project lifecycle CRUD, real-time search, and status filtering (`active`, `completed`, `archived`).
   - Project cards displaying document counts, completed task ratios, and risk counters.
4. **Project Details Studio (`/projects/:id`)**:
   - 8 Dedicated Sub-Views: Overview, Documents, Tasks, Decisions, Dependencies, Risks, Knowledge Graph, Handover Reports.
   - Prominent **ANALYSE PROJECT** button executing full RAG pipeline and neural knowledge reconstruction.
5. **Document Ingestion Hub (`/documents`)**:
   - Drag-and-drop multi-file upload for PDF, DOCX, TXT, and CSV with OCR support for scanned documents.
   - Real-time ingestion status tracking (`uploaded`, `processing`, `processed`, `failed`).
   - Native document streaming download (`GET /api/documents/:id/download`) and text chunk inspection drawer.
6. **Knowledge Graph 2.0 (`/graph` & Project Tab)**:
   - Interactive `@xyflow/react` + `@dagrejs/dagre` hierarchical architecture visualization (`Project → Component → Module → API / Database / Technical Assets`) with collapsible component groups and dynamically detected architecture categories.
   - Supports 8 focused views (`Project Overview`, `Architecture`, `Contributor Ownership`, `API Dependency`, `Database Schema`, `Risk & Technical Debt`, `Handover Impact`, `Timeline`), upstream/downstream dependency tracing, light/dark modes, PNG/SVG/JSON export, strict evidence classification (`VERIFIED`, `AI-INFERRED`, `NEEDS INVESTIGATION`, `UNKNOWN`), and a contextual Node Inspector Drawer.
7. **Evidence Passport (`/evidence`)**:
   - **Epistemic Grounding Guard:** Every AI-extracted claim displays its source document, page number, and direct quote citation.
   - Grounding validation rules: claims lacking source verification are flagged as `UNVERIFIED` / `Insufficient Context`.
   - Human audit modal allowing authorized reviewers to verify, flag, or challenge claims.
8. **Continuity Blueprint (`/tasks`)**:
   - Prioritized continuation plan for the incoming developer.
   - Clear distinction between extracted historical facts and AI continuation recommendations.
   - Inline task status and priority controls.
9. **Handover Report Generator (`/handovers`)**:
   - Comprehensive 14-section structured dossier generator.
   - Dual perspective toggle: **Incoming Member View** (practical continuation focus) and **Project Manager View** (governance focus).
   - One-click export to a styled, professional ReportLab PDF.
10. **Governance Review Centre (`/reviews`)**:
    - Queue of pending, approved, and rejected handover reports.
    - Explicit sign-off workflows: reports cannot transition to `APPROVED` without recorded reviewer remarks and timestamps.
11. **Team & Access Governance (`/team`)**:
    - Backend-enforced Role-Based Access Control (`ADMIN`, `PROJECT_MANAGER`, `TEAM_MEMBER`, `INCOMING_MEMBER`).
    - Project membership assignment and role management with project isolation.
12. **Settings & Telemetry (`/settings`)**:
    - Dynamic runtime switching between Gemini, OpenAI, and local demonstration AI providers.
    - API key and model persistence via `PUT /api/settings` and real-time backend ping telemetry.

---

## 6. Production Readiness Audit & Technical Remediations

A comprehensive production readiness audit was performed across all 23 functional modules, yielding 100% verification across all critical workflows:

### Key Deficiencies & Remediations:
1. **Semantic Embeddings Upgrade:**
   - *Issue:* The vector pipeline previously used a character 3-gram MD5/SHA256 numerical hash projection that yielded arbitrary cosine similarities for synonymous terms.
   - *Fix:* Replaced with HuggingFace `SentenceTransformer('all-MiniLM-L6-v2')`. Semantic similarity between *"Payment gateway stripe integration"* and *"Customer billing API"* scores **$+0.4297$**, while unrelated terms score **$-0.1064$**.
2. **Database Integrity & Foreign Key Enforcements:**
   - *Issue:* SQLite disables foreign key checks by default, causing orphaned audit logs and `IntegrityError` failures during project deletion.
   - *Fix:* Added `PRAGMA foreign_keys=ON` connection pool hook in SQLAlchemy, added cascading deletes to `Project.audit_logs`, and initialized version-controlled **Alembic migrations** (initial version `7d4760ba951b`).
3. **Strict Epistemic Grounding:**
   - *Issue:* Claims could previously be tagged as verified without matching chunks in the vector store.
   - *Fix:* `EvidenceVerifier` now verifies that the cited text snippet exists within the project's actual chunk records. If absent, the claim is downgraded to `UNVERIFIED` with reason `"Evidence snippet not grounded in ingested documents"`.
4. **Document Delivery Pipeline:**
   - *Issue:* Documents could be ingested but not retrieved.
   - *Fix:* Added `GET /api/documents/{id}/download` endpoint returning a FastAPI `FileResponse` and added download action buttons in both `DocumentsPage.tsx` and `ProjectDetailPage.tsx`.
5. **Knowledge Graph Modernization:**
   - *Issue:* Graph previously defaulted to static demo nodes ("Rahul", "Sarah") when database records were sparse.
   - *Fix:* Dynamic synthesis generating nodes and directional edges exclusively from live database records.

---

## 7. Frontend Performance & Bundle Optimization

The frontend build has been optimized using **React 19 dynamic imports** and **Vite 8 Rolldown manual chunk splitting**:

```
Baseline Monolithic Build:
└── dist/assets/index.js (854.87 kB | gzip: 242.52 kB)  [Vite Warning: Chunks >500 kB]

Optimized Rolldown Production Build:
├── dist/assets/index.js               (74.78 kB  | gzip: 26.50 kB)   [-91.3%]
├── dist/assets/react-vendor.js        (252.34 kB | gzip: 80.21 kB)   [React 19, ReactDOM, React Router]
├── dist/assets/icons-vendor.js        (24.31 kB  | gzip: 8.68 kB)    [Consolidated Lucide Icons]
├── dist/assets/recharts-vendor.js     (375.72 kB | gzip: 106.97 kB)  [Loaded ONLY on Dashboard]
├── dist/assets/DashboardPage.js       (12.56 kB  | gzip: 2.88 kB)    [-96.8%]
└── dist/assets/[PageChunks].js        (7.38 kB – 14.75 kB each)      [Loaded on demand]
```

### Key Performance & Reliability Enhancements:
- **TanStack Query Caching & Instant Navigation:** Sidebar navigation preserves mounted `<Layout />`, `<Sidebar />`, and `<Navbar />` while prefetching page chunks on hover and serving warm cached project data instantaneously (`staleTime: 30s–60s`, request deduplication, and `queryClient.clear()` isolation on auth switch/logout).
- **Durable Async Background Jobs (`/api/jobs`):** Heavy operations (GitHub sync, AST extraction, project analysis, and AI passport reconstruction) execute asynchronously with persistent DB progress tracking, cancellation, and automatic stale-job recovery on restart.
- **Note on Render / Cloud Free-Tier Cold Starts:** First request after idle spin-down on hosted free tiers may take ~30–50s to wake the container before normal millisecond API responses resume; `LoginPage` and `Navbar` surface clear status/retry states cleanly.

---

## 8. Complete REST API Reference

Continuum AI exposes 20 REST API router modules with OpenAPI documentation at `/docs`:

### Global Search & Background Jobs (`/api/search`, `/api/jobs`)
- `GET /api/search?q=...&project_id=...` — Debounced, tenant-isolated search across projects, contributors, APIs, files, documents, decisions, risks, technical debt, evidence, and tasks.
- `GET /api/jobs`, `GET /api/jobs/{job_id}`, `POST /api/jobs/{job_id}/cancel` — Monitor progress or cancel running background sync/analysis/reconstruction jobs.

### Authentication (`/api/auth`)
- `POST /api/auth/register` — Create a new user account (`PROJECT_MANAGER`, `TEAM_MEMBER`, or `INCOMING_MEMBER`).
- `POST /api/auth/login` — Authenticate and receive JWT access token + rotating refresh token.
- `POST /api/auth/refresh`, `POST /api/auth/logout`, `POST /api/auth/logout-all`, `GET /api/auth/me` — Session rotation, revocation, and profile lookup.

### Projects (`/api/projects`)
- `GET|POST /api/projects` (supports optional `github_repo_url`, `github_branch`, `github_token`, `auto_sync=true`), `GET|PUT|DELETE /api/projects/{id}`.
- `GET /api/projects/{id}/overview`, `POST /api/projects/{id}/archive`, `POST /api/projects/{id}/unarchive`, `GET /api/projects/{id}/audit-logs`.

### Source Integrations & Webhooks (`/api/sources`)
- `GET /api/sources/project/{id}` — List project source connections (tokens masked cleanly; encrypted at rest).
- `POST /api/sources/project/{id}/github/connect?async_job=true|false` — Connect public or token-authenticated GitHub repo.
- `POST /api/sources/project/{id}/github/sync?async_job=true|false` & `POST /api/sources/{source_id}/sync?async_job=true|false` — Trigger synchronization.
- `PUT /api/sources/{source_id}/branch`, `PUT /api/sources/{source_id}/token`, `GET /api/sources/{source_id}/status`, `DELETE /api/sources/{source_id}`.
- `GET /api/sources/project/{id}/inventory` — Inspect AST-discovered APIs, schemas, env keys, and architecture layers (supports multi-repo deduplication & filtering).
- `POST /api/sources/webhooks/github` — HMAC-SHA256 verified webhook endpoint (`GITHUB_WEBHOOK_SECRET`).

### Employees & Directional Handover Lifecycle (`/api/employees`)
- `GET|POST /api/employees/project/{id}`, `GET|PUT|DELETE /api/employees/{employee_id}`.
- `GET /api/employees/{employee_id}/passport`, `POST /api/employees/{employee_id}/reconstruct`, `POST /api/employees/{employee_id}/reconstruct/async`.
- `POST /api/employees/{employee_id}/handover/initiate`, `POST /api/employees/{employee_id}/handover/acknowledge`.
- `GET /api/employees/project/{id}/handovers`, `GET /api/employees/project/{id}/incoming-workspace`, `GET /api/employees/handovers/{handover_id}/snapshot`.
- `POST /api/employees/handovers/{handover_id}/transition`, `POST /api/employees/handovers/{handover_id}/complete`.
- `PUT /api/employees/actions/{action_id}/toggle`, `PUT /api/employees/actions/{action_id}`, `GET|POST /api/employees/actions/{action_id}/comments`.

### Documents, Analysis, Evidence, Conflicts, Graph, Team & Ask AI
- `GET|POST /api/projects/{id}/documents` (filters `q`, `category`, `status_filter`), `GET|PUT|DELETE /api/documents/{id}`, `GET /api/documents/{id}/preview`, `GET /api/documents/{id}/download`, `/chunks`, `POST /api/documents/{id}/reindex`.
- `POST /api/projects/{id}/analyse?async_job=true|false`, `GET /api/projects/{id}/knowledge`.
- `GET /api/projects/{id}/graph`, `POST /api/projects/{id}/graph/rebuild`, `GET /api/projects/{id}/graph/nodes/{node_key}`.
- `GET /api/analytics?project_id=...` — SQL-aggregated 12-KPI continuity metrics, readiness/coverage formulas, contributor concentration, and sync telemetry.
- `GET /api/projects/{id}/evidence`, `POST /api/projects/{id}/evidence/verify`, `PUT /api/evidence/{id}`, `POST /api/evidence/{id}/reverify`, `POST /api/evidence/{id}/flag`.
- `GET /api/conflicts/project/{id}`, `POST /api/conflicts/project/{id}/scan`, `PUT /api/conflicts/{id}`, `POST /api/conflicts/{id}/assign`, `POST /api/conflicts/{id}/dismiss`, `POST /api/conflicts/{id}/resolve`, `POST /api/conflicts/{id}/reopen`.
- `GET|POST|PUT|DELETE /api/projects/{id}/tasks` / `/api/tasks/{id}`.
- `POST /api/ai/ask`, `GET /api/ai/conversations/{project_id}`, `DELETE /api/ai/conversations/{conversation_id}`.
- `GET|POST /api/projects/{id}/members`, `POST /api/projects/{id}/members/invite`, `PUT|DELETE /api/projects/{id}/members/{user_id}`, `GET /api/projects/{id}/members/audit`.

### Handover Reports & Reviews (`/api/projects/{id}/handovers`, `/api/handovers/{id}`, `/api/reviews`)
- `POST /api/projects/{id}/handovers`, `GET /api/projects/{id}/handovers`, `GET|PUT /api/handovers/{id}`.
- `POST /api/handovers/{id}/approve`, `/request-changes`, `/reject`, `/reopen`, `GET|POST /api/handovers/{id}/comments`.
- `GET /api/handovers/{id}/pdf`, `GET /api/handovers/{id}/markdown`, `GET /api/handovers/{id}/json`, `GET /api/reviews`.

### System Settings & Demo Sandbox (`/api/settings` & `/api/demo`)
- `GET /api/settings/status`, `PUT /api/settings` (non-demo `ADMIN` only).
- `POST /api/demo/load`, `DELETE /api/demo/purge` (isolated synthetic Smart Campus dataset).

---

## 9. Installation & Quickstart Guide

### Prerequisites
- **Python:** 3.11+
- **Node.js:** v18+ (tested on v24.18.0)
- **Git**

### Step 1: Clone Repository & Setup Environment
```bash
git clone <repository-url> continuum-ai
cd continuum-ai

# Copy environment template
cp .env.example .env
```

### Step 2: Backend Setup & Database Migrations
```bash
# Install Python backend dependencies
pip install -r requirements.txt

# Run Alembic database migrations
alembic upgrade head

# Run automated audit test suite (12 core workflows)
python -m pytest backend/tests/test_audit_suite.py -v
```

### Step 3: Frontend Setup & Build Verification
```bash
# Navigate to frontend and install dependencies
cd frontend
npm install

# Verify production build with Vite 8 Rolldown
npm run build
cd ..
```

### Step 4: Running the Application

#### Option A: One-Click Startup Script (Windows)
```powershell
# In PowerShell:
.\start.ps1

# Or in Command Prompt:
start.bat
```

#### Option B: Separate Terminals

**Terminal 1 (Backend API):**
```bash
uvicorn app.main:app --app-dir ./backend --reload --port 8000
```
- API Server: `http://127.0.0.1:8000`
- Swagger Documentation: `http://127.0.0.1:8000/docs`

**Terminal 2 (Frontend Client):**
```bash
cd frontend
npm run dev
```
- Web Application: `http://localhost:5173`

---

## 10. Demonstration Dataset & 10-Minute Walkthrough

Continuum AI includes an out-of-the-box synthetic dataset representing a realistic engineering transition:
- **Project:** `Smart Campus Management System (DEMO)`
- **Departing Lead:** `Rahul` (Lead Backend Engineer)
- **4 Synthetic Source Artifacts Generated on Disk:**
  1. `project_overview.pdf`: Architecture overview, student authentication, and campus department models.
  2. `meeting_notes.txt`: Sprint discussions, database architecture decisions, and payment integration blocks.
  3. `task_status.csv`: Tabular record of TSK-101 through TSK-106 with status and ownership.
  4. `technical_updates.docx`: System dependencies, missing payment sandbox credentials, and technical risks.

### 10-Minute Demonstration Script
1. **Login:** Open `http://localhost:5173/login` and click **"1-Click Demo Login"**.
2. **Dashboard:** View high-density KPI telemetry and Recharts visualizations.
3. **Load Demo Data:** Click **"Load Demo"** in the sidebar to ingest all 4 source files, generate dense vectors, and execute AI reconstruction.
4. **Inspect Documents:** Navigate to `Documents` to view the 4 files. Click the download icon to verify file streaming, or the eye icon to inspect text chunks.
5. **Inspect Evidence Passport:** Navigate to `Evidence Passport`. Observe how each claim (e.g. *"Payment integration is incomplete"*) is grounded in the exact source quote (*"Payment gateway sandbox credentials are still awaited"*).
6. **Explore Knowledge Graph 2.0:** Navigate to `Knowledge Graph`. Inspect the interactive `@xyflow/react` + Dagre topology across 8 views (`Overview`, `Architecture`, `Contributors`, `APIs`, `Database`, `Risks`, `Handover`, `Timeline`), expand/collapse components, trace upstream/downstream dependencies, and inspect GitHub-linked evidence in the details drawer.
7. **Continuity Blueprint:** Navigate to `Continuity Blueprint`. Review the prioritized 30-60-90 day continuation plan for Rahul's successor.
8. **Generate Handover Dossier:** Navigate to `Handover Reports`. View the 14-section report, toggle between *Incoming Member View* and *PM Audit View*, and click **Export PDF** to download the professional ReportLab document.
9. **Review Centre Sign-off:** Navigate to `Review Centre`. Approve the dossier with governance remarks.

---

## 11. Environment Variables & Configuration

In `.env`:
```ini
# Relational Database (Default: SQLite local database with zero setup)
DATABASE_URL=sqlite:///./continuum_ai.db

# JWT Security
JWT_SECRET_KEY=continuum-ai-super-secret-key-change-in-production-2025
ACCESS_TOKEN_EXPIRE_MINUTES=1440

# AI Provider Configuration
# Supported: demo, gemini, openai
AI_PROVIDER=demo
AI_API_KEY=
AI_MODEL=gemini-1.5-flash
EMBEDDING_MODEL=all-MiniLM-L6-v2

# Persistent Storage Directories
CHROMA_PERSIST_DIRECTORY=./chroma_data
UPLOAD_DIRECTORY=./uploads
```

*Note: Paid API keys are never required to run or test Continuum AI. In `demo` mode, the deterministic local NLP extraction engine parses real uploaded document text without external network dependencies.*

---

## 12. Repository Directory Structure

```
continuum-ai/
├── .env.example                    # Environment variable template
├── .env                            # Local configuration file
├── requirements.txt                # Python backend dependencies
├── alembic.ini                     # Alembic database migration config
├── Dockerfile                      # Multi-stage production container build
├── render.yaml                     # Render.com cloud deployment blueprint
├── package.json                    # Workspace scripts
├── README.md                       # Comprehensive system documentation
├── AUDIT_REPORT.md                 # 23-Feature production readiness audit report
├── TECHNICAL_DEBT.md               # Architecture scalability roadmap
├── TEST_RESULTS.md                 # Pytest 12-test automated benchmark report
├── continuum_ai.db                 # SQLite relational database
├── chroma_data/                    # ChromaDB vector index storage
├── uploads/                        # Ingested project documents by project ID
├── data/
│   └── sample_documents/           # Synthetic sample dataset (.pdf, .txt, .csv, .docx)
│
├── backend/
│   ├── alembic/                    # Version-controlled schema migrations
│   │   └── versions/               # Migration scripts (e.g. 7d4760ba951b_initial_schema)
│   ├── app/
│   │   ├── main.py                 # FastAPI application, CORS, routers, and seeding
│   │   ├── core/
│   │   │   ├── config.py           # Pydantic Settings configuration
│   │   │   ├── security.py         # Bcrypt password hashing & JWT tokens
│   │   │   └── dependencies.py     # Auth session & RBAC project access guards
│   │   ├── database/
│   │   │   └── session.py          # SQLAlchemy engine, connection listeners, SessionLocal
│   │   ├── models/
│   │   │   └── all_models.py       # User, Project, Document, Chunk, Evidence, Task, Risk, etc.
│   │   ├── schemas/
│   │   │   └── all_schemas.py      # Strict Pydantic input/output schemas
│   │   ├── services/
│   │   │   ├── document_processor/ # PyMuPDF (OCR-aware), python-docx, pandas, txt parsers
│   │   │   ├── embeddings/         # HuggingFace all-MiniLM-L6-v2 dense semantic vectors
│   │   │   ├── vector_store/       # ChromaDB persistent collection manager
│   │   │   ├── retrieval/          # ProjectRetriever ranking and context formatting
│   │   │   ├── code_analysis/      # Python AST, JS/TS, SQL DDL & deployment static analyzer
│   │   │   ├── graph_builder.py    # Knowledge Graph 2.0 persistence, views & inspection builder
│   │   │   ├── ai_engine/          # Gemini, OpenAI, Groq, Anthropic, Ollama & Local NLP
│   │   │   ├── knowledge_extractor/# Project & employee-scoped reconstruction + conflict capture
│   │   │   ├── evidence_verifier/  # Strict evidence grounding & staleness verification
│   │   │   ├── handover_generator/ # Directional handover builder & ReportLab PDF exporter
│   │   │   └── sample_data/        # Isolated synthetic Smart Campus demo generator
│   │   └── api/                    # 18 REST API route modules
│   └── tests/                      # 8 backend test suites (security, AST, handover direction, deploy, APIs)
│
└── frontend/
    ├── index.html                  # HTML entrypoint with preloaded assets
    ├── vite.config.ts              # Vite + Rolldown manualChunks configuration
    ├── tsconfig.json               # TypeScript configuration
    └── src/
        ├── App.tsx                 # Route-level code splitting with React.lazy & Suspense
        ├── index.css               # Tailwind CSS v4 styling rules
        ├── types/                  # TypeScript interfaces
        ├── services/api.ts         # Axios client and typed API functions
        ├── context/                # AuthContext & ProjectContext (persisted active project)
        ├── components/
        │   ├── common/             # Badge, Modal, EmptyState
        │   ├── graph/              # KnowledgeGraphCanvas, CustomGraphNode, NodeInspectorDrawer, graphLayout
        │   └── layout/             # Navbar, responsive mobile Sidebar, Shell Layout
        └── pages/                  # 17 Lazy-loaded Pages (Passports, Incoming Workspace, Conflicts, etc.)
```

---

## 13. Known Limitations & Scalability Roadmap

- **Language Parser Scope**: Safe AST/static parsing deeply covers Python (`ast`), JavaScript/TypeScript routes/exports, and SQL DDL; other languages (Go, Java, Rust, C++) are indexed as text chunks rather than deep AST graphs.
- **Unauthenticated GitHub Quotas**: Public GitHub sync without a token is subject to GitHub's 60 req/hr quota; diff & source-file depth gracefully truncates into `partial` sync state unless a GitHub PAT is supplied.
- **Scanned PDF OCR**: `tesseract-ocr` system binaries are not bundled in the default Render Docker image; text-based PDFs parse via PyMuPDF directly while scanned image-only PDFs require OCR system packages if enabled.
- **Connector Scope**: Jira, Linear, GitLab, Slack, Teams, Confluence, and Notion appear honestly as `Not Connected` extensible cards until configured with organization OAuth tokens.
- **Async Job Queue**: Heavy multi-repository syncs currently run within bounded request timeouts with persistent `SourceConnection` status tracking; transitioning large enterprise monorepos to Redis/Celery workers is the recommended next scale step.

---

## 14. License
MIT License. Built for university hackathons, research evaluations, and enterprise SaaS continuity management.
