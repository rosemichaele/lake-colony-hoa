from pathlib import Path

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateDocumentStorage(FileSystemStorage):
    def __init__(self):
        super().__init__(location=settings.PRIVATE_DOCUMENT_ROOT)

    def url(self, name):
        """Return the permission-checked admin download URL for a stored document."""
        from django.urls import reverse

        return reverse("admin_document_file", kwargs={"name": Path(name).name})
