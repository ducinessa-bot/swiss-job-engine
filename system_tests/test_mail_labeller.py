"""Mail Labeller: classification plumbing and the guarantee that it only ever adds labels."""

from swiss_job_engine.agents import mail_labeller as ml


class _Call:
    def __init__(self, value):
        self.value = value

    def execute(self):
        return self.value


class FakeGmail:
    """Records every write; supports exactly the calls the labeller may make."""

    def __init__(self, threads, labels=None):
        self.threads_data, self.label_list, self.writes = threads, labels or [], []

    def users(self):
        return self

    def threads(self):
        return self

    def labels(self):
        return self

    def list(self, userId, q=None, maxResults=None):  # noqa: N803 - Gmail API names
        if q is None:
            return _Call({"labels": self.label_list})
        return _Call({"threads": [{"id": t} for t in self.threads_data]})

    def get(self, userId, id, format, metadataHeaders):  # noqa: A002, N803
        subject, sender = self.threads_data[id]
        headers = [{"name": "From", "value": sender}, {"name": "Subject", "value": subject},
                   {"name": "To", "value": "me@example.com"}, {"name": "Date", "value": "Sat, 14 Nov 2026 10:00"}]
        return _Call({"messages": [{"payload": {"headers": headers}, "snippet": subject}]})

    def create(self, userId, body):  # noqa: N803
        self.writes.append(("create_label", body["name"]))
        new = {"id": f"Label_{len(self.label_list) + 10}", "name": body["name"]}
        self.label_list.append(new)
        return _Call(new)

    def modify(self, userId, id, body):  # noqa: A002, N803
        self.writes.append(("modify", id, body))
        return _Call({})


class FakeLLM:
    def __init__(self, answers):
        self.answers, self.calls = answers, 0

    def json(self, tier, system, user, schema):
        self.calls += 1
        assert tier == "extraction"  # cheap model
        return {"results": [{"id": i, "category": c, "reason": "test"} for i, c in self.answers.items() if i in user]}


def test_finds_classifies_and_only_adds_labels():
    gmail = FakeGmail({"t1": ("Your application was received", "jobs@acme.ch"),
                       "t2": ("Coffee chat next week?", "friend@example.com"),
                       "t3": ("New jobs for you", "alerts@board.ch")},
                      labels=[{"id": "Label_2", "name": "JobEngine/Applications"}])
    threads = ml.find_candidates(gmail, days=30)
    assert {t.id for t in threads} == {"t1", "t2", "t3"}

    result = ml.classify(FakeLLM({"t1": "applications", "t2": "networking", "t3": "other"}), threads)
    plan = {tid: cat for tid, (cat, _) in result.items() if cat in ml.LABELS}
    assert plan == {"t1": "applications", "t2": "networking"}

    ids = ml.ensure_labels(gmail)
    assert ids["applications"] == "Label_2"  # existing label reused
    assert ml.apply_labels(gmail, plan, ids) == 2
    modifies = [w for w in gmail.writes if w[0] == "modify"]
    assert all(set(w[2]) == {"addLabelIds"} for w in modifies)  # never removes labels, archives or trashes
    assert ("create_label", "JobEngine/Networking") in gmail.writes


def test_unanswered_threads_count_as_other():
    threads = [ml.Thread("x", "a@b.c", "", "s", "", "", 1)]
    assert ml.classify(FakeLLM({}), threads) == {"x": ("other", "not classified")}


def test_labelling_uses_its_own_token_and_never_the_scouts():
    assert ml.TOKEN_FILE != "gmail_token.json"
    assert ml.SCOPES == ["https://www.googleapis.com/auth/gmail.modify"]
