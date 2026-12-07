from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Staff user. Residents never log in, so every user here is GTM staff."""

    class Role(models.TextChoices):
        AGENT = "agent", "Agent"
        TECHNICIAN = "technician", "Technician"
        SUPERVISOR = "supervisor", "Supervisor"
        ADMIN = "admin", "Admin"

    phone = models.CharField(max_length=15, blank=True)
    role = models.CharField(max_length=15, choices=Role.choices, default=Role.AGENT)
    department = models.ForeignKey(
        "faults.Department",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="staff",
        help_text="Technicians and supervisors belong to a department; agents may leave it blank.",
    )

    def __str__(self):
        return self.get_full_name() or self.username
