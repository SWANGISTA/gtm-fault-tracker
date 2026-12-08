"""Phase 7: what changes when the app runs on a public server."""

import io
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import RequestFactory, TestCase, override_settings
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import User
from faults import services
from faults.models import FaultPhoto
from web.ratelimit import client_ip

from .factories import World

MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA)
class PrivatePhotoTests(TestCase):
    """Photos show residents' homes, so only the right staff may open them."""

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.w = World()
        self.fault = self.w.fault()
        services.assign(self.fault, self.w.tech, self.w.agent)
        photo = FaultPhoto.objects.create(
            fault=self.fault, file=SimpleUploadedFile("leak.jpg", b"jpeg-bytes", content_type="image/jpeg"))
        self.url = photo.file.url

    def get(self, user=None, **headers):
        if user:
            self.client.force_login(user)
        return self.client.get(self.url, headers=headers)

    def test_photo_links_go_through_the_app(self):
        self.assertTrue(self.url.startswith("/media/faults/"))

    def test_nobody_logged_in_gets_not_found(self):
        self.assertEqual(self.get().status_code, 404)

    def test_control_centre_staff_can_open_it(self):
        for user in (self.w.agent, self.w.supervisor):
            response = self.get(user)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(b"".join(response.streaming_content), b"jpeg-bytes")
            self.assertIn("private", response["Cache-Control"])

    def test_assigned_technician_can_open_it(self):
        self.assertEqual(self.get(self.w.tech).status_code, 200)

    def test_other_technicians_cannot(self):
        self.assertEqual(self.get(self.w.other_tech).status_code, 404)

    def test_api_clients_can_use_their_token(self):
        token = RefreshToken.for_user(self.w.agent).access_token
        self.assertEqual(self.get(Authorization=f"Bearer {token}").status_code, 200)
        self.assertEqual(self.get(Authorization="Bearer not-a-token").status_code, 404)

    def test_unknown_files_are_not_found(self):
        self.client.force_login(self.w.agent)
        self.assertEqual(self.client.get("/media/faults/1/nothing.jpg").status_code, 404)
        self.assertEqual(self.client.get("/media/../config/settings.py").status_code, 404)


class ClientAddressTests(TestCase):
    """Rate limits must count each visitor, not the proxy in front of the app."""

    def request(self, forwarded=None):
        headers = {"REMOTE_ADDR": "172.18.0.5"}  # the proxy's address
        if forwarded:
            headers["HTTP_X_FORWARDED_FOR"] = forwarded
        return RequestFactory().get("/", **headers)

    @override_settings(NUM_PROXIES=0)
    def test_without_a_proxy_the_connection_address_is_used(self):
        self.assertEqual(client_ip(self.request("1.2.3.4")), "172.18.0.5")

    @override_settings(NUM_PROXIES=1)
    def test_behind_one_proxy_the_address_it_saw_is_used(self):
        self.assertEqual(client_ip(self.request("41.0.0.9")), "41.0.0.9")

    @override_settings(NUM_PROXIES=1)
    def test_a_visitor_cannot_fake_their_address(self):
        # The visitor sent "X-Forwarded-For: 9.9.9.9"; the proxy added the real address at the end.
        self.assertEqual(client_ip(self.request("9.9.9.9, 41.0.0.9")), "41.0.0.9")

    @override_settings(NUM_PROXIES=1)
    def test_missing_header_falls_back_to_the_connection(self):
        self.assertEqual(client_ip(self.request()), "172.18.0.5")


class DemoLoginTests(TestCase):
    def setUp(self):
        self.w = World()

    def run_command(self, *args):
        out = io.StringIO()
        call_command("demo_logins", *args, stdout=out)
        return out.getvalue()

    def make_demo(self, username, role):
        user = User.objects.create(username=username, role=role, department=self.w.water)
        user.set_unusable_password()
        user.save()
        return user

    def test_gives_passwords_then_locks_them(self):
        agent = self.make_demo("demo.agent1", User.Role.AGENT)
        idle = self.make_demo("demo.tech11", User.Role.TECHNICIAN)
        busy = self.make_demo("demo.tech12", User.Role.TECHNICIAN)
        services.assign(self.w.fault(), busy, self.w.agent)

        output = self.run_command()
        line = next(row for row in output.splitlines() if "demo.agent1" in row)
        self.assertTrue(self.client.login(username="demo.agent1", password=line.split()[-1]))
        self.assertIn("demo.tech12", output)  # the technician with open jobs, so the field app has work
        self.assertNotIn("demo.tech11", output)
        idle.refresh_from_db()
        self.assertFalse(idle.has_usable_password())

        self.run_command("--lock")
        for user in (agent, busy):
            user.refresh_from_db()
            self.assertFalse(user.has_usable_password())

    def test_real_staff_are_never_touched(self):
        self.make_demo("demo.agent1", User.Role.AGENT)
        self.run_command()
        self.run_command("--lock")
        self.assertTrue(User.objects.get(pk=self.w.agent.pk).has_usable_password())
