"""Where everything lives — the numbered folders follow the order of the job-search workflow.

    0_diagnosis_sept_2026/       one-off diagnosis of the first applications
    1_my_profile/                career facts + evidence documents (start here)
    2_job_postings_found/        every posting collected, one JSON file each
    3_tailored_cvs_and_letters/  CVs and cover letters generated per role
    4_application_tracker/       the database: postings, scores, applications, contacts
    5_networking/                company briefings and outreach drafts
    6_market_insights/           what the market asks for, and how it changes
    7_weekly_plan/               weekly plan and funnel metrics

All of these are private (gitignored except their README). Set SWISS_JOB_ENGINE_WORKSPACE to put
them somewhere else, e.g. a scratch folder for trying the examples.
"""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE = Path(os.environ.get("SWISS_JOB_ENGINE_WORKSPACE", REPO_ROOT))
AGENT_INSTRUCTIONS_DIR = REPO_ROOT / "system_agent_instructions"

DIAGNOSIS_DIR = WORKSPACE / "0_diagnosis_sept_2026"
DIAGNOSIS_INPUTS_DIR = DIAGNOSIS_DIR / "inputs"

PROFILE_DIR = WORKSPACE / "1_my_profile"
PROFILE_PATH = PROFILE_DIR / "profile.yaml"
EVIDENCE_DIR = PROFILE_DIR / "evidence"

JOB_POSTINGS_DIR = WORKSPACE / "2_job_postings_found"
TAILORED_DOCUMENTS_DIR = WORKSPACE / "3_tailored_cvs_and_letters"
DATABASE_PATH = WORKSPACE / "4_application_tracker" / "job_search.db"
NETWORKING_DIR = WORKSPACE / "5_networking"
MARKET_INSIGHTS_DIR = WORKSPACE / "6_market_insights"
WEEKLY_PLAN_DIR = WORKSPACE / "7_weekly_plan"
