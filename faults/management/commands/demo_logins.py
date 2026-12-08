"""Temporary logins for recording the demo video.

The dummy team made by generate_dummy_faults cannot log in. This gives one agent, one supervisor
and the technician with the most open jobs a fresh random password, printed once. Run it again
for new passwords; run it with --lock when the recording is done.
"""

import secrets

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count, Q

from accounts.models import User
from faults.models import Fault


class Command(BaseCommand):
    help = "Give the dummy agent, supervisor and busiest technician a random password (or --lock them)."

    def add_arguments(self, parser):
        parser.add_argument("--lock", action="store_true", help="Remove the passwords again.")

    def handle(self, *args, **options):
        demo = User.objects.filter(username__startswith="demo.")
        if not demo.exists():
            raise CommandError("No demo team yet. Run: python manage.py generate_dummy_faults")

        if options["lock"]:
            for user in demo.filter(password__isnull=False).exclude(password__startswith="!"):
                user.set_unusable_password()
                user.save(update_fields=["password"])
                self.stdout.write(f"Locked {user.username}")
            self.stdout.write(self.style.SUCCESS("Demo logins locked."))
            return

        technician = (
            demo.filter(role=User.Role.TECHNICIAN)
            .annotate(open_jobs=Count("assigned_faults", filter=Q(assigned_faults__status__in=Fault.OPEN_STATUSES)))
            .order_by("-open_jobs", "username")
            .first()
        )
        picks = [
            ("Control Centre agent", demo.filter(role=User.Role.AGENT).order_by("username").first()),
            ("Supervisor (reports)", demo.filter(role=User.Role.SUPERVISOR).order_by("username").first()),
            ("Technician (field app)", technician),
        ]
        self.stdout.write("Demo logins (shown once; run with --lock when the recording is done):")
        for label, user in picks:
            if not user:
                continue
            password = secrets.token_urlsafe(9)
            user.set_password(password)
            user.is_active = True
            user.save(update_fields=["password", "is_active"])
            self.stdout.write(f"  {label:<24} {user.username:<22} {password}")
