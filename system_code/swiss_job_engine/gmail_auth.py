"""Gmail sign-in shared by the Scout (read-only) and the Mail Labeller (labels).

Each caller keeps its own token file and permission. If Google has expired or revoked a saved
token (Google expires them after 7 days while the Cloud project is in "Testing"), the stale token
is deleted and the browser sign-in opens again, instead of failing with "Token has been expired or
revoked" on every run.
"""

from __future__ import annotations

from pathlib import Path

from swiss_job_engine.paths import DATABASE_PATH

SECRETS_FILE = "gmail_credentials.json"


def _load(token: Path, scopes: list[str]):
    from google.oauth2.credentials import Credentials

    return Credentials.from_authorized_user_file(str(token), scopes) if token.exists() else None


def _refresh(creds) -> None:
    from google.auth.transport.requests import Request

    creds.refresh(Request())


def _login(secrets: Path, scopes: list[str]):
    from google_auth_oauthlib.flow import InstalledAppFlow

    print("Opening Google sign-in in your browser (the saved Gmail permission has expired or is missing)...")
    return InstalledAppFlow.from_client_secrets_file(str(secrets), scopes).run_local_server(port=0)


def credentials(token_name: str, scopes: list[str], folder: Path | None = None):
    """Valid credentials, signing in again when the saved token is missing, expired or revoked."""
    from google.auth.exceptions import RefreshError

    folder = folder or DATABASE_PATH.parent
    token, secrets = folder / token_name, folder / SECRETS_FILE
    creds = _load(token, scopes)
    if creds and not creds.valid and creds.refresh_token:
        try:
            _refresh(creds)
        except RefreshError:  # "Token has been expired or revoked": start over
            token.unlink(missing_ok=True)
            creds = None
    if not creds or not creds.valid:
        creds = _login(secrets, scopes)
    token.write_text(creds.to_json(), encoding="utf-8")
    return creds


def service(token_name: str, scopes: list[str]):
    from googleapiclient.discovery import build

    return build("gmail", "v1", credentials=credentials(token_name, scopes), cache_discovery=False)
