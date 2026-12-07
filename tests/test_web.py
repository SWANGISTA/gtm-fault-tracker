import io
import json
import shutil
import tempfile

from django.core.cache import cache
from django.test import TestCase, override_settings
from PIL import Image

from faults import services
from faults.models import Fault, FaultPhoto

from .factories import World

S = Fault.Status
MEDIA = tempfile.mkdtemp()


def jpeg(name="photo.jpg"):
    buf = io.BytesIO()
    Image.new("RGB", (20, 20), "green").save(buf, "JPEG")
    buf.name = name
    buf.seek(0)
    return buf


@override_settings(MEDIA_ROOT=MEDIA)
class WebTestCase(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        cache.clear()
        self.w = World()

    def login(self, user):
        self.client.force_login(user)

    def report_data(self, **overrides):
        data = {"category": self.w.leak.id, "ward": self.w.ward.id, "village": self.w.village.id,
                "description": "Water running down the street", "address": "12 Main Road",
                "reporter_name": "Thabo", "reporter_phone": "082 123 4567", "consent": "on", "website": ""}
        data.update(overrides)
        return data


class ResidentPageTests(WebTestCase):
    def test_pages_open(self):
        for url in ("/", "/report/", "/track/", "/privacy/", "/login/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_report_form_groups_categories_and_tags_villages(self):
        html = self.client.get("/report/").content.decode()
        self.assertIn('<optgroup label="Water and Sanitation">', html)
        self.assertIn(f'data-ward="{self.w.ward.id}"', html)

    def test_report_then_track_then_confirm(self):
        response = self.client.post("/report/", self.report_data(photo=jpeg()))
        self.assertRedirects(response, "/report/done/")
        fault = Fault.objects.get()
        self.assertEqual(fault.channel, Fault.Channel.WEB)
        self.assertEqual(fault.reporter_phone, "0821234567")
        self.assertEqual(fault.photos.get().kind, FaultPhoto.Kind.REPORT)
        self.assertContains(self.client.get("/report/done/"), fault.ref_no)

        response = self.client.post("/track/", {"ref_no": fault.ref_no.lower(), "phone": "+27821234567"})
        self.assertContains(response, fault.ref_no)
        self.assertContains(response, "Logged")
        self.assertNotContains(response, "Is it fixed?")

        services.assign(fault, self.w.tech, self.w.agent)
        services.change_status(fault, S.IN_PROGRESS, self.w.tech)
        services.change_status(fault, S.RESOLVED, self.w.tech, "Replaced pipe")
        response = self.client.post("/track/", {"ref_no": fault.ref_no, "phone": "0821234567"})
        self.assertContains(response, "Is it fixed?")
        self.assertContains(response, "Replaced pipe")

        response = self.client.post("/track/confirm/", {"ref_no": fault.ref_no, "phone": "0821234567",
                                                        "fixed": "no", "comment": "Still leaking"})
        self.assertContains(response, "reopened")
        fault.refresh_from_db()
        self.assertEqual(fault.status, S.REOPENED)

    def test_track_mismatch_gives_one_message(self):
        fault = self.w.fault()
        wrong_phone = self.client.post("/track/", {"ref_no": fault.ref_no, "phone": "0830000000"})
        no_fault = self.client.post("/track/", {"ref_no": "GTM-2026-99999", "phone": "0821234567"})
        for response in (wrong_phone, no_fault):
            self.assertContains(response, "couldn&#x27;t find a fault")

    def test_report_needs_consent_and_valid_phone(self):
        response = self.client.post("/report/", self.report_data(consent="", reporter_phone="123"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please agree")
        self.assertContains(response, "South African phone number")
        self.assertFalse(Fault.objects.exists())

    def test_spam_trap(self):
        self.client.post("/report/", self.report_data(website="http://spam.example"))
        self.assertFalse(Fault.objects.exists())

    def test_report_rate_limit(self):
        for _ in range(10):
            self.client.post("/report/", self.report_data())
        response = self.client.post("/report/", self.report_data())
        self.assertContains(response, "Too many reports")
        self.assertEqual(Fault.objects.count(), 10)

    def test_done_page_needs_a_report(self):
        self.assertRedirects(self.client.get("/report/done/"), "/report/")


class LoginAndAccessTests(WebTestCase):
    def test_login_sends_each_role_to_its_start_page(self):
        for user, target in ((self.w.agent, "/cc/"), (self.w.supervisor, "/cc/"), (self.w.tech, "/field/")):
            self.client.logout()
            response = self.client.post("/login/", {"username": user.username, "password": "pass-12345"},
                                        follow=True)
            self.assertEqual(response.redirect_chain[-1][0], target, user.username)

    def test_pages_need_login(self):
        for url in ("/cc/", "/cc/faults/", "/field/"):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response["Location"].startswith("/login/"))

    def test_roles_stay_in_their_area(self):
        self.login(self.w.tech)
        self.assertEqual(self.client.get("/cc/").status_code, 403)
        self.login(self.w.agent)
        self.assertEqual(self.client.get("/field/").status_code, 403)


class ControlCentreTests(WebTestCase):
    def setUp(self):
        super().setUp()
        self.fault = self.w.fault()
        self.login(self.w.agent)

    def test_dashboard_and_list(self):
        self.assertContains(self.client.get("/cc/"), "Needs assigning")
        response = self.client.get("/cc/faults/", {"status": "logged", "ward": "14", "q": "Leak"})
        self.assertContains(response, self.fault.ref_no)
        self.assertContains(response, "<html", status_code=200)

    def test_htmx_request_returns_only_the_table(self):
        response = self.client.get("/cc/faults/", headers={"HX-Request": "true"})
        self.assertContains(response, self.fault.ref_no)
        self.assertNotContains(response, "<html")

    def test_bad_filter_shows_message(self):
        response = self.client.get("/cc/faults/", {"ordering": "nonsense"})
        self.assertContains(response, "Use logged_at")

    def test_log_a_call(self):
        response = self.client.post("/cc/faults/new/", {
            "category": self.w.outage.id, "ward": self.w.ward.id, "description": "Street dark",
            "reporter_phone": "0721112222", "channel": "phone", "priority": "",
        })
        fault = Fault.objects.latest("pk")
        self.assertRedirects(response, f"/cc/faults/{fault.pk}/")
        self.assertEqual(fault.priority, "urgent")  # category default
        self.assertEqual(fault.updates.get().updated_by, self.w.agent)

    def test_detail_and_actions(self):
        url = f"/cc/faults/{self.fault.pk}/"
        response = self.client.get(url)
        self.assertContains(response, self.fault.ref_no)
        self.assertContains(response, self.w.tech.first_name)  # in the assign list
        self.assertNotContains(response, self.w.power_tech.first_name)  # other department

        self.client.post(url + "assign/", {"technician": self.w.tech.pk})
        self.client.post(url + "priority/", {"priority": "high"})
        self.client.post(url + "note/", {"comment": "Resident phoned again"})
        self.fault.refresh_from_db()
        self.assertEqual((self.fault.status, self.fault.priority, self.fault.assigned_to),
                         (S.ASSIGNED, "high", self.w.tech))
        self.assertTrue(self.fault.updates.filter(comment="Resident phoned again").exists())

    def test_agent_cannot_reject(self):
        response = self.client.post(f"/cc/faults/{self.fault.pk}/status/",
                                    {"status": "rejected", "comment": "x"}, follow=True)
        self.assertContains(response, "Only a supervisor")
        self.fault.refresh_from_db()
        self.assertEqual(self.fault.status, S.LOGGED)

    def test_supervisor_sees_status_buttons_and_rejects(self):
        self.login(self.w.supervisor)
        self.assertContains(self.client.get(f"/cc/faults/{self.fault.pk}/"), 'value="rejected"')
        self.client.post(f"/cc/faults/{self.fault.pk}/status/", {"status": "rejected", "comment": "Private"})
        self.fault.refresh_from_db()
        self.assertEqual(self.fault.status, S.REJECTED)

    def test_link_duplicate(self):
        original = self.w.fault()
        self.client.post(f"/cc/faults/{self.fault.pk}/duplicate/", {"parent_ref_no": original.ref_no.lower()})
        self.fault.refresh_from_db()
        self.assertEqual(self.fault.parent_fault, original)

    def test_unknown_action(self):
        self.assertEqual(self.client.post(f"/cc/faults/{self.fault.pk}/explode/").status_code, 403)


class FieldAppTests(WebTestCase):
    def setUp(self):
        super().setUp()
        self.job = self.w.fault(latitude="-23.833000", longitude="30.163000")
        services.assign(self.job, self.w.tech, self.w.agent)
        self.other = self.w.fault()
        services.assign(self.other, self.w.other_tech, self.w.agent)
        self.login(self.w.tech)

    def test_my_jobs_shows_only_mine(self):
        response = self.client.get("/field/")
        self.assertContains(response, self.job.ref_no)
        self.assertNotContains(response, self.other.ref_no)
        self.assertEqual(self.client.get(f"/field/jobs/{self.other.pk}/").status_code, 404)

    def test_job_page_has_navigation_and_camera(self):
        response = self.client.get(f"/field/jobs/{self.job.pk}/")
        self.assertContains(response, "destination=-23.833000,30.163000")
        self.assertContains(response, 'capture="environment"')
        self.assertContains(response, 'value="in_progress"')

    def test_update_with_photos_then_resolve(self):
        url = f"/field/jobs/{self.job.pk}/"
        response = self.client.post(url, {"status": "in_progress", "comment": "On site", "photo_kind": "before",
                                          "photos": [jpeg("a.jpg"), jpeg("b.jpg")]})
        self.assertRedirects(response, url)
        self.assertEqual(self.job.photos.filter(kind="before").count(), 2)

        response = self.client.post(url, {"status": "resolved", "comment": "", "photo_kind": "after"}, follow=True)
        self.assertContains(response, "Give a reason")
        response = self.client.post(url, {"status": "resolved", "comment": "Fixed", "photo_kind": "after"})
        self.assertRedirects(response, "/field/")
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, S.RESOLVED)

    def test_note_only(self):
        self.client.post(f"/field/jobs/{self.job.pk}/", {"status": "", "comment": "Need a ladder",
                                                         "photo_kind": "after"})
        self.assertTrue(self.job.updates.filter(comment="Need a ladder").exists())

    def test_rejects_non_image_upload(self):
        fake = io.BytesIO(b"not an image")
        fake.name = "x.jpg"
        response = self.client.post(f"/field/jobs/{self.job.pk}/", {"status": "", "comment": "x",
                                                                    "photo_kind": "after", "photos": [fake]})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.job.photos.exists())

    def test_pwa_files(self):
        manifest = self.client.get("/field/manifest.webmanifest")
        self.assertEqual(manifest["Content-Type"], "application/manifest+json")
        data = json.loads(manifest.content)
        self.assertEqual((data["start_url"], data["scope"], data["display"]), ("/field/", "/field/", "standalone"))
        self.assertEqual({i["sizes"] for i in data["icons"]}, {"192x192", "512x512"})

        sw = self.client.get("/field/sw.js")
        self.assertEqual(sw["Content-Type"], "application/javascript")
        self.assertContains(sw, "/static/css/app.css")
        self.assertContains(self.client.get("/field/offline/"), "No connection")
