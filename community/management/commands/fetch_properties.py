import csv
import sys

from django.core.management.base import BaseCommand, CommandError

from community.county import CSV_COLUMNS, CountyDataError, county_rows


class Command(BaseCommand):
    help = (
        "Fetch Lake Colony's parcels from Cobb County's public records and write them as a CSV for import_properties."
    )

    def add_arguments(self, parser):
        """Accept the path to write the CSV to, or - for standard output."""
        parser.add_argument("csv_path", nargs="?", default="-", help="Where to write the CSV (default: stdout).")

    def handle(self, *args, csv_path, **options):
        """Fetch the county's parcels and write one CSV row per home."""
        try:
            rows = county_rows()
        except CountyDataError as exc:
            raise CommandError(str(exc)) from exc

        if csv_path == "-":
            self.write_csv(self.stdout, rows)
            summary_stream = sys.stderr
        else:
            try:
                with open(csv_path, "w", newline="", encoding="utf-8") as file:
                    self.write_csv(file, rows)
            except OSError as exc:
                raise CommandError(f"Could not write {csv_path}: {exc}") from exc
            summary_stream = self.stdout
        flagged = sum(1 for row in rows if row["notes"])
        summary_stream.write(f"Fetched {len(rows)} properties from Cobb County; {flagged} have notes to review.\n")

    def write_csv(self, stream, rows):
        """Write the rows to a stream as CSV with a header line."""
        writer = csv.DictWriter(stream, fieldnames=CSV_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
