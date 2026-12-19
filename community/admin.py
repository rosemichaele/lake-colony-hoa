import markdown
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin import helpers
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.urls import path, reverse
from django.utils import timezone
from django.utils.safestring import mark_safe

from . import county
from .models import Document, Event, HomePage, Property, Reply, Resident, Topic, generate_signup_code
from .property_import import (
    CONFLICT,
    CREATE,
    FILL_PARCEL,
    ON_FILE,
    ImportChangedError,
    apply_import,
    plan_import,
)
from .throttle import ThrottledAuthenticationMixin


class AdminLoginForm(ThrottledAuthenticationMixin, AdminAuthenticationForm):
    """Django admin sign-in form with failed-attempt limits."""


admin.site.site_header = "Lake Colony HOA administration"
admin.site.site_title = "Lake Colony HOA"
admin.site.login_form = AdminLoginForm

User = get_user_model()

# The county rows, and what the review planned for each, are carried from the review page to the import in a signed form
# field, so the board imports exactly what it reviewed. The signature stops them being altered in between; they expire
# after an hour.
COUNTY_ROWS_SALT = "community.property.county-import"
COUNTY_ROWS_MAX_AGE = 60 * 60


@admin.register(HomePage)
class HomePageAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        """Allow creating a homepage record only when none exists yet."""
        return super().has_add_permission(request) and not HomePage.objects.exists()

    def has_delete_permission(self, request, obj=None):
        """Prevent deleting the singleton homepage record from admin."""
        return False


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ("title", "date", "start_time", "location", "is_published")
    list_filter = ("is_published", "date")
    search_fields = ("title", "location", "description")


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ("title", "is_published", "updated_at")
    list_filter = ("is_published",)
    search_fields = ("title", "description")


@admin.action(description="Hide selected items from residents")
def hide_items(modeladmin, request, queryset):
    """Mark selected topics or replies as hidden from residents."""
    queryset.update(is_hidden=True)


@admin.action(description="Show selected items to residents")
def show_items(modeladmin, request, queryset):
    """Restore visibility of selected topics or replies to residents."""
    queryset.update(is_hidden=False)


@admin.register(Topic)
class TopicAdmin(admin.ModelAdmin):
    list_display = ("title", "author", "created_at", "is_hidden", "is_locked")
    list_filter = ("is_hidden", "is_locked")
    search_fields = ("title", "body", "author__username")
    actions = (hide_items, show_items)


@admin.register(Reply)
class ReplyAdmin(admin.ModelAdmin):
    list_display = ("topic", "author", "created_at", "is_hidden")
    list_filter = ("is_hidden",)
    search_fields = ("body", "topic__title", "author__username")
    actions = (hide_items, show_items)


class ResidentInline(admin.TabularInline):
    model = Resident
    extra = 0
    autocomplete_fields = ("user",)
    fields = ("user", "role", "created_at", "moved_out_at")
    readonly_fields = ("created_at",)


def assign_new_signup_code(prop):
    """Give a property a fresh signup code, retrying on the rare collision.

    Returns:
        True if a new code was saved, False if every attempt collided with an existing code.
    """
    for _ in range(5):
        prop.signup_code = generate_signup_code()
        try:
            with transaction.atomic():
                prop.save(update_fields=["signup_code"])
        except IntegrityError:
            continue
        return True
    return False


def signup_letters_response(request, properties, notices=()):
    """Render the printable signup letters page for the active properties among those given."""
    return render(
        request,
        "admin/community/property/signup_letters.html",
        {
            "properties": [prop for prop in properties if prop.is_active],
            "signup_url": request.build_absolute_uri(reverse("signup")),
            "notices": notices,
        },
    )


@admin.action(description="Generate new signup codes for selected properties", permissions=["change"])
def regenerate_signup_codes(modeladmin, request, queryset):
    """Replace the signup code of each selected property so any previously shared code stops working."""
    updated, failed = 0, []
    for prop in queryset:
        if assign_new_signup_code(prop):
            updated += 1
        else:
            failed.append(str(prop))
    if updated:
        modeladmin.message_user(request, f"Generated new signup codes for {updated} properties.", messages.SUCCESS)
    if failed:
        modeladmin.message_user(
            request, f"Could not generate new codes for: {', '.join(failed)}. Try again.", messages.ERROR
        )


@admin.action(description="Print signup letters for selected properties")
def print_signup_letters(modeladmin, request, queryset):
    """Render a printable page with one signup letter per selected active property."""
    return signup_letters_response(request, queryset)


@admin.action(description="Move out: deactivate current residents and issue new codes", permissions=["change"])
def move_out(modeladmin, request, queryset):
    """Handle a change of household: retire its residents, replace the code, and print a new letter.

    The first submission shows a confirmation page listing the residents who will be moved out. On confirmation,
    every resident without a moved-out date is marked moved out and, if still active, deactivated. Staff accounts
    (including the admin doing this) are only marked moved out, so nobody loses admin access by accident.
    """

    def residents_of(properties):
        """Return the residents of the given properties who have not yet been marked moved out."""
        residents = Resident.objects.filter(property__in=properties, moved_out_at__isnull=True)
        return list(residents.select_related("user", "property"))

    if request.POST.get("confirm") != "yes":
        properties = list(queryset)
        return render(
            request,
            "admin/community/property/move_out_confirmation.html",
            {
                **modeladmin.admin_site.each_context(request),
                "title": "Move out households",
                "opts": modeladmin.model._meta,
                "properties": properties,
                "residents": residents_of(properties),
                "action_checkbox_name": helpers.ACTION_CHECKBOX_NAME,
            },
        )

    now = timezone.now()
    deactivated, kept_active = 0, []
    with transaction.atomic():
        # Lock the properties first, as signup does, and read their residents inside the same transaction so an
        # account created just before the move-out is included rather than left active with the old code.
        properties = list(Property.objects.select_for_update().filter(pk__in=queryset.values("pk")))
        for resident in residents_of(properties):
            resident.moved_out_at = now
            resident.save(update_fields=["moved_out_at"])
            user = resident.user
            if not user.is_active:
                continue
            if user.is_staff or user.is_superuser or user.pk == request.user.pk:
                kept_active.append(user.get_username())
                continue
            user.is_active = False
            user.save(update_fields=["is_active"])
            deactivated += 1
        failed = [str(prop) for prop in properties if not assign_new_signup_code(prop)]

    notices = [
        f"Moved out {len(properties)} household{'s' if len(properties) != 1 else ''}: "
        f"deactivated {deactivated} account{'s' if deactivated != 1 else ''} and issued new codes."
    ]
    if kept_active:
        notices.append(
            f"Staff accounts were marked moved out but left active: {', '.join(kept_active)}. "
            "Deactivate them in Users if they no longer need admin access."
        )
    if failed:
        notices.append(f"Could not generate new codes for: {', '.join(failed)}. Use Generate new signup codes.")
    return signup_letters_response(request, [prop for prop in properties if str(prop) not in failed], notices)


def review_key(entry):
    """Return what a planned import row does, to which property and with which values, to check against the review.

    The values matter as well as the action: planning can give a new home the parcel ID of a later row, and a change
    to that must invalidate the review too.
    """
    return [entry.action, entry.existing.pk if entry.existing is not None else None, entry.row]


@admin.register(Property)
class PropertyAdmin(admin.ModelAdmin):
    list_display = ("__str__", "lot", "parcel_id", "account_count", "is_active", "formatted_signup_code")
    list_filter = ("is_active", "street")
    search_fields = (
        "house_number",
        "street",
        "lot",
        "parcel_id",
        "residents__user__username",
        "residents__user__last_name",
    )
    readonly_fields = ("formatted_signup_code",)
    fields = ("house_number", "street", "lot", "parcel_id", "is_active", "formatted_signup_code", "notes")
    inlines = (ResidentInline,)
    actions = (print_signup_letters, move_out, regenerate_signup_codes)

    def get_urls(self):
        """Add the board's guide to managing properties and residents ahead of the default property URLs."""
        guide = path("guide/", self.admin_site.admin_view(self.guide_view), name="community_property_guide")
        county_import = path(
            "county/", self.admin_site.admin_view(self.county_import_view), name="community_property_county_import"
        )
        return [guide, county_import, *super().get_urls()]

    def can_import_from_county(self, request):
        """Return whether the user may check the county records and import from them: both add and change."""
        return self.has_add_permission(request) and self.has_change_permission(request)

    def changelist_view(self, request, extra_context=None):
        """Show the property list, with the county check link only for staff who can use it."""
        extra_context = {**(extra_context or {}), "can_import_from_county": self.can_import_from_county(request)}
        return super().changelist_view(request, extra_context)

    def county_import_view(self, request):
        """Show the county's Lake Colony parcels next to the properties on file, then import the ones selected.

        A GET fetches the county's records and shows what importing them would do: new homes, missing parcel IDs to
        fill in, conflicts to check by hand, and homes on file that the county doesn't list. Nothing changes until the
        board posts the form, which imports only the rows it left selected. Selected rows that are now already on file,
        such as when an old form is posted again after a partial import, are skipped. If what any other selected row
        would do has changed since the review, for example because someone edited the property it fills in, or a
        concurrent change gets there first, nothing is imported and the board is shown a fresh review.
        """
        if not self.can_import_from_county(request):
            raise PermissionDenied
        changelist_url = reverse("admin:community_property_changelist")

        if request.method == "POST":
            try:
                review = signing.loads(request.POST.get("rows", ""), salt=COUNTY_ROWS_SALT, max_age=COUNTY_ROWS_MAX_AGE)
            except signing.BadSignature:
                self.message_user(
                    request,
                    "That review expired, so here are the county records again. Nothing was imported.",
                    messages.WARNING,
                )
                return redirect(request.path)
            selected = {int(index) for index in request.POST.getlist("selected") if index.isdigit()}
            try:
                with transaction.atomic():
                    planned = plan_import(review["rows"])
                    reviewed = review["plan"]
                    selected_rows = [entry for entry in planned if entry.index in selected]
                    # A selected row now on file needs nothing doing, so it doesn't block the rest.
                    if any(
                        entry.action != ON_FILE and review_key(entry) != reviewed[entry.index]
                        for entry in selected_rows
                    ):
                        raise ImportChangedError("Properties changed after that review.")
                    created, filled = apply_import(planned, selected)
            except ImportChangedError:
                self.message_user(
                    request,
                    "Properties changed after that review, so here are the county records again. Nothing was imported.",
                    messages.WARNING,
                )
                return redirect(request.path)
            message = f"Imported from Cobb County: created {created} properties and filled in {filled} parcel IDs."
            already = sum(
                1 for entry in selected_rows if entry.action == ON_FILE and reviewed[entry.index][0] != ON_FILE
            )
            if already:
                message += f" Skipped {already} already imported."
            self.message_user(request, message, messages.SUCCESS)
            return redirect(changelist_url)

        try:
            rows = county.county_rows()
        except county.CountyDataError as exc:
            self.message_user(request, f"{exc} Try again later.", messages.ERROR)
            return redirect(changelist_url)
        planned = plan_import(rows)
        # Homes a row refers to are in the county's list, even when the row is a conflict between two of them.
        matched = {prop.pk for entry in planned for prop in (entry.existing, entry.also) if prop is not None}
        return render(
            request,
            "admin/community/property/county_import.html",
            {
                **self.admin_site.each_context(request),
                "title": "Check Cobb County records",
                "opts": self.model._meta,
                "county_count": len(rows),
                "new_rows": [entry for entry in planned if entry.action == CREATE],
                "fill_rows": [entry for entry in planned if entry.action == FILL_PARCEL],
                "conflict_rows": [entry for entry in planned if entry.action == CONFLICT],
                "on_file_count": sum(1 for entry in planned if entry.action == ON_FILE),
                "not_in_county": Property.objects.exclude(pk__in=matched),
                "signed_rows": signing.dumps(
                    {"rows": rows, "plan": [review_key(entry) for entry in planned]},
                    salt=COUNTY_ROWS_SALT,
                    compress=True,
                ),
            },
        )

    def guide_view(self, request):
        """Render docs/managing-residents.md, the single source of the board's guide, inside the admin site."""
        text = (settings.BASE_DIR / "docs" / "managing-residents.md").read_text(encoding="utf-8")
        return render(
            request,
            "admin/community/property/guide.html",
            {
                **self.admin_site.each_context(request),
                "title": "How to manage residents",
                "opts": self.model._meta,
                # The guide is a trusted file from the repository, not user input, so its HTML is not escaped.
                "guide_html": mark_safe(markdown.markdown(text, extensions=["tables", "fenced_code", "toc"])),
            },
        )

    def get_queryset(self, request):
        """Annotate each property with its number of current resident accounts."""
        current = Q(residents__moved_out_at__isnull=True, residents__user__is_active=True)
        return super().get_queryset(request).annotate(account_count=Count("residents", filter=current))

    @admin.display(description="Current accounts", ordering="account_count")
    def account_count(self, obj):
        """Return how many current resident accounts are linked to the property."""
        return obj.account_count

    @admin.display(description="Signup code")
    def formatted_signup_code(self, obj):
        """Return the property's signup code formatted for reading aloud or printing."""
        return obj.formatted_signup_code if obj.pk else "Generated when saved"


class UserResidentInline(admin.StackedInline):
    model = Resident
    can_delete = False
    autocomplete_fields = ("property",)
    fields = ("property", "role", "moved_out_at")


class ResidentUserAdmin(UserAdmin):
    inlines = (*UserAdmin.inlines, UserResidentInline)
    list_display = (*UserAdmin.list_display, "property")
    list_select_related = ("resident__property",)
    search_fields = (*UserAdmin.search_fields, "resident__property__street", "resident__property__house_number")

    @admin.display(description="Property", ordering="resident__property")
    def property(self, obj):
        """Return the property linked to the user, if any."""
        resident = getattr(obj, "resident", None)
        return resident.property if resident else "—"


admin.site.unregister(User)
admin.site.register(User, ResidentUserAdmin)
