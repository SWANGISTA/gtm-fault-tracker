"""Run one fault from report to closure, through the same service rules the app uses,
and show every notification it produced. This is the Phase 5 end-to-end check.

Messages go through the configured email backend (the console by default) and the SMS
backend (if set). Jobs run immediately in this command, so no worker is needed.
"""

from django.core.management.base import BaseCommand, CommandError
from django_q.conf import Conf

from accounts.models import User
from faults import services
from faults.models import Category, Fault, NotificationLog, Ward

S = Fault.Status


class Command(BaseCommand):
    help = "Create one demo fault, take it through every step, and list the notifications sent."

    def add_arguments(self, parser):
        parser.add_argument("--email", default="resident@example.com",
                            help="Resident email for the demo fault (default: resident@example.com).")

    def handle(self, *args, **options):
        category = Category.objects.filter(is_active=True, department__staff__role=User.Role.TECHNICIAN).first()
        if category is None:
            raise CommandError("Need categories and technicians. Run seed_lookups and generate_dummy_faults first.")
        technician = User.objects.filter(role=User.Role.TECHNICIAN, department=category.department,
                                         is_active=True).first()
        supervisor = User.objects.filter(role=User.Role.SUPERVISOR, department=category.department).first()
        agent = User.objects.filter(role=User.Role.AGENT).first()
        if not (supervisor and agent):
            raise CommandError("Need an agent and a supervisor. Run generate_dummy_faults once to create a demo team.")

        Conf.SYNC = True  # run notification jobs straight away
        step = self.step
        fault = services.create_fault({
            "category": category, "ward": Ward.objects.order_by("number").first(),
            "description": "[Demo end-to-end run] Checking notifications.", "address": "1 Demo Street",
            "reporter_name": "Demo Resident", "reporter_phone": "0000000000", "reporter_email": options["email"],
            "channel": Fault.Channel.WEB,
        })
        step(fault, "Resident reported the fault")
        fault = services.assign(fault, technician, agent)
        step(fault, f"Agent assigned it to {technician}")
        fault = services.change_status(fault, S.IN_PROGRESS, technician)
        step(fault, "Technician started work")
        fault = services.change_status(fault, S.RESOLVED, technician, "Repaired during demo run.")
        step(fault, "Technician resolved it")
        fault = services.resident_confirm(fault, fixed=False, comment="Still broken (demo).")
        step(fault, "Resident said it is NOT fixed")
        fault = services.change_status(fault, S.IN_PROGRESS, technician)
        fault = services.change_status(fault, S.RESOLVED, technician, "Fixed properly this time.")
        step(fault, "Technician fixed it again")
        fault = services.resident_confirm(fault, fixed=True)
        fault = services.change_status(fault, S.CLOSED, supervisor)
        step(fault, "Resident confirmed and the supervisor closed it")

        self.stdout.write("")
        self.stdout.write(self.style.MIGRATE_HEADING(f"Notifications for {fault.ref_no}:"))
        for log in fault.notifications.order_by("created_at", "pk"):
            self.stdout.write(f"  [{log.result:7s}] {log.get_kind_display():24s} {log.channel:5s} "
                              f"{log.recipient or '-':28s} {log.subject or log.body[:50]}")
        failed = fault.notifications.filter(result=NotificationLog.Result.FAILED).count()
        style = self.style.ERROR if failed else self.style.SUCCESS
        self.stdout.write(style(f"Done: {fault.notifications.count()} notifications, {failed} failed."))

    def step(self, fault, text):
        self.stdout.write(self.style.SUCCESS(f"✓ {text}") + f"  ({fault.ref_no} is {fault.get_status_display()})")
