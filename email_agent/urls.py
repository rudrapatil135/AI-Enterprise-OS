
from django.urls import path
from . import views

app_name = "email_agent"

urlpatterns = [
    path("gmail/connect/", views.connect_gmail, name="gmail_connect"),
    path("gmail/callback/", views.gmail_callback, name="gmail_callback"),
    path("gmail/fetch/", views.fetch_gmail_emails, name="gmail_fetch"),
    path("inbox/", views.email_inbox, name="email_inbox"),
    path("workspace/", views.email_workspace, name="email_workspace"),
    path("email/<int:email_id>/", views.email_detail, name="email_detail"),

    path(
        "email/<int:email_id>/summarize/",
        views.generate_email_summary,
        name="generate_email_summary"
    ),
    path(
        "email/<int:email_id>/summarize/",
        views.generate_email_summary,
        name="generate_email_summary"
),
]
