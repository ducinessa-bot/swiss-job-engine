"""An expired or revoked Gmail token must lead to a fresh sign-in, not the same error on every run."""

from google.auth.exceptions import RefreshError

from swiss_job_engine import gmail_auth


class _Creds:
    def __init__(self, valid, name):
        self.valid, self.refresh_token, self.name = valid, "r", name

    def to_json(self):
        return f'{{"who": "{self.name}"}}'


def test_revoked_token_deletes_it_and_signs_in_again(tmp_path, monkeypatch):
    token = tmp_path / "gmail_token.json"
    token.write_text('{"who": "old"}', encoding="utf-8")
    logins = []

    def refresh(creds):
        raise RefreshError("invalid_grant: Token has been expired or revoked.")

    monkeypatch.setattr(gmail_auth, "_load", lambda t, s: _Creds(False, "old"))
    monkeypatch.setattr(gmail_auth, "_refresh", refresh)
    monkeypatch.setattr(gmail_auth, "_login", lambda secrets, s: logins.append(1) or _Creds(True, "new"))

    creds = gmail_auth.credentials("gmail_token.json", ["scope"], folder=tmp_path)
    assert creds.name == "new" and logins == [1]
    assert '"new"' in token.read_text(encoding="utf-8")


def test_valid_token_needs_no_sign_in(tmp_path, monkeypatch):
    monkeypatch.setattr(gmail_auth, "_load", lambda t, s: _Creds(True, "ok"))
    monkeypatch.setattr(gmail_auth, "_login", lambda *a: (_ for _ in ()).throw(AssertionError("no login expected")))
    assert gmail_auth.credentials("gmail_token.json", ["scope"], folder=tmp_path).name == "ok"
