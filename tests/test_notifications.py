import io
from datetime import datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from django_q.conf import Conf
from django_q.models import Schedule
from rest_framework.test import APIClient

from accounts.models import User
from faults import notifications, services
from faults.management.commands.setup_schedules import next_monday_7am
from faults.models import Fault, NotificationLog

from .factories import World

S = Fault.Status
Log = NotificationLog


class RecordingSMS:
    sent = []

    def send(self, phone, text):
        RecordingSMS.sent.append((phone, text))


class FailingSMS:
    def send(self, phone, text):
        raise ConnectionError("gateway down")


class NotificationTestCase(TestCase):
    def setUp(self):
        # Run jobs immediately instead of queuing them. (A class-level patch decorator would only
        # cover test methods defined on this base class, not the subclasses' tests.)
        patcher = mock.patch.object(Conf, "SYNC", True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = World()
        RecordingSMS.sent = []
        for user, email in ((self.w.tech, "tech@example.com"), (self.w.supervisor, "super@example.com")):
            user.email = email
            user.save()
        self.w.water.manager_email = "water.manager@example.com"
        self.w.water.save()

    def run_jobs(self):
        """Run what the code queues when its transaction commits."""
        return self.captureOnCommitCallbacks(execute=True)

    def report(self, email="resident@example.com"):
        with self.run_jobs():
            return services.create_fault({"category": self.w.leak, "ward": self.w.ward, "description": "Leak",
                                          "reporter_phone": "0821234567", "reporter_email": email})

    def logs(self, **filters):
        return list(Log.objects.filter(**filters).order_by("pk")
                    .values_list("kind", "channel", "recipient", "result"))


class ResidentMessageTests(NotificationTestCase):
    def test_new_fault_emails_the_reference_number(self):
        fault = self.report()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["resident@example.com"])
        self.assertIn(fault.ref_no, mail.outbox[0].body)
        self.assertIn("/track/", mail.outbox[0].body)
        self.assertEqual(self.logs(), [("fault_created", "email", "resident@example.com", "sent")])

    def test_no_email_and_no_sms_is_logged_as_skipped(self):
        self.report(email="")
        self.assertEqual(mail.outbox, [])
        self.assertEqual(self.logs(), [("fault_created", "none", "", "skipped")])

    @override_settings(SMS_BACKEND="tests.test_notifications.RecordingSMS")
    def test_sms_is_used_first(self):
        fault = self.report()
        self.assertEqual(len(RecordingSMS.sent), 1)
        phone, text = RecordingSMS.sent[0]
        self.assertEqual(phone, "0821234567")
        self.assertTrue(text.startswith(f"GTM: We received your fault report {fault.ref_no}"))
        self.assertEqual(mail.outbox, [])

    @override_settings(SMS_BACKEND="tests.test_notifications.FailingSMS")
    def test_failed_sms_falls_back_to_email(self):
        self.report()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual([r[3] for r in self.logs()], ["failed", "sent"])
        self.assertIn("gateway down", Log.objects.get(result="failed").error)

    def test_email_failure_is_logged_not_raised(self):
        with mock.patch("faults.notifications.send_mail", side_effect=OSError("SMTP down")):
            fault = self.report()
        self.assertEqual(fault.status, S.LOGGED)  # the report itself still worked
        self.assertEqual(self.logs(), [("fault_created", "email", "resident@example.com", "failed")])

    def test_status_journey(self):
        fault = self.report()
        with self.run_jobs():
            services.assign(fault, self.w.tech, self.w.agent)
        with self.run_jobs():
            services.change_status(fault, S.IN_PROGRESS, self.w.tech)
        with self.run_jobs():
            services.change_status(fault, S.RESOLVED, self.w.tech, "Fixed")
        resident = [m.subject for m in mail.outbox if m.to == ["resident@example.com"]]
        self.assertEqual(resident, [f"Fault {fault.ref_no} received", f"Fault {fault.ref_no}: Assigned",
                                    f"Fault {fault.ref_no}: In progress", f"Fault {fault.ref_no}: Resolved"])
        self.assertIn("Please tell us if it is fixed", mail.outbox[-1].body)

    def test_internal_changes_send_nothing_to_the_resident(self):
        fault = self.report()
        mail.outbox.clear()
        with self.run_jobs():
            services.set_priority(fault, "urgent", self.w.agent)
            services.change_status(fault, None, self.w.agent, "Resident phoned again")
        self.assertEqual(mail.outbox, [])

    def test_refused_change_sends_nothing(self):
        fault = self.report()
        mail.outbox.clear()
        client = APIClient()
        client.force_authenticate(self.w.agent)
        with self.run_jobs():
            response = client.patch(f"/api/v1/faults/{fault.pk}",
                                    {"priority": "high", "assigned_to": self.w.power_tech.pk}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(mail.outbox, [])


class StaffMessageTests(NotificationTestCase):
    def test_assignment_emails_technician_and_reassignment_spares_resident(self):
        fault = self.report()
        mail.outbox.clear()
        with self.run_jobs():
            services.assign(fault, self.w.tech, self.w.agent)
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ["resident@example.com", "tech@example.com"])
        self.assertIn(f"/field/jobs/{fault.pk}/", next(m for m in mail.outbox if m.to == ["tech@example.com"]).body)

        mail.outbox.clear()
        self.w.other_tech.email = "tech2@example.com"
        self.w.other_tech.save()
        with self.run_jobs():
            services.assign(fault, self.w.other_tech, self.w.agent)
        self.assertEqual([m.to[0] for m in mail.outbox], ["tech2@example.com"])

    def test_resident_saying_not_fixed_alerts_staff_only(self):
        fault = self.report()
        services.assign(fault, self.w.tech, self.w.agent)
        services.change_status(fault, S.IN_PROGRESS, self.w.tech)
        services.change_status(fault, S.RESOLVED, self.w.tech, "Fixed")
        mail.outbox.clear()
        with self.run_jobs():
            services.resident_confirm(fault, fixed=False, comment="Still dripping")
        self.assertEqual(sorted(m.to[0] for m in mail.outbox),
                         ["super@example.com", "tech@example.com", "water.manager@example.com"])
        self.assertIn("Still dripping", mail.outbox[0].body)


class ScheduledJobTests(NotificationTestCase):
    def test_overdue_alert_goes_once_per_fault(self):
        late = self.w.fault(logged_at=timezone.now() - timedelta(hours=60))  # SLA 48 h
        self.w.fault()  # not late
        self.w.fault(logged_at=timezone.now() - timedelta(hours=60), status=S.CLOSED)  # late but closed
        self.assertEqual(notifications.check_overdue(), 1)
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ["super@example.com", "water.manager@example.com"])
        self.assertIn(late.ref_no, mail.outbox[0].body)
        self.assertEqual(notifications.check_overdue(), 0)  # already reported

    def test_reopening_allows_a_new_overdue_alert(self):
        fault = self.w.fault(logged_at=timezone.now() - timedelta(hours=60))
        notifications.check_overdue()
        services.assign(fault, self.w.tech, self.w.agent)
        services.change_status(fault, S.IN_PROGRESS, self.w.tech)
        services.change_status(fault, S.RESOLVED, self.w.tech, "Fixed")
        services.resident_confirm(fault, fixed=False)
        self.assertEqual(notifications.check_overdue(), 1)

    @override_settings(SUMMARY_EMAILS=["mayor.office@example.com"])
    def test_weekly_summary(self):
        self.w.fault()
        self.w.fault(category=self.w.outage)
        body = notifications.weekly_summary()
        self.assertIn("New faults: 2", body)
        self.assertIn("Water and Sanitation: 1 new", body)
        recipients = sorted(m.to[0] for m in mail.outbox)
        self.assertEqual(recipients, ["mayor.office@example.com", "super@example.com", "water.manager@example.com"])

    def test_setup_schedules_is_repeatable(self):
        call_command("setup_schedules", stdout=io.StringIO())
        call_command("setup_schedules", stdout=io.StringIO())
        self.assertEqual(
            sorted(Schedule.objects.values_list("func", "schedule_type")),
            [("faults.tasks.check_overdue", Schedule.HOURLY), ("faults.tasks.send_weekly_summary", Schedule.WEEKLY)],
        )

    def test_next_monday_7am(self):
        tz = ZoneInfo("Africa/Johannesburg")
        cases = [
            (datetime(2026, 12, 7, 6, 0, tzinfo=tz), datetime(2026, 12, 7, 7, 0, tzinfo=tz)),  # Monday early
            (datetime(2026, 12, 7, 8, 0, tzinfo=tz), datetime(2026, 12, 14, 7, 0, tzinfo=tz)),  # Monday late
            (datetime(2026, 12, 10, 12, 0, tzinfo=tz), datetime(2026, 12, 14, 7, 0, tzinfo=tz)),  # Thursday
        ]
        for now, expected in cases:
            self.assertEqual(next_monday_7am(now), expected)


class EndToEndCommandTests(TestCase):
    @mock.patch.object(Conf, "SYNC", False)  # the command switches it on; the patch restores it
    def test_demo_fault_flow(self):
        call_command("seed_lookups", stdout=io.StringIO())
        call_command("generate_dummy_faults", "--count", "1", "--seed", "3", stdout=io.StringIO())
        User.objects.filter(role=User.Role.TECHNICIAN).update(email="")  # also covers "no address" logging
        out = io.StringIO()
        # Tests never commit, so run the after-commit jobs explicitly.
        with self.captureOnCommitCallbacks(execute=True):
            call_command("demo_fault_flow", stdout=out)
        fault = Fault.objects.get(description__startswith="[Demo end-to-end run]")
        self.assertEqual(fault.status, S.CLOSED)
        self.assertIn("0 failed", out.getvalue())
        resident_mails = [m for m in mail.outbox if m.to == ["resident@example.com"]]
        self.assertEqual(len(resident_mails), 7)  # received, assigned, in progress x2, resolved x2, closed
