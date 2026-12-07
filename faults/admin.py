from django.contrib import admin
from django.utils import timezone

from .models import Category, Department, Fault, FaultPhoto, FaultUpdate, NotificationLog, Village, Ward


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------


class CategoryInline(admin.TabularInline):
    model = Category
    extra = 0
    fields = ("name", "sla_hours", "default_priority", "is_active")


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ("name", "manager_email")
    search_fields = ("name",)
    inlines = [CategoryInline]


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "department", "sla_hours", "default_priority", "is_active")
    list_filter = ("department", "default_priority", "is_active")
    list_editable = ("sla_hours", "default_priority", "is_active")
    search_fields = ("name",)
    list_select_related = ("department",)


class VillageInline(admin.TabularInline):
    model = Village
    extra = 0


@admin.register(Ward)
class WardAdmin(admin.ModelAdmin):
    list_display = ("number", "name", "councillor_name", "councillor_email", "village_count")
    search_fields = ("name", "councillor_name", "villages__name")
    inlines = [VillageInline]

    @admin.display(description="Villages")
    def village_count(self, obj):
        return obj.villages.count()


@admin.register(Village)
class VillageAdmin(admin.ModelAdmin):
    list_display = ("name", "ward")
    list_filter = ("ward",)
    search_fields = ("name",)
    list_select_related = ("ward",)


# ---------------------------------------------------------------------------
# Faults
# ---------------------------------------------------------------------------


class OverdueFilter(admin.SimpleListFilter):
    title = "SLA"
    parameter_name = "sla"

    def lookups(self, request, model_admin):
        return [("overdue", "Overdue"), ("on_time", "Open, within SLA")]

    def queryset(self, request, queryset):
        open_faults = queryset.filter(status__in=Fault.OPEN_STATUSES)
        if self.value() == "overdue":
            return open_faults.filter(due_at__lt=timezone.now())
        if self.value() == "on_time":
            return open_faults.filter(due_at__gte=timezone.now())
        return queryset


class FaultUpdateInline(admin.TabularInline):
    model = FaultUpdate
    extra = 0
    fields = ("created_at", "status", "comment", "updated_by")
    readonly_fields = ("created_at",)
    autocomplete_fields = ("updated_by",)


class NotificationInline(admin.TabularInline):
    model = NotificationLog
    extra = 0
    can_delete = False
    fields = ("created_at", "kind", "channel", "recipient", "result")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(NotificationLog)
class NotificationLogAdmin(admin.ModelAdmin):
    """Read-only record of every message the system tried to send."""

    list_display = ("created_at", "kind", "channel", "recipient", "result", "fault")
    list_filter = ("result", "kind", "channel")
    search_fields = ("recipient", "fault__ref_no", "subject", "body")
    date_hierarchy = "created_at"
    list_select_related = ("fault",)
    readonly_fields = [f.name for f in NotificationLog._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class FaultPhotoInline(admin.TabularInline):
    model = FaultPhoto
    extra = 0
    fields = ("kind", "file", "update", "created_at")
    readonly_fields = ("created_at",)


@admin.register(Fault)
class FaultAdmin(admin.ModelAdmin):
    list_display = (
        "ref_no",
        "category",
        "ward",
        "status",
        "priority",
        "assigned_to",
        "logged_at",
        "due_at",
        "overdue",
    )
    list_filter = (
        "status",
        OverdueFilter,
        "priority",
        "department",
        "category",
        "ward",
        "channel",
    )
    search_fields = ("ref_no", "reporter_phone", "reporter_name", "description", "address")
    date_hierarchy = "logged_at"
    list_select_related = ("category", "ward", "assigned_to")
    autocomplete_fields = ("category", "ward", "village", "assigned_to", "parent_fault")
    readonly_fields = ("ref_no",)
    inlines = [FaultUpdateInline, FaultPhotoInline, NotificationInline]
    fieldsets = (
        (None, {"fields": ("ref_no", "status", "priority", "assigned_to", "parent_fault")}),
        ("What and where", {
            "fields": ("category", "department", "description", "ward", "village", "address",
                       ("latitude", "longitude")),
        }),
        ("Reporter", {"fields": ("reporter_name", "reporter_phone", "reporter_email", "channel")}),
        ("Timing and outcome", {
            "fields": ("logged_at", "due_at", "resolved_at", "resolution_notes", "resident_confirmed"),
        }),
    )

    def save_model(self, request, obj, form, change):
        """Admin is the superuser override: it skips the status rules, but every
        status, priority or assignment change still writes a history row."""
        super().save_model(request, obj, form, change)
        tracked = {"status", "priority", "assigned_to"} & set(form.changed_data)
        if not change:
            FaultUpdate.objects.create(fault=obj, status=obj.status, updated_by=request.user,
                                       comment="Fault logged in Django Admin.")
        elif tracked:
            def describe(field):
                display = getattr(obj, f"get_{field}_display", None)
                return display() if display else (getattr(obj, field) or "nobody")

            changes = ", ".join(f"{field.replace('_', ' ')} → {describe(field)}" for field in sorted(tracked))
            FaultUpdate.objects.create(fault=obj, status=obj.status, updated_by=request.user,
                                       comment=f"Changed in Django Admin ({changes}).")

    @admin.display(boolean=True, description="Overdue")
    def overdue(self, obj):
        return obj.is_overdue
