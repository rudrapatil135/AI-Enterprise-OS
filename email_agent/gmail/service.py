import base64
import os
from email.utils import parseaddr
from html.parser import HTMLParser

from dotenv import load_dotenv
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build


# Load Google OAuth settings.
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
]



class HTMLTextExtractor(HTMLParser):
    """Extract readable text while ignoring CSS and scripts."""

    BLOCK_TAGS = {
        "p", "div", "br", "tr", "td", "th",
        "table", "li", "ul", "ol", "h1", "h2",
        "h3", "h4", "h5", "h6", "section",
        "article", "header", "footer"
    }

    IGNORED_TAGS = {"style", "script", "head", "title"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text_parts = []
        self.ignore_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()

        if tag in self.IGNORED_TAGS:
            self.ignore_depth += 1
            return

        if self.ignore_depth == 0 and tag in self.BLOCK_TAGS:
            self.text_parts.append("\n")

        if self.ignore_depth == 0 and tag == "img":
            alt = dict(attrs).get("alt", "")
            if alt:
                self.text_parts.append(f" {alt} ")

    def handle_endtag(self, tag):
        tag = tag.lower()

        if tag in self.IGNORED_TAGS:
            if self.ignore_depth > 0:
                self.ignore_depth -= 1
            return

        if self.ignore_depth == 0 and tag in self.BLOCK_TAGS:
            self.text_parts.append("\n")

    def handle_data(self, data):
        if self.ignore_depth == 0:
            self.text_parts.append(data)

    def get_text(self):
        import re

        text = "".join(self.text_parts)

        # Normalize spaces and blank lines.
        lines = [
            re.sub(r"\s+", " ", line).strip()
            for line in text.splitlines()
        ]

        lines = [line for line in lines if line]

        return "\n\n".join(lines)

def get_gmail_credentials(session_data):
    """Reconstruct Google credentials from the Django session."""

    if not session_data:
        raise ValueError("Gmail is not connected. Connect Gmail first.")

    client_id = os.getenv("GOOGLE_CLIENT_ID")
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET")

    if not client_id or not client_secret:
        raise ValueError("Google OAuth client configuration is missing.")

    credentials = Credentials(
        token=session_data.get("token"),
        refresh_token=session_data.get("refresh_token"),
        token_uri=session_data.get("token_uri"),
        client_id=client_id,
        client_secret=client_secret,
        scopes=session_data.get("scopes") or SCOPES,
    )

    return credentials


def get_gmail_service(credentials):
    """Build the Gmail API service."""

    return build(
        "gmail",
        "v1",
        credentials=credentials,
        cache_discovery=False,
    )


def decode_email_body(payload):
    """Extract the best available readable body from an email."""

    plain_text = ""
    html_text = ""

    def process_part(part):
        nonlocal plain_text, html_text

        mime_type = part.get("mimeType", "")
        body_data = part.get("body", {}).get("data")

        if body_data:
            try:
                decoded = base64.urlsafe_b64decode(
                    body_data + "=" * (-len(body_data) % 4)
                ).decode("utf-8", errors="replace")

                if mime_type == "text/plain" and not plain_text:
                    plain_text = decoded

                elif mime_type == "text/html" and not html_text:
                    parser = HTMLTextExtractor()
                    parser.feed(decoded)
                    html_text = parser.get_text()

            except (ValueError, TypeError):
                pass

        for child in part.get("parts", []):
            process_part(child)

    process_part(payload)

    return plain_text or html_text


def extract_email_data(message):
    """Extract useful fields from a Gmail message."""

    payload = message.get("payload", {})
    headers = payload.get("headers", [])

    header_data = {
        header.get("name", "").lower(): header.get("value", "")
        for header in headers
    }

    sender = parseaddr(header_data.get("from", ""))[1]
    recipient = parseaddr(header_data.get("to", ""))[1]

    body = decode_email_body(payload)

    internal_date = message.get("internalDate")

    from datetime import datetime, timezone

    received_at = (
        datetime.fromtimestamp(
            int(internal_date) / 1000,
            tz=timezone.utc,
        )
        if internal_date
        else datetime.now(timezone.utc)
    )

    return {
        "gmail_message_id": message["id"],
        "thread_id": message.get("threadId"),
        "sender": sender or "unknown@example.com",
        "recipient": recipient or "",
        "subject": header_data.get("subject", "(No Subject)"),
        "body": body,
        "received_at": received_at,
        "is_read": "UNREAD" not in message.get("labelIds", []),
    }


def fetch_latest_emails(service, max_results=20):
    """Fetch the latest Gmail messages."""

    response = (
        service.users()
        .messages()
        .list(
            userId="me",
            maxResults=max_results,
        )
        .execute()
    )

    messages = response.get("messages", [])
    email_data = []

    for message in messages:
        full_message = (
            service.users()
            .messages()
            .get(
                userId="me",
                id=message["id"],
                format="full",
            )
            .execute()
        )

        email_data.append(extract_email_data(full_message))

    return email_data
