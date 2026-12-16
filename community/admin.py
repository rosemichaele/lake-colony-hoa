from django.contrib import admin

from .models import Document, Event, HomePage, Reply, Topic

admin.site.site_header = "Lake Colony HOA administration"
admin.site.site_title = "Lake Colony HOA"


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
