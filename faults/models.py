from datetime import timedelta

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------


class Department(models.Model):
    name = models.CharField(max_length=100, unique=True)
    manager_email = models.EmailField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Priority(models.TextChoices):
    LOW = "low", "Low"
    NORMAL = "normal", "Normal"
    HIGH = "high", "High"
    URGENT = "urgent", "Urgent"


class Category(models.Model):
    name = models.CharField(max_length=100)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="categories")
    sla_hours = models.PositiveIntegerField(help_text="Hours allowed from logging to resolution.")
    default_priority = models.CharField(
        max_length=10, choices=Priority.choices, default=Priority.NORMAL
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["department__name", "name"]
        verbose_name_plural = "categories"
        constraints = [
            models.UniqueConstraint(fields=["department", "name"], name="unique_category_per_department"),
        ]

    def __str__(self):
        return self.name


class Ward(models.Model):
    number = models.PositiveSmallIntegerField(unique=True)
    name = models.CharField(max_length=100, blank=True)
    councillor_name = models.CharField(max_length=100, blank=True)
    councillor_email = models.EmailField(blank=True)

    class Meta:
        ordering = ["number"]

    def __str__(self):
        return f"Ward {self.number}" + (f" ({self.name})" if self.name else "")


class Village(models.Model):
    name = models.CharField(max_length=100)
    ward = models.ForeignKey(Ward, on_delete=models.PROTECT, related_name="villages")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["ward", "name"], name="unique_village_per_ward"),
        ]

    def __str__(self):
        return self.name


# ---------------------------------------------------------------------------
# Faults
# ---------------------------------------------------------------------------


class Fault(models.Model):
    class Status(models.TextChoices):
        LOGGED = "logged", "Logged"
        ASSIGNED = "assigned", "Assigned"
        IN_PROGRESS = "in_progress", "In progress"
        ON_HOLD = "on_hold", "On hold"
        RESOLVED = "resolved", "Resolved"
        CLOSED = "closed", "Closed"
        REJECTED = "rejected", "Rejected"
        REOPENED = "reopened", "Reopened"

    class Channel(models.TextChoices):
        WEB = "web", "Website"
        PHONE = "phone", "Phone call"
        WALK_IN = "walk_in", "Walk-in"
        SMS = "sms", "SMS"
        WHATSAPP = "whatsapp", "WhatsApp"

    # Statuses where the fault still needs work (used for "open" and "overdue").
    OPEN_STATUSES = (
        Status.LOGGED,
        Status.ASSIGNED,
        Status.IN_PROGRESS,
        Status.ON_HOLD,
        Status.REOPENED,
    )

    ref_no = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="faults")
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="faults",
        blank=True,
        help_text="Defaults to the category's department.",
    )
    ward = models.ForeignKey(Ward, on_delete=models.PROTECT, related_name="faults")
    village = models.ForeignKey(
        Village, on_delete=models.PROTECT, null=True, blank=True, related_name="faults"
    )
    description = models.TextField()
    address = models.CharField(max_length=255, blank=True)
    latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        validators=[MinValueValidator(-90), MaxValueValidator(90)],
    )
    longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        validators=[MinValueValidator(-180), MaxValueValidator(180)],
    )

    reporter_name = models.CharField(max_length=100, blank=True)
    reporter_phone = models.CharField(max_length=15, db_index=True)
    reporter_email = models.EmailField(blank=True)
    channel = models.CharField(max_length=10, choices=Channel.choices, default=Channel.WEB)

    priority = models.CharField(max_length=10, choices=Priority.choices, blank=True)
    status = models.CharField(
        max_length=15, choices=Status.choices, default=Status.LOGGED, db_index=True
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assigned_faults",
    )
    parent_fault = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="duplicates",
        help_text="Set when this fault is a duplicate of another.",
    )

    logged_at = models.DateTimeField(default=timezone.now, db_index=True)
    due_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolution_notes = models.TextField(blank=True)
    resident_confirmed = models.BooleanField(
        null=True, blank=True, help_text="Resident's answer to 'Is it fixed?' (blank = no answer yet)."
    )
    overdue_notified_at = models.DateTimeField(
        null=True, blank=True, editable=False,
        help_text="When the department was told this fault is overdue (so it is told only once).",
    )

    class Meta:
        ordering = ["-logged_at"]

    def __str__(self):
        return self.ref_no or f"Fault #{self.pk or 'new'}"

    def save(self, *args, **kwargs):
        if self.category_id:
            if not self.department_id:
                self.department_id = self.category.department_id
            if not self.priority:
                self.priority = self.category.default_priority
            if self.due_at is None:
                self.due_at = self.logged_at + timedelta(hours=self.category.sla_hours)
        super().save(*args, **kwargs)
        if not self.ref_no:
            # The id only exists after the first insert, so set ref_no straight after.
            local_year = timezone.localtime(self.logged_at).year
            self.ref_no = f"GTM-{local_year}-{self.pk:05d}"
            Fault.objects.filter(pk=self.pk).update(ref_no=self.ref_no)

    @property
    def is_open(self):
        return self.status in self.OPEN_STATUSES

    @property
    def is_overdue(self):
        return self.is_open and self.due_at is not None and self.due_at < timezone.now()


class FaultUpdate(models.Model):
    """One row per status change or comment: the audit trail of a fault."""

    fault = models.ForeignKey(Fault, on_delete=models.CASCADE, related_name="updates")
    status = models.CharField(max_length=15, choices=Fault.Status.choices)
    comment = models.TextField(blank=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="fault_updates",
        help_text="Blank when the change came from the resident or the system.",
    )
    created_at = models.DateTimeField(default=timezone.now)
    client_ref = models.CharField(
        max_length=64, unique=True, null=True, blank=True, editable=False,
        help_text="ID the field app gave an update saved offline, so a retried send is not applied twice.",
    )

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.fault} → {self.get_status_display()}"


class NotificationLog(models.Model):
    """Every message the system tried to send: the audit trail for notifications."""

    class Kind(models.TextChoices):
        FAULT_CREATED = "fault_created", "Fault received"
        STATUS_UPDATE = "status_update", "Status update"
        ASSIGNMENT = "assignment", "New job for technician"
        RESIDENT_REOPENED = "resident_reopened", "Resident says not fixed"
        OVERDUE = "overdue", "Overdue alert"
        WEEKLY_SUMMARY = "weekly_summary", "Weekly summary"

    class Channel(models.TextChoices):
        SMS = "sms", "SMS"
        EMAIL = "email", "Email"
        NONE = "none", "None"

    class Result(models.TextChoices):
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"
        SKIPPED = "skipped", "Skipped (no way to reach them)"

    fault = models.ForeignKey(Fault, null=True, blank=True, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    channel = models.CharField(max_length=10, choices=Channel.choices)
    recipient = models.CharField(max_length=254, blank=True)
    subject = models.CharField(max_length=200, blank=True)
    body = models.TextField()
    result = models.CharField(max_length=10, choices=Result.choices)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_kind_display()} → {self.recipient or '-'} ({self.result})"


def fault_photo_path(instance, filename):
    return f"faults/{instance.fault_id}/{filename}"


class FaultPhoto(models.Model):
    class Kind(models.TextChoices):
        REPORT = "report", "Report (from resident)"
        BEFORE = "before", "Before work"
        AFTER = "after", "After work"

    fault = models.ForeignKey(Fault, on_delete=models.CASCADE, related_name="photos")
    update = models.ForeignKey(
        FaultUpdate, null=True, blank=True, on_delete=models.SET_NULL, related_name="photos"
    )
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.REPORT)
    file = models.ImageField(upload_to=fault_photo_path)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.get_kind_display()} photo for {self.fault}"
