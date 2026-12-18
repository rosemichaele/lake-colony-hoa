from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm
from django.db import transaction
from django.utils.crypto import constant_time_compare

from .models import (
    MAX_ACCOUNTS_PER_PROPERTY,
    Property,
    Reply,
    Resident,
    Topic,
    normalize_house_number,
    normalize_signup_code,
)


class TopicForm(forms.ModelForm):
    class Meta:
        model = Topic
        fields = ["title", "body"]
        labels = {"body": "Message"}
        widgets = {"body": forms.Textarea(attrs={"rows": 6})}


class ReplyForm(forms.ModelForm):
    class Meta:
        model = Reply
        fields = ["body"]
        labels = {"body": "Your reply"}
        widgets = {"body": forms.Textarea(attrs={"rows": 4})}


class ResidentSignupForm(UserCreationForm):
    """Create a resident account for a household that has its address and signup code."""

    ADDRESS_MISMATCH = "That address and household code don't match our records. Check your letter or contact the HOA."
    PROPERTY_FULL = "This address already has the maximum number of accounts. Contact the HOA for help."
    EMAIL_TAKEN = "An account already uses this email address. Sign in instead, or contact the HOA for help."

    house_number = forms.CharField(max_length=10, label="House number")
    street = forms.ChoiceField(label="Street")
    signup_code = forms.CharField(
        max_length=20,
        label="Household code",
        help_text="The code from the signup letter the HOA sent to your address.",
        widget=forms.TextInput(attrs={"autocomplete": "off", "autocapitalize": "characters", "spellcheck": "false"}),
    )
    role = forms.ChoiceField(choices=Resident.Role.choices, label="I am a")

    class Meta(UserCreationForm.Meta):
        fields = ("first_name", "last_name", "email", "username")

    field_order = [
        "house_number",
        "street",
        "signup_code",
        "role",
        "first_name",
        "last_name",
        "email",
        "username",
        "password1",
        "password2",
    ]

    def __init__(self, *args, **kwargs):
        """Require names and offer only streets that have active properties."""
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True
        self.fields["last_name"].required = True
        self.fields["email"].required = True
        self.fields["email"].help_text = "The HOA will use this to contact you about your account."
        streets = Property.objects.filter(is_active=True).values_list("street", flat=True).distinct().order_by("street")
        self.fields["street"].choices = [("", "Choose your street"), *((street, street) for street in streets)]
        self.property = None

    def clean(self):
        """Match the address and household code to one active property with room for another account."""
        cleaned_data = super().clean()
        house_number = cleaned_data.get("house_number")
        street = cleaned_data.get("street")
        code = cleaned_data.get("signup_code")
        if not (house_number and street and code):
            return cleaned_data

        prop = Property.objects.filter(
            is_active=True,
            street__iexact=street,
            house_number=normalize_house_number(house_number),
        ).first()
        # Compare in constant time and give one message either way, so the form does not reveal which addresses exist.
        if prop is None or not constant_time_compare(prop.signup_code, normalize_signup_code(code)):
            raise forms.ValidationError(self.ADDRESS_MISMATCH, code="address_mismatch")
        if prop.residents.current().count() >= MAX_ACCOUNTS_PER_PROPERTY:
            raise forms.ValidationError(self.PROPERTY_FULL, code="property_full")
        # Checked only once the address and code match, so outsiders cannot use the form to probe for accounts.
        email = cleaned_data.get("email")
        if email and self.email_in_use(email):
            self.add_error("email", forms.ValidationError(self.EMAIL_TAKEN, code="email_taken"))
            return cleaned_data
        self.property = prop
        return cleaned_data

    def clean_email(self):
        """Return the email address with its domain lowercased."""
        return get_user_model().objects.normalize_email(self.cleaned_data["email"])

    @staticmethod
    def email_in_use(email):
        """Return whether any account already has this email address, ignoring case."""
        return get_user_model().objects.filter(email__iexact=email).exists()

    def save(self, commit=True):
        """Create the user and link it to the matched property, rechecking the property under a lock.

        Validation ran outside any transaction, so since then the property may have been deactivated or filled, its
        code replaced, or the email address taken. The recheck runs in the same transaction as the insert (SQLite
        takes its write lock at BEGIN; other databases lock the property row), so a concurrent signup or code change
        cannot slip past it.

        Returns:
            The new user, or None after recording a form error if the property, code or email can no longer be used.
        """
        if not commit:
            raise ValueError("ResidentSignupForm always saves; commit=False is not supported.")
        with transaction.atomic():
            prop = Property.objects.select_for_update().filter(pk=self.property.pk, is_active=True).first()
            code = normalize_signup_code(self.cleaned_data["signup_code"])
            if prop is None or not constant_time_compare(prop.signup_code, code):
                self.add_error(None, forms.ValidationError(self.ADDRESS_MISMATCH, code="address_mismatch"))
                return None
            if prop.residents.current().count() >= MAX_ACCOUNTS_PER_PROPERTY:
                self.add_error(None, forms.ValidationError(self.PROPERTY_FULL, code="property_full"))
                return None
            if self.email_in_use(self.cleaned_data["email"]):
                self.add_error("email", forms.ValidationError(self.EMAIL_TAKEN, code="email_taken"))
                return None
            user = super().save()
            Resident.objects.create(user=user, property=prop, role=self.cleaned_data["role"])
        return user
