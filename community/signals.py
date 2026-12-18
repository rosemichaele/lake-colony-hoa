"""Keep private document files in step with their Document records.

Django never deletes a FileField's file on its own, so without these handlers a deleted or replaced document stays on
disk (and in every backup) indefinitely. Files are removed only after the database change commits, so a rolled-back
delete or edit never loses a file.
"""

from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from .models import Document


def _delete_after_commit(storage, name):
    """Delete a stored file once the current transaction commits."""
    if name:
        transaction.on_commit(lambda: storage.delete(name))


@receiver(post_delete, sender=Document)
def delete_file_with_document(sender, instance, **kwargs):
    """Delete a document's file when the document is deleted."""
    _delete_after_commit(instance.file.storage, instance.file.name)


@receiver(pre_save, sender=Document)
def remember_previous_file(sender, instance, **kwargs):
    """Record which file a document had before this save, so a replaced file can be deleted."""
    if instance.pk:
        instance._previous_file_name = Document.objects.filter(pk=instance.pk).values_list("file", flat=True).first()


@receiver(post_save, sender=Document)
def delete_replaced_file(sender, instance, **kwargs):
    """Delete the old file when a document's file is replaced."""
    previous = getattr(instance, "_previous_file_name", None)
    if previous and previous != instance.file.name:
        _delete_after_commit(instance.file.storage, previous)
