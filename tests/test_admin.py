from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

from faults.models import Category, Department, Fault, Ward


class AdminScreenTests(TestCase):
    """Every admin list, filter and edit page opens without errors on seeded data."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_lookups", stdout=StringIO())
        call_command("generate_dummy_faults", "--count", "20", "--seed", "2", stdout=StringIO())
        get_user_model().objects.create_superuser("admin", "admin@example.com", "pass-12345")

    def setUp(self):
        self.client.login(username="admin", password="pass-12345")

    def assert_opens(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)

    def test_list_pages(self):
        for name in ("department", "category", "ward", "village", "fault"):
            self.assert_opens(f"/admin/faults/{name}/")
        self.assert_opens("/admin/accounts/user/")

    def test_fault_filters_and_search(self):
        self.assert_opens("/admin/faults/fault/?sla=overdue")
        self.assert_opens("/admin/faults/fault/?sla=on_time&status__exact=in_progress")
        self.assert_opens("/admin/faults/fault/?q=GTM-")

    def test_edit_pages(self):
        self.assert_opens(f"/admin/faults/fault/{Fault.objects.first().pk}/change/")
        self.assert_opens(f"/admin/faults/department/{Department.objects.first().pk}/change/")
        self.assert_opens(f"/admin/faults/category/{Category.objects.first().pk}/change/")
        self.assert_opens(f"/admin/faults/ward/{Ward.objects.first().pk}/change/")
        self.assert_opens("/admin/faults/fault/add/")
        self.assert_opens("/admin/accounts/user/add/")
