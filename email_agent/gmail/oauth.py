import os
from pathlib import Path

from dotenv import load_dotenv
from google_auth_oauthlib.flow import Flow

# LOCAL DEVELOPMENT ONLY.
# Never use insecure HTTP OAuth in production.
os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

# Project root: the directory containing manage.py and .env
PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
]


def create_oauth_flow(state=None, code_verifier=None):
    """Create a Google OAuth flow with PKCE support."""

    client_id = os.getenv("GOOGLE_CLIENT_ID")
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET")
    redirect_uri = os.getenv("GOOGLE_REDIRECT_URI")

    if not all([client_id, client_secret, redirect_uri]):
        raise ValueError(
            "Google OAuth configuration is incomplete. "
            "Check GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, "
            "and GOOGLE_REDIRECT_URI in your .env file."
        )

    client_config = {
        "web": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [redirect_uri],
        }
    }

    flow = Flow.from_client_config(
        client_config,
        scopes=SCOPES,
        state=state,
        redirect_uri=redirect_uri,
        code_verifier=code_verifier,
        autogenerate_code_verifier=(code_verifier is None),
    )

    return flow
