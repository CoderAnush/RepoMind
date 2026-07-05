import os
import re
from typing import Dict, Any, List
from langchain_core.prompts import ChatPromptTemplate
from app.core.config import settings
from app.core.logging import logger
from app.services.chat_llm import has_chat_provider, invoke_prompt_template
from app.agents.repo_metadata import endpoints_from_symbols, endpoint_method_from_decorators


class APIDocsAgent:
    def __init__(self, llm=None):
        self.llm = llm
        self.use_llm = llm is not None or has_chat_provider()

    def generate(self, clone_path: str, file_list: List[str], symbols: List[Dict] = None) -> Dict[str, Any]:
        logger.info("Running APIDocsAgent...")
        symbols = symbols or []
        endpoints = endpoints_from_symbols(symbols)
        if not endpoints:
            endpoints = self._detect_endpoints_heuristically(clone_path, file_list)

        if self.use_llm and endpoints:
            try:
                prompt = ChatPromptTemplate.from_template(
                    "You are a Technical Writer and API Architect.\n"
                    "Create a professional API Reference Guide based on these endpoints: {endpoints}\n"
                    "Provide HTTP verbs, handler names, source files, and example request/response shapes."
                )
                variables = {"endpoints": str(endpoints)}
                if self.llm:
                    api_content = (prompt | self.llm).invoke(variables).content
                else:
                    api_content = invoke_prompt_template(prompt, variables)
            except Exception as e:
                logger.error(f"API documentation generation failed: {str(e)}")
                api_content = self._fallback_api_reference(endpoints, file_list)
        else:
            api_content = self._fallback_api_reference(endpoints, file_list)

        return {
            "doc_type": "API_REFERENCE",
            "title": "API Reference Guide",
            "content": api_content,
            "endpoints_found": endpoints,
        }

    def _detect_endpoints_heuristically(self, clone_path: str, file_list: List[str]) -> List[Dict[str, str]]:
        endpoints = []
        route_patterns = [
            re.compile(r'@(?:app|router|blueprint)\.(get|post|put|delete|patch|route)\s*\(\s*["\']([^"\']+)["\']'),
            re.compile(r'(?:app|router)\.(get|post|put|delete|patch)\s*\(\s*["\']([^"\']+)["\']'),
        ]
        for rel_path in file_list:
            if not any(rel_path.endswith(ext) for ext in [".py", ".js", ".ts", ".jsx", ".tsx"]):
                continue
            abs_path = os.path.join(clone_path, rel_path)
            if not os.path.exists(abs_path):
                continue
            try:
                with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
                for pattern in route_patterns:
                    for match in pattern.finditer(content):
                        endpoints.append({
                            "file": rel_path,
                            "method": match.group(1).upper(),
                            "route": match.group(2),
                            "handler": match.group(2),
                        })
            except Exception:
                pass
        return endpoints[:50]

    def _fallback_api_reference(self, endpoints: List[Dict[str, str]], files: List[str]) -> str:
        if not endpoints:
            return (
                "# API Reference Guide\n\n"
                "No explicit HTTP API routes were detected. This may be a CLI tool, library, "
                "frontend-only app, or background worker.\n"
            )

        has_auth = any(
            any(k in f.lower() for k in ["auth", "jwt", "oauth", "cognito", "passport"])
            for f in files
        )
        auth_note = "Authentication middleware detected in codebase." if has_auth else "No auth middleware detected."

        lines = ["# API Reference Guide\n\n", f"*{auth_note}*\n\n", "## Routes\n"]
        for ep in endpoints[:30]:
            method = ep.get("method", "GET")
            route = ep.get("route", ep.get("handler", ""))
            lines.append(f"### `{method}` {route}\n")
            lines.append(f"- **Handler**: `{ep.get('handler', route)}`\n")
            lines.append(f"- **Source**: `{ep.get('file', '')}`\n\n")
        return "\n".join(lines)
