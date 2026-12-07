"""Hand notification jobs to the background worker once a change is saved.

Each function waits for the database transaction to commit, so a change that is
rolled back (for example a refused PATCH) never sends a message.
"""

from django.db import transaction
from django_q.tasks import async_task


def _queue(func, *args):
    transaction.on_commit(lambda: async_task(f"faults.tasks.{func}", *args, group="notifications"))


def fault_created(fault):
    _queue("send_fault_created", fault.pk)


def status_changed(fault, status):
    _queue("send_status_update", fault.pk, status)


def technician_assigned(fault, technician):
    _queue("send_assignment", fault.pk, technician.pk)


def resident_reopened(fault):
    _queue("send_resident_reopened", fault.pk)
