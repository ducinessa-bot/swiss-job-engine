"""Application Finder: matching against the tracker and extraction from emails (no network, no model)."""

from swiss_job_engine.agents import application_finder as af


def test_same_company_and_role_match_despite_suffixes_and_gender_tags():
    assert af.same_application("Alpenkraft Genossenschaft", "IT Business Analyst Analytics (m/w/d) 80-100%",
                               "Alpenkraft Genossenschaft AG", "IT Business Analyst Analytics")
    assert af.same_application("Lindenhof SA", "Business Performance Analytics Lead", "Lindenhof", "Business Performance Analytics Lead")


def test_different_roles_at_the_same_company_do_not_match():
    assert not af.same_application("Examplecorp", "Engineering Analyst, Trust", "Examplecorp", "Data Scientist, Ads")


def test_different_companies_do_not_match():
    assert not af.same_application("Northwind", "Product Analyst", "Fabrikam", "Product Analyst")


def test_only_applications_missing_from_the_tracker_are_listed():
    found = [af.Found("t1", "Contoso Energy", "Supply Chain Excellence Specialist", "2026-12-06", "easy_apply", "", ""),
             af.Found("t2", "Helvetia Data", "Data Analyst", "2026-12-07", "easy_apply", "Zurich", "")]
    tracked = [("Contoso Energy Ltd", "Supply Chain Excellence Specialist (GCB)")]
    assert [f.company for f in af.missing_from(found, tracked)] == ["Helvetia Data"]


def test_duplicate_emails_for_one_application_count_once():
    a = af.Found("t1", "Helvetia Data", "Data Analyst", "2026-12-07", "easy_apply", "", "")
    b = af.Found("t2", "Helvetia Data AG", "Data Analyst", "2026-12-08", "company_ats", "", "")
    assert af.dedupe([b, a]) == [a]


class _FakeLLM:
    def __init__(self, results):
        self.results = results

    def json(self, tier, system, user, schema):
        return {"results": self.results}


def test_extract_keeps_real_applications_and_drops_the_rest():
    mails = [af.Mail("t1", "jobs-noreply@linkedin.com", "me", "Inessa, your application was sent to Helvetia Data", "2026-12-07",
                     "Your application was sent to Helvetia Data. Data Analyst · Helvetia Data · Zurich"),
             af.Mail("t2", "jobalerts-noreply@linkedin.com", "me", "30 new jobs", "2026-12-07", "Jobs you may like")]
    llm = _FakeLLM([
        {"id": "t1", "is_application": True, "company": "Helvetia Data", "title": "Data Analyst", "channel": "easy_apply", "location": "Zurich"},
        {"id": "t2", "is_application": False, "company": "", "title": "", "channel": "other", "location": ""},
    ])
    found = af.extract(llm, mails)
    assert [(f.company, f.title, f.applied, f.channel) for f in found] == [("Helvetia Data", "Data Analyst", "2026-12-07", "easy_apply")]


LINKEDIN_BODY = """Your application was sent to Bergwerk

International Traineeship Program - Procurement Analytics
Bergwerk
Zurich
View job: https://www.linkedin.com/comm/jobs/view/1234567890/?trackingId=abc

---------------------------------------------------------

Applied on December 12, 2026----------------
        Now, take these next steps for more success

View similar jobs you may be interested in

Data Analyst - German
Tailspin
Zurich
"""


def test_linkedin_confirmations_are_read_without_the_model_and_similar_jobs_are_ignored():
    mail = af.Mail("t1", "LinkedIn <jobs-noreply@linkedin.com>", "me", "Inessa, your application was sent to Bergwerk",
                   "2026-12-12", "Your application was sent to Bergwerk", LINKEDIN_BODY)
    found = af.extract(_FakeLLM([]), [mail])
    assert [(f.company, f.title, f.location, f.channel, f.link) for f in found] == [
        ("Bergwerk", "International Traineeship Program - Procurement Analytics", "Zurich", "easy_apply",
         "https://www.linkedin.com/jobs/view/1234567890/")]
