from typing import Dict, Any, List

REQUIRED_DOC_TYPES = [
    "README", "PROJECT_OVERVIEW", "INSTALLATION", "USAGE",
    "API_DOCUMENTATION", "DEVELOPER_ONBOARDING", "API_REFERENCE",
]


class QAValidatorAgent:
    def validate(
        self,
        documents: List[Dict[str, Any]],
        reports: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        validations = []
        scores = []
        found_types = {doc.get("doc_type") for doc in documents}

        for doc in documents:
            content = doc.get("content", "")
            doc_type = doc.get("doc_type", "")
            doc_score = 100.0
            issues = []

            if len(content.split()) < 50:
                doc_score -= 30
                issues.append("Document is very short (< 50 words).")

            if doc_type == "README":
                if "## Quick Start" not in content and "## Installation" not in content and "## Setup" not in content:
                    doc_score -= 15
                    issues.append("Missing quick start or installation section.")
            elif doc_type == "INSTALLATION":
                if "Prerequisites" not in content and "prerequisite" not in content.lower():
                    doc_score -= 15
                    issues.append("Missing installation prerequisites.")
            elif doc_type == "API_REFERENCE":
                if "No explicit HTTP" not in content and "## Routes" not in content and "### `" not in content:
                    doc_score -= 15
                    issues.append("Missing route listing.")

            scores.append(doc_score)
            if issues:
                validations.append({
                    "doc_title": doc.get("title"),
                    "doc_type": doc_type,
                    "score": doc_score,
                    "warnings": issues,
                })

        missing = [t for t in REQUIRED_DOC_TYPES if t not in found_types]
        if missing:
            validations.append({
                "doc_title": "Missing documents",
                "doc_type": "ALL",
                "score": max(0, 100 - len(missing) * 10),
                "warnings": [f"Missing doc type: {t}" for t in missing],
            })

        avg_score = sum(scores) / len(scores) if scores else 100.0
        if missing:
            avg_score = max(0, avg_score - len(missing) * 5)

        return {
            "validation_passed": avg_score >= 70.0 and not missing,
            "overall_documentation_score": round(avg_score, 2),
            "reports_validated": [r.get("report_type") for r in reports],
            "validations": validations,
            "missing_doc_types": missing,
        }
