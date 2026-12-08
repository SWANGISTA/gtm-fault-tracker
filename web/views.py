from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST

from faults import services
from faults.models import Department, Fault, FaultPhoto, Priority, Ward
from faults.queries import FilterError, filter_faults, summary

from . import forms, ratelimit, reports

FAULT_RELATED = ("category", "department", "ward", "village", "assigned_to", "parent_fault")

# The order status buttons appear in.
STATUS_ORDER = [s.value for s in Fault.Status]


def status_buttons(user, fault):
    """(value, label) for each status this user may move the fault to."""
    moves = services.allowed_moves(user, fault)
    return [(s, Fault.Status(s).label) for s in STATUS_ORDER if s in moves]


def role_required(check):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(request, *args, **kwargs):
            if not check(request.user):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


control_centre_required = role_required(services.is_control_centre)
supervisor_required = role_required(services.is_supervisor)
technician_required = role_required(services.is_technician)


@login_required
def start(request):
    """Where staff land after logging in."""
    if services.is_technician(request.user):
        return redirect("web:field-jobs")
    if services.is_control_centre(request.user):
        return redirect("web:cc-dashboard")
    raise PermissionDenied


# ---------------------------------------------------------------------------
# Resident site (no login)
# ---------------------------------------------------------------------------


def home(request):
    return render(request, "web/resident/home.html")


def privacy(request):
    return render(request, "web/resident/privacy.html")


def report(request):
    form = forms.ResidentReportForm(request.POST or None, request.FILES or None)
    if request.method == "POST":
        if not ratelimit.allow(request, "report"):
            messages.error(request, "Too many reports from this connection. Please try again later "
                                    "or phone the municipality.")
        elif form.is_valid():
            data = {**form.fault_data(), "channel": Fault.Channel.WEB}
            fault = services.create_fault(data, by=None, photo=form.cleaned_data.get("photo"))
            request.session["last_ref_no"] = fault.ref_no
            return redirect("web:report-done")
    return render(request, "web/resident/report.html", {"form": form})


def report_done(request):
    ref_no = request.session.get("last_ref_no")
    if not ref_no:
        return redirect("web:report")
    return render(request, "web/resident/report_done.html", {"ref_no": ref_no})


def _track_result(request, fault, phone, status=200):
    fault = (Fault.objects.select_related("category", "ward", "village")
             .prefetch_related("updates").get(pk=fault.pk))
    can_confirm = fault.status == Fault.Status.RESOLVED and fault.resident_confirmed is None
    return render(request, "web/resident/track_result.html",
                  {"fault": fault, "phone": phone, "can_confirm": can_confirm,
                   "confirm_form": forms.ConfirmForm()}, status=status)


def track(request):
    """Look-ups are POSTed so the phone number never appears in a URL or server log."""
    form = forms.TrackForm(request.POST or None, initial={"ref_no": request.GET.get("ref", "")})
    if request.method == "POST" and form.is_valid():
        if not ratelimit.allow(request, "track"):
            messages.error(request, "Too many look-ups from this connection. Please try again later.")
        else:
            fault = services.find_public_fault(form.cleaned_data["ref_no"], form.cleaned_data["phone"])
            if fault:
                return _track_result(request, fault, form.cleaned_data["phone"])
            form.add_error(None, "We couldn't find a fault with that reference number and phone number. "
                                 "Check both and try again.")
    return render(request, "web/resident/track.html", {"form": form})


@require_POST
def confirm(request):
    if not ratelimit.allow(request, "report"):
        messages.error(request, "Too many requests from this connection. Please try again later.")
        return redirect("web:track")
    fault = services.find_public_fault(request.POST.get("ref_no"), request.POST.get("phone"))
    if fault is None:
        messages.error(request, "We couldn't find that fault. Please look it up again.")
        return redirect("web:track")
    form = forms.ConfirmForm(request.POST)
    if form.is_valid():
        try:
            fault = services.resident_confirm(fault, form.cleaned_data["fixed"], form.cleaned_data["comment"])
            if form.cleaned_data["fixed"]:
                messages.success(request, "Thank you for confirming the fix.")
            else:
                messages.warning(request, "Sorry it is not fixed. We have reopened the fault.")
        except services.RuleError as exc:
            messages.error(request, str(exc))
    return _track_result(request, fault, request.POST.get("phone"))


# ---------------------------------------------------------------------------
# Control Centre (agents and supervisors)
# ---------------------------------------------------------------------------


@control_centre_required
def cc_dashboard(request):
    now = timezone.now()
    today = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    faults = Fault.objects.all()
    open_faults = faults.filter(status__in=Fault.OPEN_STATUSES)
    stats = summary(faults.filter(logged_at__gte=now - timedelta(days=30)))
    context = {
        "open_count": open_faults.count(),
        "overdue_count": open_faults.filter(due_at__lt=now).count(),
        "today_count": faults.filter(logged_at__gte=today).count(),
        "unassigned_count": open_faults.filter(assigned_to__isnull=True).count(),
        "sla_30": stats["sla"],
        "by_department": (Department.objects
                          .annotate(open=Count("faults", filter=Q(faults__status__in=Fault.OPEN_STATUSES)),
                                    overdue=Count("faults", filter=Q(faults__status__in=Fault.OPEN_STATUSES,
                                                                     faults__due_at__lt=now)))
                          .order_by("name")),
        "overdue": open_faults.filter(due_at__lt=now).select_related(*FAULT_RELATED).order_by("due_at")[:8],
        "needs_assigning": (open_faults.filter(assigned_to__isnull=True)
                            .select_related(*FAULT_RELATED).order_by("due_at")[:8]),
    }
    return render(request, "web/cc/dashboard.html", context)


@control_centre_required
def cc_fault_list(request):
    params = request.GET.copy()
    try:
        qs = filter_faults(Fault.objects.select_related(*FAULT_RELATED), params)
    except FilterError as exc:
        messages.error(request, " ".join(exc.errors.values()))
        qs = Fault.objects.none()
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    params.pop("page", None)
    context = {
        "page": page,
        "query": params.urlencode(),
        "params": request.GET,
        "statuses": Fault.Status.choices,
        "priorities": Priority.choices,
        "departments": Department.objects.all(),
        "wards": Ward.objects.all(),
    }
    template = "web/cc/_fault_table.html" if request.headers.get("HX-Request") else "web/cc/fault_list.html"
    return render(request, template, context)


@control_centre_required
def cc_fault_new(request):
    form = forms.StaffFaultForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        fault = services.create_fault(form.fault_data(), by=request.user, photo=form.cleaned_data.get("photo"))
        messages.success(request, f"Fault {fault.ref_no} logged. Give the caller this reference number.")
        return redirect("web:cc-fault", pk=fault.pk)
    return render(request, "web/cc/fault_form.html", {"form": form})


@control_centre_required
def cc_fault_detail(request, pk):
    fault = get_object_or_404(
        Fault.objects.select_related(*FAULT_RELATED).prefetch_related("updates__updated_by", "photos", "duplicates"),
        pk=pk,
    )
    context = {
        "fault": fault,
        "status_buttons": status_buttons(request.user, fault),
        "assign_form": forms.AssignForm(fault=fault, initial={"technician": fault.assigned_to_id}),
        "priority_form": forms.PriorityForm(initial={"priority": fault.priority}),
        "duplicate_form": forms.DuplicateForm(),
        "can_assign": fault.is_open,
    }
    return render(request, "web/cc/fault_detail.html", context)


@control_centre_required
@require_POST
def cc_fault_action(request, pk, action):
    fault = get_object_or_404(Fault, pk=pk)
    user, post = request.user, request.POST
    try:
        if action == "assign":
            form = forms.AssignForm(post, fault=fault)
            if form.is_valid():
                services.assign(fault, form.cleaned_data["technician"], user, form.cleaned_data["comment"])
                messages.success(request, f"Assigned to {form.cleaned_data['technician']}.")
            else:
                messages.error(request, "Choose a technician from the fault's department.")
        elif action == "priority":
            form = forms.PriorityForm(post)
            if form.is_valid():
                services.set_priority(fault, form.cleaned_data["priority"], user)
                messages.success(request, "Priority updated.")
        elif action == "status":
            form = forms.StatusForm(post)
            if form.is_valid():
                fault = services.change_status(fault, form.cleaned_data["status"], user, form.cleaned_data["comment"])
                messages.success(request, f"Status changed to {fault.get_status_display()}.")
        elif action == "note":
            services.change_status(fault, None, user, post.get("comment", ""))
            messages.success(request, "Note added.")
        elif action == "duplicate":
            form = forms.DuplicateForm(post)
            if form.is_valid():
                parent = form.cleaned_data["parent_ref_no"]
                services.link_duplicate(fault, parent, user)
                messages.success(request, f"Linked as a duplicate of {parent.ref_no}.")
            else:
                messages.error(request, " ".join(form.errors.get("parent_ref_no", ["Check the reference."])))
        else:
            raise PermissionDenied
    except (services.RuleError, services.NotAllowed) as exc:
        messages.error(request, str(exc))
    return redirect("web:cc-fault", pk=pk)


@control_centre_required
def cc_map(request):
    return render(request, "web/cc/map.html", {
        "departments": Department.objects.all(),
        "params": request.GET,
    })


MAP_LIMIT = 2000


@control_centre_required
def cc_map_data(request):
    """Faults with coordinates for the map. Same filters as the fault list; open faults by default."""
    params = request.GET.copy()
    if not params.get("status"):
        params["status"] = ",".join(Fault.OPEN_STATUSES)
    try:
        qs = filter_faults(Fault.objects.select_related("category", "ward", "assigned_to"), params)
    except FilterError as exc:
        return JsonResponse({"error": " ".join(exc.errors.values())}, status=400)
    qs = qs.filter(latitude__isnull=False, longitude__isnull=False)
    total = qs.count()
    faults = [{
        "id": f.pk, "ref": f.ref_no, "lat": float(f.latitude), "lng": float(f.longitude),
        "category": f.category.name, "ward": f.ward.number, "status": f.status,
        "status_label": f.get_status_display(), "priority": f.get_priority_display(),
        "overdue": f.is_overdue, "assigned": str(f.assigned_to) if f.assigned_to else None,
        "url": reverse("web:cc-fault", args=[f.pk]),
    } for f in qs[:MAP_LIMIT]]
    return JsonResponse({"faults": faults, "total": total, "shown": len(faults)})


@supervisor_required
def cc_reports(request):
    period = request.GET.get("period", reports.DEFAULT_PERIOD)
    if period not in reports.PERIODS:
        period = reports.DEFAULT_PERIOD
    dept = request.GET.get("department", "")
    dept_id = int(dept) if dept.isdigit() else None
    context = reports.build(period, dept_id)
    context.update({
        "period": period, "periods": [("7", "Last 7 days"), ("30", "Last 30 days"), ("90", "Last 90 days")],
        "department_id": dept_id, "all_departments": Department.objects.all(),
    })
    return render(request, "web/cc/reports.html", context)


# ---------------------------------------------------------------------------
# Field app (technicians)
# ---------------------------------------------------------------------------


@technician_required
def field_jobs(request):
    jobs = (Fault.objects.select_related(*FAULT_RELATED)
            .filter(assigned_to=request.user, status__in=Fault.OPEN_STATUSES)
            .order_by("due_at"))
    return render(request, "web/field/jobs.html", {"jobs": jobs})


@technician_required
def field_job(request, pk):
    fault = get_object_or_404(
        Fault.objects.select_related(*FAULT_RELATED).prefetch_related("updates__updated_by", "photos"),
        pk=pk, assigned_to=request.user,
    )
    form = forms.FieldUpdateForm(request.POST or None, request.FILES or None)
    if request.method == "POST":
        if form.is_valid():
            data = form.cleaned_data
            try:
                fault = services.change_status(fault, data["status"] or None, request.user, data["comment"],
                                               photos=data["photos"], photo_kind=data["photo_kind"])
                messages.success(request, f"Saved. Job is {fault.get_status_display()}.")
                if not fault.is_open:  # resolved: back to the job list
                    return redirect("web:field-jobs")
                return redirect("web:field-job", pk=pk)
            except (services.RuleError, services.NotAllowed) as exc:
                messages.error(request, str(exc))
    return render(request, "web/field/job.html",
                  {"fault": fault, "form": form, "status_buttons": status_buttons(request.user, fault)})


@require_POST
def field_job_sync(request, pk):
    """Receive one update from the field app's queue (sent straight away, or later when
    the phone was offline). Always answers JSON so the app can tell what happened:
    200 saved (or already saved), 400 refused by the rules (shown to the technician),
    401 logged out, 403 wrong role, 404 no longer this technician's job."""
    user = request.user
    if not user.is_authenticated:
        return JsonResponse({"ok": False, "error": "Please log in again to send your saved updates."}, status=401)
    if not services.is_technician(user):
        return JsonResponse({"ok": False, "error": "Only technicians can send job updates."}, status=403)
    fault = Fault.objects.filter(pk=pk, assigned_to=user).first()
    if fault is None:
        return JsonResponse({"ok": False, "error": "This job is no longer assigned to you."}, status=404)

    form = forms.FieldUpdateForm(request.POST, request.FILES)
    if not form.is_valid():
        errors = [str(e) for errs in form.errors.values() for e in errs]
        return JsonResponse({"ok": False, "error": " ".join(errors)}, status=400)
    data = form.cleaned_data
    comment = data["comment"]
    saved_at = parse_datetime(request.POST.get("saved_at", ""))
    if saved_at and timezone.now() - saved_at > timedelta(minutes=2):
        when = timezone.localtime(saved_at).strftime("%d %b %H:%M")
        comment = f"{comment} (saved offline at {when})".strip()
    client_ref = (request.POST.get("client_ref") or "")[:64] or None
    try:
        fault = services.change_status(fault, data["status"] or None, user, comment,
                                       photos=data["photos"], photo_kind=data["photo_kind"], client_ref=client_ref)
    except (services.RuleError, services.NotAllowed) as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    next_url = reverse("web:field-job", args=[pk]) if fault.is_open else reverse("web:field-jobs")
    if request.POST.get("immediate"):  # the technician just pressed Save: confirm on the next page
        messages.success(request, f"Saved. Job is {fault.get_status_display()}.")
    return JsonResponse({"ok": True, "status": fault.status, "status_label": fault.get_status_display(),
                         "message": f"Saved. Job is {fault.get_status_display()}.", "next": next_url})


def field_offline(request):
    return render(request, "web/field/offline.html")


def field_manifest(request):
    body = render_to_string("web/field/manifest.webmanifest", request=request)
    return HttpResponse(body, content_type="application/manifest+json")


def field_service_worker(request):
    body = render_to_string("web/field/sw.js", request=request)
    response = HttpResponse(body, content_type="application/javascript")
    response["Cache-Control"] = "no-cache"
    return response


def _staff_user(request):
    """The logged-in user: from the session (web pages) or a JWT (API clients)."""
    if request.user.is_authenticated:
        return request.user
    from rest_framework_simplejwt.authentication import JWTAuthentication
    from rest_framework_simplejwt.exceptions import InvalidToken, TokenError

    try:
        found = JWTAuthentication().authenticate(request)
    except (InvalidToken, TokenError):
        return None
    return found[0] if found else None


def protected_media(request, path):
    """Fault photos, for staff only: Control Centre staff see every photo, a technician only the
    photos of their own jobs. Everyone else gets "not found", so file names reveal nothing."""
    user = _staff_user(request)
    photo = FaultPhoto.objects.select_related("fault").filter(file=path).first()
    if not (user and photo):
        raise Http404
    if not (services.is_control_centre(user)
            or (services.is_technician(user) and photo.fault.assigned_to_id == user.pk)):
        raise Http404
    try:
        response = FileResponse(photo.file.open("rb"))
    except FileNotFoundError:
        raise Http404 from None
    response["Cache-Control"] = "private, max-age=3600"
    response["X-Content-Type-Options"] = "nosniff"
    return response
