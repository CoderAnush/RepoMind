"""Shared repository structure helpers for docs, diagrams, and API generation."""
import os
import re
from typing import Any, Dict, List, Optional


def detect_stack(files: List[str], metadata: Dict[str, Any]) -> Dict[str, Any]:
    stack: Dict[str, Any] = {
        "has_frontend": False, "has_backend": False, "has_db": False,
        "has_docker": False, "has_tests": False,
        "frontend_tech": [], "backend_tech": [], "db_tech": [],
        "entry_files": [], "api_files": [], "model_files": [],
        "service_files": [], "test_files": [],
    }
    langs = metadata.get("languages", {})
    if langs:
        if any(l in langs for l in ["TypeScript", "React TypeScript", "JavaScript"]):
            stack["has_frontend"] = True
            stack["frontend_tech"].append("React / TypeScript")
        if "Python" in langs:
            stack["has_backend"] = True
            stack["backend_tech"].append("Python")
        if "Go" in langs:
            stack["has_backend"] = True
            stack["backend_tech"].append("Go")
        if "Java" in langs:
            stack["has_backend"] = True
            stack["backend_tech"].append("Java / Spring")

    for f in files:
        fl = f.lower()
        if any(e in fl for e in ["main.py", "app.py", "index.js", "server.js", "manage.py", "cli.py", "index.ts", "__main__"]):
            stack["entry_files"].append(f)
        if any(e in fl for e in ["router", "route", "api", "endpoint", "controller", "view", "handler"]):
            stack["api_files"].append(f)
        if any(e in fl for e in ["model", "schema", "entity", "orm", "table"]):
            stack["model_files"].append(f)
        if any(e in fl for e in ["service", "repository", "usecase", "domain", "manager"]):
            stack["service_files"].append(f)
        if any(e in fl for e in ["test_", "_test", "spec.", ".test.", ".spec."]):
            stack["test_files"].append(f)
        if any(e in fl for e in ["dockerfile", "docker-compose", "compose"]):
            stack["has_docker"] = True
        if any(e in fl for e in ["postgres", "mysql", "sqlite", "mongo", "redis"]):
            stack["has_db"] = True
            if "postgres" in fl:
                stack["db_tech"].append("PostgreSQL")
            elif "mongo" in fl:
                stack["db_tech"].append("MongoDB")
            elif "sqlite" in fl:
                stack["db_tech"].append("SQLite")
            elif "redis" in fl:
                stack["db_tech"].append("Redis")
        if any(e in fl for e in ["react", "vue", "svelte", "angular", "next", "vite", "webpack"]):
            stack["has_frontend"] = True
        if any(e in fl for e in ["fastapi", "flask", "django", "express", "spring", "rails", "gin"]):
            stack["has_backend"] = True
            if "fastapi" in fl:
                stack["backend_tech"].append("FastAPI")
            elif "flask" in fl:
                stack["backend_tech"].append("Flask")
            elif "django" in fl:
                stack["backend_tech"].append("Django")
            elif "express" in fl:
                stack["backend_tech"].append("Express.js")

    if stack["model_files"] and not stack["has_db"]:
        stack["has_db"] = True
    for key in ("frontend_tech", "backend_tech", "db_tech"):
        stack[key] = list(dict.fromkeys(stack[key]))
    return stack


def top_level_dirs(files: List[str], limit: int = 8) -> List[str]:
    counts: Dict[str, int] = {}
    for f in files:
        parts = f.replace("\\", "/").split("/")
        if len(parts) > 1:
            top = parts[0]
            counts[top] = counts.get(top, 0) + 1
    return [d for d, _ in sorted(counts.items(), key=lambda x: -x[1])[:limit]]


def detect_package_manager(files: List[str]) -> Dict[str, Any]:
    fl = [f.replace("\\", "/").lower() for f in files]
    if any("package.json" in f for f in fl):
        return {"type": "npm", "file": "package.json", "install": "npm install", "test": "npm test", "run": "npm run dev"}
    if any("pyproject.toml" in f for f in fl):
        return {"type": "poetry", "file": "pyproject.toml", "install": "pip install -e .", "test": "pytest", "run": "python -m app.main"}
    if any("requirements.txt" in f for f in fl):
        return {"type": "pip", "file": "requirements.txt", "install": "pip install -r requirements.txt", "test": "pytest", "run": "python main.py"}
    if any("go.mod" in f for f in fl):
        return {"type": "go", "file": "go.mod", "install": "go mod download", "test": "go test ./...", "run": "go run ."}
    if any("cargo.toml" in f for f in fl):
        return {"type": "cargo", "file": "Cargo.toml", "install": "cargo build", "test": "cargo test", "run": "cargo run"}
    return {"type": "unknown", "file": None, "install": "pip install -r requirements.txt", "test": "pytest", "run": "python main.py"}


def format_symbols_rich(symbols: List[Dict], limit: int = 50) -> str:
    api_first = sorted(
        symbols,
        key=lambda s: (0 if s.get("chunk_type") == "api_endpoint" else 1, s.get("file_path", "")),
    )
    lines = []
    for s in api_first[:limit]:
        parts = [f"`{s['symbol_name']}` ({s.get('chunk_type', 'symbol')} in `{s.get('file_path', '')}`)"]
        if s.get("decorators"):
            parts.append(f"decorators: {', '.join(s['decorators'][:3])}")
        if s.get("extends"):
            parts.append(f"extends: {', '.join(s['extends'][:3])}")
        lines.append("- " + " | ".join(parts))
    return "\n".join(lines)


def dir_responsibilities_table(files: List[str], limit: int = 8) -> str:
    dirs = top_level_dirs(files, limit)
    if not dirs:
        return "No subdirectories detected."
    lines = ["| Directory | Files | Typical Role |", "|-----------|-------|--------------|"]
    role_hints = {
        "app": "Application core / backend",
        "src": "Source code root",
        "frontend": "UI client",
        "backend": "Server-side logic",
        "tests": "Test suites",
        "docs": "Documentation",
        "scripts": "Automation scripts",
        "api": "HTTP route handlers",
    }
    for d in dirs:
        count = sum(1 for f in files if f.replace("\\", "/").startswith(d + "/"))
        role = role_hints.get(d.lower(), "Project module")
        lines.append(f"| `{d}/` | {count} | {role} |")
    return "\n".join(lines)


def language_breakdown(metadata: Dict[str, Any]) -> str:
    langs = metadata.get("languages", {})
    if not langs:
        return "Languages not detected."
    total = sum(langs.values()) or 1
    lines = []
    for lang, count in sorted(langs.items(), key=lambda x: -x[1])[:6]:
        pct = round(count / total * 100, 1)
        lines.append(f"- **{lang}**: {count} files ({pct}%)")
    return "\n".join(lines)


def get_run_command(stack: Dict[str, Any], pkg: Dict[str, Any], entry_files: List[str]) -> str:
    if "FastAPI" in stack.get("backend_tech", []):
        entry = entry_files[0] if entry_files else "app.main:app"
        module = entry.replace(".py", "").replace("/", ".").replace("\\", ".")
        if ":" not in module:
            module = f"{module}:app"
        return f"uvicorn {module} --reload --host 0.0.0.0 --port 8000"
    if stack.get("has_frontend") and pkg["type"] == "npm":
        return "npm run dev"
    if entry_files:
        return f"python {entry_files[0]}"
    return pkg.get("run", "python main.py")


def endpoint_method_from_decorators(decorators: List[str]) -> str:
    for dec in decorators or []:
        for m in ("get", "post", "put", "delete", "patch"):
            if m in dec.lower():
                return m.upper()
    return "GET"


def endpoints_from_symbols(symbols: List[Dict]) -> List[Dict[str, str]]:
    endpoints = []
    for s in symbols:
        if s.get("chunk_type") != "api_endpoint":
            continue
        endpoints.append({
            "file": s.get("file_path", ""),
            "method": endpoint_method_from_decorators(s.get("decorators") or []),
            "route": s.get("symbol_name", ""),
            "handler": s.get("symbol_name", ""),
        })
    return endpoints
