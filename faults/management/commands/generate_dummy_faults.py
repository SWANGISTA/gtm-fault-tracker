"""Generate realistic dummy faults for demos and testing.

Every dummy fault gets a consistent history (fault_update rows) that matches its
status, dates spread over the last 90 days, and coordinates around Tzaneen.
Reporter details are obviously fake (phone numbers start 000, emails use
example.com) so they can never reach a real person.
"""

import random
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from faults.models import Category, Department, Fault, FaultUpdate, Village, Ward

User = get_user_model()
S = Fault.Status

TZANEEN_LAT, TZANEEN_LNG = -23.8330, 30.1630

FIRST_NAMES = ["Thabo", "Lerato", "Tsakani", "Nyiko", "Mpho", "Rirhandzu", "Kgomotso",
               "Hlulani", "Tumelo", "Masana", "Karabo", "Ntsako", "Johan", "Anika", "Sipho"]
LAST_NAMES = ["Mathebula", "Maluleke", "Mokgadi", "Baloyi", "Ramoroka", "Chauke", "Letsoalo",
              "Shibambu", "Mashele", "Ngobeni", "van Wyk", "Botha", "Mohale", "Rikhotso"]
STREETS = ["Main Road", "Danie Joubert St", "Agatha St", "Lannie Ave", "Claude Wheatley St",
           "Market St", "Church St", "School Rd", "Clinic Rd", "Stand"]

DESCRIPTIONS = {
    "Power outage (single property)": "No electricity at my house since this morning.",
    "Power outage (whole area)": "The whole section has no power since last night.",
    "Exposed or fallen cable": "A cable is hanging low near the school, children walk past it.",
    "Streetlight not working": "Streetlight outside has been off for a week, the road is very dark.",
    "Prepaid meter fault": "Meter shows an error code and will not accept my token.",
    "Burst water pipe": "Pipe burst on the corner, water running down the street.",
    "No water supply": "No water in the taps for two days.",
    "Water leak": "Small leak at the meter box, water wasting all day.",
    "Blocked sewer": "Sewer is blocked and the manhole is full.",
    "Sewer overflow": "Sewage overflowing into the yard and the street.",
    "Pothole": "Big pothole in the road, cars swerve to avoid it.",
    "Gravel road needs grading": "Road is badly eroded after the rains, taxis can't pass.",
    "Blocked stormwater drain": "Drain is blocked with rubbish, road floods when it rains.",
    "Damaged road sign": "Stop sign knocked over at the intersection.",
    "Missed refuse collection": "Refuse not collected this week.",
    "Illegal dumping": "People are dumping building rubble on the open plot.",
    "Fallen tree": "Tree fell across the road after the storm.",
    "Overgrown park or verge": "Grass in the park is very long, people fear walking there.",
}

# Status mix for the dummy data (weights roughly like a real backlog).
STATUS_WEIGHTS = {
    S.LOGGED: 10, S.ASSIGNED: 12, S.IN_PROGRESS: 14, S.ON_HOLD: 5,
    S.RESOLVED: 18, S.CLOSED: 30, S.REJECTED: 4, S.REOPENED: 7,
}

# Path of statuses each final status went through, after "logged".
PATHS = {
    S.LOGGED: [],
    S.ASSIGNED: [S.ASSIGNED],
    S.IN_PROGRESS: [S.ASSIGNED, S.IN_PROGRESS],
    S.ON_HOLD: [S.ASSIGNED, S.IN_PROGRESS, S.ON_HOLD],
    S.RESOLVED: [S.ASSIGNED, S.IN_PROGRESS, S.RESOLVED],
    S.CLOSED: [S.ASSIGNED, S.IN_PROGRESS, S.RESOLVED, S.CLOSED],
    S.REJECTED: [S.REJECTED],
    S.REOPENED: [S.ASSIGNED, S.IN_PROGRESS, S.RESOLVED, S.REOPENED],
}

COMMENTS = {
    S.ASSIGNED: "Assigned to technician.",
    S.IN_PROGRESS: "Technician on site.",
    S.ON_HOLD: "Waiting for materials from stores.",
    S.RESOLVED: "Repair completed.",
    S.CLOSED: "Resident confirmed the fix. Closed.",
    S.REJECTED: "Not a municipal responsibility (private property).",
    S.REOPENED: "Resident says the problem is back.",
}


class Command(BaseCommand):
    help = "Create dummy faults (default 200), plus dummy staff if none exist."

    def add_arguments(self, parser):
        parser.add_argument("--count", type=int, default=200)
        parser.add_argument("--seed", type=int, default=None, help="Random seed for repeatable data.")
        parser.add_argument(
            "--clear", action="store_true",
            help="Delete ALL existing faults (and their updates and photos) first.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        rng = random.Random(options["seed"])
        categories = list(Category.objects.filter(is_active=True).select_related("department"))
        wards = list(Ward.objects.all())
        if not categories or not wards:
            raise CommandError("No categories or wards found. Run 'python manage.py seed_lookups' first.")

        if options["clear"]:
            deleted = Fault.objects.count()
            Fault.objects.all().delete()
            self.stdout.write(f"Deleted {deleted} existing faults.")

        staff = self._ensure_dummy_staff()
        villages_by_ward = {}
        for v in Village.objects.all():
            villages_by_ward.setdefault(v.ward_id, []).append(v)

        now = timezone.now()
        statuses, weights = zip(*STATUS_WEIGHTS.items())
        for _ in range(options["count"]):
            category = rng.choice(categories)
            ward = rng.choice(wards)
            village = rng.choice(villages_by_ward.get(ward.id, [None]))
            final_status = rng.choices(statuses, weights)[0]
            if final_status in Fault.OPEN_STATUSES:
                # Open faults are mostly recent: about a third end up past their SLA.
                age_hours = rng.uniform(0.5, category.sla_hours * 1.5)
            else:
                age_hours = rng.uniform(category.sla_hours, 90 * 24)
            logged_at = now - timedelta(hours=age_hours)
            first, last = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)

            fault = Fault.objects.create(
                category=category,
                ward=ward,
                village=village,
                description=DESCRIPTIONS.get(category.name, f"{category.name} reported."),
                address=f"{rng.randint(1, 999)} {rng.choice(STREETS)}",
                latitude=Decimal(str(round(TZANEEN_LAT + rng.uniform(-0.15, 0.15), 6))),
                longitude=Decimal(str(round(TZANEEN_LNG + rng.uniform(-0.15, 0.15), 6))),
                reporter_name=f"{first} {last}",
                reporter_phone=f"000{rng.randint(0, 9999999):07d}",
                reporter_email=rng.choice(["", f"{first.lower()}.{last.lower().replace(' ', '')}@example.com"]),
                channel=rng.choices(list(Fault.Channel.values), [45, 35, 10, 5, 5])[0],
                logged_at=logged_at,
            )
            self._build_history(fault, final_status, staff, rng, now)

        self.stdout.write(self.style.SUCCESS(
            f"Created {options['count']} dummy faults. Total faults now: {Fault.objects.count()}."
        ))

    def _build_history(self, fault, final_status, staff, rng, now):
        agent = rng.choice(staff["agents"])
        supervisor = staff["supervisors"].get(fault.department_id)
        technicians = staff["technicians"].get(fault.department_id, [])
        t = fault.logged_at
        FaultUpdate.objects.create(fault=fault, status=S.LOGGED, comment="Fault logged.",
                                   updated_by=agent if fault.channel != Fault.Channel.WEB else None,
                                   created_at=t)

        path = PATHS[final_status]
        # Space the steps across the time available since logging, so no date is in the future.
        span = (now - t).total_seconds()
        step = span / (len(path) + 1) if path else 0
        for status in path:
            t = t + timedelta(seconds=rng.uniform(0.3, 1.0) * step)
            if status == S.ASSIGNED and technicians:
                fault.assigned_to = rng.choice(technicians)
            if status in (S.ASSIGNED, S.REJECTED, S.CLOSED):
                by = supervisor or agent
            elif status == S.REOPENED:
                by = None  # came from the resident
            else:
                by = fault.assigned_to
            if status == S.RESOLVED:
                fault.resolved_at = t
                fault.resolution_notes = COMMENTS[S.RESOLVED]
            if status == S.CLOSED:
                fault.resident_confirmed = True
            if status == S.REOPENED:
                fault.resident_confirmed = False
                fault.resolved_at = None
            FaultUpdate.objects.create(fault=fault, status=status, comment=COMMENTS[status],
                                       updated_by=by, created_at=t)

        fault.status = final_status
        fault.save()

    def _ensure_dummy_staff(self):
        """Create a small dummy team the first time. They cannot log in (no password)."""

        def make(username, first, last, role, department=None):
            user, created = User.objects.get_or_create(
                username=username,
                defaults={"first_name": first, "last_name": last, "role": role,
                          "department": department, "email": f"{username}@example.com"},
            )
            if created:
                user.set_unusable_password()
                user.save()
            return user

        agents = [make("demo.agent1", "Agent", "One", User.Role.AGENT),
                  make("demo.agent2", "Agent", "Two", User.Role.AGENT)]
        supervisors, technicians = {}, {}
        for i, dept in enumerate(Department.objects.all(), start=1):
            supervisors[dept.id] = make(f"demo.supervisor{i}", "Supervisor", dept.name.split()[0],
                                        User.Role.SUPERVISOR, dept)
            technicians[dept.id] = [
                make(f"demo.tech{i}{n}", f"Technician {n}", dept.name.split()[0], User.Role.TECHNICIAN, dept)
                for n in (1, 2, 3)
            ]
        return {"agents": agents, "supervisors": supervisors, "technicians": technicians}
