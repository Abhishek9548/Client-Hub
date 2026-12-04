import os
from pathlib import Path
from datetime import datetime, date
from functools import wraps
from flask import Flask, render_template, redirect, url_for, request, flash, abort, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import inspect, text, or_
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import uuid
import io, csv, json, hmac, secrets
from decimal import Decimal, InvalidOperation
from flask import send_file, jsonify
from zoneinfo import ZoneInfo
from apscheduler.schedulers.background import BackgroundScheduler

BASE = os.path.abspath(os.path.dirname(__file__))
APP_ENV = os.environ.get('APP_ENV', 'development').lower()
if APP_ENV == 'production' and not os.environ.get('SECRET_KEY'):
    raise RuntimeError('SECRET_KEY must be configured in production.')
DATA_DIR = os.environ.get('DATA_DIR', BASE)
os.makedirs(DATA_DIR, exist_ok=True)
DEFAULT_DATABASE = 'sqlite:///' + os.path.join(DATA_DIR, 'parsonix.db')
DATABASE_URL = os.environ.get('DATABASE_URL', DEFAULT_DATABASE)
if DATABASE_URL.startswith('postgres://'):
    DATABASE_URL = DATABASE_URL.replace('postgres://', 'postgresql://', 1)
app = Flask(__name__, template_folder=".", static_folder=None)
app.config.update(
    SECRET_KEY=os.environ.get('SECRET_KEY') or 'local-development-only-change-me',
    SQLALCHEMY_DATABASE_URI=DATABASE_URL,
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
    MAX_CONTENT_LENGTH=100 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=os.environ.get('COOKIE_SECURE', '0') == '1',
)
# Flat GitHub layout: templates and public assets live beside app.py.
# Only explicitly approved frontend assets are served; never expose app.py or .env.
PUBLIC_ASSETS = {"style.css", "app.js"} | {p.name for p in (Path(BASE)).glob("*.woff2")}
@app.route("/static/<path:filename>", endpoint="static")
def flat_static(filename):
    if filename not in PUBLIC_ASSETS:
        abort(404)
    return send_from_directory(BASE, filename)


db = SQLAlchemy(app)


@app.get("/healthz")
def healthz():
    """Lightweight Render health check."""
    try:
        db.session.execute(text("SELECT 1"))
        return {"status": "ok"}, 200
    except Exception:
        app.logger.exception("Health check failed")
        return {"status": "unhealthy"}, 503

# Many-to-many assignment: one project can belong to multiple team members.
project_members = db.Table(
    'project_members',
    db.Column('project_id', db.Integer, db.ForeignKey('project.id', ondelete='CASCADE'), primary_key=True),
    db.Column('user_id', db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), primary_key=True),
)

meeting_attendees = db.Table(
    'meeting_attendees',
    db.Column('meeting_id', db.Integer, db.ForeignKey('meeting.id', ondelete='CASCADE'), primary_key=True),
    db.Column('user_id', db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), primary_key=True),
)
login_manager = LoginManager(app)
login_manager.login_view = 'login'
csrf = CSRFProtect(app)
UPLOAD_FOLDER = os.environ.get('UPLOAD_FOLDER', os.path.join(DATA_DIR, 'private_uploads'))
ALLOWED_UPLOADS = {'png','jpg','jpeg','gif','webp','mp4','mov','m4v','webm'}
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(180), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default='client')  # admin, employee, client
    company = db.Column(db.String(160))
    active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    def set_password(self, password): self.password_hash = generate_password_hash(password)
    def check_password(self, password): return check_password_hash(self.password_hash, password)

class Project(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(180), nullable=False)
    service = db.Column(db.String(100), default='Digital Marketing')
    status = db.Column(db.String(40), default='Planning')
    progress = db.Column(db.Integer, default=0)
    due_date = db.Column(db.Date)
    client_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    owner_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    client = db.relationship('User', foreign_keys=[client_id], backref='client_projects')
    owner = db.relationship('User', foreign_keys=[owner_id])
    members = db.relationship('User', secondary=project_members, backref=db.backref('assigned_projects', lazy='select'), lazy='select')

class Task(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(180), nullable=False)
    description = db.Column(db.Text)
    status = db.Column(db.String(40), default='To do', nullable=False)
    priority = db.Column(db.String(20), default='Normal', nullable=False)
    due_date = db.Column(db.Date)
    project_id = db.Column(db.Integer, db.ForeignKey('project.id'), nullable=False)
    assigned_to_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_by_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    project = db.relationship('Project', backref='tasks')
    assigned_to = db.relationship('User', foreign_keys=[assigned_to_id], backref='assigned_tasks')
    created_by = db.relationship('User', foreign_keys=[created_by_id])

class Invoice(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    invoice_no = db.Column(db.String(40), unique=True, nullable=False)
    description = db.Column(db.String(180), nullable=False)
    amount = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(30), default='Pending')
    due_date = db.Column(db.Date)
    client_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    client = db.relationship('User', backref='invoices')

class ContentApproval(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(180), nullable=False)
    content_type = db.Column(db.String(30), nullable=False)  # Reel, Video, Post, Carousel
    caption = db.Column(db.Text)
    filename = db.Column(db.String(255), nullable=False)
    original_filename = db.Column(db.String(255))
    status = db.Column(db.String(30), default='Pending Approval', nullable=False)
    client_feedback = db.Column(db.Text)
    scheduled_date = db.Column(db.Date)
    scheduled_time = db.Column(db.Time)
    approval_deadline = db.Column(db.DateTime)
    approved_at = db.Column(db.DateTime)
    approval_method = db.Column(db.String(30))  # Client Approved / Auto Approved
    project_id = db.Column(db.Integer, db.ForeignKey('project.id'), nullable=False)
    uploaded_by_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    project = db.relationship('Project', backref='content_approvals')
    uploaded_by = db.relationship('User')

class FileDocument(db.Model):
    __tablename__ = 'file_document'
    id = db.Column(db.Integer, primary_key=True)
    content_approval_id = db.Column(db.Integer, db.ForeignKey('content_approval.id'), nullable=False, unique=True)
    title = db.Column(db.String(180), nullable=False)
    filename = db.Column(db.String(255), nullable=False)
    original_filename = db.Column(db.String(255))
    content_type = db.Column(db.String(30), nullable=False)
    project_id = db.Column(db.Integer, db.ForeignKey('project.id'), nullable=False)
    approval_status = db.Column(db.String(30), nullable=False, default='Approved')
    approval_method = db.Column(db.String(30), nullable=False)
    approved_at = db.Column(db.DateTime, nullable=False)
    added_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    content_approval = db.relationship('ContentApproval', backref=db.backref('document_record', uselist=False))
    project = db.relationship('Project')

class ProjectMessage(db.Model):
    __tablename__ = 'project_message'
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey('project.id'), nullable=False, index=True)
    sender_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    message = db.Column(db.Text, nullable=False)
    content_approval_id = db.Column(db.Integer, db.ForeignKey('content_approval.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    project = db.relationship('Project', backref=db.backref('messages', lazy='dynamic', cascade='all, delete-orphan'))
    sender = db.relationship('User')
    content_approval = db.relationship('ContentApproval')

class Meeting(db.Model):
    __tablename__ = 'meeting'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(180), nullable=False)
    agenda = db.Column(db.Text)
    meeting_at = db.Column(db.DateTime, nullable=False, index=True)  # stored as India local time
    duration_minutes = db.Column(db.Integer, nullable=False, default=30)
    meeting_link = db.Column(db.String(500))
    location = db.Column(db.String(240))
    status = db.Column(db.String(30), nullable=False, default='Scheduled')
    client_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    project_id = db.Column(db.Integer, db.ForeignKey('project.id'), nullable=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    client = db.relationship('User', foreign_keys=[client_id])
    project = db.relationship('Project')
    created_by = db.relationship('User', foreign_keys=[created_by_id])
    attendees = db.relationship('User', secondary=meeting_attendees, backref=db.backref('meetings_attending', lazy='select'))


class MarketingCampaign(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    platform = db.Column(db.String(40), nullable=False)  
    name = db.Column(db.String(180), nullable=False)
    objective = db.Column(db.String(100))
    status = db.Column(db.String(30), default='Active', nullable=False)
    external_campaign_id = db.Column(db.String(120))
    start_date = db.Column(db.Date)
    end_date = db.Column(db.Date)
    monthly_budget = db.Column(db.Numeric(12, 2), default=0, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    client = db.relationship('User', backref=db.backref('marketing_campaigns', lazy='dynamic'))

class MarketingMetric(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    campaign_id = db.Column(db.Integer, db.ForeignKey('marketing_campaign.id'), nullable=True, index=True)
    platform = db.Column(db.String(40), nullable=False)
    campaign_name = db.Column(db.String(180), nullable=False, default='Account-level')
    report_date = db.Column(db.Date, nullable=False, index=True)
    spend = db.Column(db.Numeric(12, 2), default=0, nullable=False)
    impressions = db.Column(db.Integer, default=0, nullable=False)
    reach = db.Column(db.Integer, default=0, nullable=False)
    clicks = db.Column(db.Integer, default=0, nullable=False)
    leads = db.Column(db.Integer, default=0, nullable=False)
    conversions = db.Column(db.Integer, default=0, nullable=False)
    calls = db.Column(db.Integer, default=0, nullable=False)
    website_clicks = db.Column(db.Integer, default=0, nullable=False)
    direction_requests = db.Column(db.Integer, default=0, nullable=False)
    profile_views = db.Column(db.Integer, default=0, nullable=False)
    reviews = db.Column(db.Integer, default=0, nullable=False)
    average_rating = db.Column(db.Numeric(3, 2))
    purchases = db.Column(db.Integer, default=0, nullable=False)
    revenue = db.Column(db.Numeric(12, 2), default=0, nullable=False)
    source = db.Column(db.String(20), default='Manual', nullable=False)  # Manual / API / CSV
    external_record_id = db.Column(db.String(160))
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    client = db.relationship('User', backref=db.backref('marketing_metrics', lazy='dynamic'))
    campaign = db.relationship('MarketingCampaign', backref=db.backref('metrics', lazy='dynamic'))

class MarketingBudget(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    platform = db.Column(db.String(40), nullable=False)
    month = db.Column(db.String(7), nullable=False)  # YYYY-MM
    amount = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    client = db.relationship('User', backref=db.backref('marketing_budgets', lazy='dynamic'))
    __table_args__ = (db.UniqueConstraint('client_id', 'platform', 'month', name='uq_marketing_client_platform_month'),)

class Activity(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    message = db.Column(db.String(240), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class UserNotification(db.Model):
    __tablename__ = 'user_notification'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), nullable=False, index=True)
    title = db.Column(db.String(160), nullable=False)
    message = db.Column(db.String(300), nullable=False)
    url = db.Column(db.String(300), nullable=False, default='/approvals')
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)
    read_at = db.Column(db.DateTime)
    user = db.relationship('User', backref=db.backref('notifications', lazy='dynamic', cascade='all, delete-orphan'))

@login_manager.user_loader
def load_user(user_id): return db.session.get(User, int(user_id))

def role_required(*roles):
    def decorator(fn):
        @wraps(fn)
        @login_required
        def wrapped(*args, **kwargs):
            if current_user.role not in roles: abort(403)
            return fn(*args, **kwargs)
        return wrapped
    return decorator

def log(message):
    db.session.add(Activity(message=message))
    db.session.commit()

def remove_meetings(query):
    # Delete meetings and their many-to-many attendee rows explicitly.
    for meeting in query.all():
        db.session.execute(meeting_attendees.delete().where(meeting_attendees.c.meeting_id == meeting.id))
        db.session.delete(meeting)

def employee_can_access_project(project, employee):
    return project.owner_id == employee.id or any(member.id == employee.id for member in project.members)

@app.after_request
def prevent_private_page_caching(response):
    # Avoid showing a stale authenticated dashboard after logout via browser Back.
    if current_user.is_authenticated:
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, private'
        response.headers['Pragma'] = 'no-cache'
        response.headers['Expires'] = '0'
    return response


@app.context_processor
def inject_globals():
    return {'today': date.today(), 'currency': lambda n: f'₹{n:,.0f}'}

def ist_now():
    """Return a naive local timestamp representing India Standard Time."""
    return datetime.now(ZoneInfo('Asia/Kolkata')).replace(tzinfo=None)


def ensure_document_record(item):
    """Add an approved creative to Files & Documents exactly once."""
    if item.status != 'Approved':
        return
    if item.approved_at is None:
        # Legacy approved items predate approval timestamps; retain their creation
        # timestamp as the best available historical reference, without guessing
        # whether the client or a deadline approved them.
        item.approved_at = item.created_at or ist_now()
    if not item.approval_method:
        item.approval_method = 'Previously Approved'
    document = FileDocument.query.filter_by(content_approval_id=item.id).first()
    if document is None:
        document = FileDocument(
            content_approval_id=item.id,
            title=item.title,
            filename=item.filename,
            original_filename=item.original_filename,
            content_type=item.content_type,
            project_id=item.project_id,
            approval_status='Approved',
            approval_method=item.approval_method,
            approved_at=item.approved_at,
        )
        db.session.add(document)
    else:
        document.approval_status = 'Approved'
        document.approval_method = item.approval_method
        document.approved_at = item.approved_at
    return document


def process_expired_approvals():
    """Auto-approve pending content after its deadline, even if the client is offline."""
    now = ist_now()
    expired = ContentApproval.query.filter(
        ContentApproval.status == 'Pending Approval',
        ContentApproval.approval_deadline.isnot(None),
        ContentApproval.approval_deadline <= now,
    ).all()
    changed = 0
    for item in expired:
        item.status = 'Approved'
        item.approved_at = now
        item.approval_method = 'Auto Approved'
        ensure_document_record(item)
        db.session.add(Activity(message=f'Content auto-approved after deadline: {item.title}'))
        changed += 1
    if changed:
        db.session.commit()
    return changed


@app.route('/')
def home():
    if current_user.is_authenticated: return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

@app.route('/login', methods=['GET','POST'])
def login():
    if current_user.is_authenticated: return redirect(url_for('dashboard'))
    if request.method == 'POST':
        email = request.form.get('email','').strip().lower()
        user = User.query.filter_by(email=email, active=True).first()
        if user and user.check_password(request.form.get('password','')):
            login_user(user, remember=bool(request.form.get('remember')))
            return redirect(url_for('dashboard'))
        flash('Email or password is incorrect.', 'error')
    return render_template('login.html')

@app.route('/logout', methods=['POST'])
@login_required
def logout():
    logout_user(); return redirect(url_for('login'))

@app.route('/dashboard')
@login_required
def dashboard():
    process_expired_approvals()
    if current_user.role == 'client':
        projects = Project.query.filter_by(client_id=current_user.id).order_by(Project.created_at.desc()).all()
        invoices = Invoice.query.filter_by(client_id=current_user.id).order_by(Invoice.id.desc()).all()
        return render_template('client_dashboard.html', projects=projects, invoices=invoices)
    if current_user.role == 'employee':
        projects = Project.query.filter(or_(Project.owner_id == current_user.id, Project.members.any(User.id == current_user.id))).order_by(Project.created_at.desc()).all()
        return render_template('employee_dashboard.html', projects=projects)
    projects = Project.query.order_by(Project.created_at.desc()).all()
    clients = User.query.filter_by(role='client').order_by(User.created_at.desc()).all()
    employees = User.query.filter_by(role='employee').all()
    invoices = Invoice.query.order_by(Invoice.id.desc()).all()
    revenue = sum(i.amount for i in invoices if i.status == 'Paid')
    pending = sum(i.amount for i in invoices if i.status == 'Pending')
    activities = Activity.query.order_by(Activity.created_at.desc()).limit(7).all()
    upcoming_meetings = Meeting.query.filter(Meeting.meeting_at >= ist_now(), Meeting.status == 'Scheduled').order_by(Meeting.meeting_at.asc()).limit(5).all()
    return render_template('admin_dashboard.html', projects=projects, clients=clients, employees=employees, invoices=invoices, revenue=revenue, pending=pending, activities=activities, upcoming_meetings=upcoming_meetings)

@app.route('/clients')
@role_required('admin')
def clients(): return render_template('clients.html', clients=User.query.filter_by(role='client').order_by(User.created_at.desc()).all())

@app.route('/clients/new', methods=['GET','POST'])
@role_required('admin')
def new_client():
    if request.method == 'POST':
        email=request.form.get('email','').strip().lower()
        if User.query.filter_by(email=email).first(): flash('That email is already registered.','error')
        else:
            u=User(name=request.form.get('name','').strip(), email=email, company=request.form.get('company','').strip(), role='client')
            password=request.form.get('password','')
            if len(password) < 10: flash('Use a temporary password with at least 10 characters.','error')
            else:
                u.set_password(password); db.session.add(u); db.session.commit(); log(f'Client account created for {u.company or u.name}')
                flash('Client account created. Share the login URL and temporary password securely.','success'); return redirect(url_for('clients'))
    return render_template('new_client.html')

@app.route('/clients/<int:client_id>/edit', methods=['GET', 'POST'])
@role_required('admin')
def edit_client(client_id):
    client = User.query.filter_by(id=client_id, role='client').first_or_404()
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        company = request.form.get('company', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        duplicate = User.query.filter(User.email == email, User.id != client.id).first() if email else None
        if not name or not email:
            flash('Client name and email are required.', 'error')
        elif duplicate:
            flash('That email address is already used by another account.', 'error')
        elif password and len(password) < 10:
            flash('A new password must contain at least 10 characters.', 'error')
        else:
            client.name = name
            client.company = company or None
            client.email = email
            client.active = request.form.get('active') == 'on'
            if password:
                client.set_password(password)
            db.session.commit()
            log(f'Client account updated: {client.company or client.name}')
            flash('Client details updated successfully.', 'success')
            return redirect(url_for('clients'))
    return render_template('edit_client.html', client=client)

@app.route('/clients/<int:client_id>/delete', methods=['POST'])
@role_required('admin')
def delete_client(client_id):
    client = User.query.filter_by(id=client_id, role='client').first_or_404()
    project_ids = [p.id for p in Project.query.filter_by(client_id=client.id).all()]
    stored_files = []
    for project_id in project_ids:
        ProjectMessage.query.filter_by(project_id=project_id).delete(synchronize_session=False)
        remove_meetings(Meeting.query.filter_by(project_id=project_id))
        approvals_for_project = ContentApproval.query.filter_by(project_id=project_id).all()
        stored_files.extend(a.filename for a in approvals_for_project if a.filename)
        approval_ids = [a.id for a in approvals_for_project]
        if approval_ids:
            FileDocument.query.filter(FileDocument.content_approval_id.in_(approval_ids)).delete(synchronize_session=False)
            ContentApproval.query.filter(ContentApproval.id.in_(approval_ids)).delete(synchronize_session=False)
        Task.query.filter_by(project_id=project_id).delete(synchronize_session=False)
        db.session.execute(project_members.delete().where(project_members.c.project_id == project_id))
        Project.query.filter_by(id=project_id).delete(synchronize_session=False)
    Invoice.query.filter_by(client_id=client.id).delete(synchronize_session=False)
    campaign_ids = [c.id for c in MarketingCampaign.query.filter_by(client_id=client.id).all()]
    if campaign_ids:
        MarketingMetric.query.filter(MarketingMetric.campaign_id.in_(campaign_ids)).delete(synchronize_session=False)
    MarketingMetric.query.filter_by(client_id=client.id).delete(synchronize_session=False)
    MarketingCampaign.query.filter_by(client_id=client.id).delete(synchronize_session=False)
    MarketingBudget.query.filter_by(client_id=client.id).delete(synchronize_session=False)
    remove_meetings(Meeting.query.filter_by(client_id=client.id))
    db.session.execute(meeting_attendees.delete().where(meeting_attendees.c.user_id == client.id))
    label = client.company or client.name
    db.session.delete(client)
    db.session.commit()
    for filename in set(stored_files):
        try:
            path = os.path.join(UPLOAD_FOLDER, os.path.basename(filename))
            if os.path.isfile(path): os.remove(path)
        except OSError:
            pass
    log(f'Client permanently deleted: {label}')
    flash('Client and all related projects, invoices, marketing records and uploaded approval files were deleted.', 'success')
    return redirect(url_for('clients'))

@app.route('/team')
@role_required('admin')
def team():
    employees = User.query.filter_by(role='employee').order_by(User.name).all()
    projects = Project.query.order_by(Project.name).all()
    return render_template('team.html', employees=employees, projects=projects)

@app.route('/team/<int:employee_id>/projects', methods=['POST'])
@role_required('admin')
def assign_employee_projects(employee_id):
    employee = User.query.filter_by(id=employee_id, role='employee').first_or_404()
    project_ids = {int(value) for value in request.form.getlist('project_ids') if value.isdigit()}
    selected_projects = Project.query.filter(Project.id.in_(project_ids)).all() if project_ids else []
    if len(selected_projects) != len(project_ids):
        flash('One or more selected projects could not be found.', 'error')
        return redirect(url_for('team'))
    employee.assigned_projects = selected_projects
    db.session.commit()
    log(f'Project assignments updated for {employee.name}: {len(selected_projects)} project(s)')
    flash(f'Projects updated for {employee.name}.', 'success')
    return redirect(url_for('team'))

@app.route('/team/new', methods=['GET','POST'])
@role_required('admin')
def new_employee():
    if request.method == 'POST':
        email=request.form.get('email','').strip().lower(); password=request.form.get('password','')
        if User.query.filter_by(email=email).first(): flash('Email already exists.','error')
        elif len(password)<10: flash('Password must be at least 10 characters.','error')
        else:
            u=User(name=request.form.get('name','').strip(),email=email,role='employee');u.set_password(password);db.session.add(u);db.session.commit();log(f'Employee account created for {u.name}');flash('Employee account created.','success');return redirect(url_for('team'))
    return render_template('new_employee.html')

@app.route('/projects')
@login_required
def projects():
    q=Project.query
    if current_user.role=='client': q=q.filter_by(client_id=current_user.id)
    elif current_user.role=='employee':
        q=q.filter(or_(Project.owner_id == current_user.id, Project.members.any(User.id == current_user.id)))
    active_filter = request.args.get('filter') == 'in_progress'
    if active_filter:
        q=q.filter(Project.status != 'Completed')
    return render_template('projects.html', projects=q.order_by(Project.created_at.desc()).all(), active_filter=active_filter)

@app.route('/projects/new', methods=['GET','POST'])
@role_required('admin','employee')
def new_project():
    if request.method=='POST':
        try:
            client_id = int(request.form.get('client_id', ''))
            progress = max(0, min(100, int(request.form.get('progress', 0))))
            due_date = date.fromisoformat(request.form['due_date']) if request.form.get('due_date') else None
        except (TypeError, ValueError):
            flash('Please enter valid project details.', 'error')
            return redirect(url_for('new_project'))
        if not User.query.filter_by(id=client_id, role='client').first(): abort(400)
        selected_ids = {int(value) for value in request.form.getlist('team_member_ids') if value.isdigit()}
        if current_user.role == 'employee':
            selected_ids = {current_user.id}
        members = User.query.filter(User.id.in_(selected_ids), User.role == 'employee', User.active.is_(True)).all() if selected_ids else []
        if selected_ids and len(members) != len(selected_ids):
            flash('One or more selected team members are invalid or inactive.', 'error')
            return redirect(url_for('new_project'))
        p=Project(name=request.form.get('name','').strip(),service=request.form.get('service',''),status=request.form.get('status','Planning'),progress=progress,client_id=client_id,due_date=due_date,owner_id=current_user.id,members=members)
        db.session.add(p);db.session.commit();log(f'Project created: {p.name}');flash('Project created and team assigned successfully.','success');return redirect(url_for('projects'))
    return render_template('new_project.html', clients=User.query.filter_by(role='client').all(), employees=User.query.filter_by(role='employee', active=True).order_by(User.name).all(), selected_client_id=request.args.get('client_id', type=int))

@app.route('/projects/<int:project_id>/edit', methods=['GET', 'POST'])
@role_required('admin')
def edit_project(project_id):
    project = Project.query.get_or_404(project_id)
    employees = User.query.filter_by(role='employee', active=True).order_by(User.name).all()
    clients = User.query.filter_by(role='client').order_by(User.name).all()
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        client_id = request.form.get('client_id', type=int)
        try:
            progress = max(0, min(100, int(request.form.get('progress', project.progress))))
            due_date = date.fromisoformat(request.form['due_date']) if request.form.get('due_date') else None
        except (TypeError, ValueError):
            flash('Please enter a valid progress value or delivery date.', 'error')
            return redirect(url_for('edit_project', project_id=project.id))
        client = User.query.filter_by(id=client_id, role='client').first() if client_id else None
        if not name or not client:
            flash('Project name and a valid client are required.', 'error')
            return redirect(url_for('edit_project', project_id=project.id))
        selected_ids = {int(value) for value in request.form.getlist('team_member_ids') if value.isdigit()}
        members = User.query.filter(User.id.in_(selected_ids), User.role == 'employee', User.active.is_(True)).all() if selected_ids else []
        if len(members) != len(selected_ids):
            flash('One or more selected team members are invalid or inactive.', 'error')
            return redirect(url_for('edit_project', project_id=project.id))
        project.name = name
        project.client_id = client.id
        project.service = request.form.get('service', project.service)
        project.status = request.form.get('status', project.status)
        project.progress = progress
        project.due_date = due_date
        project.members = members
        db.session.commit()
        log(f'Project details and team assignments updated: {project.name} ({len(members)} team member(s))')
        flash('Project details and team assignments updated successfully.', 'success')
        return redirect(url_for('project_detail', project_id=project.id))
    return render_template('edit_project.html', project=project, clients=clients, employees=employees)

@app.route('/projects/<int:project_id>/delete', methods=['POST'])
@role_required('admin')
def delete_project(project_id):
    project = Project.query.get_or_404(project_id)
    project_name = project.name
    ProjectMessage.query.filter_by(project_id=project.id).delete(synchronize_session=False)
    remove_meetings(Meeting.query.filter_by(project_id=project.id))
    approvals_for_project = ContentApproval.query.filter_by(project_id=project.id).all()
    stored_files = [a.filename for a in approvals_for_project if a.filename]
    approval_ids = [a.id for a in approvals_for_project]
    if approval_ids:
        FileDocument.query.filter(FileDocument.content_approval_id.in_(approval_ids)).delete(synchronize_session=False)
        ContentApproval.query.filter(ContentApproval.id.in_(approval_ids)).delete(synchronize_session=False)
    Task.query.filter_by(project_id=project.id).delete(synchronize_session=False)
    db.session.execute(project_members.delete().where(project_members.c.project_id == project.id))
    db.session.delete(project)
    db.session.commit()
    for filename in set(stored_files):
        try:
            path = os.path.join(UPLOAD_FOLDER, os.path.basename(filename))
            if os.path.isfile(path): os.remove(path)
        except OSError:
            pass
    log(f'Project permanently deleted: {project_name}')
    flash('Project and its tasks, conversations, meetings and approval files were deleted.', 'success')
    return redirect(url_for('projects'))

@app.route('/projects/<int:project_id>')
@login_required
def project_detail(project_id):
    p=Project.query.get_or_404(project_id)
    if current_user.role=='client' and p.client_id!=current_user.id: abort(404)
    if current_user.role=='employee' and not employee_can_access_project(p, current_user): abort(403)
    messages = ProjectMessage.query.filter_by(project_id=p.id).order_by(ProjectMessage.created_at.asc()).all()
    return render_template('project_detail.html', project=p, messages=messages)

@app.route('/projects/<int:project_id>/messages', methods=['POST'])
@login_required
def project_message(project_id):
    project = Project.query.get_or_404(project_id)
    if current_user.role == 'client' and project.client_id != current_user.id: abort(404)
    if current_user.role == 'employee' and not employee_can_access_project(project, current_user): abort(403)
    message = request.form.get('message', '').strip()
    if not message or len(message) > 5000:
        flash('Write a message up to 5,000 characters.', 'error')
    else:
        db.session.add(ProjectMessage(project_id=project.id, sender_id=current_user.id, message=message))
        db.session.commit()
        log(f'{current_user.name} sent a project conversation message on {project.name}')
        flash('Message sent to the project conversation.', 'success')
    return redirect(url_for('project_detail', project_id=project.id) + '#project-conversation')

@app.route('/projects/<int:project_id>/update', methods=['POST'])
@role_required('admin','employee')
def update_project(project_id):
    p=Project.query.get_or_404(project_id)
    if current_user.role=='employee' and not employee_can_access_project(p, current_user): abort(403)
    p.status=request.form.get('status',p.status);p.progress=max(0,min(100,int(request.form.get('progress',p.progress))))
    db.session.commit();log(f'Project updated: {p.name}');flash('Project updated.','success');return redirect(url_for('project_detail',project_id=p.id))

@app.route('/projects/<int:project_id>/tasks/new', methods=['POST'])
@role_required('admin')
def create_task(project_id):
    project = Project.query.get_or_404(project_id)
    title = request.form.get('title', '').strip()
    description = request.form.get('description', '').strip() or None
    assignee_id = request.form.get('assigned_to_id', type=int)
    priority = request.form.get('priority', 'Normal')
    if not title:
        flash('Enter a task title.', 'error')
        return redirect(url_for('project_detail', project_id=project.id))
    if priority not in ['Low', 'Normal', 'High', 'Urgent']:
        priority = 'Normal'
    assignee = User.query.filter_by(id=assignee_id, role='employee', active=True).first() if assignee_id else None
    if assignee_id and not assignee:
        flash('Select an active team member.', 'error')
        return redirect(url_for('project_detail', project_id=project.id))
    due_date_value = request.form.get('due_date', '').strip()
    try:
        due_date = date.fromisoformat(due_date_value) if due_date_value else None
    except ValueError:
        flash('Enter a valid task due date.', 'error')
        return redirect(url_for('project_detail', project_id=project.id))
    task = Task(title=title, description=description, priority=priority, due_date=due_date,
                project_id=project.id, assigned_to_id=assignee.id if assignee else None,
                created_by_id=current_user.id)
    db.session.add(task)
    db.session.commit()
    log(f'Task assigned on {project.name}: {task.title}' + (f' to {assignee.name}' if assignee else ' (unassigned)'))
    flash('Task created and assigned successfully.' if assignee else 'Task created. You can assign it to a team member later.', 'success')
    return redirect(url_for('project_detail', project_id=project.id))


@app.route('/tasks/<int:task_id>/assign', methods=['POST'])
@role_required('admin')
def assign_task(task_id):
    task = Task.query.get_or_404(task_id)
    assignee_id = request.form.get('assigned_to_id', type=int)
    assignee = User.query.filter_by(id=assignee_id, role='employee', active=True).first() if assignee_id else None
    if assignee_id and not assignee:
        flash('Select an active team member.', 'error')
        return redirect(url_for('project_detail', project_id=task.project_id))
    task.assigned_to_id = assignee.id if assignee else None
    db.session.commit()
    log(f'Task assignment updated: {task.title} → {assignee.name if assignee else "Unassigned"}')
    flash('Task assignment updated.', 'success')
    return redirect(url_for('project_detail', project_id=task.project_id))


@app.route('/tasks/<int:task_id>/status', methods=['POST'])
@role_required('admin', 'employee')
def update_task_status(task_id):
    task = Task.query.get_or_404(task_id)
    if current_user.role == 'employee' and task.assigned_to_id != current_user.id:
        abort(403)
    status = request.form.get('status', '')
    if status not in ['To do', 'In Progress', 'In Review', 'Completed', 'Blocked']:
        abort(400)
    task.status = status
    db.session.commit()
    log(f'{current_user.name} updated task "{task.title}" to {status}')
    flash('Task status updated.', 'success')
    return redirect(request.referrer or url_for('project_detail', project_id=task.project_id))


@app.route('/invoices')
@login_required
def invoices():
    q=Invoice.query
    if current_user.role=='client': q=q.filter_by(client_id=current_user.id)
    return render_template('invoices.html', invoices=q.order_by(Invoice.id.desc()).all())

@app.route('/invoices/new', methods=['GET','POST'])
@role_required('admin')
def new_invoice():
    if request.method=='POST':
        inv=Invoice(invoice_no=request.form.get('invoice_no','').strip(),description=request.form.get('description','').strip(),amount=int(request.form.get('amount',0)),status=request.form.get('status','Pending'),client_id=int(request.form.get('client_id')),due_date=date.fromisoformat(request.form['due_date']) if request.form.get('due_date') else None)
        if not User.query.filter_by(id=inv.client_id,role='client').first() or inv.amount<=0: abort(400)
        db.session.add(inv);db.session.commit();log(f'Invoice {inv.invoice_no} created');flash('Invoice created.','success');return redirect(url_for('invoices'))
    return render_template('new_invoice.html',clients=User.query.filter_by(role='client').all())

@app.route('/invoices/<int:invoice_id>/status', methods=['POST'])
@role_required('admin')
def invoice_status(invoice_id):
    inv=Invoice.query.get_or_404(invoice_id);inv.status=request.form.get('status','Pending');db.session.commit();log(f'Invoice {inv.invoice_no} marked {inv.status}');flash('Invoice status updated.','success');return redirect(url_for('invoices'))

@app.route('/notifications/poll')
@login_required
def poll_notifications():
    # Notifications are only intended for the internal Parsonix team.
    if current_user.role not in ('admin', 'employee'):
        return jsonify({'notifications': []})
    query = UserNotification.query.filter_by(user_id=current_user.id, read_at=None).order_by(UserNotification.created_at.asc()).limit(10)
    pending = query.all()
    payload = [{
        'id': item.id, 'title': item.title, 'message': item.message,
        'url': item.url, 'created_at': item.created_at.isoformat()
    } for item in pending]
    if pending:
        now = ist_now()
        for item in pending:
            item.read_at = now
        db.session.commit()
    return jsonify({'notifications': payload})


@app.route('/approvals')
@login_required
def approvals():
    process_expired_approvals()
    q = ContentApproval.query.join(Project)
    if current_user.role == 'client':
        q = q.filter(Project.client_id == current_user.id)
    elif current_user.role == 'employee':
        q = q.filter(or_(Project.owner_id == current_user.id, Project.members.any(User.id == current_user.id)))
    items = q.order_by(ContentApproval.created_at.desc()).all()
    return render_template('approvals.html', items=items)

@app.route('/approvals/new', methods=['GET', 'POST'])
@role_required('admin', 'employee')
def new_approval():
    projects_q = Project.query
    if current_user.role == 'employee':
        projects_q = projects_q.filter(or_(Project.owner_id == current_user.id, Project.members.any(User.id == current_user.id)))
    available_projects = projects_q.order_by(Project.name).all()
    if request.method == 'POST':
        project = Project.query.get_or_404(request.form.get('project_id', type=int))
        if current_user.role == 'employee' and not employee_can_access_project(project, current_user):
            abort(403)
        upload = request.files.get('media')
        title = request.form.get('title', '').strip()
        content_type = request.form.get('content_type', '')
        if content_type not in ['Reel', 'Story', 'Post', 'Carousel']:
            flash('Choose a valid Instagram content type.', 'error')
        elif not title or not upload or not upload.filename:
            flash('Add a title and upload an image or video file.', 'error')
        elif not request.form.get('approval_deadline'):
            flash('Set an approval deadline date and time. Content will auto-approve after this deadline if the client does not respond.', 'error')
        elif '.' not in upload.filename or upload.filename.rsplit('.', 1)[1].lower() not in ALLOWED_UPLOADS:
            flash('Allowed files: images (PNG, JPG, GIF, WEBP) and videos (MP4, MOV, M4V, WEBM).', 'error')
        else:
            deadline = datetime.fromisoformat(request.form['approval_deadline'])
            if deadline <= ist_now():
                flash('Approval deadline must be in the future (IST).', 'error')
                return render_template('new_approval.html', projects=available_projects)
            original = secure_filename(upload.filename)
            stored = uuid.uuid4().hex + '.' + original.rsplit('.', 1)[1].lower()
            upload.save(os.path.join(UPLOAD_FOLDER, stored))
            item = ContentApproval(
                title=title, content_type=content_type,
                caption=request.form.get('caption', '').strip(),
                filename=stored, original_filename=original,
                scheduled_date=date.fromisoformat(request.form['scheduled_date']) if request.form.get('scheduled_date') else None,
                scheduled_time=datetime.strptime(request.form['scheduled_time'], '%H:%M').time() if request.form.get('scheduled_time') else None,
                approval_deadline=deadline,
                project_id=project.id, uploaded_by_id=current_user.id
            )
            db.session.add(item)
            db.session.flush()
            db.session.add(ProjectMessage(project_id=project.id, sender_id=current_user.id,
                message=f'Uploaded a new version for client review: {item.title}', content_approval_id=item.id))
            db.session.commit()
            log(f'Content sent for approval: {item.title}')
            flash('Content uploaded and sent to the client for approval.', 'success')
            return redirect(url_for('approvals'))
    return render_template('new_approval.html', projects=available_projects, selected_project_id=request.args.get('project_id', type=int))

@app.route('/approvals/<int:item_id>/media')
@login_required
def approval_media(item_id):
    item = ContentApproval.query.get_or_404(item_id)
    if current_user.role == 'client' and item.project.client_id != current_user.id:
        abort(404)
    if current_user.role == 'employee' and not employee_can_access_project(item.project, current_user):
        abort(403)
    return send_from_directory(UPLOAD_FOLDER, item.filename, as_attachment=False, download_name=item.original_filename or item.filename)

@app.route('/approvals/<int:item_id>/decision', methods=['POST'])
@role_required('client')
def approval_decision(item_id):
    item = ContentApproval.query.get_or_404(item_id)
    if item.project.client_id != current_user.id:
        abort(404)
    decision = request.form.get('decision')
    if decision not in ['Approved', 'Changes Requested']:
        abort(400)
    # If the deadline has passed, the deadline rule wins even if the scheduler is between runs.
    if item.status == 'Pending Approval' and item.approval_deadline and item.approval_deadline <= ist_now():
        process_expired_approvals()
        flash('The approval deadline has passed. This content was automatically approved.', 'success')
        return redirect(url_for('approvals'))
    if item.status != 'Pending Approval':
        flash('This approval is no longer awaiting a decision.', 'error')
        return redirect(url_for('approvals'))
    item.status = decision
    item.client_feedback = request.form.get('feedback', '').strip() or None
    if decision == 'Changes Requested' and item.client_feedback:
        db.session.add(ProjectMessage(project_id=item.project_id, sender_id=current_user.id,
            message=f'Change request on “{item.title}”: {item.client_feedback}', content_approval_id=item.id))
    if decision == 'Approved':
        item.approved_at = ist_now()
        item.approval_method = 'Client Approved'
        ensure_document_record(item)
        # Notify every admin and only the employees assigned to this project.
        recipients = {u.id: u for u in User.query.filter_by(role='admin', active=True).all()}
        project_team = list(item.project.members)
        if item.project.owner and item.project.owner.role == 'employee':
            project_team.append(item.project.owner)
        for member in project_team:
            if member.role == 'employee' and member.active:
                recipients[member.id] = member
        client_label = item.project.client.company or item.project.client.name
        for recipient in recipients.values():
            db.session.add(UserNotification(
                user_id=recipient.id,
                title='Content approved',
                message=f'{client_label} approved “{item.title}” in {item.project.name}.',
                url=url_for('approvals')
            ))
    db.session.commit()
    log(f'{current_user.company or current_user.name} {decision.lower()} content: {item.title}')
    flash('Your content feedback has been submitted.', 'success')
    return redirect(url_for('approvals'))

@app.route('/documents')
@login_required
def documents():
    process_expired_approvals()
    q = FileDocument.query.join(Project)
    if current_user.role == 'client':
        q = q.filter(Project.client_id == current_user.id)
    elif current_user.role == 'employee':
        q = q.filter(or_(Project.owner_id == current_user.id, Project.members.any(User.id == current_user.id)))
    items = q.order_by(FileDocument.approved_at.desc()).all()
    return render_template('documents.html', items=items)

@app.route('/documents/<int:document_id>/download')
@login_required
def document_download(document_id):
    document = FileDocument.query.get_or_404(document_id)
    if current_user.role == 'client' and document.project.client_id != current_user.id:
        abort(404)
    if current_user.role == 'employee' and not employee_can_access_project(document.project, current_user):
        abort(403)
    return send_from_directory(UPLOAD_FOLDER, document.filename, as_attachment=True,
                               download_name=document.original_filename or document.filename)

# ---------------- Meetings ----------------
@app.route('/meetings')
@role_required('admin', 'employee', 'client')
def meetings():
    q = Meeting.query
    if current_user.role == 'client':
        q = q.filter(Meeting.client_id == current_user.id)
    elif current_user.role == 'employee':
        q = q.filter(Meeting.attendees.any(User.id == current_user.id))
    rows = q.order_by(Meeting.meeting_at.asc()).all()
    clients = User.query.filter_by(role='client', active=True).order_by(User.name).all() if current_user.role == 'admin' else []
    projects = Project.query.order_by(Project.name).all() if current_user.role == 'admin' else []
    employees = User.query.filter_by(role='employee', active=True).order_by(User.name).all() if current_user.role == 'admin' else []
    return render_template('meetings.html', meetings=rows, clients=clients, projects=projects, employees=employees)

@app.route('/meetings/new', methods=['POST'])
@role_required('admin')
def new_meeting():
    title = request.form.get('title', '').strip()
    try:
        meeting_at = datetime.fromisoformat(request.form.get('meeting_at', ''))
        duration = int(request.form.get('duration_minutes', '30'))
    except (TypeError, ValueError):
        flash('Enter a valid meeting date, time and duration.', 'error')
        return redirect(url_for('meetings'))
    client_id = request.form.get('client_id', type=int)
    project_id = request.form.get('project_id', type=int)
    meeting_link = request.form.get('meeting_link', '').strip()
    client = User.query.filter_by(id=client_id, role='client').first() if client_id else None
    project = Project.query.filter_by(id=project_id).first() if project_id else None
    if (not title or not client_id or not client or duration < 5 or duration > 600
            or (project_id and not project) or not meeting_link.startswith(('https://', 'http://'))):
        flash('Choose a client, enter a valid meeting link, and check the title, project and duration.', 'error')
        return redirect(url_for('meetings'))
    if project and project.client_id != client.id:
        flash('The selected project does not belong to that client.', 'error')
        return redirect(url_for('meetings'))
    ids = {int(v) for v in request.form.getlist('attendee_ids') if v.isdigit()}
    attendees = User.query.filter(User.id.in_(ids), User.role == 'employee', User.active.is_(True)).all() if ids else []
    if len(attendees) != len(ids):
        flash('One or more selected team members are invalid.', 'error')
        return redirect(url_for('meetings'))
    meeting = Meeting(title=title, agenda=request.form.get('agenda','').strip() or None,
        meeting_at=meeting_at, duration_minutes=duration, meeting_link=meeting_link,
        location=request.form.get('location','').strip() or None, client_id=client.id,
        project_id=project.id if project else None, created_by_id=current_user.id, attendees=attendees)
    db.session.add(meeting); db.session.commit()
    log(f'Meeting scheduled: {meeting.title}')
    flash('Meeting scheduled successfully.', 'success')
    return redirect(url_for('meetings'))

@app.route('/meetings/<int:meeting_id>/edit', methods=['GET', 'POST'])
@role_required('admin')
def edit_meeting(meeting_id):
    meeting = Meeting.query.get_or_404(meeting_id)
    clients = User.query.filter_by(role='client', active=True).order_by(User.name).all()
    projects = Project.query.order_by(Project.name).all()
    employees = User.query.filter_by(role='employee', active=True).order_by(User.name).all()
    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        try:
            meeting_at = datetime.fromisoformat(request.form.get('meeting_at', ''))
            duration = int(request.form.get('duration_minutes', '30'))
        except (TypeError, ValueError):
            flash('Enter a valid meeting date, time and duration.', 'error')
            return redirect(url_for('edit_meeting', meeting_id=meeting.id))
        client_id = request.form.get('client_id', type=int)
        project_id = request.form.get('project_id', type=int)
        meeting_link = request.form.get('meeting_link', '').strip()
        client = User.query.filter_by(id=client_id, role='client').first() if client_id else None
        project = Project.query.filter_by(id=project_id).first() if project_id else None
        if (not title or not client_id or not client or duration < 5 or duration > 600
                or (project_id and not project) or not meeting_link.startswith(('https://', 'http://'))):
            flash('Choose a client, enter a valid meeting link, and check the title, project and duration.', 'error')
            return redirect(url_for('edit_meeting', meeting_id=meeting.id))
        if project and project.client_id != client.id:
            flash('The selected project does not belong to that client.', 'error')
            return redirect(url_for('edit_meeting', meeting_id=meeting.id))
        ids = {int(v) for v in request.form.getlist('attendee_ids') if v.isdigit()}
        attendees = User.query.filter(User.id.in_(ids), User.role == 'employee', User.active.is_(True)).all() if ids else []
        if len(attendees) != len(ids):
            flash('One or more selected team members are invalid.', 'error')
            return redirect(url_for('edit_meeting', meeting_id=meeting.id))
        meeting.title = title
        meeting.agenda = request.form.get('agenda', '').strip() or None
        meeting.meeting_at = meeting_at
        meeting.duration_minutes = duration
        meeting.meeting_link = meeting_link
        meeting.location = request.form.get('location', '').strip() or None
        meeting.client_id = client.id if client else None
        meeting.project_id = project.id if project else None
        meeting.attendees = attendees
        db.session.commit()
        log(f'Meeting updated: {meeting.title}')
        flash('Meeting updated successfully.', 'success')
        return redirect(url_for('meetings'))
    return render_template('edit_meeting.html', meeting=meeting, clients=clients, projects=projects, employees=employees)

@app.route('/meetings/<int:meeting_id>/status', methods=['POST'])
@role_required('admin')
def update_meeting_status(meeting_id):
    meeting = Meeting.query.get_or_404(meeting_id)
    status = request.form.get('status')
    if status not in ['Scheduled', 'Completed', 'Cancelled']:
        abort(400)
    meeting.status = status; db.session.commit()
    flash('Meeting status updated.', 'success')
    return redirect(url_for('meetings'))

@app.route('/meetings/<int:meeting_id>/delete', methods=['POST'])
@role_required('admin')
def delete_meeting(meeting_id):
    meeting = Meeting.query.get_or_404(meeting_id)
    title = meeting.title
    db.session.execute(meeting_attendees.delete().where(meeting_attendees.c.meeting_id == meeting.id))
    db.session.delete(meeting); db.session.commit()
    log(f'Meeting deleted: {title}')
    flash('Meeting deleted.', 'success')
    return redirect(url_for('meetings'))

@app.route('/settings')
@login_required
def settings(): return render_template('settings.html')


@app.errorhandler(403)
def forbidden(e): return render_template('error.html',code=403,message='You do not have permission to view this page.'),403

@app.cli.command('init-db')
def init_db():
    db.create_all()
    if not User.query.filter_by(email='admin@parsonixmedia.com').first():
        admin=User(name='Parsonix Owner',email='admin@parsonixmedia.com',role='admin');admin.set_password(os.environ.get('ADMIN_PASSWORD','ChangeMe123!'));db.session.add(admin);db.session.commit()
    print('Database ready. Admin: admin@parsonixmedia.com')

def ensure_development_admin():
    """Create/reset the local development admin so first-run login needs no CLI command."""
    email = os.environ.get('ADMIN_EMAIL', 'admin@parsonixmedia.com')
    password = os.environ.get('ADMIN_PASSWORD')
    with app.app_context():
        db.create_all()
        # Lightweight SQLite migration for installations created before scheduled_time existed.
        columns = [column['name'] for column in inspect(db.engine).get_columns('content_approval')]
        migrations = {
            'scheduled_time': 'TIME',
            'approval_deadline': 'TIMESTAMP',
            'approved_at': 'TIMESTAMP',
            'approval_method': 'VARCHAR(30)',
        }
        for column_name, column_type in migrations.items():
            if column_name not in columns:
                db.session.execute(text(f'ALTER TABLE content_approval ADD COLUMN {column_name} {column_type}'))
        db.session.commit()
        # Add task assignment fields to existing installations without losing tasks.
        task_columns = [column['name'] for column in inspect(db.engine).get_columns('task')]
        task_migrations = {
            'description': 'TEXT',
            'priority': "VARCHAR(20) NOT NULL DEFAULT 'Normal'",
            'due_date': 'DATE',
            'assigned_to_id': 'INTEGER REFERENCES user(id)',
            'created_by_id': 'INTEGER REFERENCES user(id)',
            'updated_at': 'TIMESTAMP',
        }
        for column_name, column_type in task_migrations.items():
            if column_name not in task_columns:
                db.session.execute(text(f'ALTER TABLE task ADD COLUMN {column_name} {column_type}'))
        db.session.commit()
        # Migrate legacy project ownership and task assignments into project-level team assignments.
        for legacy_project in Project.query.all():
            if legacy_project.owner and legacy_project.owner.role == 'employee' and legacy_project.owner not in legacy_project.members:
                legacy_project.members.append(legacy_project.owner)
            for legacy_task in Task.query.filter_by(project_id=legacy_project.id).all():
                if legacy_task.assigned_to and legacy_task.assigned_to.role == 'employee' and legacy_task.assigned_to not in legacy_project.members:
                    legacy_project.members.append(legacy_task.assigned_to)
        db.session.commit()
        # Preserve previously approved assets in the new document center.
        for approved_item in ContentApproval.query.filter_by(status='Approved').all():
            ensure_document_record(approved_item)
        db.session.commit()
        admin = User.query.filter_by(email=email).first()
        if admin is None:
            if not password:
                if APP_ENV == 'production' or os.environ.get('RENDER'):
                    raise RuntimeError('Set ADMIN_PASSWORD in the production environment before first deployment.')
                password = 'ChangeMe123!'
            admin = User(name='Parsonix Owner', email=email, role='admin', active=True)
            admin.set_password(password)
            db.session.add(admin)
            db.session.commit()
        # Never reset an existing administrator password on application restart.


# Create the schema and bootstrap an administrator only when one does not exist.
ensure_development_admin()

# Background worker runs independently of client sessions/page views.
# The DB status check and unique document relation make repeated runs idempotent.
scheduler = BackgroundScheduler(timezone='Asia/Kolkata')
scheduler.add_job(lambda: _scheduled_approval_sweep(), 'interval', seconds=30, id='approval_deadline_sweep', max_instances=1, coalesce=True)

def _scheduled_approval_sweep():
    with app.app_context():
        process_expired_approvals()

if os.environ.get('DISABLE_APPROVAL_SCHEDULER', '0') != '1' and not scheduler.running:
    scheduler.start()

if __name__ == '__main__':
    # Bind to all network interfaces so trusted devices on the same Wi-Fi/LAN
    # can open the app using this computer's private IPv4 address.
    # Keep debug/reloader disabled by default to avoid exposing the debugger
    # and starting duplicate background approval schedulers.
    app.run(
        host=os.environ.get('HOST', '0.0.0.0'),
        port=int(os.environ.get('PORT', '5000')),
        debug=os.environ.get('FLASK_DEBUG', '0') == '1',
        use_reloader=False,
    )
