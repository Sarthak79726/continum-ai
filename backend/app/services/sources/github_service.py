import base64
from datetime import datetime, timedelta, timezone
import logging
import os
import re
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote, urlparse

import time
import httpx
from sqlalchemy.orm import Session

from app.models.all_models import (
    BlockerItem,
    BugClassification,
    BugDebtItem,
    CommitRecord,
    Document,
    DocumentChunk,
    DocumentStatus,
    EmployeeProfile,
    HandoverLifecycleStatus,
    PriorityLevel,
    Project,
    PullRequestRecord,
    SourceConnection,
    Task,
    VerificationStatus,
    WorkTimelineEvent,
)
from app.services.document_processor.chunker import chunk_document_pages
from app.services.vector_store.chroma_service import vector_store

logger = logging.getLogger("continuum.github")

_VALID_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_BINARY_OR_HEAVY_EXTS = {
    ".pkl", ".joblib", ".pt", ".pth", ".onnx", ".h5", ".bin", ".exe", ".dll",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".svg", ".pdf", ".zip",
    ".tar", ".gz", ".whl", ".pyc", ".csv", ".parquet", ".db", ".sqlite",
}
_SKIP_DIR_PARTS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "dist", "build"}


class GitHubSyncError(Exception):
    """Structured error raised when real GitHub synchronization fails or hits rate limits."""

    def __init__(
        self,
        detail: str,
        status_code: int = 502,
        is_rate_limit: bool = False,
        reset_at: Optional[str] = None,
    ):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code
        self.is_rate_limit = is_rate_limit
        self.reset_at = reset_at


def parse_github_reference(
    owner: Optional[str] = None,
    repo: Optional[str] = None,
    repo_url: Optional[str] = None,
) -> Tuple[str, str]:
    """
    Resolves owner and repo from either explicit owner/repo strings, 'owner/repo',
    or a full GitHub repository URL.
    """
    candidate = (repo_url or "").strip()
    if candidate:
        if "://" in candidate or candidate.startswith("github.com"):
            parsed = urlparse(candidate if "://" in candidate else f"https://{candidate}")
            if parsed.netloc and "github.com" not in parsed.netloc.lower():
                raise ValueError("Only github.com repository URLs are supported.")
            parts = [p for p in parsed.path.strip("/").split("/") if p]
            if len(parts) < 2:
                raise ValueError("GitHub repository URL must include both owner and repository name.")
            owner_val, repo_val = parts[0], parts[1]
        elif "/" in candidate:
            parts = [p for p in candidate.strip("/").split("/") if p]
            if len(parts) != 2:
                raise ValueError("Repository specifier must be in 'owner/repo' format.")
            owner_val, repo_val = parts[0], parts[1]
        else:
            raise ValueError("Provide a valid GitHub repository URL or owner/repo.")
    else:
        owner_raw = (owner or "").strip()
        repo_raw = (repo or "").strip()
        if not owner_raw and "/" in repo_raw:
            parts = [p for p in repo_raw.strip("/").split("/") if p]
            if len(parts) == 2:
                owner_raw, repo_raw = parts[0], parts[1]
        elif "/" in owner_raw and not repo_raw:
            parts = [p for p in owner_raw.strip("/").split("/") if p]
            if len(parts) == 2:
                owner_raw, repo_raw = parts[0], parts[1]
        owner_val, repo_val = owner_raw, repo_raw

    if repo_val.endswith(".git"):
        repo_val = repo_val[:-4]

    if not owner_val or not repo_val:
        raise ValueError("Both GitHub repository owner and name are required.")
    if not _VALID_SEGMENT_RE.match(owner_val) or not _VALID_SEGMENT_RE.match(repo_val):
        raise ValueError("Invalid characters in GitHub repository owner or name.")
    return owner_val, repo_val


def _parse_next_link(link_header: Optional[str]) -> Optional[str]:
    if not link_header:
        return None
    for part in link_header.split(","):
        segments = [s.strip() for s in part.split(";")]
        if len(segments) >= 2 and 'rel="next"' in segments[1:]:
            url_part = segments[0]
            if url_part.startswith("<") and url_part.endswith(">"):
                return url_part[1:-1]
    return None


def _format_reset_timestamp(reset_header: Optional[str]) -> Optional[str]:
    if not reset_header:
        return None
    try:
        ts = int(reset_header)
        return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (ValueError, TypeError):
        return None


def _infer_modules_from_files(paths: List[str], message: str = "") -> List[str]:
    modules: List[str] = []
    seen = set()
    for p in paths:
        norm = p.replace("\\", "/")
        parts = [seg for seg in norm.split("/") if seg]
        if len(parts) > 1:
            mod = parts[0] if parts[0] not in ("src", "app", "backend", "frontend") else (parts[1] if len(parts) > 1 else parts[0])
        else:
            stem = norm.rsplit(".", 1)[0]
            mod = stem
        clean = mod.replace("_", " ").replace("-", " ").strip().title()[:40]
        if clean and clean.lower() not in seen:
            seen.add(clean.lower())
            modules.append(clean)
    if not modules and message:
        m = re.match(r"^[a-zA-Z]+\(([^)]+)\):", message.strip())
        if m:
            modules.append(m.group(1).strip().title()[:40])
    return modules[:6]


def _has_test_files(paths: List[str], message: str = "") -> bool:
    for p in paths:
        low = p.lower()
        if "test" in low or "spec" in low:
            return True
    return bool(re.search(r"\b(test|tests|pytest|unittest|jest|vitest)\b", message or "", re.I))


def _slug_identifier(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9._-]+", "-", (text or "").strip().lower()).strip("-")
    return cleaned or "contributor"


def _select_candidate_files_for_indexing(tree_blobs: List[Dict[str, Any]]) -> Tuple[List[str], List[str]]:
    """
    Selects bounded documentation, manifest, config, test, and source code files
    from a repository git tree for AST intelligence and semantic indexing.
    """
    doc_paths: List[str] = []
    priority_code_paths: List[str] = []
    other_code_paths: List[str] = []

    _PRIORITY_CODE_HINTS = ("api", "route", "router", "app", "main", "model", "schema", "service", "train", "nlp", "ml", "test")

    for entry in tree_blobs:
        if entry.get("type") != "blob":
            continue
        path = (entry.get("path") or "").strip()
        size = int(entry.get("size") or 0)
        parts = {seg.lower() for seg in path.replace("\\", "/").split("/")}
        if parts & _SKIP_DIR_PARTS:
            continue
        low = path.lower()
        base = low.rsplit("/", 1)[-1]
        ext = f".{low.rsplit('.', 1)[-1]}" if "." in low else ""
        if ext in _BINARY_OR_HEAVY_EXTS or low.endswith((".base64.txt", ".min.js", ".min.css", ".bundle.js")):
            continue
        is_code = ext in {".py", ".ts", ".tsx", ".js", ".jsx", ".sql", ".go", ".java"}
        max_bytes = 350_000 if is_code else 85_000
        if not path or size <= 0 or size > max_bytes:
            continue
        if (
            low.endswith((".md", ".yml", ".yaml"))
            or base in (
                "requirements.txt", "package.json", "pyproject.toml", "go.mod",
                "pom.xml", "build.gradle", "build.gradle.kts",
                "vercel.json", "dockerfile", "dockerfile.backend",
                "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml",
                "render.yaml", "railway.json", "fly.toml", "procfile",
                ".env.example", ".env.template", ".env.sample",
            )
            or ".github/workflows/" in low
        ):
            if "readme" in low or "architecture" in low or "/adr" in low:
                doc_paths.insert(0, path)
            else:
                doc_paths.append(path)
        elif ext in {".py", ".ts", ".tsx", ".js", ".jsx", ".sql", ".go", ".java"}:
            if any(h in low for h in _PRIORITY_CODE_HINTS):
                priority_code_paths.append(path)
            else:
                other_code_paths.append(path)

    return doc_paths[:20], [*priority_code_paths, *other_code_paths][:55]


def extract_static_code_signals(files_content: Dict[str, str], tree_paths: List[str]) -> Dict[str, Any]:
    """
    Hybrid Python AST, JS/TS static route/symbol, and SQL DDL repository analyzer.
    Safely parses source code without executing any imported repository code.
    """
    from app.services.code_analysis.analyzer import analyze_repository_files

    ast_result = analyze_repository_files(files_content, tree_paths)

    endpoints: List[Dict[str, Any]] = []
    seen_ep_keys: set = set()
    for ep in ast_result.get("api_endpoints", []):
        raw_path = str(ep.get("path") or ep.get("endpoint_path") or "/").strip()
        canon_path = raw_path.rstrip("/") or "/"
        method_u = str(ep.get("method") or "GET").upper()[:10]
        mod_file = str(ep.get("file_path") or ep.get("backend_module") or "api")
        line_no = ep.get("line_number")
        dedup_key = (method_u, canon_path, mod_file, line_no)
        if dedup_key in seen_ep_keys:
            continue
        seen_ep_keys.add(dedup_key)
        src_ref = f"{mod_file}:{line_no}" if line_no else mod_file
        endpoints.append({
            "method": method_u,
            "path": canon_path[:255],
            "endpoint_path": canon_path[:255],
            "file_path": mod_file[:255],
            "backend_module": mod_file[:100],
            "handler": ep.get("handler", "handler"),
            "line_number": line_no,
            "request_params": ep.get("request_params") or {},
            "request_body": ep.get("request_body") or {},
            "response_structure": ep.get("response_structure") or {},
            "auth_required": bool(ep.get("auth_required", False)),
            "dependencies": ep.get("dependencies") or [],
            "called_functions": ep.get("called_functions") or [],
            "reads_tables": ep.get("reads_tables") or [],
            "writes_tables": ep.get("writes_tables") or [],
            "database_tables": ep.get("database_tables") or [],
            "test_coverage_status": ep.get("test_coverage_status", "MISSING_TESTS"),
            "implementation_status": ep.get("implementation_status", "COMPLETED"),
            "source_reference": src_ref[:255],
            "description": str(ep.get("description") or f"Route discovered in {mod_file}")[:500],
        })

    schemas = [
        {
            "model_name": str(s.get("model_name", "Model"))[:100],
            "table_name": str(s.get("table_name", "table"))[:100],
            "description": str(s.get("description") or "")[:500],
            "columns": s.get("columns") or [],
            "foreign_keys": s.get("foreign_keys") or [],
            "relationships": s.get("relationships") or [],
            "indexes": s.get("indexes") or [],
            "migration_script": s.get("migration_script"),
            "is_pending": False,
            "file_path": s.get("file_path"),
            "line_number": s.get("line_number"),
        }
        for s in ast_result.get("schema_records", [])
    ]

    decisions: List[Dict[str, Any]] = []
    seen_dec_titles: set = set()
    for d in ast_result.get("architectural_decisions", []):
        title_key = str(d.get("title") or "").strip().lower()
        if title_key and title_key not in seen_dec_titles:
            seen_dec_titles.add(title_key)
            decisions.append(d)

    for path, content in files_content.items():
        if path.lower().endswith(("readme.md", "architecture.md", "design.md", "decisions.md")):
            lines = [ln.strip() for ln in content.splitlines() if ln.strip()]
            for i, ln in enumerate(lines):
                if re.match(r"^#{1,3}\s+(architecture|tech stack|features|models|overview|setup|deployment|decision)", ln, re.I):
                    snippet = " ".join(lines[i + 1: i + 4]).strip()
                    title_txt = ln.lstrip("# ").strip()[:200]
                    if snippet and title_txt.lower() not in seen_dec_titles:
                        seen_dec_titles.add(title_txt.lower())
                        decisions.append({
                            "title": title_txt,
                            "description": snippet[:500],
                            "reasoning": f"Documented directly in `{path}`.",
                            "confidence_status": "CONFIRMED",
                            "category": "documentation",
                            "source_reference": path,
                            "evidence_files": [path],
                            "evidence_snippet": snippet[:400],
                        })

    dependencies = (
        [
            f"{d['name']}{d['spec']}" if d.get("spec") else d["name"]
            for d in ast_result.get("python_dependencies", [])
        ]
        + [f"{k}:{v}" for k, v in ast_result.get("js_dependencies", {}).items()]
        + [f"{d['name']}@{d.get('version', '')}".rstrip("@") for d in ast_result.get("go_dependencies", [])]
        + [d["name"] for d in ast_result.get("java_dependencies", [])]
    )

    migration_files = [
        p for p in tree_paths
        if "alembic/versions/" in p.replace("\\", "/") or "/migrations/" in p.replace("\\", "/")
    ]

    return {
        "endpoints": endpoints,
        "schemas": schemas,
        "db_engines": ast_result.get("db_engines", []),
        "decisions": decisions[:16],
        "dependencies": dependencies[:80],
        "migration_files": migration_files[:20],
        "functions": ast_result.get("functions", []),
        "classes": ast_result.get("classes", []),
        "todos": ast_result.get("todos", []),
        "bare_excepts": ast_result.get("bare_excepts", []),
        "incomplete_stubs": ast_result.get("incomplete_stubs", []),
        "env_vars": ast_result.get("env_vars", []),
        "env_example_keys": ast_result.get("env_example_keys", []),
        "file_test_coverage": ast_result.get("file_test_coverage", {}),
        "total_test_definitions": ast_result.get("total_test_definitions", 0),
        "analyzed_files_count": ast_result.get("analyzed_files_count", 0),
        "analyzed_languages": ast_result.get("analyzed_languages", []),
        "unsupported_files_count": ast_result.get("unsupported_files_count", 0),
        "architecture_layers": ast_result.get("architecture_layers", []),
        "components": ast_result.get("components", []),
        "module_dependencies": ast_result.get("module_dependencies", []),
        "ml_models": ast_result.get("ml_models", []),
        "datasets": ast_result.get("datasets", []),
        "deployments": ast_result.get("deployments", []),
        "file_summaries": ast_result.get("file_summaries", []),
        "security_indicators": ast_result.get("security_indicators", []),
        "auth_mechanisms": ast_result.get("auth_mechanisms", []),
        "communication_patterns": ast_result.get("communication_patterns", []),
        "manifest_files": ast_result.get("manifest_files", []),
    }


def _build_repo_architecture_markdown(
    owner: str,
    repo: str,
    branch: str,
    code_inventory: Dict[str, Any],
    commits_total: int,
    pulls_total: int,
) -> str:
    """Synthesizes an evidence-grounded architectural summary markdown document for hybrid RAG."""
    lines: List[str] = [
        f"# Repository Architecture & Technical Intelligence: {owner}/{repo} (branch: {branch})",
        f"Commits synchronized: {commits_total} | Pull Requests: {pulls_total}",
        f"Analyzed languages: {', '.join(code_inventory.get('analyzed_languages') or []) or 'Unknown'}",
    ]
    layers = code_inventory.get("architecture_layers") or []
    if layers:
        lines.append("\n## Architecture Layers")
        for lyr in layers:
            lines.append(f"- {lyr}")

    comps = code_inventory.get("components") or []
    if comps:
        lines.append("\n## System Components")
        for c in comps:
            c_files = ", ".join((c.get("files") or [])[:6])
            lines.append(f"- {c.get('name')}: {c.get('description')} (Files: {c_files})")

    decs = code_inventory.get("decisions") or []
    if decs:
        lines.append("\n## Architectural Decisions")
        for d in decs:
            conf = d.get("confidence_status") or "INFERRED"
            ref = d.get("source_reference") or "repository sources"
            lines.append(f"- [{conf}] {d.get('title')}: {d.get('description')} (Reasoning: {d.get('reasoning', '')} | Source: {ref})")

    eps = code_inventory.get("endpoints") or []
    if eps:
        lines.append(f"\n## API Endpoints ({len(eps)})")
        for ep in eps[:25]:
            lines.append(f"- {ep.get('method')} {ep.get('path')} -> {ep.get('handler')} ({ep.get('file_path')}:{ep.get('line_number')})")

    schemas = code_inventory.get("schemas") or []
    engines = code_inventory.get("db_engines") or []
    lines.append("\n## Database & Persistence")
    if schemas or engines:
        lines.append(f"Engines: {', '.join(engines) or 'Detected ORM'} | Tables/Models: {', '.join(s.get('table_name', '') for s in schemas[:15])}")
    else:
        lines.append("No ORM models, SQL DDL tables, or database drivers detected in analyzed repository sources.")

    deps = code_inventory.get("dependencies") or []
    if deps:
        lines.append(f"\n## Dependencies\n{', '.join(deps[:30])}")

    sec = code_inventory.get("security_indicators") or []
    if sec:
        lines.append("\n## Security & Technical Debt Indicators")
        for s in sec[:10]:
            lines.append(f"- [{s.get('severity', 'medium').upper()}] {s.get('summary')}")

    return "\n".join(lines)


class GitHubService:
    """
    Genuine GitHub REST API repository ingestion with contributor discovery,
    pagination, rate-limit handling, idempotent sync, and demo-only fallback isolation.
    """

    def __init__(
        self,
        token: Optional[str] = None,
        *,
        token_refresher: Optional[Callable[[], Optional[str]]] = None,
        auth_method: Optional[str] = None,
        installation_db_id: Optional[int] = None,
    ):
        explicit_tok = (token or "").strip()
        allow_env_fallback = os.environ.get("ALLOW_GLOBAL_GITHUB_TOKEN_FALLBACK", "false").lower() == "true"
        env_tok = os.environ.get("GITHUB_TOKEN", "").strip() if allow_env_fallback else ""
        self.token = (explicit_tok or env_tok) or None
        self.token_refresher = token_refresher
        self.installation_db_id = installation_db_id
        self.auth_method = auth_method or ("pat" if self.token else "public")
        self.headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "Continuum-AI-Handover-Platform",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            self.headers["Authorization"] = f"Bearer {self.token}"

    def _raise_for_github_status(self, res: httpx.Response, context: str) -> None:
        remaining = res.headers.get("X-RateLimit-Remaining")
        reset_at = _format_reset_timestamp(res.headers.get("X-RateLimit-Reset"))
        retry_after = res.headers.get("Retry-After")
        body_low = (res.text or "").lower()
        is_secondary_limit = "secondary rate limit" in body_low or "abuse" in body_low

        if res.status_code == 401:
            msg = (
                "GitHub App installation token expired or was rejected (HTTP 401). Reconnect GitHub or re-run sync."
                if self.auth_method == "github_app"
                else "GitHub authentication failed (HTTP 401). Please connect via GitHub App or provide a valid GitHub access token."
            )
            raise GitHubSyncError(msg, status_code=401)
        if res.status_code == 429 or (res.status_code == 403 and (remaining == "0" or is_secondary_limit or retry_after)):
            reset_note = f" Rate limit resets around {reset_at}." if reset_at else (f" Retry after ~{retry_after}s." if retry_after else "")
            hint = "Re-sync after quota reset." if self.auth_method == "github_app" else "Connect via GitHub App for higher 5,000 req/hr authenticated rate limits."
            kind = "secondary rate limit" if is_secondary_limit else "API rate limit"
            raise GitHubSyncError(
                f"GitHub {kind} exceeded while {context}.{reset_note} {hint}",
                status_code=429,
                is_rate_limit=True,
                reset_at=reset_at,
            )
        if res.status_code == 403:
            raise GitHubSyncError(
                f"GitHub access forbidden (HTTP 403) while {context}. Repository may require installation authorization or updated permissions.",
                status_code=403,
            )
        if res.status_code == 404:
            raise GitHubSyncError(
                f"GitHub resource not found (HTTP 404) while {context}. Verify repository owner, name, branch, and App installation permissions.",
                status_code=404,
            )
        if res.status_code >= 400:
            raise GitHubSyncError(
                f"GitHub API returned HTTP {res.status_code} while {context}.",
                status_code=502,
            )

    def _get_json(self, client: httpx.Client, url: str, context: str) -> Tuple[Any, httpx.Response]:
        last_exc: Optional[Exception] = None
        token_refreshed = False
        for attempt in range(3):
            try:
                res = client.get(url, headers=self.headers)
            except httpx.RequestError as exc:
                last_exc = exc
                if attempt < 2:
                    time.sleep(0.35 * (attempt + 1))
                    continue
                raise GitHubSyncError(
                    f"Network error connecting to GitHub while {context}: {type(exc).__name__}",
                    status_code=502,
                ) from exc

            if res.status_code == 401 and self.token_refresher and not token_refreshed:
                fresh_token = self.token_refresher()
                token_refreshed = True
                if fresh_token:
                    self.token = fresh_token
                    self.headers["Authorization"] = f"Bearer {fresh_token}"
                    continue

            retry_after_raw = res.headers.get("Retry-After")
            if res.status_code in (403, 429) and retry_after_raw and retry_after_raw.isdigit():
                wait_sec = int(retry_after_raw)
                if 0 < wait_sec <= 3 and attempt < 2:
                    time.sleep(wait_sec)
                    continue

            if res.status_code in (500, 502, 503, 504) and attempt < 2:
                time.sleep(0.35 * (attempt + 1))
                continue
            self._raise_for_github_status(res, context)
            return res.json(), res
        raise GitHubSyncError(
            f"Network error connecting to GitHub while {context}: {type(last_exc).__name__ if last_exc else 'RequestError'}",
            status_code=502,
        )

    def _get_paginated(
        self,
        client: httpx.Client,
        url: str,
        context: str,
        max_pages: int = 10,
    ) -> Tuple[List[Dict[str, Any]], Optional[int], Optional[str]]:
        items: List[Dict[str, Any]] = []
        next_url: Optional[str] = url
        remaining: Optional[int] = None
        reset_at: Optional[str] = None
        pages = 0

        while next_url and pages < max_pages:
            pages += 1
            data, res = self._get_json(client, next_url, context)
            rem_hdr = res.headers.get("X-RateLimit-Remaining")
            if rem_hdr is not None and rem_hdr.isdigit():
                remaining = int(rem_hdr)
            reset_at = _format_reset_timestamp(res.headers.get("X-RateLimit-Reset")) or reset_at
            if isinstance(data, list):
                items.extend(data)
            else:
                break
            next_url = _parse_next_link(res.headers.get("Link"))

        return items, remaining, reset_at

    def _fetch_file_text(
        self,
        client: httpx.Client,
        owner: str,
        repo: str,
        branch: str,
        path: str,
        is_private: bool,
        remaining_budget: Optional[int],
    ) -> Optional[str]:
        encoded_path = "/".join(quote(seg, safe="") for seg in path.split("/"))
        max_fetch_bytes = 350_000 if path.lower().endswith((".py", ".ts", ".tsx", ".js", ".jsx", ".sql")) else 85_000
        if not is_private:
            raw_url = f"https://raw.githubusercontent.com/{owner}/{repo}/{quote(branch, safe='')}/{encoded_path}"
            try:
                res = client.get(raw_url, headers={"User-Agent": "Continuum-AI-Handover-Platform"})
                if res.status_code == 200 and len(res.content) <= max_fetch_bytes:
                    return res.text
            except httpx.RequestError:
                pass

        if remaining_budget is not None and remaining_budget <= 8:
            return None

        api_url = f"https://api.github.com/repos/{owner}/{repo}/contents/{encoded_path}?ref={quote(branch, safe='')}"
        try:
            res = client.get(api_url, headers=self.headers)
            if res.status_code == 200:
                payload = res.json()
                encoded = payload.get("content")
                if encoded and payload.get("encoding") == "base64":
                    raw_bytes = base64.b64decode(encoded)
                    if len(raw_bytes) <= max_fetch_bytes:
                        return raw_bytes.decode("utf-8", errors="replace")
        except Exception:
            return None
        return None

    async def fetch_repo_metadata(self, owner: str, repo: str) -> Dict[str, Any]:
        """Fetch repository details from GitHub REST API."""
        url = f"https://api.github.com/repos/{owner}/{repo}"
        async with httpx.AsyncClient(timeout=15.0) as client:
            res = await client.get(url, headers=self.headers)
            if res.status_code == 200:
                return res.json()
            self._raise_for_github_status(res, "fetching repository metadata")
        return {}

    async def fetch_commits(self, owner: str, repo: str, branch: str = "main", limit: int = 100) -> List[Dict[str, Any]]:
        """Fetch paginated commits from repository."""
        per_page = min(max(limit, 1), 100)
        url = f"https://api.github.com/repos/{owner}/{repo}/commits?sha={quote(branch, safe='')}&per_page={per_page}"
        results: List[Dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=15.0) as client:
            next_url: Optional[str] = url
            while next_url and len(results) < limit:
                res = await client.get(next_url, headers=self.headers)
                if res.status_code != 200:
                    self._raise_for_github_status(res, "fetching commits")
                for c in res.json():
                    commit_obj = c.get("commit", {}) or {}
                    author_meta = commit_obj.get("author", {}) or {}
                    gh_author = c.get("author") or {}
                    results.append({
                        "commit_hash": c.get("sha", ""),
                        "message": commit_obj.get("message", ""),
                        "author_name": author_meta.get("name") or gh_author.get("login") or "Unknown",
                        "author_login": gh_author.get("login"),
                        "author_email": author_meta.get("email"),
                        "timestamp": author_meta.get("date", ""),
                        "source_url": c.get("html_url", ""),
                        "is_merged": True,
                        "branch": branch,
                    })
                next_url = _parse_next_link(res.headers.get("Link"))
        return results[:limit]

    async def fetch_pull_requests(self, owner: str, repo: str) -> List[Dict[str, Any]]:
        """Fetch pull requests from repository."""
        url = f"https://api.github.com/repos/{owner}/{repo}/pulls?state=all&per_page=100"
        results: List[Dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=15.0) as client:
            next_url: Optional[str] = url
            while next_url:
                res = await client.get(next_url, headers=self.headers)
                if res.status_code != 200:
                    self._raise_for_github_status(res, "fetching pull requests")
                for p in res.json():
                    results.append({
                        "pr_number": p.get("number", 0),
                        "title": p.get("title", ""),
                        "description": p.get("body", "") or "",
                        "author_name": (p.get("user") or {}).get("login") or "Unknown",
                        "source_branch": (p.get("head") or {}).get("ref", ""),
                        "target_branch": (p.get("base") or {}).get("ref", "main"),
                        "is_merged": p.get("merged_at") is not None,
                        "open_review_comments": p.get("comments", 0) or 0,
                        "timestamp": p.get("created_at", ""),
                        "source_url": p.get("html_url", ""),
                    })
                next_url = _parse_next_link(res.headers.get("Link"))
        return results

    def _resolve_or_create_contributors(
        self,
        db: Session,
        project_id: int,
        contributor_profiles: Dict[str, Dict[str, Any]],
        existing_employee_mapping: Optional[Dict[str, int]] = None,
    ) -> Dict[str, int]:
        """
        Matches or creates project-scoped EmployeeProfile records for discovered GitHub
        contributors without duplicates and without granting application login access.
        Returns lookup dictionary mapping login, email, and display name (lowercase) -> employee_id.
        """
        existing_emps = db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project_id).all()
        by_code: Dict[str, EmployeeProfile] = {}
        by_name: Dict[str, EmployeeProfile] = {}
        lookup: Dict[str, int] = {}

        for emp in existing_emps:
            if emp.employee_id_code:
                by_code[emp.employee_id_code.strip().lower()] = emp
                lookup[emp.employee_id_code.strip().lower()] = emp.id
            if emp.name:
                by_name[emp.name.strip().lower()] = emp
                lookup[emp.name.strip().lower()] = emp.id

        if existing_employee_mapping:
            for k, v in existing_employee_mapping.items():
                if k:
                    lookup[k.strip().lower()] = v

        for canonical_key, info in contributor_profiles.items():
            login = (info.get("login") or "").strip()
            display_name = (info.get("display_name") or login or "Repository Contributor").strip()[:100]
            code = f"gh:{login[:46]}" if login else f"gh:{_slug_identifier(display_name)[:46]}"
            code_low = code.lower()

            emp = by_code.get(code_low)
            if not emp and display_name:
                emp = by_name.get(display_name.lower())
            if not emp and login:
                emp = by_name.get(login.lower())

            commit_count = info.get("commit_count", 0)
            pr_count = info.get("pr_count", 0)
            top_modules = info.get("modules") or []
            last_date = info.get("last_activity")
            first_date = info.get("first_activity")
            summary_parts = [f"GitHub contributor ({commit_count} synced commits, {pr_count} PRs)."]
            if top_modules:
                summary_parts.append(f"Primary modules: {', '.join(top_modules[:5])}.")
            if login:
                summary_parts.append(f"GitHub handle: @{login}.")
            summary_text = " ".join(summary_parts)

            if not emp:
                role_label = (
                    f"{top_modules[0]} Contributor" if top_modules else "Repository Contributor"
                )[:100]
                emp = EmployeeProfile(
                    project_id=project_id,
                    user_id=None,  # Never auto-grant application login/project access
                    name=display_name,
                    employee_id_code=code,
                    role_title=role_label,
                    department="Engineering",
                    responsibilities=top_modules[:6],
                    date_joined=first_date,
                    handover_status=HandoverLifecycleStatus.ACTIVE.value,
                    last_activity_date=last_date,
                    contribution_summary=summary_text,
                )
                db.add(emp)
                db.flush()
                by_code[code_low] = emp
                by_name[display_name.lower()] = emp
            else:
                if not emp.employee_id_code and login:
                    emp.employee_id_code = code
                    by_code[code_low] = emp
                # Upgrade placeholder login-only display name when full git author name is discovered
                if login and emp.name.lower() == login.lower() and display_name.lower() != login.lower():
                    emp.name = display_name
                    by_name[display_name.lower()] = emp
                if top_modules and not emp.responsibilities:
                    emp.responsibilities = top_modules[:6]
                elif top_modules and isinstance(emp.responsibilities, list):
                    merged = list(dict.fromkeys([*emp.responsibilities, *top_modules]))[:8]
                    emp.responsibilities = merged
                if last_date:
                    emp.last_activity_date = last_date
                if first_date and not emp.date_joined:
                    emp.date_joined = first_date
                if commit_count > 0 or pr_count > 0:
                    emp.contribution_summary = summary_text

            lookup[canonical_key] = emp.id
            lookup[code_low] = emp.id
            lookup[display_name.lower()] = emp.id
            if login:
                lookup[login.lower()] = emp.id
            for alias in info.get("aliases", set()):
                if alias:
                    lookup[alias.lower()] = emp.id

        return lookup

    def _index_repository_documents(
        self,
        db: Session,
        project_id: int,
        uploader_id: int,
        files_content: Dict[str, str],
    ) -> int:
        """
        Idempotently stores fetched README, markdown, and key source files into Document/DocumentChunk
        and vector_store (compatible with Render LOW_MEMORY_MODE).
        """
        docs_indexed = 0
        for path, text in files_content.items():
            if not text or not text.strip():
                continue
            doc_filename = f"[GitHub] {path}"[:255]
            content_bytes = len(text.encode("utf-8"))
            existing_doc = (
                db.query(Document)
                .filter(Document.project_id == project_id, Document.filename == doc_filename)
                .first()
            )
            if existing_doc and existing_doc.file_size == content_bytes and existing_doc.processing_status == DocumentStatus.PROCESSED.value:
                docs_indexed += 1
                continue

            if existing_doc:
                db.query(DocumentChunk).filter(DocumentChunk.document_id == existing_doc.id).delete()
                doc = existing_doc
                doc.file_size = content_bytes
                doc.processing_status = DocumentStatus.PROCESSED.value
            else:
                ext = path.rsplit(".", 1)[-1].lower()[:20] if "." in path else "txt"
                doc = Document(
                    project_id=project_id,
                    uploaded_by=uploader_id,
                    filename=doc_filename,
                    file_type=ext,
                    file_size=content_bytes,
                    storage_path=f"github://{path}"[:500],
                    processing_status=DocumentStatus.PROCESSED.value,
                )
                db.add(doc)
                db.flush()

            pages = [{"page_number": 1, "text": text[:45_000], "section_title": path}]
            chunks_raw = chunk_document_pages(pages, chunk_size=650, chunk_overlap=100)
            vector_payload: List[Dict[str, Any]] = []
            for idx, ch in enumerate(chunks_raw):
                chunk_rec = DocumentChunk(
                    document_id=doc.id,
                    project_id=project_id,
                    chunk_index=idx,
                    page_number=1,
                    section_title=path[:255],
                    extracted_text=ch["text"],
                    token_count=len(ch["text"].split()),
                )
                db.add(chunk_rec)
                vector_payload.append({
                    "id": f"proj_{project_id}_ghdoc_{doc.id}_chunk_{idx}",
                    "text": ch["text"],
                    "document_id": doc.id,
                    "filename": doc_filename,
                    "page_number": 1,
                    "chunk_index": idx,
                })
            try:
                vector_store.add_chunks(project_id=project_id, chunks=vector_payload)
            except Exception as exc:
                logger.warning("Vector store indexing notice for %s: %s", doc_filename, type(exc).__name__)
            docs_indexed += 1

        return docs_indexed

    def _remove_deleted_repository_documents(
        self,
        db: Session,
        project_id: int,
        deleted_paths: List[str],
    ) -> int:
        if not deleted_paths:
            return 0
        storage_targets = [f"github://{p}"[:500] for p in deleted_paths if p and p != "__repo_architecture_intelligence.md"]
        if not storage_targets:
            return 0
        stale_docs = (
            db.query(Document)
            .filter(Document.project_id == project_id, Document.storage_path.in_(storage_targets))
            .all()
        )
        removed = 0
        for doc in stale_docs:
            try:
                vector_store.delete_document_chunks(project_id, doc.id)
            except Exception:
                pass
            db.query(DocumentChunk).filter(DocumentChunk.document_id == doc.id).delete(synchronize_session=False)
            db.delete(doc)
            removed += 1
        return removed

    def sync_repository_to_db(
        self,
        project_id: int,
        owner: str,
        repo: str,
        db: Session,
        employee_mapping: Optional[Dict[str, int]] = None,
        branch: Optional[str] = None,
        user_id: Optional[int] = None,
        allow_synthetic_demo: bool = False,
        installation_db_id: Optional[int] = None,
        auth_method: Optional[str] = None,
        incremental: bool = False,
        changed_paths_hint: Optional[List[str]] = None,
        removed_paths_hint: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Synchronize real GitHub repository metadata, branches, contributors, paginated commits,
        available file diffs, PRs, issues, and lightweight docs/code into project-scoped tables.
        """
        project = db.query(Project).filter(Project.id == project_id).first()
        if not project:
            raise GitHubSyncError(f"Project {project_id} not found.", status_code=404)

        is_demo_repo_fallback = bool(
            allow_synthetic_demo
            and project.is_demo
            and owner == "continuum-campus"
            and repo == "smart-campus-core"
        )
        if is_demo_repo_fallback:
            return self._sync_synthetic_demo(project_id, owner, repo, db, employee_mapping or {})

        # Match existing SourceConnection for this specific owner/repo (enables multi-repo projects)
        conn = db.query(SourceConnection).filter(
            SourceConnection.project_id == project_id,
            SourceConnection.source_type == "github",
            SourceConnection.connection_name == f"{owner}/{repo}",
        ).first()
        if not conn:
            # Backward compatibility: reuse empty/placeholder connection if none matches by name
            existing_gh = db.query(SourceConnection).filter(
                SourceConnection.project_id == project_id,
                SourceConnection.source_type == "github",
            ).all()
            for cand in existing_gh:
                if not cand.repository_url or cand.connection_name.lower() == f"{owner}/{repo}".lower():
                    conn = cand
                    break

        requested_branch = (branch or (conn.branch if conn else None) or "").strip() or None
        repo_url = f"https://github.com/{owner}/{repo}"
        effective_auth_method = auth_method or self.auth_method or (conn.auth_method if conn else None) or ("pat" if self.token else "public")
        effective_inst_id = installation_db_id if installation_db_id is not None else (self.installation_db_id if self.installation_db_id is not None else (conn.installation_id if conn else None))
        if effective_auth_method == "github_app":
            token_preview = "GITHUB_APP"
        elif self.token:
            token_preview = f"***{self.token[-4:]}" if len(self.token) >= 4 else "***"
        else:
            token_preview = "PUBLIC_NO_TOKEN"

        if not conn:
            conn = SourceConnection(
                project_id=project_id,
                source_type="github",
                connection_name=f"{owner}/{repo}",
                repository_url=repo_url,
                branch=requested_branch or "main",
                auth_token_preview=token_preview,
                installation_id=effective_inst_id,
                auth_method=effective_auth_method,
                sync_status="fetching_metadata",
                metadata_json={"owner": owner, "repo": repo},
            )
            db.add(conn)
            db.flush()
        else:
            conn.connection_name = f"{owner}/{repo}"
            conn.repository_url = repo_url
            conn.auth_token_preview = token_preview
            conn.auth_method = effective_auth_method
            if effective_inst_id is not None:
                conn.installation_id = effective_inst_id
            conn.sync_status = "fetching_metadata"
            db.flush()

        rate_limit_limit: Optional[int] = None
        rate_remaining: Optional[int] = None
        rate_reset: Optional[str] = None
        sync_warnings: List[str] = []
        tags_raw: List[Dict[str, Any]] = []
        releases_raw: List[Dict[str, Any]] = []

        since_iso: Optional[str] = None
        if incremental and conn and conn.last_synced_at and conn.branch == (requested_branch or conn.branch):
            last_dt = conn.last_synced_at
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            since_dt = last_dt.astimezone(timezone.utc) - timedelta(minutes=5)
            since_iso = since_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

        try:
            with httpx.Client(timeout=15.0, follow_redirects=False) as client:
                repo_meta, meta_res = self._get_json(
                    client, f"https://api.github.com/repos/{owner}/{repo}", "fetching repository metadata"
                )
                lim_hdr = meta_res.headers.get("X-RateLimit-Limit")
                if lim_hdr and lim_hdr.isdigit():
                    rate_limit_limit = int(lim_hdr)
                rem_hdr = meta_res.headers.get("X-RateLimit-Remaining")
                if rem_hdr and rem_hdr.isdigit():
                    rate_remaining = int(rem_hdr)
                rate_reset = _format_reset_timestamp(meta_res.headers.get("X-RateLimit-Reset"))

                default_branch = repo_meta.get("default_branch") or "main"
                target_branch = requested_branch or default_branch
                is_private = bool(repo_meta.get("private"))

                branches_raw, r1, rs1 = self._get_paginated(
                    client,
                    f"https://api.github.com/repos/{owner}/{repo}/branches?per_page=100",
                    "listing repository branches",
                    max_pages=5,
                )
                rate_remaining = r1 if r1 is not None else rate_remaining
                rate_reset = rs1 or rate_reset
                branch_names = [b.get("name") for b in branches_raw if b.get("name")]

                if rate_remaining is None or rate_remaining > 8:
                    try:
                        tags_raw, rt, _ = self._get_paginated(
                            client,
                            f"https://api.github.com/repos/{owner}/{repo}/tags?per_page=100",
                            "listing repository tags",
                            max_pages=2,
                        )
                        rate_remaining = rt if rt is not None else rate_remaining
                    except GitHubSyncError:
                        tags_raw = []
                if rate_remaining is None or rate_remaining > 8:
                    try:
                        releases_json, rrel = self._get_json(
                            client,
                            f"https://api.github.com/repos/{owner}/{repo}/releases?per_page=20",
                            "listing repository releases",
                        )
                        if isinstance(releases_json, list):
                            releases_raw = releases_json
                        if rrel.headers.get("X-RateLimit-Remaining", "").isdigit():
                            rate_remaining = int(rrel.headers["X-RateLimit-Remaining"])
                    except GitHubSyncError:
                        releases_raw = []

                conn.sync_status = "importing_contributors"
                db.flush()
                contributors_raw, r2, rs2 = self._get_paginated(
                    client,
                    f"https://api.github.com/repos/{owner}/{repo}/contributors?per_page=100",
                    "discovering repository contributors",
                    max_pages=5,
                )
                rate_remaining = r2 if r2 is not None else rate_remaining
                rate_reset = rs2 or rate_reset

                conn.sync_status = "importing_commits"
                db.flush()
                commits_base_url = f"https://api.github.com/repos/{owner}/{repo}/commits?sha={quote(target_branch, safe='')}&per_page=100"
                if since_iso:
                    commits_base_url += f"&since={quote(since_iso, safe='')}"
                try:
                    commits_raw, r3, rs3 = self._get_paginated(
                        client,
                        commits_base_url,
                        f"fetching commits for branch '{target_branch}'",
                        max_pages=2 if since_iso else 10,
                    )
                except GitHubSyncError as commit_err:
                    if commit_err.status_code == 404 and target_branch != default_branch and not requested_branch:
                        target_branch = default_branch
                        commits_fallback_url = f"https://api.github.com/repos/{owner}/{repo}/commits?sha={quote(target_branch, safe='')}&per_page=100"
                        if since_iso:
                            commits_fallback_url += f"&since={quote(since_iso, safe='')}"
                        commits_raw, r3, rs3 = self._get_paginated(
                            client,
                            commits_fallback_url,
                            f"fetching commits for branch '{target_branch}'",
                            max_pages=2 if since_iso else 10,
                        )
                    else:
                        raise
                rate_remaining = r3 if r3 is not None else rate_remaining
                rate_reset = rs3 or rate_reset

                conn.sync_status = "importing_pull_requests"
                db.flush()
                pulls_url = (
                    f"https://api.github.com/repos/{owner}/{repo}/pulls?state=all&sort=updated&direction=desc&per_page=30"
                    if since_iso
                    else f"https://api.github.com/repos/{owner}/{repo}/pulls?state=all&per_page=100"
                )
                pulls_raw, r4, rs4 = self._get_paginated(
                    client,
                    pulls_url,
                    "fetching pull requests",
                    max_pages=1 if since_iso else 5,
                )
                rate_remaining = r4 if r4 is not None else rate_remaining
                rate_reset = rs4 or rate_reset

                conn.sync_status = "importing_issues"
                db.flush()
                issues_url = f"https://api.github.com/repos/{owner}/{repo}/issues?state=all&per_page=100"
                if since_iso:
                    issues_url += f"&since={quote(since_iso, safe='')}"
                issues_and_prs_raw, r5, rs5 = self._get_paginated(
                    client,
                    issues_url,
                    "fetching repository issues",
                    max_pages=2 if since_iso else 5,
                )
                rate_remaining = r5 if r5 is not None else rate_remaining
                rate_reset = rs5 or rate_reset
                issues_raw = [it for it in issues_and_prs_raw if "pull_request" not in it]

                # Fetch repository tree in a single API call
                conn.sync_status = "analyzing_source_files"
                db.flush()
                tree_blobs: List[Dict[str, Any]] = []
                try:
                    tree_json, tree_res = self._get_json(
                        client,
                        f"https://api.github.com/repos/{owner}/{repo}/git/trees/{quote(target_branch, safe='')}?recursive=1",
                        "scanning repository file tree",
                    )
                    rem_hdr = tree_res.headers.get("X-RateLimit-Remaining")
                    if rem_hdr and rem_hdr.isdigit():
                        rate_remaining = int(rem_hdr)
                    tree_blobs = tree_json.get("tree") or []
                except GitHubSyncError as tree_err:
                    if tree_err.is_rate_limit:
                        sync_warnings.append("Rate limit reached before repository file tree scan.")
                    else:
                        sync_warnings.append(f"Tree scan partial: {tree_err.detail}")

                tree_paths = [e["path"] for e in tree_blobs if e.get("type") == "blob" and e.get("path")]

                # Rate-limit-aware PR details (files + reviews + comments)
                pr_details_map: Dict[int, Dict[str, Any]] = {}
                max_pr_details = 40 if self.token else 10
                for pr in pulls_raw[:max_pr_details]:
                    if rate_remaining is not None and rate_remaining <= 10:
                        sync_warnings.append("PR detail sync paused early to preserve GitHub API rate limit.")
                        break
                    pr_num = pr.get("number")
                    if not pr_num:
                        continue
                    pr_files: List[str] = []
                    review_snippets: List[str] = []
                    try:
                        files_data, fres = self._get_json(
                            client,
                            f"https://api.github.com/repos/{owner}/{repo}/pulls/{pr_num}/files?per_page=100",
                            f"fetching files for PR #{pr_num}",
                        )
                        if fres.headers.get("X-RateLimit-Remaining", "").isdigit():
                            rate_remaining = int(fres.headers["X-RateLimit-Remaining"])
                        pr_files = [f.get("filename") for f in files_data if f.get("filename")]

                        rev_data, rres = self._get_json(
                            client,
                            f"https://api.github.com/repos/{owner}/{repo}/pulls/{pr_num}/reviews?per_page=100",
                            f"fetching reviews for PR #{pr_num}",
                        )
                        if rres.headers.get("X-RateLimit-Remaining", "").isdigit():
                            rate_remaining = int(rres.headers["X-RateLimit-Remaining"])
                        for rv in rev_data:
                            rv_user = (rv.get("user") or {}).get("login", "Reviewer")
                            rv_state = rv.get("state", "")
                            rv_body = (rv.get("body") or "").strip()
                            if rv_state or rv_body:
                                review_snippets.append(f"{rv_user} ({rv_state}): {rv_body}" if rv_body else f"{rv_user}: {rv_state}")
                    except GitHubSyncError as pr_err:
                        if pr_err.is_rate_limit:
                            sync_warnings.append("GitHub rate limit reached while fetching PR discussion details.")
                            break
                    pr_details_map[pr_num] = {
                        "files": pr_files,
                        "review_notes": " | ".join(review_snippets)[:1000],
                    }

                # Check existing commits to avoid re-fetching diffs already stored
                existing_commits_by_hash: Dict[str, CommitRecord] = {}
                for rec in db.query(CommitRecord).filter(CommitRecord.project_id == project_id).all():
                    existing_commits_by_hash[rec.commit_hash.lower()] = rec

                # Fetch individual commit changed_files/insertions/deletions within dynamic rate-limit budget.
                # Cache inspected commit SHAs (including 0-file commits) for resumable incremental coverage.
                existing_meta = dict(conn.metadata_json or {})
                inspected_diff_shas: set = {
                    str(s).lower() for s in (existing_meta.get("inspected_diff_shas") or []) if s
                }
                for rec_sha, rec_obj in existing_commits_by_hash.items():
                    if rec_obj.changed_files:
                        inspected_diff_shas.add(rec_sha.lower())

                commit_diff_map: Dict[str, Dict[str, Any]] = {}
                reserve_remaining = 10
                if rate_remaining is not None:
                    if self.token:
                        max_diff_budget = max(25, min(120, int(rate_remaining) - reserve_remaining))
                    else:
                        max_diff_budget = max(8, min(35, int(rate_remaining) - reserve_remaining))
                else:
                    max_diff_budget = 60 if self.token else 25
                diffs_fetched = 0
                commits_needing_diffs_raw = [
                    c for c in commits_raw
                    if (
                        c.get("sha", "").lower() not in inspected_diff_shas
                        and c.get("sha", "")[:8].lower() not in inspected_diff_shas
                    )
                ]
                # Round-robin across contributors so every contributor gets diff coverage within budget
                author_buckets: Dict[str, List[Dict[str, Any]]] = {}
                for c in commits_needing_diffs_raw:
                    c_auth = ((c.get("author") or {}).get("login") or ((c.get("commit") or {}).get("author") or {}).get("name") or "unknown").lower()
                    author_buckets.setdefault(c_auth, []).append(c)
                commits_needing_diffs: List[Dict[str, Any]] = []
                bucket_lists = list(author_buckets.values())
                max_bucket_len = max((len(b) for b in bucket_lists), default=0)
                for b_idx in range(max_bucket_len):
                    for bucket in bucket_lists:
                        if b_idx < len(bucket):
                            commits_needing_diffs.append(bucket[b_idx])

                for c in commits_needing_diffs:
                    if diffs_fetched >= max_diff_budget:
                        if len(commits_needing_diffs) > max_diff_budget:
                            remaining_diffs = len(commits_needing_diffs) - diffs_fetched
                            sync_warnings.append(
                                f"Inspected file diffs for {diffs_fetched}/{len(commits_needing_diffs)} remaining commits to stay within GitHub API limits; re-sync or connect a GitHub token to continue with the remaining {remaining_diffs} commit(s)."
                            )
                        break
                    if rate_remaining is not None and rate_remaining <= reserve_remaining:
                        sync_warnings.append(
                            f"Diff inspection paused at {diffs_fetched}/{len(commits_needing_diffs)} remaining commits (GitHub API rate limit remaining: {rate_remaining}). Re-sync once quota resets."
                        )
                        break
                    sha = c.get("sha", "")
                    if not sha:
                        continue
                    try:
                        detail_json, dres = self._get_json(
                            client,
                            f"https://api.github.com/repos/{owner}/{repo}/commits/{sha}",
                            f"fetching diff for commit {sha[:8]}",
                        )
                        if dres.headers.get("X-RateLimit-Remaining", "").isdigit():
                            rate_remaining = int(dres.headers["X-RateLimit-Remaining"])
                        files = detail_json.get("files") or []
                        stats = detail_json.get("stats") or {}
                        commit_diff_map[sha.lower()] = {
                            "changed_files": [f.get("filename") for f in files if f.get("filename")][:50],
                            "insertions": int(stats.get("additions") or 0),
                            "deletions": int(stats.get("deletions") or 0),
                        }
                        inspected_diff_shas.add(sha.lower())
                        inspected_diff_shas.add(sha[:8].lower())
                        diffs_fetched += 1
                    except GitHubSyncError as diff_err:
                        if diff_err.is_rate_limit:
                            sync_warnings.append("Rate limit reached while fetching individual commit diffs; run sync again later to resume.")
                            break

                # Fetch lightweight documentation + source files for code intelligence & RAG
                # On incremental webhook/re-sync runs, prioritize only changed paths when prior AST inventory exists
                conn.sync_status = "indexing_evidence"
                db.flush()
                doc_paths, code_paths = _select_candidate_files_for_indexing(tree_blobs)
                all_candidates = [*doc_paths, *code_paths]
                prior_inventory = (conn.metadata_json or {}).get("code_inventory") if conn else None
                incremental_paths: Optional[List[str]] = None
                if since_iso and isinstance(prior_inventory, dict) and prior_inventory:
                    changed_set = {str(p).strip() for p in (changed_paths_hint or []) if p}
                    for d_item in commit_diff_map.values():
                        for cf in d_item.get("changed_files") or []:
                            if cf:
                                changed_set.add(str(cf).strip())
                    if changed_set:
                        candidate_lookup = set(all_candidates)
                        incremental_paths = [p for p in changed_set if p in candidate_lookup or p.lower().endswith((".py", ".ts", ".tsx", ".js", ".jsx", ".md", ".sql", ".go", ".java"))]
                    elif not commits_raw:
                        incremental_paths = []

                files_to_fetch = incremental_paths if incremental_paths is not None else all_candidates
                files_content: Dict[str, str] = {}
                for path in files_to_fetch[:75]:
                    text = self._fetch_file_text(client, owner, repo, target_branch, path, is_private, rate_remaining)
                    if text is not None:
                        files_content[path] = text

        except GitHubSyncError as sync_err:
            if sync_err.is_rate_limit:
                conn.sync_status = "rate_limited"
            elif sync_err.status_code in (401, 403):
                conn.sync_status = "auth_failed"
            else:
                conn.sync_status = "failed"
            conn.metadata_json = {
                **(conn.metadata_json or {}),
                "owner": owner,
                "repo": repo,
                "branch": requested_branch or conn.branch,
                "last_error": sync_err.detail,
                "rate_limit_remaining": rate_remaining,
                "rate_limit_reset": rate_reset,
            }
            db.commit()
            raise
        except Exception as exc:
            conn.sync_status = "failed"
            conn.metadata_json = {
                **(conn.metadata_json or {}),
                "owner": owner,
                "repo": repo,
                "branch": requested_branch or conn.branch,
                "last_error": f"Unexpected sync error ({type(exc).__name__})",
                "rate_limit_remaining": rate_remaining,
                "rate_limit_reset": rate_reset,
            }
            db.commit()
            raise GitHubSyncError(f"Repository sync failed safely ({type(exc).__name__}).", status_code=502)

        # Build canonical contributor map linking /contributors, commits, and PRs without duplication
        contributor_profiles: Dict[str, Dict[str, Any]] = {}
        alias_to_canonical: Dict[str, str] = {}

        def _ensure_contributor(login: Optional[str], display_name: Optional[str], email: Optional[str]) -> str:
            login_clean = (login or "").strip()
            name_clean = (display_name or "").strip()
            email_clean = (email or "").strip().lower()
            if login_clean:
                canon = f"gh:{login_clean.lower()}"
            elif name_clean and name_clean.lower() in alias_to_canonical:
                canon = alias_to_canonical[name_clean.lower()]
            elif email_clean and email_clean in alias_to_canonical:
                canon = alias_to_canonical[email_clean]
            else:
                canon = f"author:{_slug_identifier(name_clean or 'unknown')}"

            profile = contributor_profiles.setdefault(
                canon,
                {
                    "login": login_clean or None,
                    "display_name": name_clean or login_clean or "Unknown Contributor",
                    "aliases": set(),
                    "commit_count": 0,
                    "pr_count": 0,
                    "modules_set": set(),
                    "modules": [],
                    "first_activity": None,
                    "last_activity": None,
                },
            )
            if login_clean and not profile["login"]:
                profile["login"] = login_clean
            if name_clean and (
                profile["display_name"] == (profile["login"] or "") or profile["display_name"] == "Unknown Contributor"
            ):
                profile["display_name"] = name_clean
            if login_clean:
                alias_to_canonical[login_clean.lower()] = canon
                profile["aliases"].add(login_clean)
            if name_clean:
                alias_to_canonical[name_clean.lower()] = canon
                profile["aliases"].add(name_clean)
            if email_clean:
                alias_to_canonical[email_clean] = canon
            return canon

        for ct in contributors_raw:
            if (ct.get("type") or "").lower() == "bot":
                continue
            login = ct.get("login")
            if login:
                _ensure_contributor(login, login, None)

        # First pass over commits to aggregate author metadata + dates + modules
        for c in commits_raw:
            commit_obj = c.get("commit") or {}
            author_meta = commit_obj.get("author") or {}
            gh_author = c.get("author") or {}
            canon = _ensure_contributor(
                gh_author.get("login"),
                author_meta.get("name") or gh_author.get("login"),
                author_meta.get("email"),
            )
            prof = contributor_profiles[canon]
            prof["commit_count"] += 1
            ts = author_meta.get("date")
            if ts:
                if not prof["last_activity"] or ts > prof["last_activity"]:
                    prof["last_activity"] = ts
                if not prof["first_activity"] or ts < prof["first_activity"]:
                    prof["first_activity"] = ts
            sha_low = (c.get("sha") or "").lower()
            diff_info = commit_diff_map.get(sha_low) or {}
            files = diff_info.get("changed_files") or (
                existing_commits_by_hash.get(sha_low).changed_files
                if sha_low in existing_commits_by_hash
                else []
            ) or []
            for mod in _infer_modules_from_files(files, commit_obj.get("message") or ""):
                if mod.lower() not in {m.lower() for m in prof["modules"]}:
                    prof["modules"].append(mod)

        for pr in pulls_raw:
            pr_login = (pr.get("user") or {}).get("login")
            if pr_login:
                canon = _ensure_contributor(pr_login, pr_login, None)
                contributor_profiles[canon]["pr_count"] += 1

        # Resolve or create project-scoped EmployeeProfile records (idempotent, user_id=None)
        resolved_mapping = self._resolve_or_create_contributors(
            db=db,
            project_id=project_id,
            contributor_profiles=contributor_profiles,
            existing_employee_mapping=employee_mapping,
        )

        # Persist commits idempotently
        new_commits = 0
        for c in commits_raw:
            full_sha = (c.get("sha") or "").strip()
            if not full_sha:
                continue
            sha_key = full_sha[:64]
            commit_obj = c.get("commit") or {}
            author_meta = commit_obj.get("author") or {}
            gh_author = c.get("author") or {}
            login = (gh_author.get("login") or "").strip()
            author_name = (author_meta.get("name") or login or "Unknown").strip()
            message = (commit_obj.get("message") or "").strip() or "(no commit message)"
            ts = (author_meta.get("date") or datetime.now(timezone.utc).isoformat())[:50]
            html_url = (c.get("html_url") or f"{repo_url}/commit/{full_sha}")[:500]

            canon_key = f"gh:{login.lower()}" if login else alias_to_canonical.get(author_name.lower(), author_name.lower())
            emp_id = (
                resolved_mapping.get(canon_key)
                or resolved_mapping.get(login.lower())
                or resolved_mapping.get(author_name.lower())
            )
            if not emp_id:
                continue

            diff_info = commit_diff_map.get(full_sha.lower())
            existing = existing_commits_by_hash.get(full_sha.lower()) or existing_commits_by_hash.get(full_sha[:8].lower())
            if existing:
                if diff_info and not existing.changed_files:
                    existing.changed_files = diff_info["changed_files"]
                    existing.insertions = diff_info["insertions"]
                    existing.deletions = diff_info["deletions"]
                    existing.has_tests = _has_test_files(diff_info["changed_files"], message)
                    existing.affected_modules = _infer_modules_from_files(diff_info["changed_files"], message)
                continue

            changed_files = diff_info["changed_files"] if diff_info else []
            insertions = diff_info["insertions"] if diff_info else 0
            deletions = diff_info["deletions"] if diff_info else 0
            rec = CommitRecord(
                project_id=project_id,
                employee_id=emp_id,
                commit_hash=sha_key,
                message=message,
                branch=target_branch[:100],
                changed_files=changed_files,
                insertions=insertions,
                deletions=deletions,
                is_merged=True,
                has_tests=_has_test_files(changed_files, message),
                affected_modules=_infer_modules_from_files(changed_files, message),
                timestamp=ts,
                source_url=html_url,
            )
            db.add(rec)
            existing_commits_by_hash[sha_key.lower()] = rec
            new_commits += 1

            src_ref = f"Git Commit {full_sha[:12]}"
            existing_ev = db.query(WorkTimelineEvent).filter(
                WorkTimelineEvent.project_id == project_id,
                WorkTimelineEvent.employee_id == emp_id,
                WorkTimelineEvent.source_reference == src_ref,
            ).first()
            if not existing_ev:
                db.add(
                    WorkTimelineEvent(
                        project_id=project_id,
                        employee_id=emp_id,
                        timestamp=ts,
                        event_type="commit_created",
                        title=f"Commit {full_sha[:8]}: {message.splitlines()[0][:180]}",
                        description=message[:1000],
                        source_reference=src_ref,
                        verification_status=VerificationStatus.VERIFIED.value,
                        source_url=html_url,
                    )
                )

        # Persist pull requests idempotently
        new_prs = 0
        for pr in pulls_raw:
            pr_num = pr.get("number")
            if pr_num is None:
                continue
            pr_login = ((pr.get("user") or {}).get("login") or "").strip()
            emp_id = resolved_mapping.get(f"gh:{pr_login.lower()}") or resolved_mapping.get(pr_login.lower())
            if not emp_id:
                continue

            details = pr_details_map.get(pr_num, {})
            pr_files = details.get("files") or []
            review_notes = details.get("review_notes") or ""
            merged = pr.get("merged_at") is not None
            ts = (pr.get("created_at") or datetime.now(timezone.utc).isoformat())[:50]
            pr_title = (pr.get("title") or f"PR #{pr_num}")[:255]
            src_branch = ((pr.get("head") or {}).get("ref") or "unknown")[:100]
            tgt_branch = ((pr.get("base") or {}).get("ref") or target_branch)[:100]
            html_url = (pr.get("html_url") or f"{repo_url}/pull/{pr_num}")[:500]
            comments_count = int(pr.get("comments") or 0)

            existing_pr = db.query(PullRequestRecord).filter(
                PullRequestRecord.project_id == project_id,
                PullRequestRecord.pr_number == pr_num,
            ).first()
            if existing_pr:
                existing_pr.is_merged = merged
                existing_pr.open_review_comments = comments_count
                if review_notes:
                    existing_pr.review_notes = review_notes
                continue

            db.add(
                PullRequestRecord(
                    project_id=project_id,
                    employee_id=emp_id,
                    pr_number=pr_num,
                    title=pr_title,
                    description=(pr.get("body") or "")[:2000],
                    source_branch=src_branch,
                    target_branch=tgt_branch,
                    is_merged=merged,
                    has_tests=_has_test_files(pr_files, pr_title),
                    open_review_comments=comments_count,
                    review_notes=review_notes,
                    timestamp=ts,
                    source_url=html_url,
                )
            )
            new_prs += 1

            src_ref = f"Pull Request #{pr_num}"
            existing_ev = db.query(WorkTimelineEvent).filter(
                WorkTimelineEvent.project_id == project_id,
                WorkTimelineEvent.employee_id == emp_id,
                WorkTimelineEvent.source_reference == src_ref,
            ).first()
            if not existing_ev:
                db.add(
                    WorkTimelineEvent(
                        project_id=project_id,
                        employee_id=emp_id,
                        timestamp=ts,
                        event_type="pr_merged" if merged else "pr_opened",
                        title=f"PR #{pr_num}: {pr_title[:180]}",
                        description=(pr.get("body") or review_notes or "")[:1000],
                        source_reference=src_ref,
                        verification_status=VerificationStatus.VERIFIED.value,
                        source_url=html_url,
                    )
                )

        # Persist real GitHub issues as BugDebtItem / BlockerItem / Task idempotently
        issues_synced = 0
        for issue in issues_raw:
            num = issue.get("number")
            if num is None:
                continue
            issue_state = (issue.get("state") or "open").lower()
            labels = [str((lb.get("name") or "")).lower() for lb in (issue.get("labels") or [])]
            issue_title = (issue.get("title") or f"GitHub Issue #{num}")[:255]
            issue_body = (issue.get("body") or "")[:2000]
            issue_url = issue.get("html_url") or f"{repo_url}/issues/{num}"
            assignee_login = ((issue.get("assignee") or {}).get("login") or (issue.get("user") or {}).get("login") or "").strip()
            emp_id = resolved_mapping.get(f"gh:{assignee_login.lower()}") or resolved_mapping.get(assignee_login.lower())

            issue_code = f"GH-{num}"[:50]
            is_bug = any(k in lbl for lbl in labels for k in ("bug", "defect", "error", "fix")) or bool(
                re.search(r"\b(bug|error|exception|fail|crash|broken)\b", issue_title, re.I)
            )
            is_blocker = any("block" in lbl for lbl in labels)

            if is_bug:
                existing_bug = db.query(BugDebtItem).filter(
                    BugDebtItem.project_id == project_id,
                    BugDebtItem.issue_code == issue_code,
                ).first()
                classification = (
                    BugClassification.RESOLVED.value if issue_state == "closed" else BugClassification.CONFIRMED_UNRESOLVED.value
                )
                if not existing_bug:
                    db.add(
                        BugDebtItem(
                            project_id=project_id,
                            employee_id=emp_id,
                            issue_code=issue_code,
                            title=issue_title,
                            description=issue_body or f"Imported from GitHub issue #{num} ({issue_state}).",
                            classification=classification,
                            severity=PriorityLevel.HIGH.value if "critical" in " ".join(labels) else PriorityLevel.MEDIUM.value,
                            priority="high" if issue_state == "open" else "low",
                            affected_module=", ".join(labels[:3])[:100] or "Repository Issue",
                            evidence_snippet=f"GitHub Issue #{num} ({issue_url})",
                            why_unresolved=f"Open GitHub issue #{num}." if issue_state == "open" else "Closed on GitHub.",
                            recommended_next_action=f"Inspect and resolve GitHub issue #{num}.",
                            confidence_level="HIGH",
                        )
                    )
                else:
                    existing_bug.classification = classification
            else:
                src_ref = f"GitHub Issue #{num}"
                existing_task = db.query(Task).filter(
                    Task.project_id == project_id,
                    Task.source_reference == src_ref,
                ).first()
                if not existing_task:
                    db.add(
                        Task(
                            project_id=project_id,
                            title=issue_title,
                            description=issue_body or f"Synced from {issue_url}",
                            status="completed" if issue_state == "closed" else ("blocked" if is_blocker else "pending"),
                            priority="high" if is_blocker else "medium",
                            owner=assignee_login or "Unassigned",
                            source_reference=src_ref,
                            is_recommendation=False,
                        )
                    )
                else:
                    existing_task.status = (
                        "completed" if issue_state == "closed" else ("blocked" if is_blocker else "pending")
                    )
                    if issue_body:
                        existing_task.description = issue_body[:2000]
                if is_blocker and issue_state == "open":
                    existing_blk = db.query(BlockerItem).filter(
                        BlockerItem.project_id == project_id,
                        BlockerItem.title == issue_title,
                    ).first()
                    if not existing_blk:
                        db.add(
                            BlockerItem(
                                project_id=project_id,
                                employee_id=emp_id,
                                title=issue_title,
                                description=issue_body or f"Open blocker issue from GitHub ({issue_url}).",
                                external_dependency=issue_url,
                                status="active",
                            )
                        )
            issues_synced += 1

        # Analyze fetched code & synthesize repository architecture intelligence before indexing chunks
        prior_inv_meta = (conn.metadata_json or {}).get("code_inventory") if conn else None
        if since_iso and not files_content and isinstance(prior_inv_meta, dict) and prior_inv_meta:
            code_inventory = prior_inv_meta
        else:
            code_inventory = extract_static_code_signals(files_content, tree_paths)
            if since_iso and isinstance(prior_inv_meta, dict) and prior_inv_meta:
                # Merge incremental AST discoveries into cached repository inventory
                for list_key in ("endpoints", "schemas", "decisions", "todos", "env_vars", "dependencies", "architecture_layers", "analyzed_languages"):
                    prev_vals = prior_inv_meta.get(list_key) or []
                    new_vals = code_inventory.get(list_key) or []
                    if isinstance(prev_vals, list) and isinstance(new_vals, list):
                        if list_key in ("env_vars", "dependencies", "architecture_layers", "analyzed_languages"):
                            code_inventory[list_key] = list(dict.fromkeys([*new_vals, *prev_vals]))
                        elif not new_vals and prev_vals:
                            code_inventory[list_key] = prev_vals
                if prior_inv_meta.get("analyzed_files_count", 0) > code_inventory.get("analyzed_files_count", 0):
                    code_inventory["analyzed_files_count"] = prior_inv_meta["analyzed_files_count"]
        total_commits_pre = db.query(CommitRecord).filter(CommitRecord.project_id == project_id).count()
        total_prs_pre = db.query(PullRequestRecord).filter(PullRequestRecord.project_id == project_id).count()

        arch_md = _build_repo_architecture_markdown(
            owner=owner,
            repo=repo,
            branch=target_branch,
            code_inventory=code_inventory,
            commits_total=total_commits_pre,
            pulls_total=total_prs_pre,
        )
        index_payload = dict(files_content)
        index_payload["__repo_architecture_intelligence.md"] = arch_md

        # Index fetched docs + source files + synthesized architecture summary cleanly, and prune deleted files
        effective_uploader_id = user_id or project.owner_id
        prev_tree_paths = set((conn.metadata_json or {}).get("tree_paths") or []) if conn else set()
        deleted_paths = list(dict.fromkeys([
            *(removed_paths_hint or []),
            *([p for p in prev_tree_paths if p not in set(tree_paths)] if tree_paths else []),
        ]))
        docs_removed = self._remove_deleted_repository_documents(db, project_id, deleted_paths)
        docs_indexed = self._index_repository_documents(db, project_id, effective_uploader_id, index_payload)

        # Persist grounded architectural decisions idempotently (deduplicated by title per project)
        from app.models.all_models import Decision
        existing_dec_titles = {
            (d.title or "").strip().lower()
            for d in db.query(Decision).filter(Decision.project_id == project_id).all()
        }
        for dec in code_inventory.get("decisions") or []:
            dec_title = str(dec.get("title") or "").strip()[:255]
            if not dec_title or dec_title.lower() in existing_dec_titles:
                continue
            conf_tag = str(dec.get("confidence_status") or "INFERRED").upper()
            if conf_tag == "UNKNOWN" and len(existing_dec_titles) > 0:
                continue
            reason_body = str(dec.get("reasoning") or dec.get("description") or "").strip()
            existing_dec_titles.add(dec_title.lower())
            db.add(Decision(
                project_id=project_id,
                title=dec_title,
                description=str(dec.get("description") or dec_title)[:2000],
                reasoning=f"[{conf_tag}] {reason_body}"[:2000],
                source_reference=str(dec.get("source_reference") or "repository sources")[:255],
            ))

        db.flush()
        total_commits = db.query(CommitRecord).filter(CommitRecord.project_id == project_id).count()
        total_prs = db.query(PullRequestRecord).filter(PullRequestRecord.project_id == project_id).count()
        total_contributors = db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project_id).count()

        inspected_full_count = len({
            (c.commit_hash or "").lower()
            for c in db.query(CommitRecord).filter(CommitRecord.project_id == project_id).all()
            if c.changed_files or (c.commit_hash or "").lower() in inspected_diff_shas
        })
        diffs_remaining = max(0, total_commits - inspected_full_count)
        coverage_pct = round((inspected_full_count / total_commits) * 100.0, 1) if total_commits else 100.0

        is_partial = bool(sync_warnings)
        tag_names = [t.get("name") for t in tags_raw if t.get("name")]
        release_tags = [r.get("tag_name") or r.get("name") for r in releases_raw if r.get("tag_name") or r.get("name")]

        conn.branch = target_branch[:100]
        conn.sync_status = "partial" if is_partial else "synced"
        conn.last_synced_at = datetime.now(timezone.utc)
        conn.metadata_json = {
            "owner": owner,
            "repo": repo,
            "branch": target_branch,
            "branches": branch_names[:50],
            "branch_count": len(branch_names),
            "tags": tag_names[:30],
            "tags_count": len(tag_names),
            "releases": release_tags[:20],
            "releases_count": len(release_tags),
            "mode": "github_app" if effective_auth_method == "github_app" else ("github_authenticated" if self.token else "github_public"),
            "commits_discovered": len(commits_raw),
            "commits_synced": total_commits,
            "new_commits_added": new_commits,
            "prs_discovered": len(pulls_raw),
            "prs_synced": total_prs,
            "new_prs_added": new_prs,
            "issues_discovered": len(issues_raw),
            "issues_synced": issues_synced,
            "open_issues_count": int(repo_meta.get("open_issues_count") or 0),
            "contributors_discovered": total_contributors,
            "files_discovered": len(tree_paths),
            "files_indexed": len(files_content),
            "docs_indexed": docs_indexed,
            "docs_removed": docs_removed,
            "code_files_analyzed": code_inventory.get("analyzed_files_count", 0),
            "tree_file_count": len(tree_paths),
            "tree_paths": tree_paths[:200],
            "commit_diffs_fetched": diffs_fetched,
            "inspected_diff_shas": sorted(s for s in inspected_diff_shas if len(s) >= 8)[:2000],
            "commit_diff_coverage": {
                "inspected": inspected_full_count,
                "total": total_commits,
                "remaining": diffs_remaining,
                "coverage_pct": coverage_pct,
                "resumable": diffs_remaining > 0,
            },
            "rate_limit_limit": rate_limit_limit,
            "rate_limit_remaining": rate_remaining,
            "rate_limit_reset": rate_reset,
            "last_synced_sha": (commits_raw[0].get("sha") if commits_raw else (conn.metadata_json or {}).get("last_synced_sha")),
            "incremental": bool(since_iso),
            "auth_method": effective_auth_method,
            "partial_sync": is_partial,
            "sync_warning": " ".join(sync_warnings) if sync_warnings else None,
            "last_error": None,
            "code_inventory": code_inventory,
        }
        try:
            from app.services.graph_builder import graph_builder
            graph_builder.rebuild_project_graph(project_id, db)
        except Exception as graph_err:
            logger.warning("Knowledge Graph rebuild notice after sync: %s", type(graph_err).__name__)
        # Refresh non-approved handover intelligence when new commits/PRs arrive (never alters approved snapshots)
        if new_commits > 0 or new_prs > 0:
            try:
                from app.models.all_models import EmployeeHandover
                active_handovers = (
                    db.query(EmployeeHandover)
                    .filter(
                        EmployeeHandover.project_id == project_id,
                        EmployeeHandover.status.notin_(["completed", "approved"]),
                    )
                    .all()
                )
                for ho in active_handovers:
                    ho.updated_at = datetime.now(timezone.utc)
            except Exception as ho_err:
                logger.debug("Handover intelligence refresh notice: %s", type(ho_err).__name__)
        db.commit()

        return {
            "status": "partial" if is_partial else "success",
            "source_id": conn.id,
            "repository": f"{owner}/{repo}",
            "branch": target_branch,
            "branches": branch_names[:50],
            "tags_count": len(tag_names),
            "releases_count": len(release_tags),
            "commits_discovered": len(commits_raw),
            "synced_commits": total_commits,
            "new_commits_added": new_commits,
            "prs_discovered": len(pulls_raw),
            "synced_pull_requests": total_prs,
            "new_prs_added": new_prs,
            "issues_discovered": len(issues_raw),
            "issues_synced": issues_synced,
            "files_discovered": len(tree_paths),
            "files_analyzed": code_inventory.get("analyzed_files_count", 0),
            "endpoints_discovered": len(code_inventory.get("endpoints", [])),
            "schemas_discovered": len(code_inventory.get("schemas", [])),
            "contributors_discovered": total_contributors,
            "docs_indexed": docs_indexed,
            "commit_diffs_fetched": diffs_fetched,
            "commit_diff_coverage": conn.metadata_json.get("commit_diff_coverage"),
            "decisions_extracted": len(code_inventory.get("decisions", [])),
            "rate_limit_limit": rate_limit_limit,
            "rate_limit_remaining": rate_remaining,
            "warning": " ".join(sync_warnings) if sync_warnings else None,
            "mode": "github_app" if effective_auth_method == "github_app" else ("github_authenticated" if self.token else "github_public"),
        }

    def _sync_synthetic_demo(
        self,
        project_id: int,
        owner: str,
        repo: str,
        db: Session,
        employee_mapping: Dict[str, int],
    ) -> Dict[str, Any]:
        """Preserved strictly for offline Smart Campus demonstration projects only."""
        conn = db.query(SourceConnection).filter(
            SourceConnection.project_id == project_id,
            SourceConnection.source_type == "github",
        ).first()
        repo_url = f"https://github.com/{owner}/{repo}"
        if not conn:
            conn = SourceConnection(
                project_id=project_id,
                source_type="github",
                connection_name=f"{owner}/{repo}",
                repository_url=repo_url,
                branch="main",
                auth_token_preview="DEMO_SYNTHETIC",
                sync_status="synced",
                last_synced_at=datetime.now(timezone.utc),
                metadata_json={"owner": owner, "repo": repo, "mode": "synthetic_demo"},
            )
            db.add(conn)
        else:
            conn.last_synced_at = datetime.now(timezone.utc)
            conn.sync_status = "synced"

        commits_data = self._synthetic_commits()
        synced_commits = 0
        for c in commits_data:
            existing = db.query(CommitRecord).filter(
                CommitRecord.project_id == project_id,
                CommitRecord.commit_hash == c["commit_hash"],
            ).first()
            if not existing:
                emp_id = employee_mapping.get(c["author_name"], next(iter(employee_mapping.values()), None))
                if emp_id:
                    db.add(
                        CommitRecord(
                            project_id=project_id,
                            employee_id=emp_id,
                            commit_hash=c["commit_hash"],
                            message=c["message"],
                            branch=c.get("branch", "main"),
                            changed_files=c.get("changed_files", []),
                            insertions=c.get("insertions", 10),
                            deletions=c.get("deletions", 2),
                            is_merged=c.get("is_merged", True),
                            has_tests=c.get("has_tests", False),
                            affected_modules=c.get("affected_modules", ["Backend"]),
                            timestamp=c.get("timestamp", datetime.now(timezone.utc).isoformat()),
                            source_url=f"{repo_url}/commit/{c['commit_hash']}",
                        )
                    )
                    synced_commits += 1
                    db.add(
                        WorkTimelineEvent(
                            project_id=project_id,
                            employee_id=emp_id,
                            timestamp=c.get("timestamp", datetime.now(timezone.utc).isoformat()),
                            event_type="commit_created",
                            title=f"Commit: {c['commit_hash']}",
                            description=c["message"],
                            source_reference=f"Git Commit {c['commit_hash']}",
                            verification_status=VerificationStatus.VERIFIED.value,
                            source_url=f"{repo_url}/commit/{c['commit_hash']}",
                        )
                    )

        prs_data = self._synthetic_pull_requests()
        synced_prs = 0
        for pr in prs_data:
            existing_pr = db.query(PullRequestRecord).filter(
                PullRequestRecord.project_id == project_id,
                PullRequestRecord.pr_number == pr["pr_number"],
            ).first()
            if not existing_pr:
                emp_id = employee_mapping.get(pr["author_name"], next(iter(employee_mapping.values()), None))
                if emp_id:
                    db.add(
                        PullRequestRecord(
                            project_id=project_id,
                            employee_id=emp_id,
                            pr_number=pr["pr_number"],
                            title=pr["title"],
                            description=pr.get("description", ""),
                            source_branch=pr["source_branch"],
                            target_branch=pr["target_branch"],
                            is_merged=pr["is_merged"],
                            has_tests=pr.get("has_tests", False),
                            open_review_comments=pr.get("open_review_comments", 0),
                            review_notes=pr.get("review_notes", ""),
                            timestamp=pr.get("timestamp", datetime.now(timezone.utc).isoformat()),
                            source_url=f"{repo_url}/pull/{pr['pr_number']}",
                        )
                    )
                    synced_prs += 1
                    db.add(
                        WorkTimelineEvent(
                            project_id=project_id,
                            employee_id=emp_id,
                            timestamp=pr.get("timestamp", datetime.now(timezone.utc).isoformat()),
                            event_type="pr_merged" if pr["is_merged"] else "pr_opened",
                            title=f"PR #{pr['pr_number']}: {pr['title']}",
                            description=pr.get("description", ""),
                            source_reference=f"Pull Request #{pr['pr_number']}",
                            verification_status=VerificationStatus.VERIFIED.value,
                            source_url=f"{repo_url}/pull/{pr['pr_number']}",
                        )
                    )

        db.flush()
        total_commits = db.query(CommitRecord).filter(CommitRecord.project_id == project_id).count()
        total_prs = db.query(PullRequestRecord).filter(PullRequestRecord.project_id == project_id).count()
        conn.metadata_json = {
            "owner": owner,
            "repo": repo,
            "branch": "main",
            "branches": ["main"],
            "branch_count": 1,
            "mode": "synthetic_demo",
            "commits_synced": total_commits,
            "prs_synced": total_prs,
            "contributors_discovered": len(employee_mapping),
            "issues_synced": 0,
        }
        try:
            from app.services.graph_builder import graph_builder
            graph_builder.rebuild_project_graph(project_id, db)
        except Exception as graph_err:
            logger.warning("Knowledge Graph rebuild notice after demo sync: %s", type(graph_err).__name__)
        db.commit()
        return {
            "status": "success",
            "repository": f"{owner}/{repo}",
            "synced_commits": synced_commits,
            "synced_pull_requests": synced_prs,
            "mode": "synthetic_demo",
        }

    def _synthetic_repo_metadata(self, owner: str, repo: str) -> Dict[str, Any]:
        return {
            "name": repo,
            "full_name": f"{owner}/{repo}",
            "description": "Smart Campus Management System backend service repository.",
            "default_branch": "main",
            "open_issues_count": 4,
            "stargazers_count": 18,
            "forks_count": 3,
        }

    def _synthetic_commits(self) -> List[Dict[str, Any]]:
        return [
            {
                "commit_hash": "a1b2c3d4",
                "message": "feat(auth): implement JWT token verification and user login endpoint",
                "author_name": "Rahul Sharma",
                "timestamp": "2025-10-12T14:32:00Z",
                "changed_files": ["backend/app/api/auth.py", "backend/app/core/security.py", "backend/tests/test_auth.py"],
                "insertions": 285,
                "deletions": 12,
                "is_merged": True,
                "has_tests": True,
                "affected_modules": ["Authentication", "Security", "Tests"],
            },
            {
                "commit_hash": "e5f6g7h8",
                "message": "feat(db): create SQLAlchemy models for student profiles and departments",
                "author_name": "Rahul Sharma",
                "timestamp": "2025-10-15T11:20:00Z",
                "changed_files": ["backend/app/models/student.py", "backend/alembic/versions/init_schema.py"],
                "insertions": 194,
                "deletions": 0,
                "is_merged": True,
                "has_tests": True,
                "affected_modules": ["Database", "Students"],
            },
            {
                "commit_hash": "j9k0l1m2",
                "message": "feat(payment): draft stripe webhook verification handler (partial)",
                "author_name": "Rahul Sharma",
                "timestamp": "2025-10-22T16:45:00Z",
                "changed_files": ["backend/app/api/payments.py", "backend/app/services/stripe.py"],
                "insertions": 142,
                "deletions": 5,
                "is_merged": False,
                "has_tests": False,
                "affected_modules": ["Payment", "Integrations"],
            },
            {
                "commit_hash": "n3o4p5q6",
                "message": "fix(auth): fix token expiration calculation on timezone mismatch",
                "author_name": "Rahul Sharma",
                "timestamp": "2025-10-24T09:15:00Z",
                "changed_files": ["backend/app/core/security.py"],
                "insertions": 8,
                "deletions": 4,
                "is_merged": True,
                "has_tests": True,
                "affected_modules": ["Authentication", "Security"],
            },
            {
                "commit_hash": "r7s8t9u0",
                "message": "feat(frontend): create responsive student dashboard layout",
                "author_name": "Sarah Chen",
                "timestamp": "2025-10-18T15:10:00Z",
                "changed_files": ["frontend/src/pages/StudentDashboard.tsx", "frontend/src/components/Sidebar.tsx"],
                "insertions": 340,
                "deletions": 20,
                "is_merged": True,
                "has_tests": False,
                "affected_modules": ["Frontend", "UI"],
            },
            {
                "commit_hash": "v1w2x3y4",
                "message": "arch(core): configure core system message bus and async event worker",
                "author_name": "Alex Kumar",
                "timestamp": "2025-10-19T13:00:00Z",
                "changed_files": ["backend/app/core/bus.py", "backend/app/workers/events.py"],
                "insertions": 210,
                "deletions": 15,
                "is_merged": True,
                "has_tests": True,
                "affected_modules": ["Core System", "Events"],
            },
        ]

    def _synthetic_pull_requests(self) -> List[Dict[str, Any]]:
        return [
            {
                "pr_number": 42,
                "title": "feat: JWT Authentication & Role-Based Access Control",
                "description": "Implements login, signup, JWT bearer token verification, and role guards for student/admin portals.",
                "author_name": "Rahul Sharma",
                "source_branch": "feature/jwt-auth",
                "target_branch": "main",
                "is_merged": True,
                "has_tests": True,
                "open_review_comments": 0,
                "review_notes": "Reviewed and approved by Alex Kumar. Passed all security checks.",
                "timestamp": "2025-10-14T10:00:00Z",
            },
            {
                "pr_number": 45,
                "title": "feat: Student Database Models and Alembic Migrations",
                "description": "Defines Student, Department, and Course enrollment models with foreign key constraints.",
                "author_name": "Rahul Sharma",
                "source_branch": "feature/student-models",
                "target_branch": "main",
                "is_merged": True,
                "has_tests": True,
                "open_review_comments": 0,
                "review_notes": "Approved by Alex Kumar. Clean schema design.",
                "timestamp": "2025-10-16T18:00:00Z",
            },
            {
                "pr_number": 51,
                "title": "wip: Payment Gateway Integration & Webhook Handler",
                "description": "Draft integration for payment processing. Blocked by missing merchant sandbox keys from finance.",
                "author_name": "Rahul Sharma",
                "source_branch": "feature/payment-gateway",
                "target_branch": "main",
                "is_merged": False,
                "has_tests": False,
                "open_review_comments": 3,
                "review_notes": "Blocked: Need sandbox credentials before merge and automated tests.",
                "timestamp": "2025-10-23T14:30:00Z",
            },
        ]


github_service = GitHubService()
