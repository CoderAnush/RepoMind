"""Quick connectivity check for .env secrets (no secrets printed)."""
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path


def load_root_env() -> None:
    root_env = Path(__file__).resolve().parents[3] / ".env"
    if not root_env.exists():
        return
    for line in root_env.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ[key.strip()] = value.strip()


def check_openai() -> tuple[str, str, str]:
    key = os.getenv("OPENAI_API_KEY", "")
    if not key or key.startswith("YOUR_"):
        return ("OpenAI", "FAIL", "Missing or placeholder OPENAI_API_KEY")
    try:
        req = urllib.request.Request(
            "https://api.openai.com/v1/models",
            headers={"Authorization": f"Bearer {key}"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read())
            count = len(data.get("data", []))
            return ("OpenAI", "PASS", f"Authenticated ({count} models visible)")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:200]
        return ("OpenAI", "FAIL", f"HTTP {exc.code}: {body}")
    except Exception as exc:
        return ("OpenAI", "FAIL", str(exc)[:200])


def check_qdrant() -> tuple[str, str, str]:
    url = (os.getenv("QDRANT_URL") or "").rstrip("/")
    api_key = os.getenv("QDRANT_API_KEY", "")
    if not url or url.startswith("YOUR"):
        return ("Qdrant", "FAIL", "Missing or placeholder QDRANT_URL")
    try:
        headers = {"api-key": api_key} if api_key else {}
        req = urllib.request.Request(f"{url}/collections", headers=headers)
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read())
            cols = [
                c.get("name")
                for c in data.get("result", {}).get("collections", [])
            ]
            preview = ", ".join(cols[:5])
            if len(cols) > 5:
                preview += "..."
            return ("Qdrant", "PASS", f"Connected ({len(cols)} collections: {preview})")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:200]
        return ("Qdrant", "FAIL", f"HTTP {exc.code}: {body}")
    except Exception as exc:
        return ("Qdrant", "FAIL", str(exc)[:200])


def check_database() -> tuple[str, str, str]:
    db_url = os.getenv("DATABASE_URL", "")
    if not db_url or "YOUR" in db_url.upper():
        return ("Database", "FAIL", "Missing or placeholder DATABASE_URL")
    try:
        import psycopg2

        conn = psycopg2.connect(db_url, connect_timeout=15)
        cur = conn.cursor()
        cur.execute("SELECT 1")
        cur.fetchone()
        cur.execute("SELECT current_database(), current_user")
        db_name, db_user = cur.fetchone()
        cur.close()
        conn.close()
        return (
            "Database (Supabase)",
            "PASS",
            f"Connected as {db_user} to {db_name}",
        )
    except ImportError:
        return ("Database", "SKIP", "psycopg2 not installed locally")
    except Exception as exc:
        return ("Database (Supabase)", "FAIL", str(exc)[:200])


def check_config_names() -> list[tuple[str, str, str]]:
    results: list[tuple[str, str, str]] = []
    secret = os.getenv("SECRET_KEY")
    jwt = os.getenv("JWT_SECRET_KEY")
    if secret:
        results.append(("SECRET_KEY", "PASS", "Set explicitly"))
    elif jwt:
        results.append(
            (
                "SECRET_KEY",
                "WARN",
                "Not set — rename JWT_SECRET_KEY to SECRET_KEY for auth tokens",
            )
        )
    else:
        results.append(
            ("SECRET_KEY", "WARN", "Not set — backend uses hardcoded default")
        )

    gh_id = os.getenv("GITHUB_CLIENT_ID", "")
    if gh_id.startswith("YOUR_") or not gh_id:
        results.append(
            ("GitHub OAuth", "WARN", "Placeholder — GitHub login will not work")
        )
    else:
        results.append(("GitHub OAuth", "PASS", "Client ID configured"))
    return results


def check_gemini() -> tuple[str, str, str]:
    key = os.getenv("GEMINI_API_KEY", "")
    model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
    if not key or key.startswith("YOUR_"):
        return ("Gemini", "WARN", "Not configured")
    try:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            f"?key={key}"
        )
        body = json.dumps({"contents": [{"parts": [{"text": "Reply with OK"}]}]})
        req = urllib.request.Request(
            url,
            data=body.encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read())
            text = data["candidates"][0]["content"]["parts"][0]["text"][:40]
            return ("Gemini", "PASS", f"Chat OK ({text.strip()})")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:200]
        if exc.code == 429:
            return ("Gemini", "WARN", "Key valid but quota exceeded (usable as OpenAI fallback)")
        return ("Gemini", "FAIL", f"HTTP {exc.code}: {body}")
    except Exception as exc:
        return ("Gemini", "FAIL", str(exc)[:200])


def check_gemini_embeddings() -> tuple[str, str, str]:
    key = os.getenv("GEMINI_API_KEY", "")
    model = os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
    dim = os.getenv("EMBEDDING_DIMENSION", "1536")
    if not key or key.startswith("YOUR_"):
        return ("Gemini Embeddings", "WARN", "Not configured")
    try:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:embedContent"
            f"?key={key}"
        )
        body = json.dumps(
            {
                "model": f"models/{model}",
                "content": {"parts": [{"text": "repomind test"}]},
                "outputDimensionality": int(dim),
            }
        )
        req = urllib.request.Request(
            url,
            data=body.encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read())
            got = len(data["embedding"]["values"])
            return ("Gemini Embeddings", "PASS", f"dim={got}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:200]
        return ("Gemini Embeddings", "FAIL", f"HTTP {exc.code}: {body}")
    except Exception as exc:
        return ("Gemini Embeddings", "FAIL", str(exc)[:200])


def main() -> int:
    load_root_env()
    results = [check_openai(), check_gemini(), check_gemini_embeddings(), check_qdrant(), check_database()]
    results.extend(check_config_names())

    print("=" * 70)
    for name, status, detail in results:
        print(f"{status:6} | {name:22} | {detail}")
    print("=" * 70)

    failed = sum(1 for _, status, _ in results if status == "FAIL")
    passed = sum(1 for _, status, _ in results if status == "PASS")
    warned = sum(1 for _, status, _ in results if status == "WARN")
    print(f"Summary: {passed} passed, {warned} warnings, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
