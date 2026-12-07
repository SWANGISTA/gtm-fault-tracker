import io
import shutil
import tempfile
from unittest import mock

from django.core.cache import cache
from django.test import override_settings
from PIL import Image
from rest_framework.test import APITestCase
from rest_framework.throttling import ScopedRateThrottle

from faults.models import Fault, FaultPhoto, FaultUpdate

from .factories import World

S = Fault.Status
API = "/api/v1"
MEDIA = tempfile.mkdtemp()


def jpeg(name="photo.jpg"):
    buf = io.BytesIO()
    Image.new("RGB", (20, 20), "blue").save(buf, "JPEG")
    buf.name = name
    buf.seek(0)
    return buf


@override_settings(MEDIA_ROOT=MEDIA)
class ApiTestCase(APITestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        cache.clear()  # reset rate limits between tests
        self.w = World()

    def login(self, user):
        response = self.client.post(f"{API}/auth/token", {"username": user.username, "password": "pass-12345"})
        self.assertEqual(response.status_code, 200, response.content)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")

    def logout(self):
        self.client.credentials()

    def report_payload(self, **overrides):
        data = {"category": self.w.leak.id, "ward": self.w.ward.id, "village": self.w.village.id,
                "description": "Water running in the street", "reporter_phone": "+27 82 123 4567",
                "reporter_name": "Thabo", "consent": True}
        data.update(overrides)
        return data


class PublicApiTests(ApiTestCase):
    def test_lookups(self):
        response = self.client.get(f"{API}/lookups")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["categories"]), 2)
        self.assertEqual(response.data["villages"][0]["ward"], self.w.ward.id)

    def test_report_track_confirm_flow(self):
        response = self.client.post(f"{API}/public/faults", self.report_payload(photo=jpeg()), format="multipart")
        self.assertEqual(response.status_code, 201, response.data)
        ref_no = response.data["ref_no"]
        fault = Fault.objects.get(ref_no=ref_no)
        self.assertEqual(fault.reporter_phone, "0821234567")
        self.assertEqual(fault.channel, Fault.Channel.WEB)
        self.assertEqual(fault.photos.get().kind, FaultPhoto.Kind.REPORT)
        self.assertEqual(fault.updates.get().status, S.LOGGED)

        # Track with the phone in a different format
        response = self.client.get(f"{API}/public/faults/{ref_no.lower()}", {"phone": "082 123 4567"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], S.LOGGED)
        self.assertNotIn("reporter_phone", response.data)
        self.assertFalse(response.data["can_confirm"])

        # Staff resolve it, then the resident says it is not fixed
        fault = self.resolve(fault)
        response = self.client.post(f"{API}/public/faults/{ref_no}/confirm",
                                    {"phone": "0821234567", "fixed": False, "comment": "Still leaking"})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], S.REOPENED)

    def resolve(self, fault):
        from faults import services

        services.assign(fault, self.w.tech, self.w.agent)
        services.change_status(fault, S.IN_PROGRESS, self.w.tech)
        return services.change_status(fault, S.RESOLVED, self.w.tech, "Fixed")

    def test_wrong_phone_looks_like_missing_fault(self):
        fault = self.w.fault()
        wrong = self.client.get(f"{API}/public/faults/{fault.ref_no}", {"phone": "0830000000"})
        missing = self.client.get(f"{API}/public/faults/GTM-2026-99999", {"phone": "0821234567"})
        self.assertEqual(wrong.status_code, 404)
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(wrong.data, missing.data)

    def test_report_validation(self):
        cases = [
            ({"consent": False}, "consent"),
            ({"reporter_phone": "12345"}, "reporter_phone"),
            ({"ward": self.w.other_ward.id}, "village"),  # village not in that ward
        ]
        for overrides, field in cases:
            response = self.client.post(f"{API}/public/faults", self.report_payload(**overrides))
            self.assertEqual(response.status_code, 400)
            self.assertIn(field, response.data)

    def test_photo_must_be_an_image(self):
        fake = io.BytesIO(b"not an image")
        fake.name = "virus.jpg"
        response = self.client.post(f"{API}/public/faults", self.report_payload(photo=fake), format="multipart")
        self.assertEqual(response.status_code, 400)
        self.assertIn("photo", response.data)

    def test_confirm_before_resolved_is_refused(self):
        fault = self.w.fault()
        response = self.client.post(f"{API}/public/faults/{fault.ref_no}/confirm",
                                    {"phone": "0821234567", "fixed": True})
        self.assertEqual(response.status_code, 400)

    @mock.patch.object(ScopedRateThrottle, "THROTTLE_RATES", {"public_report": "2/hour", "public_read": "100/hour"})
    def test_public_report_is_rate_limited(self):
        codes = [self.client.post(f"{API}/public/faults", self.report_payload()).status_code for _ in range(3)]
        self.assertEqual(codes, [201, 201, 429])


class AuthAndPermissionTests(ApiTestCase):
    def test_staff_endpoints_need_login(self):
        for url in ("/faults", "/my-jobs", "/reports/summary", "/auth/me", "/technicians"):
            self.assertEqual(self.client.get(f"{API}{url}").status_code, 401, url)

    def test_wrong_password(self):
        response = self.client.post(f"{API}/auth/token", {"username": "agent", "password": "nope"})
        self.assertEqual(response.status_code, 401)

    def test_me(self):
        self.login(self.w.supervisor)
        response = self.client.get(f"{API}/auth/me")
        self.assertEqual(response.data["role"], "supervisor")
        self.assertEqual(response.data["department"], "Water and Sanitation")

    def test_role_access_matrix(self):
        expected = {
            # url: (agent, supervisor, technician)
            "/faults": (200, 200, 403),
            "/my-jobs": (403, 403, 200),
            "/reports/summary": (403, 200, 403),
            "/technicians": (200, 200, 403),
        }
        for i, user in enumerate((self.w.agent, self.w.supervisor, self.w.tech)):
            self.login(user)
            for url, codes in expected.items():
                self.assertEqual(self.client.get(f"{API}{url}").status_code, codes[i], f"{user} {url}")

    def test_technician_sees_only_own_jobs(self):
        mine = self.w.fault(assigned_to=self.w.tech, status=S.ASSIGNED)
        theirs = self.w.fault(assigned_to=self.w.other_tech, status=S.ASSIGNED)
        self.login(self.w.tech)
        self.assertEqual(self.client.get(f"{API}/faults/{mine.id}").status_code, 200)
        self.assertEqual(self.client.get(f"{API}/faults/{theirs.id}").status_code, 404)
        jobs = self.client.get(f"{API}/my-jobs").data["results"]
        self.assertEqual([j["id"] for j in jobs], [mine.id])
        self.assertEqual(self.client.patch(f"{API}/faults/{mine.id}", {"priority": "low"}).status_code, 403)


class StaffApiTests(ApiTestCase):
    def test_agent_logs_phoned_in_fault(self):
        self.login(self.w.agent)
        response = self.client.post(f"{API}/faults", {
            "category": self.w.outage.id, "ward": self.w.ward.id, "description": "Whole street dark",
            "reporter_phone": "0721112222",
        })
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["channel"], Fault.Channel.PHONE)
        self.assertEqual(response.data["priority"], "urgent")  # from the category
        self.assertEqual(response.data["updates"][0]["updated_by"], "Agent")

    def test_list_filters(self):
        self.w.fault()
        self.w.fault(category=self.w.outage, priority="high")
        Fault.objects.filter(pk=self.w.fault().pk).update(status=S.CLOSED)
        self.login(self.w.agent)
        get = lambda **p: self.client.get(f"{API}/faults", p).data  # noqa: E731
        self.assertEqual(get()["count"], 3)
        self.assertEqual(get(status="logged,closed")["count"], 3)
        self.assertEqual(get(status="closed")["count"], 1)
        self.assertEqual(get(department=self.w.power.id)["count"], 1)
        self.assertEqual(get(priority="high")["count"], 1)
        self.assertEqual(get(ward=14)["count"], 3)
        self.assertEqual(get(overdue="true")["count"], 0)
        self.assertEqual(self.client.get(f"{API}/faults", {"ordering": "bad"}).status_code, 400)

    def test_patch_assign_and_priority_together(self):
        fault = self.w.fault()
        self.login(self.w.agent)
        response = self.client.patch(f"{API}/faults/{fault.id}",
                                     {"assigned_to": self.w.tech.id, "priority": "high"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], S.ASSIGNED)
        self.assertEqual(response.data["priority"], "high")

    def test_patch_is_all_or_nothing(self):
        fault = self.w.fault()
        self.login(self.w.agent)
        response = self.client.patch(f"{API}/faults/{fault.id}",
                                     {"priority": "high", "assigned_to": self.w.power_tech.id}, format="json")
        self.assertEqual(response.status_code, 400)
        fault.refresh_from_db()
        self.assertNotEqual(fault.priority, "high")  # rolled back with the failed assignment

    def test_agent_cannot_close_via_patch(self):
        fault = self.w.fault()
        self.login(self.w.agent)
        response = self.client.patch(f"{API}/faults/{fault.id}", {"status": S.REJECTED, "comment": "x"})
        self.assertEqual(response.status_code, 403)

    def test_technician_update_with_photos(self):
        fault = self.w.fault(assigned_to=self.w.tech, status=S.ASSIGNED)
        self.login(self.w.tech)
        response = self.client.post(f"{API}/faults/{fault.id}/updates",
                                    {"status": S.IN_PROGRESS, "comment": "On site", "photo_kind": "before",
                                     "photos": [jpeg("a.jpg"), jpeg("b.jpg")]}, format="multipart")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["status"], S.IN_PROGRESS)
        self.assertEqual(len(response.data["photos"]), 2)
        self.assertEqual(response.data["allowed_statuses"], [S.ON_HOLD, S.RESOLVED])

        response = self.client.post(f"{API}/faults/{fault.id}/updates", {"status": S.RESOLVED})
        self.assertEqual(response.status_code, 400)  # needs a comment
        self.assertIn("reason", response.data["detail"])

    def test_link_duplicate(self):
        original, dup = self.w.fault(), self.w.fault()
        self.login(self.w.agent)
        response = self.client.post(f"{API}/faults/{dup.id}/link-duplicate", {"parent_ref_no": original.ref_no})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["parent_ref_no"], original.ref_no)
        detail = self.client.get(f"{API}/faults/{original.id}").data
        self.assertEqual(detail["duplicates"], [dup.ref_no])

    def test_summary_report(self):
        self.w.fault()
        self.w.fault(category=self.w.outage)
        self.login(self.w.supervisor)
        data = self.client.get(f"{API}/reports/summary").data
        self.assertEqual(data["total"], 2)
        self.assertEqual(data["open"], 2)
        self.assertEqual(data["by_ward"], [{"ward": 14, "total": 2, "open": 2, "overdue": 0}])
        self.assertEqual(len(data["by_department"]), 2)
        self.assertIsNone(data["sla"]["met_percent"])

    def test_every_change_writes_history(self):
        fault = self.w.fault()
        self.login(self.w.agent)
        self.client.patch(f"{API}/faults/{fault.id}", {"assigned_to": self.w.tech.id}, format="json")
        self.login(self.w.tech)
        self.client.post(f"{API}/faults/{fault.id}/updates", {"status": S.IN_PROGRESS})
        self.client.post(f"{API}/faults/{fault.id}/updates", {"comment": "Need a bigger pipe"})
        statuses = list(FaultUpdate.objects.filter(fault=fault).values_list("status", flat=True))
        self.assertEqual(statuses, [S.ASSIGNED, S.IN_PROGRESS, S.IN_PROGRESS])
