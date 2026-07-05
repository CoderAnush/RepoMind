from abc import ABC, abstractmethod
from typing import List, Optional
import json
import urllib.request
import urllib.error

from openai import OpenAI
from app.core.config import settings
from app.core.logging import logger


class BaseEmbeddingProvider(ABC):
    @abstractmethod
    def get_embedding(self, text: str) -> List[float]:
        """Generates embedding for a single text string."""
        pass

    @abstractmethod
    def get_embeddings(self, texts: List[str]) -> List[List[float]]:
        """Generates embeddings for a batch of text strings."""
        pass

    @abstractmethod
    def get_dimension(self) -> int:
        """Returns the dimensionality of the generated vector."""
        pass


class OpenAIEmbeddingProvider(BaseEmbeddingProvider):
    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.api_key = api_key or settings.OPENAI_API_KEY
        self.model = model or settings.EMBEDDING_MODEL

        if self.api_key:
            self.client = OpenAI(api_key=self.api_key)
        else:
            self.client = None
            logger.warning("No OPENAI_API_KEY provided. Embedding service will operate in mock fallback mode.")

    def get_embedding(self, text: str) -> List[float]:
        if not self.client:
            raise RuntimeError("OpenAI embedding client unavailable")
        response = self.client.embeddings.create(
            input=[text],
            model=self.model,
        )
        return response.data[0].embedding

    def get_embeddings(self, texts: List[str]) -> List[List[float]]:
        if not self.client:
            raise RuntimeError("OpenAI embedding client unavailable")
        response = self.client.embeddings.create(
            input=texts,
            model=self.model,
        )
        return [item.embedding for item in response.data]

    def get_dimension(self) -> int:
        return settings.EMBEDDING_DIMENSION


class GeminiEmbeddingProvider(BaseEmbeddingProvider):
    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.api_key = api_key or settings.GEMINI_API_KEY
        self.model = model or settings.GEMINI_EMBEDDING_MODEL

    def _embed_texts(self, texts: List[str]) -> List[List[float]]:
        if not self.api_key:
            raise RuntimeError("Gemini embedding client unavailable")

        vectors: List[List[float]] = []
        for text in texts:
            url = (
                f"{settings.GEMINI_API_BASE}/models/{self.model}:embedContent"
                f"?key={self.api_key}"
            )
            body = {
                "model": f"models/{self.model}",
                "content": {"parts": [{"text": text}]},
                "outputDimensionality": settings.EMBEDDING_DIMENSION,
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=60) as response:
                res_data = json.loads(response.read().decode("utf-8"))
            vectors.append(res_data["embedding"]["values"])
        return vectors

    def get_embedding(self, text: str) -> List[float]:
        return self._embed_texts([text])[0]

    def get_embeddings(self, texts: List[str]) -> List[List[float]]:
        return self._embed_texts(texts)

    def get_dimension(self) -> int:
        return settings.EMBEDDING_DIMENSION


class FallbackEmbeddingProvider(BaseEmbeddingProvider):
    def __init__(self):
        self.openai = OpenAIEmbeddingProvider() if settings.OPENAI_API_KEY else None
        self.gemini = GeminiEmbeddingProvider() if settings.GEMINI_API_KEY else None

    def get_embedding(self, text: str) -> List[float]:
        if self.openai:
            try:
                return self.openai.get_embedding(text)
            except Exception as e:
                logger.error(f"OpenAI embedding failed, trying Gemini fallback: {str(e)}")
        if self.gemini:
            try:
                return self.gemini.get_embedding(text)
            except Exception as e:
                logger.error(f"Gemini embedding failed: {str(e)}")
        return self._mock_embedding(text)

    def get_embeddings(self, texts: List[str]) -> List[List[float]]:
        if self.openai:
            try:
                return self.openai.get_embeddings(texts)
            except Exception as e:
                logger.error(f"OpenAI embeddings batch failed, trying Gemini fallback: {str(e)}")
        if self.gemini:
            try:
                return self.gemini.get_embeddings(texts)
            except Exception as e:
                logger.error(f"Gemini embeddings batch failed: {str(e)}")
        return [self._mock_embedding(t) for t in texts]

    def get_dimension(self) -> int:
        return settings.EMBEDDING_DIMENSION

    def _mock_embedding(self, text: str) -> List[float]:
        import hashlib

        h = hashlib.sha256(text.encode("utf-8")).digest()
        dim = self.get_dimension()
        vector = []
        for i in range(dim):
            val = (h[i % len(h)] * (i + 1)) % 1000 - 500
            vector.append(float(val))

        magnitude = sum(x**2 for x in vector) ** 0.5
        if magnitude > 0:
            vector = [x / magnitude for x in vector]
        return vector


def get_embedding_provider() -> BaseEmbeddingProvider:
    return FallbackEmbeddingProvider()
