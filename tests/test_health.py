from django.contrib.auth import get_user_model
from django.test import TestCase


class HealthTests(TestCase):
    def test_health_endpoint_reports_database_ok(self):
        response = self.client.get("/api/v1/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "database": "ok"})

    def test_superuser_can_open_admin(self):
        get_user_model().objects.create_superuser("admin", "admin@example.com", "pass-12345")
        self.client.login(username="admin", password="pass-12345")
        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, 200)
