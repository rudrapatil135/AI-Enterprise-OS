from django.contrib import admin
from .models import Email


@admin.register(Email)
class EmailAdmin(admin.ModelAdmin):

    list_display = (
        'subject',
        'sender',
        'priority',
        'category',
        'is_read',
        'received_at',
    )

    list_filter = (
        'priority',
        'category',
        'is_read',
    )

    search_fields = (
        'subject',
        'sender',
        'body',
    )