import json
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import URLError

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from . import county
from .models import Property
from .property_import import CONFLICT, CREATE, FILL_PARCEL, ON_FILE, apply_import, plan_import

PARCELS = [
    {"PIN": "01014100220", "ST_NUMBER": 1060, "SITUS_ADDR": "1060   COLONY  CIR ", "LOTNUM": "38A", "FMV_BLDG": 475500},
    {"PIN": "01014000460", "ST_NUMBER": 1243, "SITUS_ADDR": "1243   COLONY  DR  NE", "LOTNUM": "13C", "FMV_BLDG": 0},
    {"PIN": "01013900120", "ST_NUMBER": 1398, "SITUS_ADDR": "1398   LITTLE WILLEO  RD ", "LOTNUM": "9B", "FMV_BLDG": 1},
    {"PIN": "01014000999", "ST_NUMBER": None, "SITUS_ADDR": None, "LOTNUM": None, "FMV_BLDG": 0},
]


def county_response(payload):
    """Return a stand-in for urlopen's response that yields the payload as JSON."""
    return BytesIO(json.dumps(payload).encode())


class CountyParcelTests(SimpleTestCase):
    def test_parcels_become_import_rows(self):
        self.assertEqual(
            county.parcel_to_row(PARCELS[0]),
            {"house_number": "1060", "street": "Colony Cir", "lot": "38A", "parcel_id": "01-0141-0-022-0", "notes": ""},
        )
        self.assertEqual(county.parcel_to_row(PARCELS[1])["street"], "Colony Dr NE")
        self.assertEqual(county.parcel_to_row(PARCELS[1])["notes"], county.VACANT_LOT_NOTE)
        self.assertEqual(county.parcel_to_row(PARCELS[2])["notes"], county.CONFIRM_MEMBERSHIP_NOTE)
        self.assertIsNone(county.parcel_to_row(PARCELS[3]))

    def test_unusual_parcel_ids_are_kept_as_given(self):
        self.assertEqual(county.format_parcel_id(" 16-0001 "), "16-0001")

    @patch("community.county.urlopen")
    def test_fetch_queries_only_lake_colony_without_owner_details(self, urlopen):
        urlopen.return_value = county_response({"features": [{"attributes": parcel} for parcel in PARCELS]})
        rows = county.county_rows()
        self.assertEqual([row["house_number"] for row in rows], ["1060", "1243", "1398"])
        url = urlopen.call_args.args[0].full_url
        self.assertTrue(url.startswith(county.PARCELS_QUERY_URL))
        self.assertIn("SUBDIVNUM%3D%271442%27", url)
        self.assertNotIn("OWNER", url)

    @patch("community.county.urlopen")
    def test_fetch_errors_are_reported_plainly(self, urlopen):
        for response in (
            URLError("timed out"),
            county_response({"error": {"code": 400, "message": "Invalid query"}}),
            county_response({"features": [], "exceededTransferLimit": True}),
            county_response(["not", "an", "object"]),
        ):
            with self.subTest(response=response):
                urlopen.side_effect = response if isinstance(response, Exception) else None
                urlopen.return_value = response
                with self.assertRaises(county.CountyDataError):
                    county.fetch_parcels()


class PlanImportTests(TestCase):
    def test_plan_sorts_rows_into_new_fill_on_file_and_conflicts(self):
        on_file = Property.objects.create(house_number="10", street="Colony Cir", parcel_id="01-0141-0-001-0")
        missing_parcel = Property.objects.create(house_number="12", street="Colony Cir")
        renamed = Property.objects.create(house_number="14", street="Lake Colony Dr", parcel_id="01-0141-0-003-0")
        rows = [
            {"house_number": "10", "street": "COLONY CIR", "parcel_id": "01014100010"},
            {"house_number": "12", "street": "Colony Cir", "parcel_id": "01-0141-0-002-0"},
            {"house_number": "14", "street": "Lake Colony Dr NE", "parcel_id": "01-0141-0-003-0"},
            {"house_number": "10", "street": "Colony Cir", "parcel_id": "01-0141-0-009-0"},
            {"house_number": "16", "street": "Colony Cir", "parcel_id": "01-0141-0-004-0", "notes": "Vacant"},
            {"house_number": "16", "street": "Colony Cir", "parcel_id": "01-0141-0-004-0"},
        ]
        planned = plan_import(rows)
        self.assertEqual(
            [entry.action for entry in planned], [ON_FILE, FILL_PARCEL, CONFLICT, CONFLICT, CREATE, ON_FILE]
        )
        self.assertEqual(planned[0].existing, on_file)
        self.assertEqual(planned[1].existing, missing_parcel)
        self.assertEqual(planned[2].existing, renamed)
        self.assertIn("on file as 14 Lake Colony Dr", planned[2].detail)
        self.assertEqual(Property.objects.count(), 3)

        created, filled = apply_import(planned)
        self.assertEqual((created, filled), (1, 1))
        missing_parcel.refresh_from_db()
        self.assertEqual(missing_parcel.parcel_id, "01-0141-0-002-0")
        self.assertEqual(Property.objects.get(house_number="16").notes, "Vacant")
        self.assertFalse(Property.objects.filter(street="Lake Colony Dr NE").exists())

    def test_apply_import_only_applies_selected_rows(self):
        rows = [{"house_number": "1", "street": "Colony Pl"}, {"house_number": "2", "street": "Colony Pl"}]
        self.assertEqual(apply_import(plan_import(rows), selected={1}), (1, 0))
        self.assertEqual(list(Property.objects.values_list("house_number", flat=True)), ["2"])


class PropertyCommandTests(TestCase):
    @patch("community.county.fetch_parcels", return_value=PARCELS)
    def test_fetch_properties_writes_a_csv_that_import_properties_loads(self, fetch_parcels):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "lake_colony_properties.csv"
            output = StringIO()
            call_command("fetch_properties", str(path), stdout=output)
            self.assertIn("Fetched 3 properties from Cobb County; 2 have notes to review.", output.getvalue())
            self.assertEqual(path.read_text().splitlines()[0], "house_number,street,lot,parcel_id,notes")
            call_command("import_properties", str(path), stdout=StringIO())
        self.assertEqual(Property.objects.count(), 3)
        self.assertEqual(Property.objects.get(house_number="1060").parcel_id, "01-0141-0-022-0")

    @patch("community.county.fetch_parcels", return_value=PARCELS)
    def test_fetch_properties_writes_to_stdout_by_default(self, fetch_parcels):
        output = StringIO()
        with patch("sys.stderr", StringIO()):
            call_command("fetch_properties", stdout=output)
        self.assertIn("1398,Little Willeo Rd,9B,01-0139-0-012-0,", output.getvalue())

    @patch("community.county.fetch_parcels", side_effect=county.CountyDataError("Server unavailable."))
    def test_fetch_properties_reports_county_errors(self, fetch_parcels):
        with self.assertRaisesMessage(CommandError, "Server unavailable."):
            call_command("fetch_properties", stdout=StringIO())

    def test_import_properties_warns_about_conflicts_instead_of_failing(self):
        Property.objects.create(house_number="14", street="Lake Colony Dr", parcel_id="01-0141-0-003-0")
        with TemporaryDirectory() as directory:
            path = Path(directory) / "homes.csv"
            path.write_text("house_number,street,parcel_id\n14,Lake Colony Dr NE,01-0141-0-003-0\n")
            output, errors = StringIO(), StringIO()
            call_command("import_properties", str(path), stdout=output, stderr=errors)
        self.assertIn("Created 0 properties; skipped 1", output.getvalue())
        self.assertIn(
            "Line 2, 14 Lake Colony Dr NE: Parcel 01-0141-0-003-0 is on file as 14 Lake Colony Dr.", errors.getvalue()
        )


@patch("community.county.fetch_parcels", return_value=PARCELS)
class CountyImportAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        """Create a board member and a property that is on file but not in the county's list."""
        cls.admin = get_user_model().objects.create_superuser("board", password="test-admin-password")
        cls.extra = Property.objects.create(house_number="1", street="Colony Pl")
        cls.url = reverse("admin:community_property_county_import")

    def setUp(self):
        self.client.force_login(self.admin)

    def test_changelist_links_to_the_county_check(self, fetch_parcels):
        response = self.client.get(reverse("admin:community_property_changelist"))
        self.assertContains(response, self.url)
        fetch_parcels.assert_not_called()

    def test_review_lists_changes_without_saving_anything(self, fetch_parcels):
        Property.objects.create(house_number="1060", street="Colony Cir")
        response = self.client.get(self.url)
        self.assertContains(response, "Cobb County lists 3 homes in Lake Colony.")
        self.assertContains(response, "New homes (2)")
        self.assertContains(response, "Parcel IDs to fill in (1)")
        self.assertContains(response, county.CONFIRM_MEMBERSHIP_NOTE)
        self.assertContains(response, "On file but not in the county's list (1)")
        self.assertContains(response, "1 Colony Pl")
        self.assertEqual(Property.objects.count(), 2)
        self.assertIsNone(Property.objects.get(house_number="1060").parcel_id)

    def test_import_applies_only_the_selected_rows_from_the_review(self, fetch_parcels):
        signed_rows = self.client.get(self.url).context["signed_rows"]
        new_rows = self.client.get(self.url).context["new_rows"]
        keep = next(entry.index for entry in new_rows if entry.row["house_number"] == "1243")
        fetch_parcels.reset_mock()

        response = self.client.post(self.url, {"rows": signed_rows, "selected": [str(keep)]}, follow=True)
        self.assertRedirects(response, reverse("admin:community_property_changelist"))
        self.assertContains(response, "created 1 properties and filled in 0 parcel IDs")
        fetch_parcels.assert_not_called()
        imported = Property.objects.get(house_number="1243")
        self.assertEqual(
            (imported.street, imported.lot, imported.notes), ("Colony Dr NE", "13C", county.VACANT_LOT_NOTE)
        )
        self.assertEqual(Property.objects.count(), 2)

    def test_altered_rows_are_rejected(self, fetch_parcels):
        signed_rows = self.client.get(self.url).context["signed_rows"]
        response = self.client.post(self.url, {"rows": signed_rows + "x", "selected": ["0", "1", "2"]}, follow=True)
        self.assertContains(response, "That review expired")
        self.assertEqual(Property.objects.count(), 1)

    def test_county_errors_return_to_the_property_list(self, fetch_parcels):
        fetch_parcels.side_effect = county.CountyDataError("Could not get Cobb County's parcel records.")
        response = self.client.get(self.url, follow=True)
        self.assertRedirects(response, reverse("admin:community_property_changelist"))
        self.assertContains(response, "Could not get Cobb County&#x27;s parcel records. Try again later.")

    def test_staff_without_add_permission_cannot_check_or_import(self, fetch_parcels):
        viewer = get_user_model().objects.create_user("viewer", is_staff=True)
        viewer.user_permissions.add(Permission.objects.get(codename="view_property"))
        self.client.force_login(viewer)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {"rows": "", "selected": ["0"]}).status_code, 403)
        self.assertNotContains(self.client.get(reverse("admin:community_property_changelist")), self.url)
        fetch_parcels.assert_not_called()
