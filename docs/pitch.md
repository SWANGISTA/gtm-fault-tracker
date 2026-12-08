# GTM Fault Tracker: a one-page proposal

**For:** Greater Tzaneen Municipality, the Municipal Manager's office, Technical Services and ICT

## The problem

Residents report water leaks, power outages and potholes by phone or in person. Reports are hard to
follow up, residents rarely hear back, and managers cannot easily see what is overdue or which wards
wait longest.

## The solution

A working web system with three parts, built and ready to pilot:

- **Residents** report a fault from any phone browser with a photo and their location, with no app and
  no account. They get a reference number, follow progress, and confirm when it is fixed. If it isn't
  fixed, the fault reopens.
- **The Control Centre** sees every fault as it arrives, assigns it to a technician in the right
  department, and tracks it against a deadline for each type of fault.
- **Technicians** use a phone app that works without signal. It has directions, a camera for
  before-and-after photos, and updates that are sent once the phone is back online.

Managers get a live map, reports by ward and department, alerts when a fault goes overdue, and a weekly
summary. Every step is recorded with who did it and when.

## Why this approach

- **No per-user licences.** It is an ordinary website, so any number of residents and staff can use it.
- **Owned and portable.** It runs on any standard server, including in a South African data centre.
- **Built for POPIA.** It collects only the details it needs, has a consent checkbox and privacy notice,
  limits resident details to staff, and keeps photos private.
- **Tested.** 126 automated tests run on every change. Backups run daily, and a script proves they can be restored.

## Running costs (estimate)

Prices were checked in December 2026 and exclude VAT. Rand amounts assume about R20 to the euro and R18
to the dollar. Confirm them with the providers before budgeting.

| Item | Pilot | Production |
|---|---|---|
| Server | Hetzner CX23, about €6/month (≈ R120) | Azure South Africa North B2s, about $40/month (≈ R720), plus disk and backup storage (≈ R200) |
| Email | Brevo free plan (300 a day): R0 | Brevo Starter, about $9/month (≈ R160) |
| Web address | Subdomain from GTM ICT: R0 | Subdomain from GTM ICT: R0 |
| SMS to residents | Optional | R0.15–R0.50 per SMS |
| **Total, before SMS** | **≈ R120 a month** | **≈ R1,100 a month** |

**SMS:** each fault sends a resident about four messages (reference number, assigned, in progress,
fixed). At 1,000 faults a month, that is about 4,000 SMS, or **R600–R2,000 a month** depending on the
provider. Residents who give an email address can get email instead, at no cost.

## Proposed next step: a three-month pilot

1. **Month 1:** set up in two or three wards and one department (for example Water and Sanitation),
   train the Control Centre agents and technicians, and agree the privacy notice and data retention.
2. **Months 2–3:** run it live, with a monthly report on faults logged, time to fix and resident
   confirmations.
3. **Review:** decide whether to extend it to all wards and departments.

**What we need from GTM:** a project sponsor, a subdomain, the official list of wards and villages, the
fault types with their target fix times, and staff names and roles for the pilot.

---

*A recorded demo is available on request.*
