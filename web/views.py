from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.http import require_POST

from faults import services
from faults.models import Department, Fault, Priority, Ward
from faults.queries import FilterError, filter_faults, summary

from . import forms, ratelimit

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
