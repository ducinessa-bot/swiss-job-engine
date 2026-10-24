"""Deterministic title -> role family / seniority rules.

Families follow the market split the Market Analyst reports on (these are different markets in
Zurich and must not be pooled), plus the adjacent families this candidate also targets.
Rules are ordered; first match wins. Cheap, explainable, and testable — an LLM is only worth it
if these rules start misclassifying (the Market Analyst reports the 'other' share).
"""

from __future__ import annotations

import re

ROLE_FAMILIES = (
    "ml_engineer",
    "data_engineer",
    "data_scientist",
    "bi_engineer",
    "data_analyst",
    "business_analyst",
    "ops_coordinator",
    "supply_chain",
    "consulting",
    "other",
)

_RULES: list[tuple[str, str]] = [
    ("ml_engineer", r"\bml ?ops\b|machine learning engineer|\bml engineer|\bai engineer|artificial intelligence engineer|llm (?:application )?engineer|ai developer"),
    ("data_engineer", r"\bdata engineer|data platform engineer|data architect|etl developer"),
    ("data_scientist", r"data scien|applied scientist|research scientist|\bstatistician"),
    ("bi_engineer", r"analytics engineer|\bbi (?:engineer|developer)|business intelligence (?:engineer|developer)|power bi developer|\bbi consultant"),
    ("data_analyst", r"data analy|\bbi analyst|business intelligence analyst|reporting analyst|insights?\b|analytics|datenanalyst|data specialist"),
    ("business_analyst", r"business analyst|performance analyst|process analyst|business process|businessanalyst|prozess"),
    ("ops_coordinator", r"coordinator|koordinator|sachbearbeiter|disponent"),
    ("supply_chain", r"supply chain|supply planner|demand planner|demand planning|\bplanner\b|planning analyst|procurement|einkauf|master data|logistics"),
    ("consulting", r"consultant|berater|advisor|strategy"),
]

_SENIORITY: list[tuple[str, str]] = [
    ("lead", r"\b(?:lead|principal|head|director|chief|staff|expert|manager|leiter|leiterin)\b"),
    ("senior", r"\b(?:senior|sr\.?)\b|\(senior\)"),
    ("junior", r"\b(?:junior|jr\.?|graduate|trainee|intern|internship|associate|praktikant|working student)\b"),
]


def role_family(title: str) -> str:
    t = title.lower()
    for family, rx in _RULES:
        if re.search(rx, t):
            return family
    return "other"


def seniority(title: str) -> str:
    t = title.lower()
    for level, rx in _SENIORITY:
        if re.search(rx, t):
            return level
    return "mid"


_AGENCY_MARKERS = re.compile(
    r"\bour client\b|\bfor our client\b|\bunser(?:e|em)? kund(?:e|in|en)\b|employment business|"
    r"recruitment agency|personalberatung|\bwe are (?:currently )?recruiting for\b",
    re.IGNORECASE,
)


def looks_like_agency_posting(text: str) -> bool:
    return bool(_AGENCY_MARKERS.search(text))
