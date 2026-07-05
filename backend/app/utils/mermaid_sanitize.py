"""Sanitize and repair Mermaid diagram source before render."""
import re
from typing import List, Tuple


_GRAPH_HEADER = re.compile(r"^graph\s+(TD|TB|BT|RL|LR)\s*$", re.I)
_ENDPOINT_NODE = re.compile(r'^\s+(\w+)\["([^"]+)"\]\s*$')
_HTTP_METHODS = ("GET", "POST", "PUT", "DELETE", "PATCH")


def _dedupe_graph_headers(lines: List[str]) -> List[str]:
    out: List[str] = []
    seen_graph = False
    for line in lines:
        if _GRAPH_HEADER.match(line.strip()):
            if seen_graph:
                continue
            seen_graph = True
        out.append(line)
    return out


def _extract_endpoint_nodes(lines: List[str]) -> List[Tuple[str, str]]:
    nodes: List[Tuple[str, str]] = []
    for line in lines:
        match = _ENDPOINT_NODE.match(line)
        if not match:
            continue
        node_id, label = match.group(1), match.group(2)
        if any(method in label for method in _HTTP_METHODS):
            nodes.append((node_id, label))
    return nodes


def _infer_method(label: str) -> str:
    for method in _HTTP_METHODS:
        if method in label.upper():
            return method
    return "GET"


def _repair_api_map(code: str) -> str:
    """Flatten nested subgraph API maps that break Mermaid layout."""
    if "APIEndpoints -->" not in code and code.lower().count("graph td") <= 1:
        return code

    nodes = _extract_endpoint_nodes(code.splitlines())
    if not nodes:
        return code

    lines = ["graph TD", '    Client(["API Client"])']
    for node_id, label in nodes[:30]:
        method = _infer_method(label)
        safe_label = label.replace('"', "'")
        lines.append(f'    {node_id}["{safe_label}"]')
        lines.append(f"    Client -->|{method}| {node_id}")
    return "\n".join(lines)


def repair_mermaid_code(code: str, diagram_type: str = "") -> str:
    """Return Mermaid source safe for client-side layout compilation."""
    if not code or not code.strip():
        return code

    lines = _dedupe_graph_headers(code.splitlines())
    text = "\n".join(lines).strip()

    if diagram_type == "API_MAP":
        text = _repair_api_map(text)

    return text
