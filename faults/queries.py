"""Fault list filtering, shared by the API and the Control Centre pages."""

from django.db.models import Count, F, Q
from django.utils import timezone
from django.utils.dateparse import parse_date

from .models import Fault

ORDERINGS = ("logged_at", "-logged_at", "due_at", "-due_at")


class FilterError(ValueError):
    """A filter value is not valid. `errors` maps the parameter to a message."""

    def __init__(self, errors):
        super().__init__(errors)
        self.errors = errors


def date_range(qs, params):
    for param, lookup in (("from", "logged_at__date__gte"), ("to", "logged_at__date__lte")):
        if params.get(param):
            day = parse_date(params[param])
            if day is None:
                raise FilterError({param: "Use the format YYYY-MM-DD."})
            qs = qs.filter(**{lookup: day})
    return qs


def filter_faults(qs, params):
    """Filters: status (comma-separated), ward (number), department, category, priority,
    assigned_to, overdue=true, q (reference, phone, name or text), from / to (logged date),
    ordering (logged_at, due_at; prefix - for descending)."""
    if params.get("status"):
        qs = qs.filter(status__in=[s for s in params["status"].split(",") if s])
    for param in ("ward", "department", "category", "priority", "assigned_to"):
        value = params.get(param)
        if value:
            if param != "priority" and not str(value).isdigit():
                raise FilterError({param: "Must be a number."})
            qs = qs.filter(**{("ward__number" if param == "ward" else param): value})
    if params.get("overdue") in ("true", "1", "on"):
        qs = qs.filter(status__in=Fault.OPEN_STATUSES, due_at__lt=timezone.now())
    q = (params.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(ref_no__icontains=q) | Q(reporter_phone__icontains=q) | Q(reporter_name__icontains=q)
                       | Q(description__icontains=q) | Q(address__icontains=q))
    qs = date_range(qs, params)
    ordering = params.get("ordering") or "-logged_at"
    if ordering not in ORDERINGS:
        raise FilterError({"ordering": "Use logged_at, -logged_at, due_at or -due_at."})
    return qs.order_by(ordering)


def summary(qs):
    """Counts by status, ward, department and category, plus SLA performance."""
    open_q = Q(status__in=Fault.OPEN_STATUSES)
    overdue_q = open_q & Q(due_at__lt=timezone.now())
    done = qs.filter(resolved_at__isnull=False)
    done_total = done.count()
    met = done.filter(resolved_at__lte=F("due_at")).count()

    def grouped(field, label):
        rows = (qs.values(field)
                .annotate(total=Count("id"), open=Count("id", filter=open_q), overdue=Count("id", filter=overdue_q))
                .order_by(field))
        return [{label: r[field], "total": r["total"], "open": r["open"], "overdue": r["overdue"]} for r in rows]

    return {
        "total": qs.count(),
        "open": qs.filter(open_q).count(),
        "overdue": qs.filter(overdue_q).count(),
        "by_status": {r["status"]: r["n"] for r in qs.values("status").annotate(n=Count("id"))},
        "by_ward": grouped("ward__number", "ward"),
        "by_department": grouped("department__name", "department"),
        "by_category": grouped("category__name", "category"),
        "sla": {
            "resolved": done_total,
            "met": met,
            "met_percent": round(100 * met / done_total, 1) if done_total else None,
        },
    }
