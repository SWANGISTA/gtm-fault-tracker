"""Numbers and chart geometry for the supervisors' reports page.

Charts are drawn on the server as plain SVG/HTML (no chart library): they render
without JavaScript, print cleanly and stay light on mobile data. JavaScript only
adds hover tooltips.
"""

import math
from datetime import datetime, time, timedelta

from django.db.models import Count, F, Q
from django.db.models.functions import TruncDate
from django.utils import timezone

from faults.models import Department, Fault, Ward

PERIODS = {"7": 7, "30": 30, "90": 90}
DEFAULT_PERIOD = "30"

# Line chart canvas (SVG user units). The SVG scales to the card width, so the canvas is
# about as wide as a desktop card: text then shows near its CSS size instead of blown up.
W, H = 960, 240
PAD_L, PAD_R, PAD_T, PAD_B = 40, 16, 22, 30


def nice_max(value, ticks=4):
    """A round axis maximum >= value that splits into `ticks` clean steps."""
    if value <= 0:
        return ticks
    raw_step = value / ticks
    magnitude = 10 ** math.floor(math.log10(raw_step))
    for m in (1, 2, 2.5, 5, 10):
        step = m * magnitude
        if step >= raw_step:
            break
    step = max(1, math.ceil(step))  # counts: whole-number steps
    return step * ticks


def daily_trend(qs, start_day, days):
    """Faults logged per local day, with zero-filled gaps, plus SVG geometry."""
    counts = {row["day"]: row["n"] for row in
              qs.annotate(day=TruncDate("logged_at")).values("day").annotate(n=Count("id"))}
    series = [(start_day + timedelta(days=i), counts.get(start_day + timedelta(days=i), 0)) for i in range(days)]
    top = nice_max(max((n for _, n in series), default=0))
    plot_w, plot_h = W - PAD_L - PAD_R, H - PAD_T - PAD_B

    def x(i):
        return PAD_L + (plot_w * i / max(1, len(series) - 1))

    def y(n):
        return PAD_T + plot_h * (1 - n / top)

    points = [{"x": round(x(i), 1), "y": round(y(n), 1), "day": d.isoformat(),
               "label": f"{d:%a %d %b}", "n": n} for i, (d, n) in enumerate(series)]
    line = " ".join(f"{p['x']},{p['y']}" for p in points)
    base_y = round(y(0), 1)
    area = f"{points[0]['x']},{base_y} {line} {points[-1]['x']},{base_y}" if points else ""
    y_ticks = [{"y": round(y(v), 1), "label": v} for v in range(0, top + 1, top // 4)]
    x_ticks = [points[i] for i in sorted({0, len(points) // 2, len(points) - 1})] if points else []
    peak = max(points, key=lambda p: p["n"]) if points else None
    return {"points": points, "line": line, "area": area, "y_ticks": y_ticks, "x_ticks": x_ticks,
            "peak": peak, "total": sum(n for _, n in series), "W": W, "H": H,
            "plot_left": PAD_L, "plot_right": W - PAD_R, "base_y": base_y}


def pct(part, whole):
    return round(100 * part / whole) if whole else None


def build(period_key, department_id=None, now=None):
    now = now or timezone.now()
    days = PERIODS.get(period_key, PERIODS[DEFAULT_PERIOD])
    start_day = timezone.localdate(now) - timedelta(days=days - 1)
    start = timezone.make_aware(datetime.combine(start_day, time.min))

    faults = Fault.objects.all()
    departments = Department.objects.all()
    if department_id:
        faults = faults.filter(department_id=department_id)
        departments = departments.filter(pk=department_id)

    open_q = Q(status__in=Fault.OPEN_STATUSES)
    overdue_q = open_q & Q(due_at__lt=now)
    logged = faults.filter(logged_at__gte=start)
    fixed = faults.filter(resolved_at__gte=start)
    fixed_n = fixed.count()
    met_n = fixed.filter(resolved_at__lte=F("due_at")).count()

    kpis = {
        "new": logged.count(),
        "fixed": fixed_n,
        "sla_pct": pct(met_n, fixed_n),
        "sla_met": met_n,
        "open": faults.filter(open_q).count(),
        "overdue": faults.filter(overdue_q).count(),
    }

    # Departments: open work now (split within SLA / overdue) and SLA met in the period.
    dept_rows = []
    for d in departments.annotate(
        open_n=Count("faults", filter=Q(faults__status__in=Fault.OPEN_STATUSES)),
        overdue_n=Count("faults", filter=Q(faults__status__in=Fault.OPEN_STATUSES, faults__due_at__lt=now)),
        new_n=Count("faults", filter=Q(faults__logged_at__gte=start)),
        fixed_n=Count("faults", filter=Q(faults__resolved_at__gte=start)),
        met_n=Count("faults", filter=Q(faults__resolved_at__gte=start, faults__resolved_at__lte=F("faults__due_at"))),
    ):
        dept_rows.append({"name": d.name, "pk": d.pk, "open": d.open_n, "overdue": d.overdue_n,
                          "on_time": d.open_n - d.overdue_n, "new": d.new_n, "fixed": d.fixed_n,
                          "met": d.met_n, "sla_pct": pct(d.met_n, d.fixed_n)})
    dept_rows.sort(key=lambda r: -r["open"])
    max_open = max((r["open"] for r in dept_rows), default=0) or 1
    for r in dept_rows:
        r["on_time_w"] = 100 * r["on_time"] / max_open
        r["overdue_w"] = 100 * r["overdue"] / max_open

    # Wards: faults logged in the period, every ward (zeros included) for the table.
    ward_counts = dict(logged.values_list("ward__number").annotate(n=Count("id")))
    ward_rows = sorted(({"number": w.number, "label": str(w), "n": ward_counts.get(w.number, 0)}
                        for w in Ward.objects.all()), key=lambda r: (-r["n"], r["number"]))
    top_wards = [r for r in ward_rows if r["n"]][:10]
    max_ward = max((r["n"] for r in top_wards), default=0) or 1
    for r in top_wards:
        r["w"] = 100 * r["n"] / max_ward

    return {
        "days": days, "start_day": start_day, "end_day": timezone.localdate(now),
        "kpis": kpis, "trend": daily_trend(logged, start_day, days),
        "departments": dept_rows, "top_wards": top_wards, "wards": ward_rows,
    }
