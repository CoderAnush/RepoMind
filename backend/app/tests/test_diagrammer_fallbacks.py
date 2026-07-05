"""Validate repo-aware diagram fallbacks without OpenAI."""
import os
import sys

os.environ["OPENAI_API_KEY"] = ""

from app.services.ingestion import IngestionService
from app.services.parser import CodeParser
from app.agents.diagrammer import DiagramAgent


def build_metadata(clone_path: str, max_files: int = 80) -> dict:
    structure = IngestionService.analyze_structure(clone_path)
    symbols = []
    files_scanned = 0

    for root, dirs, files in os.walk(clone_path):
        dirs[:] = [d for d in dirs if d not in {".git", "__pycache__", "node_modules", ".venv", "venv"}]
        for fname in files:
            if files_scanned >= max_files:
                break
            fpath = os.path.join(root, fname)
            ext = os.path.splitext(fname)[1].lower()
            if ext not in {".py", ".ts", ".tsx", ".js"}:
                continue
            chunks = CodeParser.chunk_file(fpath, clone_path)
            for chunk in chunks:
                if chunk.get("symbol_name") and len(symbols) < 200:
                    entry = {
                        "symbol_name": chunk["symbol_name"],
                        "chunk_type": chunk["chunk_type"],
                        "file_path": chunk["file_path"],
                    }
                    if chunk.get("dependencies"):
                        entry["dependencies"] = chunk["dependencies"]
                    if chunk.get("extends"):
                        entry["extends"] = chunk["extends"]
                    if chunk.get("decorators"):
                        entry["decorators"] = chunk["decorators"]
                    symbols.append(entry)
            files_scanned += 1
        if files_scanned >= max_files:
            break

    structure["extracted_symbols"] = symbols
    return structure


def main() -> int:
    clone_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    metadata = build_metadata(clone_path)
    agent = DiagramAgent()
    assert agent.llm is None, "Expected no LLM when OPENAI_API_KEY is unset"

    diagrams = agent.generate(
        "FastAPI Python backend with React frontend",
        "Layered architecture with agents and services",
        metadata,
    )

    assert len(diagrams) == 8, f"Expected 8 diagrams, got {len(diagrams)}"

    for d in diagrams:
        lines = d["code"].strip().splitlines()
        assert len(lines) >= 4, f"{d['diagram_type']} too short: {len(lines)} lines"
        print(f"=== {d['diagram_type']} ({len(lines)} lines) ===")
        print("\n".join(lines[:10]))
        print("...\n")

    all_code = " ".join(d["code"] for d in diagrams).lower()
    assert any(k in all_code for k in ("diagrammer", "main", "app", "backend")), (
        "Expected repo-specific file/symbol references in diagrams"
    )

    dep = next(d for d in diagrams if d["diagram_type"] == "DEPENDENCY")
    assert "graph" in dep["code"]

    cls = next(d for d in diagrams if d["diagram_type"] == "CLASS")
    assert "classDiagram" in cls["code"]

    seq = next(d for d in diagrams if d["diagram_type"] == "SEQUENCE")
    assert "sequenceDiagram" in seq["code"]

    component = next(d for d in diagrams if d["diagram_type"] == "COMPONENT")
    assert "graph" in component["code"]

    data_model = next(d for d in diagrams if d["diagram_type"] == "DATA_MODEL")
    assert "erDiagram" in data_model["code"]

    deployment = next(d for d in diagrams if d["diagram_type"] == "DEPLOYMENT")
    assert "graph" in deployment["code"]

    api_map = next(d for d in diagrams if d["diagram_type"] == "API_MAP")
    assert "graph" in api_map["code"]

    print("VALIDATION PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
