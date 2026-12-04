# Parsonix Client Hub

A Flask-based multi-role client portal starter for Parsonix Media. Includes a premium responsive UI, authentication, client/employee account creation, project tracking, invoice tracking, and basic activity logging.

## Stack
- Python + Flask
- Flask-SQLAlchemy + SQLite (default; PostgreSQL supported via `DATABASE_URL`)
- Flask-Login for sessions
- Flask-WTF CSRF protection
- HTML, CSS and vanilla JavaScript

## Run locally

Python 3.10+ recommended.

```bash
python -m venv .venv
# Windows:
.venv\\Scripts\\activate
# macOS/Linux:
source .venv/bin/activate
pip install -r requirements.txt

# Set a strong secret and initial admin password before first run.
# macOS/Linux:
export SECRET_KEY='replace-with-a-long-random-secret'
export ADMIN_PASSWORD='replace-with-a-strong-password'
# Windows PowerShell:
# $env:SECRET_KEY='replace-with-a-long-random-secret'
# $env:ADMIN_PASSWORD='replace-with-a-strong-password'

flask --app app init-db
python app.py
```

Open http://127.0.0.1:5000/login

Initial admin email: `admin@parsonixmedia.com`

Initial admin password: the value supplied in `ADMIN_PASSWORD`. If not supplied, the development-only fallback is `ChangeMe123!`. Change it immediately and never use the fallback in a public deployment.

## Current roles
- **Admin:** manage clients, employees, projects and invoices.
- **Employee:** create projects and update projects they own.
- **Client:** view only their own projects and invoices.

Client records are associated with a client user ID; project and invoice queries for client accounts are scoped to that ID. Admin-only routes are protected server-side. CSRF protection is enabled for forms.

## Important before production / GoDaddy deployment
This is a working MVP starter, not a fully production-hardened SaaS product. Before exposing it publicly:
1. Use a strong randomly generated `SECRET_KEY` and set `COOKIE_SECURE=1` behind HTTPS.
2. Use PostgreSQL or another managed production database and configure backups/migrations.
3. Deploy behind a production WSGI server (e.g. Gunicorn) and reverse proxy; do not use Flask's development server.
4. Add email invitations with single-use expiring tokens and a password reset flow. Current MVP creates accounts with a temporary password; share it through a secure channel, never in plain email.
5. Add account suspension controls, MFA for admins, rate limiting, login audit logs, and stronger employee-to-project assignment workflows.
6. Add private object storage for files; never expose client uploads through public static URLs.
7. Add payment gateway integration only after deciding invoice/tax/payment workflows; current invoice module is manual status tracking, not payment processing.
8. Add automated tests, error monitoring, privacy policy, terms, and a data-retention policy.
9. Review the access-control rules with real client/employee test accounts before importing customer data.

## Current MVP scope
Implemented: login/logout, role-aware dashboard, admin client creation, employee creation, project creation and progress updates, invoice creation/status updates, client-only record filtering, responsive UI and basic activity feed.

Planned next: native Google and Meta OAuth authorization plus scheduled platform data fetching, secure email invitations, password reset, multiple users per client company, meeting calendar, downloadable invoice PDFs, and WhatsApp/email notifications.


## Admin account setup

For local development, the app creates the initial admin account if one does not exist. The default development credential is `admin@parsonixmedia.com` / `ChangeMe123!`. Change this before using real client data, configure a strong `SECRET_KEY`, and do not expose the development setup on a public production server. The app currently uses a development convenience initializer; production deployment should replace it with a one-time secure admin bootstrap.


## Additional workspace features
- Meetings: admins can schedule, edit, cancel, complete and delete meetings; employees see meetings they are invited to and clients see meetings associated with their client account. Meeting dates/times are stored and displayed as IST.
- Project conversations: client change requests are copied into the project conversation; assigned team members can reply and upload the next creative in the same project thread.
- Admin deletion: deleting a client or project removes its related project conversations, meetings, tasks, approvals, documents, invoices and relevant marketing records. Uploaded approval media files for deleted projects are also removed. These are permanent actions.
- Team assignments remain many-to-many: one employee can have multiple projects and one project can have multiple employees.


## Open Parsonix Client Hub on another device on the same Wi-Fi

The app can be hosted on one Windows computer and opened from other phones,
laptops, or desktops connected to the same private Wi-Fi network.

### 1. Install dependencies on the host computer (one time)

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Start the shared LAN server

Double-click `START_ON_WIFI.bat`, or run:

```bash
python run_lan.py
```

The terminal prints two addresses. On the host computer use
`http://127.0.0.1:5000/login`. On another device connected to the same Wi-Fi,
open the printed LAN address, for example `http://192.168.1.25:5000/login`.
Use the actual address printed on your host computer; the example is not fixed.

Keep the host computer switched on, connected to Wi-Fi, and keep the terminal
window running. The other devices connect to the same running app and database;
do not copy the database to each device.

### 3. If Windows Firewall asks

Allow Python on **Private networks only** when Windows asks. If no prompt appears,
an administrator can add a private-network-only rule in Windows Terminal:

```powershell
New-NetFirewallRule -DisplayName "Parsonix Client Hub LAN" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 5000 -Profile Private
```

Do not enable this rule for Public networks. Set the trusted home/office Wi-Fi
network profile to **Private** in Windows Network settings. If the address
does not open, check that both devices are on the same Wi-Fi, guest Wi-Fi or
wireless client isolation is disabled on the router, and port 5000 is allowed.

### LAN access and security notes

- This is for a trusted private LAN, not public internet hosting.
- Anyone on that Wi-Fi who can reach the host and has valid credentials can
  attempt to sign in. Keep user passwords strong and do not share accounts.
- The built-in Flask server is suitable for a small trusted-LAN test/workflow,
  not a hardened public production deployment. Do not port-forward port 5000
  on your router or expose it directly to the internet.
- Use a strong, persistent `SECRET_KEY` and change the initial development
  admin password before using real client information.
- The host computer stores the shared SQLite database (`parsonix.db`) and
  uploaded files (`private_uploads`). Back both up regularly.
- The app must remain running on the host computer for other devices to use it.
- If the host's Wi-Fi IP changes, run `START_ON_WIFI.bat` again and use the
  newly printed address. A DHCP reservation on the router can keep it stable.


## Meeting permissions
Only Admin can create, edit, cancel or delete meetings. A client must be selected for every newly scheduled meeting; internal-only meetings are not available. Clients see meetings linked to their own account, and employees see meetings they are invited to.

## Marketing analytics scope
Reports & Analytics retains Google Business Profile organic insights only. Google Ads, Meta Ads, paid advertising budgets and their UI options have been removed. Existing historical database records are preserved but are not shown in the new Google Business Profile reports.


## Meetings and client access
Only Admin can schedule or edit client meetings. A valid HTTP/HTTPS meeting URL is required. Once scheduled, the meeting and clickable join link are visible in the selected client's Meetings page (and to invited employees). This build does not send external email notifications; the link is shared inside the client portal.

## Reports & analytics
The Reports & Analytics / Google Business Profile feature and its menu option have been removed from the application interface.

## Deploy to Render

This repository includes `render.yaml` for a Render Blueprint deployment.

1. Push the contents of this folder to a private GitHub repository.
2. In Render, choose **New + → Blueprint**, connect the repository, and deploy the blueprint.
3. When prompted, set `ADMIN_PASSWORD` to a strong, unique password. Render generates `SECRET_KEY` automatically. Keep both values private.
4. Wait for the service health check at `/healthz` to pass, then open the Render URL and sign in with `ADMIN_EMAIL` (default `admin@parsonixmedia.com`) and the password you supplied.

### Persistent data and plan

The blueprint uses a **Starter** web service with a 1 GB persistent disk mounted at `/var/data`. The SQLite database and private client uploads are stored there so they survive deploys and restarts. A persistent disk is not available on Render's free web-service plan; do not remove the disk or downgrade to an ephemeral filesystem if you need to retain client records and uploaded media. Back up `/var/data` regularly. The service is configured with one Gunicorn worker because the approval-deadline scheduler runs inside the application process.

### Important operational notes

- Keep the Render service to one instance with one Gunicorn worker unless the approval scheduler is moved to a separate worker process.
- Do not commit `.env`, passwords, database files, or uploaded client media to Git.
- The initial administrator is created only if the database has no administrator. Existing admin passwords are not reset on restart.
- If you later switch to managed PostgreSQL, set `DATABASE_URL` to its internal connection string and plan a data migration from the existing SQLite database. The uploaded files still require persistent storage or private object storage.
- Render deployment does not automatically migrate an existing local `parsonix.db` or `private_uploads` folder. Copy those separately if you have existing real data to preserve.


## Flat repository layout
All HTML templates and frontend assets are kept in the repository root for straightforward GitHub upload. The Flask application loads templates from the root and exposes only approved frontend assets under `/static/`.


## Initial Render administrator credentials

- Email: `admin@parsonixmedia.com`
- Initial password: `Parsonix@8753`

**Security warning:** the initial password is written into `render.yaml` because it was explicitly requested. Keep the GitHub repository **Private**, restrict collaborator access, and change the password after the first successful login. Anyone who can read a public repository containing this file can see the password.

The administrator is created only when that email does not already exist. For security, an existing administrator's password is not overwritten on every restart or redeploy. If you already created this admin account with a different password, this deployment will preserve its existing password.

The Render Blueprint uses a Starter web service and a 1 GB persistent disk. The free Render web-service plan does not support persistent disks. Deploy using **New → Blueprint** from this repository so Render reads `render.yaml`; a manually configured service may continue using an old start command such as `python app.py`.
