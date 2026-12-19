import json
from http.client import IncompleteRead
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch
from urllib.error import URLError

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from . import county
from .models import Property
from .property_import import CONFLICT, CREATE, FILL_PARCEL, ON_FILE, ImportChangedError, apply_import, plan_import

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

    def test_membership_check_matches_the_road_whatever_its_suffix(self):
        self.assertTrue(county.needs_membership_check("Little Willeo Rd"))
        self.assertTrue(county.needs_membership_check("Little Willeo Road"))
        self.assertFalse(county.needs_membership_check("Willeo Rd"))
        self.assertFalse(county.needs_membership_check("Little Colony Dr"))

    def test_attributes_of_other_types_are_read_as_text(self):
        row = county.parcel_to_row(
            {"PIN": 1014100220, "ST_NUMBER": 1060.0, "SITUS_ADDR": "1060 COLONY CIR", "LOTNUM": 38}
        )
        self.assertEqual((row["house_number"], row["street"], row["lot"]), ("1060", "Colony Cir", "38"))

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
        truncated = MagicMock()
        truncated.__enter__.return_value.read.side_effect = IncompleteRead(b'{"features": [')
        for response in (
            URLError("timed out"),
            truncated,
            county_response({"error": {"code": 400, "message": "Invalid query"}}),
            county_response({"error": "Invalid query"}),
            county_response({"features": None}),
            county_response({"features": ["not an object"]}),
            county_response({"features": [{"attributes": None}]}),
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

    def test_a_conflict_between_two_homes_on_file_refers_to_both(self):
        by_address = Property.objects.create(house_number="12", street="Colony Cir")
        by_parcel = Property.objects.create(house_number="14", street="Colony Cir", parcel_id="01-0141-0-002-0")
        [entry] = plan_import([{"house_number": "12", "street": "Colony Cir", "parcel_id": "01-0141-0-002-0"}])
        self.assertEqual((entry.action, entry.existing, entry.also), (CONFLICT, by_address, by_parcel))

    def test_differing_parcel_ids_for_one_home_fill_it_once_and_flag_the_rest(self):
        home = Property.objects.create(house_number="12", street="Colony Cir")
        rows = [
            {"house_number": "12", "street": "Colony Cir", "parcel_id": "01-0141-0-002-0"},
            {"house_number": "12", "street": "colony cir", "parcel_id": "01-0141-0-007-0"},
            {"house_number": "12", "street": "Colony Cir", "parcel_id": "01014100020"},
        ]
        planned = plan_import(rows)
        self.assertEqual([entry.action for entry in planned], [FILL_PARCEL, CONFLICT, ON_FILE])
        self.assertIn("Given to 12 Colony Cir earlier in this import with parcel 01-0141-0-002-0", planned[1].detail)
        self.assertEqual(apply_import(planned), (0, 1))
        home.refresh_from_db()
        self.assertEqual(home.parcel_id, "01-0141-0-002-0")

    def test_parcel_ids_reused_within_an_import_are_flagged(self):
        rows = [
            {"house_number": "20", "street": "Colony Ter", "parcel_id": "01-0141-0-020-0"},
            {"house_number": "22", "street": "Colony Ter", "parcel_id": "01-0141-0-020-0"},
        ]
        planned = plan_import(rows)
        self.assertEqual([entry.action for entry in planned], [CREATE, CONFLICT])
        self.assertIsNone(planned[1].existing)
        self.assertEqual(
            planned[1].detail, "Parcel 01-0141-0-020-0 is listed earlier in this import for 20 Colony Ter."
        )
        self.assertEqual(apply_import(planned), (1, 0))
        self.assertFalse(Property.objects.filter(house_number="22").exists())

    def test_a_later_row_adds_the_parcel_id_to_a_home_created_earlier(self):
        rows = [
            {"house_number": "30", "street": "Lake Rdg"},
            {"house_number": "30", "street": "Lake Rdg", "parcel_id": "01-0141-0-030-0"},
            {"house_number": "30", "street": "Lake Rdg", "parcel_id": "01-0141-0-031-0"},
        ]
        planned = plan_import(rows)
        self.assertEqual([entry.action for entry in planned], [CREATE, ON_FILE, CONFLICT])
        self.assertEqual(apply_import(planned), (1, 0))
        self.assertEqual(Property.objects.get(house_number="30").parcel_id, "01-0141-0-030-0")

    def test_a_parcel_id_filled_in_after_planning_is_not_overwritten(self):
        home = Property.objects.create(house_number="12", street="Colony Cir")
        rows = [
            {"house_number": "2", "street": "Colony Pl"},
            {"house_number": "12", "street": "Colony Cir", "parcel_id": "01-0141-0-002-0"},
        ]
        planned = plan_import(rows)
        Property.objects.filter(pk=home.pk).update(parcel_id="01-0141-0-099-0")
        with self.assertRaises(ImportChangedError):
            apply_import(planned)
        home.refresh_from_db()
        self.assertEqual(home.parcel_id, "01-0141-0-099-0")
        self.assertFalse(Property.objects.filter(street="Colony Pl").exists())

    def test_a_home_added_after_planning_stops_the_import_cleanly(self):
        rows = [{"house_number": "1", "street": "Colony Pl"}, {"house_number": "2", "street": "Colony Pl"}]
        planned = plan_import(rows)
        Property.objects.create(house_number="2", street="Colony Pl")
        with self.assertRaises(ImportChangedError):
            apply_import(planned)
        self.assertEqual(list(Property.objects.values_list("house_number", flat=True)), ["2"])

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

    @patch(
        "community.management.commands.import_properties.apply_import",
        side_effect=ImportChangedError("A property with the same address or parcel ID was added during the import."),
    )
    def test_import_properties_reports_changes_during_the_import(self, apply_import):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "homes.csv"
            path.write_text("house_number,street\n1,Colony Pl\n")
            with self.assertRaisesMessage(CommandError, "Nothing was imported; run the import again."):
                call_command("import_properties", str(path), stdout=StringIO())

    def test_import_properties_warns_about_conflicts_instead_of_failing(self):
        Property.objects.create(house_number="14", street="Lake Colony Dr", parcel_id="01-0141-0-003-0")
        with TemporaryDirectory() as directory:
            path = Path(directory) / "homes.csv"
            path.write_text("house_number,street,parcel_id\n14,Lake Colony Dr NE,01-0141-0-003-0\n")
            output, errors = StringIO(), StringIO()
            call_command("import_properties", str(path), stdout=output, stderr=errors)
        self.assertIn("Created 0 properties; filled in 0 parcel IDs; 0 already on file; 1 conflicts", output.getvalue())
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

    def test_homes_in_a_conflict_are_not_listed_as_missing_from_the_county(self, fetch_parcels):
        Property.objects.create(house_number="1060", street="Colony Cir")
        Property.objects.create(house_number="1062", street="Colony Cir", parcel_id="01-0141-0-022-0")
        response = self.client.get(self.url)
        self.assertContains(response, "Check by hand (1)")
        self.assertEqual(list(response.context["not_in_county"]), [self.extra])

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

    def test_import_stops_if_a_reviewed_row_would_now_do_something_else(self, fetch_parcels):
        home = Property.objects.create(house_number="1060", street="Colony Cir")
        review = self.client.get(self.url).context
        self.assertEqual([entry.existing for entry in review["fill_rows"]], [home])
        Property.objects.filter(pk=home.pk).update(street="Colony Circle")

        selected = [str(entry.index) for entry in (*review["new_rows"], *review["fill_rows"])]
        response = self.client.post(self.url, {"rows": review["signed_rows"], "selected": selected}, follow=True)
        self.assertRedirects(response, self.url)
        self.assertContains(response, "Properties changed after that review")
        self.assertEqual(Property.objects.count(), 2)
        self.assertFalse(Property.objects.filter(street="Colony Cir").exists())

    def test_import_stops_if_a_new_home_would_be_created_with_different_values(self, fetch_parcels):
        fetch_parcels.return_value = [
            {"PIN": None, "ST_NUMBER": 1500, "SITUS_ADDR": "1500 COLONY TER", "LOTNUM": "1E", "FMV_BLDG": 1},
            {"PIN": "01014100500", "ST_NUMBER": 1500, "SITUS_ADDR": "1500 COLONY TER", "LOTNUM": "1E", "FMV_BLDG": 1},
        ]
        review = self.client.get(self.url).context
        [new_home] = review["new_rows"]
        self.assertEqual(new_home.row["parcel_id"], "01-0141-0-050-0")
        Property.objects.create(house_number="9", street="Colony Pl", parcel_id="01-0141-0-050-0")

        response = self.client.post(
            self.url, {"rows": review["signed_rows"], "selected": [str(new_home.index)]}, follow=True
        )
        self.assertContains(response, "Properties changed after that review")
        self.assertFalse(Property.objects.filter(street="Colony Ter").exists())

    def test_posting_an_old_form_again_skips_rows_already_imported(self, fetch_parcels):
        review = self.client.get(self.url).context
        first, second = (str(entry.index) for entry in review["new_rows"][:2])
        self.client.post(self.url, {"rows": review["signed_rows"], "selected": [first]})

        response = self.client.post(self.url, {"rows": review["signed_rows"], "selected": [first, second]}, follow=True)
        self.assertContains(response, "created 1 properties and filled in 0 parcel IDs. Skipped 1 already imported.")
        self.assertEqual(Property.objects.count(), 3)

    def test_changes_during_the_import_show_a_fresh_review(self, fetch_parcels):
        review = self.client.get(self.url).context
        selected = [str(entry.index) for entry in review["new_rows"]]
        with patch("community.admin.apply_import", side_effect=ImportChangedError("Changed.")):
            response = self.client.post(self.url, {"rows": review["signed_rows"], "selected": selected}, follow=True)
        self.assertRedirects(response, self.url)
        self.assertContains(response, "Nothing was imported.")
        self.assertEqual(Property.objects.count(), 1)

    def test_rows_not_selected_may_change_without_stopping_the_import(self, fetch_parcels):
        home = Property.objects.create(house_number="1060", street="Colony Cir")
        review = self.client.get(self.url).context
        Property.objects.filter(pk=home.pk).update(street="Colony Circle")

        selected = [str(entry.index) for entry in review["new_rows"]]
        response = self.client.post(self.url, {"rows": review["signed_rows"], "selected": selected}, follow=True)
        self.assertContains(response, "created 2 properties and filled in 0 parcel IDs")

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

    def test_staff_without_add_and_change_permission_cannot_check_or_import(self, fetch_parcels):
        for codenames in (["view_property"], ["view_property", "add_property"]):
            with self.subTest(codenames=codenames):
                staff = get_user_model().objects.create_user("-".join(codenames), is_staff=True)
                staff.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
                self.client.force_login(staff)
                self.assertEqual(self.client.get(self.url).status_code, 403)
                self.assertEqual(self.client.post(self.url, {"rows": "", "selected": ["0"]}).status_code, 403)
                self.assertNotContains(self.client.get(reverse("admin:community_property_changelist")), self.url)
        fetch_parcels.assert_not_called()
