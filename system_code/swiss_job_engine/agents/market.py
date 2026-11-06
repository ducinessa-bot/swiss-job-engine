"""Market analyst: what the stored postings ask for, by role family, and how that changes.

Counting is plain code so that every number can be checked and runs cost nothing; only the optional
external scan uses the API. One mention is noise: a change is called a signal only if the skill
appears in several postings and its share rose clearly since the previous run.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import yaml

from swiss_job_engine.agents.llm import LLM, prompt, settings
from swiss_job_engine.job_postings.ingest import PostingStore
from swiss_job_engine.paths import AGENT_INSTRUCTIONS_DIR, MARKET_INSIGHTS_DIR

TARGET_FAMILIES = ("data_analyst", "bi_engineer", "business_analyst", "supply_chain")
SIGNAL_MIN_COUNT = 3
SIGNAL_MIN_RISE = 0.10  # share of postings, e.g. 20% -> 30%
SIGNAL_MIN_SAMPLE = 5  # postings in the family, in both runs
USABLE_LEVEL = 3  # profile scale: 3 = can do it unaided
_GERMAN_ABOVE_B2 = {"native", "C2", "C1", "fluent"}


@dataclass
class Vocabulary:
    patterns: dict[str, re.Pattern]
    profile_names: dict[str, str | None]


def load_vocabulary() -> Vocabulary:
    entries = yaml.safe_load((AGENT_INSTRUCTIONS_DIR / "skill_vocabulary.yaml").read_text(encoding="utf-8"))["skills"]
    flags = {e["skill"]: (0 if e["skill"] == "R" else re.I) for e in entries}  # a lowercase 'r' isn't the language
    return Vocabulary({e["skill"]: re.compile(e["pattern"], flags[e["skill"]]) for e in entries},
                      {e["skill"]: e.get("profile") for e in entries})


def load_postings(conn: sqlite3.Connection, store: PostingStore) -> list[dict]:
    """Every distinct posting: near-duplicates count once."""
    postings = []
    for row in conn.execute("SELECT * FROM jobs WHERE duplicate_of IS NULL").fetchall():
        path = store.dir / f"{row['jd_id']}.json"
        if path.exists():
            text = json.loads(path.read_text(encoding="utf-8"))["text"]
            postings.append({**dict(row), "text": text})
    return postings


def german_demand(posting: dict) -> str:
    """Prefer the LLM extraction when the Scorer has seen the posting; else the regex reading."""
    if posting.get("requirements"):
        req = json.loads(posting["requirements"])
        if not req.get("german_required"):
            return "plus" if req.get("german_level") not in (None, "", "none") else "not_required"
        return req.get("german_level") or "required_level_unstated"
    return json.loads(posting.get("language_requirements") or "{}").get("de", "not_mentioned")


def _industry(posting: dict) -> str:
    return (json.loads(posting["requirements"]).get("domain") or "unknown") if posting.get("requirements") else "not_scored_yet"


def build_snapshot(postings: list[dict], vocabulary: Vocabulary, today: str) -> dict:
    families: dict[str, dict] = {}
    for p in postings:
        family = families.setdefault(p["role_family"], {"n": 0, "skills": Counter(), "german": Counter(), "seniority": Counter(), "industry": Counter()})
        family["n"] += 1
        family["skills"].update(s for s, rx in vocabulary.patterns.items() if rx.search(p["text"]))
        family["german"][german_demand(p)] += 1
        family["seniority"][p["seniority"]] += 1
        family["industry"][_industry(p)] += 1
    return {"date": today, "postings": len(postings),
            "families": {k: {"n": v["n"], **{f: dict(v[f].most_common()) for f in ("skills", "german", "seniority", "industry")}}
                         for k, v in sorted(families.items(), key=lambda kv: -kv[1]["n"])}}


def signals(current: dict, previous: dict | None) -> list[dict]:
    if not previous:
        return []
    out = []
    for family, cur in current["families"].items():
        old = previous["families"].get(family)
        if not old or min(cur["n"], old["n"]) < SIGNAL_MIN_SAMPLE:
            continue
        for skill, count in cur["skills"].items():
            before = old["skills"].get(skill, 0)
            rise = count / cur["n"] - before / old["n"]
            if count >= SIGNAL_MIN_COUNT and rise >= SIGNAL_MIN_RISE:
                out.append({"family": family, "skill": skill, "before": f"{before}/{old['n']}", "now": f"{count}/{cur['n']}", "rise": round(rise, 2)})
    return sorted(out, key=lambda s: -s["rise"])


def _profile_levels(profile: dict) -> dict[str, int]:
    skills = profile.get("skills", {})
    return {s["name"]: s["level"] for group in ("tools", "methods", "people") for s in skills.get(group, [])}


def gap_list(snapshot: dict, vocabulary: Vocabulary, profile: dict, recent_signals: list[dict]) -> dict:
    """Skills ranked by how often target-role postings ask for them x how far below 'usable' she is."""
    target = [snapshot["families"][f] for f in TARGET_FAMILIES if f in snapshot["families"]]
    total = sum(f["n"] for f in target)
    levels = _profile_levels(profile)
    rising = {s["skill"] for s in recent_signals if s["family"] in TARGET_FAMILIES}
    counts: Counter = Counter()
    for family in target:
        counts.update(family["skills"])
    gaps = []
    for skill, count in counts.items():
        name = vocabulary.profile_names.get(skill)
        level = levels.get(name, 0) if name else 0
        shortfall = max(0, USABLE_LEVEL - level)
        if shortfall:
            gaps.append({"skill": skill, "asked_in": f"{count}/{total}", "your_level": level, "rising": skill in rising,
                         "priority": round(count / total * shortfall, 3)})
    gaps.sort(key=lambda g: (-g["priority"], g["skill"]))
    german = Counter()
    for family in target:
        german.update(family["german"])
    return {"generated": snapshot["date"], "target_families": list(TARGET_FAMILIES), "target_postings": total,
            "thin_evidence": total < 30, "gaps": [{"rank": i + 1, **g} for i, g in enumerate(gaps)],
            "german_above_b2": f"{sum(v for k, v in german.items() if k in _GERMAN_ABOVE_B2)}/{total}"}


def _table(counter: dict, n: int, limit: int = 12) -> list[str]:
    return [f"- {k}: {v}/{n} ({v / n:.0%})" for k, v in list(counter.items())[:limit]]


def write_report(snapshot: dict, sigs: list[dict], gaps: dict, previous: dict | None, external: str | None) -> str:
    lines = [f"# Market analysis, {snapshot['date']}", "", f"{snapshot['postings']} distinct postings. Compared with: {previous['date'] if previous else 'nothing yet (first run is the baseline)'}."]
    if gaps["thin_evidence"]:
        lines += ["", f"**Thin evidence:** only {gaps['target_postings']} postings in your target families. Treat the rankings as a first impression."]
    lines += ["", "## Gap list (what to close first)", "Share of target-role postings asking for it x distance from unaided use.", ""]
    lines += [f"{g['rank']}. **{g['skill']}**: asked in {g['asked_in']}, your level {g['your_level']}/4{' (rising)' if g['rising'] else ''}" for g in gaps["gaps"][:12]]
    lines += [f"\nGerman above B2 required in {gaps['german_above_b2']} target postings.", "", "## Signals since last run"]
    lines += [f"- {s['skill']} in {s['family']}: {s['before']} -> {s['now']}" for s in sigs] or ["None that pass the bar (at least 3 postings, share up 10 points, at least 5 postings in both runs)."]
    for family, data in snapshot["families"].items():
        lines += ["", f"## {family} ({data['n']} postings)", "**Skills**", *_table(data["skills"], data["n"]),
                  "**German**", *_table(data["german"], data["n"]), "**Seniority**", *_table(data["seniority"], data["n"]),
                  "**Industry**", *_table(data["industry"], data["n"], 6)]
    if external:
        lines += ["", "## External scan", external]
    return "\n".join(lines) + "\n"


def _snapshots(folder: Path) -> list[Path]:
    return sorted((folder / "snapshots").glob("*.json"))


def due(today: date, folder: Path = MARKET_INSIGHTS_DIR) -> bool:
    snaps = _snapshots(folder)
    return not snaps or date.fromisoformat(snaps[-1].stem) + timedelta(days=settings()["market_interval_days"]) <= today


def run_market(conn: sqlite3.Connection, store: PostingStore, profile: dict, llm: LLM | None, today: date | None = None) -> Path:
    today = today or date.today()
    vocabulary = load_vocabulary()
    snapshot = build_snapshot(load_postings(conn, store), vocabulary, today.isoformat())
    earlier = [p for p in _snapshots(MARKET_INSIGHTS_DIR) if p.stem != today.isoformat()]
    previous = json.loads(earlier[-1].read_text(encoding="utf-8")) if earlier else None
    sigs = signals(snapshot, previous)
    gaps = gap_list(snapshot, vocabulary, profile, sigs)
    external = None
    if llm:
        summary = {"date": today.isoformat(), "top_gaps": gaps["gaps"][:8], "german_above_b2": gaps["german_above_b2"]}
        external = llm.text("judgement", prompt("market_scan"), json.dumps(summary, ensure_ascii=False), web_search=5, max_tokens=4000)
    folder = MARKET_INSIGHTS_DIR
    (folder / "snapshots").mkdir(parents=True, exist_ok=True)
    (folder / "snapshots" / f"{today}.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8")
    (folder / "gap_list.yaml").write_text(yaml.safe_dump(gaps, allow_unicode=True, sort_keys=False), encoding="utf-8")
    report = folder / f"{today}_market.md"
    report.write_text(write_report(snapshot, sigs, gaps, previous, external), encoding="utf-8")
    return report
