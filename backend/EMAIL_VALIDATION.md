# Phase 6: local email validation

The Discovery page validates public email contacts only after a team member clicks **Recheck**. Validation is manual and per contact. There is no background or bulk DNS run.

The local `email-validator` library checks address syntax. `dnspython` performs bounded MX, A, and AAAA lookups through the machine's configured DNS resolver. No paid API or API key is required. Each run is appended to `email_verifications`, preserving earlier validation history.

An MX result describes domain mail routing; it does not show that a particular mailbox exists. This CRM does not connect to SMTP servers, test recipient addresses, or infer mailbox deliverability. A positive DNS result therefore keeps the mailbox status **Unknown** and the overall status **Unknown**. Missing MX on a resolving domain is marked **Risky**. DNS failures are **Unknown**, not invalid.

Install the updated backend dependencies, run migrations, and start the backend using the existing local commands:

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe backend\run_migrations.py
.\.venv\Scripts\python.exe backend\main.py
```

`EMAIL_VALIDATION_DNS_TIMEOUT_SECONDS` is optional and defaults to 2 seconds per DNS request, bounded to 0.25–3 seconds. The application makes no automatic DNS requests during import or email discovery.
