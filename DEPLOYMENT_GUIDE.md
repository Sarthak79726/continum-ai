# CONTINUUM AI — CLOUD STAGING DEPLOYMENT GUIDE

**Architecture:** Vercel (Frontend) + Render (Backend API) + Neon (PostgreSQL) + Qdrant Cloud / Persistent ChromaDB (Vector Store) + GitHub (Auto-Deploy CI/CD)

---

## 1. Architecture Overview

```mermaid
flowchart LR
    User[Browser / Judge] -->|HTTPS| Vercel[Vercel Edge Network\nReact 19 + Vite SPA]
    Vercel -->|VITE_API_BASE_URL\nHTTPS /api/* + CORS| Render[Render Web Service\nFastAPI + Uvicorn]
    Render -->|SQLAlchemy 2.0 + psycopg2\nTLS sslmode=require| Neon[(Neon Serverless PostgreSQL)]
    Render -->|HTTPS REST API\n384-dim Vectors| Qdrant[(Qdrant Cloud Vector DB)]
    Render -.->|Optional Render Disk\n/var/data| Disk[(Persistent Disk:\nUploads & ChromaDB)]
    GitHub[GitHub main branch] -->|Auto-Deploy Webhook| Vercel
    GitHub -->|Auto-Deploy Webhook| Render
```

### Component Summary
| Layer | Provider | Configuration Source | Auto-Deploy Trigger |
|---|---|---|---|
| **Frontend SPA** | Vercel | [`frontend/vercel.json`](file:///e:/continum%20ai/frontend/vercel.json) | Push to `main` (Vercel GitHub integration) |
| **Backend API** | Render | [`render.yaml`](file:///e:/continum%20ai/render.yaml), [`Dockerfile.backend`](file:///e:/continum%20ai/Dockerfile.backend) | Push to `main` (`autoDeploy: true`) |
| **Relational DB** | Neon PostgreSQL | [`backend/alembic/`](file:///e:/continum%20ai/backend/alembic/env.py), [`session.py`](file:///e:/continum%20ai/backend/app/database/session.py) | Schema applied automatically via `alembic upgrade head` on container boot |
| **Vector DB** | Qdrant Cloud *(or ChromaDB Disk)* | [`qdrant_service.py`](file:///e:/continum%20ai/backend/app/services/vector_store/qdrant_service.py), [`chroma_service.py`](file:///e:/continum%20ai/backend/app/services/vector_store/chroma_service.py) | Persistent remote cluster (survives container restarts) |

---

## 2. Hosting Limitations & Resource Evaluation (Important)

### A. PyTorch & `SentenceTransformers` (`all-MiniLM-L6-v2`) vs. Render Plan RAM
- **Observed Memory Profile:** Loading PyTorch (`torch` CPU), `transformers`, `sentence-transformers`, `all-MiniLM-L6-v2` weights (~90 MB), `chromadb` / `onnxruntime`, and FastAPI/ReportLab/PyMuPDF typically requires **450–650 MB RSS RAM** at inference time.
- **Render Free Plan Limit:** **512 MB RAM** hard limit (OOM kill / exit 137 if exceeded).
- **Mitigations Implemented:**
  1. [`Dockerfile.backend`](file:///e:/continum%20ai/Dockerfile.backend) installs **CPU-only PyTorch** (`--extra-index-url https://download.pytorch.org/whl/cpu`), sets `OMP_NUM_THREADS=1`, `MALLOC_ARENA_MAX=2`, `TOKENIZERS_PARALLELISM=false`, and runs single-worker `uvicorn --workers 1`.
  2. [`backend/app/core/config.py`](file:///e:/continum%20ai/backend/app/core/config.py) & [`embedding_service.py`](file:///e:/continum%20ai/backend/app/services/embeddings/embedding_service.py) expose `LOW_MEMORY_MODE=true` (enabled by default in [`render.yaml`](file:///e:/continum%20ai/render.yaml) for Free plan safety). In `LOW_MEMORY_MODE=true`, the service uses the deterministic 384-dim n-gram/word vector encoder (~180 MB total RAM) so Free tier never OOM crashes.
  3. **Upgrading for Neural Embeddings:** On Render Starter/Standard (**2 GB+ RAM**), set `LOW_MEMORY_MODE=false` to load full `SentenceTransformer("all-MiniLM-L6-v2")` weights.

### B. Ephemeral Filesystem on Render Free Tier (Uploaded Documents)
- **Limitation:** Render's **Free** web service plan does **not** include a Persistent Disk (`render.yaml` disks require a paid plan).
- **Impact:**
  - **Relational data & extracted text chunks (`DocumentChunk`)**: 100% **persisted** in Neon PostgreSQL.
  - **Vector embeddings**: 100% **persisted** when using **Qdrant Cloud**.
  - **Raw uploaded binary files (`./uploads`)**: Stored on ephemeral container disk on Free tier; files uploaded after a deploy are cleared on container recycle/redeploy (seeded demo files in `./data/sample_documents` regenerate automatically on startup).
- **Production Fix (Paid Plan):** Attach a Render Persistent Disk mounted at `/var/data` and set `PERSISTENT_STORAGE_PATH=/var/data` (automatically moves `UPLOAD_DIRECTORY` to `/var/data/uploads` and `CHROMA_PERSIST_DIRECTORY` to `/var/data/chroma_data`), or integrate an external S3/R2 object bucket.

### C. Cold Starts on Render Free Tier & Neon Serverless
- Render Free services spin down after 15 minutes of inactivity (~30–50s wake-up latency on first request).
- Neon Free PostgreSQL scales to zero after inactivity; [`session.py`](file:///e:/continum%20ai/backend/app/database/session.py) configures `pool_pre_ping=True` and `pool_recycle=300` so dropped SSL connections automatically recover without 500 errors.

---

## 3. Step-by-Step Deployment Setup

### Step 1: Provision Neon PostgreSQL (Free Tier)
1. Sign in to [console.neon.tech](https://console.neon.tech) and create a new project (e.g. `continuum-ai-staging`, Region: `AWS US West 2 / Oregon` to match Render).
2. Copy the **Connection String** (Pooled or Direct). Example format:
   ```text
   postgresql://<user>:<password>@<endpoint>.us-west-2.aws.neon.tech/neondb?sslmode=require
   ```
   *(The backend automatically normalizes `postgres://` or `postgresql://` to `postgresql+psycopg2://` and escapes `%` characters in Alembic).*

### Step 2: Provision Qdrant Cloud (Free Forever 1 GB Cluster)
1. Sign in to [cloud.qdrant.io](https://cloud.qdrant.io) and create a **Free Tier** cluster.
2. Copy your **Cluster URL** (including port `:6333` if specified, e.g. `https://xxxx.us-east4-0.gcp.cloud.qdrant.io:6333`) and generate an **API Key**.
3. *(Alternative: If using a Render Paid Persistent Disk at `/var/data`, set `VECTOR_STORE_PROVIDER=chroma` and `PERSISTENT_STORAGE_PATH=/var/data` instead of Qdrant).*

### Step 3: Deploy Backend on Render
1. Go to [dashboard.render.com](https://dashboard.render.com) ➔ **New +** ➔ **Blueprint** (or **Web Service** connected to `Sarthak79726/continum-ai`).
2. Verify service settings (pre-configured in [`render.yaml`](file:///e:/continum%20ai/render.yaml)):
   - **Environment / Runtime:** `Docker`
   - **Dockerfile Path:** `./Dockerfile.backend`
   - **Branch:** `main`
   - **Auto-Deploy:** `Yes`
   - **Health Check Path:** `/api/health`
3. Configure **Environment Variables** in Render Dashboard:

| Variable Name | Required | Example / Value | Notes |
|---|---|---|---|
| `ENVIRONMENT` | Yes | `staging` | Enables strict security headers, error redaction, and CORS validation |
| `DATABASE_URL` | Yes | `postgresql://user:pass@ep-xxx.neon.tech/neondb?sslmode=require` | Neon PostgreSQL URI |
| `JWT_SECRET_KEY` | Yes | *(64-char hex via `openssl rand -hex 32` or Render Generate)* | Must be >=32 chars |
| `VECTOR_STORE_PROVIDER` | Yes | `qdrant` | Use `qdrant` on Free tier, or `chroma` with Persistent Disk |
| `QDRANT_URL` | If `qdrant` | `https://xxxx.cloud.qdrant.io:6333` | Qdrant Cloud endpoint |
| `QDRANT_API_KEY` | If `qdrant` | `<your-qdrant-api-key>` | Keep secret |
| `LOW_MEMORY_MODE` | Free tier | `true` | Prevents PyTorch 512 MB OOM on Render Free; set `false` on >=2 GB plans |
| `AI_PROVIDER` | Yes | `demo` *(or `gemini` / `openai` / `groq`)* | `demo` runs deterministic local NLP extractor; set `AI_API_KEY` for live LLM |
| `AI_API_KEY` | Optional | `<your-llm-api-key>` | Optional Gemini/OpenAI/Groq key |
| `AI_MODEL` | Optional | `gemini-1.5-flash` | Model name for chosen provider |
| `FRONTEND_URL` | Yes (after Step 4) | `https://continuum-ai.vercel.app` | Primary Vercel URL (auto-added to CORS) |
| `CORS_ORIGINS` | Yes (after Step 4) | `["https://continuum-ai.vercel.app"]` | JSON array or comma-separated list of trusted origins |
| `CORS_ORIGIN_REGEX` | Optional | `^https://continuum-ai-[a-z0-9-]+\.vercel\.app$` | Optional regex for Vercel preview branches (do not use `.*`) |

4. Deploy and copy your live Render backend URL, e.g.:
   `https://continuum-ai-api.onrender.com`
5. Verify health check: open `https://<your-render-service>.onrender.com/api/health` and confirm:
   ```json
   {
     "status": "healthy",
     "database": "connected",
     "vector_store": "qdrant"
   }
   ```

### Step 4: Deploy Frontend on Vercel
1. Go to [vercel.com/new](https://vercel.com/new) and import **`Sarthak79726/continum-ai`**.
2. Set the exact **Project Settings**:
   - **Framework Preset:** `Vite`
   - **Root Directory:** `frontend` *(Critical: select `frontend`)*
   - **Build Command:** `npm run build`
   - **Output Directory:** `dist`
   - **Install Command:** `npm install`
3. Add **Environment Variable** in Vercel:
   - **Key:** `VITE_API_BASE_URL`
   - **Value:** `https://<your-render-service>.onrender.com` *(your live Render URL, without trailing slash)*
4. Click **Deploy**.
5. Once Vercel gives your production URL (e.g. `https://continuum-ai.vercel.app`), return to **Render Dashboard** ➔ **Environment** and set `FRONTEND_URL` and `CORS_ORIGINS` to that exact Vercel URL, then trigger a restart/redeploy on Render.

---

## 4. Automatic GitHub Deployments (CI/CD)
- **Vercel:** Automatically builds and deploys on every `git push origin main` (and creates preview URLs for PRs).
- **Render:** Configured with `autoDeploy: true` and `branch: main` in [`render.yaml`](file:///e:/continum%20ai/render.yaml). Every push to `main` triggers a new Docker build, runs `alembic upgrade head` against Neon PostgreSQL, and promotes the new revision only after `/api/health` passes.

---

## 5. Local Development Compatibility
Local development remains 100% unchanged:
- Without `VITE_API_BASE_URL`, [`frontend/src/services/api.ts`](file:///e:/continum%20ai/frontend/src/services/api.ts) defaults to `/api` (proxied to `http://127.0.0.1:8000` by [`vite.config.ts`](file:///e:/continum%20ai/frontend/vite.config.ts)).
- Without cloud `DATABASE_URL` or `QDRANT_URL`, [`backend/app/core/config.py`](file:///e:/continum%20ai/backend/app/core/config.py) defaults to local SQLite (`./continuum_ai.db`) and local ChromaDB (`./chroma_data`).
- Launch locally anytime via `start.bat` or:
  ```powershell
  python -m uvicorn app.main:app --app-dir ./backend --reload --port 8000
  npm --prefix frontend run dev
  ```
