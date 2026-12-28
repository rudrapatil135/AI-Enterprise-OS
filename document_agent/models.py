
from django.conf import settings
from django.db import models


class Document(models.Model):

    FILE_TYPES = [
        ("PDF", "PDF"),
        ("DOCX", "DOCX"),
        ("TXT", "TXT"),
    ]

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="documents"
    )

    title = models.CharField(max_length=255)

    file = models.FileField(upload_to="documents/")

    file_type = models.CharField(
        max_length=10,
        choices=FILE_TYPES
    )

    extracted_text = models.TextField(blank=True)

    summary = models.TextField(blank=True)

    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title


class DocumentAnalysis(models.Model):

    ANALYSIS_TYPES = [
        ("SUMMARY", "Summary"),
        ("KEY_POINTS", "Key Points"),
        ("IMPORTANT_DATES", "Important Dates"),
        ("CUSTOM_ANALYSIS", "Custom Analysis"),
        ("ASK_AI", "Ask AI"),
    ]

    document = models.ForeignKey(
        Document,
        on_delete=models.CASCADE,
        related_name="analyses"
    )

    analysis_type = models.CharField(
        max_length=30,
        choices=ANALYSIS_TYPES
    )

    instruction = models.TextField(blank=True)

    response = models.TextField()

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.document.title} - {self.get_analysis_type_display()}"
