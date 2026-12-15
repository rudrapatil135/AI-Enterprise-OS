
import logging
import time

from .llm_classifier import (
    classify_email_with_ollama,
    summarize_email_with_ollama,
    ask_email_assistant,
    generate_email_draft_with_ollama,
)

from django.http import HttpResponse, request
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
from .models import (
    Email,
    AssistantConversation,
    AssistantMessage,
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

# =====================================================
# EMAIL ASSISTANT - CONTEXT RETRIEVAL
# =====================================================

def retrieve_email_context(user, question):
    """
    Retrieve relevant emails using structured intent detection.
    Never substitutes unrelated emails when a specific search
    returns no results.
    """

    emails_queryset = Email.objects.filter(
        user=user
    ).order_by("-received_at")

    # -------------------------------------------------
    # 1. NORMALIZE QUESTION
    # -------------------------------------------------

    words = [
        word.strip(".,?!:;()[]{}\"'").lower()
        for word in question.lower().split()
    ]

    normalized_question = " " + " ".join(words) + " "

    def contains_any(keywords):
        return any(
            (" " + keyword + " ") in normalized_question
            for keyword in keywords
        )

    # -------------------------------------------------
    # 2. DETECT INTENTS
    # -------------------------------------------------

    important_keywords = {"important", "importance"}

    urgent_keywords = {
        "urgent", "urgently", "critical", "emergency"
    }

    task_keywords = {
        "task", "tasks", "action", "actions",
        "pending", "todo", "todos",
        "followup", "follow-up",
        "submission", "submit"
    }

    deadline_keywords = {
        "deadline", "deadlines", "due",
        "expiry", "expiration"
    }

    recent_keywords = {
        "recent", "latest", "newest", "recently"
    }

    is_important_question = contains_any(important_keywords)
    is_urgent_question = contains_any(urgent_keywords)
    is_task_question = contains_any(task_keywords)
    is_deadline_question = contains_any(deadline_keywords)
    is_recent_question = contains_any(recent_keywords)

    # -------------------------------------------------
    # 3. PRIORITY FILTERING
    # -------------------------------------------------

    if is_important_question:
        emails_queryset = emails_queryset.filter(
            priority="IMPORTANT"
        )

    elif is_urgent_question:
        emails_queryset = emails_queryset.filter(
            priority="URGENT"
        )

    # -------------------------------------------------
    # 4. CATEGORY FILTERING
    # -------------------------------------------------

    category_mapping = {
        "HR": ["hr", "human resources", "recruitment"],
        "MEETING": ["meeting", "meetings"],
        "FINANCE": ["finance", "financial", "payment", "invoice"],
        "PERSONAL": ["personal"],
        "PROMOTION": ["promotion", "promotions", "offers"],
        "NEWSLETTER": ["newsletter", "newsletters"],
        "WORK": ["work", "office", "project"],
    }

    detected_category = None

    for category, keywords in category_mapping.items():
        if contains_any(keywords):
            detected_category = category
            break

    if detected_category:
        emails_queryset = emails_queryset.filter(
            category=detected_category
        )

    # -------------------------------------------------
    # 5. ACTION ITEM FILTERING
    # -------------------------------------------------

    if is_task_question:
        emails_queryset = emails_queryset.exclude(
            action_items__isnull=True
        ).exclude(
            action_items__exact=""
        )

    # -------------------------------------------------
    # 6. DEADLINE FILTERING
    # -------------------------------------------------

    if is_deadline_question:
        emails_queryset = emails_queryset.exclude(
            deadlines__isnull=True
        ).exclude(
            deadlines=[]
        )

    # -------------------------------------------------
    # 7. KEYWORD SEARCH
    # -------------------------------------------------

    stop_words = {
        "what", "when", "where", "which", "who",
        "have", "has", "had", "the", "and", "for",
        "from", "with", "about", "are", "was",
        "were", "does", "did", "can", "could",
        "would", "should", "please", "tell", "show",
        "give", "find", "list", "my", "me", "you",
        "your", "all", "any", "this", "that", "there",
        "their", "they", "them", "is", "in", "on",
        "to", "of", "a", "an", "it", "email", "emails",
        "mail", "mails", "inbox", "assistant",
        "important", "importance", "urgent", "urgently",
        "critical", "emergency", "recent", "latest",
        "newest", "pending", "task", "tasks", "action",
        "actions", "deadline", "deadlines", "due",
        "todo", "todos"
    }

    search_terms = [
        word for word in words
        if len(word) > 2 and word not in stop_words
    ]

    has_structured_intent = (
        is_important_question
        or is_urgent_question
        or is_task_question
        or is_deadline_question
        or detected_category is not None
    )

    # Apply keyword search to ordinary searches.
    # Structured requests retain their database filters.
    if search_terms and not has_structured_intent:

        keyword_query = Q()

        for term in search_terms[:6]:
            keyword_query |= (
                Q(sender__icontains=term)
                | Q(subject__icontains=term)
                | Q(body__icontains=term)
                | Q(summary__icontains=term)
                | Q(action_items__icontains=term)
            )

        emails_queryset = emails_queryset.filter(
            keyword_query
        )

    # -------------------------------------------------
    # 8. GENERAL RECENT EMAILS
    # -------------------------------------------------

    if (
        is_recent_question
        and not has_structured_intent
        and not search_terms
    ):
        emails_queryset = Email.objects.filter(
            user=user
        ).order_by("-received_at")

    # -------------------------------------------------
    # 9. SELECT MATCHING EMAILS
    # -------------------------------------------------

    selected_emails = list(
        emails_queryset.distinct()[:8]
    )

    if not selected_emails:
        return (
            "No matching emails were found in the user's inbox. "
            "Do not invent information or substitute unrelated emails.",
            []
        )

    # -------------------------------------------------
    # 10. BUILD EMAIL CONTEXT
    # -------------------------------------------------

    context_parts = []

    for index, email in enumerate(selected_emails, start=1):

        email_context = f"""
EMAIL {index}

Sender: {email.sender}
Recipient: {email.recipient or "Not specified"}
Subject: {email.subject or "No subject"}
Received: {email.received_at}
Priority: {email.priority}
Category: {email.category}

SUMMARY:
{email.summary or "Summary not generated yet."}

KEY POINTS:
{email.key_points or "No key points extracted."}

ACTION ITEMS:
{email.action_items or "No action items extracted."}

DEADLINES:
{email.deadlines or "No deadlines extracted."}

SUGGESTED NEXT STEPS:
{email.suggested_next_steps or "No next steps available."}

EMAIL BODY:
{(email.body or "")[:2500]}
"""

        context_parts.append(email_context)

    return "\n\n".join(context_parts), selected_emails

# =====================================================
# EMAIL ASSISTANT - MAIN PAGE
# =====================================================

@login_required(login_url="login")
def email_assistant(request, conversation_id=None):
    """
    Display the Email Assistant and saved conversations.
    """

    conversations = AssistantConversation.objects.filter(
        user=request.user
    )

    active_conversation = None
    chat_messages = []

    if conversation_id is not None:

        active_conversation = get_object_or_404(
            AssistantConversation,
            id=conversation_id,
            user=request.user
        )

        chat_messages = active_conversation.messages.all()

    context = {
        "conversations": conversations,
        "active_conversation": active_conversation,
        "chat_messages": chat_messages,
    }

    return render(
        request,
        "email_agent/email_assistant.html",
        context
    )


# =====================================================
# EMAIL ASSISTANT - ASK QUESTION
# =====================================================

@login_required(login_url="login")
@require_POST
def email_assistant_ask(request):
    """
    Process a question, retrieve inbox context,
    generate an answer and save the conversation.
    """

    question = request.POST.get("question", "").strip()

    conversation_id = request.POST.get(
        "conversation_id"
    )

    if not question:
        messages.error(
            request,
            "Please enter a question."
        )
        return redirect("email_agent:email_assistant")

    if len(question) > 2000:
        messages.error(
            request,
            "Your question is too long. Please keep it under 2000 characters."
        )
        return redirect("email_agent:email_assistant")

    # Retrieve an existing conversation or create a new one.
    if conversation_id:

        conversation = get_object_or_404(
            AssistantConversation,
            id=conversation_id,
            user=request.user
        )

    else:

        conversation = AssistantConversation.objects.create(
            user=request.user,
            title=question[:60]
        )

    # Save the user's question.
    user_message = AssistantMessage.objects.create(
        conversation=conversation,
        role="USER",
        content=question
    )

    try:

        # Retrieve relevant inbox emails.
        email_context, related_emails = retrieve_email_context(
            request.user,
            question
        )

        # Retrieve previous conversation messages.
        previous_messages = conversation.messages.exclude(
            id=user_message.id
        ).order_by("-created_at")[:8]

        previous_messages = list(
            reversed(previous_messages)
        )

        history_parts = []

        for message in previous_messages:

            history_parts.append(
                f"{message.role}: {message.content[:1500]}"
            )

        conversation_history = "\n\n".join(
            history_parts
        )

        # Generate answer using Ollama.
        answer = ask_email_assistant(
            question=question,
            email_context=email_context,
            conversation_history=conversation_history
        )

        # Save the assistant response.
        assistant_message = AssistantMessage.objects.create(
            conversation=conversation,
            role="ASSISTANT",
            content=answer
        )

        # Link the emails used to generate the answer.
        assistant_message.related_emails.set(
            related_emails
        )

        # Update conversation activity.
        conversation.save()

        return redirect(
            "email_agent:email_assistant_conversation",
            conversation_id=conversation.id
        )

    except Exception:
        import traceback

        traceback.print_exc()

        messages.error(
            request,
            "The AI assistant encountered an error. Check the Django terminal."
    )

        return redirect(
            "email_agent:email_assistant_conversation",
            conversation_id=conversation.id
        )
# =====================================================
# AI EMAIL DRAFT GENERATOR
# =====================================================

@login_required(login_url="login")
def email_draft_generator(request):

    generated_subject = ""
    generated_body = ""
    selected_tone = "Professional"
    instructions = ""

    if request.method == "POST":

        instructions = request.POST.get(
            "instructions", ""
        ).strip()

        selected_tone = request.POST.get(
            "tone", "Professional"
        )

        allowed_tones = [
            "Professional",
            "Formal",
            "Friendly",
            "Apologetic"
        ]

        if selected_tone not in allowed_tones:
            selected_tone = "Professional"

        if not instructions:

            messages.error(
                request,
                "Please describe the email you want to generate."
            )

        elif len(instructions) > 3000:

            messages.error(
                request,
                "Instructions must be under 3000 characters."
            )

        else:

            try:

                result = generate_email_draft_with_ollama(
                    instructions=instructions,
                    tone=selected_tone
                )

                generated_subject = result["subject"]
                generated_body = result["body"]

                messages.success(
                    request,
                    "Your email draft has been generated successfully."
                )

            except Exception:

                logging.exception(
                    "Email draft generation failed."
                )

                messages.error(
                    request,
                    "Unable to generate the email draft. Check whether Ollama is running."
                )

    context = {
        "instructions": instructions,
        "selected_tone": selected_tone,
        "generated_subject": generated_subject,
        "generated_body": generated_body,
    }

    return render(
        request,
        "email_agent/email_draft_generator.html",
        context
    )