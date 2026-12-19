import csv

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from community.property_import import CONFLICT, ON_FILE, ImportChangedError, apply_import, clean_row, plan_import


class Command(BaseCommand):
    help = "Import addresses from a CSV with house_number and street columns; lot, parcel_id and notes are optional."

    def add_arguments(self, parser):
        """Accept the path of the CSV file to import."""
        parser.add_argument("csv_path")

    def handle(self, *args, csv_path, **options):
        """Create a property for each CSV row whose address is not already on file."""
        try:
            with open(csv_path, newline="", encoding="utf-8-sig") as file:
                rows = list(csv.DictReader(file))
        except OSError as exc:
            raise CommandError(f"Could not read {csv_path}: {exc}") from exc
        if rows and not {"house_number", "street"} <= rows[0].keys():
            raise CommandError("The CSV needs house_number and street columns.")
        for line, row in enumerate(rows, start=2):
            cleaned = clean_row(row)
            if not cleaned["house_number"] or not cleaned["street"]:
                raise CommandError(f"Line {line}: house_number and street are required.")

        try:
            with transaction.atomic():
                planned = plan_import(rows)
                created, filled = apply_import(planned)
        except ImportChangedError as exc:
            raise CommandError(f"{exc} Nothing was imported; run the import again.") from exc
        on_file = sum(1 for entry in planned if entry.action == ON_FILE)
        conflicts = sum(1 for entry in planned if entry.action == CONFLICT)
        self.stdout.write(
            self.style.SUCCESS(
                f"Created {created} properties; filled in {filled} parcel IDs; {on_file} already on file; "
                f"{conflicts} conflicts to check."
            )
        )
        for entry in planned:
            if entry.action == CONFLICT:
                self.stderr.write(self.style.WARNING(f"Line {entry.index + 2}, {entry.address}: {entry.detail}"))
