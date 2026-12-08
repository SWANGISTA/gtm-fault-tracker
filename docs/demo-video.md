# Demo video: script and shot list

**Length:** about 5 minutes. **Viewers:** GTM decision makers, councillors and ICT staff.
The video follows one fault from a resident's phone to a fix, then shows what managers see.

## Before recording

1. Use the deployed site (HTTPS), not a laptop copy. The installed field app needs HTTPS.
2. Prepare the data on the server: `seed_lookups`, `generate_dummy_faults`, then `demo_logins`.
   Write down the three logins it prints: agent, supervisor and technician.
3. Install the field app on an Android phone as the technician, and open the Control Centre
   in a desktop browser as the agent.
4. To have an email to show, set `SMS_BACKEND=faults.sms.ConsoleSMSBackend`, or set up SMTP
   and use your own test address as the resident's email.
5. **Recording:** on the PC, Xbox Game Bar (`Win+Alt+R`) or OBS Studio. On the phone, Android's
   built-in screen recorder. Hide bookmarks and notifications, and zoom the browser to 110–125% so
   text is readable.
6. Use only dummy data. Do not show real phone numbers, emails or passwords on screen.
7. Afterwards: run `demo_logins --lock`.

## Script

| # | Time | Screen | What to say |
|---|---|---|---|
| 1 | 0:00 | Title card: "GTM Fault Tracker", then the home page on a phone | "Today, a burst pipe or a broken streetlight in Tzaneen is reported by phone, and the resident never hears back. The GTM Fault Tracker changes that." |
| 2 | 0:20 | Phone: **Report a fault**. Choose *Water leak*, ward and village, tap **Use my location**, take a photo, tick consent, send | "A resident opens the website. There's no app to download and no account to create. They choose the problem, share their location, add a photo and send." |
| 3 | 0:55 | Phone: the reference number page | "They get a reference number straight away, by SMS or email as well." |
| 4 | 1:10 | Desktop: Control Centre **dashboard**, then the new fault in the **fault list** | "In the Control Centre, agents see every new fault the moment it arrives, along with what is overdue and what still needs someone assigned." |
| 5 | 1:30 | Desktop: fault detail with the photo and the location map. **Assign** it to the technician | "The agent checks the photo and location and assigns a technician from the right department. The deadline comes from the fault type: water leaks within 48 hours." |
| 6 | 1:55 | Phone, installed field app: **My jobs**, open the job, tap **Navigate** | "The technician's phone shows the job, with directions and a button to call the resident." |
| 7 | 2:20 | Phone: turn on airplane mode, mark **In progress**, take an *after* photo, mark **Resolved**. Show the "waiting to send" banner. Turn airplane mode off and the banner clears | "Many sites have no signal. The app saves the update on the phone and sends it by itself when the connection is back." |
| 8 | 3:00 | Phone, resident: **Track**, which shows *Resolved* with **Is it fixed?** buttons. Tap **No** | "The resident is told it's fixed and can confirm it. If they say no, the fault reopens and the manager is alerted, so nothing is closed on paper only." |
| 9 | 3:30 | Desktop: fault history showing every step, who did it and when | "Every step is recorded: who did what, and when." |
| 10 | 3:45 | Desktop, supervisor: **Map** with overdue faults in red, then **Reports** for the last 30 days | "Supervisors see open faults on a map, and how each department and ward is doing against its deadlines." |
| 11 | 4:20 | The weekly summary email or the overdue alert | "Managers get an alert when a fault goes overdue, and a summary every Monday morning." |
| 12 | 4:40 | Closing card: what it costs and the next step (from the pitch) | "It runs on a normal web server, with no per-user licences. We propose a three-month pilot in a few wards." |

## Tips

- Rehearse once, then record each numbered scene as its own clip and join them afterwards. Clipchamp
  comes with Windows.
- Record the voice-over separately in a quiet room, or add captions. Many people watch with the sound off.
- Export at 1080p as an MP4 file and keep it under 100 MB so it can be emailed or shared on WhatsApp.
