import uuid
from typing import List, Dict, Any, Optional
import httpx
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
        self.base_url = (url or settings.QDRANT_URL).strip().rstrip("/")
        self.api_key = (api_key if api_key is not None else settings.QDRANT_API_KEY).strip()
        self.dimension = dimension
        self.embedding_fn = get_embedding_function()
        self._ensured_collections: set[str] = set()

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["api-key"] = self.api_key
        return headers

    def get_collection_name(self, project_id: int) -> str:
        return f"continuum_proj_{project_id}"

    def _point_uuid(self, project_id: int, chunk_id: str) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"continuum:{project_id}:{chunk_id}"))

    def get_or_create_collection(self, project_id: int) -> str:
        col_name = self.get_collection_name(project_id)
        if col_name in self._ensured_collections or not self.base_url:
            return col_name

        try:
            with httpx.Client(timeout=15.0) as client:
                check = client.get(f"{self.base_url}/collections/{col_name}", headers=self._headers())
                if check.status_code == 404:
                    create_res = client.put(
                        f"{self.base_url}/collections/{col_name}",
                        headers=self._headers(),
                        json={"vectors": {"size": self.dimension, "distance": "Cosine"}},
                    )
                    create_res.raise_for_status()
                    # Create payload index on document_id for fast filtered deletes/queries
                    client.put(
                        f"{self.base_url}/collections/{col_name}/index",
                        headers=self._headers(),
                        json={"field_name": "document_id", "field_schema": "integer"},
                    )
                self._ensured_collections.add(col_name)
        except Exception as e:
            print(f"[QdrantVectorStore Warning] Collection init failed for {col_name}: {e}")
        return col_name

    def add_chunks(self, project_id: int, chunks: List[Dict[str, Any]]):
        if not chunks or not self.base_url:
            return

        col_name = self.get_or_create_collection(project_id)
        texts = [c["text"] for c in chunks]
        vectors = self.embedding_fn(texts)

        points = []
        for idx, c in enumerate(chunks):
            chunk_id = str(c["id"])
            points.append({
                "id": self._point_uuid(project_id, chunk_id),
                "vector": vectors[idx],
                "payload": {
                    "chunk_id": chunk_id,
                    "text": c["text"],
                    "document_id": int(c["document_id"]),
                    "filename": str(c.get("filename", "unknown")),
                    "page_number": int(c.get("page_number") or 1),
                    "chunk_index": int(c.get("chunk_index", 0)),
                    "project_id": int(project_id),
                },
            })

        try:
            with httpx.Client(timeout=30.0) as client:
                res = client.put(
                    f"{self.base_url}/collections/{col_name}/points?wait=true",
                    headers=self._headers(),
                    json={"points": points},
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
        query_vector = self.embedding_fn([query])[0]

        payload: Dict[str, Any] = {
            "vector": query_vector,
            "limit": n_results,
            "with_payload": True,
        }
        if where_filter:
            must = [
                {"key": k, "match": {"value": v}}
                for k, v in where_filter.items()
            ]
            if must:
                payload["filter"] = {"must": must}

        try:
            with httpx.Client(timeout=15.0) as client:
                res = client.post(
                    f"{self.base_url}/collections/{col_name}/points/search",
                    headers=self._headers(),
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
            with httpx.Client(timeout=15.0) as client:
                client.post(
                    f"{self.base_url}/collections/{col_name}/points/delete?wait=true",
                    headers=self._headers(),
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
            with httpx.Client(timeout=15.0) as client:
                client.delete(
                    f"{self.base_url}/collections/{col_name}",
                    headers=self._headers(),
                )
        except Exception:
            pass
