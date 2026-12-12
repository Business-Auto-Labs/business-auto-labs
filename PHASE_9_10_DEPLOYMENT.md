# Phase 9 and Phase 10: email preparation and deployment

This guide describes the current implementation and the lowest-cost way to let a small team use the CRM.

## Phase 9: prepare email drafts

The new **Email preparation** page at `/campaigns` uses the existing CRM login and database. Managers and administrators can create campaigns, search eligible leads, and add selected contacts. Team members can see only leads assigned to them and can save or edit drafts for those visible leads.

The server checks public email availability, the lead's Do Not Contact status, and organization email/domain suppressions both when searching and again when adding a contact or saving a personalized draft. A suppression added later hides the email from the campaign view. Campaigns, contacts, and drafts are scoped to the CRM organization. There is no send button, SMTP connection, tracking pixel, paid provider, or automatic outreach.

## Phase 10: security and operating checks

- Configuration, discovery, email discovery, email validation, and qualification API routes now require a CRM session.
- Configuration changes, discovery/import jobs, email lookups, DNS rechecks, and score changes require an administrator or manager.
- Team-member views follow lead assignment visibility, including qualification, public email records, and campaign contacts/drafts.
- CRM session cookies become `Secure` for HTTPS origins. `COOKIE_SECURE=false` is rejected when an HTTPS frontend origin is configured. CORS does not accept wildcard origins.
- The Next.js server can proxy `/api/*` and `/health` to the loopback API so the team uses one HTTPS hostname and the API port does not need public exposure.
- `backend/backup_sqlite.py` takes a consistent SQLite online backup and verifies it. Backups are written under `backend/backups/`, which is ignored by Git.

These controls reduce exposure; they do not provide MFA or replace a protected network boundary. For team access, put the app behind Cloudflare Access (or an equivalent private access gateway), require the team's identities, and retain the CRM's own individual accounts. The initial administrator setup endpoint is intentionally available only until the first workspace administrator exists; protect first-time setup behind Access.

## Free internal hosting recommendation

For a zero-monthly-hosting-cost pilot, keep the CRM, SQLite database, and India Overpass container on one always-on Windows computer and publish only the Next.js port through Cloudflare Tunnel. Tunnel connections start from your computer and do not require opening inbound router ports. Cloudflare Access can restrict the hostname to your team. A domain on Cloudflare is required for a named public hostname. Cloudflare's published free Zero Trust plan supports up to 50 users; check current plan terms before inviting the team ([Tunnel setup](https://developers.cloudflare.com/tunnel/get-started/), [Tunnel connection model](https://developers.cloudflare.com/tunnel/concepts/), [Cloudflare Zero Trust free plan](https://blog.cloudflare.com/teams-plans/)).

This is free hosting only if you already have the computer, internet connection, and domain. The computer must stay powered on, awake, connected to the internet, and running both app processes and Docker. There is no automatic failover. Keep at least one backup copy off that computer.

### Team onboarding limit

Create one CRM account per caller with the `Team member` role. Team members see only leads assigned to them. The current CRM assigns leads from each lead's detail panel one at a time; it does not yet have bulk lead assignment. With a large list, either distribute the filtered CSV for immediate calling or add bulk assignment before expecting the team to work from their CRM accounts. Keep callers as team members rather than managers so they do not receive configuration and team-management access.

### One-hostname layout

Use one protected public hostname, such as `crm.example.com`:

```text
Team browser -- HTTPS + Cloudflare Access --> Cloudflare Tunnel
                                               |
                                               v
                                      Next.js 127.0.0.1:3000
                                               |
                                      server rewrite /api/*
                                               v
                                        FastAPI 127.0.0.1:8000
                                               |
                         SQLite backend/crm.db + Overpass 127.0.0.1:12345
```

Do not create router port-forwarding rules for ports 3000, 8000, or 12345. Keep the API and Overpass on loopback. The Next.js rewrite is configured by `API_PROXY_TARGET`; the browser-facing `NEXT_PUBLIC_API_BASE_URL` should be the same public CRM hostname. This keeps the session cookie first-party and avoids exposing a separate API hostname.

### Setup checklist

1. Make a backup and confirm it passes integrity checking:

   ```powershell
   Set-Location -LiteralPath "C:\Users\n\Desktop\Business Auto Labs"
   .\.venv\Scripts\python.exe backend\backup_sqlite.py
   ```

   Copy the verified file from `backend\backups` to an external drive or another private device. Do not put it in Git or a public cloud folder.

2. Configure a named Cloudflare Tunnel for `crm.example.com` and route it only to `http://127.0.0.1:3000`. Create a Cloudflare Access application for the same hostname and allow only your team's email identities. Do not publish the API port as a second public hostname.

3. Set backend environment values in `backend/.env` or the backend process environment. Replace the example hostname with the exact hostname you configured:

   ```dotenv
   API_HOST=127.0.0.1
   API_PORT=8000
   FRONTEND_ORIGINS=https://crm.example.com
   COOKIE_SECURE=true
   ```

   Keep the existing `DATABASE_URL` unchanged so the app continues using the existing CRM database. Keep `.env` private and out of Git.

4. From the project root, run the migration and start the API:

   ```powershell
   Set-Location -LiteralPath "C:\Users\n\Desktop\Business Auto Labs"
   .\.venv\Scripts\python.exe backend\run_migrations.py
   .\.venv\Scripts\python.exe backend\main.py
   ```

5. In a second PowerShell window, set the production frontend values, build, and start Next.js:

   ```powershell
   Set-Location -LiteralPath "C:\Users\n\Desktop\Business Auto Labs\frontend"
   $env:NEXT_PUBLIC_API_BASE_URL = "https://crm.example.com"
   $env:API_PROXY_TARGET = "http://127.0.0.1:8000"
   npm.cmd run build
   npm.cmd run start
   ```

   `API_PROXY_TARGET` must also be set in the terminal that runs `npm.cmd run start`. The production build embeds `NEXT_PUBLIC_API_BASE_URL`, so rebuild if the hostname changes.

6. Start the existing India Overpass container on the same computer if discovery is needed. Run `backend\overpass\start-india.ps1` from the project root. Discovery will not work if that computer's Overpass container is stopped; CRM, sales, campaign drafts, and existing leads still use the database.

7. From a different device, open `https://crm.example.com`, pass the Cloudflare Access check, and sign in with each person's own CRM account. Verify overview, qualification, filters, CSV export, and campaign drafts. Then stop and restart the backend once and confirm the saved leads remain present.

8. Schedule `backend\backup_sqlite.py` daily using Windows Task Scheduler and copy its output off-device. Test a restore into a separate temporary folder before relying on backups. The script never overwrites an existing backup.

## Free cloud-hosting alternatives

Free cloud tiers are suitable for a demo, not as the only home for calling data. Render's free web services sleep after inactivity and have an ephemeral filesystem, so a SQLite file stored there can disappear across restarts, deploys, or spin-down; its free Postgres database expires after 30 days ([Render limits](https://render.com/docs/free)). Supabase Free can pause after a week of low activity and does not include automatic backups or downloadable backups ([pausing](https://supabase.com/docs/guides/platform/free-project-pausing), [backups](https://supabase.com/docs/guides/platform/backups)). Vercel's Hobby plan is limited to personal, non-commercial use ([Vercel terms](https://vercel.com/legal/terms)). Check provider terms and current limits before choosing a plan.

If you later need the CRM to stay online while your computer is off, plan for a paid always-on host and managed or backed-up database, or keep a dedicated office computer and internet connection. Do not copy the live SQLite file to an ephemeral free web-service filesystem.

## Phase 10 verification commands

Run these commands from the indicated directories. The backend tests create temporary databases and use controlled/fake network responses; they do not alter the live CRM database or send emails.

```powershell
# From the project root
$env:DATABASE_URL = "sqlite:///:memory:"
Set-Location -LiteralPath ".\backend"
..\.venv\Scripts\python.exe -B -m unittest discover -s . -p "test_*.py"

# From frontend
Set-Location -LiteralPath "..\frontend"
npm.cmd exec tsc -- --noEmit --incremental false
npm.cmd run build
```

Always run the CRM API on loopback for the single-computer Tunnel setup. Do not run the API with `API_HOST=0.0.0.0` unless a specific private container network requires it and firewall rules have been reviewed.
