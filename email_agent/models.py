
from django.conf import settings
from django.db import models


class Email(models.Model):

    PRIORITY_CHOICES = [
        ('URGENT', 'Urgent'),
        ('IMPORTANT', 'Important'),
        ('NORMAL', 'Normal'),
        ('LOW', 'Low'),
    ]

    CATEGORY_CHOICES = [
        ('WORK', 'Work'),
        ('MEETING', 'Meeting'),
        ('HR', 'HR'),
        ('FINANCE', 'Finance'),
        ('PERSONAL', 'Personal'),
        ('PROMOTION', 'Promotion'),
        ('NEWSLETTER', 'Newsletter'),
        ('OTHER', 'Other'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='emails'
    )

    gmail_message_id = models.CharField(max_length=255, unique=True)
    thread_id = models.CharField(max_length=255, blank=True, null=True)
    sender = models.EmailField()
    recipient = models.EmailField(blank=True, null=True)
    subject = models.TextField(blank=True)
    body = models.TextField(blank=True)
    received_at = models.DateTimeField()
    is_read = models.BooleanField(default=False)

    priority = models.CharField(
        max_length=20,
        choices=PRIORITY_CHOICES,
        default='NORMAL'
    )

    category = models.CharField(
        max_length=20,
        choices=CATEGORY_CHOICES,
        default='OTHER'
    )

    summary = models.TextField(blank=True, null=True)
    action_items = models.TextField(blank=True, null=True)

    key_points = models.JSONField(default=list, blank=True)
    deadlines = models.JSONField(default=list, blank=True)
    suggested_next_steps = models.JSONField(default=list, blank=True)

    classification_reason = models.TextField(blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.subject or "(No Subject)"


class AssistantConversation(models.Model):

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='assistant_conversations'
    )

    title = models.CharField(
        max_length=255,
        default="New conversation"
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']

    def __str__(self):
        return self.title


class AssistantMessage(models.Model):

    ROLE_CHOICES = [
        ('USER', 'User'),
        ('ASSISTANT', 'Assistant'),
    ]

    conversation = models.ForeignKey(
        AssistantConversation,
        on_delete=models.CASCADE,
        related_name='messages'
    )

    role = models.CharField(
        max_length=20,
        choices=ROLE_CHOICES
    )

    content = models.TextField()

    related_emails = models.ManyToManyField(
        Email,
        blank=True,
        related_name='assistant_messages'
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f"{self.role}: {self.content[:50]}"
