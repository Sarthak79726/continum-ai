import math
import time
import uuid
from typing import List, Dict, Any, Optional, Tuple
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
        """Executes a Qdrant REST request with bounded retries on transient transport/5xx errors."""
        last_exc: Optional[Exception] = None
        url = f"{self.base_url}{path}"
        req_timeout = timeout or self._timeout
        include_ct = "json" in kwargs and kwargs["json"] is not None
        for attempt in range(2):
            try:
                with httpx.Client(timeout=req_timeout, follow_redirects=True) as client:
                    res = client.request(method, url, headers=self._headers(include_content_type=include_ct), **kwargs)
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
                    return str(status_val["error"])[:160]
                if body.get("detail"):
                    return str(body["detail"])[:160]
        except Exception:
            pass
        text_val = (res.text or "").strip().replace("\n", " ")
        return text_val[:120] if text_val else "no body"

    def health_check(self) -> Tuple[bool, str]:
        if not self.base_url:
            return False, "QDRANT_URL not configured"
        health_timeout = httpx.Timeout(connect=5.0, read=8.0, write=5.0, pool=5.0)
        try:
            res = self._request_with_retry("GET", "/collections", timeout=health_timeout)
            if res.status_code == 200:
                return True, "connected"

            # Some Qdrant Cloud keys are scoped to specific collections rather than cluster-wide /collections
            if res.status_code == 403:
                scoped_res = self._request_with_retry(
                    "GET",
                    f"/collections/{self.get_collection_name(1)}",
                    timeout=health_timeout,
                )
                if scoped_res.status_code in (200, 404):
                    return True, "connected_scoped_key"
                err_msg = self._extract_error_detail(res)
                return False, f"HTTP 403 ({err_msg}; api_key_set={bool(self.api_key)})"

            err_msg = self._extract_error_detail(res)
            return False, f"HTTP {res.status_code} ({err_msg})"
        except Exception as exc:
            return False, f"{type(exc).__name__}: {str(exc)[:120]}"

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
            print(f"[QdrantVectorStore Warning] Collection init failed for {col_name}: {e}")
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
            res = self._request_with_retry(
                "PUT",
                f"/collections/{col_name}/points?wait=true",
                json={"points": points},
                timeout=httpx.Timeout(connect=5.0, read=30.0, write=30.0, pool=5.0),
            )
            res.raise_for_status()
        except Exception as e:
            print(f"[QdrantVectorStore Warning] Upsert failed for project {project_id}: {e}")

    def search(
        self,
        project_id: int,
        query: str,
        n_results: int = 6,
        where_filter: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        if not self.base_url:
            return []

        col_name = self.get_or_create_collection(project_id)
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

        try:
            res = self._request_with_retry(
                "POST",
                f"/collections/{col_name}/points/search",
                json=payload,
            )
            if res.status_code == 404:
                return []
            res.raise_for_status()
            data = res.json()
        except Exception as e:
            print(f"[QdrantVectorStore Warning] Search failed for project {project_id}: {e}")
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
