from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone
from django_q.models import Schedule

HOURLY_NAME = "Hourly overdue check"
WEEKLY_NAME = "Weekly summary (Monday 07:00)"


def next_hour(now):
    return now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)


def next_monday_7am(now):
    days_ahead = (0 - now.weekday()) % 7
    candidate = (now + timedelta(days=days_ahead)).replace(hour=7, minute=0, second=0, microsecond=0)
    return candidate if candidate > now else candidate + timedelta(days=7)


class Command(BaseCommand):
    help = "Create or update the scheduled jobs (hourly overdue check, weekly summary). Safe to re-run."

    def handle(self, *args, **options):
        now = timezone.localtime()
        jobs = [
            (HOURLY_NAME, "faults.tasks.check_overdue", Schedule.HOURLY, next_hour(now)),
            (WEEKLY_NAME, "faults.tasks.send_weekly_summary", Schedule.WEEKLY, next_monday_7am(now)),
        ]
        for name, func, schedule_type, next_run in jobs:
            Schedule.objects.update_or_create(
                name=name,
                defaults={"func": func, "schedule_type": schedule_type, "repeats": -1, "next_run": next_run},
            )
            self.stdout.write(f"{name}: next run {timezone.localtime(next_run):%a %d %b %Y %H:%M}")
        self.stdout.write(self.style.SUCCESS("Schedules ready. Start the worker with: python manage.py qcluster"))
