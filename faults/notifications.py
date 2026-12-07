"""Who gets told what, in which words, and through which channel.

Residents: SMS when an SMS provider is set up, otherwise email if they gave an address.
Staff: email. Every attempt (sent, failed or skipped) is written to NotificationLog.
These functions send straight away; they are called from the background jobs in tasks.py.
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db.models import Q
from django.utils import timezone

from accounts.models import User

from .models import Department, Fault, NotificationLog
from .queries import summary
from .sms import get_sms_backend

logger = logging.getLogger("gtm.notifications")
S = Fault.Status
Kind = NotificationLog.Kind

# Status changes the resident hears about, and the words used. Notes and priority
# changes are internal and send nothing. Each SMS costs money, so keep this list short.
RESIDENT_STATUS_TEXT = {
    S.ASSIGNED: "has been given to a technician.",
    S.IN_PROGRESS: "is now being worked on.",
    S.ON_HOLD: "is on hold while we wait for materials or access. We will update you.",
    S.RESOLVED: "is marked as fixed. Please tell us if it is fixed: {track_url}",
    S.CLOSED: "is now closed. Thank you for reporting it.",
    S.REJECTED: "was closed without a repair. Please phone the municipality if you need more information.",
    S.REOPENED: "has been reopened and will be looked at again.",
}


def track_url():
    return f"{settings.SITE_URL}/track/"


def fault_label(fault):
    return f"{fault.ref_no} ({fault.category.name.lower()}, Ward {fault.ward.number})"


# ---------------------------------------------------------------------------
# Channels
# ---------------------------------------------------------------------------


def _log(kind, channel, recipient, body, result, fault=None, subject="", error=""):
    return NotificationLog.objects.create(
        fault=fault, kind=kind, channel=channel, recipient=recipient, subject=subject,
        body=body, result=result, error=error[:2000],
    )


def send_email(kind, to, subject, body, fault=None):
    try:
        send_mail(subject, body, None, [to])
    except Exception as exc:  # noqa: BLE001 - any mail failure is logged, never raised
        logger.warning("Email to %s failed: %s", to, exc)
        return _log(kind, NotificationLog.Channel.EMAIL, to, body, NotificationLog.Result.FAILED,
                    fault, subject, str(exc))
    return _log(kind, NotificationLog.Channel.EMAIL, to, body, NotificationLog.Result.SENT, fault, subject)


def notify_resident(fault, kind, text, subject):
    """SMS first; email if SMS is off or fails; otherwise log that nobody could be told."""
    sms = get_sms_backend()
    if sms is not None:
        try:
            sms.send(fault.reporter_phone, text)
            return _log(kind, NotificationLog.Channel.SMS, fault.reporter_phone, text,
                        NotificationLog.Result.SENT, fault)
        except Exception as exc:  # noqa: BLE001
            logger.warning("SMS to %s failed: %s", fault.reporter_phone, exc)
            _log(kind, NotificationLog.Channel.SMS, fault.reporter_phone, text,
                 NotificationLog.Result.FAILED, fault, error=str(exc))
    if fault.reporter_email:
        return send_email(kind, fault.reporter_email, subject, text, fault)
    return _log(kind, NotificationLog.Channel.NONE, "", text, NotificationLog.Result.SKIPPED, fault,
                error="SMS is off and the resident gave no email address.")


def notify_staff(kind, emails, subject, body, fault=None):
    emails = sorted({e.strip().lower() for e in emails if e and e.strip()})
    if not emails:
        return [_log(kind, NotificationLog.Channel.NONE, "", body, NotificationLog.Result.SKIPPED, fault,
                     subject, "No staff email address to send to.")]
    return [send_email(kind, email, subject, body, fault) for email in emails]


def department_contacts(department):
    """The department manager and the department's active supervisors."""
    supervisors = User.objects.filter(role=User.Role.SUPERVISOR, is_active=True, department=department)
    return [department.manager_email, *supervisors.values_list("email", flat=True)]


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


def fault_created(fault):
    text = (f"GTM: We received your fault report {fault_label(fault)}. "
            f"Track it at {track_url()} with this reference number and your phone number.")
    return notify_resident(fault, Kind.FAULT_CREATED, text, f"Fault {fault.ref_no} received")


def status_changed(fault, status):
    """`status` is the status at the time of the change, so quick double changes each send their own text."""
    wording = RESIDENT_STATUS_TEXT.get(status)
    if wording is None:
        return None
    text = f"GTM: Fault {fault_label(fault)} {wording.format(track_url=track_url())}"
    return notify_resident(fault, Kind.STATUS_UPDATE, text, f"Fault {fault.ref_no}: {S(status).label}")


def technician_assigned(fault, technician):
    link = f"{settings.SITE_URL}/field/jobs/{fault.pk}/"
    body = (f"Hello {technician.first_name or technician.username},\n\n"
            f"You have a new job: {fault_label(fault)}.\n"
            f"Priority: {fault.get_priority_display()}. Due: {timezone.localtime(fault.due_at):%d %b %Y %H:%M}.\n"
            f"Where: {fault.address or fault.ward}\n\n{fault.description}\n\nOpen the job: {link}\n")
    return notify_staff(Kind.ASSIGNMENT, [technician.email], f"New job {fault.ref_no}: {fault.category.name}",
                        body, fault)


def resident_reopened(fault):
    last = fault.updates.order_by("-created_at").first()
    body = (f"The resident says fault {fault_label(fault)} is NOT fixed, so it has been reopened.\n"
            f"Their comment: {last.comment if last else '-'}\n\n"
            f"Open it: {settings.SITE_URL}/cc/faults/{fault.pk}/\n")
    emails = department_contacts(fault.department)
    if fault.assigned_to:
        emails.append(fault.assigned_to.email)
    return notify_staff(Kind.RESIDENT_REOPENED, emails, f"Reopened by resident: {fault.ref_no}", body, fault)


# ---------------------------------------------------------------------------
# Scheduled jobs
# ---------------------------------------------------------------------------


def check_overdue(now=None):
    """Tell each department about faults that went past their due time since the last check.
    Each fault is reported once. Returns the number of faults reported."""
    now = now or timezone.now()
    newly_overdue = (Fault.objects.filter(status__in=Fault.OPEN_STATUSES, due_at__lt=now,
                                          overdue_notified_at__isnull=True)
                     .select_related("category", "ward", "department", "assigned_to").order_by("due_at"))
    by_department = {}
    for fault in newly_overdue:
        by_department.setdefault(fault.department, []).append(fault)

    for department, faults in by_department.items():
        lines = []
        for f in faults:
            hours_late = int((now - f.due_at).total_seconds() // 3600)
            lines.append(f"- {fault_label(f)}: {f.get_status_display()}, {hours_late} h late, "
                         f"assigned to {f.assigned_to or 'nobody'}")
        body = (f"{len(faults)} fault(s) in {department.name} are now past their SLA:\n\n" + "\n".join(lines)
                + f"\n\nSee all overdue faults: {settings.SITE_URL}/cc/faults/?overdue=true&department={department.pk}\n")
        notify_staff(Kind.OVERDUE, department_contacts(department),
                     f"Overdue: {len(faults)} fault(s) in {department.name}", body)
        Fault.objects.filter(pk__in=[f.pk for f in faults]).update(overdue_notified_at=now)
    return sum(len(f) for f in by_department.values())


def weekly_summary(now=None):
    """Last 7 days for supervisors, department managers and SUMMARY_EMAILS."""
    now = now or timezone.now()
    week_ago = now - timedelta(days=7)
    logged = Fault.objects.filter(logged_at__gte=week_ago)
    resolved = Fault.objects.filter(resolved_at__gte=week_ago)
    sla = summary(resolved)["sla"]
    current = summary(Fault.objects.all())

    dept_rows = []
    for dept in Department.objects.all():
        open_q = Q(status__in=Fault.OPEN_STATUSES)
        dept_faults = Fault.objects.filter(department=dept)
        dept_rows.append(
            f"- {dept.name}: {logged.filter(department=dept).count()} new, "
            f"{resolved.filter(department=dept).count()} fixed, "
            f"{dept_faults.filter(open_q).count()} open, "
            f"{dept_faults.filter(open_q, due_at__lt=now).count()} overdue"
        )
    busiest = sorted(summary(logged)["by_ward"], key=lambda r: -r["total"])[:5]
    ward_rows = [f"- Ward {r['ward']}: {r['total']} new" for r in busiest] or ["- None"]
    met = f"{sla['met_percent']}%" if sla["met_percent"] is not None else "n/a"

    body = "\n".join([
        f"GTM Fault Tracker: week ending {timezone.localtime(now):%a %d %b %Y}",
        "",
        f"New faults: {logged.count()}",
        f"Fixed: {sla['resolved']} ({met} within SLA)",
        f"Open now: {current['open']} ({current['overdue']} overdue)",
        "",
        "By department:", *dept_rows,
        "",
        "Busiest wards this week:", *ward_rows,
        "",
        f"Dashboard: {settings.SITE_URL}/cc/",
    ])
    supervisors = User.objects.filter(is_active=True).filter(
        Q(role__in=[User.Role.SUPERVISOR, User.Role.ADMIN]) | Q(is_superuser=True))
    emails = [*supervisors.values_list("email", flat=True),
              *Department.objects.values_list("manager_email", flat=True), *settings.SUMMARY_EMAILS]
    notify_staff(Kind.WEEKLY_SUMMARY, emails, f"GTM faults: weekly summary {timezone.localtime(now):%d %b %Y}", body)
    return body
