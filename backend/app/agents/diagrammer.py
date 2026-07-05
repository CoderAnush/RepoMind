import re
import os
from typing import Dict, Any, List, Optional, Tuple
from langchain_core.prompts import ChatPromptTemplate
from app.core.config import settings
from app.core.logging import logger
from app.services.chat_llm import has_chat_provider, invoke_prompt_template
from app.utils.mermaid_sanitize import repair_mermaid_code


class DiagramAgent:
    def __init__(self, llm=None):
        self.llm = llm
        self.use_llm = llm is not None or has_chat_provider()

    def generate(self, summary: str, architecture: str, metadata: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Generates Mermaid Diagrams mapping system structural interactions.
        Generates: ARCHITECTURE, DEPENDENCY, CLASS, SEQUENCE,
                   COMPONENT, DATA_MODEL, DEPLOYMENT, API_MAP.
        """
        logger.info("Running DiagramAgent...")

        symbols = metadata.get("extracted_symbols", [])
        files = metadata.get("file_list", [])

        symbols_summary = "\n".join([
            f"- `{s['symbol_name']}` ({s['chunk_type']} in `{s['file_path']}`)"
            for s in symbols[:40]
        ])
        files_summary = "\n".join([f"- `{f}`" for f in files[:40]])

        diagrams = []

        configs = [
            {
                "type": "ARCHITECTURE",
                "prompt": (
                    "You are a Cloud Solution Diagrammer.\n"
                    "Generate a valid MERMAID system architecture graph (graph TD) matching this description:\n"
                    "Stack Summary: {summary}\n"
                    "Architecture: {architecture}\n"
                    "Files:\n{files}\n"
                    "Rules:\n"
                    "- Use subgraphs for layers: Frontend, Backend, Data Layer, External Services.\n"
                    "- Show real tech components inferred from the stack.\n"
                    "- Node IDs must only contain letters, digits, and underscores.\n"
                    "- Only return the raw mermaid markdown fenced block starting with ```mermaid."
                ),
                "fallback": self._fallback_architecture
            },
            {
                "type": "DEPENDENCY",
                "prompt": (
                    "You are a Software Architect.\n"
                    "Generate a valid MERMAID dependency graph (graph TD) showing module dependencies.\n"
                    "Files:\n{files}\n"
                    "Rules:\n"
                    "- Group by layer (API, Service, Model, Utility).\n"
                    "- Node IDs must only contain letters, digits, and underscores.\n"
                    "- Only return the raw mermaid markdown fenced block starting with ```mermaid."
                ),
                "fallback": self._fallback_dependency
            },
            {
                "type": "CLASS",
                "prompt": (
                    "You are an Object-Oriented Designer.\n"
                    "Generate a valid MERMAID class diagram (classDiagram) reflecting classes and their methods:\n"
                    "AST Symbols:\n{symbols}\n"
                    "Rules:\n"
                    "- Show inheritance/composition where implied.\n"
                    "- Class names must be alphanumeric identifiers only.\n"
                    "- Only return the raw mermaid markdown fenced block starting with ```mermaid."
                ),
                "fallback": self._fallback_class
            },
            {
                "type": "SEQUENCE",
                "prompt": (
                    "You are a Systems Analyst.\n"
                    "Generate a valid MERMAID sequence diagram (sequenceDiagram) showing the main request-response execution flow.\n"
                    "Use these main symbols:\n{symbols}\n"
                    "Rules:\n"
                    "- Show realistic participants: User, Frontend/CLI, Core Service, Database.\n"
                    "- Use actual function/class names where possible.\n"
                    "- Only return the raw mermaid markdown fenced block starting with ```mermaid."
                ),
                "fallback": self._fallback_sequence
            },
            {
                "type": "COMPONENT",
                "prompt": (
                    "You are a Software Architect.\n"
                    "Generate a valid MERMAID component diagram (graph TB) grouping files by folder/package.\n"
                    "Files:\n{files}\n"
                    "Rules:\n"
                    "- Use subgraphs for each major directory.\n"
                    "- Show key modules within each component.\n"
                    "- Node IDs must only contain letters, digits, and underscores.\n"
                    "- Only return the raw mermaid markdown fenced block starting with ```mermaid."
                ),
                "fallback": self._fallback_component
            },
            {
                "type": "DATA_MODEL",
                "prompt": (
                    "You are a Data Architect.\n"
                    "Generate a valid MERMAID ER diagram (erDiagram) from model/schema classes:\n"
                    "AST Symbols:\n{symbols}\n"
                    "Rules:\n"
                    "- Use actual class/entity names from the codebase.\n"
                    "- Show relationships between entities.\n"
                    "- Only return the raw mermaid markdown fenced block starting with ```mermaid."
                ),
                "fallback": self._fallback_data_model
            },
            {
                "type": "DEPLOYMENT",
                "prompt": (
                    "You are a DevOps Engineer.\n"
                    "Generate a valid MERMAID deployment diagram (graph LR) from infrastructure files.\n"
                    "Files:\n{files}\n"
                    "Stack Summary: {summary}\n"
                    "Rules:\n"
                    "- Show containers, services, databases, and reverse proxies.\n"
                    "- Only return the raw mermaid markdown fenced block starting with ```mermaid."
                ),
                "fallback": self._fallback_deployment
            },
            {
                "type": "API_MAP",
                "prompt": (
                    "You are an API Architect.\n"
                    "Generate a valid MERMAID API route map (graph TD) from endpoint symbols:\n"
                    "AST Symbols:\n{symbols}\n"
                    "Rules:\n"
                    "- Show HTTP methods and route handler function names.\n"
                    "- Group by router/module file.\n"
                    "- Only return the raw mermaid markdown fenced block starting with ```mermaid."
                ),
                "fallback": self._fallback_api_map
            }
        ]

        for config in configs:
            code = ""
            if self.use_llm:
                try:
                    prompt = ChatPromptTemplate.from_template(config["prompt"])
                    variables = {
                        "summary": summary,
                        "architecture": architecture,
                        "files": files_summary,
                        "symbols": symbols_summary
                    }
                    if self.llm:
                        code = (prompt | self.llm).invoke(variables).content
                    else:
                        code = invoke_prompt_template(prompt, variables)
                    code = self._clean_mermaid(code)
                    if len(code.strip().splitlines()) < 4:
                        raise ValueError("LLM diagram too short, falling back")
                    if not self._is_repo_aware(code, files):
                        raise ValueError("LLM diagram not repo-aware, falling back")
                except Exception as e:
                    logger.error(f"Failed to generate {config['type']} diagram via LLM: {str(e)}")
                    code = config["fallback"](files, symbols, metadata)
            else:
                code = config["fallback"](files, symbols, metadata)

            code = self._ensure_repo_markers(code, files)
            code = repair_mermaid_code(code, config["type"])

            diagrams.append({
                "diagram_type": config["type"],
                "format": "MERMAID",
                "code": code
            })

        return diagrams

    def _clean_mermaid(self, text: str) -> str:
        if "```mermaid" in text:
            text = text.split("```mermaid")[1].split("```")[0]
        elif "```" in text:
            text = text.split("```")[1].split("```")[0]
        return text.strip()

    def _is_repo_aware(self, code: str, files: List[str]) -> bool:
        """True when diagram references repository paths or known layout markers."""
        code_lower = code.lower()
        if any(m in code_lower for m in ("backend", "frontend", "repomind", "app/")):
            return True
        for path in files[:40]:
            norm = path.replace("\\", "/")
            parts = norm.split("/")
            if parts and parts[0].lower() in code_lower:
                return True
            if len(parts) >= 2 and f"{parts[0]}/{parts[1]}".lower() in code_lower:
                return True
        return False

    def _ensure_repo_markers(self, code: str, files: List[str]) -> str:
        """Inject repository path markers when diagram output lacks repo-specific references."""
        if self._is_repo_aware(code, files):
            return code
        top = self._top_level_dirs(files, 4)
        layout = ", ".join(f"{d}/" for d in top) if top else "backend/app, frontend"
        stripped = code.lstrip()
        if stripped.startswith(("classDiagram", "erDiagram", "sequenceDiagram")):
            return f"%% Repository layout: {layout}\n{code}"

        marker_lines = ['    subgraph RepoPaths["Repository Layout"]']
        for d in top[:4]:
            marker_lines.append(f'        {self._clean_id(d)}["{self._sanitize_label(d)}/"]')
        if not top:
            marker_lines.append('        backend["backend/"]')
            marker_lines.append('        frontend["frontend/"]')
        marker_lines.append("    end")
        marker_block = "\n".join(marker_lines)

        code_lines = code.splitlines()
        if code_lines and re.match(r"^graph\s+(TD|TB|BT|RL|LR)\s*$", code_lines[0].strip(), re.I):
            return code_lines[0] + "\n" + marker_block + "\n" + "\n".join(code_lines[1:])

        return "graph TD\n" + marker_block + "\n" + code

    def _clean_id(self, name: str) -> str:
        """Sanitize a name to a valid Mermaid node identifier."""
        return re.sub(r'[^a-zA-Z0-9_]', '_', name).strip('_') or "node"

    def _sanitize_label(self, text: str) -> str:
        """Escape characters that break Mermaid node labels."""
        return text.replace('"', "'").replace("[", "(").replace("]", ")")

    def _class_name(self, symbol_name: str) -> str:
        name = re.sub(r'[^a-zA-Z0-9]', '', symbol_name) or "Class"
        if not name[0].isalpha():
            name = "C" + name
        return name

    def _top_level_dirs(self, files: List[str], limit: int = 6) -> List[str]:
        """Return top-level directory paths with the most files."""
        counts: Dict[str, int] = {}
        for f in files:
            parts = f.replace("\\", "/").split("/")
            if len(parts) > 1:
                top = parts[0]
                counts[top] = counts.get(top, 0) + 1
        return [d for d, _ in sorted(counts.items(), key=lambda x: -x[1])[:limit]]

    def _resolve_import_to_file(self, dep: str, files: List[str]) -> Optional[str]:
        """Map an import string to a file path within the repository."""
        dep = dep.strip()
        if not dep:
            return None

        norm_files = [f.replace("\\", "/") for f in files]
        resolver: Dict[str, str] = {}
        for file_path in norm_files:
            dot_path = file_path.replace(".py", "").replace(".ts", "").replace(".tsx", "").replace(".js", "")
            dot_path = dot_path.replace("/", ".")
            resolver[dot_path] = file_path
            parts = dot_path.split(".")
            for i in range(len(parts)):
                suffix = ".".join(parts[i:])
                resolver[suffix] = file_path
            base = os.path.basename(file_path)
            resolver[base] = file_path
            resolver[os.path.splitext(base)[0]] = file_path

        candidates = [dep, dep.split(".")[-1]]
        if dep.startswith("from "):
            dep = dep.replace("from ", "").split(" import")[0].strip()
            candidates.insert(0, dep)
        elif dep.startswith("import "):
            dep = dep.replace("import ", "").split(",")[0].strip()
            candidates.insert(0, dep)

        for key in candidates:
            if key in resolver:
                return resolver[key]
            for dot_path, file_path in resolver.items():
                if dot_path.endswith(key) or key.endswith(dot_path.split(".")[-1]):
                    return file_path
        return None

    def _build_import_edges(self, symbols: List[Dict], files: List[str]) -> List[Tuple[str, str]]:
        """Build directed edges from parsed import dependencies."""
        edges: List[Tuple[str, str]] = []
        seen: set = set()
        file_set = set(f.replace("\\", "/") for f in files)

        deps_by_file: Dict[str, List[str]] = {}
        for sym in symbols:
            fp = sym.get("file_path", "")
            deps = sym.get("dependencies") or []
            if fp and deps:
                deps_by_file.setdefault(fp, []).extend(deps)

        for src_file, deps in deps_by_file.items():
            src_id = self._clean_id(os.path.splitext(os.path.basename(src_file))[0])
            for dep in deps:
                dst_file = self._resolve_import_to_file(dep, files)
                if not dst_file or dst_file.replace("\\", "/") == src_file.replace("\\", "/"):
                    continue
                if dst_file.replace("\\", "/") not in file_set:
                    continue
                dst_id = self._clean_id(os.path.splitext(os.path.basename(dst_file))[0])
                key = (src_id, dst_id)
                if key not in seen and src_id != dst_id:
                    seen.add(key)
                    edges.append(key)
        return edges[:20]

    def _detect_stack(self, files: List[str], metadata: Dict[str, Any]) -> Dict[str, Any]:
        """Heuristically detect tech stack from file names and metadata."""
        stack = {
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
            if "Ruby" in langs:
                stack["has_backend"] = True
                stack["backend_tech"].append("Ruby on Rails")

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

        stack["frontend_tech"] = list(dict.fromkeys(stack["frontend_tech"]))
        stack["backend_tech"] = list(dict.fromkeys(stack["backend_tech"]))
        stack["db_tech"] = list(dict.fromkeys(stack["db_tech"]))
        return stack

    def _fallback_architecture(self, files: List[str], symbols: List[Dict], metadata: Dict[str, Any]) -> str:
        """Generates a rich, repository-aware system architecture diagram."""
        stack = self._detect_stack(files, metadata)
        api_endpoints = [s for s in symbols if s.get("chunk_type") == "api_endpoint"]
        top_dirs = self._top_level_dirs(files)

        entry = "main"
        if stack["entry_files"]:
            entry = self._sanitize_label(os.path.basename(stack["entry_files"][0]))

        has_api = bool(stack["api_files"]) or bool(api_endpoints)
        has_svc = bool(stack["service_files"])
        has_models = bool(stack["model_files"])
        frontend_label = self._sanitize_label(" · ".join(stack["frontend_tech"]) if stack["frontend_tech"] else "Frontend Client")
        backend_label = self._sanitize_label(" · ".join(stack["backend_tech"]) if stack["backend_tech"] else "Application Server")
        db_label = self._sanitize_label(" · ".join(stack["db_tech"]) if stack["db_tech"] else "Database")

        lines = ["graph TD"]

        if top_dirs:
            lines.append("")
            lines.append(f'    subgraph RepoStructure["Repository Layout"]')
            for d in top_dirs[:4]:
                dir_id = self._clean_id(d)
                lines.append(f'        {dir_id}["{self._sanitize_label(d)}/"]')
            lines.append("    end")

        if stack["has_frontend"] and stack["has_backend"]:
            lines += [
                "",
                '    User(["User / Browser"])',
                "",
                f'    subgraph Frontend["{frontend_label}"]',
                '        UI["Web UI / Client Interface"]',
                "    end",
                "",
                f'    subgraph Backend["Backend - {backend_label}"]',
                f'        Entry["{entry} - Application Entry"]',
            ]
            if has_api:
                api_base = self._sanitize_label(os.path.basename(stack["api_files"][0])) if stack["api_files"] else "API Routes"
                lines.append(f'        Router["{api_base} - API Routes"]')
            if api_endpoints:
                ep = api_endpoints[0]
                ep_name = self._sanitize_label(ep["symbol_name"])
                lines.append(f'        Endpoint["{ep_name}() endpoint"]')
            if has_svc:
                svc_base = self._sanitize_label(os.path.basename(stack["service_files"][0]))
                lines.append(f'        Service["{svc_base} - Business Logic"]')
            if has_models:
                mdl_base = self._sanitize_label(os.path.basename(stack["model_files"][0]))
                lines.append(f'        Model["{mdl_base} - Data Models"]')
            lines.append("    end")
            if stack["has_db"]:
                lines += [
                    "",
                    '    subgraph DataLayer["Data Layer"]',
                    f'        DB[("{db_label}")]',
                    "    end",
                ]
            lines += [
                "",
                '    User -->|"HTTP Request"| UI',
                '    UI -->|"REST API"| Entry',
            ]
            if has_api:
                lines.append("    Entry --> Router")
                if api_endpoints:
                    lines.append("    Router --> Endpoint")
                if has_svc:
                    lines.append("    Router --> Service")
                    if has_models and stack["has_db"]:
                        lines.append("    Service --> Model")
                        lines.append('    Model -->|"SQL / Query"| DB')
            elif has_svc and stack["has_db"]:
                lines.append("    Entry --> Service")
                lines.append('    Service -->|"Query"| DB')

        elif stack["has_backend"]:
            lines += [
                "",
                '    User(["User / Client / CLI"])',
                "",
                f'    subgraph App["Application - {backend_label}"]',
                f'        Entry["{entry} - Entrypoint"]',
            ]
            if has_api:
                lines.append('        Router["API / Route Layer"]')
            if api_endpoints:
                ep_name = self._sanitize_label(api_endpoints[0]["symbol_name"])
                lines.append(f'        Endpoint["{ep_name}()"]')
            if has_svc:
                lines.append('        Service["Service / Business Logic"]')
            if has_models:
                lines.append('        Model["Data Models / Entities"]')
            lines.append('        Core["Core Utility Modules"]')
            lines.append("    end")
            if stack["has_db"]:
                lines.append(f'    DB[("{db_label}")]')
            lines.append('    User -->|"Invokes"| Entry')
            if has_api:
                lines.append("    Entry --> Router")
                if has_svc:
                    lines.append("    Router --> Service")
            elif has_svc:
                lines.append("    Entry --> Service")
            lines.append("    Entry --> Core")
            if has_models and stack["has_db"]:
                lines.append("    Service --> Model")
                lines.append('    Model -->|"Persist / Query"| DB')
        else:
            entry_file = self._sanitize_label(os.path.basename(files[0])) if files else "Main"
            lines += [
                "",
                '    User(["User"])',
                f'    Entry["{entry_file} - Entry Module"]',
                '    Core["Core Logic"]',
                '    Output["Output / Result"]',
                '    User -->|"Input"| Entry',
                "    Entry --> Core",
                "    Core --> Output",
                "    Output --> User",
            ]

        return "\n".join(lines)

    def _fallback_dependency(self, files: List[str], symbols: List[Dict], metadata: Dict[str, Any]) -> str:
        """Generates a layered module dependency diagram from imports and file structure."""
        stack = self._detect_stack(files, metadata)
        import_edges = self._build_import_edges(symbols, files)

        layers: Dict[str, List] = {
            "Entry": [], "API": [], "Agent": [],
            "Service": [], "Model": [], "Utility": [],
        }

        code_exts = {".py", ".js", ".ts", ".tsx", ".go", ".java", ".rb", ".cs", ".rs"}
        node_labels: Dict[str, str] = {}

        for f in files:
            fl = f.lower()
            ext = os.path.splitext(f)[1].lower()
            if ext not in code_exts:
                continue
            base = os.path.basename(f)
            clean = self._clean_id(os.path.splitext(base)[0])
            node_labels[clean] = self._sanitize_label(base)

            if any(e in fl for e in ["main.", "app.", "index.", "server.", "manage.", "cli.", "__main__"]):
                layers["Entry"].append((clean, base))
            elif any(e in fl for e in ["router", "route", "api", "endpoint", "controller", "view", "handler"]):
                layers["API"].append((clean, base))
            elif any(e in fl for e in ["agent", "orchestrat", "pipeline", "workflow"]):
                layers["Agent"].append((clean, base))
            elif any(e in fl for e in ["service", "repository", "usecase", "domain", "manager"]):
                layers["Service"].append((clean, base))
            elif any(e in fl for e in ["model", "schema", "entity", "orm", "table", "models"]):
                layers["Model"].append((clean, base))
            else:
                layers["Utility"].append((clean, base))

        lines = ["graph TD"]

        for layer_name, items in layers.items():
            if not items:
                continue
            lines.append("")
            lines.append(f"    subgraph {layer_name}[{layer_name} Layer]")
            for clean_id, label in items[:5]:
                lines.append(f'        {clean_id}["{self._sanitize_label(label)}"]')
            lines.append("    end")

        lines.append("")

        if import_edges:
            for src, dst in import_edges:
                lines.append(f"    {src} -->|imports| {dst}")
        else:
            layer_order = ["Entry", "API", "Agent", "Service", "Model", "Utility"]
            active = [l for l in layer_order if layers[l]]
            for i in range(len(active) - 1):
                src = layers[active[i]][0][0]
                dst = layers[active[i + 1]][0][0]
                lines.append(f"    {src} -->|uses| {dst}")

        if stack["has_db"]:
            db_label = self._sanitize_label(" / ".join(stack["db_tech"]) if stack["db_tech"] else "Database")
            lines.append(f'    DB[("{db_label}")]')
            for target_layer in ["Model", "Service", "API"]:
                if layers[target_layer]:
                    lines.append(f"    {layers[target_layer][0][0]} -->|query| DB")
                    break

        if len(lines) <= 2:
            valid_files = [f for f in files if f.endswith((".py", ".js", ".ts", ".tsx"))][:6]
            if len(valid_files) >= 2:
                for i in range(len(valid_files) - 1):
                    f1 = self._clean_id(os.path.splitext(os.path.basename(valid_files[i]))[0])
                    f2 = self._clean_id(os.path.splitext(os.path.basename(valid_files[i + 1]))[0])
                    lines.append(f'    {f1}["{self._sanitize_label(valid_files[i])}"] --> {f2}["{self._sanitize_label(valid_files[i + 1])}"]')
            else:
                lines.append('    Core["Core Module"] --> Helper["Helper Library"]')

        return "\n".join(lines)

    def _fallback_class(self, files: List[str], symbols: List[Dict], metadata: Dict[str, Any]) -> str:
        """Generates a class diagram from AST-extracted symbols."""
        classes = [s for s in symbols if s.get("chunk_type") == "class"]
        methods = [s for s in symbols if s.get("chunk_type") in ("function", "api_endpoint")]
        lines = ["classDiagram"]

        if not classes:
            stack = self._detect_stack(files, metadata)
            funcs = [s for s in symbols if s.get("chunk_type") in ("function", "api_endpoint")]
            if funcs:
                for fn in funcs[:5]:
                    name = self._class_name(fn["symbol_name"])
                    lines += [f"    class {name} {{", f"        +{fn['symbol_name']}()", "    }"]
                return "\n".join(lines)

            placeholder = []
            for f in (stack["model_files"] + stack["service_files"])[:5]:
                name = re.sub(r'[^a-zA-Z0-9]', '', os.path.splitext(os.path.basename(f))[0].title()) or "Module"
                placeholder.append(name)
            if not placeholder and files:
                placeholder = [self._class_name(os.path.splitext(os.path.basename(files[0]))[0])]
            if not placeholder:
                placeholder = ["CoreModule", "DataHandler", "Processor"]
            for cls in placeholder[:5]:
                lines += [f"    class {cls} {{", "        +__init__()", "        +run()", "    }"]
            if len(placeholder) >= 2:
                lines.append(f"    {placeholder[0]} --> {placeholder[1]} : uses")
            return "\n".join(lines)

        methods_by_file: Dict[str, List] = {}
        for m in methods:
            methods_by_file.setdefault(m["file_path"], []).append(m)

        rendered: Dict[str, str] = {}
        for cls in classes[:8]:
            cls_name = self._class_name(cls["symbol_name"])
            rendered[cls["symbol_name"]] = cls_name
            lines.append(f"    class {cls_name} {{")
            for m in methods_by_file.get(cls["file_path"], [])[:6]:
                m_name = re.sub(r'[^a-zA-Z0-9_]', '_', m["symbol_name"])
                vis = "-" if m_name.startswith("_") else "+"
                lines.append(f"        {vis}{m_name}()")
            lines.append("    }")
            lines.append("")

        for cls in classes[:8]:
            cls_name = rendered.get(cls["symbol_name"])
            if not cls_name:
                continue
            for base in cls.get("extends") or []:
                base_name = self._class_name(base)
                lines.append(f"    {base_name} <|-- {cls_name}")

        rendered_names = list(rendered.values())
        for i in range(min(len(rendered_names) - 1, 3)):
            if not any(
                cls.get("extends")
                for cls in classes
                if rendered.get(cls["symbol_name"]) == rendered_names[i + 1]
            ):
                lines.append(f"    {rendered_names[i]} --> {rendered_names[i + 1]} : uses")

        return "\n".join(lines)

    def _fallback_sequence(self, files: List[str], symbols: List[Dict], metadata: Dict[str, Any]) -> str:
        """Generates a realistic request-response sequence diagram using real symbols."""
        stack = self._detect_stack(files, metadata)
        api_endpoints = [s for s in symbols if s.get("chunk_type") == "api_endpoint"]
        funcs = [s for s in symbols if s.get("chunk_type") == "function"]

        lines = ["sequenceDiagram"]
        lines.append("    actor User as User")
        participants: List[Tuple[str, str]] = []

        if stack["has_frontend"]:
            participants.append(("FE", "Frontend UI"))

        if stack["entry_files"]:
            entry_base = os.path.splitext(os.path.basename(stack["entry_files"][0]))[0]
            entry_id = re.sub(r'[^a-zA-Z0-9_]', '_', entry_base)
            participants.append((entry_id, entry_base))
        elif funcs:
            fn = funcs[0]
            fn_id = re.sub(r'[^a-zA-Z0-9_]', '_', fn["symbol_name"])
            participants.append((fn_id, fn["symbol_name"]))

        if api_endpoints:
            ep = api_endpoints[0]
            ep_id = re.sub(r'[^a-zA-Z0-9_]', '_', ep["symbol_name"])
            participants.append((ep_id, f"{ep['symbol_name']}()"))
        elif stack["api_files"]:
            api_base = os.path.splitext(os.path.basename(stack["api_files"][0]))[0]
            api_id = re.sub(r'[^a-zA-Z0-9_]', '_', api_base)
            participants.append((api_id, api_base))

        if stack["service_files"]:
            svc_base = os.path.splitext(os.path.basename(stack["service_files"][0]))[0]
            svc_id = re.sub(r'[^a-zA-Z0-9_]', '_', svc_base)
            participants.append((svc_id, svc_base))
        elif len(funcs) > 1:
            fn2 = funcs[1]
            fn2_id = re.sub(r'[^a-zA-Z0-9_]', '_', fn2["symbol_name"])
            participants.append((fn2_id, fn2["symbol_name"]))

        if stack["has_db"]:
            db_label = stack["db_tech"][0] if stack["db_tech"] else "Database"
            participants.append(("DB", db_label))

        if not participants:
            f1 = funcs[0]["symbol_name"] if funcs else "main"
            f2 = funcs[1]["symbol_name"] if len(funcs) > 1 else "process_data"
            return (
                "sequenceDiagram\n"
                "    actor User as Client User\n"
                "    participant App as Application Execution\n"
                f"    participant Func1 as {f1}\n"
                f"    participant Func2 as {f2}\n\n"
                "    User->>App: Run program commands\n"
                f"    App->>Func1: Invoke {f1}\n"
                f"    Func1->>Func2: Call {f2}\n"
                f"    Func2-->>Func1: Return result\n"
                "    Func1-->>App: Return success\n"
                "    App-->>User: Display output"
            )

        for pid, label in participants:
            lines.append(f"    participant {pid} as {label}")

        lines.append("")

        flow_verbs = ["Submit request", "Route to handler", "Execute endpoint", "Run business logic", "Query data"]
        ret_verbs = ["Return response", "Return result", "Return data rows"]

        prev = "User"
        for i, (pid, label) in enumerate(participants):
            verb = flow_verbs[min(i, len(flow_verbs) - 1)]
            if i == 0 and stack["entry_files"]:
                verb = f"Invoke {label}"
            elif api_endpoints and pid == re.sub(r'[^a-zA-Z0-9_]', '_', api_endpoints[0]["symbol_name"]):
                verb = f"Call {api_endpoints[0]['symbol_name']}()"
            lines.append(f"    {prev}->>{pid}: {verb}")
            prev = pid

        prev_list = ["User"] + [p[0] for p in participants]
        for i in range(len(prev_list) - 1, 0, -1):
            lines.append(f"    {prev_list[i]}-->>{prev_list[i - 1]}: {ret_verbs[min(len(prev_list) - 1 - i, len(ret_verbs) - 1)]}")

        return "\n".join(lines)

    def _build_dir_tree(self, files: List[str], depth: int = 2) -> Dict[str, List[str]]:
        """Group files under directory paths up to `depth` levels."""
        tree: Dict[str, List[str]] = {}
        for f in files:
            parts = f.replace("\\", "/").split("/")
            if len(parts) <= 1:
                tree.setdefault("root", []).append(parts[0])
                continue
            dir_path = "/".join(parts[:depth])
            tree.setdefault(dir_path, []).append(parts[-1])
        return tree

    def _fallback_component(self, files: List[str], symbols: List[Dict], metadata: Dict[str, Any]) -> str:
        """Generates a component diagram grouped by directory structure."""
        tree = self._build_dir_tree(files, depth=2)
        lines = ["graph TB"]

        sorted_dirs = sorted(tree.keys(), key=lambda d: (-len(tree[d]), d))[:8]
        dir_ids: Dict[str, str] = {}

        for dir_path in sorted_dirs:
            dir_id = self._clean_id(dir_path.replace("/", "_"))
            dir_ids[dir_path] = dir_id
            label = self._sanitize_label(dir_path)
            file_count = len(tree[dir_path])
            lines.append("")
            lines.append(f'    subgraph {dir_id}["{label} ({file_count} files)"]')
            for fname in sorted(tree[dir_path])[:6]:
                node_id = self._clean_id(f"{dir_id}_{os.path.splitext(fname)[0]}")
                lines.append(f'        {node_id}["{self._sanitize_label(fname)}"]')
            lines.append("    end")

        lines.append("")
        for i in range(len(sorted_dirs) - 1):
            src = dir_ids[sorted_dirs[i]]
            dst = dir_ids[sorted_dirs[i + 1]]
            lines.append(f"    {src} -->|depends on| {dst}")

        if len(lines) <= 2:
            top = self._top_level_dirs(files)
            for d in top[:5]:
                did = self._clean_id(d)
                lines.append(f'    {did}["{self._sanitize_label(d)}/"]')
            if len(top) >= 2:
                lines.append(f"    {self._clean_id(top[0])} --> {self._clean_id(top[1])}")

        return "\n".join(lines)

    def _fallback_data_model(self, files: List[str], symbols: List[Dict], metadata: Dict[str, Any]) -> str:
        """Generates an ER diagram from model/schema class symbols."""
        stack = self._detect_stack(files, metadata)
        model_files = set(stack["model_files"])
        classes = [
            s for s in symbols
            if s.get("chunk_type") == "class"
            and (not model_files or s.get("file_path") in model_files
                 or any(k in s.get("file_path", "").lower() for k in ["model", "schema", "entity"]))
        ]

        lines = ["erDiagram"]

        if not classes:
            for f in (stack["model_files"] or files)[:5]:
                name = re.sub(r'[^A-Z0-9]', '', os.path.splitext(os.path.basename(f))[0].upper()) or "ENTITY"
                lines.append(f"    {name} {{")
                lines.append("        string id PK")
                lines.append("        string name")
                lines.append("        datetime created_at")
                lines.append("    }")
            if len(lines) > 1:
                entities = [l.split()[0] for l in lines if l.strip().endswith("{")]
                if len(entities) >= 2:
                    lines.append(f"    {entities[0]} ||--o{{ {entities[1]} : references")
            return "\n".join(lines)

        entity_names: List[str] = []
        for cls in classes[:10]:
            name = re.sub(r'[^A-Z0-9]', '', cls["symbol_name"].upper()) or "ENTITY"
            if name[0].isdigit():
                name = "E" + name
            entity_names.append(name)
            lines.append(f"    {name} {{")
            lines.append("        string id PK")
            lines.append(f"        string {self._clean_id(cls['symbol_name'].lower())}_ref")
            lines.append("    }")

        for i in range(min(len(entity_names) - 1, 5)):
            lines.append(f"    {entity_names[i]} ||--o{{ {entity_names[i + 1]} : relates_to")

        return "\n".join(lines)

    def _fallback_deployment(self, files: List[str], symbols: List[Dict], metadata: Dict[str, Any]) -> str:
        """Generates a deployment diagram from infrastructure config files."""
        stack = self._detect_stack(files, metadata)
        infra_files = []
        infra_patterns = [
            "dockerfile", "docker-compose", "compose.yml", "compose.yaml",
            "nginx.conf", "kubernetes", "k8s", "terraform", "helm",
            "deploy.sh", "update.sh", ".tf",
        ]
        for f in files:
            fl = f.lower()
            if any(p in fl for p in infra_patterns):
                infra_files.append(f)

        lines = ["graph LR"]
        lines.append('    User(["User / Client"])')

        has_frontend = stack["has_frontend"]
        has_backend = stack["has_backend"] or bool(stack["entry_files"])
        db_label = stack["db_tech"][0] if stack["db_tech"] else "Database"

        if stack["has_docker"] or infra_files:
            lines.append('    subgraph DockerHost["Docker Host"]')
            if has_frontend:
                lines.append('        FrontendContainer["Frontend Container"]')
            if has_backend:
                entry = self._sanitize_label(os.path.basename(stack["entry_files"][0])) if stack["entry_files"] else "App"
                lines.append(f'        BackendContainer["Backend - {entry}"]')
            if stack["has_db"]:
                lines.append(f'        DatabaseContainer[("{db_label}")]')
            lines.append("    end")
            if has_frontend and has_backend:
                lines.append('    User -->|"HTTP"| FrontendContainer')
                lines.append('    FrontendContainer -->|"API"| BackendContainer')
            elif has_backend:
                lines.append('    User -->|"HTTP"| BackendContainer')
            if stack["has_db"] and has_backend:
                lines.append('    BackendContainer -->|"TCP"| DatabaseContainer')
            if any("nginx" in f.lower() for f in infra_files):
                lines.append('    Nginx["Nginx Reverse Proxy"]')
                lines.append('    User --> Nginx')
                if has_backend:
                    lines.append('    Nginx --> BackendContainer')
        else:
            if has_frontend:
                lines.append('    Frontend["Frontend App"]')
                lines.append('    User --> Frontend')
            if has_backend:
                entry = self._sanitize_label(os.path.basename(stack["entry_files"][0])) if stack["entry_files"] else "Application"
                lines.append(f'    Backend["{entry}"]')
                if has_frontend:
                    lines.append('    Frontend --> Backend')
                else:
                    lines.append('    User --> Backend')
            if stack["has_db"]:
                lines.append(f'    DB[("{db_label}")]')
                if has_backend:
                    lines.append('    Backend --> DB')

        if infra_files:
            lines.append("")
            for inf in infra_files[:4]:
                iid = self._clean_id(os.path.basename(inf))
                lines.append(f'    Config_{iid}["{self._sanitize_label(inf)}"]')

        if len(lines) <= 2:
            lines += [
                '    User(["User"])',
                '    App["Application Server"]',
                '    User --> App',
            ]

        return "\n".join(lines)

    def _http_method_for_endpoint(self, ep: Dict[str, Any]) -> str:
        for dec in ep.get("decorators") or []:
            for m in ("get", "post", "put", "delete", "patch"):
                if m in dec.lower():
                    return m.upper()
        return "GET"

    def _fallback_api_map(self, files: List[str], symbols: List[Dict], metadata: Dict[str, Any]) -> str:
        """Generates a flat API route map from endpoint symbols and router files."""
        api_endpoints = [s for s in symbols if s.get("chunk_type") == "api_endpoint"]
        stack = self._detect_stack(files, metadata)

        lines = ["graph TD", '    Client(["API Client"])']

        if not api_endpoints:
            router_files = stack["api_files"][:6]
            if router_files:
                for rf in router_files:
                    rid = self._clean_id(os.path.splitext(os.path.basename(rf))[0])
                    lines.append(f'    {rid}["{self._sanitize_label(os.path.basename(rf))}"]')
                    lines.append(f"    Client -->|HTTP| {rid}")
            else:
                funcs = [s for s in symbols if s.get("chunk_type") == "function"][:8]
                for fn in funcs:
                    fid = self._clean_id(fn["symbol_name"])
                    lines.append(f'    {fid}["{self._sanitize_label(fn["symbol_name"])}()"]')
                    lines.append(f"    Client --> {fid}")
                if not funcs:
                    lines.append('    NoRoutes["No API routes detected"]')
                    lines.append("    Client --> NoRoutes")
            return "\n".join(lines)

        by_file: Dict[str, List[Dict]] = {}
        for ep in api_endpoints:
            by_file.setdefault(ep.get("file_path", "unknown"), []).append(ep)

        for file_path, endpoints in list(by_file.items())[:8]:
            module_name = self._sanitize_label(os.path.basename(file_path))
            for ep in endpoints[:10]:
                module_id = self._clean_id(os.path.splitext(os.path.basename(file_path))[0])
                ep_id = self._clean_id(f"{module_id}_{ep['symbol_name']}")
                method = self._http_method_for_endpoint(ep)
                label = f"{module_name}: {method} {self._sanitize_label(ep['symbol_name'])}()"
                lines.append(f'    {ep_id}["{label}"]')
                lines.append(f"    Client -->|{method}| {ep_id}")

        return "\n".join(lines)
