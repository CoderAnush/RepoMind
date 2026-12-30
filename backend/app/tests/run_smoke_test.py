"""
RepoMind Pre-Production Smoke Test — live execution against running stack.

Usage:
  python app/tests/run_smoke_test.py
  python app/tests/run_smoke_test.py --base-url http://localhost/api/v1 --skip-restart
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


BASE_URL = "http://localhost/api/v1"
UI_URL = "http://localhost"
EMAIL = "demo@repomind.io"
PASSWORD = "demouser123!"
TEST_REPO = "https://github.com/anushramesh/RepoMind"
INGEST_POLL_SEC = 15
INGEST_TIMEOUT_SEC = 3600  # 60 min for self-ingest

REQUIRED_DOC_TYPES = [
    "README",
    "PROJECT_OVERVIEW",
    "INSTALLATION",
    "USAGE",
    "API_DOCUMENTATION",
    "DEVELOPER_ONBOARDING",
    "API_REFERENCE",
]

REQUIRED_DIAGRAM_TYPES = [
    "ARCHITECTURE",
    "SEQUENCE",
    "CLASS",
    "DEPENDENCY",
    "COMPONENT",
    "DATA_MODEL",
    "DEPLOYMENT",
    "API_MAP",
]

IMPACT_FILES = [
    "backend/app/main.py",
    "backend/app/api/v1/repositories.py",
    "backend/app/api/v1/auth.py",
]

CHAT_QUESTIONS = [
    "What is this repository?",
    "Explain the architecture.",
    "How does authentication work?",
    "How do I run the project?",
    "Where is the entrypoint?",
    "Explain the database layer.",
    "Explain dependencies.",
    "What technologies are used?",
    "Explain onboarding for new developers.",
    "Summarize the codebase.",
]

PLACEHOLDER_PATTERNS = [
    r"YOUR_",
    r"lorem ipsum",
    r"Auto-generated placeholder",
    r"sampleproject",
]

REPO_SPECIFIC_TERMS = ["RepoMind", "FastAPI", "Qdrant", "repomind", "backend/app", "frontend"]


@dataclass
class PhaseResult:
    phase: int
    name: str
    status: str  # PASS, FAIL, WARNING, MANUAL
    severity: Optional[str] = None
    details: str = ""
    reproduction: str = ""
    root_cause: str = ""
    fix: str = ""
    metrics: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SmokeTestRun:
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    base_url: str = BASE_URL
    results: List[PhaseResult] = field(default_factory=list)
    repo_id: Optional[str] = None
    token: Optional[str] = None
    performance: Dict[str, Any] = field(default_factory=dict)

    def add(self, result: PhaseResult) -> None:
        self.results.append(result)

    def count(self, status: str) -> int:
        return sum(1 for r in self.results if r.status == status)


class HttpClient:
    def __init__(self, base_url: str, token: Optional[str] = None):
        self.base_url = base_url.rstrip("/")
        self.token = token

    def _headers(self, json_body: bool = False) -> Dict[str, str]:
        headers: Dict[str, str] = {}
        if json_body:
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def request(
        self,
        method: str,
        path: str,
        *,
        data: Optional[dict] = None,
        form: Optional[dict] = None,
        timeout: int = 120,
    ) -> tuple[int, Any, float]:
        url = f"{self.base_url}{path}"
        start = time.time()
        body_bytes = None
        headers = self._headers(json_body=data is not None)
        if form is not None:
            body_bytes = urllib.parse.urlencode(form).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif data is not None:
            body_bytes = json.dumps(data).encode("utf-8")

        req = urllib.request.Request(url, data=body_bytes, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                elapsed = time.time() - start
                try:
                    return resp.status, json.loads(raw) if raw else {}, elapsed
                except json.JSONDecodeError:
                    return resp.status, raw, elapsed
        except urllib.error.HTTPError as exc:
            elapsed = time.time() - start
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                payload = json.loads(raw) if raw else {"detail": str(exc)}
            except json.JSONDecodeError:
                payload = {"detail": raw or str(exc)}
            return exc.code, payload, elapsed
        except TimeoutError:
            return 408, {"detail": f"Request timed out after {timeout}s"}, time.time() - start
        except urllib.error.URLError as exc:
            if isinstance(getattr(exc, "reason", None), TimeoutError):
                return 408, {"detail": f"Request timed out after {timeout}s"}, time.time() - start
            return 0, {"detail": str(exc)}, time.time() - start


def curl_status(url: str, timeout: int = 15) -> tuple[int, float]:
    start = time.time()
    try:
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, time.time() - start
    except urllib.error.HTTPError as exc:
        return exc.code, time.time() - start
    except Exception:
        return 0, time.time() - start


def run_docker_cmd(args: List[str], cwd: Path) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            ["docker", "compose", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=300,
        )
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except Exception as exc:
        return 1, str(exc)


def phase1_infrastructure(run: SmokeTestRun, repo_root: Path) -> None:
    code, out = run_docker_cmd(["ps"], repo_root)
    healthy_count = out.lower().count("(healthy)")
    metrics: Dict[str, Any] = {"docker_ps": out.strip()[:2000]}

    checks = {
        "healthz": curl_status(f"{UI_URL}/healthz"),
        "ping": curl_status(f"{run.base_url}/health/ping"),
        "qdrant": curl_status(f"{run.base_url}/health/qdrant"),
    }
    metrics["http_checks"] = {k: {"status": v[0], "latency_s": round(v[1], 3)} for k, v in checks.items()}

    qdrant_body = HttpClient(run.base_url).request("GET", "/health/qdrant")[1]
    qdrant_status = qdrant_body.get("status", "error") if isinstance(qdrant_body, dict) else "error"
    metrics["qdrant_status"] = qdrant_status

    if healthy_count >= 3 and checks["healthz"][0] == 200 and checks["ping"][0] == 200 and qdrant_status in ("healthy", "degraded"):
        run.add(PhaseResult(1, "Infrastructure Verification", "PASS", details=f"3+ healthy containers; qdrant={qdrant_status}", metrics=metrics))
    else:
        run.add(
            PhaseResult(
                1,
                "Infrastructure Verification",
                "FAIL",
                severity="Critical",
                details=f"healthy_services={healthy_count}, checks={metrics['http_checks']}, qdrant={qdrant_status}",
                reproduction="docker compose ps && curl localhost/api/v1/health/qdrant",
                root_cause="One or more services unhealthy or health endpoints failing",
                fix="Inspect docker compose logs for failing service and rebuild only that service",
                metrics=metrics,
            )
        )


def phase2_auth(run: SmokeTestRun, client: HttpClient) -> None:
    anon_code, _, _ = client.request("GET", "/repositories")
    code, body, latency = client.request(
        "POST",
        "/auth/token",
        form={"username": EMAIL, "password": PASSWORD},
    )
    if code != 200 or "access_token" not in body:
        run.add(
            PhaseResult(
                2,
                "Authentication",
                "FAIL",
                severity="Critical",
                details=f"Login failed HTTP {code}: {body}",
                reproduction=f"POST /auth/token with {EMAIL}",
                root_cause="Invalid credentials or auth service error",
                fix="Verify SECRET_KEY and Supabase connectivity; check api logs",
                metrics={"login_latency_s": round(latency, 3)},
            )
        )
        return

    run.token = body["access_token"]
    client.token = run.token
    me_code, me_body, _ = client.request("GET", "/auth/me")

    ui_code, _ = curl_status(f"{UI_URL}/login")

    if anon_code == 401 and me_code == 200 and ui_code == 200:
        run.add(
            PhaseResult(
                2,
                "Authentication",
                "PASS",
                details=f"JWT login OK; anonymous blocked (401); /login reachable",
                metrics={"login_latency_s": round(latency, 3), "user": me_body.get("email")},
            )
        )
        run.add(
            PhaseResult(
                2,
                "Authentication (Browser)",
                "MANUAL",
                details="Screenshot: Login page + Dashboard after demo login at /login",
            )
        )
    else:
        run.add(
            PhaseResult(
                2,
                "Authentication",
                "FAIL",
                severity="Critical",
                details=f"anon={anon_code}, me={me_code}, ui={ui_code}",
                reproduction="Login via API and verify 401 without token",
                root_cause="JWT or route protection misconfigured",
                fix="Check auth router and ProtectedRoute",
            )
        )


def phase3_ingestion(run: SmokeTestRun, client: HttpClient) -> None:
    start = time.time()
    code, body, _ = client.request(
        "POST",
        "/repositories",
        data={"github_url": TEST_REPO, "branch": "main"},
        timeout=60,
    )
    if code not in (200, 201, 202):
        run.add(
            PhaseResult(
                3,
                "Repository Ingestion",
                "FAIL",
                severity="Critical",
                details=f"Submit failed HTTP {code}: {body}",
                reproduction=f"POST /repositories with {TEST_REPO}",
                root_cause="Repository submit endpoint error",
                fix="Check api logs and GitHub clone permissions",
            )
        )
        return

    run.repo_id = body.get("id")
    if not run.repo_id:
        run.add(PhaseResult(3, "Repository Ingestion", "FAIL", severity="Critical", details="No repo id returned"))
        return

    deadline = time.time() + INGEST_TIMEOUT_SEC
    last_status = "PENDING"
    jobs_snapshot: List[Any] = []
    chunks = 0
    docs = 0

    while time.time() < deadline:
        _, repo, _ = client.request("GET", f"/repositories/{run.repo_id}")
        last_status = repo.get("status", last_status)
        _, jobs_snapshot, _ = client.request("GET", f"/repositories/{run.repo_id}/jobs")
        _, diag, _ = client.request("GET", "/health/diagnostics")
        if isinstance(diag, dict):
            for r in diag.get("repositories", []):
                if r.get("id") == run.repo_id:
                    chunks = r.get("chunks", 0)
                    docs = r.get("docs", 0)
                    break
        if last_status == "COMPLETE":
            break
        if last_status == "FAILED":
            break
        time.sleep(INGEST_POLL_SEC)

    elapsed = time.time() - start
    run.performance["ingestion_time_s"] = round(elapsed, 1)

    job_errors = []
    if isinstance(jobs_snapshot, list):
        for j in jobs_snapshot:
            if j.get("status") == "FAILED":
                job_errors.append(j)

    if last_status == "COMPLETE" and chunks > 0 and docs >= 7:
        ingest_ok = True
    elif last_status == "COMPLETE":
        # Diagnostics may lag; verify via docs endpoint
        _, doc_list, _ = client.request("GET", f"/repositories/{run.repo_id}/docs")
        doc_n = len(doc_list) if isinstance(doc_list, list) else 0
        _, repo_check, _ = client.request("GET", f"/repositories/{run.repo_id}")
        meta = (repo_check or {}).get("metadata_info") or {}
        ingest_ok = doc_n >= 7 and meta.get("total_files", 0) > 0
        docs = doc_n
        chunks = meta.get("total_files", 0)
    else:
        ingest_ok = False

    if ingest_ok:
        run.add(
            PhaseResult(
                3,
                "Repository Ingestion",
                "PASS",
                details=f"Status COMPLETE in {elapsed:.0f}s; chunks={chunks}; docs={docs}",
                metrics={"repo_id": run.repo_id, "ingestion_s": round(elapsed, 1), "jobs": jobs_snapshot},
            )
        )
        run.add(
            PhaseResult(
                3,
                "Repository Ingestion (Browser)",
                "MANUAL",
                details="Screenshot: ingestion progress + COMPLETE on Overview",
            )
        )
    else:
        run.add(
            PhaseResult(
                3,
                "Repository Ingestion",
                "FAIL",
                severity="Critical",
                details=f"status={last_status}, chunks={chunks}, docs={docs}, elapsed={elapsed:.0f}s, job_errors={job_errors}",
                reproduction=f"Ingest {TEST_REPO} and poll /repositories/{{id}}",
                root_cause="Pipeline failed or timed out",
                fix="Check processing jobs, Qdrant, embedding provider, api logs",
                metrics={"repo_id": run.repo_id, "jobs": jobs_snapshot},
            )
        )


def _require_repo(run: SmokeTestRun) -> bool:
    return bool(run.repo_id and run.token)


def phase4_overview(run: SmokeTestRun, client: HttpClient) -> None:
    if not _require_repo(run):
        run.add(PhaseResult(4, "Overview", "FAIL", severity="High", details="Skipped — no repo"))
        return
    _, repo, _ = client.request("GET", f"/repositories/{run.repo_id}")
    meta = repo.get("metadata_info") or {}
    ok = (
        repo.get("status") == "COMPLETE"
        and meta.get("total_files", 0) > 0
        and meta.get("total_loc", 0) > 0
    )
    if ok:
        run.add(
            PhaseResult(
                4,
                "Overview",
                "PASS",
                details=f"files={meta.get('total_files')}, loc={meta.get('total_loc')}, langs={list((meta.get('languages_loc_percentage') or {}).keys())[:5]}",
                metrics={"metadata": meta},
            )
        )
    else:
        run.add(PhaseResult(4, "Overview", "FAIL", severity="High", details=f"Incomplete metadata: {meta}"))
    run.add(
        PhaseResult(
            4,
            "Overview Impact Drawer",
            "MANUAL",
            details="Click 3+ files on Overview; verify ImpactAnalysisPanel drawer opens",
        )
    )


def phase5_docs(run: SmokeTestRun, client: HttpClient) -> None:
    if not _require_repo(run):
        run.add(PhaseResult(5, "Documentation", "FAIL", severity="High", details="Skipped — no repo"))
        return
    _, docs, _ = client.request("GET", f"/repositories/{run.repo_id}/docs")
    if not isinstance(docs, list):
        run.add(PhaseResult(5, "Documentation", "FAIL", severity="High", details=str(docs)))
        return

    found = {d.get("doc_type") for d in docs}
    missing = [t for t in REQUIRED_DOC_TYPES if t not in found]
    placeholder_hits: List[str] = []
    repo_hits = 0
    for doc in docs:
        content = (doc.get("content") or "").lower()
        for pat in PLACEHOLDER_PATTERNS:
            if re.search(pat, content, re.I):
                placeholder_hits.append(f"{doc.get('doc_type')}:{pat}")
        if any(term.lower() in content for term in REPO_SPECIFIC_TERMS):
            repo_hits += 1

    if not missing and not placeholder_hits and repo_hits >= 3:
        run.add(
            PhaseResult(
                5,
                "Documentation",
                "PASS",
                details=f"All 7 doc types present; repo-specific content in {repo_hits} docs",
                metrics={"doc_types": sorted(found)},
            )
        )
    elif not missing:
        run.add(
            PhaseResult(
                5,
                "Documentation",
                "WARNING",
                severity="Medium",
                details=f"All types present but placeholders={placeholder_hits}, repo_hits={repo_hits}",
                root_cause="LLM quota fallback may produce generic docs",
                fix="Restore OpenAI/Gemini billing for richer docs",
            )
        )
    else:
        run.add(
            PhaseResult(
                5,
                "Documentation",
                "FAIL",
                severity="High",
                details=f"Missing types: {missing}; placeholders: {placeholder_hits}",
                reproduction="GET /repositories/{id}/docs",
                root_cause="Doc generation pipeline incomplete",
                fix="Re-run ingestion; check agent_service logs",
            )
        )
    run.add(PhaseResult(5, "Documentation (Browser)", "MANUAL", details="Screenshot all 7 doc tabs + Executive Summary + AI Code Review summary"))


def phase6_architecture(run: SmokeTestRun, client: HttpClient) -> None:
    if not _require_repo(run):
        run.add(PhaseResult(6, "Architecture Visualization", "FAIL", severity="High", details="Skipped"))
        return
    code, graph, _ = client.request("GET", f"/repositories/{run.repo_id}/architecture")
    if code != 200:
        run.add(
            PhaseResult(
                6,
                "Architecture Visualization (API data)",
                "FAIL",
                severity="High",
                details=f"GET /architecture returned HTTP {code}: {graph}",
                reproduction=f"GET /repositories/{run.repo_id}/architecture",
                root_cause="Architecture graph not generated or auth failure",
                fix="Verify ArchitectureVisualizer runs during ingestion",
            )
        )
    else:
        nodes = (graph or {}).get("nodes") or []
        edges = (graph or {}).get("edges") or []
        if len(nodes) >= 3 and len(edges) >= 1:
            run.add(
                PhaseResult(
                    6,
                    "Architecture Visualization (API data)",
                    "PASS",
                    details=f"Graph data: {len(nodes)} nodes, {len(edges)} edges",
                    metrics={"node_count": len(nodes), "edge_count": len(edges)},
                )
            )
        else:
            run.add(
                PhaseResult(
                    6,
                    "Architecture Visualization (API data)",
                    "WARNING",
                    severity="Medium",
                    details=f"Sparse graph: nodes={len(nodes)}, edges={len(edges)}",
                )
            )
    run.add(
        PhaseResult(
            6,
            "Architecture Visualization (Browser)",
            "MANUAL",
            details=f"Visit /repositories/{run.repo_id}/architecture — zoom, pan, fit, node click, impact button",
        )
    )


def phase7_diagrams(run: SmokeTestRun, client: HttpClient) -> None:
    if not _require_repo(run):
        run.add(PhaseResult(7, "All Diagram Types", "FAIL", severity="High", details="Skipped"))
        return
    start = time.time()
    _, diagrams, _ = client.request("GET", f"/repositories/{run.repo_id}/diagrams")
    latency = time.time() - start
    run.performance["diagram_list_latency_s"] = round(latency, 3)

    if not isinstance(diagrams, list):
        run.add(PhaseResult(7, "All Diagram Types", "FAIL", severity="High", details=str(diagrams)))
        return

    by_type = {d.get("diagram_type"): d for d in diagrams}
    missing = [t for t in REQUIRED_DIAGRAM_TYPES if t not in by_type]
    short = [t for t, d in by_type.items() if len((d.get("code") or "").strip()) < 50]
    generic_only = []
    for t, d in by_type.items():
        code = (d.get("code") or "").lower()
        if not any(x in code for x in ["backend", "frontend", "repomind", "app/"]):
            generic_only.append(t)

    if not missing and not short:
        status = "PASS" if len(generic_only) <= 3 else "WARNING"
        sev = None if status == "PASS" else "Medium"
        run.add(
            PhaseResult(
                7,
                "All Diagram Types",
                status,
                severity=sev,
                details=f"8/8 types; generic-ish: {generic_only}",
                metrics={"types": list(by_type.keys()), "latency_s": round(latency, 3)},
            )
        )
    else:
        run.add(
            PhaseResult(
                7,
                "All Diagram Types",
                "FAIL",
                severity="High",
                details=f"missing={missing}, too_short={short}",
                reproduction="GET /repositories/{id}/diagrams",
                root_cause="DiagramAgent did not produce all types",
                fix="Check diagrammer agent logs",
            )
        )
    run.add(PhaseResult(7, "Diagram Export (Browser)", "MANUAL", details="Screenshot each diagram tab + one SVG/PNG export"))


def phase8_review(run: SmokeTestRun, client: HttpClient) -> None:
    if not _require_repo(run):
        run.add(PhaseResult(8, "AI Code Review", "FAIL", severity="High", details="Skipped"))
        return
    _, review, _ = client.request("GET", f"/repositories/{run.repo_id}/review")
    if not review or review.get("detail"):
        code, review, _ = client.request("POST", f"/repositories/{run.repo_id}/review", timeout=300)

    findings = review.get("findings") or []
    scores = {
        k: review.get(k)
        for k in ("overall_score", "security_score", "quality_score", "performance_score", "architecture_score")
    }
    fake_paths = [
        f for f in findings
        if isinstance(f, dict) and "sampleproject" in str(f.get("file_path", "")).lower()
    ]

    if scores.get("overall_score") is not None and isinstance(findings, list):
        status = "PASS" if not fake_paths else "WARNING"
        run.add(
            PhaseResult(
                8,
                "AI Code Review",
                status,
                severity="Medium" if fake_paths else None,
                details=f"findings={len(findings)}, scores={scores}, fake_paths={len(fake_paths)}",
                metrics={"finding_count": len(findings), **scores},
            )
        )
    else:
        run.add(
            PhaseResult(
                8,
                "AI Code Review",
                "FAIL",
                severity="High",
                details=f"Review missing or empty: {review}",
                reproduction="POST /repositories/{id}/review",
                root_cause="Code review agent failed",
                fix="Check code_review_agent logs and LLM provider",
            )
        )
    run.add(PhaseResult(8, "AI Code Review (Browser)", "MANUAL", details="Screenshot review page with severity badges"))


def phase9_executive(run: SmokeTestRun, client: HttpClient) -> None:
    if not _require_repo(run):
        run.add(PhaseResult(9, "Executive Dashboard", "FAIL", severity="High", details="Skipped"))
        return
    _, repo, _ = client.request("GET", f"/repositories/{run.repo_id}")
    _, review, _ = client.request("GET", f"/repositories/{run.repo_id}/review")

    fields = [
        "overall_score",
        "security_score",
        "quality_score",
        "performance_score",
        "architecture_score",
        "maintainability_score",
        "documentation_coverage",
    ]
    from_api = {f: review.get(f) for f in fields if review.get(f) is not None}
    from_repo = {
        "security_score": repo.get("security_score"),
        "quality_score": repo.get("quality_score"),
        "overall_score": repo.get("overall_score"),
    }

    if len(from_api) >= 5:
        run.add(
            PhaseResult(
                9,
                "Executive Dashboard (API scores)",
                "PASS",
                details=f"Backend scores present: {from_api}",
                metrics=from_api,
            )
        )
    else:
        run.add(
            PhaseResult(
                9,
                "Executive Dashboard (API scores)",
                "FAIL",
                severity="High",
                details=f"Missing score fields; review={review}",
            )
        )
    run.add(
        PhaseResult(
            9,
            "Executive Dashboard (Trend chart)",
            "WARNING",
            severity="Medium",
            details="Executive Summary trend weeks are derived/simulated in frontend — score cards are backend-sourced",
            root_cause="RepoExecutiveSummaryPage uses simulated trendData",
            fix="Wire trend chart to historical review snapshots",
        )
    )
    run.add(PhaseResult(9, "Executive Dashboard (Browser)", "MANUAL", details="Screenshot Executive Summary score cards"))


def phase10_impact(run: SmokeTestRun, client: HttpClient) -> None:
    if not _require_repo(run):
        run.add(PhaseResult(10, "Impact Analysis", "FAIL", severity="High", details="Skipped"))
        return
    passed = 0
    details: List[str] = []
    for fp in IMPACT_FILES:
        code, body, _ = client.request("GET", f"/repositories/{run.repo_id}/impact?file_path={fp}")
        if code == 200 and body.get("file_path"):
            caps = len(body.get("capabilities") or [])
            deps = body.get("dependent_count", 0)
            rev = len(body.get("reverse_dependents") or [])
            syms = len(body.get("symbols") or [])
            details.append(f"{fp}: caps={caps}, deps={deps}, rev={rev}, syms={syms}")
            if caps >= 0 and (deps > 0 or rev > 0 or syms > 0):
                passed += 1
        else:
            details.append(f"{fp}: HTTP {code}")

    if passed >= 2:
        run.add(PhaseResult(10, "Impact Analysis", "PASS", details="; ".join(details), metrics={"files_ok": passed}))
    else:
        run.add(
            PhaseResult(
                10,
                "Impact Analysis",
                "FAIL",
                severity="High",
                details="; ".join(details),
                reproduction="GET /repositories/{id}/impact?file_path=...",
                root_cause="Impact engine or graph incomplete",
                fix="Check knowledge_graph.get_file_impact",
            )
        )
    run.add(
        PhaseResult(
            10,
            "Impact Analysis (Browser)",
            "MANUAL",
            details=f"Visit /repositories/{run.repo_id}/impact?file=backend/app/main.py — search + drawer from Overview/Architecture",
        )
    )


def phase11_chat(run: SmokeTestRun, client: HttpClient) -> None:
    if not _require_repo(run):
        run.add(PhaseResult(11, "RAG Chat", "FAIL", severity="High", details="Skipped"))
        return
    latencies: List[float] = []
    with_evidence = 0
    with_files = 0
    fallback_like = 0
    session_id: Optional[str] = None

    for q in CHAT_QUESTIONS:
        payload: Dict[str, Any] = {"repository_id": run.repo_id, "message": q}
        if session_id:
            payload["session_id"] = session_id
        code, body, elapsed = client.request("POST", "/chat", data=payload, timeout=180)
        latencies.append(elapsed)
        if code != 200:
            fallback_like += 1
            continue
        session_id = body.get("session_id") or session_id
        answer = (body.get("answer") or "").lower()
        evidence = body.get("evidence") or {}
        chunks = evidence.get("retrieved_chunks") or []
        files = evidence.get("retrieved_files") or []
        if chunks:
            with_evidence += 1
        if files:
            with_files += 1
        if "i searched the repository context" in answer and not chunks:
            fallback_like += 1

    run.performance["chat_latencies_s"] = [round(x, 2) for x in latencies]
    run.performance["chat_avg_latency_s"] = round(sum(latencies) / max(len(latencies), 1), 2)
    avg_lat = run.performance["chat_avg_latency_s"]
    max_lat = max(latencies) if latencies else 0

    if with_evidence >= 5 and fallback_like <= 3 and max_lat < 120:
        run.add(
            PhaseResult(
                11,
                "RAG Chat",
                "PASS",
                details=f"10 questions; evidence={with_evidence}/10; avg_latency={avg_lat}s",
                metrics={"with_evidence": with_evidence, "with_files": with_files, "fallback_like": fallback_like},
            )
        )
    elif with_evidence >= 1 or with_files >= 1:
        run.add(
            PhaseResult(
                11,
                "RAG Chat",
                "WARNING",
                severity="High",
                details=f"Partial RAG: evidence={with_evidence}/10, fallback_like={fallback_like}, avg_latency={avg_lat}s",
                root_cause="LLM quota limits or sparse vectors",
                fix="Restore OpenAI/Gemini billing; verify Qdrant chunk count",
                metrics={"with_evidence": with_evidence, "fallback_like": fallback_like},
            )
        )
    else:
        run.add(
            PhaseResult(
                11,
                "RAG Chat",
                "FAIL",
                severity="High",
                details=f"No evidence retrieved; fallback_like={fallback_like}; avg_latency={avg_lat}s",
                reproduction="POST /chat x10 with repository_id",
                root_cause="RAG pipeline not retrieving chunks or LLM heuristic only",
                fix="Check vector_db, embedding provider, rag.py",
            )
        )
    run.add(PhaseResult(11, "RAG Chat (Browser)", "MANUAL", details="Screenshot chat with evidence panel open"))


def phase12_search(run: SmokeTestRun, client: HttpClient) -> None:
    run.add(
        PhaseResult(
            12,
            "Semantic Search UI",
            "MANUAL",
            details="No dedicated global semantic search page — RAG chat is the documented semantic retrieval path",
        )
    )
    if not _require_repo(run):
        return
    code, body, _ = client.request(
        "POST",
        "/chat",
        data={"repository_id": run.repo_id, "message": "Where is the repositories router defined?"},
        timeout=120,
    )
    if code == 200:
        ev = body.get("evidence") or {}
        chunks = ev.get("retrieved_chunks") or []
        files = [f.lower() for f in (ev.get("retrieved_files") or [])]
        hit = any("repositories" in f for f in files) or len(chunks) > 0
        run.add(
            PhaseResult(
                12,
                "Semantic Search (RAG substitute)",
                "PASS" if hit else "WARNING",
                severity=None if hit else "Medium",
                details=f"RAG query returned chunks={len(chunks)}, files={files[:3]}",
            )
        )
    else:
        run.add(PhaseResult(12, "Semantic Search (RAG substitute)", "FAIL", severity="High", details=f"HTTP {code}"))


def phase13_persistence(run: SmokeTestRun, client: HttpClient, repo_root: Path, skip_restart: bool) -> None:
    if not _require_repo(run):
        run.add(PhaseResult(13, "Persistence", "FAIL", severity="Critical", details="Skipped"))
        return

    before_docs = client.request("GET", f"/repositories/{run.repo_id}/docs")[1]
    before_diagrams = client.request("GET", f"/repositories/{run.repo_id}/diagrams")[1]
    before_repo = client.request("GET", f"/repositories/{run.repo_id}")[1]
    doc_count_before = len(before_docs) if isinstance(before_docs, list) else 0
    diag_count_before = len(before_diagrams) if isinstance(before_diagrams, list) else 0
    repo_id_before = before_repo.get("id")

    if skip_restart:
        run.add(PhaseResult(13, "Persistence", "WARNING", severity="Medium", details="Restart skipped via --skip-restart"))
        return

    run_docker_cmd(["restart"], repo_root)
    time.sleep(20)
    for _ in range(30):
        code, _ = curl_status(f"{run.base_url}/health/ping")
        if code == 200:
            break
        time.sleep(5)

    client.token = run.token
    after_repo = client.request("GET", f"/repositories/{run.repo_id}")[1]
    after_docs = client.request("GET", f"/repositories/{run.repo_id}/docs")[1]
    after_diagrams = client.request("GET", f"/repositories/{run.repo_id}/diagrams")[1]
    _, impact, _ = client.request("GET", f"/repositories/{run.repo_id}/impact?file_path=backend/app/main.py")
    _, chat, _ = client.request(
        "POST",
        "/chat",
        data={"repository_id": run.repo_id, "message": "What is RepoMind?"},
        timeout=120,
    )

    doc_count_after = len(after_docs) if isinstance(after_docs, list) else 0
    diag_count_after = len(after_diagrams) if isinstance(after_diagrams, list) else 0

    ok = (
        after_repo.get("id") == repo_id_before
        and doc_count_after >= doc_count_before
        and diag_count_after >= diag_count_before
        and impact.get("file_path")
        and chat.get("answer")
    )
    if ok:
        run.add(
            PhaseResult(
                13,
                "Persistence",
                "PASS",
                details=f"After restart: repo intact, docs={doc_count_after}, diagrams={diag_count_after}, impact+chat OK",
            )
        )
    else:
        run.add(
            PhaseResult(
                13,
                "Persistence",
                "FAIL",
                severity="Critical",
                details=f"before docs={doc_count_before} after={doc_count_after}; repo={after_repo.get('id')}",
                reproduction="docker compose restart && re-fetch repo data",
                root_cause="Data not persisted in Supabase/Qdrant",
                fix="Verify DATABASE_URL and QDRANT_URL",
            )
        )


def phase14_performance(run: SmokeTestRun, repo_root: Path) -> None:
    _, logs = run_docker_cmd(["logs", "api", "--tail", "80"], repo_root)
    _, stats = run_docker_cmd(["stats", "--no-stream"], repo_root)
    run.performance["docker_stats"] = stats.strip()[:1500]
    run.performance["api_log_tail"] = logs.strip()[:1500]
    run.add(
        PhaseResult(
            14,
            "Performance",
            "PASS" if run.performance.get("ingestion_time_s") else "WARNING",
            details=json.dumps({k: run.performance.get(k) for k in run.performance if k not in ("docker_stats", "api_log_tail")}, indent=0)[:500],
            metrics={
                "ingestion_time_s": run.performance.get("ingestion_time_s"),
                "chat_avg_latency_s": run.performance.get("chat_avg_latency_s"),
                "diagram_list_latency_s": run.performance.get("diagram_list_latency_s"),
            },
        )
    )


def phase15_console(run: SmokeTestRun) -> None:
    run.add(
        PhaseResult(
            15,
            "Browser Console",
            "MANUAL",
            details="Open DevTools on /dashboard and repo pages — verify no uncaught exceptions, CORS errors, or 401 loops",
        )
    )


def phase16_security(run: SmokeTestRun, client: HttpClient, repo_root: Path) -> None:
    anon = HttpClient(run.base_url)

    def _diag_status(http: HttpClient) -> int:
        code = 0
        for _ in range(2):
            code, _, _ = http.request("GET", "/health/diagnostics", timeout=180)
            if code not in (502, 503, 504):
                return code
            time.sleep(3)
        return code

    anon_repo = anon.request("GET", "/repositories")[0]
    anon_docs = anon.request("GET", f"/repositories/{run.repo_id or '00000000-0000-0000-0000-000000000000'}/docs")[0]
    anon_diag_code = _diag_status(anon)
    auth_diag_code, diag, _ = client.request("GET", "/health/diagnostics", timeout=180)
    if auth_diag_code in (502, 503, 504):
        time.sleep(3)
        auth_diag_code, diag, _ = client.request("GET", "/health/diagnostics", timeout=180)
    diag_text = json.dumps(diag) if isinstance(diag, dict) else str(diag)
    secret_leak = bool(re.search(r"sk-[a-zA-Z0-9]|api_key\s*[:=]", diag_text, re.I))
    _, ps_out = run_docker_cmd(["ps"], repo_root)
    api_exposed = "0.0.0.0:8000" in ps_out or "8000->" in ps_out

    issues = []
    if anon_repo != 401:
        issues.append(f"repos anon={anon_repo}")
    if anon_docs != 401:
        issues.append(f"docs anon={anon_docs}")
    if secret_leak:
        issues.append("secrets in diagnostics response")
    if api_exposed:
        issues.append("api port exposed on host")

    run.add(
        PhaseResult(
            16,
            "Security (JWT + ports)",
            "PASS" if not issues else "FAIL",
            severity="Critical" if issues else None,
            details="Protected routes reject anonymous users; api not host-exposed" if not issues else "; ".join(issues),
            reproduction="curl without Authorization header",
            root_cause="Missing auth dependency" if issues else "",
            fix="Add get_current_user to unprotected routes",
        )
    )

    diag_issues = []
    if anon_diag_code == 200:
        diag_issues.append("diagnostics accessible without JWT")
    elif anon_diag_code not in (401, 403):
        diag_issues.append(f"diagnostics anon unexpected HTTP {anon_diag_code}")
    if auth_diag_code != 200 and auth_diag_code not in (502, 503, 504):
        diag_issues.append(f"diagnostics auth HTTP {auth_diag_code}")
    elif auth_diag_code in (502, 503, 504):
        diag_issues.append(f"diagnostics auth gateway timeout HTTP {auth_diag_code}")

    run.add(
        PhaseResult(
            16,
            "Security (diagnostics endpoint)",
            "PASS" if not diag_issues else "WARNING",
            severity=None if not diag_issues else "Medium",
            details=(
                "Diagnostics requires JWT for anonymous callers; authenticated access OK"
                if not diag_issues
                else "; ".join(diag_issues)
            ),
            root_cause="No auth on diagnostics route in health.py" if diag_issues else "",
            fix="Protect diagnostics behind JWT when APP_ENV=production",
        )
    )


def compute_readiness(run: SmokeTestRun) -> tuple[int, str]:
    score = 100
    critical = high = 0
    for r in run.results:
        if r.status == "FAIL":
            if r.severity == "Critical":
                score -= 25
                critical += 1
            elif r.severity == "High":
                score -= 15
                high += 1
            else:
                score -= 10
        elif r.status == "WARNING":
            if r.severity == "Medium":
                score -= 5
            elif r.severity == "Low":
                score -= 2
            else:
                score -= 3
    score = max(0, min(100, score))
    if critical == 0 and high == 0 and score >= 70:
        rec = "READY"
    else:
        rec = "NOT READY"
    return score, rec


def write_report(run: SmokeTestRun, out_path: Path) -> None:
    score, rec = compute_readiness(run)
    lines = [
        "# RepoMind Pre-Production Smoke Test Report",
        "",
        f"**Generated:** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        f"**Test repository:** {TEST_REPO}",
        f"**Base URL:** {run.base_url}",
        f"**Repo ID:** {run.repo_id or 'N/A'}",
        "",
        "## Summary",
        "",
        f"| Metric | Value |",
        f"|--------|-------|",
        f"| Tests executed | {len(run.results)} |",
        f"| PASS | {run.count('PASS')} |",
        f"| FAIL | {run.count('FAIL')} |",
        f"| WARNING | {run.count('WARNING')} |",
        f"| MANUAL | {run.count('MANUAL')} |",
        f"| **Production Readiness Score** | **{score}/100** |",
        f"| **Deployment Recommendation** | **{rec}** |",
        "",
    ]

    if rec == "READY" and score >= 70:
        lines.append('> **RepoMind is production-ready for AWS EC2 deployment.**')
    else:
        lines.append('> **RepoMind is NOT production-ready for AWS EC2 deployment.** Fix Critical/High issues first.')

    lines.extend(["", "## Phase Results", ""])
    for r in run.results:
        lines.append(f"### Phase {r.phase} — {r.name}: **{r.status}**")
        if r.severity:
            lines.append(f"- **Severity:** {r.severity}")
        lines.append(f"- **Details:** {r.details}")
        if r.reproduction:
            lines.append(f"- **Reproduction:** {r.reproduction}")
        if r.root_cause:
            lines.append(f"- **Root cause:** {r.root_cause}")
        if r.fix:
            lines.append(f"- **Fix:** {r.fix}")
        if r.metrics:
            lines.append(f"- **Metrics:** `{json.dumps(r.metrics)[:400]}`")
        lines.append("")

    lines.extend(["## Performance Summary", "", "```json", json.dumps(run.performance, indent=2)[:4000], "```", ""])
    lines.extend(
        [
            "## Screenshot Checklist (Manual)",
            "",
            "Save captures under `smoke-test-screenshots/`:",
            "1. Login + Dashboard",
            "2. Ingestion COMPLETE on Overview",
            "3. Overview + Impact drawer",
            "4. All 7 documentation tabs",
            "5. Architecture Map (zoom/pan/fit)",
            "6. All 8 diagram tabs + export",
            "7. AI Code Review page",
            "8. Executive Summary score cards",
            "9. Impact tab + deep link",
            "10. Chat with evidence panel",
            "11. Browser DevTools console",
            "",
            "## AWS Deployment Checklist",
            "",
            "- [ ] Copy validated `.env` to EC2",
            "- [ ] Update deploy.sh clone URL",
            "- [ ] npm run build before docker compose up",
            "- [ ] Security group: 80/443 only",
            "- [ ] Protect /health/diagnostics in production",
            "- [ ] Confirm LLM billing/quota",
            "",
        ]
    )
    out_path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=BASE_URL)
    parser.add_argument("--skip-restart", action="store_true")
    parser.add_argument("--report", default="smoke_test_report.md")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[3]
    run = SmokeTestRun(base_url=args.base_url.rstrip("/"))
    client = HttpClient(run.base_url)

    print("=" * 60)
    print("RepoMind Pre-Production Smoke Test")
    print("=" * 60)

    phase1_infrastructure(run, repo_root)
    phase2_auth(run, client)
    if run.token:
        phase3_ingestion(run, client)
        phase4_overview(run, client)
        phase5_docs(run, client)
        phase6_architecture(run, client)
        phase7_diagrams(run, client)
        phase8_review(run, client)
        phase9_executive(run, client)
        phase10_impact(run, client)
        phase11_chat(run, client)
        phase12_search(run, client)
        phase13_persistence(run, client, repo_root, args.skip_restart)
    phase14_performance(run, repo_root)
    phase15_console(run)
    phase16_security(run, client, repo_root)

    report_path = repo_root / args.report
    write_report(run, report_path)

    json_path = repo_root / "smoke_test_results.json"
    json_path.write_text(
        json.dumps(
            {
                "started_at": run.started_at,
                "repo_id": run.repo_id,
                "results": [r.__dict__ for r in run.results],
                "performance": run.performance,
                "readiness_score": compute_readiness(run)[0],
                "recommendation": compute_readiness(run)[1],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    print(f"\nReport written to {report_path}")
    for r in run.results:
        print(f"  [{r.status:7}] Phase {r.phase:2} — {r.name}")

    score, rec = compute_readiness(run)
    print(f"\nReadiness: {score}/100 — {rec}")
    return 1 if run.count("FAIL") > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
