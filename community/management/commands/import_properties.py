import csv

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from community.models import Property, normalize_house_number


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

        created = skipped = 0
        with transaction.atomic():
            for line, row in enumerate(rows, start=2):
                house_number = normalize_house_number(row["house_number"] or "")
                street = " ".join((row["street"] or "").split())
                if not house_number or not street:
                    raise CommandError(f"Line {line}: house_number and street are required.")
                parcel_id = (row.get("parcel_id") or "").strip() or None
                existing = Property.objects.filter(house_number=house_number, street__iexact=street).first()
                if existing:
                    if parcel_id and not existing.parcel_id:
                        existing.parcel_id = parcel_id
                        existing.save(update_fields=["parcel_id"])
                    skipped += 1
                    continue
                Property.objects.create(
                    house_number=house_number,
                    street=street,
                    lot=(row.get("lot") or "").strip(),
                    parcel_id=parcel_id,
                    notes=(row.get("notes") or "").strip(),
                )
                created += 1
        self.stdout.write(self.style.SUCCESS(f"Created {created} properties; skipped {skipped} already on file."))
