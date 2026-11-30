# Outreach Desk

A personal job-outreach manager built with **Python, FastAPI, SQLAlchemy, Jinja2 and PostgreSQL/SQLite**. The interface follows the agreed minimal black/white/grey direction and guided workflow.

## Included in this starter

- Account registration and sign-in with scrypt password hashing.
- Guided onboarding: account → connect email → add/import companies → create campaign.
- Minimal navigation: Overview, Campaigns, Companies, Activity and Settings.
- Company/contact records and CSV import.
- Optional encrypted CV attachment (PDF/DOC/DOCX, up to 5 MB) stored with the campaign and included with Gmail, Outlook or Yahoo sends.
- Campaign builder with ordered initial/follow-up email steps, personalisation fields, send window, timezone, daily limit and recipient selection.
- Review-before-launch screen.
- Gmail OAuth, Microsoft OAuth and Yahoo app-password SMTP account connections.
- Encrypted storage for provider tokens and Yahoo app passwords (Fernet).
- SQLite for local use; PostgreSQL support for deployment.
- Duplicate-enrollment protection for the same email + role across your workspace. Different recruiters at one company remain separate contacts.
- Daily cap and random send time inside the configured local sending window.
- Activity log and manual Reply / Opt out actions to stop queued follow-ups.
- Dry-run mode enabled by default.

## Important limitations

This is a **personal-use MVP / deployment starter**, not a fully production-certified SaaS. Automatic reply detection, automatic bounce detection, automatic unsubscribe processing, CSV export, CV attachments, and provider-specific deliverability monitoring are not implemented yet. Reply/opt-out suppression is manual through Activity. Campaigns should be reviewed and monitored.

Do not enable live sending until you have tested the complete flow with your own mailboxes. Keep daily limits low, contact only relevant recipients, honour opt-outs, and comply with the email provider terms and applicable anti-spam/privacy laws. Random send times do not bypass spam controls.

## 1. Run locally on macOS

You need Python 3.11+.

```bash
cd outreach-desk
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
cp .env.example .env
```

Generate the two secrets:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Paste the first value into `SECRET_KEY` and the second into `ENCRYPTION_KEY` in `.env`. Keep `.env` private and out of GitHub.

Start the app:

```bash
uvicorn app.main:app --reload --port 5001
```

Open http://127.0.0.1:5001. The local scheduler runs with the app when `RUN_SCHEDULER=true`.

## 2. Email provider setup

### Gmail

1. Create a Google Cloud project and enable the Gmail API.
2. Configure the OAuth consent screen for your own testing account.
3. Create an OAuth Client ID of type **Web application**.
4. Add this authorised redirect URI: `http://127.0.0.1:5002/auth/google/callback`.
5. Add `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` to `.env`.
6. Restart the app and choose **Settings → Connect Gmail**.

Scopes requested: `openid`, `email`, and `gmail.send`. Google may require app verification before allowing general public users to connect.

### Outlook / Microsoft 365

1. Register an app in Microsoft Entra admin center.
2. Add a Web redirect URI: `http://127.0.0.1:5002/auth/microsoft/callback`.
3. Create a client secret and configure the supported account types you need.
4. Add `MICROSOFT_CLIENT_ID` and `MICROSOFT_CLIENT_SECRET` to `.env`.
5. Choose **Settings → Connect Outlook**.

The app requests `User.Read`, `Mail.Send`, `offline_access`, and basic identity scopes. Your tenant may require admin consent.

### Yahoo

Yahoo uses SMTP with an app password in this version. Create an app password in Yahoo Account Security, then add it in Settings. The app encrypts it before storing it in the database. Do not enter your normal Yahoo password.

## 3. Dry run first, live sending later

The default is:

```env
SEND_MODE=dry_run
```

In dry-run mode, the scheduler records a message as a dry run but does not send it. This is the safest way to check your campaign flow and logs.

Only after successful provider testing should you change it to:

```env
SEND_MODE=live
```

Restart both the web app and scheduler after changing environment variables. The daily cap is the lower of the application cap (20) and the campaign limit.

## 4. CSV format

Import a UTF-8 CSV with these column names (the first two are required):

```csv
company_name,contact_email,contact_name,role,website,job_url
Example Technologies,recruiter@example.com,Alex Recruiter,Junior Data Engineer,https://example.com,https://example.com/jobs/123
```

## 5. GitHub

```bash
git init
git add .
git commit -m "Initial Outreach Desk build"
```

Create a private GitHub repository, then add its remote and push. The `.gitignore` excludes `.env`, local databases, uploads and Python cache files. Never commit OAuth secrets, encryption keys, tokens, or a database containing personal contacts.

## 6. Recommended hosted deployment

For this version, the most straightforward reliable setup is:

- **GitHub**: source control.
- **Render**: FastAPI web service + separate background scheduler + managed PostgreSQL.
- **Cloudflare**: domain DNS, HTTPS/proxy and basic edge protection.

A separate scheduler process avoids sending the same due message from multiple web workers. `render.yaml` is included as a starting blueprint. In the Render dashboard, configure the same `SECRET_KEY` and `ENCRYPTION_KEY` for both the web and worker services, the PostgreSQL connection string, OAuth client values, public callback URLs, and `SEND_MODE=dry_run`.

For a hosted domain, update OAuth redirect URIs to:

- `https://YOUR_DOMAIN/auth/google/callback`
- `https://YOUR_DOMAIN/auth/microsoft/callback`

Use the exact same public URLs in `.env` / Render environment variables. Set `SESSION_HTTPS_ONLY=true` in production.

Cloudflare can manage the domain and proxy traffic to Render. This codebase uses a conventional Python web process and a separate scheduler; deploying it as a Cloudflare Worker would require a Worker-specific persistence and scheduling adaptation. Cloudflare Workers do support Python and FastAPI, but that is a different runtime/deployment shape.

## 7. Production hardening still required

Before using this for important or unattended outreach, add and test: CSRF protection, login rate limiting, account recovery, robust OAuth refresh/revocation, automatic reply/bounce/opt-out detection, idempotent send locking for multiple scheduler instances, audit logs, backups, data export/deletion, attachment scanning/limits, and monitoring/alerts. Start with one scheduler instance only.

## Useful commands

```bash
# Run web app
uvicorn app.main:app --reload --port 5001

# Run separate scheduler (use this when RUN_SCHEDULER=false in web process)
python -m app.worker

# Health check
curl http://127.0.0.1:5002/health
```
