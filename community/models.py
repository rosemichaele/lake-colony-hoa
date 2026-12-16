from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.validators import FileExtensionValidator
from django.db import models

from .storage import PrivateDocumentStorage


def document_upload_path(instance, filename):
    """Return a randomized filename preserving the original lowercase extension."""
    return uuid4().hex + Path(filename).suffix.lower()


class HomePage(models.Model):
    heading = models.CharField(max_length=100)
    introduction = models.TextField()
    amenities = models.TextField()
    location = models.TextField()
    reminders = models.TextField()
    contact_email = models.EmailField()
    mailing_address = models.TextField()

    class Meta:
        verbose_name = "homepage"
        verbose_name_plural = "homepage"

    def __str__(self):
        return self.heading


class Event(models.Model):
    title = models.CharField(max_length=150)
    date = models.DateField()
    start_time = models.TimeField(blank=True, null=True, help_text="Eastern time. Leave blank for an all-day event.")
    location = models.CharField(max_length=150, blank=True)
    description = models.TextField(blank=True)
    is_published = models.BooleanField(default=False, help_text="Published events are visible to the public.")

    class Meta:
        ordering = [
            "date",
            models.F("start_time").asc(nulls_first=True),
            "title",
        ]

    def __str__(self):
        return self.title


class Document(models.Model):
    title = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    file = models.FileField(
        storage=PrivateDocumentStorage(),
        upload_to=document_upload_path,
        validators=[FileExtensionValidator(["pdf", "docx", "xlsx", "pptx", "txt", "csv"])],
    )
    is_published = models.BooleanField(default=False, help_text="Published files are available to active residents.")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["title", "pk"]

    def __str__(self):
        return self.title


class Topic(models.Model):
    title = models.CharField(max_length=150)
    body = models.TextField(max_length=5000)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    is_hidden = models.BooleanField(default=False)
    is_locked = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return self.title


class Reply(models.Model):
    topic = models.ForeignKey(Topic, on_delete=models.CASCADE, related_name="replies")
    body = models.TextField(max_length=5000)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    is_hidden = models.BooleanField(default=False)

    class Meta:
        ordering = ["created_at", "pk"]
        verbose_name_plural = "replies"

    def __str__(self):
        return f"Reply to {self.topic}"
