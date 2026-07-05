"""Tests for Mermaid diagram repair utilities."""
from app.utils.mermaid_sanitize import repair_mermaid_code

BROKEN_API_MAP = """graph TD
    subgraph RepoPaths["Repository Layout"]
    app["app/"]
    end
graph TD
    Client(["API Client"])
    subgraph APIEndpoints["API Endpoints"]
        subgraph main["main.py"]
            main_health_check["GET health_check()"]
        end
    end

    Client --> APIEndpoints
    APIEndpoints --> main_health_check
"""


def test_repair_duplicate_graph_and_api_map_edges():
    fixed = repair_mermaid_code(BROKEN_API_MAP, "API_MAP")
    assert fixed.count("graph TD") == 1
    assert "APIEndpoints -->" not in fixed
    assert "Client -->|GET| main_health_check" in fixed
    assert 'main_health_check["GET health_check()"]' in fixed


def test_dedupe_graph_header_only():
    code = "graph TD\nA --> B\ngraph TD\nC --> D"
    fixed = repair_mermaid_code(code)
    assert fixed.count("graph TD") == 1
    assert "C --> D" in fixed
