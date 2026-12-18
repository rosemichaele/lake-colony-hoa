from django.core.management.base import BaseCommand

from community.models import Document


class Command(BaseCommand):
    help = (
        "List private document files that no Document refers to (left behind by deletes and replacements made "
        "before files were cleaned up automatically). Pass --delete to remove them."
    )

    def add_arguments(self, parser):
        """Add the --delete option."""
        parser.add_argument("--delete", action="store_true", help="Delete the files instead of only listing them.")

    def handle(self, *args, delete=False, **options):
        """List, and optionally delete, stored files without a Document."""
        storage = Document._meta.get_field("file").storage
        if not storage.exists(""):
            self.stdout.write("No private documents directory; nothing to do.")
            return
        referenced = set(Document.objects.values_list("file", flat=True))
        _, files = storage.listdir("")
        orphaned = sorted(name for name in files if name not in referenced)
        for name in orphaned:
            if delete:
                storage.delete(name)
            self.stdout.write(f"{'Deleted' if delete else 'Orphaned'}: {name}")
        summary = f"{len(orphaned)} orphaned file(s)"
        if orphaned and not delete:
            summary += "; run again with --delete to remove them"
        self.stdout.write(summary + ".")
