"""Background jobs run by the django-q2 worker (python manage.py qcluster).

Jobs take ids, not objects, and read fresh data when they run.
"""

from accounts.models import User

from . import notifications
from .models import Fault


def _fault(fault_id):
    return Fault.objects.select_related("category", "ward", "department", "assigned_to").filter(pk=fault_id).first()


def send_fault_created(fault_id):
    fault = _fault(fault_id)
    if fault:
        notifications.fault_created(fault)


def send_status_update(fault_id, status):
    fault = _fault(fault_id)
    if fault:
        notifications.status_changed(fault, status)


def send_assignment(fault_id, technician_id):
    fault, technician = _fault(fault_id), User.objects.filter(pk=technician_id).first()
    if fault and technician:
        notifications.technician_assigned(fault, technician)


def send_resident_reopened(fault_id):
    fault = _fault(fault_id)
    if fault:
        notifications.resident_reopened(fault)


# Scheduled (see the setup_schedules command)


def check_overdue():
    return notifications.check_overdue()


def send_weekly_summary():
    notifications.weekly_summary()
    return "sent"
