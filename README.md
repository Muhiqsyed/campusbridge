# CampusBridge

Muhiq's idea: one study portal used by many colleges, with separate workspaces. A login belongs to one college; no user gets an all-colleges view. This is a local prototype with fictional data and AI-generated implementation, not a production student-records system.

| Role | Access in its own college |
| --- | --- |
| Student | Own profile and attendance; shared notes and help board |
| Teacher | College attendance, notes publishing, and help discussions |
| College admin | Teacher capabilities plus local student and staff account setup |

A signed-in account's college determines access on the server. The browser never gets to select the tenant for a record. Notes, attendance, and discussions are filtered by that college, while SQLite composite foreign keys also prevent an attendance row or discussion reply from pointing across colleges.

## Run on Windows

Python 3.10+ and no external packages. In PowerShell, from this directory:

```powershell
py app.py
```

Open http://127.0.0.1:8000. Use `python` if `py` isn't installed. For a port conflict try `py app.py --port 8001`. Stop with Ctrl+C. The demo creates its own local SQLite file. Don't upload that file or put real data in it.

Demo accounts: `brindavan_student`, `brindavan_teacher`, `brindavan_admin`, `lakeside_student`, `lakeside_teacher`, `lakeside_admin`. Demo-only password: `CampusDemo123!`.

### Five-minute walkthrough

1. Sign in as the Brindavan teacher. Publish a sample note and mark the Brindavan demo student's attendance.
2. Sign out and sign in as the Brindavan student to see the note and your own attendance. Start a Project or Hackathon discussion.
3. Sign in as the Lakeside admin. The Brindavan note, student, and discussion are absent, and a direct Brindavan discussion URL returns not found. Try the reverse direction too.
4. From any college admin account, use Members to create an account scoped to that college only.

Run `py -m unittest -v` to check the browser-facing HTTP endpoints against a temporary database. Coverage includes cross-college reads and writes in both directions, role checks, student-only attendance, form-token checks, and same-college replies.

## Not ready for real student data

Localhost only. Before any pilot, replace demo credentials with managed provisioning and reset, add production HTTPS and secure cookies, rate limits and audit logs, review privacy and retention with participating colleges, and run an independent authorization review. The current prototype supports plain-text notes; uploads, profile sharing, school verification, and moderation workflows are future work.
