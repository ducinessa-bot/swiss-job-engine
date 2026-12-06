"""Agents without network or API: parsing, rules, cost logging, market counts, funnel. All data is synthetic."""

from __future__ import annotations

import json
from datetime import date
from types import SimpleNamespace

import pytest

from swiss_job_engine.agents import llm as llm_module
from swiss_job_engine.agents import market, planning, scout
from swiss_job_engine.agents.llm import LLM, LLMError, cost_usd, profile_for_llm
from swiss_job_engine.agents.scorer import apply_caps, pre_screen
from swiss_job_engine.agents.tailor import letter_problems, to_content
from swiss_job_engine.database import queries as db

ALERT_PLAIN = """1 new job for Data Analyst

 ----------------------------------------
Data Analyst Finance
https://www.jobs.ch/en/vacancies/detail/aaaa-1111/?hash=x&uid=PERSONAL-ID&utm_source=mail
Example Services AG, Bern

>>Unsubscribe<<
>>https://www.jobs.ch/en/account/job-alert/aaaa/?uid=PERSONAL-ID<<
"""
ALERT_INLINE = """Based on the jobs you viewed, we recommend:

Teamlead Business Intelligence (80-100%) - https://www.jobs.ch/en/vacancies/detail/bbbb-2222/?uid=PERSONAL-ID&amp;x=1
Beispiel &amp; Partner AG, Hergiswil
Show all job recommendations - https://www.jobs.ch/en/job-recommendations/?source=x
"""


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    db.init_db(c)
    return c


def test_alert_title_above_link():
    [item] = scout.parse_alert_text(ALERT_PLAIN, "jobs.ch")
    assert (item.title, item.company, item.location) == ("Data Analyst Finance", "Example Services AG", "Bern")


def test_alert_title_on_same_line_and_entities():
    [item] = scout.parse_alert_text(ALERT_INLINE, "jobs.ch")
    assert item.title == "Teamlead Business Intelligence (80-100%)"
    assert item.company == "Beispiel & Partner AG"


def test_xing_alert_is_read_without_the_model():
    text = """Neue Jobs für Sie

Data Analyst (m/w/d)
https://www.xing.com/jobs/zuerich-data-analyst-123456?sc_o=mail&uid=PERSONAL-ID
Beispiel Handel AG, Zürich
"""
    [item] = scout.parse_alert_text(text, "xing")
    assert (item.title, item.company, item.location) == ("Data Analyst (m/w/d)", "Beispiel Handel AG", "Zürich")
    assert "PERSONAL-ID" not in item.url


def test_tailor_uses_the_master_cv_in_the_job_language(tmp_path):
    from swiss_job_engine.agents.tailor import master_content_path
    (tmp_path / "master_cv_en").mkdir()
    (tmp_path / "master_cv_en" / "cv_content.yaml").write_text("language: en", encoding="utf-8")
    assert master_content_path("de", tmp_path).parent.name == "master_cv_en"  # no German master yet
    (tmp_path / "master_cv_de").mkdir()
    (tmp_path / "master_cv_de" / "cv_content.yaml").write_text("language: de", encoding="utf-8")
    assert master_content_path("de", tmp_path).parent.name == "master_cv_de"
    assert master_content_path("en", tmp_path).parent.name == "master_cv_en"


def test_personal_id_is_not_stored():
    for text in (ALERT_PLAIN, ALERT_INLINE):
        assert "PERSONAL-ID" not in scout.parse_alert_text(text)[0].url


def test_same_job_from_two_alerts_counts_once(conn):
    second = ALERT_PLAIN.replace("uid=PERSONAL-ID", "profile=other")
    assert scout.store_listings(conn, scout.parse_alert_text(ALERT_PLAIN)) == 1
    assert scout.store_listings(conn, scout.parse_alert_text(second)) == 0


def test_tracker_links_are_told_apart_by_title():
    a = scout.Listing("Data Analyst", "A AG", "Zürich", "https://click.my.jobs.ch/?qs=one", "x")
    b = scout.Listing("BI Analyst", "B AG", "Zürich", "https://click.my.jobs.ch/?qs=two", "x")
    assert scout.listing_key(a) != scout.listing_key(b)
    assert scout.canonical_url(a.url) == a.url


def test_agency_listing_is_tagged(conn):
    config = {"agencies": [{"name": "Example Services AG"}]}
    scout.store_listings(conn, scout.parse_alert_text(ALERT_PLAIN), config)
    assert conn.execute("SELECT is_agency FROM listings").fetchone()[0] == 1


@pytest.mark.parametrize("title,expected", [
    ("Data Analyst", "open"),
    ("Senior BI Analyst", "open"),
    ("Data Engineer", "skip"),
    ("Data Analyst / Data Scientist", "open"),  # real alert, once wrongly skipped
    ("Head of Data", "skip"),
    ("Junior Data Analyst", "skip"),
    ("Sachbearbeiter:in Administration Technik", "skip"),
    ("Applikationsverantwortliche/r Abacus, Power BI", "maybe"),
])
def test_triage(title, expected):
    assert scout.triage(title)[0] == expected


def test_feed_filter_keeps_data_roles_only():
    assert scout.is_data_market("Data Scientist")
    assert not scout.is_data_market("Retail Store Associate")
    # real feed entries, once wrongly let through
    assert not scout.is_data_market("Senior Lead - Footwear Design, Performance Running")
    assert not scout.is_data_market("Store Advisor (Part time)")
    assert scout.is_data_market("Data & Insights Consultant")


def _requirements(**over):
    return {"german_required": False, "german_level": "none", "german_quote": "", **over}


def test_rules_skip_fluent_german_with_quote():
    quote = "Fliessende Deutschkenntnisse sind Voraussetzung."
    why, knockouts = pre_screen("Data Analyst", "data_analyst", _requirements(german_required=True, german_level="fluent", german_quote=quote))
    assert "German" in why and knockouts == [quote]


def test_rules_let_b2_and_plus_through():
    assert pre_screen("Data Analyst", "data_analyst", _requirements(german_required=True, german_level="B2")) is None
    assert pre_screen("Data Analyst", "data_analyst", _requirements(german_level="plus")) is None


def test_rules_skip_excluded_family():
    assert pre_screen("Data Engineer", "data_engineer", _requirements())
    assert pre_screen("Data Analyst / Data Scientist", "data_scientist", _requirements()) is None


THRESHOLDS = {"apply": 65, "stretch": 45}


@pytest.mark.parametrize("given,family,expected", [
    ({"verdict": "apply", "score": 80, "knockouts": []}, "data_analyst", "apply"),
    ({"verdict": "apply", "score": 60, "knockouts": []}, "data_analyst", "stretch"),
    ({"verdict": "stretch", "score": 30, "knockouts": []}, "data_analyst", "skip"),
    ({"verdict": "apply", "score": 90, "knockouts": ["quote"]}, "data_analyst", "skip"),
    ({"verdict": "apply", "score": 90, "knockouts": []}, "consulting", "stretch"),
])
def test_verdict_rules_override_the_model(given, family, expected):
    assert apply_caps(given, family, THRESHOLDS)["verdict"] == expected


class FakeClient:
    """Stands in for the Anthropic client; records requests and returns canned text."""

    def __init__(self, text="{}", stop_reason="end_turn"):
        self.calls, self.text, self.stop_reason = [], text, stop_reason
        self.messages = SimpleNamespace(create=self._create)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        usage = SimpleNamespace(input_tokens=1000, output_tokens=100, cache_read_input_tokens=0, cache_creation_input_tokens=0)
        return SimpleNamespace(stop_reason=self.stop_reason, usage=usage, content=[SimpleNamespace(type="text", text=self.text)])


@pytest.fixture
def llm_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(llm_module, "DATABASE_PATH", tmp_path / "job_search.db")


def test_text_drops_the_model_thinking_aloud_before_a_search():
    text = lambda t: SimpleNamespace(type="text", text=t)
    response = SimpleNamespace(content=[text("I'll search."), SimpleNamespace(type="server_tool_use"),
                                        SimpleNamespace(type="web_search_tool_result"), text("The "), text("answer.")])
    assert LLM._text(response) == "The answer."


def test_second_identical_call_is_free_and_logged_once(conn, llm_cache):
    client = FakeClient('{"a": 1}')
    llm = LLM(conn, "scorer", client)
    schema = llm_module.obj(a=llm_module.INT)
    assert llm.json("extraction", "system", "user", schema) == {"a": 1}
    assert llm.json("extraction", "system", "user", schema) == {"a": 1}
    assert len(client.calls) == 1
    row = conn.execute("SELECT agent, input_tokens FROM runs").fetchall()
    assert len(row) == 1 and row[0]["agent"] == "scorer" and row[0]["input_tokens"] == 1000
    assert llm.spent_usd == pytest.approx(cost_usd("claude-haiku-5-5", 1000, 100, 0, 0))


def test_extraction_uses_small_model_and_judgement_the_large_one(conn, llm_cache):
    client = FakeClient('{"a": 1}')
    llm = LLM(conn, "x", client)
    schema = llm_module.obj(a=llm_module.INT)
    llm.json("extraction", "s", "u1", schema)
    llm.json("judgement", "s", "u2", schema)
    assert [c["model"] for c in client.calls] == [llm.cfg["models"]["extraction"], llm.cfg["models"]["judgement"]]
    assert client.calls[0]["model"] != client.calls[1]["model"]


def test_refusal_and_cutoff_raise(conn, llm_cache):
    for reason in ("refusal", "max_tokens"):
        with pytest.raises(LLMError):
            LLM(conn, "x", FakeClient(stop_reason=reason)).text("judgement", "s", reason)


def test_contact_details_and_salary_floor_never_reach_the_api():
    profile = {"identity": {"display_name": {"value": "Test"}, "phone": {"value": "+41 00"}, "email": {"value": "a@b.c"},
                            "address": {"value": "Teststrasse 1"}, "date_of_birth": {"value": "2000-01-01"}},
               "targets": {"salary_chf": {"minimum_gross_year": 12345}}, "references": [{"name": "Secret Ref"}]}
    sent = profile_for_llm(profile)
    for private in ("+41 00", "a@b.c", "Teststrasse", "2000-01-01", "12345", "Secret Ref"):
        assert private not in sent


def test_tailor_output_keeps_photo_and_derivations_from_master():
    draft = {"experience": [{"role": "r", "title_descriptor": False, "show_team": True, "scope_text": "", "scope_sources": [], "bullets": []}],
             "education_notes": [], "headline": "h", "permit_statement": "p", "summary": {}, "skills": [], "languages": {}, "footer": "f"}
    content = to_content(draft, "de", {"photo": {"file": "x.jpg"}, "derived": {"10": "span"}})
    assert content["photo"] == {"file": "x.jpg"} and content["derived"] == {"10": "span"} and "scope" not in content["experience"][0]


def test_letter_numbers_must_exist_in_the_profile():
    profile = {"experience": [{"id": "a", "achievements": [{"id": "x", "text": "Saved 40 hours"}]}], "education": [], "skills": {}, "languages": []}
    letter = {"paragraphs": ["I saved 40 hours and 77 more."]}
    problems = letter_problems(letter, "en", profile)
    assert len(problems) == 1 and "77" in problems[0]


VOCAB = market.Vocabulary({"SQL": market.re.compile(r"\bsql\b", market.re.I), "dbt": market.re.compile(r"\bdbt\b", market.re.I)},
                          {"SQL": "SQL", "dbt": None})


def _posting(text, family="data_analyst"):
    return {"text": text, "role_family": family, "seniority": "mid", "requirements": None,
            "language_requirements": json.dumps({"de": "C1"})}


def test_snapshot_counts_by_family_and_not_pooled():
    snap = market.build_snapshot([_posting("SQL and dbt"), _posting("SQL"), _posting("dbt", "data_engineer")], VOCAB, "2026-11-05")
    assert snap["families"]["data_analyst"]["skills"] == {"SQL": 2, "dbt": 1}
    assert snap["families"]["data_engineer"]["skills"] == {"dbt": 1}
    assert snap["families"]["data_analyst"]["german"] == {"C1": 2}


def _snap(count, n):
    return {"date": "d", "families": {"data_analyst": {"n": n, "skills": {"dbt": count}}}}


def test_rise_from_8_to_15_of_40_is_a_signal():
    [signal] = market.signals(_snap(15, 40), _snap(8, 40))
    assert (signal["before"], signal["now"]) == ("8/40", "15/40")


@pytest.mark.parametrize("now,before", [
    (_snap(9, 40), _snap(8, 40)),  # one more mention is noise
    (_snap(2, 40), _snap(0, 40)),  # too few postings
    (_snap(3, 4), _snap(0, 4)),  # family sample too small
])
def test_noise_is_not_a_signal(now, before):
    assert market.signals(now, before) == []


def test_first_run_has_no_signals():
    assert market.signals(_snap(15, 40), None) == []


def test_gap_list_ranks_missing_skills_and_ignores_excluded_families():
    snap = market.build_snapshot([_posting("SQL dbt"), _posting("dbt"), _posting("SQL dbt", "data_engineer")], VOCAB, "2026-11-05")
    profile = {"skills": {"tools": [{"name": "SQL", "level": 3}]}}
    gaps = market.gap_list(snap, VOCAB, profile, [])
    assert [g["skill"] for g in gaps["gaps"]] == ["dbt"]  # SQL at level 3 isn't a gap
    assert gaps["gaps"][0]["asked_in"] == "2/2"  # the data engineer posting isn't counted
    assert gaps["thin_evidence"] is True


def _application(conn, key, channel, status, company_name="Acme AG", kind="direct"):
    company = db.get_or_create_company(conn, company_name, kind=kind)
    db.upsert_application(conn, key, company_id=company, title="Analyst", channel=channel, applied_at="2026-11-01", status=status)


def test_funnel_by_channel_and_september_kept_apart(conn):
    _application(conn, "2026-09:old", "easy_apply", "rejected")
    _application(conn, "2026-09:recruiter", "easy_apply", "silent", "Recruiter AG", "agency")
    _application(conn, "2026-09:test", "company_ats", "assessment", "Test AG")
    _application(conn, "job:1", "company_ats", "silent")
    _application(conn, "job:2", "agency_direct", "screen")
    _application(conn, "job:3", "referral", "interview")
    f = planning.funnel(conn)
    assert f["september_batch"]["applied"] == 3
    assert f["september_batch"]["screening_or_better"] == 0  # an online assessment isn't a call
    assert f["september_by_channel"]["agency"]["applied"] == 1  # Easy Apply to a recruiter is the agency channel
    assert f["since_engine"]["applied"] == 3
    assert f["since_engine"]["screening_or_better"] == 2
    assert f["since_engine_by_channel"]["agency"]["screening_or_better"] == 1
    assert f["since_engine_by_channel"]["direct"]["replied"] == 0
    assert f["since_engine_by_channel"]["referral"]["interview_or_better"] == 1


def test_outreach_log_and_follow_up(conn):
    planning.log_outreach(conn, name="A Person", company="Acme AG", kind="linkedin_note", summary="asked for advice", occurred="2026-11-01")
    assert [r["name"] for r in planning.follow_ups_due(conn, "2026-11-08")] == ["A Person"]
    assert planning.follow_ups_due(conn, "2026-11-07") == []


def test_reply_cancels_the_follow_up(conn):
    planning.log_outreach(conn, name="A Person", company="Acme AG", kind="linkedin_note", summary="note", occurred="2026-11-01")
    planning.log_outreach(conn, name="A Person", company="Acme AG", kind="linkedin_message", summary="replied", direction="in", occurred="2026-11-03")
    assert planning.follow_ups_due(conn, "2026-11-20") == []


def test_connector_has_no_way_to_send():
    source = (planning.__file__, scout.__file__)
    for path in source:
        text = open(path, encoding="utf-8").read()
        assert "gmail.send" not in text and "gmail.modify" not in text
    assert "linkedin.com" in planning.BLOCKED_DOMAINS
    assert "gmail.readonly" in open(scout.__file__, encoding="utf-8").read()


def test_market_due_follows_the_interval(tmp_path):
    (tmp_path / "snapshots").mkdir()
    assert market.due(date(2026, 11, 5), tmp_path) is True
    (tmp_path / "snapshots" / "2026-11-01.json").write_text("{}")
    assert market.due(date(2026, 11, 5), tmp_path) is False
    assert market.due(date(2026, 11, 15), tmp_path) is True


def test_replace_in_changes_values_not_keys():
    from swiss_job_engine.agents.tailor import replace_in

    data = {"summary": {"text": "over 10 years of building the analysis and turning it"}, "building": ["building x"]}
    out, hits = replace_in(data, "building", "making")
    assert hits == 2 and "building" in out and out["building"] == ["making x"]


def test_critic_edits_are_read_from_the_report(tmp_path):
    from swiss_job_engine.agents.tailor import critic_edits

    (tmp_path / "critic_report.md").write_text(
        "# r\n\n## Required edits\n- change 'a' to 'b'\n- change 'c' to 'd'\n\n## Honest gaps\n- no SAP\n", encoding="utf-8")
    assert critic_edits(tmp_path) == ["change 'a' to 'b'", "change 'c' to 'd'"]
    assert critic_edits(tmp_path / "missing") == []


def test_revise_folder_applies_exact_edits_and_reports_misses(conn, llm_cache, tmp_path):
    import json as _json

    import yaml as _yaml

    from swiss_job_engine.agents.tailor import revise_folder

    (tmp_path / "cv_content.yaml").write_text(_yaml.safe_dump({"footer": "References from former line managers available on request."}), encoding="utf-8")
    (tmp_path / "cover_letter.yaml").write_text(_yaml.safe_dump({"subject": "Application"}), encoding="utf-8")
    answer = {"edits": [{"file": "cv", "find": "References from former line managers", "replace": "References"},
                        {"file": "letter", "find": "not there", "replace": "x"}], "not_done": ["no SAP in the profile"]}
    llm = LLM(conn, "tailor", FakeClient(_json.dumps(answer)))
    done, not_done = revise_folder(llm, {"identity": {}}, tmp_path, ["fix the references line"])
    assert _yaml.safe_load((tmp_path / "cv_content.yaml").read_text(encoding="utf-8"))["footer"] == "References available on request."
    assert len(done) == 1 and len(not_done) == 2


def test_report_shows_grade_before_and_after_and_can_be_read_back():
    from swiss_job_engine.agents.tailor import _report, report_grade

    verdict = {"verdict": "fail", "grade": 7, "grade_reason": "Company: x. Recruiter: y. Job: z.", "skim_impression": "s",
               "honesty_issues": [], "keyword_gaps": [], "convention_issues": [], "language_issues": [],
               "required_edits": ["change a to b"], "honest_gaps": []}
    report = _report("Analyst", "Acme", "en", 2, [], verdict, 4, "your master CV")
    assert "**CV grade: your master CV 4/10 → now 7/10**" in report and "Recruiter: y." in report
    assert report_grade(report) == 7
    assert report_grade(_report("Analyst", "Acme", "en", 1, [], verdict)) == 7
    assert report_grade("# old report without a grade") is None


def test_team_size_is_not_repeated_when_the_scope_line_says_it():
    from swiss_job_engine.documents.cv_content import _team_note_unless_said

    role = {"direct_reports": {"count": 3, "levels": "analysts"}}
    assert _team_note_unless_said(role, "en", {"scope": {"text": "Ran monthly reviews and led a team of 3 analysts."}}) is None
    assert _team_note_unless_said(role, "de", {"scope": {"text": "Führte drei Analysten."}}) is None
    assert _team_note_unless_said(role, "en", {"scope": {"text": "KPIs for 3 business units."}}) == "Team of 3 analysts"
    assert _team_note_unless_said(role, "en", {}) == "Team of 3 analysts"


def test_detailed_version_adds_extra_bullets_only():
    from swiss_job_engine.agents.tailor import to_content

    draft = {"headline": "h", "permit_statement": "p", "summary": {}, "skills": [], "languages": {}, "footer": "f",
             "education_notes": [], "cover_letter": {},
             "experience": [{"role": "r1", "title_descriptor": False, "show_team": True, "scope_text": "", "scope_sources": [],
                             "bullets": [{"text": "a", "sources": []}], "extra_bullets": [{"text": "b", "sources": []}]}]}
    assert [b["text"] for b in to_content(draft, "en", {})["experience"][0]["bullets"]] == ["a"]
    assert [b["text"] for b in to_content(draft, "en", {}, detailed=True)["experience"][0]["bullets"]] == ["a", "b"]


def test_revise_applies_cv_edits_to_both_versions_and_passes_the_instruction(conn, llm_cache, tmp_path):
    import json as _json

    import yaml as _yaml

    from swiss_job_engine.agents.tailor import revise_folder

    for name, bullets in (("cv_content.yaml", ["led 9 analysts"]), ("cv_content_detailed.yaml", ["led 9 analysts", "extra"])):
        (tmp_path / name).write_text(_yaml.safe_dump({"bullets": bullets}), encoding="utf-8")
    (tmp_path / "cover_letter.yaml").write_text(_yaml.safe_dump({"subject": "s"}), encoding="utf-8")
    client = FakeClient(_json.dumps({"edits": [{"file": "cv", "find": "led 9", "replace": "coordinated 9"}], "not_done": []}))
    done, _ = revise_folder(LLM(conn, "tailor", client), {"identity": {}}, tmp_path, ["change led to coordinated", "other"], "apply 1, not 2")
    for name in ("cv_content.yaml", "cv_content_detailed.yaml"):
        assert _yaml.safe_load((tmp_path / name).read_text(encoding="utf-8"))["bullets"][0] == "coordinated 9 analysts"
    sent = client.calls[0]["messages"][0]["content"]
    assert "1. change led to coordinated" in sent and "apply 1, not 2" in sent and len(done) == 1


def test_german_style_guide_is_added_only_for_german(tmp_path, monkeypatch):
    guide = tmp_path / "german_style_guide.md"
    guide.write_text("Use 'Vereinigtes Königreich'.", encoding="utf-8")
    monkeypatch.setattr(llm_module, "GERMAN_STYLE_GUIDE", guide)
    assert "Vereinigtes Königreich" in llm_module.language_guide("de")
    assert llm_module.language_guide("en") == "" and llm_module.language_guide(None) == ""
    monkeypatch.setattr(llm_module, "GERMAN_STYLE_GUIDE", tmp_path / "missing.md")
    assert llm_module.language_guide("de") == ""


def test_empty_scope_falls_back_to_the_master_cv():
    from swiss_job_engine.agents.tailor import to_content

    draft = {"headline": "h", "permit_statement": "p", "summary": {}, "skills": [], "languages": {}, "footer": "f",
             "education_notes": [], "cover_letter": {},
             "experience": [{"role": "r1", "title_descriptor": False, "show_team": False, "scope_text": " ", "scope_sources": [],
                             "bullets": [], "extra_bullets": []}]}
    master = {"experience": [{"role": "r1", "scope": {"text": "Owned planning.", "sources": ["r1"]}}]}
    for detailed in (False, True):
        assert to_content(draft, "en", master, detailed)["experience"][0]["scope"]["text"] == "Owned planning."


def test_revise_can_split_a_bullet_into_a_new_one(conn, llm_cache, tmp_path):
    import json as _json

    import yaml as _yaml

    from swiss_job_engine.agents.tailor import revise_folder

    notes = {"education_notes": {"MSc": {"bullets": [
        {"text": "Modules include Data Engineering. In a team of 5, benchmarked 3 agents.", "sources": ["education", "bench"]},
        {"text": "Web app.", "sources": ["app"]}]}}}
    for name in ("cv_content.yaml", "cv_content_detailed.yaml"):
        (tmp_path / name).write_text(_yaml.safe_dump(notes), encoding="utf-8")
    (tmp_path / "cover_letter.yaml").write_text(_yaml.safe_dump({"subject": "s"}), encoding="utf-8")
    answer = {"edits": [
        {"action": "replace", "file": "cv", "find": " In a team of 5, benchmarked 3 agents.", "replace": "", "sources": []},
        {"action": "add_bullet_after", "file": "cv", "find": "Modules include Data Engineering.",
         "replace": "In a team of 5, benchmarked 3 agents.", "sources": ["bench"]},
        {"action": "remove_bullet", "file": "cv", "find": "Web app.", "replace": "", "sources": []}], "not_done": []}
    done, not_done = revise_folder(LLM(conn, "tailor", FakeClient(_json.dumps(answer))), {"identity": {}}, tmp_path,
                                   [], "The project must be a new bullet")
    assert len(done) == 3 and not not_done
    for name in ("cv_content.yaml", "cv_content_detailed.yaml"):
        bullets = _yaml.safe_load((tmp_path / name).read_text(encoding="utf-8"))["education_notes"]["MSc"]["bullets"]
        assert [b["text"] for b in bullets] == ["Modules include Data Engineering.", "In a team of 5, benchmarked 3 agents."]
        assert bullets[1]["sources"] == ["bench"]
