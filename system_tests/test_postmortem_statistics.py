from swiss_job_engine.postmortem.statistics import (
    business_days_between,
    crosstab,
    days_between,
    markdown_crosstab,
    prob_zero_successes,
    speed_bucket,
)


def test_days_between_iso_strings():
    assert days_between("2026-09-06T09:57:46Z", "2026-09-08T19:31:37Z") == 2.4


def test_business_days_skip_weekend():
    # Friday afternoon -> Monday morning = 1 business day
    assert business_days_between("2026-09-18T13:54:36Z", "2026-09-21T07:19:51Z") == 1


def test_speed_buckets():
    assert speed_bucket("rejected", 2.4) == "fast"
    assert speed_bucket("rejected", 8.0) == "medium"
    assert speed_bucket("rejected", 25.0) == "slow"
    assert speed_bucket("silent", None) == "no_response"


def test_crosstab_and_markdown():
    rows = [{"ch": "agency", "o": "silent"}, {"ch": "agency", "o": "silent"}, {"ch": "direct", "o": "rejected"}]
    t = crosstab(rows, "ch", "o")
    assert t == {"agency": {"silent": 2}, "direct": {"rejected": 1}}
    md = markdown_crosstab(t, "channel", ["rejected", "silent"])
    assert "| agency | 0 | 2 | 2 |" in md


def test_prob_zero_successes():
    assert round(prob_zero_successes(17, 0.10), 3) == 0.167
