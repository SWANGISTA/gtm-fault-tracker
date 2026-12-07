from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Staff user. Residents never log in, so every user here is GTM staff.

    The department foreign key is added in Phase 2, once the Department
    model exists.
    """

    class Role(models.TextChoices):
        AGENT = "agent", "Agent"
        TECHNICIAN = "technician", "Technician"
        SUPERVISOR = "supervisor", "Supervisor"
        ADMIN = "admin", "Admin"

    phone = models.CharField(max_length=15, blank=True)
    role = models.CharField(max_length=15, choices=Role.choices, default=Role.AGENT)

    def __str__(self):
        return self.get_full_name() or self.username
