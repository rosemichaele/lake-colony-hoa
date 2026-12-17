from django.contrib import admin, messages
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.shortcuts import render
from django.urls import reverse

from .models import Document, Event, HomePage, Property, Reply, Resident, Topic, generate_signup_code

admin.site.site_header = "Lake Colony HOA administration"
admin.site.site_title = "Lake Colony HOA"

User = get_user_model()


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
    fields = ("user", "role", "created_at")
    readonly_fields = ("created_at",)


@admin.action(description="Generate new signup codes for selected properties")
def regenerate_signup_codes(modeladmin, request, queryset):
    """Replace the signup code of each selected property so any previously shared code stops working."""
    updated, failed = 0, []
    for prop in queryset:
        for _ in range(5):
            prop.signup_code = generate_signup_code()
            try:
                with transaction.atomic():
                    prop.save(update_fields=["signup_code"])
            except IntegrityError:
                continue
            updated += 1
            break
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
    return render(
        request,
        "admin/community/property/signup_letters.html",
        {"properties": queryset.filter(is_active=True), "signup_url": request.build_absolute_uri(reverse("signup"))},
    )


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
    actions = (print_signup_letters, regenerate_signup_codes)

    def get_queryset(self, request):
        """Annotate each property with its number of linked resident accounts."""
        return super().get_queryset(request).annotate(account_count=Count("residents"))

    @admin.display(description="Accounts", ordering="account_count")
    def account_count(self, obj):
        """Return how many resident accounts are linked to the property."""
        return obj.account_count

    @admin.display(description="Signup code")
    def formatted_signup_code(self, obj):
        """Return the property's signup code formatted for reading aloud or printing."""
        return obj.formatted_signup_code if obj.pk else "Generated when saved"


class UserResidentInline(admin.StackedInline):
    model = Resident
    can_delete = False
    autocomplete_fields = ("property",)
    fields = ("property", "role")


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
