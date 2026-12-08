import io
import shutil
import tempfile
from datetime import timedelta

from django.test import Client, TestCase, override_settings
from django.utils import timezone
from PIL import Image

from faults import services
from faults.models import Fault, FaultUpdate
from web import reports

from .factories import World

S = Fault.Status
MEDIA = tempfile.mkdtemp()


def jpeg(name="p.jpg"):
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), "red").save(buf, "JPEG")
    buf.name = name
    buf.seek(0)
    return buf


@override_settings(MEDIA_ROOT=MEDIA)
class OfflineSyncTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.w = World()
        self.job = self.w.fault()
        services.assign(self.job, self.w.tech, self.w.agent)
        self.url = f"/field/jobs/{self.job.pk}/sync/"
        self.client.force_login(self.w.tech)

    def post(self, **data):
        payload = {"status": "", "comment": "", "photo_kind": "after"}
        payload.update(data)
        return self.client.post(self.url, payload)

    def test_update_is_saved_and_answers_json(self):
        response = self.post(status="in_progress", comment="On site", client_ref="abc-1", photos=[jpeg()])
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual((data["ok"], data["status"], data["next"]), (True, "in_progress", f"/field/jobs/{self.job.pk}/"))
        self.assertEqual(self.job.photos.count(), 1)

    def test_resolving_sends_the_technician_back_to_the_job_list(self):
        self.post(status="in_progress", client_ref="a")
        data = self.post(status="resolved", comment="Fixed", client_ref="b").json()
        self.assertEqual(data["next"], "/field/")

    def test_a_retried_send_is_applied_once(self):
        for _ in range(3):
            self.assertEqual(self.post(status="in_progress", comment="On site", client_ref="same-id").status_code, 200)
        self.assertEqual(FaultUpdate.objects.filter(fault=self.job, comment="On site").count(), 1)

    def test_old_offline_update_is_marked_with_its_time(self):
        saved_at = (timezone.now() - timedelta(hours=3)).isoformat()
        self.post(comment="No water at site", client_ref="x", saved_at=saved_at)
        self.assertIn("(saved offline at", FaultUpdate.objects.filter(fault=self.job).last().comment)

    def test_rule_refusal_is_reported(self):
        response = self.post(status="resolved", comment="Done", client_ref="y")  # can't skip In progress
        self.assertEqual(response.status_code, 400)
        self.assertIn("cannot move to Resolved", response.json()["error"])
        self.assertFalse(FaultUpdate.objects.filter(client_ref="y").exists())

    def test_reassigned_job_is_refused(self):
        services.assign(self.job, self.w.other_tech, self.w.agent)
        response = self.post(status="in_progress", client_ref="z")
        self.assertEqual(response.status_code, 404)
        self.assertIn("no longer assigned", response.json()["error"])

    def test_logged_out_and_wrong_role_answer_json(self):
        self.client.logout()
        self.assertEqual(self.post(client_ref="q").status_code, 401)
        self.client.force_login(self.w.agent)
        self.assertEqual(self.post(client_ref="q").status_code, 403)

    def test_immediate_send_shows_a_message_on_the_next_page(self):
        self.post(status="in_progress", client_ref="m", immediate="1")
        self.assertContains(self.client.get(f"/field/jobs/{self.job.pk}/"), "Saved. Job is In progress.")

    def test_csrf_token_in_header_is_accepted(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.w.tech)
        client.get("/field/")  # sets the csrftoken cookie
        token = client.cookies["csrftoken"].value
        refused = client.post(self.url, {"comment": "note", "photo_kind": "after"})
        accepted = client.post(self.url, {"comment": "note", "photo_kind": "after", "client_ref": "c"},
                               headers={"X-CSRFToken": token})
        self.assertEqual((refused.status_code, accepted.status_code), (403, 200))

    def test_field_pages_load_the_queue(self):
        page = self.client.get(f"/field/jobs/{self.job.pk}/")
        self.assertContains(page, "js/field-queue.js")
        self.assertContains(page, f'data-sync-url="{self.url}"')
        self.assertContains(page, f'data-user="{self.w.tech.username}"')
        self.assertContains(self.client.get("/field/"), f'data-job-id="{self.job.pk}"')
        sw = self.client.get("/field/sw.js")
        self.assertContains(sw, "importScripts(")
        self.assertContains(sw, 'addEventListener("sync"')


class MapTests(TestCase):
    def setUp(self):
        self.w = World()
        old = timezone.now() - timedelta(hours=72)
        self.late = self.w.fault(latitude="-23.80", longitude="30.10", logged_at=old)
        self.fresh = self.w.fault(latitude="-23.85", longitude="30.20", category=self.w.outage)
        self.no_location = self.w.fault()
        self.closed = self.w.fault(latitude="-23.81", longitude="30.11", status=S.CLOSED)
        self.client.force_login(self.w.agent)

    def refs(self, **params):
        return sorted(f["ref"] for f in self.client.get("/cc/map/data/", params).json()["faults"])

    def test_open_faults_with_a_location_by_default(self):
        self.assertEqual(self.refs(), sorted([self.late.ref_no, self.fresh.ref_no]))

    def test_filters(self):
        self.assertEqual(self.refs(overdue="true"), [self.late.ref_no])
        self.assertEqual(self.refs(department=self.w.power.pk), [self.fresh.ref_no])
        self.assertEqual(self.refs(status="resolved,closed"), [self.closed.ref_no])

    def test_marker_data(self):
        late = next(f for f in self.client.get("/cc/map/data/").json()["faults"] if f["ref"] == self.late.ref_no)
        self.assertTrue(late["overdue"])
        self.assertEqual((late["lat"], late["lng"], late["url"]), (-23.8, 30.1, f"/cc/faults/{self.late.pk}/"))

    def test_page_and_access(self):
        self.assertContains(self.client.get("/cc/map/"), "vendor/leaflet/leaflet.js")
        self.assertContains(self.client.get(f"/cc/faults/{self.late.pk}/"), "js-mini-map")
        self.client.force_login(self.w.tech)
        self.assertEqual(self.client.get("/cc/map/data/").status_code, 403)


class ReportTests(TestCase):
    def setUp(self):
        self.w = World()
        now = timezone.now()
        # Fixed on time, fixed late, open and overdue, open within SLA (water); one outage (power).
        on_time = self.w.fault(logged_at=now - timedelta(days=3))
        Fault.objects.filter(pk=on_time.pk).update(status=S.CLOSED, resolved_at=now - timedelta(days=2, hours=12))
        late = self.w.fault(logged_at=now - timedelta(days=5))
        Fault.objects.filter(pk=late.pk).update(status=S.CLOSED, resolved_at=now - timedelta(days=1))
        self.w.fault(logged_at=now - timedelta(days=4))  # open, overdue (48 h SLA)
        self.w.fault()  # open, within SLA
        self.w.fault(category=self.w.outage, ward=self.w.other_ward)
        self.w.fault(logged_at=now - timedelta(days=60))  # outside the 30-day window

    def test_numbers(self):
        data = reports.build("30")
        self.assertEqual(data["kpis"], {"new": 5, "fixed": 2, "sla_pct": 50, "sla_met": 1, "open": 4, "overdue": 2})
        water = next(d for d in data["departments"] if d["name"] == "Water and Sanitation")
        self.assertEqual((water["open"], water["overdue"], water["on_time"], water["sla_pct"]), (3, 2, 1, 50))
        self.assertEqual(data["top_wards"][0]["number"], 14)
        self.assertEqual(len(data["wards"]), 2)  # every ward, zeros included
        self.assertEqual(len(data["trend"]["points"]), 30)
        self.assertEqual(data["trend"]["total"], 5)

    def test_department_filter(self):
        data = reports.build("90", self.w.power.pk)
        self.assertEqual(data["kpis"]["new"], 1)
        self.assertEqual([d["name"] for d in data["departments"]], ["Electrical Engineering Services"])

    def test_nice_axis_maximum(self):
        for value, expected in ((0, 4), (3, 4), (7, 8), (13, 20), (37, 40), (123, 200)):
            self.assertEqual(reports.nice_max(value), expected, value)

    def test_page_for_supervisors_only(self):
        self.client.force_login(self.w.supervisor)
        page = self.client.get("/cc/reports/", {"period": "7"})
        self.assertContains(page, "New faults per day")
        self.assertContains(page, "Show as table")
        self.assertContains(page, 'href="/cc/reports/"')  # nav link
        self.assertEqual(self.client.get("/cc/reports/", {"period": "bogus"}).status_code, 200)
        self.client.force_login(self.w.agent)
        self.assertEqual(self.client.get("/cc/reports/").status_code, 403)
        self.assertNotContains(self.client.get("/cc/"), 'href="/cc/reports/"')
