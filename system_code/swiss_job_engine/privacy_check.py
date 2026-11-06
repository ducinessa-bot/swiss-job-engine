"""Pre-commit privacy guard.

Builds a list of sensitive strings from the *private* data (profile, network, ledger) and scans
every file git would commit for them. The sensitive strings themselves never enter the repo —
they are read from gitignored files at check time.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import yaml

from swiss_job_engine.paths import DIAGNOSIS_INPUTS_DIR, PROFILE_PATH, REPO_ROOT

# Generic patterns that should never be committed regardless of the private files.
_GENERIC = [
    re.compile(r"\+41\s?7\d\s?\d{3}\s?\d{2}\s?\d{2}"),             # Swiss mobile numbers
    re.compile(r"\+55\s?\(?\d{2}\)?\s?\d{4,5}-?\d{4}"),           # Brazilian numbers
    re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b"),                  # CPF
]
_ALLOWED_PLACEHOLDERS = {"+41 79 000 00 00"}


def _private_terms() -> set[str]:
    terms: set[str] = set()

    def walk(node, keys=("name", "value", "email", "phone", "linkedin", "github", "portfolio", "address")):
        if isinstance(node, dict):
            for k, v in node.items():
                if isinstance(v, str) and k in keys and len(v) >= 6:
                    terms.add(v)
                walk(v, keys)
        elif isinstance(node, list):
            for x in node:
                walk(x, keys)

    for path in (PROFILE_PATH, DIAGNOSIS_INPUTS_DIR / "contacts.yaml"):
        if path.exists():
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            ident = data.get("identity", {})
            walk(ident)
            walk(data.get("references", []))
            walk(data.get("contacts", []))
            for name in ident.get("legal_names_seen", []):
                terms.add(name["value"])
    # File names often join names with underscores or hyphens ('First_Last_CV.pdf').
    terms |= {t.replace(" ", sep) for t in list(terms) if " " in t for sep in ("_", "-")}
    # Short or generic values would cause false positives.
    return {t for t in terms if len(t) >= 6 and not t.lower().startswith(("pending", "inbox/"))}


def tracked_files(root: Path = REPO_ROOT) -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=root, capture_output=True, text=True, check=True,
    ).stdout
    return [root / line for line in out.splitlines() if line]


def scan(files: list[Path]) -> list[str]:
    terms = _private_terms()
    hits: list[str] = []
    for f in files:
        try:
            text = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        low = text.lower()
        for t in terms:
            if t.lower() in low:
                hits.append(f"{f.relative_to(REPO_ROOT)}: private term ({len(t)} chars, starts '{t[:3]}…')")
        for rx in _GENERIC:
            for m in rx.finditer(text):
                if m.group(0) not in _ALLOWED_PLACEHOLDERS:
                    hits.append(f"{f.relative_to(REPO_ROOT)}: pattern {rx.pattern[:24]}…")
    return hits
