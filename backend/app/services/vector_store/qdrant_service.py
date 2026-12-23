import math
import re
import time
import uuid
from typing import List, Dict, Any, Optional, Tuple
from urllib.parse import urlparse, urljoin
import httpx
import numpy as np
from app.core.config import settings
from app.services.embeddings.embedding_service import get_embedding_function


class QdrantVectorStore:
    """
    Persistent Cloud Vector Store backed by Qdrant Cloud (REST API via httpx).
    Matches ChromaVectorStore's exact interface for seamless drop-in operation
    on ephemeral cloud hosts like Render Free Tier.
    """

    def __init__(
        self,
        url: Optional[str] = None,
        api_key: Optional[str] = None,
        dimension: int = 384,
    ):
        raw_url = (url if url is not None else settings.QDRANT_URL).strip()
        if len(raw_url) >= 2 and raw_url[0] == raw_url[-1] and raw_url[0] in ('"', "'"):
            raw_url = raw_url[1:-1].strip()
        raw_url = raw_url.rstrip("/")
        for suffix in ("/collections", "/dashboard"):
            if raw_url.lower().endswith(suffix):
                raw_url = raw_url[: -len(suffix)].rstrip("/")
        if raw_url and not raw_url.startswith(("http://", "https://")):
            raw_url = f"https://{raw_url}"
        self.base_url = raw_url

        raw_key = (api_key if api_key is not None else settings.QDRANT_API_KEY).strip()
        if len(raw_key) >= 2 and raw_key[0] == raw_key[-1] and raw_key[0] in ('"', "'"):
            raw_key = raw_key[1:-1].strip()
        if raw_key.lower().startswith("bearer "):
            raw_key = raw_key[7:].strip()
        self.api_key = raw_key

        self.dimension = dimension
        self.embedding_fn = get_embedding_function()
        self._ensured_collections: set[str] = set()
        self._timeout = httpx.Timeout(connect=5.0, read=15.0, write=15.0, pool=5.0)

    def _headers(self, include_content_type: bool = False) -> Dict[str, str]:
        headers = {"Accept": "application/json"}
        if include_content_type:
            headers["Content-Type"] = "application/json"
        if self.api_key:
            headers["api-key"] = self.api_key
        return headers

    def _redact_secrets(self, text: str) -> str:
        """Masks API keys and URI credentials from diagnostic messages."""
        if not text:
            return ""
        sanitized = str(text)
        if self.api_key:
            sanitized = sanitized.replace(self.api_key, "[REDACTED]")
        sanitized = re.sub(r"://([^:@/\s]+):([^@/\s]+)@", "://***:***@", sanitized)
        sanitized = re.sub(r"(?i)(api[-_]?key|bearer|authorization)\s*[:=]\s*[^\s,;\"']+", r"\1=[REDACTED]", sanitized)
        return sanitized

    def _effective_port(self, parsed) -> int:
        if parsed.port is not None:
            return parsed.port
        return 443 if parsed.scheme == "https" else 80

    def _is_trusted_redirect(self, current_url: str, target_url: str) -> bool:
        """
        Restricts redirects strictly to the configured Qdrant origin and blocks
        HTTPS-to-HTTP protocol downgrades or cross-host credential forwarding.
        """
        base = urlparse(self.base_url)
        cur = urlparse(current_url)
        tgt = urlparse(target_url)

        if tgt.scheme not in ("http", "https") or not tgt.hostname:
            return False
        # Forbid HTTPS -> HTTP downgrade
        if (base.scheme == "https" or cur.scheme == "https") and tgt.scheme != "https":
            return False
        # Require exact same trusted hostname
        if not base.hostname or tgt.hostname.lower() != base.hostname.lower():
            return False
        # Require matching port (or standard 80 -> 443 upgrade if scheme upgraded)
        base_port = self._effective_port(base)
        tgt_port = self._effective_port(tgt)
        if base.scheme == "http" and tgt.scheme == "https" and base.port is None and tgt.port is None:
            return True
        return tgt_port == base_port

    def get_collection_name(self, project_id: int) -> str:
        return f"continuum_proj_{project_id}"

    def _point_uuid(self, project_id: int, chunk_id: str) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"continuum:{project_id}:{chunk_id}"))

    def _normalize_vector(self, vector: Any) -> List[float]:
        """
        Converts numpy.ndarray / numpy scalars / nested sequences into a validated
        JSON-serializable Python list[float] of exact length self.dimension.
        """
        if isinstance(vector, np.ndarray):
            if vector.ndim == 2 and vector.shape[0] == 1:
                vector = vector[0]
            elif vector.ndim != 1:
                raise ValueError(f"Expected 1D embedding vector, got shape {vector.shape}")
            raw_seq = vector.tolist()
        elif isinstance(vector, (list, tuple)):
            raw_seq = list(vector)
        else:
            raw_seq = list(vector)

        if len(raw_seq) != self.dimension:
            raise ValueError(f"Vector dimension mismatch: expected {self.dimension}, got {len(raw_seq)}")

        clean_vec: List[float] = []
        for idx, item in enumerate(raw_seq):
            val = float(item)
            if not math.isfinite(val):
                raise ValueError(f"Non-finite numeric value at vector index {idx}: {item}")
            clean_vec.append(val)
        return clean_vec

    def _sanitize_json(self, value: Any) -> Any:
        """Recursively converts NumPy types/arrays into native JSON-serializable Python primitives."""
        if isinstance(value, np.ndarray):
            return [self._sanitize_json(v) for v in value.tolist()]
        if isinstance(value, np.integer):
            return int(value)
        if isinstance(value, np.floating):
            val = float(value)
            return val if math.isfinite(val) else 0.0
        if isinstance(value, np.bool_):
            return bool(value)
        if isinstance(value, dict):
            return {str(k): self._sanitize_json(v) for k, v in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [self._sanitize_json(v) for v in value]
        return value

    def _embed_texts(self, texts: List[str]) -> List[List[float]]:
        from app.services.embeddings.embedding_service import ContinuumEmbeddingFunction
        if isinstance(self.embedding_fn, ContinuumEmbeddingFunction):
            raw_vectors = self.embedding_fn.embed_texts(texts)
        else:
            raw_vectors = self.embedding_fn(texts)
        return [self._normalize_vector(v) for v in raw_vectors]

    def _request_with_retry(self, method: str, path: str, timeout: Optional[httpx.Timeout] = None, **kwargs) -> httpx.Response:
        """
        Executes a Qdrant REST request with strict origin-locked redirect validation
        (never forwarding api-key across hosts or downgrading HTTPS) and bounded retries.
        """
        last_exc: Optional[Exception] = None
        initial_url = f"{self.base_url}{path}"
        req_timeout = timeout or self._timeout
        include_ct = "json" in kwargs and kwargs["json"] is not None

        for attempt in range(2):
            try:
                current_url = initial_url
                with httpx.Client(timeout=req_timeout, follow_redirects=False) as client:
                    for _hop in range(3):
                        res = client.request(
                            method,
                            current_url,
                            headers=self._headers(include_content_type=include_ct),
                            **kwargs,
                        )
                        if res.status_code in (301, 302, 303, 307, 308):
                            location = res.headers.get("location") or res.headers.get("Location")
                            if not location:
                                return res
                            next_url = urljoin(current_url, location)
                            if not self._is_trusted_redirect(current_url, next_url):
                                raise ValueError("Blocked untrusted or protocol-downgraded Qdrant redirect")
                            # Do not change mutating methods across 301/302/303; only re-send on 307/308 or GET/HEAD
                            if method.upper() not in ("GET", "HEAD") and res.status_code not in (307, 308):
                                raise ValueError(f"Blocked unsafe {res.status_code} redirect for {method}")
                            current_url = next_url
                            continue
                        break

                if res.status_code in (502, 503, 504) and attempt == 0:
                    time.sleep(0.3)
                    continue
                return res
            except httpx.TransportError as exc:
                last_exc = exc
                if attempt == 0:
                    time.sleep(0.3)
                    continue
                raise
        raise last_exc or RuntimeError("Qdrant request failed")

    def _extract_error_detail(self, res: httpx.Response) -> str:
        try:
            body = res.json()
            if isinstance(body, dict):
                status_val = body.get("status")
                if isinstance(status_val, dict) and status_val.get("error"):
                    return self._redact_secrets(str(status_val["error"]))[:160]
                if body.get("detail"):
                    return self._redact_secrets(str(body["detail"]))[:160]
        except Exception:
            pass
        text_val = (res.text or "").strip().replace("\n", " ")
        return self._redact_secrets(text_val)[:120] if text_val else "no body"

    def health_check(self) -> Tuple[bool, str]:
        """
        Non-destructive authenticated Qdrant readiness check:
        1. Calls GET /collections and validates HTTP 200 + valid Qdrant collections JSON payload.
        2. Never treats HTTP 404 or 403 as operational readiness.
        3. If existing collections are returned, performs a non-destructive authenticated
           points/count read check on the first discovered collection (no hardcoded project ID).
        """
        if not self.base_url:
            return False, "QDRANT_URL not configured"
        health_timeout = httpx.Timeout(connect=3.0, read=4.0, write=3.0, pool=3.0)
        try:
            res = self._request_with_retry("GET", "/collections", timeout=health_timeout)
            if res.status_code != 200:
                err_msg = self._extract_error_detail(res)
                return False, f"HTTP {res.status_code} ({err_msg})"

            try:
                body = res.json()
            except Exception:
                return False, "Invalid JSON response from Qdrant /collections"

            collections = (body.get("result") or {}).get("collections")
            if not isinstance(collections, list):
                return False, "Unexpected /collections payload format"

            # Verify collection-level read permission non-destructively on an existing discovered collection
            existing_names = [
                c.get("name") for c in collections
                if isinstance(c, dict) and isinstance(c.get("name"), str) and c.get("name")
            ]
            target_col = next((n for n in existing_names if n.startswith("continuum_proj_")), existing_names[0] if existing_names else None)
            if target_col:
                count_res = self._request_with_retry(
                    "POST",
                    f"/collections/{target_col}/points/count",
                    timeout=health_timeout,
                    json={"exact": False},
                )
                if count_res.status_code != 200:
                    err_msg = self._extract_error_detail(count_res)
                    return False, f"Collection permission check HTTP {count_res.status_code} ({err_msg})"

            return True, "connected"
        except Exception as exc:
            return False, self._redact_secrets(f"{type(exc).__name__}: {str(exc)[:120]}")

    def get_or_create_collection(self, project_id: int) -> str:
        col_name = self.get_collection_name(project_id)
        if col_name in self._ensured_collections or not self.base_url:
            return col_name

        try:
            check = self._request_with_retry("GET", f"/collections/{col_name}")
            if check.status_code == 404:
                create_res = self._request_with_retry(
                    "PUT",
                    f"/collections/{col_name}",
                    json={"vectors": {"size": self.dimension, "distance": "Cosine"}},
                )
                create_res.raise_for_status()
                # Create payload index on document_id for fast filtered deletes/queries
                self._request_with_retry(
                    "PUT",
                    f"/collections/{col_name}/index",
                    json={"field_name": "document_id", "field_schema": "integer"},
                )
            elif check.status_code >= 400:
                check.raise_for_status()
            self._ensured_collections.add(col_name)
        except Exception as e:
            print(f"[QdrantVectorStore Warning] Collection init failed for {col_name}: {self._redact_secrets(str(e))}")
        return col_name

    def add_chunks(self, project_id: int, chunks: List[Dict[str, Any]]):
        if not chunks or not self.base_url:
            return

        col_name = self.get_or_create_collection(project_id)
        texts = [str(c["text"]) for c in chunks]
        vectors = self._embed_texts(texts)

        points = []
        for idx, c in enumerate(chunks):
            chunk_id = str(c["id"])
            payload = self._sanitize_json({
                "chunk_id": chunk_id,
                "text": str(c["text"]),
                "document_id": int(c["document_id"]),
                "filename": str(c.get("filename", "unknown")),
                "page_number": int(c.get("page_number") or 1),
                "chunk_index": int(c.get("chunk_index", 0)),
                "project_id": int(project_id),
            })
            points.append({
                "id": self._point_uuid(project_id, chunk_id),
                "vector": vectors[idx],
                "payload": payload,
            })

        try:
            batch_size = 32
            for start in range(0, len(points), batch_size):
                batch = points[start: start + batch_size]
                res = self._request_with_retry(
                    "PUT",
                    f"/collections/{col_name}/points?wait=true",
                    json={"points": batch},
                    timeout=httpx.Timeout(connect=5.0, read=30.0, write=30.0, pool=5.0),
                )
                res.raise_for_status()
        except Exception as e:
            err_detail = self._redact_secrets(str(e))
            print(f"[QdrantVectorStore Error] Upsert failed for project {project_id}: {err_detail}")
            raise RuntimeError(f"Qdrant vector indexing failed: {err_detail}") from e

    def search(
        self,
        project_id: int,
        query: str,
        n_results: int = 6,
        where_filter: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        if not self.base_url:
            return []

        col_name = self.get_collection_name(project_id)
        query_vector = self._embed_texts([str(query)])[0]

        payload: Dict[str, Any] = {
            "vector": query_vector,
            "limit": int(n_results),
            "with_payload": True,
        }
        if where_filter:
            must = [
                {"key": str(k), "match": {"value": self._sanitize_json(v)}}
                for k, v in where_filter.items()
            ]
            if must:
                payload["filter"] = {"must": must}

        search_timeout = httpx.Timeout(connect=3.0, read=6.0, write=4.0, pool=3.0)
        try:
            res = self._request_with_retry(
                "POST",
                f"/collections/{col_name}/points/search",
                timeout=search_timeout,
                json=payload,
            )
            if res.status_code == 404:
                return []
            res.raise_for_status()
            data = res.json()
        except Exception as e:
            print(f"[QdrantVectorStore Warning] Search failed for project {project_id}: {self._redact_secrets(str(e))}")
            return []

        hits: List[Dict[str, Any]] = []
        for item in data.get("result", []):
            pl = item.get("payload") or {}
            hits.append({
                "chunk_id": str(pl.get("chunk_id", item.get("id"))),
                "text": pl.get("text", ""),
                "metadata": {
                    "document_id": pl.get("document_id"),
                    "filename": pl.get("filename", "unknown"),
                    "page_number": pl.get("page_number", 1),
                    "chunk_index": pl.get("chunk_index", 0),
                    "project_id": pl.get("project_id", project_id),
                },
                "score": float(item.get("score", 1.0)),
            })
        return hits

    def delete_document_chunks(self, project_id: int, document_id: int):
        if not self.base_url:
            return
        col_name = self.get_collection_name(project_id)
        try:
            self._request_with_retry(
                "POST",
                f"/collections/{col_name}/points/delete?wait=true",
                json={
                    "filter": {
                        "must": [
                            {"key": "document_id", "match": {"value": int(document_id)}}
                        ]
                    }
                },
            )
        except Exception:
            pass

    def delete_project_collection(self, project_id: int):
        if not self.base_url:
            return
        col_name = self.get_collection_name(project_id)
        self._ensured_collections.discard(col_name)
        try:
            self._request_with_retry("DELETE", f"/collections/{col_name}")
        except Exception:
            pass
