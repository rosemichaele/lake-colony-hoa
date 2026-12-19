"""Plan and apply imports of neighborhood properties from address rows.

A row is a dict with ``house_number`` and ``street`` and optional ``lot``, ``parcel_id`` and ``notes``, as read from
a CSV or converted from Cobb County's parcel records. Planning compares the rows with the properties on file without
changing anything, so the board can review an import before it is applied.
"""

from dataclasses import dataclass

from django.db import IntegrityError, transaction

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


class ImportChangedError(Exception):
    """Raised when properties change during an import, so the plan no longer holds; nothing is imported."""


@dataclass
class PlannedRow:
    """One import row and what importing it would do."""

    index: int
    row: dict
    action: str
    existing: Property | None = None
    detail: str = ""
    # For a conflict between two homes on file, the one the row's parcel ID belongs to; existing is the other.
    also: Property | None = None

    @property
    def address(self):
        """Return the row's address as it would be shown for a property."""
        return f"{self.row['house_number']} {self.row['street']}"


def plan_import(rows):
    """Work out what importing the rows would do, without changing anything.

    Each row is matched by address (ignoring capitalization) and by parcel ID, both against the properties on file
    and against earlier rows of the same import. Unmatched rows are created; a matched home missing its parcel ID
    gets the row's, whether it is on file or created by an earlier row. A row whose address and parcel ID point at
    different homes, or whose parcel ID differs from the home's, is a conflict and is never applied.

    Args:
        rows: Dicts with ``house_number`` and ``street`` and optional ``lot``, ``parcel_id`` and ``notes``.

    Returns:
        A list of PlannedRow, one per row and in the same order.
    """
    properties = list(Property.objects.all())
    # Each map holds either a Property on file or the PlannedRow of an earlier row that creates or changes a home.
    # Planned rows shadow the properties they change, so later rows see the parcel ID an earlier row fills in.
    by_address = {(prop.house_number, prop.street.lower()): prop for prop in properties}
    by_parcel = {parcel_key(prop.parcel_id): prop for prop in properties if prop.parcel_id}
    planned = []
    for index, raw in enumerate(rows):
        row = clean_row(raw)
        address = (row["house_number"], row["street"].lower())
        key = parcel_key(row["parcel_id"])
        address_match = by_address.get(address)
        parcel_match = by_parcel.get(key) if key else None

        if address_match is None and parcel_match is None:
            entry = PlannedRow(index, row, CREATE)
            by_address[address] = entry
            if key:
                by_parcel[key] = entry
        elif parcel_match is not None and (address_match is None or _home(address_match) != _home(parcel_match)):
            detail = f"Parcel {row['parcel_id']} is {_describe(parcel_match)}."
            existing = _property(address_match or parcel_match)
            also = _property(parcel_match) if address_match is not None else None
            entry = PlannedRow(index, row, CONFLICT, existing, detail, also if also != existing else None)
        else:
            current_parcel = _parcel_id(address_match)
            if key and not current_parcel and isinstance(address_match, Property):
                entry = PlannedRow(index, row, FILL_PARCEL, address_match)
                by_address[address] = by_parcel[key] = entry
            elif key and not current_parcel:
                # An earlier row creates this home without a parcel ID: give it this row's.
                address_match.row["parcel_id"] = row["parcel_id"]
                by_parcel[key] = address_match
                entry = PlannedRow(index, row, ON_FILE, detail="Listed earlier in this import; adds its parcel ID.")
            elif key and parcel_key(current_parcel) != key:
                description = _describe(address_match)
                detail = f"{description[0].upper()}{description[1:]} with parcel {current_parcel}."
                entry = PlannedRow(index, row, CONFLICT, _property(address_match), detail)
            elif isinstance(address_match, Property):
                entry = PlannedRow(index, row, ON_FILE, address_match)
            else:
                entry = PlannedRow(index, row, ON_FILE, _property(address_match), "Listed earlier in this import.")
        planned.append(entry)
    return planned


def _property(match):
    """Return the property on file behind a match, or None for a home an earlier row creates."""
    return match if isinstance(match, Property) else match.existing


def _home(match):
    """Return an identity for the home a match refers to, the same for a property and a planned change to it."""
    prop = _property(match)
    return ("property", prop.pk) if prop is not None else ("row", match.index)


def _parcel_id(match):
    """Return the parcel ID a matched home has, or will have once the earlier rows of the import are applied."""
    return match.parcel_id if isinstance(match, Property) else match.row["parcel_id"]


def _describe(match):
    """Describe where a matched home comes from, for conflict details."""
    if isinstance(match, Property):
        return f"on file as {match}"
    if match.action == CREATE:
        return f"listed earlier in this import for {match.address}"
    return f"given to {match.existing} earlier in this import"


def apply_import(planned, selected=None):
    """Create the new properties and fill in the missing parcel IDs from a plan.

    Args:
        planned: PlannedRow list from plan_import, made in the same transaction as this call.
        selected: Row indexes to apply, or None to apply every row that can be applied.

    Returns:
        A ``(created, filled)`` tuple counting properties created and parcel IDs filled in.

    Raises:
        ImportChangedError: If another change got there first: a property with the same address or parcel ID was
            created, or a parcel ID was filled in, after planning. Nothing is imported.
    """
    created = filled = 0
    try:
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
                    # Only fill a parcel ID that is still blank, so a concurrent fill is never overwritten.
                    blank = Property.objects.filter(pk=entry.existing.pk, parcel_id__isnull=True)
                    if not blank.update(parcel_id=row["parcel_id"]):
                        raise ImportChangedError(f"{entry.existing} was given a parcel ID during the import.")
                    filled += 1
    except IntegrityError as exc:
        raise ImportChangedError("A property with the same address or parcel ID was added during the import.") from exc
    return created, filled
