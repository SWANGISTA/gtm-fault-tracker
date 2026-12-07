"""Small helpers that build test data."""

from accounts.models import User
from faults.models import Category, Department, Fault, Village, Ward


class World:
    """Two departments, a ward with a village, and one user per role."""

    def __init__(self):
        self.water = Department.objects.create(name="Water and Sanitation")
        self.power = Department.objects.create(name="Electrical Engineering Services")
        self.leak = Category.objects.create(name="Water leak", department=self.water, sla_hours=48)
        self.outage = Category.objects.create(name="Power outage", department=self.power, sla_hours=24,
                                              default_priority="urgent")
        self.ward = Ward.objects.create(number=14, name="Tzaneen")
        self.other_ward = Ward.objects.create(number=15)
        self.village = Village.objects.create(name="Tzaneen Town", ward=self.ward)

        self.agent = self.user("agent", User.Role.AGENT)
        self.supervisor = self.user("super", User.Role.SUPERVISOR, self.water)
        self.tech = self.user("tech", User.Role.TECHNICIAN, self.water)
        self.other_tech = self.user("tech2", User.Role.TECHNICIAN, self.water)
        self.power_tech = self.user("sparky", User.Role.TECHNICIAN, self.power)

    @staticmethod
    def user(username, role, department=None):
        return User.objects.create_user(username, password="pass-12345", role=role, department=department,
                                        first_name=username.title())

    def fault(self, **kwargs):
        fields = dict(category=self.leak, ward=self.ward, village=self.village, description="Leak at the corner",
                      reporter_phone="0821234567", reporter_name="Thabo")
        fields.update(kwargs)
        return Fault.objects.create(**fields)
