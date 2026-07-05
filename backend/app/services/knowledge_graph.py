import os
import re
from typing import Dict, Any, List, Set, Tuple, Optional
from sqlalchemy.orm import Session
from app.models.document import CodeChunk


CAPABILITY_RULES: List[Tuple[str, str, List[str]]] = [
    ("auth_flow", "Authentication", ["login", "signin", "sign_in", "authenticate", "oauth2", "/auth/"]),
    ("token_auth", "Token Authentication", ["access_token", "bearer", "authorization"]),
    ("middleware", "Middleware", ["middleware", "depends(", "@app.middleware", "before_request", "after_request"]),
    ("api_routes", "API Routes", ["@router.", "@app.get", "@app.post", "@app.put", "@app.delete", "api_endpoint"]),
    ("registration", "User Registration", ["register", "signup", "sign_up", "create_user"]),
    ("database", "Database / Models", ["sqlalchemy", "session", "column(", "declarative_base", "relationship("]),
    ("external_apis", "External APIs", ["openai", "httpx", "requests.", "axios", "github", "anthropic"]),
]

# Internal-only signals used for detection but never exposed via API responses.
_AUTH_LIBRARY_SIGNALS = (
    "jwt", "jose", "pyjwt", "decode_token", "verify_token", "oauth2passwordbearer",
)

_CAPABILITY_EVIDENCE: Dict[str, str] = {
    "auth_flow": "Authentication flow detected in this file",
    "token_auth": "Token-based authentication detected in this file",
    "middleware": "Middleware or request pipeline detected in this file",
    "api_routes": "HTTP route handlers detected in this file",
    "registration": "User registration flow detected in this file",
    "database": "Database or ORM usage detected in this file",
    "external_apis": "External API integration detected in this file",
}


class KnowledgeGraphService:
    @classmethod
    def _build_import_resolver(cls, file_paths: List[str]) -> Dict[str, str]:
        resolver: Dict[str, str] = {}
        for file_path in file_paths:
            norm = file_path.replace("\\", "/")
            dot_path = norm.replace(".py", "").replace(".ts", "").replace(".tsx", "").replace("/", ".")
            resolver[dot_path] = norm
            parts = dot_path.split(".")
            for i in range(len(parts)):
                suffix = ".".join(parts[i:])
                if len(suffix) > 2:
                    resolver[suffix] = norm
            base = os.path.basename(norm)
            if base not in resolver:
                resolver[base] = norm
        return resolver

    @classmethod
    def _resolve_import(cls, imp: str, resolver: Dict[str, str]) -> Optional[str]:
        if imp in resolver:
            return resolver[imp]
        for token in imp.split("."):
            if len(token) > 3 and token in resolver:
                return resolver[token]
        clean = imp.replace(".", "/")
        for path in resolver.values():
            if clean in path or path.endswith(f"{clean}.py"):
                return path
        return None

    @classmethod
    def normalize_file_path(cls, requested: str, known_paths: List[str]) -> Optional[str]:
        req = requested.replace("\\", "/").strip().lstrip("/")
        if not known_paths:
            return req if req else None
        normalized = [p.replace("\\", "/") for p in known_paths]
        if req in normalized:
            return req
        for p in normalized:
            if p.endswith(req) or p.endswith(f"/{req}"):
                return p
        basename = os.path.basename(req)
        matches = [p for p in normalized if os.path.basename(p) == basename]
        if len(matches) == 1:
            return matches[0]
        return None

    @classmethod
    def build_graph(cls, repository_id: str, db: Session) -> Dict[str, Any]:
        """
        Builds the Code Knowledge Graph for a given repository.
        Returns a dictionary of nodes and edges.
        """
        chunks = db.query(CodeChunk).filter(CodeChunk.repository_id == repository_id).all()
        
        nodes: Dict[str, Dict[str, Any]] = {}
        edges: List[Dict[str, str]] = []
        
        # Helper to add node
        def add_node(name: str, n_type: str, file_path: str, content: str = ""):
            if name not in nodes:
                nodes[name] = {
                    "name": name,
                    "type": n_type,
                    "file_path": file_path,
                    "summary": content[:120].strip().replace("\n", " ") + "..."
                }

        # 1. Register File nodes and Symbol nodes first
        for chunk in chunks:
            # File node
            add_node(chunk.file_path, "file", chunk.file_path, chunk.content)
            
            # Symbol nodes (classes, functions, endpoints)
            if chunk.symbol_name:
                n_type = chunk.chunk_type
                # Refine to Service or Model if applicable
                symbol_lower = chunk.symbol_name.lower()
                if n_type == "class":
                    if any(x in symbol_lower for x in ["service", "controller", "client", "agent", "chain", "pipeline"]):
                        n_type = "service"
                    elif any(x in symbol_lower for x in ["model", "schema", "table", "entity", "dto"]):
                        n_type = "model"
                elif n_type in ["function", "api_endpoint"]:
                    if any(x in symbol_lower for x in ["service", "controller", "helper"]):
                        n_type = "service"
                        
                add_node(chunk.symbol_name, n_type, chunk.file_path, chunk.content)
                
                # Edge: File contains symbol
                edges.append({
                    "source": chunk.file_path,
                    "target": chunk.symbol_name,
                    "type": "contains"
                })

        # Pre-filter lists to avoid inner loop overhead
        file_nodes = [k for k, v in nodes.items() if v["type"] == "file"]
        import_resolver = cls._build_import_resolver(file_nodes)
        symbol_targets = {
            k: v for k, v in nodes.items()
            if v["type"] in ["class", "function", "service", "model"]
        }
        seen_import_edges: Set[str] = set()

        # 2. Extract relationships: Routes, Calls, Uses, Imports
        for chunk in chunks:
            # Extract Route nodes from decorators
            if chunk.content:
                route_matches = re.findall(r'@\w+(?:\.\w+)?\((?:\'|")([^\'"]+)(?:\'|")', chunk.content)
                for route_path in route_matches:
                    route_node_name = f"ROUTE {route_path}"
                    add_node(route_node_name, "route", chunk.file_path, f"API Route path: {route_path}")
                    
                    # Edge: Route -> Handler Function
                    if chunk.symbol_name:
                        edges.append({
                            "source": route_node_name,
                            "target": chunk.symbol_name,
                            "type": "routes_to"
                        })

                # Extract imports using import resolver
                if chunk.dependencies:
                    src = chunk.file_path.replace("\\", "/")
                    for imp in chunk.dependencies:
                        matched = cls._resolve_import(imp, import_resolver)
                        if matched and matched != src:
                            key = f"{src}->{matched}"
                            if key not in seen_import_edges:
                                seen_import_edges.add(key)
                                edges.append({
                                    "source": src,
                                    "target": matched,
                                    "type": "imports"
                                })

                # Extract call graphs / function call dependencies (O(N) using set intersection)
                words = set(re.findall(r'\b[a-zA-Z0-9_]+\b', chunk.content))
                matching_symbols = words.intersection(symbol_targets.keys())
                for target_symbol in matching_symbols:
                    if target_symbol == chunk.symbol_name:
                        continue
                    target_node = symbol_targets[target_symbol]
                    edges.append({
                        "source": chunk.symbol_name or chunk.file_path,
                        "target": target_symbol,
                        "type": "calls" if target_node["type"] != "model" else "uses"
                    })

        return {
            "nodes": list(nodes.values()),
            "edges": edges
        }

    @classmethod
    def get_auth_flow(cls, graph: Dict[str, Any]) -> List[str]:
        """
        Traces the execution path related to Authentication (e.g. login, token, oauth, credentials)
        """
        # Find auth routes or login services
        start_nodes = []
        for node in graph["nodes"]:
            name_lower = node["name"].lower()
            if node["type"] == "route" and any(x in name_lower for x in ["auth", "login", "signin", "signup"]):
                start_nodes.append(node["name"])
            elif node["type"] in ["service", "function"] and any(x in name_lower for x in ["authservice", "login", "create_token", "authenticate"]):
                start_nodes.append(node["name"])

        if not start_nodes:
            # Fallback to general route or file nodes containing auth
            for node in graph["nodes"]:
                if any(x in node["name"].lower() for x in ["auth", "login"]):
                    start_nodes.append(node["name"])
                    
        return cls._traverse_paths(graph, start_nodes)

    @classmethod
    def get_request_trace(cls, graph: Dict[str, Any], query: str) -> List[str]:
        """
        Traces execution path step-by-step for a given REST method or target API route.
        """
        # Extract HTTP verb and path if available, e.g. "POST /login"
        query_lower = query.lower()
        start_nodes = []
        
        # Look for matching Route node first
        for node in graph["nodes"]:
            if node["type"] == "route":
                route_path = node["name"].replace("ROUTE ", "").lower()
                if route_path in query_lower or query_lower in route_path:
                    start_nodes.append(node["name"])
                    
        # Fallback to matching function or service name
        if not start_nodes:
            for node in graph["nodes"]:
                if node["type"] in ["function", "service"] and node["name"].lower() in query_lower:
                    start_nodes.append(node["name"])
                    
        if not start_nodes:
            # Pick first available route
            for node in graph["nodes"]:
                if node["type"] == "route":
                    start_nodes.append(node["name"])
                    break

        return cls._traverse_paths(graph, start_nodes)

    @classmethod
    def get_dependencies(cls, graph: Dict[str, Any], node_name: str) -> Dict[str, List[str]]:
        """
        Finds modules importing X, files depending on Y, or services calling Z.
        """
        imported_by = []
        calls_this = []
        depends_on = []
        
        for edge in graph["edges"]:
            if edge["target"] == node_name:
                if edge["type"] == "imports":
                    imported_by.append(edge["source"])
                elif edge["type"] in ["calls", "routes_to", "uses"]:
                    calls_this.append(edge["source"])
            elif edge["source"] == node_name:
                depends_on.append(edge["target"])
                
        return {
            "imported_by": list(set(imported_by)),
            "calls_this": list(set(calls_this)),
            "depends_on": list(set(depends_on))
        }

    @classmethod
    def get_onboarding_guide(cls, graph: Dict[str, Any]) -> Dict[str, Any]:
        """
        Generates core files, entrypoints, and recommended reading order for developer onboarding.
        """
        entrypoints = []
        core_files = []
        services = []
        models = []
        
        for node in graph["nodes"]:
            name = node["name"]
            n_type = node["type"]
            
            # Entrypoints: routes, main.py, app.py, cli.py, index.ts
            if n_type == "route":
                entrypoints.append(name)
            elif n_type == "file":
                base = os.path.basename(name).lower()
                if base in ["main.py", "app.py", "cli.py", "index.ts", "server.ts", "api.py"]:
                    entrypoints.append(name)
                elif any(x in base for x in ["helper", "config", "util"]):
                    pass
                else:
                    core_files.append(name)
            elif n_type == "service":
                services.append(name)
            elif n_type == "model":
                models.append(name)

        # Build reading order: entry points -> core services -> models
        reading_order = []
        reading_order.extend(entrypoints[:4])
        reading_order.extend(services[:4])
        reading_order.extend(core_files[:4])
        reading_order.extend(models[:4])

        return {
            "entrypoints": entrypoints[:5],
            "core_files": core_files[:10],
            "reading_order": reading_order[:12]
        }

    @classmethod
    def _traverse_paths(cls, graph: Dict[str, Any], start_nodes: List[str]) -> List[str]:
        """
        BFS/DFS traversal utility to build sequential execution tracks.
        """
        visited: Set[str] = set()
        path: List[str] = []
        
        # Map source to targets
        adj_list: Dict[str, List[Tuple[str, str]]] = {}
        for edge in graph["edges"]:
            src = edge["source"]
            tgt = edge["target"]
            etype = edge["type"]
            if src not in adj_list:
                adj_list[src] = []
            adj_list[src].append((tgt, etype))

        def dfs(node: str, depth: int):
            if depth > 4 or node in visited:
                return
            visited.add(node)
            path.append(node)
            
            if node in adj_list:
                # Prioritize routes_to, then calls, then uses
                sorted_targets = sorted(adj_list[node], key=lambda x: {"routes_to": 0, "calls": 1, "uses": 2, "imports": 3}.get(x[1], 4))
                for tgt, _ in sorted_targets:
                    dfs(tgt, depth + 1)

        for start in start_nodes:
            dfs(start, 0)
            
        return path

    @classmethod
    def _reverse_dependents(cls, graph: Dict[str, Any], file_path: str, max_depth: int = 2) -> Tuple[List[str], int]:
        """BFS on reversed import edges; returns (direct dependents, transitive count)."""
        direct: Set[str] = set()
        all_reachable: Set[str] = set()
        queue: List[Tuple[str, int]] = [(file_path, 0)]
        visited: Set[str] = {file_path}

        while queue:
            node, depth = queue.pop(0)
            for edge in graph["edges"]:
                if edge["type"] != "imports" or edge["target"] != node:
                    continue
                src = edge["source"]
                if src in visited:
                    continue
                visited.add(src)
                all_reachable.add(src)
                if depth == 0:
                    direct.add(src)
                if depth + 1 < max_depth:
                    queue.append((src, depth + 1))

        return sorted(direct), len(all_reachable)

    @classmethod
    def _capability_evidence(cls, cap_id: str, label: str) -> str:
        """Return a generic, non-sensitive capability description for API consumers."""
        return _CAPABILITY_EVIDENCE.get(cap_id, f"{label} detected in this file")

    @classmethod
    def _detect_capabilities(cls, text: str, chunk_types: Set[str]) -> List[Dict[str, str]]:
        text_lower = text.lower()
        found: List[Dict[str, str]] = []
        seen_ids: Set[str] = set()

        for cap_id, label, signals in CAPABILITY_RULES:
            matched = False
            for sig in signals:
                if sig in text_lower:
                    matched = True
                    break
            if not matched and cap_id == "api_routes" and "api_endpoint" in chunk_types:
                matched = True
            if not matched and cap_id == "token_auth":
                matched = any(sig in text_lower for sig in _AUTH_LIBRARY_SIGNALS)

            if matched and cap_id not in seen_ids:
                seen_ids.add(cap_id)
                found.append({
                    "id": cap_id,
                    "label": label,
                    "evidence": cls._capability_evidence(cap_id, label),
                })
        return found

    @classmethod
    def _parse_routes_from_chunks(cls, chunks: List[CodeChunk]) -> List[Dict[str, str]]:
        routes: List[Dict[str, str]] = []
        seen: Set[str] = set()
        for chunk in chunks:
            if not chunk.symbol_name:
                continue
            method = "GET"
            path_str = ""
            for line in (chunk.content or "").splitlines():
                if "@router." in line or "@app." in line:
                    match = re.search(r'\.(get|post|put|delete|patch)\(\s*["\']([^"\']+)["\']', line, re.I)
                    if match:
                        method = match.group(1).upper()
                        path_str = match.group(2)
                        break
            key = f"{method}:{path_str}:{chunk.symbol_name}"
            if key in seen:
                continue
            seen.add(key)
            if chunk.chunk_type == "api_endpoint" or path_str or "@router" in (chunk.content or "").lower():
                routes.append({
                    "method": method,
                    "path": path_str or f"/{chunk.symbol_name}",
                    "handler": chunk.symbol_name,
                })
        return routes

    @classmethod
    def get_file_impact(cls, repository_id: str, file_path: str, db: Session) -> Dict[str, Any]:
        """
        Analyze blast radius of a single file: capabilities, routes, dependent files.
        """
        chunks = db.query(CodeChunk).filter(CodeChunk.repository_id == repository_id).all()
        if not chunks:
            raise ValueError("No indexed chunks for repository")

        known_paths = list({c.file_path.replace("\\", "/") for c in chunks})
        resolved = cls.normalize_file_path(file_path, known_paths)
        if not resolved:
            raise ValueError(f"File not found in indexed repository: {file_path}")

        graph = cls.build_graph(repository_id, db)
        file_chunks = [c for c in chunks if c.file_path.replace("\\", "/") == resolved]

        combined_text = "\n".join(c.content or "" for c in file_chunks)
        chunk_types = {c.chunk_type for c in file_chunks}
        symbols = [
            {"name": c.symbol_name, "type": c.chunk_type}
            for c in file_chunks if c.symbol_name
        ]

        capabilities = cls._detect_capabilities(combined_text, chunk_types)
        routes = cls._parse_routes_from_chunks(file_chunks)

        if routes and not any(c["id"] == "api_routes" for c in capabilities):
            capabilities.append({"id": "api_routes", "label": "API Routes", "evidence": f"{len(routes)} route(s)"})

        direct_dependents, transitive_count = cls._reverse_dependents(graph, resolved, max_depth=2)

        export_names = {s["name"] for s in symbols if s["name"]}
        basename = os.path.basename(resolved).replace(".py", "").replace(".ts", "")
        for dep_path in direct_dependents[:10]:
            dep_chunks = [c for c in chunks if c.file_path.replace("\\", "/") == dep_path]
            dep_text = "\n".join(c.content or "" for c in dep_chunks).lower()
            if basename in dep_text or any(n.lower() in dep_text for n in export_names if n):
                extra = cls._detect_capabilities(dep_text, {c.chunk_type for c in dep_chunks})
                existing_ids = {c["id"] for c in capabilities}
                for cap in extra:
                    if cap["id"] not in existing_ids:
                        cap["evidence"] = f"propagates via {os.path.basename(dep_path)}"
                        capabilities.append(cap)
                        existing_ids.add(cap["id"])

        cap_labels = [c["label"] for c in capabilities]
        summary_parts = []
        if cap_labels:
            summary_parts.append(", ".join(cap_labels[:4]))
        summary_parts.append(f"{transitive_count} dependent file(s)")
        downstream_summary = "; ".join(summary_parts)

        return {
            "file_path": resolved,
            "file_name": os.path.basename(resolved),
            "capabilities": capabilities,
            "routes": routes,
            "symbols": symbols[:30],
            "dependent_files": direct_dependents[:50],
            "dependent_file_count": len(direct_dependents),
            "transitive_dependent_count": transitive_count,
            "downstream_summary": downstream_summary,
        }
