from django.test import TestCase

from faults import services
from faults.models import Fault, FaultUpdate
from faults.services import NotAllowed, RuleError

from .factories import World

S = Fault.Status


class StatusRuleTests(TestCase):
    def setUp(self):
        self.w = World()
        self.fault = self.w.fault()

    def assigned(self, tech=None):
        return services.assign(self.fault, tech or self.w.tech, self.w.agent)

    def history(self, fault):
        return list(FaultUpdate.objects.filter(fault=fault).values_list("status", flat=True))

    # --- assignment -------------------------------------------------------

    def test_assign_sets_status_and_logs(self):
        fault = self.assigned()
        self.assertEqual(fault.status, S.ASSIGNED)
        self.assertEqual(fault.assigned_to, self.w.tech)
        self.assertEqual(self.history(fault), [S.ASSIGNED])

    def test_technician_cannot_assign(self):
        with self.assertRaises(NotAllowed):
            services.assign(self.fault, self.w.tech, self.w.tech)

    def test_cannot_assign_to_wrong_department_or_non_technician(self):
        with self.assertRaises(RuleError):
            services.assign(self.fault, self.w.power_tech, self.w.agent)
        with self.assertRaises(RuleError):
            services.assign(self.fault, self.w.agent, self.w.agent)

    # --- technician path --------------------------------------------------

    def test_technician_happy_path(self):
        fault = self.assigned()
        fault = services.change_status(fault, S.IN_PROGRESS, self.w.tech)
        fault = services.change_status(fault, S.ON_HOLD, self.w.tech, "Waiting for a valve")
        fault = services.change_status(fault, S.IN_PROGRESS, self.w.tech)
        fault = services.change_status(fault, S.RESOLVED, self.w.tech, "Replaced the valve")
        self.assertEqual(fault.status, S.RESOLVED)
        self.assertIsNotNone(fault.resolved_at)
        self.assertEqual(fault.resolution_notes, "Replaced the valve")
        self.assertEqual(self.history(fault),
                         [S.ASSIGNED, S.IN_PROGRESS, S.ON_HOLD, S.IN_PROGRESS, S.RESOLVED])

    def test_technician_cannot_skip_steps(self):
        fault = self.assigned()
        with self.assertRaises(RuleError):
            services.change_status(fault, S.RESOLVED, self.w.tech, "done")

    def test_reasons_are_required(self):
        fault = services.change_status(self.assigned(), S.IN_PROGRESS, self.w.tech)
        for status in (S.ON_HOLD, S.RESOLVED):
            with self.assertRaises(RuleError):
                services.change_status(fault, status, self.w.tech, "  ")

    def test_technician_only_updates_own_jobs(self):
        fault = self.assigned()
        with self.assertRaises(NotAllowed):
            services.change_status(fault, S.IN_PROGRESS, self.w.other_tech)

    def test_technician_cannot_close_or_reject(self):
        fault = services.change_status(self.assigned(), S.IN_PROGRESS, self.w.tech)
        with self.assertRaises(NotAllowed):
            services.change_status(fault, S.REJECTED, self.w.tech, "not ours")
        fault = services.change_status(fault, S.RESOLVED, self.w.tech, "fixed")
        with self.assertRaises(NotAllowed):
            services.change_status(fault, S.CLOSED, self.w.tech)

    def test_status_assigned_cannot_be_set_directly(self):
        with self.assertRaises(RuleError):
            services.change_status(self.fault, S.ASSIGNED, self.w.supervisor)

    # --- supervisor and agent ---------------------------------------------

    def test_supervisor_rejects_and_closes(self):
        rejected = services.change_status(self.w.fault(), S.REJECTED, self.w.supervisor, "Private property")
        self.assertEqual(rejected.status, S.REJECTED)
        fault = services.change_status(self.assigned(), S.IN_PROGRESS, self.w.tech)
        fault = services.change_status(fault, S.RESOLVED, self.w.tech, "fixed")
        fault = services.change_status(fault, S.CLOSED, self.w.supervisor)
        self.assertEqual(fault.status, S.CLOSED)

    def test_agent_cannot_change_status(self):
        with self.assertRaises(NotAllowed):
            services.change_status(self.fault, S.REJECTED, self.w.agent, "spam")

    def test_closed_fault_cannot_be_assigned(self):
        services.change_status(self.fault, S.REJECTED, self.w.supervisor, "duplicate")
        with self.assertRaises(RuleError):
            services.assign(self.fault, self.w.tech, self.w.agent)

    # --- resident ---------------------------------------------------------

    def resolved(self):
        fault = services.change_status(self.assigned(), S.IN_PROGRESS, self.w.tech)
        return services.change_status(fault, S.RESOLVED, self.w.tech, "fixed")

    def test_resident_no_reopens(self):
        fault = services.resident_confirm(self.resolved(), fixed=False, comment="Still leaking")
        self.assertEqual(fault.status, S.REOPENED)
        self.assertFalse(fault.resident_confirmed)
        self.assertIsNone(fault.resolved_at)
        self.assertEqual(fault.assigned_to, self.w.tech)  # back on the same technician's list
        fault = services.change_status(fault, S.IN_PROGRESS, self.w.tech)
        self.assertEqual(fault.status, S.IN_PROGRESS)

    def test_resident_yes_keeps_resolved_for_supervisor_to_close(self):
        fault = services.resident_confirm(self.resolved(), fixed=True)
        self.assertEqual(fault.status, S.RESOLVED)
        self.assertTrue(fault.resident_confirmed)

    def test_resident_can_only_confirm_resolved(self):
        with self.assertRaises(RuleError):
            services.resident_confirm(self.fault, fixed=True)

    # --- other rules ------------------------------------------------------

    def test_failed_change_writes_no_history(self):
        before = FaultUpdate.objects.count()
        with self.assertRaises(RuleError):
            services.change_status(self.fault, S.CLOSED, self.w.supervisor)
        self.assertEqual(FaultUpdate.objects.count(), before)
        self.fault.refresh_from_db()
        self.assertEqual(self.fault.status, S.LOGGED)

    def test_link_duplicate_points_at_original(self):
        original, dup1, dup2 = self.w.fault(), self.w.fault(), self.fault
        services.link_duplicate(dup1, original, self.w.agent)
        dup2 = services.link_duplicate(dup2, dup1, self.w.agent)  # linking to a duplicate
        self.assertEqual(dup2.parent_fault, original)
        with self.assertRaises(RuleError):
            services.link_duplicate(original, dup1, self.w.agent)  # would point at itself

    def test_priority_change_logged(self):
        fault = services.set_priority(self.fault, "urgent", self.w.agent)
        self.assertEqual(fault.priority, "urgent")
        self.assertIn("Priority changed", FaultUpdate.objects.filter(fault=fault).last().comment)

    def test_normalize_phone(self):
        for raw in ("082 123 4567", "+27 82 123 4567", "27821234567", "082-123-4567"):
            self.assertEqual(services.normalize_phone(raw), "0821234567")
        for bad in ("12345", "abc", "", "+44 20 7946 0000"):
            with self.assertRaises(RuleError):
                services.normalize_phone(bad)
