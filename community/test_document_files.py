import io
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings

from .models import Document
from .storage import PrivateDocumentStorage


def upload(content=b"test document"):
    """Return an uploaded PDF for a Document's file field."""
    return SimpleUploadedFile("minutes.pdf", content, content_type="application/pdf")


class DocumentFileCleanupTests(TestCase):
    def setUp(self):
        """Isolate private document storage in a temporary directory for each test."""
        field = Document._meta.get_field("file")
        temporary_root = self.enterContext(TemporaryDirectory())
        self.enterContext(override_settings(PRIVATE_DOCUMENT_ROOT=temporary_root))
        self.storage = PrivateDocumentStorage()
        self.enterContext(patch.object(field, "storage", self.storage))

    def test_deleting_a_document_deletes_its_file(self):
        document = Document.objects.create(title="Minutes", file=upload())
        name = document.file.name
        self.assertTrue(self.storage.exists(name))
        with self.captureOnCommitCallbacks(execute=True):
            document.delete()
        self.assertFalse(self.storage.exists(name))

    def test_bulk_delete_from_admin_deletes_files(self):
        names = [Document.objects.create(title=f"Minutes {n}", file=upload()).file.name for n in range(2)]
        with self.captureOnCommitCallbacks(execute=True):
            Document.objects.all().delete()
        for name in names:
            self.assertFalse(self.storage.exists(name))

    def test_replacing_a_file_deletes_the_old_one(self):
        document = Document.objects.create(title="Minutes", file=upload(b"old"))
        old_name = document.file.name
        with self.captureOnCommitCallbacks(execute=True):
            document.file = upload(b"new")
            document.save()
        self.assertFalse(self.storage.exists(old_name))
        self.assertTrue(self.storage.exists(document.file.name))

    def test_editing_other_fields_keeps_the_file(self):
        document = Document.objects.create(title="Minutes", file=upload())
        with self.captureOnCommitCallbacks(execute=True):
            document.title = "Approved minutes"
            document.save()
        self.assertTrue(self.storage.exists(document.file.name))

    def test_command_lists_and_deletes_orphaned_files(self):
        kept = Document.objects.create(title="Minutes", file=upload()).file.name
        orphan = self.storage.save("orphan.pdf", upload())

        output = io.StringIO()
        call_command("delete_orphaned_documents", stdout=output)
        self.assertIn(f"Orphaned: {orphan}", output.getvalue())
        self.assertTrue(self.storage.exists(orphan))

        call_command("delete_orphaned_documents", "--delete", stdout=io.StringIO())
        self.assertFalse(self.storage.exists(orphan))
        self.assertTrue(self.storage.exists(kept))
