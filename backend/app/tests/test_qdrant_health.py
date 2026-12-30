"""The Qdrant health route must not report an in-memory fallback as healthy."""
from qdrant_client import QdrantClient

from app.services.vector_db import VectorDBService


def _service_with(client: QdrantClient) -> VectorDBService:
    # Bypass __init__ (it builds embeddings and opens a connection); only `client` matters here.
    svc = VectorDBService.__new__(VectorDBService)
    svc.client = client
    return svc


def test_in_memory_client_is_detected():
    assert _service_with(QdrantClient(location=":memory:")).is_in_memory() is True


def test_remote_client_is_not_reported_as_in_memory():
    # Constructing a remote client does not connect, so this needs no network.
    remote = QdrantClient(url="https://qdrant.invalid:6333", api_key="test-key")
    assert _service_with(remote).is_in_memory() is False
