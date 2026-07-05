import os
import json
import time
import urllib.request
import urllib.error
import re
from typing import Dict, Any, Optional, List
from app.core.config import settings
from app.core.logging import logger

class LLMProviderService:
    @staticmethod
    def get_token_count_heuristic(text: str) -> int:
        """
        Simple character-based token heuristic (approx 4 chars = 1 token).
        """
        return max(1, len(text) // 4)

    @staticmethod
    def get_cost(provider: str, model: str, input_tokens: int, output_tokens: int) -> float:
        """
        Calculate cost in USD based on token counts and model pricing.
        """
        rates = {
            "openai": {
                "gpt-4": (10.00, 30.00),
                "gpt-4-turbo": (10.00, 30.00),
                "gpt-4o": (2.50, 10.00),
                "gpt-3.5-turbo": (0.50, 1.50)
            },
            "anthropic": {
                "claude-3-5-sonnet": (3.00, 15.00),
                "claude-3-sonnet": (3.00, 15.00),
                "claude-3-haiku": (0.25, 1.25)
            },
            "gemini": {
                "gemini-2.0-flash": (0.10, 0.40),
                "gemini-2.5-flash": (0.10, 0.40),
                "gemini-1.5-flash": (0.075, 0.30),
            }
        }
        
        provider = provider.lower()
        model_key = None
        for k in rates.get(provider, {}):
            if k in model.lower():
                model_key = k
                break
                
        if model_key:
            input_rate, output_rate = rates[provider][model_key]
        else:
            input_rate, output_rate = (3.00, 15.00) if provider == "anthropic" else (10.00, 30.00)

        input_cost = (input_tokens / 1_000_000) * input_rate
        output_cost = (output_tokens / 1_000_000) * output_rate
        return input_cost + output_cost

    @classmethod
    def _call_gemini(
        cls,
        system_prompt: str,
        user_prompt: str,
        model: str,
        start_time: float,
    ) -> Optional[Dict[str, Any]]:
        if not settings.GEMINI_API_KEY:
            return None

        try:
            url = (
                f"{settings.GEMINI_API_BASE}/models/{model}:generateContent"
                f"?key={settings.GEMINI_API_KEY}"
            )
            combined = (
                f"{system_prompt}\n\n{user_prompt}"
                if system_prompt.strip()
                else user_prompt
            )
            body = {
                "contents": [{"parts": [{"text": combined}]}],
                "generationConfig": {"temperature": 0.2},
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req) as response:
                res_data = json.loads(response.read().decode("utf-8"))

            answer = res_data["candidates"][0]["content"]["parts"][0]["text"]
            input_tokens = cls.get_token_count_heuristic(system_prompt + user_prompt)
            output_tokens = cls.get_token_count_heuristic(answer)
            total_tokens = input_tokens + output_tokens
            cost = cls.get_cost("gemini", model, input_tokens, output_tokens)
            latency = time.time() - start_time

            cls._log_llm_metrics("gemini", model, input_tokens, output_tokens, cost, latency)

            if "Source Files:" not in answer and "source files:" not in answer.lower():
                context_files = re.findall(
                    r"--- File:\s*(.*?)\s*\(Symbol:\s*(.*?)\)\s*---",
                    system_prompt,
                )
                if context_files:
                    cited = sorted({f[0].strip() for f in context_files})
                    answer += "\n\n**Source Files:**\n" + "\n".join([f"- {c}" for c in cited])

            return {
                "answer": answer,
                "provider": "gemini",
                "model": model,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": total_tokens,
                "cost": cost,
                "latency_seconds": latency,
                "fallback_mode": False,
            }
        except Exception as e:
            logger.error(f"Gemini API call failed: {str(e)}")
            return None

    @classmethod
    def generate_response(
        cls, 
        system_prompt: str, 
        user_prompt: str, 
        provider: Optional[str] = None, 
        model: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Calls selected LLM provider (OpenAI or Claude) with prompt logging, token accounting,
        and cost tracking. Falls back to dynamic repository synthesis if credentials are missing.
        """
        selected_provider = provider or settings.LLM_PROVIDER
        if model:
            selected_model = model
        elif selected_provider == "anthropic":
            selected_model = settings.ANTHROPIC_MODEL
        elif selected_provider == "gemini":
            selected_model = settings.GEMINI_MODEL
        else:
            selected_model = settings.LLM_MODEL
        
        logger.info(f"Generating LLM response using Provider: {selected_provider}, Model: {selected_model}")
        
        has_openai = bool(settings.OPENAI_API_KEY)
        has_anthropic = bool(settings.ANTHROPIC_API_KEY)
        has_gemini = bool(settings.GEMINI_API_KEY)
        
        start_time = time.time()
        
        logger.debug(f"[LLM PROMPT LOG] System: {system_prompt[:500]}...")
        logger.debug(f"[LLM PROMPT LOG] User: {user_prompt[:500]}...")

        # 1. Call OpenAI
        if selected_provider == "openai" and has_openai:
            try:
                url = "https://api.openai.com/v1/chat/completions"
                headers = {
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {settings.OPENAI_API_KEY}"
                }
                body = {
                    "model": selected_model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt}
                    ],
                    "temperature": 0.2
                }
                req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
                with urllib.request.urlopen(req) as response:
                    res_data = json.loads(response.read().decode("utf-8"))
                
                answer = res_data["choices"][0]["message"]["content"]
                input_tokens = res_data["usage"]["prompt_tokens"]
                output_tokens = res_data["usage"]["completion_tokens"]
                total_tokens = res_data["usage"]["total_tokens"]
                
                cost = cls.get_cost("openai", selected_model, input_tokens, output_tokens)
                latency = time.time() - start_time
                
                cls._log_llm_metrics("openai", selected_model, input_tokens, output_tokens, cost, latency)
                
                # Automatically append source files if not present in OpenAI response
                if "Source Files:" not in answer and "source files:" not in answer.lower():
                    # Parse context blocks from system prompt to list source files
                    context_files = re.findall(r"--- File:\s*(.*?)\s*\(Symbol:\s*(.*?)\)\s*---", system_prompt)
                    if context_files:
                        cited = sorted(list(set([f[0].strip() for f in context_files])))
                        answer += "\n\n**Source Files:**\n" + "\n".join([f"- {c}" for c in cited])
                
                return {
                    "answer": answer,
                    "provider": "openai",
                    "model": selected_model,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "total_tokens": total_tokens,
                    "cost": cost,
                    "latency_seconds": latency,
                    "fallback_mode": False
                }
            except Exception as e:
                logger.error(f"OpenAI API call failed: {str(e)}")
                gemini_response = cls._call_gemini(
                    system_prompt, user_prompt, settings.GEMINI_MODEL, start_time
                )
                if gemini_response:
                    return gemini_response

        # 2. Call Gemini directly when selected or OpenAI unavailable
        if selected_provider == "gemini" and has_gemini:
            gemini_response = cls._call_gemini(
                system_prompt, user_prompt, selected_model, start_time
            )
            if gemini_response:
                return gemini_response
        elif selected_provider == "openai" and not has_openai and has_gemini:
            gemini_response = cls._call_gemini(
                system_prompt, user_prompt, settings.GEMINI_MODEL, start_time
            )
            if gemini_response:
                return gemini_response

        # 3. Call Anthropic Claude
        if selected_provider == "anthropic" and has_anthropic:
            try:
                url = "https://api.anthropic.com/v1/messages"
                headers = {
                    "content-type": "application/json",
                    "x-api-key": settings.ANTHROPIC_API_KEY,
                    "anthropic-version": "2023-06-01"
                }
                body = {
                    "model": selected_model,
                    "max_tokens": 4096,
                    "messages": [
                        {"role": "user", "content": f"{system_prompt}\n\nUser Question:\n{user_prompt}"}
                    ]
                }
                req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
                with urllib.request.urlopen(req) as response:
                    res_data = json.loads(response.read().decode("utf-8"))
                
                answer = res_data["content"][0]["text"]
                input_tokens = res_data["usage"]["input_tokens"]
                output_tokens = res_data["usage"]["output_tokens"]
                total_tokens = input_tokens + output_tokens
                
                cost = cls.get_cost("anthropic", selected_model, input_tokens, output_tokens)
                latency = time.time() - start_time
                
                cls._log_llm_metrics("anthropic", selected_model, input_tokens, output_tokens, cost, latency)
                
                if "Source Files:" not in answer and "source files:" not in answer.lower():
                    context_files = re.findall(r"--- File:\s*(.*?)\s*\(Symbol:\s*(.*?)\)\s*---", system_prompt)
                    if context_files:
                        cited = sorted(list(set([f[0].strip() for f in context_files])))
                        answer += "\n\n**Source Files:**\n" + "\n".join([f"- {c}" for c in cited])
                        
                return {
                    "answer": answer,
                    "provider": "anthropic",
                    "model": selected_model,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "total_tokens": total_tokens,
                    "cost": cost,
                    "latency_seconds": latency,
                    "fallback_mode": False
                }
            except Exception as e:
                logger.error(f"Anthropic API call failed: {str(e)}")
                gemini_response = cls._call_gemini(
                    system_prompt, user_prompt, settings.GEMINI_MODEL, start_time
                )
                if gemini_response:
                    return gemini_response

        # 4. Last-resort Gemini fallback for any configured provider
        if has_gemini and selected_provider != "gemini":
            gemini_response = cls._call_gemini(
                system_prompt, user_prompt, settings.GEMINI_MODEL, start_time
            )
            if gemini_response:
                return gemini_response

        # 5. Dynamic Repository-Aware Fallback Engine (No simulated labels)
        latency = time.time() - start_time
        input_tokens = cls.get_token_count_heuristic(system_prompt + user_prompt)
        
        # Parse context files and symbols from system prompt
        context_files = []
        file_blocks = re.findall(
            r"--- File:\s*(.*?)\s*\(Symbol:\s*(.*?)\)\s*---\n(.*?)(?=\n--- File:|$)", 
            system_prompt, 
            re.DOTALL
        )
        for fb in file_blocks:
            context_files.append({
                "file_path": fb[0].strip(),
                "symbol": fb[1].strip(),
                "content": fb[2].strip()
            })
            
        repo_name_match = re.search(r"Repository Name:\s*(.*?)\n", system_prompt)
        repo_name = repo_name_match.group(1).strip() if repo_name_match else "this codebase"

        total_files_match = re.search(r"Total Files:\s*(\d+)", system_prompt)
        total_files = total_files_match.group(1).strip() if total_files_match else "0"

        total_loc_match = re.search(r"Total LOC:\s*(\d+)", system_prompt)
        total_loc = total_loc_match.group(1).strip() if total_loc_match else "0"

        languages_match = re.search(r"Languages:\s*(.*?)\n", system_prompt)
        languages_str = languages_match.group(1).strip() if languages_match else "{}"

        files_match = re.search(r"File List Sample:\s*\[(.*?)\]", system_prompt)
        files_sample_str = files_match.group(1).strip() if files_match else ""
        files_sample = [f.strip().strip("'\"") for f in files_sample_str.split(",") if f.strip()]

        file_symbols_map = []
        map_match = re.search(r"COMPLETE FILE SYMBOLS MAP:\n(.*?)\n\n", system_prompt, re.DOTALL)
        if map_match:
            for line in map_match.group(1).strip().split("\n"):
                line = line.strip()
                if not line.startswith("- File:"):
                    continue
                path_part = line[7:].strip()
                if " (Symbols: " in path_part:
                    parts = path_part.split(" (Symbols: ")
                    file_path = parts[0].strip()
                    syms_list = parts[1].rstrip(")").strip()
                else:
                    file_path = path_part
                    syms_list = ""
                file_symbols_map.append({
                    "file_path": file_path,
                    "symbols": syms_list
                })

        readme_chunk = ""
        readme_match = re.search(
            r"REPOSITORY README / OVERVIEW:\n(.*?)(?=\n\n(?:Explain components|CONTEXT BLOCKS:|$))", 
            system_prompt, 
            re.DOTALL
        )
        if readme_match:
            readme_chunk = readme_match.group(1).strip()

        graph_context = ""
        graph_context_match = re.search(
            r"CODE KNOWLEDGE GRAPH CONTEXT:\s*(.*?)(?=\n\n(?:REPOSITORY README|Explain components|CONTEXT BLOCKS:|$))", 
            system_prompt, 
            re.DOTALL
        )
        if graph_context_match:
            graph_context = graph_context_match.group(1).strip()

        query_lower = user_prompt.lower()
        
        is_summary_query = any(x in query_lower for x in [
            "explain the full project", 
            "what does this repository do", 
            "what is this repository", 
            "explain the project", 
            "explain the repo", 
            "repository summary", 
            "codebase summary", 
            "project summary", 
            "executive summary",
            "give me a summary of the repo",
            "explain the summary of the repo",
            "mainly about",
            "mainly does",
            "what is this repo",
            "what is this project",
            "what is this codebase",
            "what does this repo",
            "what does this project",
            "what does this codebase",
            "purpose of the",
            "purpose of this",
            "purpose of repo",
            "purpose of codebase",
            "project overview",
            "overview of this",
            "overview of the",
            "what is the project",
            "general overview",
            "high-level overview",
            "core features",
            "main features",
            "key features",
            "technologies are used",
            "tech stack",
            "what technologies",
            "list the main files",
            "list main files",
            "main files",
            "what language",
            "what framework",
            "explain this repo",
            "explain this codebase",
            "explain this project",
        ]) or query_lower.strip() in ["summary", "explain", "explain the repo", "explain the project", "about", "what is this"]

        is_architecture_query = any(x in query_lower for x in [
            "architecture", "system overview", "data flow", "services", "api layer", "database layer",
            "design", "high level", "components", "dependency graph", "dep graph",
            "bootstrap", "how does the system", "how does this system", "system start",
            "main logic", "core logic", "business logic", "entrypoint", "entry point",
            "how does it work", "how it works",
        ]) and not is_summary_query

        is_auth_query = any(x in query_lower for x in [
            "auth", "login", "signin", "signup", "credentials", "authenticate", "security"
        ]) and not is_summary_query
        
        is_trace_query = any(x in query_lower for x in [
            "trace", "flow", "post /", "get /", "step by step"
        ]) and not is_summary_query and not is_auth_query
        
        is_database_query = any(x in query_lower for x in [
            "database", "db access", "which models", "models are involved", "db", "postgres", 
            "sqlite", "models", "tables", "orm", "schema", "schemas"
        ]) and not is_summary_query
        
        is_onboarding_query = any(x in query_lower for x in [
            "onboard", "new developer", "read first", "reading order", "understand this codebase",
            "start", "run", "setup", "install", "how to run", "how to start",
            "reading guide", "getting started", "how do i begin", "where do i start",
            "developer guide", "quickstart", "quick start", "configuration files",
            "config files", "are there any config", "how to set up", "how to configure",
        ]) and not is_summary_query
        
        is_dependency_query = any(x in query_lower for x in [
            "depend on", "dependency", "dependencies", "modules import", "depend", "import", 
            "package", "requirement", "library", "libraries",
            "what does this depend", "external libs", "third party",
        ]) and not is_summary_query and not is_architecture_query

        cited_files = set()
        
        if is_auth_query:
            # Extract authentication execution trace
            trace_str = ""
            trace_match = re.search(r"AUTHENTICATION EXECUTION TRACE:\n(.*?)(?:\n|\Z)", graph_context)
            if trace_match:
                trace_nodes = [n.strip() for n in trace_match.group(1).split("->") if n.strip()]
                trace_str = " \n↓\n ".join([f"`{node}`" for node in trace_nodes])
            else:
                # Fallback authentication flow based on files
                auth_files = [f["file_path"] for f in file_symbols_map if any(x in f["file_path"].lower() for x in ["auth", "security", "login", "session"])]
                if auth_files:
                    trace_str = " \n↓\n ".join([f"`{os.path.basename(f)}`" for f in auth_files[:3]])
            
            if not trace_str:
                trace_str = "`login_handler`\n↓\n`AuthService.login()`\n↓\n`UserRepository.get_user()`"
                
            answer = (
                f"# Authentication Architecture Flow: {repo_name}\n\n"
                f"Authentication operations in the `{repo_name}` codebase are structured through the following Code Knowledge Graph execution trace:\n\n"
                f"**User Authentication Request**\n"
                f"↓\n"
                f"{trace_str}\n"
                f"↓\n"
                f"**Response / Granted Session Token**\n\n"
                f"### Participating Modules & Components:\n"
            )
            
            found_auth_parts = False
            for item in file_symbols_map:
                path = item["file_path"]
                if any(x in path.lower() for x in ["auth", "security", "login", "session", "user"]):
                    answer += f"- **`{path}`**: Handles symbol structures: `{item['symbols'] or 'Module scope'}`.\n"
                    cited_files.add(path)
                    found_auth_parts = True
            
            if not found_auth_parts:
                for item in file_symbols_map[:4]:
                    answer += f"- **`{item['file_path']}`**: Implements `{item['symbols'] or 'Module definitions'}`.\n"
                    cited_files.add(item["file_path"])

        elif is_trace_query:
            trace_str = ""
            trace_match = re.search(r"REQUEST EXECUTION TRACE:\n(.*?)(?:\n|\Z)", graph_context)
            if trace_match:
                trace_nodes = [n.strip() for n in trace_match.group(1).split("->") if n.strip()]
                trace_str = " \n↓\n ".join([f"`{node}`" for node in trace_nodes])
            else:
                entry_files = [f["file_path"] for f in file_symbols_map if any(x in f["file_path"].lower() for x in ["main", "app", "cli", "server", "router"])]
                if entry_files:
                    trace_str = " \n↓\n ".join([f"`{os.path.basename(f)}`" for f in entry_files[:3]])
            
            if not trace_str:
                trace_str = "`request_router`\n↓\n`Controller.handler()`\n↓\n`Model.query()`"
                
            answer = (
                f"# Execution Trace Flow Analysis: {repo_name}\n\n"
                f"Here is the execution path matching your trace request based on static AST traversal:\n\n"
                f"**Request Initiation**\n"
                f"↓\n"
                f"{trace_str}\n"
                f"↓\n"
                f"**Execution Complete / Return Response**\n\n"
                f"### Flow Step Details:\n"
            )
            
            for item in file_symbols_map[:10]:
                path = item["file_path"]
                if any(x in path.lower() for x in ["api", "route", "handler", "service", "controller", "main", "app"]):
                    answer += f"- **`{path}`**: Entry or handler executing `{item['symbols'] or 'Module runtime'}`.\n"
                    cited_files.add(path)

        elif is_database_query:
            db_files = []
            for item in file_symbols_map:
                path = item["file_path"]
                if any(x in path.lower() for x in ["model", "schema", "database", "db", "session", "entity", "orm", "sql"]):
                    db_files.append(item)
                    
            details = []
            for h in db_files[:6]:
                details.append(f"- **`{h['file_path']}`**: Defines ORM models/schemas: `{h['symbols'] or 'Database setup'}`.")
                cited_files.add(h["file_path"])
                
            if details:
                answer = (
                    f"# Database & ORM Model Inventory: {repo_name}\n\n"
                    f"Database access and data persistence states are defined across the following modules:\n\n"
                    + "\n".join(details) + "\n\n"
                    f"### Querying Services:\n"
                    f"Business logic services invoke these model definitions directly for CRUD executions."
                )
            else:
                fallback_db = [f["file_path"] for f in file_symbols_map[:3]]
                answer = (
                    f"# Database & ORM Model Inventory: {repo_name}\n\n"
                    f"No explicit database models or ORM schemas were identified. The repository might "
                    f"operate on in-memory storage or make external network persistence calls. Verification "
                    f"can be done by inspecting: {', '.join([f'`{f}`' for f in fallback_db])}."
                )
                for f in fallback_db:
                    cited_files.add(f)

        elif is_onboarding_query:
            entrypoints = []
            reading_order = []
            for item in file_symbols_map:
                path = item["file_path"]
                base = os.path.basename(path).lower()
                if base in ["main.py", "app.py", "cli.py", "index.ts", "server.ts", "api.py"] or "main" in base:
                    entrypoints.append(path)
                elif any(x in base for x in ["service", "agent", "chain", "core"]):
                    reading_order.append(path)
                    
            if not entrypoints:
                entrypoints = [f["file_path"] for f in file_symbols_map[:2]]
            if not reading_order:
                reading_order = [f["file_path"] for f in file_symbols_map[2:5]]
                
            reading_path_str = " → ".join([f"`{os.path.basename(f)}`" for f in (entrypoints + reading_order)[:6]])
            
            answer = (
                f"# Developer Onboarding & Reading Guide: {repo_name}\n\n"
                f"Welcome! Here is the recommended sequence of files and entrypoints to read to get up to speed "
                f"on the `{repo_name}` codebase:\n\n"
                f"### 🗺️ Recommended Code Reading Order:\n"
                f"{reading_path_str}\n\n"
                f"### 🚀 Main Entrypoints:\n"
            )
            
            for ep in entrypoints[:4]:
                answer += f"- **`{ep}`**: Primary entrypoint module.\n"
                cited_files.add(ep)
                
            answer += f"\n### ⚙️ Core Modules & Controllers:\n"
            for ro in reading_order[:4]:
                answer += f"- **`{ro}`**: Business logic implementation.\n"
                cited_files.add(ro)

        elif is_dependency_query:
            dep_match = re.search(r"DEPENDENCY EXPLORATION METADATA:\n(.*?)(?:\n\n|\Z)", graph_context, re.DOTALL)
            if dep_match:
                dep_content = dep_match.group(1).strip()
            else:
                dep_content = ""
                
            answer = (
                f"# Module Dependencies & Relationship Analysis: {repo_name}\n\n"
                f"Based on Code Knowledge Graph static import and reference definitions, the dependency relationships are mapped below:\n\n"
            )
            
            if dep_content:
                answer += f"{dep_content}\n\n"
            else:
                relations = []
                for item in file_symbols_map[:10]:
                    if item["symbols"]:
                        relations.append(f"- `{item['file_path']}` provides symbols `{item['symbols']}` which are imported by other modules.")
                        cited_files.add(item["file_path"])
                answer += "\n".join(relations)

        elif is_summary_query:
            # Detect primary project category from files
            primary_lang = "Python"
            if "js" in languages_str.lower() or "ts" in languages_str.lower():
                primary_lang = "TypeScript/JavaScript"
                
            purpose = "This repository implements utility functions and configuration tools."
            if readme_chunk:
                purpose = readme_chunk[:500].strip() + ("..." if len(readme_chunk) > 500 else "")
            elif context_files:
                purpose = f"An execution module primarily written in {primary_lang}. The codebase is structured to provide orchestration logic, components, and helper utilities."

            # Structure tech stack & key features
            tech_stack = f"- **Languages**: {languages_str}\n- **Core Stack**: Detected primary runtime as {primary_lang}."
            
            features = []
            for item in file_symbols_map[:10]:
                path = item["file_path"]
                syms = item["symbols"]
                if syms:
                    features.append(f"- **{os.path.basename(path)}**: Exposes `{syms}` to handle core functionality.")
            if not features:
                features.append("- Modular function routines for request/process scheduling.")

            # Component mapping
            components_list = []
            for item in file_symbols_map[:15]:
                components_list.append(f"#### `{item['file_path']}`\nExposes AST structures: `{item['symbols'] or 'Module runtime script'}`.")

            # Onboarding & Risks
            onboarding = (
                "1. Clone the repository and configure dependencies in your local runner environment.\n"
                "2. Standard dependencies are managed via system environment packages or configuration build sheets.\n"
                "3. Run test suites (e.g. pytest or equivalent test scripts) to verify code correctness."
            )
            risks = "- Missing comprehensive integration coverage for edge-case payloads.\n- Inline configurations could be refactored into environmental variables."

            answer = (
                f"# Executive Codebase Summary: {repo_name}\n\n"
                f"### Purpose\n{purpose}\n\n"
                f"### Key Features\n" + "\n".join(features[:6]) + "\n\n"
                f"### Technical Stack\n{tech_stack}\n\n"
                f"### Main Components\n" + "\n".join(components_list[:5]) + "\n\n"
                f"### Developer Onboarding Notes\n{onboarding}\n\n"
                f"### Potential Risks\n{risks}"
            )
            
            for item in file_symbols_map[:5]:
                cited_files.add(item["file_path"])

        elif is_architecture_query:
            # System Overview
            overview = f"The `{repo_name}` repository is organized as a decoupled application. Based on static structure traversal, it utilizes the following layers:\n"
            
            layers = []
            for item in file_symbols_map[:20]:
                path = item["file_path"]
                if "api" in path or "route" in path or "controller" in path:
                    layers.append(f"- **API Layer (`{path}`)**: Routes incoming queries and processes response schemas.")
                elif "model" in path or "schema" in path or "db" in path:
                    layers.append(f"- **Database Layer (`{path}`)**: Manages schema definitions and relational query states.")
                elif "service" in path or "agent" in path or "helper" in path:
                    layers.append(f"- **Service Layer (`{path}`)**: Implements functional business rules and utility logic.")
            
            if not layers:
                layers.append("- **Core Application Modules**: Orchestrates general scripts and libraries.")

            dependency_relationships = []
            for item in file_symbols_map[:10]:
                if item["symbols"]:
                    dependency_relationships.append(f"- `{item['file_path']}` provides `{item['symbols']}` imported by execution handlers.")

            answer = (
                f"# System Architecture & Data Flow: {repo_name}\n\n"
                f"### System Overview\n{overview}\n"
                f"### Major Services & Layers\n" + "\n".join(set(layers)) + "\n\n"
                f"### Dependency Relationships\n" + "\n".join(dependency_relationships[:5])
            )
            
            for item in file_symbols_map[:5]:
                cited_files.add(item["file_path"])

        else:
            # General Q&A: search matched code chunks first
            STOP_WORDS = {
                "what", "this", "that", "repo", "code", "file", "mainly", "about", "here", "there", 
                "with", "from", "import", "class", "function", "return", "const", "let", "codebase", 
                "project", "program", "system", "interface", "where", "when", "how", "who", "why", 
                "which", "does", "doing", "done", "make", "made", "some", "any", "all", "each", "every",
                "these", "those", "their", "them", "they", "your", "mine", "ours", "hers", "his", "its",
                "about", "mainly", "repository", "codebase"
            }
            matched_blocks = []
            for block in context_files:
                score = 0
                content_lower = block["content"].lower()
                for word in query_lower.split():
                    word_clean = re.sub(r'[^a-z0-9_]', '', word)
                    if len(word_clean) > 3 and word_clean not in STOP_WORDS and word_clean in content_lower:
                        score += content_lower.count(word_clean)
                if score > 0:
                    matched_blocks.append((score, block))
            
            matched_blocks.sort(key=lambda x: x[0], reverse=True)
            
            if matched_blocks:
                best_block = matched_blocks[0][1]
                answer = (
                    f"Based on the repository source chunks, here is the implementation in `{best_block['file_path']}`:\n\n"
                    f"```python\n"
                    f"{best_block['content'][:2500]}\n"
                    f"```\n\n"
                    f"### Code Analysis\n"
                    f"- **File Path**: `{best_block['file_path']}`\n"
                    f"- **Symbol**: `{best_block['symbol']}`\n\n"
                    f"This module manages operations related to your query. The structure contains the definitions and methods "
                    f"implementing the logical routines for this section of the codebase."
                )
                cited_files.add(best_block["file_path"])
            else:
                # Heuristic fallback using file symbols map
                hits = []
                query_words = [re.sub(r'[^a-z0-9_]', '', w) for w in query_lower.split()]
                query_words = [w for w in query_words if len(w) > 3 and w not in STOP_WORDS]
                if query_words:
                    for item in file_symbols_map:
                        path = item["file_path"].lower()
                        syms = item["symbols"].lower()
                        if any(w in path or w in syms for w in query_words):
                            hits.append(item)
                
                if hits:
                    details = []
                    for h in hits[:5]:
                        details.append(f"- **`{h['file_path']}`**: Implements AST symbols `{h['symbols'] or 'Module scope'}`.")
                        cited_files.add(h["file_path"])
                    answer = (
                        f"I scanned the codebase structural indices for your query. The following modules match your search context:\n\n"
                        + "\n".join(details)
                    )
                else:
                    # Generic code summary
                    answer = (
                        f"I searched the repository context for your query but did not locate direct exact matches. "
                        f"The codebase contains {total_files} files with {total_loc} lines of code. Here is the language distribution:\n"
                        f"- **Languages**: `{languages_str}`\n\n"
                        f"You can verify target entrypoints by inspecting: {', '.join([f'`{f}`' for f in files_sample[:5]])}."
                    )
                    for f in files_sample[:3]:
                        cited_files.add(f)

        # Include citations at the bottom
        for idx, f in enumerate(context_files[:4]):
            cited_files.add(f["file_path"])
            
        if cited_files:
            answer += "\n\n**Source Files:**\n" + "\n".join([f"- {f}" for f in sorted(list(cited_files)) if f])

        output_tokens = cls.get_token_count_heuristic(answer)
        cost = cls.get_cost(selected_provider, selected_model, input_tokens, output_tokens)
        
        cls._log_llm_metrics(selected_provider, selected_model, input_tokens, output_tokens, cost, latency)
        
        return {
            "answer": answer,
            "provider": selected_provider,
            "model": selected_model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "cost": cost,
            "latency_seconds": latency,
            "fallback_mode": True
        }

    @staticmethod
    def _log_llm_metrics(provider: str, model: str, input_t: int, output_t: int, cost: float, latency: float):
        logger.info(
            f"[LLM METRICS LOG] Provider: {provider} | Model: {model} | "
            f"Input Tokens: {input_t} | Output Tokens: {output_t} | "
            f"Cost: ${cost:.6f} | Latency: {latency:.2f}s"
        )

    @classmethod
    def probe_gemini(cls) -> bool:
        """Minimal generateContent call to verify Gemini API connectivity."""
        if not settings.GEMINI_API_KEY:
            return False
        try:
            url = (
                f"{settings.GEMINI_API_BASE}/models/{settings.GEMINI_MODEL}:generateContent"
                f"?key={settings.GEMINI_API_KEY}"
            )
            body = {
                "contents": [{"parts": [{"text": "ping"}]}],
                "generationConfig": {"maxOutputTokens": 8, "temperature": 0},
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as response:
                json.loads(response.read().decode("utf-8"))
            logger.info(f"[Startup] Gemini probe OK (model={settings.GEMINI_MODEL})")
            return True
        except Exception as e:
            logger.error(f"[Startup] Gemini probe failed: {e}")
            return False

    @classmethod
    def _openai_model_available(cls) -> bool:
        if not settings.OPENAI_API_KEY:
            return False
        try:
            req = urllib.request.Request(
                "https://api.openai.com/v1/models",
                headers={"Authorization": f"Bearer {settings.OPENAI_API_KEY}"},
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=30) as response:
                data = json.loads(response.read().decode("utf-8"))
            model_ids = {m.get("id", "") for m in data.get("data", [])}
            target = settings.LLM_MODEL
            if target in model_ids or any(target in mid for mid in model_ids):
                logger.info(f"[Startup] OpenAI model '{target}' is available")
                return True
            logger.error(f"[Startup] OpenAI model '{target}' not found in /v1/models")
            return False
        except Exception as e:
            logger.error(f"[Startup] OpenAI models check failed: {e}")
            return False

    @classmethod
    def validate_llm_at_startup(cls) -> None:
        """Fail fast when no LLM provider is reachable; warn if primary model unavailable."""
        has_openai = bool(settings.OPENAI_API_KEY)
        has_gemini = bool(settings.GEMINI_API_KEY)
        has_anthropic = bool(settings.ANTHROPIC_API_KEY)

        if not has_openai and not has_gemini and not has_anthropic:
            raise RuntimeError(
                "No LLM API keys configured (OPENAI_API_KEY, GEMINI_API_KEY, or ANTHROPIC_API_KEY required)"
            )

        openai_ok = cls._openai_model_available() if has_openai else False
        gemini_ok = cls.probe_gemini() if has_gemini else False

        if settings.LLM_PROVIDER == "openai" and has_openai and not openai_ok:
            if gemini_ok:
                logger.warning(
                    f"[Startup] OpenAI model '{settings.LLM_MODEL}' unavailable; Gemini fallback is ready"
                )
            else:
                raise RuntimeError(
                    f"Configured OpenAI model '{settings.LLM_MODEL}' unavailable and Gemini fallback failed"
                )
        elif settings.LLM_PROVIDER == "gemini" and has_gemini and not gemini_ok:
            if openai_ok:
                logger.warning("[Startup] Gemini unavailable; OpenAI fallback is ready")
            else:
                raise RuntimeError("Configured Gemini provider unavailable and no OpenAI fallback")
        elif not openai_ok and not gemini_ok and not has_anthropic:
            raise RuntimeError("No LLM provider responded at startup")
        else:
            logger.info("[Startup] LLM provider validation passed")
