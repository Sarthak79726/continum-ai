import os
import math
import hashlib
import re
from typing import List, Dict, Any, Optional, Sequence
from app.core.config import settings

Documents = Sequence[str]
Embeddings = List[List[float]]


class ContinuumEmbeddingFunction:
    """
    Genuine Semantic Neural Embedding Engine powered by SentenceTransformers ('all-MiniLM-L6-v2').
    Produces 384-dimensional normalized dense vectors with real semantic clustering.
    Includes fallback to local deterministic vector transformation if neural model fails to load
    or LOW_MEMORY_MODE=true (lazy-loaded without importing chromadb/torch/transformers on boot).
    """
    def __init__(self, dimension: int = 384, model_name: Optional[str] = None):
        self.dimension = dimension
        self.model_name = model_name or settings.EMBEDDING_MODEL or "all-MiniLM-L6-v2"
        self._model = None

    @staticmethod
    def name() -> str:
        return "continuum_minilm_v2"

    def default_space(self) -> str:
        return "cosine"

    def supported_spaces(self) -> List[str]:
        return ["cosine", "l2", "ip"]

    def get_config(self) -> Dict[str, Any]:
        return {"dimension": self.dimension, "model_name": self.model_name}

    @staticmethod
    def build_from_config(config: Dict[str, Any]) -> "ContinuumEmbeddingFunction":
        return ContinuumEmbeddingFunction(
            dimension=int((config or {}).get("dimension", 384)),
            model_name=(config or {}).get("model_name"),
        )

    @staticmethod
    def validate_config(config: Dict[str, Any]) -> None:
        return None

    def validate_config_update(self, old_config: Dict[str, Any], new_config: Dict[str, Any]) -> None:
        return None

    def is_legacy(self) -> bool:
        return False

    def embed_query(self, input: Documents) -> Embeddings:
        return self.__call__(input)

    def _get_model(self):
        if settings.LOW_MEMORY_MODE:
            return None
        if self._model is None:
            try:
                os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
                import torch
                try:
                    torch.set_num_threads(1)
                except Exception:
                    pass
                from sentence_transformers import SentenceTransformer
                # Try local cached weights first for speed & offline reliability
                try:
                    self._model = SentenceTransformer(self.model_name, local_files_only=True)
                except Exception:
                    self._model = SentenceTransformer(self.model_name)
            except Exception as e:
                print(f"[EmbeddingService Warning] Could not load SentenceTransformer: {e}. Using local fallback.")
                self._model = False
        return self._model if self._model is not False else None

    def _generate_fallback_vector(self, text: str) -> List[float]:
        vec = [0.0] * self.dimension
        if not text:
            return vec

        cleaned = text.lower()
        words = re.findall(r'\b\w+\b', cleaned)
        if not words:
            return vec

        for i, word in enumerate(words):
            decay = 1.0 / (math.log2(i + 2))
            h_word = int(hashlib.sha256(word.encode('utf-8')).hexdigest(), 16)
            idx_w = h_word % self.dimension
            sign_w = 1.0 if ((h_word >> 8) & 1) else -1.0
            vec[idx_w] += 2.0 * decay * sign_w

            if len(word) >= 3:
                for k in range(len(word) - 2):
                    ngram = word[k:k+3]
                    h_ng = int(hashlib.md5(ngram.encode('utf-8')).hexdigest(), 16)
                    idx_ng = h_ng % self.dimension
                    sign_ng = 1.0 if ((h_ng >> 4) & 1) else -1.0
                    vec[idx_ng] += 0.8 * decay * sign_ng

        norm = math.sqrt(sum(x * x for x in vec))
        if norm > 0:
            return [x / norm for x in vec]
        return vec

    def embed_texts(self, input: Documents) -> List[List[float]]:
        """
        Generates pure JSON-serializable Python float lists of length self.dimension.
        Safe for direct REST serialization (e.g. Qdrant) without ChromaDB ndarray wrapping.
        """
        texts = list(input)
        model = self._get_model()
        if model is not None:
            try:
                vectors = model.encode(texts, normalize_embeddings=True)
                return [[float(x) for x in v.tolist()] for v in vectors]
            except Exception as e:
                print(f"[EmbeddingService Inference Error] {e}. Using local fallback.")

        return [
            [float(x) for x in self._generate_fallback_vector(doc)]
            for doc in texts
        ]

    def __call__(self, input: Documents) -> Embeddings:
        return self.embed_texts(input)

def get_embedding_function() -> ContinuumEmbeddingFunction:
    return ContinuumEmbeddingFunction()
