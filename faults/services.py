"""Business rules for faults.

Every change to a fault goes through a function in this module. Each function
checks who is acting and whether the change is allowed, then saves the fault
and writes its fault_update row in one database transaction. Views and
frontends never change a fault's status directly.
"""

import re

from django.db import transaction
from django.utils import timezone

from accounts.models import User

from . import events
from .models import Fault, FaultPhoto, FaultUpdate

S = Fault.Status
Role = User.Role


class RuleError(Exception):
    """The change breaks a business rule (returned to the client as HTTP 400)."""


class NotAllowed(Exception):
    """The user's role may not make this change (returned as HTTP 403)."""


# ---------------------------------------------------------------------------
# Roles
# ---------------------------------------------------------------------------


def role_of(user):
    if user is None or not user.is_authenticated:
        return None
    if user.is_superuser:
        return Role.ADMIN
    return user.role


def is_control_centre(user):
    """Agents, supervisors and admins work in the Control Centre."""
    return role_of(user) in (Role.AGENT, Role.SUPERVISOR, Role.ADMIN)


def is_supervisor(user):
    return role_of(user) in (Role.SUPERVISOR, Role.ADMIN)


def is_technician(user):
    return role_of(user) == Role.TECHNICIAN


# ---------------------------------------------------------------------------
# Status rules
# ---------------------------------------------------------------------------

# Moves a technician may make on a fault assigned to them.
TECHNICIAN_MOVES = {
    S.ASSIGNED: {S.IN_PROGRESS, S.ON_HOLD},
    S.IN_PROGRESS: {S.RESOLVED, S.ON_HOLD},
    S.ON_HOLD: {S.IN_PROGRESS},
    S.REOPENED: {S.IN_PROGRESS},
}

# Extra moves only supervisors (and admins) may make. Supervisors may also make
# every technician move, for when a technician has no phone signal.
SUPERVISOR_MOVES = {
    **{status: {S.REJECTED} for status in Fault.OPEN_STATUSES},
    S.RESOLVED: {S.CLOSED, S.REOPENED},
    S.CLOSED: {S.REOPENED},
}

# Moves that must come with a reason in the comment.
NEEDS_COMMENT = {S.ON_HOLD, S.REJECTED, S.REOPENED, S.RESOLVED}


def allowed_moves(user, fault):
    """The statuses this user may move this fault to right now."""
    role = role_of(user)
    moves = set()
    if role == Role.TECHNICIAN and fault.assigned_to_id == user.id:
        moves |= TECHNICIAN_MOVES.get(fault.status, set())
    if role in (Role.SUPERVISOR, Role.ADMIN):
        moves |= TECHNICIAN_MOVES.get(fault.status, set())
        moves |= SUPERVISOR_MOVES.get(fault.status, set())
    return moves


def _apply_status(fault, new_status, comment):
    """Set the status and the fields that go with it (no saving)."""
    if new_status == S.RESOLVED:
        fault.resolved_at = timezone.now()
        fault.resolution_notes = comment
        fault.resident_confirmed = None
    elif new_status == S.REOPENED:
        fault.resolved_at = None
        fault.overdue_notified_at = None  # alert the department again if it is still late
    fault.status = new_status


def _log(fault, by, comment, status=None):
    return FaultUpdate.objects.create(
        fault=fault, status=status or fault.status, comment=comment, updated_by=by
    )


def _locked(fault):
    """Re-read the fault with a row lock so two people can't change it at once."""
    return Fault.objects.select_for_update().get(pk=fault.pk)


def change_status(fault, new_status, by, comment="", photos=(), photo_kind=FaultPhoto.Kind.AFTER, client_ref=None):
    """Move a fault to a new status, or just add a note and photos when the status
    is unchanged. Returns the updated fault.

    `client_ref` is the ID the field app gives an update it saved offline. If an update
    with that ID already exists, it was sent before, so nothing is applied again."""
    comment = (comment or "").strip()
    with transaction.atomic():
        fault = _locked(fault)
        if client_ref and FaultUpdate.objects.filter(client_ref=client_ref).exists():
            return fault
        if new_status in (None, "", fault.status):
            if not (comment or photos):
                raise RuleError("Give a new status, a comment or a photo.")
            if not (is_control_centre(by) or (is_technician(by) and fault.assigned_to_id == by.id)):
                raise NotAllowed("Only Control Centre staff or the assigned technician can add notes to this fault.")
        else:
            if new_status == S.ASSIGNED:
                raise RuleError("To assign a fault, choose a technician; the status follows.")
            if new_status not in allowed_moves(by, fault):
                if is_technician(by) and fault.assigned_to_id != by.id:
                    raise NotAllowed("This fault is not assigned to you.")
                if new_status in (S.REJECTED, S.CLOSED) and not is_supervisor(by):
                    raise NotAllowed("Only a supervisor can reject or close a fault.")
                if not (is_technician(by) or is_supervisor(by)):
                    raise NotAllowed("Your role cannot change a fault's status.")
                raise RuleError(
                    f"A fault that is {fault.get_status_display()} cannot move to "
                    f"{S(new_status).label}."
                )
            if new_status in NEEDS_COMMENT and not comment:
                raise RuleError(f"Give a reason in the comment when moving to {S(new_status).label}.")
            _apply_status(fault, new_status, comment)
            fault.save()
            events.status_changed(fault, new_status)

        update = _log(fault, by, comment or f"Status changed to {fault.get_status_display()}.")
        if client_ref:
            update.client_ref = client_ref
            update.save(update_fields=["client_ref"])
        for photo in photos:
            FaultPhoto.objects.create(fault=fault, update=update, kind=photo_kind, file=photo)
        return fault


def assign(fault, technician, by, comment=""):
    if not is_control_centre(by):
        raise NotAllowed("Only agents and supervisors can assign faults.")
    if role_of(technician) != Role.TECHNICIAN or not technician.is_active:
        raise RuleError("Faults can only be assigned to an active technician.")
    with transaction.atomic():
        fault = _locked(fault)
        if not fault.is_open:
            raise RuleError(f"A fault that is {fault.get_status_display()} cannot be assigned.")
        if technician.department_id and technician.department_id != fault.department_id:
            raise RuleError(f"{technician} is not in the {fault.department} department.")
        if fault.assigned_to_id == technician.id and fault.status == S.ASSIGNED:
            raise RuleError(f"The fault is already assigned to {technician}.")
        was_assigned = fault.status == S.ASSIGNED
        fault.assigned_to = technician
        fault.status = S.ASSIGNED
        fault.save()
        note = f"Assigned to {technician}."
        _log(fault, by, f"{note} {comment}".strip())
        events.technician_assigned(fault, technician)
        if not was_assigned:  # a swap between technicians is not news for the resident
            events.status_changed(fault, S.ASSIGNED)
        return fault


def set_priority(fault, priority, by):
    if not is_control_centre(by):
        raise NotAllowed("Only agents and supervisors can change the priority.")
    with transaction.atomic():
        fault = _locked(fault)
        if fault.priority == priority:
            return fault
        old = fault.get_priority_display()
        fault.priority = priority
        fault.save()
        _log(fault, by, f"Priority changed from {old} to {fault.get_priority_display()}.")
        return fault


def link_duplicate(fault, parent, by):
    if not is_control_centre(by):
        raise NotAllowed("Only agents and supervisors can link duplicates.")
    with transaction.atomic():
        # Always point at the original fault, never at another duplicate. Read the
        # chain from the database: the objects passed in may be out of date.
        parent = Fault.objects.get(pk=parent.pk)
        while parent.parent_fault_id:
            parent = Fault.objects.get(pk=parent.parent_fault_id)
        if parent.pk == fault.pk:
            raise RuleError("A fault cannot be a duplicate of itself.")
        fault = _locked(fault)
        fault.parent_fault = parent
        fault.save()
        # Faults that pointed at this one now point at the original.
        Fault.objects.filter(parent_fault=fault).update(parent_fault=parent)
        _log(fault, by, f"Linked as a duplicate of {parent.ref_no}.")
        return fault


# ---------------------------------------------------------------------------
# Creating faults and resident actions
# ---------------------------------------------------------------------------


def normalize_phone(raw):
    """Return a South African number as 0XXXXXXXXX, or raise RuleError."""
    digits = re.sub(r"[\s\-()]", "", raw or "")
    if digits.startswith("+27"):
        digits = "0" + digits[3:]
    elif digits.startswith("27") and len(digits) == 11:
        digits = "0" + digits[2:]
    if not re.fullmatch(r"0\d{9}", digits):
        raise RuleError("Enter a South African phone number, for example 082 123 4567.")
    return digits


def find_public_fault(ref_no, phone):
    """The fault matching both the reference number and the reporter's phone, or None.
    Callers must answer a mismatch the same way as a missing fault, so nobody can
    test which reference numbers exist."""
    try:
        phone = normalize_phone(phone)
    except RuleError:
        return None
    return Fault.objects.filter(ref_no__iexact=(ref_no or "").strip(), reporter_phone=phone).first()


def create_fault(data, by=None, photo=None):
    """Create a fault from validated data. `by` is the staff user, or None for a resident."""
    with transaction.atomic():
        fault = Fault.objects.create(**data)
        who = "by the resident online" if by is None else f"by {by}"
        update = _log(fault, by, f"Fault logged {who} ({fault.get_channel_display()}).")
        if photo:
            FaultPhoto.objects.create(fault=fault, update=update, kind=FaultPhoto.Kind.REPORT, file=photo)
        events.fault_created(fault)
        return fault


def resident_confirm(fault, fixed, comment=""):
    """The resident answers 'Is it fixed?'. No means the fault is reopened."""
    comment = (comment or "").strip()
    with transaction.atomic():
        fault = _locked(fault)
        if fault.status != S.RESOLVED:
            raise RuleError("You can only confirm a fault once it is marked as resolved.")
        if fixed:
            fault.resident_confirmed = True
            fault.save()
            _log(fault, None, "Resident confirmed the fix." + (f" {comment}" if comment else ""))
        else:
            fault.resident_confirmed = False
            _apply_status(fault, S.REOPENED, comment)
            fault.save()
            _log(fault, None, "Resident says it is not fixed." + (f" {comment}" if comment else ""))
            events.resident_reopened(fault)  # staff are told; the resident already knows
        return fault
