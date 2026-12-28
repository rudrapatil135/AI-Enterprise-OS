
from django.urls import path
from . import views

urlpatterns = [
    path("", views.upload_page, name="upload_page"),

    # Document upload
    path("upload/", views.upload_document, name="upload_document"),

    # AI document features
    path("summary/", views.generate_document_summary, name="generate_document_summary"),
    path("key-points/", views.extract_key_points, name="extract_key_points"),
    path("important-dates/", views.extract_important_dates, name="extract_important_dates"),
    path("custom-analysis/", views.custom_document_analysis, name="custom_document_analysis"),
    path("ask/", views.ask_document_question, name="ask_document_question"),

    # Document management
    path("history/", views.document_history, name="document_history"),
    path("detail/<int:document_id>/", views.document_detail, name="document_detail"),
    path("delete/<int:document_id>/", views.delete_document, name="delete_document"),
]
