from datetime import datetime, timedelta
from io import StringIO
from zoneinfo import ZoneInfo

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from faults.models import Category, Department, Fault, FaultUpdate, Village, Ward


def make_lookups():
    dept = Department.objects.create(name="Water and Sanitation")
    cat = Category.objects.create(name="Burst water pipe", department=dept, sla_hours=24,
                                  default_priority="high")
    ward = Ward.objects.create(number=14)
    return dept, cat, ward


class FaultModelTests(TestCase):
    def setUp(self):
        self.dept, self.cat, self.ward = make_lookups()

    def make_fault(self, **kwargs):
        fields = dict(category=self.cat, ward=self.ward, description="Leak", reporter_phone="0000000001")
        fields.update(kwargs)
        return Fault.objects.create(**fields)

    def test_ref_no_uses_local_year_and_padded_id(self):
        fault = self.make_fault(logged_at=datetime(2026, 3, 5, 10, 0, tzinfo=ZoneInfo("Africa/Johannesburg")))
        self.assertEqual(fault.ref_no, f"GTM-2026-{fault.pk:05d}")
        fault.refresh_from_db()
        self.assertEqual(fault.ref_no, f"GTM-2026-{fault.pk:05d}")

    def test_ref_no_does_not_change_on_later_saves(self):
        fault = self.make_fault()
        ref = fault.ref_no
        fault.status = Fault.Status.ASSIGNED
        fault.save()
        fault.refresh_from_db()
        self.assertEqual(fault.ref_no, ref)

    def test_defaults_come_from_category(self):
        fault = self.make_fault()
        self.assertEqual(fault.department, self.dept)
        self.assertEqual(fault.priority, "high")
        self.assertEqual(fault.due_at, fault.logged_at + timedelta(hours=24))

    def test_explicit_priority_is_kept(self):
        self.assertEqual(self.make_fault(priority="low").priority, "low")

    def test_overdue_only_when_open_and_past_due(self):
        old = timezone.now() - timedelta(hours=48)
        self.assertTrue(self.make_fault(logged_at=old).is_overdue)
        self.assertFalse(self.make_fault(logged_at=old, status=Fault.Status.CLOSED).is_overdue)
        self.assertFalse(self.make_fault().is_overdue)


class CommandTests(TestCase):
    def test_seed_lookups_is_repeatable(self):
        call_command("seed_lookups", stdout=StringIO())
        counts = (Department.objects.count(), Category.objects.count(),
                  Ward.objects.count(), Village.objects.count())
        call_command("seed_lookups", stdout=StringIO())
        self.assertEqual(counts, (Department.objects.count(), Category.objects.count(),
                                  Ward.objects.count(), Village.objects.count()))
        self.assertEqual(Ward.objects.count(), 35)
        self.assertGreater(Category.objects.count(), 0)

    def test_generate_dummy_faults(self):
        call_command("seed_lookups", stdout=StringIO())
        call_command("generate_dummy_faults", "--count", "50", "--seed", "1", stdout=StringIO())
        self.assertEqual(Fault.objects.count(), 50)
        now = timezone.now()
        for fault in Fault.objects.prefetch_related("updates"):
            updates = list(fault.updates.all())
            self.assertEqual(updates[0].status, Fault.Status.LOGGED)
            self.assertEqual(updates[-1].status, fault.status)
            self.assertTrue(all(u.created_at <= now for u in updates))
            self.assertTrue(fault.reporter_phone.startswith("000"))
        self.assertTrue(FaultUpdate.objects.exists())

    def test_generate_requires_lookups(self):
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            call_command("generate_dummy_faults", stdout=StringIO())
