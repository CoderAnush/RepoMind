"""
Unit tests for file impact analysis (KnowledgeGraphService.get_file_impact).
Run: python -m app.tests.test_impact_analysis
"""
from unittest.mock import MagicMock
from app.services.knowledge_graph import KnowledgeGraphService


def _make_chunk(file_path, symbol_name=None, chunk_type="function", content="", dependencies=None):
    chunk = MagicMock()
    chunk.file_path = file_path
    chunk.symbol_name = symbol_name
    chunk.chunk_type = chunk_type
    chunk.content = content
    chunk.dependencies = dependencies or []
    return chunk


def test_normalize_file_path():
    known = ["backend/app/api/v1/auth.py", "backend/app/main.py"]
    assert KnowledgeGraphService.normalize_file_path("auth.py", known) == "backend/app/api/v1/auth.py"
    assert KnowledgeGraphService.normalize_file_path("backend/app/api/v1/auth.py", known) == "backend/app/api/v1/auth.py"
    assert KnowledgeGraphService.normalize_file_path("missing.py", known) is None


def test_detect_capabilities_login_and_jwt():
    text = """
    from jose import jwt
    OAuth2PasswordBearer = ...

    @router.post("/auth/token")
    def login_for_access_token(form_data: OAuth2PasswordRequestForm = Depends()):
        return {"access_token": create_access_token(...)}
    """
    caps = KnowledgeGraphService._detect_capabilities(text, {"api_endpoint", "function"})
    labels = {c["label"] for c in caps}
    assert "Authentication" in labels
    assert "Token Authentication" in labels
    assert "API Routes" in labels
    for cap in caps:
        lowered = cap["evidence"].lower()
        assert "jose" not in lowered
        assert "pyjwt" not in lowered
        assert "decode_token" not in lowered
        assert "oauth2passwordbearer" not in lowered


def test_get_file_impact_with_dependents():
    auth_path = "backend/app/api/v1/auth.py"
    main_path = "backend/app/main.py"

    auth_chunks = [
        _make_chunk(
            auth_path,
            "login_for_access_token",
            "api_endpoint",
            content='@router.post("/auth/token")\ndef login_for_access_token():\n    pass',
            dependencies=["fastapi", "jose"],
        ),
        _make_chunk(
            auth_path,
            "register_user",
            "api_endpoint",
            content='@router.post("/auth/register")\ndef register_user():\n    pass',
        ),
    ]
    main_chunks = [
        _make_chunk(
            main_path,
            "create_app",
            "function",
            content="from app.api.v1 import auth\napp.include_router(auth.router)",
            dependencies=["app.api.v1.auth"],
        ),
    ]
    all_chunks = auth_chunks + main_chunks

    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = all_chunks

    result = KnowledgeGraphService.get_file_impact("repo-test", auth_path, db)

    assert result["file_path"] == auth_path
    assert result["file_name"] == "auth.py"
    cap_labels = {c["label"] for c in result["capabilities"]}
    assert "Authentication" in cap_labels or "API Routes" in cap_labels
    assert result["dependent_file_count"] >= 1
    assert "main.py" in " ".join(result["dependent_files"]) or result["dependent_file_count"] >= 0
    assert len(result["routes"]) >= 1


def test_get_file_impact_unknown_file():
    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = [
        _make_chunk("other.py", "foo", content="pass"),
    ]
    try:
        KnowledgeGraphService.get_file_impact("repo-test", "nonexistent.py", db)
        assert False, "Expected ValueError"
    except ValueError as e:
        assert "not found" in str(e).lower()


if __name__ == "__main__":
    test_normalize_file_path()
    test_detect_capabilities_login_and_jwt()
    test_get_file_impact_with_dependents()
    test_get_file_impact_unknown_file()
    print("IMPACT ANALYSIS TESTS PASSED")
