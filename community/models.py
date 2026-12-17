import secrets
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.validators import FileExtensionValidator
from django.db import models
from django.db.models.functions import Lower

from .storage import PrivateDocumentStorage

# Unambiguous characters only: no 0/O or 1/I/L, so codes read cleanly off a printed letter.
SIGNUP_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
SIGNUP_CODE_LENGTH = 8
MAX_ACCOUNTS_PER_PROPERTY = 6


def document_upload_path(instance, filename):
    """Return a randomized filename preserving the original lowercase extension."""
    return uuid4().hex + Path(filename).suffix.lower()


def generate_signup_code():
    """Return a new random household signup code."""
    return "".join(secrets.choice(SIGNUP_CODE_ALPHABET) for _ in range(SIGNUP_CODE_LENGTH))


def normalize_signup_code(code):
    """Return a signup code uppercased with spaces and dashes removed."""
    return "".join(code.split()).replace("-", "").upper()


def normalize_house_number(house_number):
    """Return a house number with surrounding and inner whitespace removed, uppercased."""
    return "".join(house_number.split()).upper()


class Property(models.Model):
    house_number = models.CharField(max_length=10)
    street = models.CharField(max_length=100)
    lot = models.CharField(max_length=20, blank=True)
    parcel_id = models.CharField(
        "parcel ID", max_length=30, unique=True, null=True, blank=True, help_text="Cobb County tax parcel ID."
    )
    signup_code = models.CharField(
        max_length=SIGNUP_CODE_LENGTH,
        unique=True,
        default=generate_signup_code,
        help_text="Give this code only to the household at this address. Regenerate it if it is shared further.",
    )
    is_active = models.BooleanField(
        default=True, help_text="Inactive properties cannot be used to create new accounts."
    )
    notes = models.TextField(blank=True)

    class Meta:
        verbose_name_plural = "properties"
        ordering = ["street", "house_number"]
        constraints = [
            models.UniqueConstraint(
                Lower("street"),
                "house_number",
                name="unique_property_address",
                violation_error_message="A property with this address already exists.",
            ),
        ]

    def __str__(self):
        return f"{self.house_number} {self.street}"

    def save(self, *args, **kwargs):
        """Normalize the address and signup code before saving."""
        self.normalize()
        super().save(*args, **kwargs)

    def clean(self):
        """Normalize before validation, so uniqueness checks see the address that will actually be saved."""
        super().clean()
        self.normalize()

    def normalize(self):
        """Tidy the address, signup code and parcel ID into their stored forms."""
        self.house_number = normalize_house_number(self.house_number)
        self.street = " ".join(self.street.split())
        self.signup_code = normalize_signup_code(self.signup_code)
        # A blank parcel ID must be NULL, not "", or a second property without one breaks the unique constraint.
        self.parcel_id = (self.parcel_id or "").strip() or None

    @property
    def formatted_signup_code(self):
        """Return the signup code split into two halves for easier reading."""
        half = len(self.signup_code) // 2
        return f"{self.signup_code[:half]}-{self.signup_code[half:]}"


class ResidentQuerySet(models.QuerySet):
    def current(self):
        """Return residents who still live at their property and whose accounts are active."""
        return self.filter(moved_out_at__isnull=True, user__is_active=True)


class Resident(models.Model):
    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        TENANT = "tenant", "Tenant"
        HOUSEHOLD = "household", "Household member"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="resident")
    property = models.ForeignKey(Property, on_delete=models.PROTECT, related_name="residents")
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.OWNER)
    created_at = models.DateTimeField(auto_now_add=True)
    moved_out_at = models.DateTimeField(
        "moved out", null=True, blank=True, help_text="Set when the household leaves; clear it to restore the link."
    )

    objects = ResidentQuerySet.as_manager()

    class Meta:
        ordering = ["property", "user__last_name", "user__first_name"]

    def __str__(self):
        return f"{self.user.get_full_name() or self.user.get_username()} ({self.property})"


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
    edited_at = models.DateTimeField(blank=True, null=True)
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
    edited_at = models.DateTimeField(blank=True, null=True)
    is_hidden = models.BooleanField(default=False)

    class Meta:
        ordering = ["created_at", "pk"]
        verbose_name_plural = "replies"

    def __str__(self):
        return f"Reply to {self.topic}"
