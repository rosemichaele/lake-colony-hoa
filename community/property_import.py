"""Plan and apply imports of neighborhood properties from address rows.

A row is a dict with ``house_number`` and ``street`` and optional ``lot``, ``parcel_id`` and ``notes``, as read from
a CSV or converted from Cobb County's parcel records. Planning compares the rows with the properties on file without
changing anything, so the board can review an import before it is applied.
"""

from dataclasses import dataclass

from django.db import transaction

from .models import Property, normalize_house_number

CREATE = "create"
FILL_PARCEL = "fill_parcel"
ON_FILE = "on_file"
CONFLICT = "conflict"


def clean_row(row):
    """Return a row's values in the forms they are stored in, with every column present."""
    return {
        "house_number": normalize_house_number(row.get("house_number") or ""),
        "street": " ".join((row.get("street") or "").split()),
        "lot": (row.get("lot") or "").strip(),
        "parcel_id": (row.get("parcel_id") or "").strip(),
        "notes": (row.get("notes") or "").strip(),
    }


def parcel_key(parcel_id):
    """Return a parcel ID reduced to its letters and digits, so differently punctuated IDs compare equal."""
    return "".join(char for char in parcel_id or "" if char.isalnum()).upper()


@dataclass
class PlannedRow:
    """One import row and what importing it would do."""

    index: int
    row: dict
    action: str
    existing: Property | None = None
    detail: str = ""

    @property
    def address(self):
        """Return the row's address as it would be shown for a property."""
        return f"{self.row['house_number']} {self.row['street']}"


def plan_import(rows):
    """Work out what importing the rows would do, without changing anything.

    A row is matched to a property on file by address (ignoring capitalization) or by parcel ID. Unmatched rows are
    created; a matched property missing its parcel ID gets the row's. A row whose address and parcel ID point at
    different properties, or whose parcel ID differs from the one on file, is a conflict and is never applied.

    Args:
        rows: Dicts with ``house_number`` and ``street`` and optional ``lot``, ``parcel_id`` and ``notes``.

    Returns:
        A list of PlannedRow, one per row and in the same order.
    """
    properties = list(Property.objects.all())
    by_address = {(prop.house_number, prop.street.lower()): prop for prop in properties}
    by_parcel = {parcel_key(prop.parcel_id): prop for prop in properties if prop.parcel_id}
    pending_addresses, pending_parcels = set(), set()
    planned = []
    for index, raw in enumerate(rows):
        row = clean_row(raw)
        address = (row["house_number"], row["street"].lower())
        key = parcel_key(row["parcel_id"])
        existing = by_address.get(address)
        parcel_match = by_parcel.get(key) if key else None

        if address in pending_addresses or (key and key in pending_parcels):
            planned.append(PlannedRow(index, row, ON_FILE, detail="Listed earlier in this import."))
        elif existing is None and parcel_match is None:
            planned.append(PlannedRow(index, row, CREATE))
            pending_addresses.add(address)
            if key:
                pending_parcels.add(key)
        elif existing is None:
            detail = f"Parcel {row['parcel_id']} is on file as {parcel_match}."
            planned.append(PlannedRow(index, row, CONFLICT, parcel_match, detail))
        elif parcel_match is not None and parcel_match.pk != existing.pk:
            detail = f"Parcel {row['parcel_id']} is on file as {parcel_match}."
            planned.append(PlannedRow(index, row, CONFLICT, existing, detail))
        elif key and not existing.parcel_id:
            planned.append(PlannedRow(index, row, FILL_PARCEL, existing))
            pending_parcels.add(key)
        elif key and parcel_key(existing.parcel_id) != key:
            detail = f"On file with parcel {existing.parcel_id}, but this import lists {row['parcel_id']}."
            planned.append(PlannedRow(index, row, CONFLICT, existing, detail))
        else:
            planned.append(PlannedRow(index, row, ON_FILE, existing))
    return planned


def apply_import(planned, selected=None):
    """Create the new properties and fill in the missing parcel IDs from a plan.

    Args:
        planned: PlannedRow list from plan_import, made in the same transaction as this call.
        selected: Row indexes to apply, or None to apply every row that can be applied.

    Returns:
        A ``(created, filled)`` tuple counting properties created and parcel IDs filled in.
    """
    created = filled = 0
    with transaction.atomic():
        for entry in planned:
            if selected is not None and entry.index not in selected:
                continue
            row = entry.row
            if entry.action == CREATE:
                Property.objects.create(
                    house_number=row["house_number"],
                    street=row["street"],
                    lot=row["lot"],
                    parcel_id=row["parcel_id"] or None,
                    notes=row["notes"],
                )
                created += 1
            elif entry.action == FILL_PARCEL:
                entry.existing.parcel_id = row["parcel_id"]
                entry.existing.save(update_fields=["parcel_id"])
                filled += 1
    return created, filled
