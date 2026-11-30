from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from urllib.parse import urlencode
import base64, secrets, smtplib, ssl, random, csv, io
from email.message import EmailMessage

import httpx
from fastapi import FastAPI, Request, Depends, Form, HTTPException, UploadFile, File
from fastapi.responses import RedirectResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import select, func
from apscheduler.schedulers.background import BackgroundScheduler

from app.config import settings
from app.db import Base, engine, get_db, SessionLocal
from app.models import User, Company, Contact, Campaign, SequenceStep, Enrollment, MessageLog, EmailAccount
from app.security import hash_password, verify_password, encrypt, decrypt, encrypt_bytes, decrypt_bytes

app = FastAPI(title=settings.app_name)
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key.get_secret_value(), https_only=settings.session_https_only, same_site="lax")
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")
scheduler = BackgroundScheduler(timezone="UTC")

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
MS_AUTH = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize"
MS_TOKEN = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"

@app.on_event("startup")
def startup():
    Base.metadata.create_all(bind=engine)
    if settings.run_scheduler and not scheduler.running:
        scheduler.add_job(process_due_messages, "interval", seconds=45, id="outreach-send-worker", replace_existing=True, max_instances=1)
        scheduler.start()

@app.on_event("shutdown")
def shutdown():
    if scheduler.running: scheduler.shutdown(wait=False)

def current_user(request: Request, db: Session):
    uid = request.session.get("uid")
    if not uid: return None
    return db.get(User, uid)

def page(request: Request, db: Session, template: str, **context):
    user = current_user(request, db)
    if not user: return RedirectResponse("/login", status_code=303)
    accounts = db.scalars(select(EmailAccount).where(EmailAccount.user_id == user.id, EmailAccount.active == True)).all()
    return templates.TemplateResponse(template, {"request": request, "user": user, "accounts": accounts, "active": context.pop("active", "overview"), **context})

def require_user(request: Request, db: Session):
    user = current_user(request, db)
    if not user: raise HTTPException(401, "Please sign in")
    return user

@app.get("/", response_class=HTMLResponse)
def root(request: Request, db: Session = Depends(get_db)):
    if not current_user(request, db): return RedirectResponse("/login", status_code=303)
    user = current_user(request, db)
    companies = db.scalar(select(func.count(Company.id)).where(Company.user_id == user.id)) or 0
    campaigns = db.scalars(select(Campaign).where(Campaign.user_id == user.id).order_by(Campaign.created_at.desc())).all()
    logs = db.scalars(select(MessageLog).where(MessageLog.user_id == user.id).order_by(MessageLog.sent_at.desc()).limit(8)).all()
    stats = {"companies": companies, "campaigns": len(campaigns), "sent": db.scalar(select(func.count(MessageLog.id)).where(MessageLog.user_id == user.id, MessageLog.status == "sent")) or 0, "replies": db.scalar(select(func.count(MessageLog.id)).where(MessageLog.user_id == user.id, MessageLog.status == "replied")) or 0}
    return page(request, db, "overview.html", active="overview", stats=stats, campaigns=campaigns[:5], logs=logs)

@app.get("/register", response_class=HTMLResponse)
def register_page(request: Request): return templates.TemplateResponse("auth.html", {"request": request, "mode": "register", "error": None})

@app.post("/register")
def register(request: Request, email: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    email = email.strip().lower()
    if len(password) < 10: return templates.TemplateResponse("auth.html", {"request": request, "mode": "register", "error": "Use a password with at least 10 characters."}, status_code=400)
    if db.scalar(select(User).where(User.email == email)): return templates.TemplateResponse("auth.html", {"request": request, "mode": "register", "error": "An account with this email already exists."}, status_code=400)
    user = User(email=email, password_hash=hash_password(password)); db.add(user); db.commit(); db.refresh(user)
    request.session["uid"] = user.id
    return RedirectResponse("/onboarding", status_code=303)

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request): return templates.TemplateResponse("auth.html", {"request": request, "mode": "login", "error": None})

@app.post("/login")
def login(request: Request, email: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if not user or not verify_password(password, user.password_hash): return templates.TemplateResponse("auth.html", {"request": request, "mode": "login", "error": "Email or password is incorrect."}, status_code=400)
    request.session.clear(); request.session["uid"] = user.id
    return RedirectResponse("/", status_code=303)

@app.post("/logout")
def logout(request: Request): request.session.clear(); return RedirectResponse("/login", status_code=303)

@app.get("/onboarding", response_class=HTMLResponse)
def onboarding(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user: return RedirectResponse("/login", status_code=303)
    return page(request, db, "onboarding.html", active="overview", company_count=db.scalar(select(func.count(Company.id)).where(Company.user_id == user.id)) or 0)

@app.get("/companies", response_class=HTMLResponse)
def companies(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user: return RedirectResponse("/login", status_code=303)
    items = db.scalars(select(Company).where(Company.user_id == user.id).options(joinedload(Company.contacts)).order_by(Company.name)).unique().all()
    return page(request, db, "companies.html", active="companies", companies=items)

@app.post("/companies")
def add_company(request: Request, name: str = Form(...), website: str = Form(""), contact_name: str = Form(""), contact_email: str = Form(...), role: str = Form("General application"), job_url: str = Form(""), db: Session = Depends(get_db)):
    user = require_user(request, db)
    company = Company(user_id=user.id, name=name.strip(), website=website.strip() or None)
    db.add(company); db.flush()
    db.add(Contact(company_id=company.id, name=contact_name.strip() or None, email=contact_email.strip().lower(), role=role.strip() or "General application", job_url=job_url.strip() or None))
    db.commit(); return RedirectResponse("/companies", status_code=303)

@app.post("/companies/import")
async def import_companies(request: Request, file: UploadFile = File(...), db: Session = Depends(get_db)):
    user = require_user(request, db)
    if not file.filename.lower().endswith(".csv"):
        raise HTTPException(400, "Upload a CSV file")
    raw = await file.read()
    if len(raw) > 2_000_000:
        raise HTTPException(400, "CSV must be smaller than 2 MB")
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        required = {"company_name", "contact_email"}
        if not reader.fieldnames or not required.issubset({h.strip().lower() for h in reader.fieldnames}):
            raise HTTPException(400, "CSV needs company_name and contact_email columns")
        count = 0
        for row in reader:
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
            company_name = row.get("company_name", "")
            email = row.get("contact_email", "").lower()
            if not company_name or not email or "@" not in email: continue
            company = db.scalar(select(Company).where(Company.user_id == user.id, Company.name == company_name))
            if not company:
                company = Company(user_id=user.id, name=company_name, website=row.get("website") or None)
                db.add(company); db.flush()
            existing = db.scalar(select(Contact).where(Contact.company_id == company.id, Contact.email == email, Contact.role == (row.get("role") or "General application")))
            if not existing:
                db.add(Contact(company_id=company.id, name=row.get("contact_name") or None, email=email, role=row.get("role") or "General application", job_url=row.get("job_url") or None)); count += 1
        db.commit()
        return RedirectResponse(f"/companies?imported={count}", status_code=303)
    except UnicodeDecodeError:
        raise HTTPException(400, "CSV must be UTF-8 encoded")

@app.post("/companies/{company_id}/delete")
def delete_company(company_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db); company = db.scalar(select(Company).where(Company.id == company_id, Company.user_id == user.id))
    if company: db.delete(company); db.commit()
    return RedirectResponse("/companies", status_code=303)

@app.get("/campaigns", response_class=HTMLResponse)
def campaigns(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user: return RedirectResponse("/login", status_code=303)
    items = db.scalars(select(Campaign).where(Campaign.user_id == user.id).order_by(Campaign.created_at.desc())).all()
    return page(request, db, "campaigns.html", active="campaigns", campaigns=items)

@app.get("/campaigns/new", response_class=HTMLResponse)
def campaign_new(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user: return RedirectResponse("/login", status_code=303)
    companies = db.scalars(select(Company).where(Company.user_id == user.id).options(joinedload(Company.contacts)).order_by(Company.name)).unique().all()
    return page(request, db, "campaign_builder.html", active="campaigns", campaign=None, companies=companies, selected_contacts=[], steps=[{"subject":"A quick introduction","body":"Hi {{first_name}},\n\nI came across {{company}} and wanted to reach out about {{role}} opportunities. I would appreciate the chance to share how my background could contribute to your team.\n\nI have attached my CV for your review.\n\nBest regards,\n{{your_name}}","delay_days":0}], selected_account="")

@app.post("/campaigns/create")
async def campaign_create(request: Request, name: str = Form(...), sending_account_id: int = Form(0), sending_start: str = Form("09:00"), sending_end: str = Form("16:00"), timezone_name: str = Form("Asia/Karachi"), daily_limit: int = Form(10), contact_ids: list[int] = Form([]), subjects: list[str] = Form([]), bodies: list[str] = Form([]), delays: list[int] = Form([]), attachment: UploadFile | None = File(None), db: Session = Depends(get_db)):
    user = require_user(request, db)
    if sending_end <= sending_start: raise HTTPException(400, "The sending window must end after it starts")
    if not subjects or len(subjects) != len(bodies): raise HTTPException(400, "Add at least one complete email step")
    account = db.scalar(select(EmailAccount).where(EmailAccount.id == sending_account_id, EmailAccount.user_id == user.id, EmailAccount.active == True)) if sending_account_id else None
    attachment_values = {}
    if attachment and attachment.filename:
        allowed = {".pdf": "application/pdf", ".doc": "application/msword", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
        import os
        ext = os.path.splitext(attachment.filename.lower())[1]
        if ext not in allowed: raise HTTPException(400, "CV must be a PDF, DOC or DOCX file")
        data = await attachment.read()
        if len(data) > 5 * 1024 * 1024: raise HTTPException(400, "CV attachment must be 5 MB or smaller")
        attachment_values = {"attachment_name": attachment.filename[:255], "attachment_mime": allowed[ext], "attachment_data_enc": encrypt_bytes(data)}
    campaign = Campaign(user_id=user.id, name=name.strip(), sending_account_id=account.id if account else None, sending_start=sending_start, sending_end=sending_end, timezone=timezone_name, daily_limit=max(1, min(daily_limit, settings.daily_send_limit)), **attachment_values)
    db.add(campaign); db.flush()
    for i, (subject, body) in enumerate(zip(subjects, bodies)):
        if subject.strip() and body.strip(): db.add(SequenceStep(campaign_id=campaign.id, position=i, subject=subject.strip(), body=body, delay_days=max(0, delays[i] if i < len(delays) else (0 if i == 0 else 3))))
    for cid in set(contact_ids):
        contact = db.scalar(select(Contact).join(Company).where(Contact.id == cid, Company.user_id == user.id))
        if not contact: continue
        prior = db.scalar(select(Enrollment).join(Campaign).join(Contact, Enrollment.contact_id == Contact.id).where(Campaign.user_id == user.id, Contact.email == contact.email, func.lower(Contact.role) == contact.role.lower(), Enrollment.status.in_(["queued", "sending", "sent", "dry_run", "replied", "bounced", "opted_out", "completed", "failed"])))
        if not prior: db.add(Enrollment(campaign_id=campaign.id, contact_id=contact.id, current_step=0, status="queued"))
    db.commit()
    return RedirectResponse(f"/campaigns/{campaign.id}/review", status_code=303)

@app.get("/campaigns/{campaign_id}/review", response_class=HTMLResponse)
def campaign_review(campaign_id: int, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user: return RedirectResponse("/login", status_code=303)
    campaign = db.execute(select(Campaign).where(Campaign.id == campaign_id, Campaign.user_id == user.id).options(joinedload(Campaign.steps), joinedload(Campaign.enrollments).joinedload(Enrollment.contact))).unique().scalar_one_or_none()
    if not campaign: raise HTTPException(404)
    return page(request, db, "review.html", active="campaigns", campaign=campaign)

@app.post("/campaigns/{campaign_id}/launch")
def campaign_launch(campaign_id: int, request: Request, confirm: str = Form(""), db: Session = Depends(get_db)):
    user = require_user(request, db); campaign = db.execute(select(Campaign).where(Campaign.id == campaign_id, Campaign.user_id == user.id).options(joinedload(Campaign.enrollments))).unique().scalar_one_or_none()
    if not campaign: raise HTTPException(404)
    if confirm != "yes": raise HTTPException(400, "Review confirmation is required")
    if not campaign.steps: raise HTTPException(400, "Campaign needs at least one email step")
    if not campaign.sending_account_id: raise HTTPException(400, "Connect and select a sending account in Settings before launching")
    campaign.status = "active"
    for enrollment in campaign.enrollments:
        if enrollment.status == "queued": enrollment.next_send_at = next_allowed_send(campaign, datetime.now(timezone.utc), 0)
    db.commit(); return RedirectResponse("/campaigns", status_code=303)

@app.post("/campaigns/{campaign_id}/pause")
def campaign_pause(campaign_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db); campaign = db.scalar(select(Campaign).where(Campaign.id == campaign_id, Campaign.user_id == user.id))
    if campaign: campaign.status = "paused"; db.commit()
    return RedirectResponse("/campaigns", status_code=303)

@app.get("/activity", response_class=HTMLResponse)
def activity(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user: return RedirectResponse("/login", status_code=303)
    logs = db.scalars(select(MessageLog).where(MessageLog.user_id == user.id).order_by(MessageLog.sent_at.desc()).limit(100)).all()
    return page(request, db, "activity.html", active="activity", logs=logs)

@app.post("/contacts/{contact_id}/suppress")
def suppress_contact(contact_id: int, request: Request, status: str = Form(...), db: Session = Depends(get_db)):
    user = require_user(request, db)
    if status not in {"replied", "opted_out", "bounced"}:
        raise HTTPException(400, "Invalid contact status")
    contact = db.scalar(select(Contact).join(Company).where(Contact.id == contact_id, Company.user_id == user.id))
    if not contact: raise HTTPException(404)
    enrollments = db.scalars(select(Enrollment).join(Campaign).where(Campaign.user_id == user.id, Enrollment.contact_id == contact_id, Enrollment.status.in_(["queued", "dry_run"]))).all()
    for enrollment in enrollments:
        enrollment.status = status
        enrollment.next_send_at = None
    latest_log = db.scalar(select(MessageLog).where(MessageLog.user_id == user.id, MessageLog.contact_id == contact_id).order_by(MessageLog.sent_at.desc()).limit(1))
    if latest_log:
        latest_log.status = status
        latest_log.detail = f"Manually marked {status}; queued follow-ups stopped."
    db.commit()
    return RedirectResponse("/activity", status_code=303)

@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user: return RedirectResponse("/login", status_code=303)
    return page(request, db, "settings.html", active="settings", send_mode=settings.send_mode)

@app.post("/settings/yahoo")
def add_yahoo(request: Request, email: str = Form(...), app_password: str = Form(...), db: Session = Depends(get_db)):
    user = require_user(request, db)
    existing = db.scalar(select(EmailAccount).where(EmailAccount.user_id == user.id, EmailAccount.email == email.strip().lower()))
    if existing: existing.smtp_password_enc = encrypt(app_password); existing.active = True
    else: db.add(EmailAccount(user_id=user.id, provider="yahoo", email=email.strip().lower(), smtp_password_enc=encrypt(app_password)))
    db.commit(); return RedirectResponse("/settings", status_code=303)

@app.post("/settings/accounts/{account_id}/delete")
def delete_account(account_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db); account = db.scalar(select(EmailAccount).where(EmailAccount.id == account_id, EmailAccount.user_id == user.id))
    if account: db.delete(account); db.commit()
    return RedirectResponse("/settings", status_code=303)

@app.get("/auth/google")
def google_connect(request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    if not settings.google_client_id: return RedirectResponse("/settings?error=google_not_configured", status_code=303)
    state = secrets.token_urlsafe(24); request.session["oauth_state"] = state; request.session["oauth_provider"] = "google"; request.session["oauth_uid"] = user.id
    params = {"client_id": settings.google_client_id, "redirect_uri": settings.google_redirect_uri, "response_type": "code", "scope": "openid email https://www.googleapis.com/auth/gmail.send", "access_type": "offline", "prompt": "consent", "state": state}
    return RedirectResponse(GOOGLE_AUTH + "?" + urlencode(params))

@app.get("/auth/google/callback")
async def google_callback(request: Request, code: str = "", state: str = "", error: str = "", db: Session = Depends(get_db)):
    if error or not code or state != request.session.get("oauth_state"): return RedirectResponse("/settings?error=google_auth_failed", status_code=303)
    async with httpx.AsyncClient(timeout=20) as client:
        token = await client.post(GOOGLE_TOKEN, data={"code": code, "client_id": settings.google_client_id, "client_secret": settings.google_client_secret, "redirect_uri": settings.google_redirect_uri, "grant_type": "authorization_code"})
        token.raise_for_status(); data = token.json()
        profile = await client.get("https://www.googleapis.com/oauth2/v2/userinfo", headers={"Authorization": f"Bearer {data['access_token']}"}); profile.raise_for_status(); email = profile.json()["email"].lower()
    uid = request.session.get("oauth_uid"); user = db.get(User, uid)
    if not user: return RedirectResponse("/login", status_code=303)
    save_oauth_account(db, user.id, "gmail", email, data)
    request.session.pop("oauth_state", None); request.session.pop("oauth_provider", None); request.session.pop("oauth_uid", None)
    return RedirectResponse("/settings", status_code=303)

@app.get("/auth/microsoft")
def microsoft_connect(request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    if not settings.microsoft_client_id: return RedirectResponse("/settings?error=microsoft_not_configured", status_code=303)
    state = secrets.token_urlsafe(24); request.session["oauth_state"] = state; request.session["oauth_uid"] = user.id
    params = {"client_id": settings.microsoft_client_id, "response_type": "code", "redirect_uri": settings.microsoft_redirect_uri, "response_mode": "query", "scope": "openid profile email offline_access User.Read Mail.Send", "state": state}
    return RedirectResponse(MS_AUTH.format(tenant=settings.microsoft_tenant) + "?" + urlencode(params))

@app.get("/auth/microsoft/callback")
async def microsoft_callback(request: Request, code: str = "", state: str = "", error: str = "", db: Session = Depends(get_db)):
    if error or not code or state != request.session.get("oauth_state"): return RedirectResponse("/settings?error=microsoft_auth_failed", status_code=303)
    async with httpx.AsyncClient(timeout=20) as client:
        token = await client.post(MS_TOKEN.format(tenant=settings.microsoft_tenant), data={"client_id": settings.microsoft_client_id, "client_secret": settings.microsoft_client_secret, "code": code, "redirect_uri": settings.microsoft_redirect_uri, "grant_type": "authorization_code", "scope": "openid profile email offline_access User.Read Mail.Send"})
        token.raise_for_status(); data = token.json()
        profile = await client.get("https://graph.microsoft.com/v1.0/me", headers={"Authorization": f"Bearer {data['access_token']}"}); profile.raise_for_status(); p = profile.json(); email = (p.get("mail") or p.get("userPrincipalName")).lower()
    user = db.get(User, request.session.get("oauth_uid"))
    if not user: return RedirectResponse("/login", status_code=303)
    save_oauth_account(db, user.id, "outlook", email, data)
    request.session.pop("oauth_state", None); request.session.pop("oauth_uid", None)
    return RedirectResponse("/settings", status_code=303)

def save_oauth_account(db, uid, provider, email, data):
    account = db.scalar(select(EmailAccount).where(EmailAccount.user_id == uid, EmailAccount.email == email))
    expires = datetime.now(timezone.utc) + timedelta(seconds=int(data.get("expires_in", 3600)))
    values = dict(provider=provider, email=email, access_token_enc=encrypt(data.get("access_token")), refresh_token_enc=encrypt(data.get("refresh_token")), token_expires_at=expires, active=True)
    if account:
        for k,v in values.items(): setattr(account,k,v)
    else: db.add(EmailAccount(user_id=uid, **values))
    db.commit()

async def refresh_token(db, account):
    refresh = decrypt(account.refresh_token_enc)
    if not refresh: raise RuntimeError("Reconnect this email account")
    if account.provider == "gmail":
        url = GOOGLE_TOKEN; payload = {"client_id":settings.google_client_id,"client_secret":settings.google_client_secret,"refresh_token":refresh,"grant_type":"refresh_token"}
    else:
        url = MS_TOKEN.format(tenant=settings.microsoft_tenant); payload = {"client_id":settings.microsoft_client_id,"client_secret":settings.microsoft_client_secret,"refresh_token":refresh,"grant_type":"refresh_token","scope":"openid profile email offline_access User.Read Mail.Send"}
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(url, data=payload); response.raise_for_status(); data=response.json()
    account.access_token_enc=encrypt(data["access_token"])
    if data.get("refresh_token"): account.refresh_token_enc=encrypt(data["refresh_token"])
    account.token_expires_at=datetime.now(timezone.utc)+timedelta(seconds=int(data.get("expires_in",3600)))
    db.commit(); return data["access_token"]

async def send_message(db, account, recipient, subject, body, attachment_name=None, attachment_mime=None, attachment_data=None):
    if settings.send_mode.lower() != "live":
        return "dry_run", "Dry run: message recorded but not sent. Set SEND_MODE=live after testing."
    if account.provider in ("gmail", "outlook"):
        token = decrypt(account.access_token_enc)
        expires = account.token_expires_at
        if expires and expires.tzinfo is None: expires = expires.replace(tzinfo=timezone.utc)
        if not token or not expires or expires <= datetime.now(timezone.utc)+timedelta(minutes=2): token = await refresh_token(db, account)
        if account.provider == "gmail":
            raw = EmailMessage(); raw["To"] = recipient; raw["From"] = account.email; raw["Subject"] = subject; raw.set_content(body)
            if attachment_data and attachment_name and attachment_mime:
                maintype, subtype = attachment_mime.split("/", 1); raw.add_attachment(attachment_data, maintype=maintype, subtype=subtype, filename=attachment_name)
            encoded = base64.urlsafe_b64encode(raw.as_bytes()).decode().rstrip("=")
            async with httpx.AsyncClient(timeout=25) as client:
                r=await client.post("https://gmail.googleapis.com/gmail/v1/users/me/messages/send",headers={"Authorization":f"Bearer {token}"},json={"raw":encoded}); r.raise_for_status()
        else:
            payload={"message":{"subject":subject,"body":{"contentType":"Text","content":body},"toRecipients":[{"emailAddress":{"address":recipient}}]},"saveToSentItems":True}
            if attachment_data and attachment_name and attachment_mime:
                payload["message"]["attachments"]=[{"@odata.type":"#microsoft.graph.fileAttachment","name":attachment_name,"contentType":attachment_mime,"contentBytes":base64.b64encode(attachment_data).decode()}]
            async with httpx.AsyncClient(timeout=25) as client:
                r=await client.post("https://graph.microsoft.com/v1.0/me/sendMail",headers={"Authorization":f"Bearer {token}"},json=payload); r.raise_for_status()
        return "sent", "Sent through connected provider"
    if account.provider == "yahoo":
        msg=EmailMessage(); msg["From"]=account.email; msg["To"]=recipient; msg["Subject"]=subject; msg.set_content(body)
        if attachment_data and attachment_name and attachment_mime:
            maintype, subtype = attachment_mime.split("/", 1); msg.add_attachment(attachment_data, maintype=maintype, subtype=subtype, filename=attachment_name)
        with smtplib.SMTP_SSL("smtp.mail.yahoo.com",465,context=ssl.create_default_context(),timeout=25) as smtp:
            smtp.login(account.email,decrypt(account.smtp_password_enc)); smtp.send_message(msg)
        return "sent", "Sent through Yahoo SMTP"
    raise RuntimeError("Unsupported sending provider")

def is_within_send_window(campaign, now_utc):
    try: local = now_utc.astimezone(ZoneInfo(campaign.timezone))
    except Exception: local = now_utc.astimezone(ZoneInfo("UTC"))
    start_h, start_m = [int(x) for x in campaign.sending_start.split(":")]
    end_h, end_m = [int(x) for x in campaign.sending_end.split(":")]
    current = local.hour * 60 + local.minute
    start = start_h * 60 + start_m; end = end_h * 60 + end_m
    return start <= current < end

def next_allowed_send(campaign, base_utc, delay_days=0):
    """Choose a random moment inside the configured local sending window."""
    try: zone = ZoneInfo(campaign.timezone)
    except Exception: zone = ZoneInfo("UTC")
    local = base_utc.astimezone(zone) + timedelta(days=delay_days)
    start_h, start_m = [int(x) for x in campaign.sending_start.split(":")]
    end_h, end_m = [int(x) for x in campaign.sending_end.split(":")]
    start = local.replace(hour=start_h, minute=start_m, second=0, microsecond=0)
    end = local.replace(hour=end_h, minute=end_m, second=0, microsecond=0)
    if end <= start: end = start + timedelta(hours=7)
    if local < start: target_start, target_end = start, end
    elif local >= end:
        target_start = start + timedelta(days=1); target_end = end + timedelta(days=1)
    else:
        target_start, target_end = local + timedelta(seconds=20), end
    span = max(20, int((target_end - target_start).total_seconds()))
    return (target_start + timedelta(seconds=random.randint(0, span))).astimezone(timezone.utc)

def render_vars(text, contact, user):
    company = contact.company.name
    replacements={"{{first_name}}":(contact.name or "there").split()[0],"{{company}}":company,"{{role}}":contact.role,"{{your_name}}":user.email.split("@")[0]}
    for key,value in replacements.items(): text=text.replace(key,value)
    return text

async def _process_due():
    db=SessionLocal()
    try:
        now_utc=datetime.now(timezone.utc)
        due=db.scalars(select(Enrollment).join(Campaign).where(Campaign.status=="active",Enrollment.status=="queued",Enrollment.next_send_at<=now_utc).options(joinedload(Enrollment.campaign).joinedload(Campaign.steps),joinedload(Enrollment.campaign).joinedload(Campaign.user),joinedload(Enrollment.contact).joinedload(Contact.company))).unique().all()
        for enrollment in due:
            campaign=enrollment.campaign; user=campaign.user
            if not campaign.sending_account_id: enrollment.status="failed"; continue
            account=db.scalar(select(EmailAccount).where(EmailAccount.id==campaign.sending_account_id,EmailAccount.user_id==user.id,EmailAccount.active==True))
            if not account: enrollment.status="failed"; continue
            if not is_within_send_window(campaign, now_utc):
                enrollment.next_send_at = next_allowed_send(campaign, now_utc, 0)
                db.commit(); continue
            step=next((s for s in campaign.steps if s.position==enrollment.current_step),None)
            if not step: enrollment.status="completed"; continue
            today_count=db.scalar(select(func.count(MessageLog.id)).where(MessageLog.user_id==user.id,MessageLog.status.in_(["sent", "replied", "opted_out", "bounced"]),func.date(MessageLog.sent_at)==now_utc.date())) or 0
            if today_count>=min(campaign.daily_limit,settings.daily_send_limit): enrollment.next_send_at=next_allowed_send(campaign, now_utc, 1); continue
            subject=render_vars(step.subject,enrollment.contact,user); body=render_vars(step.body,enrollment.contact,user)
            log=MessageLog(user_id=user.id,campaign_id=campaign.id,contact_id=enrollment.contact_id,step_position=step.position,status="processing",subject=subject)
            db.add(log); db.flush()
            try:
                status,detail=await send_message(db,account,enrollment.contact.email,subject,body,campaign.attachment_name,campaign.attachment_mime,decrypt_bytes(campaign.attachment_data_enc))
                log.status=status; log.detail=detail
                if status=="dry_run": enrollment.status="dry_run"; enrollment.next_send_at=None
                else:
                    next_step=next((s for s in campaign.steps if s.position==enrollment.current_step+1),None)
                    if next_step:
                        enrollment.current_step+=1; enrollment.next_send_at=next_allowed_send(campaign, now_utc, max(1,next_step.delay_days)); enrollment.status="queued"
                    else: enrollment.status="completed"; enrollment.next_send_at=None
            except Exception as exc:
                log.status="failed"; log.detail=str(exc)[:1000]; enrollment.status="failed"; enrollment.next_send_at=None
            db.commit()
    finally: db.close()

def process_due_messages():
    import asyncio
    asyncio.run(_process_due())

@app.get("/health")
def health(): return {"status":"ok","app":settings.app_name,"send_mode":settings.send_mode}
