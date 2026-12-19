"""Fetch Lake Colony's parcels from Cobb County's public GIS server and turn them into import rows.

The county publishes its tax parcels as an ArcGIS map service. Lake Colony is subdivision 1442 (units U-1 and U-2)
in the county's subdivision table, so every parcel with that subdivision number is a home in the neighborhood.
"""

import json
from http.client import HTTPException
from urllib.parse import urlencode
from urllib.request import Request, urlopen

PARCELS_QUERY_URL = "https://gis.cobbcounty.gov/gisserver/rest/services/cobbpublic/Parcels/MapServer/3/query"
LAKE_COLONY_SUBDIVISION = "1442"
# Only the fields the import needs: the layer also holds owner names and mailing addresses, which are not fetched.
PARCEL_FIELDS = ("PIN", "ST_NUMBER", "SITUS_ADDR", "LOTNUM", "FMV_BLDG")
DIRECTIONS = {"N", "S", "E", "W", "NE", "NW", "SE", "SW"}
# Homes on these roads are in the subdivision, but their HOA membership has to be confirmed by the board. Roads are
# matched by name, so "Little Willeo Rd" and "Little Willeo Road" both count.
CONFIRM_MEMBERSHIP_ROADS = ("little willeo",)
VACANT_LOT_NOTE = "Possible vacant lot: the county lists no building value."
CONFIRM_MEMBERSHIP_NOTE = "Confirm HOA membership: homes on this road may not be part of the HOA."
CSV_COLUMNS = ("house_number", "street", "lot", "parcel_id", "notes")


class CountyDataError(Exception):
    """Raised when the county's parcel records can't be fetched or read."""


def fetch_parcels(timeout=30):
    """Return the attributes of every Lake Colony parcel in the county's records.

    Raises:
        CountyDataError: If the county's server can't be reached or its answer can't be used.
    """
    query = urlencode(
        {
            "where": f"SUBDIVNUM='{LAKE_COLONY_SUBDIVISION}'",
            "outFields": ",".join(PARCEL_FIELDS),
            "returnGeometry": "false",
            "orderByFields": "PIN",
            "f": "json",
        }
    )
    request = Request(f"{PARCELS_QUERY_URL}?{query}", headers={"User-Agent": "lake-colony-hoa"})
    try:
        with urlopen(request, timeout=timeout) as response:
            data = json.load(response)
    # HTTPException covers a response cut off partway (IncompleteRead), which is not an OSError.
    except (OSError, ValueError, HTTPException) as exc:
        raise CountyDataError(f"Could not get Cobb County's parcel records: {exc}") from exc
    if not isinstance(data, dict) or "error" in data:
        error = data.get("error") if isinstance(data, dict) else None
        message = error.get("message") if isinstance(error, dict) else None
        raise CountyDataError(f"Cobb County's parcel server returned an error: {message or 'unexpected response'}")
    if data.get("exceededTransferLimit"):
        raise CountyDataError("Cobb County's parcel server returned only part of the subdivision.")
    features = data.get("features")
    if not isinstance(features, list) or not all(
        isinstance(feature, dict) and isinstance(feature.get("attributes"), dict) for feature in features
    ):
        raise CountyDataError("Cobb County's parcel server returned an error: unexpected response")
    return [feature["attributes"] for feature in features]


def _text(value):
    """Return a county attribute as stripped text, treating a missing value as empty."""
    return "" if value is None else str(value).strip()


def format_street(situs_address, house_number):
    """Return the street from a county site address, such as ``1060   COLONY  CIR`` → ``Colony Cir``.

    Directions such as ``NE`` stay in capitals; every other word is capitalized.
    """
    words = _text(situs_address).split()
    if words and words[0] == house_number:
        words = words[1:]
    return " ".join(word if word in DIRECTIONS else word.capitalize() for word in words)


def format_parcel_id(pin):
    """Return a county PIN in its dashed form, such as ``01014100220`` → ``01-0141-0-022-0``."""
    pin = _text(pin)
    if len(pin) == 11 and pin.isdigit():
        return f"{pin[:2]}-{pin[2:6]}-{pin[6]}-{pin[7:10]}-{pin[10]}"
    return pin


def needs_membership_check(street):
    """Return whether a street is one whose homes need their HOA membership confirmed, whatever its suffix."""
    words = street.lower().split()
    return any(words[: len(road.split())] == road.split() for road in CONFIRM_MEMBERSHIP_ROADS)


def parcel_to_row(attributes):
    """Turn a county parcel's attributes into an import row, or None if the parcel has no street address."""
    number = attributes.get("ST_NUMBER")
    if isinstance(number, float) and number.is_integer():
        number = int(number)
    house_number = _text(number)
    street = format_street(attributes.get("SITUS_ADDR"), house_number)
    if not house_number or house_number == "0" or not street:
        return None
    notes = []
    if not attributes.get("FMV_BLDG"):
        notes.append(VACANT_LOT_NOTE)
    if needs_membership_check(street):
        notes.append(CONFIRM_MEMBERSHIP_NOTE)
    return {
        "house_number": house_number,
        "street": street,
        "lot": _text(attributes.get("LOTNUM")),
        "parcel_id": format_parcel_id(attributes.get("PIN")),
        "notes": " ".join(notes),
    }


def county_rows(timeout=30):
    """Return import rows for every Lake Colony parcel with a street address, sorted by street and house number.

    Raises:
        CountyDataError: If the county's parcel records can't be fetched or read.
    """
    rows = [row for row in map(parcel_to_row, fetch_parcels(timeout)) if row]

    def sort_key(row):
        """Sort by street, then house number in numeric order."""
        number = row["house_number"]
        return (row["street"].lower(), int(number) if number.isdigit() else 0, number)

    return sorted(rows, key=sort_key)
