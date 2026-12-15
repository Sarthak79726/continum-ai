# CONTINUUM AI — SOURCE CODE & GITHUB INTEGRATION GUIDE
**Module:** `app.services.sources.github_service`  
**Purpose:** Automated Code History, Commit Attribution, and Pull Request Intelligence  
**Audit Design:** Traceable Repository Source Ingestion & AST Analysis

---

## 1. Overview

Continuum AI ingests code repositories directly into its institutional continuity graph. Instead of treating code merely as static text files or inspecting high-level metadata, the platform decomposes git commit histories, diffs, pull request comments, and branch topologies into **verifiable evidence artifacts**.

When an employee departs, Continuum AI reconstructs:
- Every commit authored by that developer across all branches.
- Lines of code added, deleted, and net churn by module.
- Pull requests authored, reviewed, or left open as drafts.
- Database migration files and ORM models introduced.
- Unresolved bugs documented in failing tests or commit commit messages (e.g. `WIP: Redis blacklist connection failing`).

---

## 2. Integration Architecture & Service Implementation

The integration service (`backend/app/services/sources/github_service.py`) operates in dual-mode:
1. **Live GitHub REST API Mode:** When a valid Personal Access Token or OAuth token is provided, it connects to `api.github.com/repos/{owner}/{repo}` to stream real-time commits, pull requests, and file diffs.
2. **Deterministic Synthetic Demo Fallback:** When evaluated offline, behind firewalls, or in hackathon sandboxes without live credentials, it deterministically synthesizes rich, realistic repository histories attributing commits and PRs to the 4-employee roster (`Rahul Sharma`, `Sarah Chen`, `Alex Kumar`, `Maya Patel`).

```mermaid
sequenceDiagram
    autonumber
    actor Lead as Engineering Manager / Lead
    participant Web as Continuum AI Frontend
    participant API as FastAPI Backend (/api/sources)
    participant GitSvc as GitHubService
    participant DB as SQLite / SQLAlchemy
    participant Passport as PassportService

    Lead->>Web: Input repo (owner, repo, branch, token)
    Web->>API: POST /api/sources/project/{id}/github/connect
    API->>GitSvc: sync_repository_to_db()
    alt Live GitHub API Token
        GitSvc->>GitHub API: GET /repos/{owner}/{repo}/commits
        GitHub API-->>GitSvc: Commits JSON
        GitSvc->>GitHub API: GET /repos/{owner}/{repo}/pulls
        GitHub API-->>GitSvc: Pull Requests JSON
    else Sandbox / Offline Demo
        GitSvc->>GitSvc: Generate Deterministic Commit & PR Topology
    end
    GitSvc->>DB: Store CommitRecords & PullRequestRecords
    GitSvc->>DB: Update SourceConnection metadata
    GitSvc-->>API: Sync summary (commits, PRs, authors)
    API-->>Web: Connection & Sync Success
    Lead->>Web: Click "Reconstruct Knowledge"
    Web->>Passport: Reconstruct Employee Knowledge
    Passport->>DB: Query Commits attributed to Rahul
    Passport-->>Web: Display Full Code Intelligence & API Inventory
```

---

## 3. Data Models for Code Intelligence

### 3.1 `CommitRecord` Model
```python
class CommitRecord(Base):
    __tablename__ = "commit_records"

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    employee_id = Column(Integer, ForeignKey("employee_profiles.id", ondelete="CASCADE"), nullable=False)
    commit_hash = Column(String(40), nullable=False, index=True)
    message = Column(Text, nullable=False)
    branch = Column(String(100), default="main")
    changed_files = Column(JSON, default=list)  # List of file paths
    insertions = Column(Integer, default=0)
    deletions = Column(Integer, default=0)
    is_merged = Column(Boolean, default=True)
    has_tests = Column(Boolean, default=False)
    affected_modules = Column(JSON, default=list)  # ["Authentication", "Database"]
    timestamp = Column(String(50))
    source_url = Column(String(255), nullable=True)
```

### 3.2 `PullRequestRecord` Model
```python
class PullRequestRecord(Base):
    __tablename__ = "pull_request_records"

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    employee_id = Column(Integer, ForeignKey("employee_profiles.id", ondelete="CASCADE"), nullable=False)
    pr_number = Column(Integer, nullable=False)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    source_branch = Column(String(100), nullable=False)
    target_branch = Column(String(100), default="main")
    is_merged = Column(Boolean, default=False)
    has_tests = Column(Boolean, default=False)
    open_review_comments = Column(Integer, default=0)
    review_notes = Column(Text, nullable=True)
    timestamp = Column(String(50))
    source_url = Column(String(255), nullable=True)
```

---

## 4. API Endpoints for Source Management

### 4.1 Connect a GitHub Repository
`POST /api/sources/project/{project_id}/github/connect`

**Request Body:**
```json
{
  "owner": "continuum-ai",
  "repo": "smart-campus-core",
  "branch": "main",
  "token": "ghp_optionalTokenHere"
}
```

**Response:**
```json
{
  "status": "success",
  "message": "Synchronized 8 commits and 3 pull requests for smart-campus-core",
  "connection_id": 1,
  "commits_synced": 8,
  "prs_synced": 3,
  "contributors_attributed": ["Rahul Sharma", "Sarah Chen", "Alex Kumar", "Maya Patel"]
}
```

### 4.2 Re-sync Active Repository
`POST /api/sources/project/{project_id}/github/sync`

Triggers an incremental delta fetch, indexing only commits merged since the previous sync timestamp.

---

## 5. Automated Knowledge Attribution Algorithm

1. **Author Resolution:** Matches git commit author email (`rahul.sharma@continuum.ai`, `rahul@campus.edu`) against `employee_profiles.name` and `user.email`.
2. **Module Classification:** Inspects changed file paths:
   - `backend/app/api/auth*` → Module: **Authentication**
   - `backend/app/models/*` or `alembic/*` → Module: **Database & Schema**
   - `backend/app/api/payments*` → Module: **Payment & Gateway**
   - `backend/tests/*` → Flags commit as `has_tests = True`
3. **Debt Extraction:** Analyzes commit messages matching patterns like `WIP:`, `FIXME:`, `TODO:`, or `broken:`, transforming them into tracked `BugDebtItem` entities requiring Day-1 successor review.

---

## 6. Production GitHub App Architecture & Onboarding

Continuum AI uses a GitHub App (`app.services.sources.github_app_service`) so users never need to manually create Personal Access Tokens during normal onboarding.

### 6.1 Required Least-Privilege GitHub App Permissions
Configure **Read-only** repository permissions when creating the GitHub App:
- **Repository permissions**:
  - **Contents**: `Read-only` (fetch source trees, README, AST files)
  - **Metadata**: `Read-only` (mandatory, repo & branch listing)
  - **Pull requests**: `Read-only` (PR titles, files, reviews)
  - **Issues**: `Read-only` (open issues, bug/blocker classification)
  - **Commit statuses** *(optional)*: `Read-only`
- **Subscribe to webhook events**:
  - `Push`
  - `Pull request`
  - `Issues`
  - `Repository`
  - *(Installation & `installation_repositories` lifecycle events are delivered automatically by GitHub.)*

### 6.2 GitHub App Creation Instructions (GitHub Developer Settings)
1. Go to **GitHub → Settings → Developer settings → GitHub Apps → New GitHub App** (or organization settings for org ownership).
2. Set **GitHub App name** (the URL-safe form becomes `GITHUB_APP_SLUG`, e.g. `continuum-ai-knowledge`).
3. Set **Homepage URL**: `https://continum-ai-phi.vercel.app`
4. Set **Callback URL**: `https://continum-ai-phi.vercel.app/sources` *(or `https://continuum-ai-api.onrender.com/api/sources/github-app/callback`, which safely bridges query parameters to `FRONTEND_URL/sources`)*.
5. Check **Redirect on update** and optionally **Request user authorization (OAuth) during installation** (if enabled, also configure `GITHUB_APP_CLIENT_ID` and `GITHUB_APP_CLIENT_SECRET`).
6. Set **Setup URL (optional)**: `https://continum-ai-phi.vercel.app/sources`
7. Set **Webhook URL**: `https://continuum-ai-api.onrender.com/api/sources/webhooks/github`
8. Generate a high-entropy **Webhook secret** (e.g., `openssl rand -hex 32`) and paste into **Webhook secret** + Render's `GITHUB_WEBHOOK_SECRET`.
9. Save the App, copy the **App ID** (`GITHUB_APP_ID`), generate a **Private key** (`.pem`), and set **Where can this GitHub App be installed?** to **Any account** (so both personal accounts and customer organizations can install it).

### 6.3 Render & Vercel Environment Variables
Set the following server-side secrets in **Render Dashboard → Environment** (never commit credentials or expose private keys to Vercel):
- `GITHUB_APP_ID`: Numeric GitHub App ID
- `GITHUB_APP_SLUG`: App slug from `https://github.com/apps/<slug>`
- `GITHUB_APP_PRIVATE_KEY`: Full `.pem` private key (supports multiline or `\n`-escaped single-line strings)
- `GITHUB_WEBHOOK_SECRET`: HMAC-SHA256 secret matching GitHub App Webhook settings
- `FRONTEND_URL`: `https://continum-ai-phi.vercel.app`
- *(Optional if OAuth during installation is checked)*: `GITHUB_APP_CLIENT_ID`, `GITHUB_APP_CLIENT_SECRET`

### 6.4 Database Migration & Deployment Steps
1. Backend migration `h2b3c4d5e6f7_add_github_app_installations.py` creates `github_app_installations` and `github_oauth_states` and adds nullable `installation_id`, `auth_method`, and `retention_policy` columns to `source_connections`.
2. Render's Docker command (`Dockerfile.backend`) runs `alembic upgrade head` automatically prior to launching Uvicorn (`uvicorn app.main:app --app-dir ./backend --host 0.0.0.0 --port ${PORT:-8000} --workers 1`).
3. On Vercel, `VITE_API_BASE_URL` points to `https://continuum-ai-api.onrender.com/api`, and deploying `main` serves the updated `SourceIntegrationsPage` (`/sources`) supporting GitHub App install callbacks, multi-repo selection, revocation retention policies, and optional advanced PAT fallback.


