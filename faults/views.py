from django.db import transaction
from django.db.models import Count, F, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User

from . import services
from .models import Category, Fault, Village, Ward
from .permissions import IsControlCentre, IsStaff, IsSupervisor, IsTechnician
from .serializers import (
    CategoryLookupSerializer,
    FaultDetailSerializer,
    FaultListSerializer,
    FaultPatchSerializer,
    LinkDuplicateSerializer,
    PublicFaultCreateSerializer,
    PublicFaultStatusSerializer,
    ResidentConfirmSerializer,
    StaffFaultCreateSerializer,
    StaffUserSerializer,
    TechnicianUpdateSerializer,
    VillageLookupSerializer,
    WardLookupSerializer,
)

FAULT_RELATED = ("category", "department", "ward", "village", "assigned_to", "parent_fault")


class StandardPagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100


def detail_response(request, fault, http_status=status.HTTP_200_OK):
    fault = (
        Fault.objects.select_related(*FAULT_RELATED)
        .prefetch_related("updates__updated_by", "photos", "duplicates")
        .get(pk=fault.pk)
    )
    return Response(FaultDetailSerializer(fault, context={"request": request}).data, status=http_status)


# ---------------------------------------------------------------------------
# Public (no login)
# ---------------------------------------------------------------------------


class LookupsView(APIView):
    """Categories, wards and villages for the dropdowns."""

    permission_classes = [AllowAny]
    throttle_scope = "public_read"

    def get(self, request):
        return Response({
            "categories": CategoryLookupSerializer(
                Category.objects.filter(is_active=True).select_related("department"), many=True
            ).data,
            "wards": WardLookupSerializer(Ward.objects.all(), many=True).data,
            "villages": VillageLookupSerializer(Village.objects.all(), many=True).data,
            "priorities": dict(Fault._meta.get_field("priority").choices),
            "statuses": dict(Fault.Status.choices),
        })


class PublicReportView(APIView):
    """A resident reports a fault. Returns the reference number."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "public_report"

    def post(self, request):
        serializer = PublicFaultCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        data.pop("consent")
        photo = data.pop("photo", None)
        fault = services.create_fault({**data, "channel": Fault.Channel.WEB}, by=None, photo=photo)
        return Response(
            {"ref_no": fault.ref_no, "status": fault.status,
             "message": f"Thank you. Your reference number is {fault.ref_no}. Keep it to track your fault."},
            status=status.HTTP_201_CREATED,
        )


def get_public_fault(ref_no, phone):
    """Find a fault only when the reference number and the reporter's phone both match.
    Any mismatch gives the same 404, so nobody can test which references exist."""
    try:
        phone = services.normalize_phone(phone)
    except services.RuleError:
        phone = None
    fault = Fault.objects.filter(ref_no__iexact=ref_no, reporter_phone=phone).first() if phone else None
    if fault is None:
        raise Http404("No fault matches that reference number and phone number.")
    return fault


class PublicTrackView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "public_read"

    def get(self, request, ref_no):
        fault = get_public_fault(ref_no, request.query_params.get("phone", ""))
        fault = (Fault.objects.select_related("category", "ward", "village")
                 .prefetch_related("updates").get(pk=fault.pk))
        return Response(PublicFaultStatusSerializer(fault).data)


class PublicConfirmView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "public_report"

    def post(self, request, ref_no):
        serializer = ResidentConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fault = get_public_fault(ref_no, serializer.validated_data["phone"])
        fault = services.resident_confirm(
            fault, serializer.validated_data["fixed"], serializer.validated_data.get("comment", "")
        )
        return Response(PublicFaultStatusSerializer(fault).data)


# ---------------------------------------------------------------------------
# Staff
# ---------------------------------------------------------------------------


class MeView(APIView):
    """Who is logged in, so frontends can show the right screens."""

    permission_classes = [IsStaff]

    def get(self, request):
        data = StaffUserSerializer(request.user).data
        data["role"] = services.role_of(request.user)
        return Response(data)


class TechnicianListView(generics.ListAPIView):
    """Active technicians, for the assign dropdown. Filter with ?department=<id>."""

    permission_classes = [IsControlCentre]
    serializer_class = StaffUserSerializer
    pagination_class = None

    def get_queryset(self):
        qs = User.objects.filter(role=User.Role.TECHNICIAN, is_active=True).select_related("department")
        if dept := self.request.query_params.get("department"):
            qs = qs.filter(department_id=dept)
        return qs.order_by("first_name", "last_name")


class FaultListCreateView(generics.ListCreateAPIView):
    """GET: list with filters. POST: an agent logs a phoned-in fault.

    Filters: status (comma-separated), ward, department, category, priority,
    assigned_to, overdue=true, q (reference, phone, name or text),
    from / to (logged date, YYYY-MM-DD), ordering (logged_at, due_at, with - for newest first).
    """

    permission_classes = [IsControlCentre]
    pagination_class = StandardPagination

    def get_serializer_class(self):
        return StaffFaultCreateSerializer if self.request.method == "POST" else FaultListSerializer

    def get_queryset(self):
        qs = Fault.objects.select_related(*FAULT_RELATED)
        p = self.request.query_params
        if p.get("status"):
            qs = qs.filter(status__in=p["status"].split(","))
        for param in ("ward", "department", "category", "priority", "assigned_to"):
            if p.get(param):
                field = "ward__number" if param == "ward" else param
                qs = qs.filter(**{field: p[param]})
        if p.get("overdue") in ("true", "1"):
            qs = qs.filter(status__in=Fault.OPEN_STATUSES, due_at__lt=timezone.now())
        if q := p.get("q", "").strip():
            qs = qs.filter(Q(ref_no__icontains=q) | Q(reporter_phone__icontains=q)
                           | Q(reporter_name__icontains=q) | Q(description__icontains=q)
                           | Q(address__icontains=q))
        for param, lookup in (("from", "logged_at__date__gte"), ("to", "logged_at__date__lte")):
            if p.get(param):
                day = parse_date(p[param])
                if day is None:
                    raise ValidationError({param: "Use the format YYYY-MM-DD."})
                qs = qs.filter(**{lookup: day})
        ordering = p.get("ordering", "-logged_at")
        if ordering.lstrip("-") not in ("logged_at", "due_at"):
            raise ValidationError({"ordering": "Use logged_at, -logged_at, due_at or -due_at."})
        return qs.order_by(ordering)

    def create(self, request, *args, **kwargs):
        serializer = StaffFaultCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        photo = data.pop("photo", None)
        fault = services.create_fault(data, by=request.user, photo=photo)
        return detail_response(request, fault, status.HTTP_201_CREATED)


class FaultDetailView(APIView):
    """GET: full detail with history and photos. PATCH: priority, assignment, status."""

    permission_classes = [IsStaff]

    def get_fault(self, request, pk):
        qs = Fault.objects.all()
        if services.is_technician(request.user):
            # Technicians only see their own jobs.
            qs = qs.filter(assigned_to=request.user)
        return get_object_or_404(qs, pk=pk)

    def get(self, request, pk):
        return detail_response(request, self.get_fault(request, pk))

    def patch(self, request, pk):
        if not services.is_control_centre(request.user):
            return Response({"detail": "Technicians send changes to /faults/<id>/updates."},
                            status=status.HTTP_403_FORBIDDEN)
        fault = self.get_fault(request, pk)
        serializer = FaultPatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if not ({"priority", "assigned_to", "status"} & data.keys()):
            raise ValidationError("Send at least one of: priority, assigned_to, status.")
        comment = data.get("comment", "")
        # All changes in one request succeed or fail together.
        with transaction.atomic():
            if "priority" in data:
                fault = services.set_priority(fault, data["priority"], request.user)
            if "assigned_to" in data:
                fault = services.assign(fault, data["assigned_to"], request.user, comment)
            if "status" in data and data["status"] != fault.status:
                fault = services.change_status(fault, data["status"], request.user, comment)
        return detail_response(request, fault)


class LinkDuplicateView(APIView):
    permission_classes = [IsControlCentre]

    def post(self, request, pk):
        fault = get_object_or_404(Fault, pk=pk)
        serializer = LinkDuplicateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fault = services.link_duplicate(fault, serializer.validated_data["parent_ref_no"], request.user)
        return detail_response(request, fault)


class MyJobsView(generics.ListAPIView):
    """A technician's open jobs, soonest due first."""

    permission_classes = [IsTechnician]
    serializer_class = FaultListSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        return (Fault.objects.select_related(*FAULT_RELATED)
                .filter(assigned_to=self.request.user, status__in=Fault.OPEN_STATUSES)
                .order_by(F("due_at").asc(nulls_last=True)))


class FaultUpdateCreateView(APIView):
    """A technician (or supervisor) changes status, adds notes and photos.
    Send as multipart/form-data when there are photos."""

    permission_classes = [IsStaff]

    def post(self, request, pk):
        qs = Fault.objects.all()
        if services.is_technician(request.user):
            qs = qs.filter(assigned_to=request.user)
        fault = get_object_or_404(qs, pk=pk)
        serializer = TechnicianUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        fault = services.change_status(
            fault, data.get("status"), request.user, data.get("comment", ""),
            photos=data.get("photos", []), photo_kind=data["photo_kind"],
        )
        return detail_response(request, fault, status.HTTP_201_CREATED)


class SummaryReportView(APIView):
    """Counts by status, ward, department and category, plus SLA performance.
    Optional filters: from / to (logged date, YYYY-MM-DD), department (id)."""

    permission_classes = [IsSupervisor]

    def get(self, request):
        qs = Fault.objects.all()
        p = request.query_params
        for param, lookup in (("from", "logged_at__date__gte"), ("to", "logged_at__date__lte")):
            if p.get(param):
                day = parse_date(p[param])
                if day is None:
                    raise ValidationError({param: "Use the format YYYY-MM-DD."})
                qs = qs.filter(**{lookup: day})
        if p.get("department"):
            qs = qs.filter(department_id=p["department"])

        now = timezone.now()
        open_q = Q(status__in=Fault.OPEN_STATUSES)
        overdue_q = open_q & Q(due_at__lt=now)
        done = qs.filter(resolved_at__isnull=False)
        done_total = done.count()
        met = done.filter(resolved_at__lte=F("due_at")).count()

        def grouped(field, label):
            rows = (qs.values(field).annotate(total=Count("id"), open=Count("id", filter=open_q),
                                             overdue=Count("id", filter=overdue_q))
                    .order_by(field))
            return [{label: r[field], "total": r["total"], "open": r["open"], "overdue": r["overdue"]}
                    for r in rows]

        return Response({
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
        })
