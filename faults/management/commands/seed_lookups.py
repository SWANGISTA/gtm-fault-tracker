import json
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction

from faults.models import Category, Department, Village, Ward

DEFAULT_FILE = Path(__file__).resolve().parents[2] / "data" / "gtm_lookups.json"


class Command(BaseCommand):
    help = "Load departments, categories (with SLA hours), wards and villages. Safe to re-run."

    def add_arguments(self, parser):
        parser.add_argument("--file", default=str(DEFAULT_FILE), help="Path to the lookups JSON file.")

    @transaction.atomic
    def handle(self, *args, **options):
        data = json.loads(Path(options["file"]).read_text(encoding="utf-8"))
        counts = {"departments": 0, "categories": 0, "wards": 0, "villages": 0}

        for dept_data in data["departments"]:
            dept, _ = Department.objects.update_or_create(
                name=dept_data["name"],
                defaults={"manager_email": dept_data.get("manager_email", "")},
            )
            counts["departments"] += 1
            for cat in dept_data["categories"]:
                Category.objects.update_or_create(
                    department=dept,
                    name=cat["name"],
                    defaults={
                        "sla_hours": cat["sla_hours"],
                        "default_priority": cat.get("default_priority", "normal"),
                    },
                )
                counts["categories"] += 1

        for number in range(1, data["ward_count"] + 1):
            # Only fill the name for new wards so edits made in the admin are kept.
            Ward.objects.get_or_create(number=number, defaults={"name": ""})
            counts["wards"] += 1

        for village in data["villages"]:
            ward = Ward.objects.get(number=village["ward"])
            Village.objects.update_or_create(name=village["name"], defaults={"ward": ward})
            counts["villages"] += 1

        summary = ", ".join(f"{n} {k}" for k, n in counts.items())
        self.stdout.write(self.style.SUCCESS(f"Lookups loaded: {summary}."))
