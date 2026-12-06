from django.db import migrations


def seed_homepage(apps, schema_editor):
    homepage = apps.get_model("community", "HomePage")
    homepage.objects.using(schema_editor.connection.alias).get_or_create(
        pk=1,
        defaults={
            "heading": "Welcome to Lake Colony",
            "introduction": "Lake Colony is a neighborhood in East Cobb, Georgia. Find community dates, "
            "learn about the neighborhood, and sign in for HOA documents and resident discussions.",
            "amenities": "The members-only Lake Colony Recreation Club has two tennis courts, a "
            "25-by-50-foot swimming pool, a poolside gazebo and grill, and a playground. "
            "Swimmers should plan for no lifeguard on duty.",
            "location": "Lake Colony is in East Cobb County. The neighborhood’s schools are Mt. Bethel "
            "Elementary, Dickerson Middle, and Walton High.",
            "reminders": "Bring trash and recycling containers in within 24 hours of pickup. Keep dogs "
            "supervised outdoors, prevent disturbances, and clean up after your dog in common areas "
            "and on neighbors’ property.",
            "contact_email": "lakecolonyhoa@gmail.com",
            "mailing_address": "Lake Colony Community Inc.\nPO Box 680875\nMarietta, GA 30068",
        },
    )


class Migration(migrations.Migration):
    dependencies = [("community", "0001_initial")]
    operations = [migrations.RunPython(seed_homepage, migrations.RunPython.noop)]
