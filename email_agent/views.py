
import logging
import time

from .llm_classifier import (
    classify_email_with_ollama,
    summarize_email_with_ollama,
)

from django.http import HttpResponse
from django.shortcuts import (
    redirect,
    render,
    get_object_or_404,
)
from django.contrib import messages
from django.views.decorators.http import require_POST
from django.db.models import Q
from django.contrib.auth.decorators import login_required

from google.auth.transport.requests import Request
from google.auth.exceptions import RefreshError

from .gmail.oauth import create_oauth_flow
from .models import Email
from .gmail.service import (
    get_gmail_credentials,
    get_gmail_service,
    fetch_latest_emails,
)

logger = logging.getLogger(__name__)


# =====================================================
# GMAIL OAUTH
# =====================================================

def connect_gmail(request):
    """Start Google OAuth and preserve PKCE values in the session."""

    try:
        flow = create_oauth_flow()

        authorization_url, state = flow.authorization_url(
            access_type="offline",
            include_granted_scopes="true",
            prompt="consent",
        )

        request.session["google_oauth_state"] = state
        request.session["google_oauth_code_verifier"] = (
            flow.code_verifier
        )
        request.session.modified = True

        return redirect(authorization_url)

    except Exception:
        logger.exception("Could not start Gmail OAuth.")

        return HttpResponse(
            "Could not start Gmail authorization. "
            "Check the Django terminal.",
            status=500,
        )


def gmail_callback(request):
    """Handle Google's OAuth callback."""

    if request.GET.get("error"):
        logger.warning(
            "Google OAuth was denied: %s",
            request.GET.get("error"),
        )

        return HttpResponse(
            "Gmail authorization was cancelled or denied.",
            status=400,
        )

    saved_state = request.session.get("google_oauth_state")

    code_verifier = request.session.get(
        "google_oauth_code_verifier"
    )

    if not saved_state or not code_verifier:
        logger.warning(
            "OAuth session missing state or PKCE code verifier."
        )

        return HttpResponse(
            "OAuth session expired. Please connect Gmail again.",
            status=400,
        )

    if request.GET.get("state") != saved_state:
        logger.warning("Google OAuth state mismatch.")

        return HttpResponse(
            "OAuth state mismatch. Please connect Gmail again.",
            status=400,
        )

    try:
        flow = create_oauth_flow(
            state=saved_state,
            code_verifier=code_verifier,
        )

        flow.fetch_token(
            authorization_response=request.build_absolute_uri()
        )

        credentials = flow.credentials

        request.session["gmail_credentials"] = {
            "token": credentials.token,
            "refresh_token": credentials.refresh_token,
            "token_uri": credentials.token_uri,
            "scopes": list(credentials.scopes or []),
        }

        request.session.pop("google_oauth_state", None)
        request.session.pop(
            "google_oauth_code_verifier",
            None,
        )

        logger.info("Gmail OAuth completed successfully.")

        return redirect("email_agent:email_workspace")

    except Exception as exc:
        logger.exception(
            "Gmail OAuth callback failed. Exception type: %s",
            type(exc).__name__,
        )

        return HttpResponse(
            "Gmail connection failed. Check the Django terminal "
            "for the detailed error.",
            status=400,
        )


# =====================================================
# FETCH AND CLASSIFY GMAIL EMAILS USING OLLAMA
# =====================================================

@login_required(login_url="login")
@require_POST
def fetch_gmail_emails(request):
    """Fetch Gmail messages and classify them using Ollama."""

    session_data = request.session.get("gmail_credentials")

    if not session_data:
        messages.error(
            request,
            "Gmail is not connected. Please connect Gmail first."
        )

        return redirect("email_agent:email_workspace")

    try:
        credentials = get_gmail_credentials(session_data)

        # Refresh expired access tokens.
        if credentials.expired and credentials.refresh_token:
            credentials.refresh(Request())

            session_data["token"] = credentials.token
            request.session["gmail_credentials"] = session_data
            request.session.modified = True

        if not credentials.valid:
            messages.error(
                request,
                "Gmail authorization is invalid. Please reconnect Gmail."
            )

            return redirect("email_agent:email_workspace")

        # Connect to Gmail API.
        service = get_gmail_service(credentials)

        # Fetch latest 20 emails.
        emails = fetch_latest_emails(
            service,
            max_results=20
        )

        saved_count = 0
        updated_count = 0
        classified_count = 0
        classification_failed_count = 0

        for email_data in emails:

            if (
                not email_data["sender"]
                or email_data["sender"] == "unknown@example.com"
            ):
                continue

            # Check whether this email already exists.
            existing_email = Email.objects.filter(
                gmail_message_id=email_data["gmail_message_id"]
            ).first()

            defaults = {
                **email_data,
                "user": request.user,
            }

            # Classify new or previously unclassified emails.
            if (
                existing_email is None
                or not existing_email.classification_reason
            ):
                try:
                    result = classify_email_with_ollama(
                        sender=email_data["sender"],
                        subject=email_data["subject"],
                        body=email_data["body"],
                    )

                    defaults.update({
                        "priority": result["priority"],
                        "category": result["category"],
                        "classification_reason": result["reason"],
                    })

                    classified_count += 1

                except Exception:
                    classification_failed_count += 1

                    logger.exception(
                        "Ollama classification failed for Gmail message."
                    )

            # Save new emails or update existing emails.
            _, created = Email.objects.update_or_create(
                gmail_message_id=email_data["gmail_message_id"],
                defaults=defaults,
            )

            if created:
                saved_count += 1
            else:
                updated_count += 1

        # Display synchronization results.
        messages.success(
            request,
            f"Gmail sync completed! {saved_count} new emails saved, "
            f"{updated_count} existing emails updated, "
            f"and {classified_count} emails classified using Ollama."
        )

        if classification_failed_count:
            messages.warning(
                request,
                f"Ollama classification failed for "
                f"{classification_failed_count} emails. "
                "Those emails were still saved; retry synchronization "
                "to attempt classification again."
            )

        return redirect("email_agent:email_inbox")

    except RefreshError:
        messages.error(
            request,
            "Your Gmail authorization has expired. Please reconnect Gmail."
        )

        return redirect("email_agent:email_workspace")

    except Exception:
        logger.exception("Failed to fetch Gmail messages.")

        messages.error(
            request,
            "Unable to fetch Gmail messages. Please check the server logs."
        )

        return redirect("email_agent:email_inbox")


# =====================================================
# EMAIL WORKSPACE
# =====================================================

@login_required(login_url="login")
def email_workspace(request):

    emails = Email.objects.filter(
        user=request.user
    ).order_by("-received_at")

    context = {
        "emails": emails[:10],
        "total_emails": emails.count(),
        "unread_emails": emails.filter(is_read=False).count(),
        "important_emails": emails.filter(
            priority="IMPORTANT"
        ).count(),
        "urgent_emails": emails.filter(
            priority="URGENT"
        ).count(),
        "gmail_connected": bool(
            request.session.get("gmail_credentials")
        ),
    }

    return render(
        request,
        "email_agent/workspace.html",
        context
    )


# =====================================================
# EMAIL INBOX
# =====================================================

@login_required(login_url="login")
def email_inbox(request):

    emails = Email.objects.filter(
        user=request.user
    ).order_by("-received_at")

    # Search by sender, subject or email body.
    search_query = request.GET.get("q", "").strip()

    if search_query:
        emails = emails.filter(
            Q(sender__icontains=search_query) |
            Q(subject__icontains=search_query) |
            Q(body__icontains=search_query)
        )

    # Filter emails.
    selected_filter = request.GET.get("filter", "all")

    if selected_filter == "unread":
        emails = emails.filter(is_read=False)

    elif selected_filter == "important":
        emails = emails.filter(priority="IMPORTANT")

    elif selected_filter == "urgent":
        emails = emails.filter(priority="URGENT")

    context = {
        "emails": emails,
        "total_emails": Email.objects.filter(
            user=request.user
        ).count(),
        "unread_emails": Email.objects.filter(
            user=request.user,
            is_read=False
        ).count(),
        "search_query": search_query,
        "selected_filter": selected_filter,
    }

    return render(
        request,
        "email_agent/inbox.html",
        context
    )


# =====================================================
# EMAIL DETAIL
# =====================================================

@login_required(login_url="login")
def email_detail(request, email_id):

    email = get_object_or_404(
        Email,
        id=email_id,
        user=request.user
    )

    # Mark email as read when opened.
    if not email.is_read:
        email.is_read = True

        email.save(
            update_fields=["is_read", "updated_at"]
        )

    return render(
        request,
        "email_agent/email_detail.html",
        {"email": email}
    )


# =====================================================
# GENERATE EMAIL SUMMARY USING OLLAMA
# =====================================================

@login_required(login_url="login")
@require_POST
def generate_email_summary(request, email_id):
    """Generate and save an AI summary using local Ollama."""

    email = get_object_or_404(
        Email,
        id=email_id,
        user=request.user
    )

    # Check whether email content is available.
    if not email.body or not email.body.strip():

        messages.error(
            request,
            "This email has no content to summarize."
        )

        return redirect(
            "email_agent:email_detail",
            email_id=email.id
        )

    # Avoid unnecessary AI requests.
    if email.summary:

        messages.info(
            request,
            "A summary already exists. Use Regenerate Summary "
            "to create a new one."
        )

        return redirect(
            "email_agent:email_detail",
            email_id=email.id
        )

    try:
        start_time = time.time()

        # Generate summary using Ollama.
        result = summarize_email_with_ollama(
            sender=email.sender,
            subject=email.subject,
            body=email.body[:8000]
        )

        elapsed_time = time.time() - start_time

        # Save generated insights.
        email.summary = result["summary"]

        email.action_items = "\n".join(
            result.get("action_items", [])
        )

        email.key_points = result.get(
            "key_points", []
        )

        email.deadlines = result.get(
            "deadlines", []
        )

        email.suggested_next_steps = result.get(
            "suggested_next_steps", []
        )

        email.save(
            update_fields=[
                "summary",
                "action_items",
                "key_points",
                "deadlines",
                "suggested_next_steps",
                "updated_at",
            ]
        )

        logger.info(
            "Ollama summary generated in %.2f seconds for email ID %s.",
            elapsed_time,
            email.id
        )

        messages.success(
            request,
            f"Email summary generated successfully in "
            f"{elapsed_time:.1f} seconds."
        )

    except Exception as exc:

        logger.exception(
            "Ollama summarization failed for email ID %s.",
            email.id
        )

        error_message = str(exc)

        if "ConnectionError" in type(exc).__name__:
            messages.error(
                request,
                "Cannot connect to Ollama. Please make sure "
                "Ollama is running on your computer."
            )

        elif "Timeout" in type(exc).__name__:
            messages.error(
                request,
                "Ollama took too long to generate the summary. "
                "Please try again."
            )

        else:
            messages.error(
                request,
                f"Unable to generate summary: {error_message}"
            )

    return redirect(
        "email_agent:email_detail",
        email_id=email.id
    )
