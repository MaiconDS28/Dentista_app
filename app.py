import csv
import io
import logging
import os
import secrets
from datetime import date, datetime, time, timedelta
from functools import wraps

from dotenv import load_dotenv
from flask import (
    Flask,
    Response,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import (
    LoginManager,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from flask_mail import Mail
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import func, or_

load_dotenv()

from config import Config
from forms import (
    AdminAppointmentEditForm,
    AppointmentForm,
    ChangePasswordForm,
    DentistForm,
    LoginForm,
    ProtocolLookupForm,
    ServiceForm,
)
from models import (
    ACTIVE_APPOINTMENT_STATUSES,
    ALL_APPOINTMENT_STATUSES,
    Appointment,
    Dentist,
    Service,
    User,
    db,
)
from utils import (
    STATUS_META,
    build_confirmation_text,
    build_ics_calendar,
    build_reminder_text,
    build_whatsapp_link,
    format_date_br,
    format_datetime_br,
    format_phone_br,
    format_time_br,
    generate_protocol_code,
    get_available_slots,
    is_safe_redirect_url,
    normalize_phone,
    sanitize_csv_cell,
    send_email,
    send_whatsapp,
    slugify,
    validate_business_hours,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("dentista_app")


def _seed_initial_data(app: Flask) -> None:
    db.create_all()

    # Usuário administrador padrão
    admin_username = app.config["ADMIN_USERNAME"]
    if not User.query.filter_by(username=admin_username).first():
        configured_password = app.config.get("ADMIN_PASSWORD")
        using_fallback = not bool(configured_password)
        initial_password = configured_password or "Admin@2026"
        admin = User(
            username=admin_username,
            full_name="Administrador da Clínica",
            is_admin=True,
            must_change_password=using_fallback,
        )
        admin.set_password(initial_password)
        db.session.add(admin)
        if using_fallback and not app.config.get("TESTING"):
            logger.warning(
                "ADMIN_PASSWORD não definido no ambiente. Usuário '%s' criado com senha inicial padrão — altere em /admin/configuracoes.",
                admin_username,
            )

    # Profissionais iniciais
    if Dentist.query.count() == 0:
        dentists = [
            Dentist(
                name="Dra. Camila Mendes",
                cro="CRO-DF 12480",
                specialty="Clínica Geral e Estética Dental",
                bio="Especialista em odontologia estética, reabilitação oral e prevenção personalizada com foco em conforto.",
                avatar_color="#0f766e",
                is_active=True,
            ),
            Dentist(
                name="Dr. Rafael Oliveira",
                cro="CRO-DF 15892",
                specialty="Ortodontia e Implantodontia",
                bio="Atuação com alinhadores transparentes, aparelhos autoligados e planejamento digital de implantes.",
                avatar_color="#0369a1",
                is_active=True,
            ),
            Dentist(
                name="Dra. Beatriz Costa",
                cro="CRO-DF 14321",
                specialty="Endodontia e Odontopediatria",
                bio="Atendimento humanizado para crianças e adultos com tecnologia minimamente invasiva.",
                avatar_color="#4338ca",
                is_active=True,
            ),
        ]
        db.session.add_all(dentists)

    # Serviços iniciais
    if Service.query.count() == 0:
        services = [
            Service(
                name="Avaliação Odontológica Completa",
                slug="avaliacao-completa",
                description="Exame clínico detalhado, diagnóstico preventivo e plano de tratamento personalizado.",
                duration_minutes=30,
                price_cents=15000,
                icon="bi-clipboard2-pulse",
                is_active=True,
            ),
            Service(
                name="Limpeza e Profilaxia",
                slug="limpeza-profilaxia",
                description="Remoção de tártaro com ultrassom, jato de bicarbonato, polimento e aplicação de flúor.",
                duration_minutes=45,
                price_cents=22000,
                icon="bi-stars",
                is_active=True,
            ),
            Service(
                name="Clareamento Dental",
                slug="clareamento-dental",
                description="Sessão supervisionada para recuperação do brilho natural com proteção gengival.",
                duration_minutes=60,
                price_cents=48000,
                icon="bi-brightness-high",
                is_active=True,
            ),
            Service(
                name="Restauração Estética",
                slug="restauracao-estetica",
                description="Reconstrução dentária com resina composta de alta durabilidade e cor natural.",
                duration_minutes=45,
                price_cents=26000,
                icon="bi-shield-check",
                is_active=True,
            ),
            Service(
                name="Manutenção Ortodôntica",
                slug="manutencao-ortodontica",
                description="Acompanhamento mensal de aparelho fixo ou alinhadores invisíveis.",
                duration_minutes=30,
                price_cents=19000,
                icon="bi-sliders2",
                is_active=True,
            ),
            Service(
                name="Atendimento de Urgência",
                slug="atendimento-urgencia",
                description="Alívio imediato para dor de dente, fraturas, inchaço ou sensibilidade aguda.",
                duration_minutes=30,
                price_cents=24000,
                icon="bi-lightning-charge",
                is_active=True,
            ),
        ]
        db.session.add_all(services)

    db.session.commit()


def _generate_unique_protocol() -> str:
    for _ in range(10):
        code = generate_protocol_code("ODN")
        if not Appointment.query.filter_by(protocol_code=code).first():
            return code
    return generate_protocol_code("ODN")


def create_app(config_class=Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_class)

    db.init_app(app)
    mail = Mail(app)
    csrf = CSRFProtect(app)
    limiter = Limiter(
        key_func=get_remote_address,
        app=app,
        default_limits=["300 per hour"],
        storage_uri=app.config.get("RATELIMIT_STORAGE_URI", "memory://"),
        enabled=app.config.get("RATELIMIT_ENABLED", True),
    )
    app.mail = mail
    app.csrf = csrf
    app.limiter = limiter

    login_manager = LoginManager(app)
    login_manager.login_view = "login"
    login_manager.login_message = "Faça login para acessar a área administrativa."
    login_manager.login_message_category = "warning"

    @login_manager.user_loader
    def load_user(user_id):
        try:
            return db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None

    with app.app_context():
        _seed_initial_data(app)

    # Decorators & helpers
    def admin_required(fn):
        @wraps(fn)
        @login_required
        def wrapper(*args, **kwargs):
            if not getattr(current_user, "is_admin", False):
                abort(403)
            return fn(*args, **kwargs)

        return wrapper

    def is_api_admin_authorized() -> bool:
        if current_user.is_authenticated and getattr(current_user, "is_admin", False):
            return True
        configured_token = (app.config.get("API_ADMIN_TOKEN") or "").strip()
        if not configured_token:
            return False
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return False
        provided = auth_header[7:].strip()
        return secrets.compare_digest(provided, configured_token)

    def api_admin_required(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not is_api_admin_authorized():
                return jsonify({"error": "Autenticação administrativa necessária."}), 401
            return fn(*args, **kwargs)

        return wrapper

    def populate_booking_choices(form, include_inactive=False):
        s_query = Service.query.order_by(Service.name)
        d_query = Dentist.query.order_by(Dentist.name)
        if not include_inactive:
            s_query = s_query.filter_by(is_active=True)
            d_query = d_query.filter_by(is_active=True)
        services = s_query.all()
        dentists = d_query.all()
        form.service_id.choices = [
            (s.id, f"{s.name} ({s.duration_minutes} min — {s.price_formatted})")
            for s in services
        ]
        form.dentist_id.choices = [
            (d.id, f"{d.name} — {d.specialty}")
            for d in dentists
        ]
        return services, dentists

    def can_access_protocol(appt: Appointment) -> bool:
        if current_user.is_authenticated and getattr(current_user, "is_admin", False):
            return True
        verified = session.get("verified_protocols") or {}
        stored_email = verified.get(appt.protocol_code)
        return bool(stored_email and stored_email.lower() == appt.patient_email.lower())

    def remember_verified_protocol(appt: Appointment) -> None:
        verified = dict(session.get("verified_protocols") or {})
        verified[appt.protocol_code] = appt.patient_email.lower()
        session["verified_protocols"] = verified

    def build_filtered_admin_query():
        q = Appointment.query
        status_filter = (request.args.get("status") or "").strip()
        dentist_filter = (request.args.get("dentist_id") or "").strip()
        period_filter = (request.args.get("period") or "all").strip()
        search = (request.args.get("q") or "").strip()

        if status_filter and status_filter in ALL_APPOINTMENT_STATUSES:
            q = q.filter(Appointment.status == status_filter)

        if dentist_filter.isdigit():
            q = q.filter(Appointment.dentist_id == int(dentist_filter))

        now = datetime.now()
        today_start = datetime.combine(now.date(), time.min)
        if period_filter == "today":
            q = q.filter(
                Appointment.starts_at >= today_start,
                Appointment.starts_at < today_start + timedelta(days=1),
            )
        elif period_filter == "upcoming":
            q = q.filter(Appointment.starts_at >= now)
        elif period_filter == "week":
            q = q.filter(
                Appointment.starts_at >= today_start,
                Appointment.starts_at < today_start + timedelta(days=7),
            )
        elif period_filter == "month":
            month_start = today_start.replace(day=1)
            q = q.filter(Appointment.starts_at >= month_start)

        if search:
            like = f"%{search}%"
            q = q.filter(
                or_(
                    Appointment.patient_name.ilike(like),
                    Appointment.patient_email.ilike(like),
                    Appointment.patient_phone.ilike(like),
                    Appointment.protocol_code.ilike(like),
                )
            )

        return q, {
            "status": status_filter,
            "dentist_id": dentist_filter,
            "period": period_filter,
            "q": search,
        }

    # Cabeçalhos de segurança HTTP
    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        response.headers.setdefault(
            "Content-Security-Policy",
            (
                "default-src 'self'; "
                "script-src 'self' https://cdn.jsdelivr.net; "
                "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
                "font-src 'self' https://cdn.jsdelivr.net https://fonts.gstatic.com data:; "
                "img-src 'self' data:; "
                "connect-src 'self'; "
                "frame-ancestors 'none'; "
                "base-uri 'self'; "
                "form-action 'self'"
            ),
        )
        if app.config.get("IS_PRODUCTION"):
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    @app.context_processor
    def inject_globals():
        return {
            "clinic": {
                "name": app.config["CLINIC_NAME"],
                "phone": app.config["CLINIC_PHONE"],
                "whatsapp": app.config["CLINIC_WHATSAPP"],
                "whatsapp_url": build_whatsapp_link(
                    app.config["CLINIC_WHATSAPP"],
                    f"Olá! Gostaria de tirar uma dúvida sobre agendamentos na {app.config['CLINIC_NAME']}.",
                ),
                "address": app.config["CLINIC_ADDRESS"],
                "email": app.config["CLINIC_EMAIL"],
                "work_start": app.config["WORK_START_HOUR"],
                "work_end": app.config["WORK_END_HOUR"],
                "lunch_start": app.config["LUNCH_START_HOUR"],
                "lunch_end": app.config["LUNCH_END_HOUR"],
                "sat_end": app.config["SATURDAY_END_HOUR"],
                "min_cancel_hours": app.config["MIN_CANCEL_HOURS"],
            },
            "STATUS_META": STATUS_META,
            "ALL_STATUSES": ALL_APPOINTMENT_STATUSES,
            "format_phone_br": format_phone_br,
            "format_datetime_br": format_datetime_br,
            "format_date_br": format_date_br,
            "format_time_br": format_time_br,
            "build_whatsapp_link": build_whatsapp_link,
            "build_reminder_text": lambda appt: build_reminder_text(appt, app.config["CLINIC_NAME"]),
            "current_year": datetime.now().year,
        }

    # ==========================================================
    # ROTAS PÚBLICAS (PACIENTES)
    # ==========================================================
    @app.route("/")
    def index():
        services = Service.query.filter_by(is_active=True).order_by(Service.id).all()
        dentists = Dentist.query.filter_by(is_active=True).order_by(Dentist.id).all()
        return render_template("index.html", services=services, dentists=dentists)

    @app.route("/agendar", methods=["GET", "POST"])
    @limiter.limit("20 per hour", methods=["POST"])
    def agendar():
        form = AppointmentForm()
        services, dentists = populate_booking_choices(form)

        def _render(status_code=200):
            services_meta = {s.id: s.to_dict() for s in services}
            dentists_meta = {d.id: d.to_dict() for d in dentists}
            return (
                render_template(
                    "agendar.html",
                    form=form,
                    services=services,
                    dentists=dentists,
                    services_meta=services_meta,
                    dentists_meta=dentists_meta,
                    min_date=date.today().isoformat(),
                    max_date=(date.today() + timedelta(days=90)).isoformat(),
                ),
                status_code,
            )

        if request.method == "GET":
            pre_service = request.args.get("service", type=int)
            pre_dentist = request.args.get("dentist", type=int)
            if pre_service and any(s.id == pre_service for s in services):
                form.service_id.data = pre_service
            elif services:
                form.service_id.data = services[0].id
            if pre_dentist and any(d.id == pre_dentist for d in dentists):
                form.dentist_id.data = pre_dentist
            elif dentists:
                form.dentist_id.data = dentists[0].id

        if form.validate_on_submit():
            service = db.session.get(Service, form.service_id.data)
            dentist = db.session.get(Dentist, form.dentist_id.data)

            if not service or not service.is_active:
                flash("O procedimento selecionado não está disponível.", "danger")
                return _render(400)
            if not dentist or not dentist.is_active:
                flash("O profissional selecionado não está disponível.", "danger")
                return _render(400)

            start = form.starts_at.data
            end = start + timedelta(minutes=service.duration_minutes)

            valid_hours, hours_error = validate_business_hours(start, end, app.config)
            if not valid_hours:
                flash(hours_error, "danger")
                return _render(400)

            if Appointment.has_conflict(db.session, start, end, dentist_id=dentist.id):
                flash(
                    f"{dentist.name} já possui um atendimento nesse horário. Escolha outro horário disponível.",
                    "danger",
                )
                return _render(409)

            try:
                clean_phone = normalize_phone(form.patient_phone.data)
            except ValueError as exc:
                flash(str(exc), "danger")
                return _render(400)

            appt = Appointment(
                protocol_code=_generate_unique_protocol(),
                patient_name=form.patient_name.data.strip(),
                patient_email=form.patient_email.data.strip().lower(),
                patient_phone=clean_phone,
                dentist_id=dentist.id,
                service_id=service.id,
                starts_at=start,
                ends_at=end,
                status="Agendada",
                notes=(form.notes.data or "").strip() or None,
            )
            db.session.add(appt)
            db.session.commit()

            remember_verified_protocol(appt)

            confirm_text = build_confirmation_text(appt, app.config["CLINIC_NAME"])
            send_email(
                mail,
                appt.patient_email,
                f"Confirmação de Consulta — {appt.protocol_code}",
                confirm_text,
            )
            if appt.patient_phone:
                send_whatsapp(app, appt.patient_phone, confirm_text)

            flash("Consulta agendada com sucesso! Guarde seu código de protocolo.", "success")
            return redirect(url_for("confirmacao", protocol_code=appt.protocol_code))

        return _render(200)

    @app.route("/agendamento/<protocol_code>")
    def confirmacao(protocol_code: str):
        code = protocol_code.strip().upper()
        appt = Appointment.query.filter_by(protocol_code=code).first_or_404()
        if not can_access_protocol(appt):
            flash("Informe seu protocolo e e-mail para consultar os dados do agendamento.", "info")
            return redirect(url_for("consultar", protocolo=code))
        can_cancel = (
            appt.status in ("Agendada", "Confirmada")
            and appt.starts_at > datetime.now() + timedelta(hours=app.config["MIN_CANCEL_HOURS"])
        )
        return render_template("confirmacao.html", appointment=appt, can_cancel=can_cancel)

    @app.route("/status")
    def status():
        # Mantém compatibilidade com a rota antiga sem expor dados pessoais (LGPD)
        return redirect(url_for("consultar"))

    @app.route("/consultar", methods=["GET", "POST"])
    @limiter.limit("30 per hour", methods=["POST"])
    def consultar():
        form = ProtocolLookupForm()
        appointment = None
        can_cancel = False

        if request.method == "GET" and request.args.get("protocolo"):
            form.protocol_code.data = request.args.get("protocolo", "").strip().upper()

        if form.validate_on_submit():
            code = form.protocol_code.data.strip().upper()
            email = form.patient_email.data.strip().lower()
            appt = Appointment.query.filter(
                Appointment.protocol_code == code,
                func.lower(Appointment.patient_email) == email,
            ).first()
            if not appt:
                flash(
                    "Nenhum agendamento encontrado com esse protocolo e e-mail. Verifique os dados informados.",
                    "danger",
                )
            else:
                remember_verified_protocol(appt)
                appointment = appt
                can_cancel = (
                    appt.status in ("Agendada", "Confirmada")
                    and appt.starts_at > datetime.now() + timedelta(hours=app.config["MIN_CANCEL_HOURS"])
                )

        return render_template(
            "status.html",
            form=form,
            appointment=appointment,
            can_cancel=can_cancel,
        )

    @app.post("/consultar/<protocol_code>/cancelar")
    @limiter.limit("15 per hour")
    def patient_cancel(protocol_code: str):
        code = protocol_code.strip().upper()
        appt = Appointment.query.filter_by(protocol_code=code).first_or_404()
        if not can_access_protocol(appt):
            abort(403)

        if appt.status not in ("Agendada", "Confirmada"):
            flash("Esta consulta não pode mais ser cancelada.", "warning")
            return redirect(url_for("confirmacao", protocol_code=appt.protocol_code))

        min_hours = app.config["MIN_CANCEL_HOURS"]
        if appt.starts_at <= datetime.now() + timedelta(hours=min_hours):
            flash(
                f"O cancelamento online exige antecedência mínima de {min_hours} horas. Entre em contato com a recepção.",
                "warning",
            )
            return redirect(url_for("confirmacao", protocol_code=appt.protocol_code))

        appt.status = "Cancelada"
        db.session.commit()

        send_email(
            mail,
            appt.patient_email,
            f"Cancelamento Confirmado — {appt.protocol_code}",
            f"Olá {appt.patient_name}, sua consulta ({appt.protocol_code}) foi cancelada conforme solicitado.",
        )
        flash("Sua consulta foi cancelada. O horário foi liberado na agenda.", "info")
        return redirect(url_for("confirmacao", protocol_code=appt.protocol_code))

    @app.get("/consultar/<protocol_code>/calendario.ics")
    def download_ics(protocol_code: str):
        code = protocol_code.strip().upper()
        appt = Appointment.query.filter_by(protocol_code=code).first_or_404()
        if not can_access_protocol(appt):
            abort(403)
        ics_content = build_ics_calendar(
            appt,
            app.config["CLINIC_NAME"],
            app.config["CLINIC_ADDRESS"],
        )
        return Response(
            ics_content,
            mimetype="text/calendar; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="consulta-{appt.protocol_code}.ics"'
            },
        )

    # ==========================================================
    # AUTENTICAÇÃO
    # ==========================================================
    @app.route("/login", methods=["GET", "POST"])
    @limiter.limit("10 per minute", methods=["POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("admin"))

        form = LoginForm()
        if form.validate_on_submit():
            username = form.username.data.strip()
            user = User.query.filter_by(username=username).first()
            if user and user.check_password(form.password.data):
                login_user(user, remember=bool(form.remember.data))
                session.permanent = bool(form.remember.data)
                if user.must_change_password:
                    flash(
                        "Por segurança, altere a senha padrão do administrador antes de usar em produção.",
                        "warning",
                    )
                next_page = request.args.get("next")
                if next_page and is_safe_redirect_url(next_page):
                    return redirect(next_page)
                return redirect(url_for("admin"))
            flash("Usuário ou senha inválidos.", "danger")
        return render_template("login.html", form=form)

    @app.post("/logout")
    @login_required
    def logout():
        logout_user()
        session.pop("verified_protocols", None)
        flash("Você saiu do painel administrativo com segurança.", "info")
        return redirect(url_for("index"))

    # ==========================================================
    # PAINEL ADMINISTRATIVO
    # ==========================================================
    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        query, filters = build_filtered_admin_query()
        appointments = query.order_by(Appointment.starts_at.desc()).all()
        dentists = Dentist.query.order_by(Dentist.name).all()

        now = datetime.now()
        today_start = datetime.combine(now.date(), time.min)
        today_end = today_start + timedelta(days=1)
        month_start = today_start.replace(day=1)

        total_today = Appointment.query.filter(
            Appointment.starts_at >= today_start,
            Appointment.starts_at < today_end,
            Appointment.status != "Cancelada",
        ).count()
        total_pending = Appointment.query.filter_by(status="Agendada").count()
        total_confirmed = Appointment.query.filter_by(status="Confirmada").count()
        total_completed = Appointment.query.filter_by(status="Concluída").count()

        month_appts = Appointment.query.filter(
            Appointment.starts_at >= month_start,
            Appointment.status.in_(("Agendada", "Confirmada", "Em Atendimento", "Concluída")),
        ).all()
        estimated_revenue_cents = sum(
            (a.service.price_cents if a.service else 0) for a in month_appts
        )
        revenue_brl = estimated_revenue_cents / 100.0
        revenue_formatted = (
            f"R$ {revenue_brl:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        )

        kpis = {
            "today": total_today,
            "pending": total_pending,
            "confirmed": total_confirmed,
            "completed": total_completed,
            "month_revenue": revenue_formatted,
            "total_filtered": len(appointments),
        }

        return render_template(
            "admin.html",
            appointments=appointments,
            dentists=dentists,
            filters=filters,
            kpis=kpis,
        )

    @app.route("/admin/consulta/<int:appt_id>", methods=["GET", "POST"])
    @admin_required
    def admin_edit_appointment(appt_id: int):
        appt = db.get_or_404(Appointment, appt_id)
        form = AdminAppointmentEditForm(obj=appt)
        populate_booking_choices(form, include_inactive=True)

        if form.validate_on_submit():
            service = db.session.get(Service, form.service_id.data)
            dentist = db.session.get(Dentist, form.dentist_id.data)
            if not service or not dentist:
                flash("Procedimento ou profissional inválido.", "danger")
                return render_template("admin_consulta.html", form=form, appointment=appt), 400

            start = form.starts_at.data
            end = start + timedelta(minutes=service.duration_minutes)

            if form.status.data in ACTIVE_APPOINTMENT_STATUSES:
                if Appointment.has_conflict(
                    db.session, start, end, dentist_id=dentist.id, exclude_id=appt.id
                ):
                    flash(
                        f"Conflito de agenda: {dentist.name} já tem consulta neste horário.",
                        "danger",
                    )
                    return render_template("admin_consulta.html", form=form, appointment=appt), 409

            old_status = appt.status
            old_start = appt.starts_at

            appt.service_id = service.id
            appt.dentist_id = dentist.id
            appt.starts_at = start
            appt.ends_at = end
            appt.status = form.status.data
            appt.notes = (form.notes.data or "").strip() or None
            appt.admin_notes = (form.admin_notes.data or "").strip() or None
            db.session.commit()

            if old_status != appt.status or old_start != appt.starts_at:
                msg = (
                    f"Olá {appt.patient_name}, sua consulta ({appt.protocol_code}) foi atualizada.\n"
                    f"Data: {format_datetime_br(appt.starts_at)}\n"
                    f"Profissional: {dentist.name}\n"
                    f"Status: {appt.status}"
                )
                send_email(mail, appt.patient_email, f"Atualização de Consulta — {appt.protocol_code}", msg)
                if appt.patient_phone:
                    send_whatsapp(app, appt.patient_phone, msg)

            flash("Consulta atualizada com sucesso.", "success")
            return redirect(url_for("admin"))

        return render_template("admin_consulta.html", form=form, appointment=appt)

    @app.post("/admin/<int:appt_id>/status")
    @admin_required
    def update_status(appt_id: int):
        appt = db.get_or_404(Appointment, appt_id)
        new_status = (request.form.get("status") or "").strip()
        if new_status not in ALL_APPOINTMENT_STATUSES:
            flash("Status inválido.", "danger")
            return redirect(url_for("admin"))

        if new_status in ACTIVE_APPOINTMENT_STATUSES and appt.status not in ACTIVE_APPOINTMENT_STATUSES:
            if Appointment.has_conflict(
                db.session,
                appt.starts_at,
                appt.ends_at,
                dentist_id=appt.dentist_id,
                exclude_id=appt.id,
            ):
                flash("Não foi possível reativar: o horário já está ocupado por outra consulta.", "danger")
                return redirect(url_for("admin"))

        appt.status = new_status
        db.session.commit()

        msg = (
            f"Olá {appt.patient_name}, o status da sua consulta ({appt.protocol_code}) "
            f"em {format_datetime_br(appt.starts_at)} foi atualizado para: {new_status}."
        )
        send_email(mail, appt.patient_email, f"Atualização de Status — {appt.protocol_code}", msg)
        if appt.patient_phone:
            send_whatsapp(app, appt.patient_phone, msg)

        flash(f"Status do protocolo {appt.protocol_code} atualizado para {new_status}.", "success")
        return redirect(url_for("admin"))

    @app.post("/admin/<int:appt_id>/cancelar")
    @admin_required
    def cancel_appointment(appt_id: int):
        appt = db.get_or_404(Appointment, appt_id)
        appt.status = "Cancelada"
        db.session.commit()

        msg = (
            f"Olá {appt.patient_name}, sua consulta ({appt.protocol_code}) marcada para "
            f"{format_datetime_br(appt.starts_at)} foi cancelada pela clínica."
        )
        send_email(mail, appt.patient_email, f"Consulta Cancelada — {appt.protocol_code}", msg)
        if appt.patient_phone:
            send_whatsapp(app, appt.patient_phone, msg)

        flash(f"Consulta {appt.protocol_code} cancelada e horário liberado.", "warning")
        return redirect(url_for("admin"))

    @app.post("/admin/<int:appt_id>/lembrete")
    @admin_required
    def send_reminder(appt_id: int):
        appt = db.get_or_404(Appointment, appt_id)
        text = build_reminder_text(appt, app.config["CLINIC_NAME"])
        email_ok = send_email(
            mail,
            appt.patient_email,
            f"Lembrete de Consulta — {appt.protocol_code}",
            text,
        )
        wa_ok = send_whatsapp(app, appt.patient_phone, text) if appt.patient_phone else False

        if email_ok or wa_ok:
            flash(f"Lembrete enviado para {appt.patient_name}.", "success")
        else:
            flash(
                "Envio automático indisponível (SMTP/Twilio não configurado). Use o botão do WhatsApp para enviar manualmente.",
                "info",
            )
        return redirect(url_for("admin"))

    @app.route("/admin/exportar.csv")
    @admin_required
    def export_csv():
        query, _ = build_filtered_admin_query()
        appts = query.order_by(Appointment.starts_at).all()

        buffer = io.StringIO()
        # BOM UTF-8 para abrir com acentuação correta no Excel
        buffer.write("\ufeff")
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "Protocolo",
                "Paciente",
                "Email",
                "Telefone",
                "Procedimento",
                "Profissional",
                "Inicio",
                "Fim",
                "Status",
                "Observacoes",
            ]
        )
        for a in appts:
            writer.writerow(
                [
                    sanitize_csv_cell(a.protocol_code),
                    sanitize_csv_cell(a.patient_name),
                    sanitize_csv_cell(a.patient_email),
                    sanitize_csv_cell(a.patient_phone or ""),
                    sanitize_csv_cell(a.service.name if a.service else ""),
                    sanitize_csv_cell(a.dentist.name if a.dentist else ""),
                    a.starts_at.strftime("%Y-%m-%d %H:%M"),
                    a.ends_at.strftime("%Y-%m-%d %H:%M"),
                    sanitize_csv_cell(a.status),
                    sanitize_csv_cell(a.notes or ""),
                ]
            )

        return Response(
            buffer.getvalue(),
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=consultas.csv"},
        )

    @app.route("/admin/equipe", methods=["GET", "POST"])
    @admin_required
    def admin_dentists():
        form = DentistForm()
        if form.validate_on_submit():
            cro_clean = form.cro.data.strip().upper()
            if Dentist.query.filter(func.upper(Dentist.cro) == cro_clean).first():
                flash("Já existe um profissional cadastrado com esse CRO.", "danger")
            else:
                dentist = Dentist(
                    name=form.name.data.strip(),
                    cro=cro_clean,
                    specialty=form.specialty.data.strip(),
                    bio=(form.bio.data or "").strip() or None,
                    avatar_color=form.avatar_color.data,
                    is_active=bool(form.is_active.data),
                )
                db.session.add(dentist)
                db.session.commit()
                flash(f"{dentist.name} adicionado(a) à equipe.", "success")
                return redirect(url_for("admin_dentists"))

        dentists = Dentist.query.order_by(Dentist.is_active.desc(), Dentist.name).all()
        return render_template("admin_equipe.html", form=form, dentists=dentists)

    @app.post("/admin/equipe/<int:dentist_id>/toggle")
    @admin_required
    def toggle_dentist(dentist_id: int):
        dentist = db.get_or_404(Dentist, dentist_id)
        dentist.is_active = not dentist.is_active
        db.session.commit()
        state = "ativado" if dentist.is_active else "desativado"
        flash(f"Profissional {dentist.name} {state}.", "info")
        return redirect(url_for("admin_dentists"))

    @app.route("/admin/servicos", methods=["GET", "POST"])
    @admin_required
    def admin_services():
        form = ServiceForm()
        if form.validate_on_submit():
            base_slug = slugify(form.name.data)
            slug = base_slug
            counter = 2
            while Service.query.filter_by(slug=slug).first():
                slug = f"{base_slug}-{counter}"
                counter += 1

            service = Service(
                name=form.name.data.strip(),
                slug=slug,
                description=(form.description.data or "").strip() or None,
                duration_minutes=int(form.duration_minutes.data),
                price_cents=int(round(float(form.price_brl.data) * 100)),
                icon=form.icon.data,
                is_active=bool(form.is_active.data),
            )
            db.session.add(service)
            db.session.commit()
            flash(f"Procedimento '{service.name}' cadastrado.", "success")
            return redirect(url_for("admin_services"))

        services = Service.query.order_by(Service.is_active.desc(), Service.name).all()
        return render_template("admin_servicos.html", form=form, services=services)

    @app.post("/admin/servicos/<int:service_id>/toggle")
    @admin_required
    def toggle_service(service_id: int):
        service = db.get_or_404(Service, service_id)
        service.is_active = not service.is_active
        db.session.commit()
        state = "ativado" if service.is_active else "desativado"
        flash(f"Procedimento '{service.name}' {state}.", "info")
        return redirect(url_for("admin_services"))

    @app.route("/admin/configuracoes", methods=["GET", "POST"])
    @admin_required
    def admin_settings():
        form = ChangePasswordForm()
        if form.validate_on_submit():
            if not current_user.check_password(form.current_password.data):
                flash("A senha atual informada está incorreta.", "danger")
            else:
                current_user.set_password(form.new_password.data)
                current_user.must_change_password = False
                db.session.commit()
                flash("Senha do administrador atualizada com sucesso!", "success")
                return redirect(url_for("admin_settings"))

        security_status = {
            "secret_ok": not app.config.get("USING_EPHEMERAL_SECRET", False),
            "password_changed": not current_user.must_change_password,
            "smtp_configured": bool(app.config.get("MAIL_USERNAME") and app.config.get("MAIL_PASSWORD")),
            "twilio_configured": bool(
                app.config.get("TWILIO_ACCOUNT_SID")
                and not str(app.config.get("TWILIO_ACCOUNT_SID")).startswith("ACxxxx")
                and app.config.get("TWILIO_AUTH_TOKEN")
                and not str(app.config.get("TWILIO_AUTH_TOKEN")).startswith("xxxx")
            ),
            "api_token_configured": bool(app.config.get("API_ADMIN_TOKEN")),
            "https_cookies": bool(app.config.get("SESSION_COOKIE_SECURE")),
        }
        return render_template("admin_configuracoes.html", form=form, security_status=security_status)

    # ==========================================================
    # API REST (PÚBLICA E ADMINISTRATIVA)
    # ==========================================================
    @app.get("/api/services")
    def api_services():
        services = Service.query.filter_by(is_active=True).order_by(Service.id).all()
        return jsonify([s.to_dict() for s in services])

    @app.get("/api/dentists")
    def api_dentists():
        dentists = Dentist.query.filter_by(is_active=True).order_by(Dentist.id).all()
        return jsonify([d.to_dict() for d in dentists])

    @app.get("/api/availability")
    def api_availability():
        date_str = (request.args.get("date") or "").strip()
        dentist_id = request.args.get("dentist_id", type=int)
        service_id = request.args.get("service_id", type=int)

        if not date_str:
            return jsonify({"error": "Parâmetro 'date' (YYYY-MM-DD) é obrigatório."}), 400
        try:
            target_date = date.fromisoformat(date_str)
        except ValueError:
            return jsonify({"error": "Formato de data inválido. Use YYYY-MM-DD."}), 400

        if target_date < date.today():
            return jsonify({"date": date_str, "duration_minutes": 30, "slots": []})

        service = db.session.get(Service, service_id) if service_id else None
        duration = service.duration_minutes if service else int(app.config.get("SLOT_MINUTES", 30))

        day_start = datetime.combine(target_date, time.min)
        day_end = day_start + timedelta(days=1)

        q = Appointment.query.filter(
            Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES),
            Appointment.starts_at < day_end,
            Appointment.ends_at > day_start,
        )
        if dentist_id:
            q = q.filter(Appointment.dentist_id == dentist_id)

        existing = q.all()
        slots = get_available_slots(target_date, duration, app.config, existing)
        return jsonify(
            {
                "date": date_str,
                "dentist_id": dentist_id,
                "service_id": service_id,
                "duration_minutes": duration,
                "slots": slots,
            }
        )

    @app.get("/api/appointments")
    @api_admin_required
    def api_list():
        appts = Appointment.query.order_by(Appointment.starts_at).all()
        return jsonify([a.to_dict(include_admin=True) for a in appts])

    @app.post("/api/appointments")
    @csrf.exempt
    @limiter.limit("20 per hour")
    def api_create():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "Corpo JSON inválido."}), 400

        patient_name = (data.get("patient_name") or "").strip()
        patient_email = (data.get("patient_email") or "").strip().lower()
        starts_at_raw = (data.get("starts_at") or "").strip()

        if not patient_name or len(patient_name) < 3 or len(patient_name) > 120:
            return jsonify({"error": "patient_name deve ter entre 3 e 120 caracteres."}), 400
        if not patient_email or "@" not in patient_email or "." not in patient_email.split("@")[-1]:
            return jsonify({"error": "patient_email inválido."}), 400
        if not starts_at_raw:
            return jsonify({"error": "Campo obrigatório: starts_at (ISO 8601)."}), 400

        try:
            start = datetime.fromisoformat(starts_at_raw)
            if start.tzinfo is not None:
                start = start.replace(tzinfo=None)
        except ValueError:
            return jsonify({"error": "starts_at inválido. Use ISO 8601 (ex.: 2026-12-22T10:00)."}), 400

        try:
            clean_phone = normalize_phone(data.get("patient_phone"))
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        service_id = data.get("service_id")
        dentist_id = data.get("dentist_id")

        service = (
            db.session.get(Service, int(service_id))
            if service_id is not None
            else Service.query.filter_by(is_active=True).order_by(Service.id).first()
        )
        dentist = (
            db.session.get(Dentist, int(dentist_id))
            if dentist_id is not None
            else Dentist.query.filter_by(is_active=True).order_by(Dentist.id).first()
        )

        if service_id is not None and (not service or not service.is_active):
            return jsonify({"error": "service_id inválido ou inativo."}), 400
        if dentist_id is not None and (not dentist or not dentist.is_active):
            return jsonify({"error": "dentist_id inválido ou inativo."}), 400

        duration = service.duration_minutes if service else int(app.config.get("SLOT_MINUTES", 30))
        end = start + timedelta(minutes=duration)

        is_admin = is_api_admin_authorized()
        valid_hours, hours_error = validate_business_hours(start, end, app.config, allow_past=is_admin)
        if not valid_hours:
            return jsonify({"error": hours_error}), 400

        if Appointment.has_conflict(
            db.session, start, end, dentist_id=dentist.id if dentist else None
        ):
            return jsonify({"error": "Conflito de horário para este profissional."}), 409

        requested_status = data.get("status", "Agendada")
        status_value = (
            requested_status
            if (is_admin and requested_status in ALL_APPOINTMENT_STATUSES)
            else "Agendada"
        )

        appt = Appointment(
            protocol_code=_generate_unique_protocol(),
            patient_name=patient_name,
            patient_email=patient_email,
            patient_phone=clean_phone,
            dentist_id=dentist.id if dentist else None,
            service_id=service.id if service else None,
            starts_at=start,
            ends_at=end,
            status=status_value,
            notes=(data.get("notes") or "").strip()[:1000] or None,
        )
        db.session.add(appt)
        db.session.commit()
        return jsonify(appt.to_dict(include_admin=is_admin)), 201

    @app.get("/api/appointments/<int:appt_id>")
    @api_admin_required
    def api_get(appt_id: int):
        appt = db.get_or_404(Appointment, appt_id)
        return jsonify(appt.to_dict(include_admin=True))

    @app.patch("/api/appointments/<int:appt_id>/status")
    @csrf.exempt
    @api_admin_required
    def api_patch_status(appt_id: int):
        appt = db.get_or_404(Appointment, appt_id)
        data = request.get_json(silent=True) or {}
        new_status = data.get("status")
        if new_status not in ALL_APPOINTMENT_STATUSES:
            return jsonify({"error": "Status inválido."}), 400
        if new_status in ACTIVE_APPOINTMENT_STATUSES and appt.status not in ACTIVE_APPOINTMENT_STATUSES:
            if Appointment.has_conflict(
                db.session,
                appt.starts_at,
                appt.ends_at,
                dentist_id=appt.dentist_id,
                exclude_id=appt.id,
            ):
                return jsonify({"error": "Conflito de horário ao reativar consulta."}), 409
        appt.status = new_status
        db.session.commit()
        return jsonify(appt.to_dict(include_admin=True))

    # ==========================================================
    # TRATAMENTO DE ERROS
    # ==========================================================
    def _wants_json() -> bool:
        return request.path.startswith("/api/")

    @app.errorhandler(400)
    def handle_400(err):
        if _wants_json():
            return jsonify({"error": "Requisição inválida."}), 400
        return render_template("error.html", code=400, title="Requisição inválida", message="Não foi possível processar os dados enviados. Verifique o formulário e tente novamente."), 400

    @app.errorhandler(403)
    def handle_403(err):
        if _wants_json():
            return jsonify({"error": "Acesso negado."}), 403
        return render_template("error.html", code=403, title="Acesso restrito", message="Você não tem permissão para visualizar este conteúdo."), 403

    @app.errorhandler(404)
    def handle_404(err):
        if _wants_json():
            return jsonify({"error": "Recurso não encontrado."}), 404
        return render_template("error.html", code=404, title="Página não encontrada", message="O endereço acessado não existe ou foi movido."), 404

    @app.errorhandler(429)
    def handle_429(err):
        if _wants_json():
            return jsonify({"error": "Muitas requisições. Aguarde alguns instantes e tente novamente."}), 429
        return render_template("error.html", code=429, title="Muitas tentativas", message="Detectamos muitas tentativas em sequência. Aguarde alguns minutos antes de tentar novamente."), 429

    @app.errorhandler(500)
    def handle_500(err):
        db.session.rollback()
        logger.exception("Erro interno no servidor")
        if _wants_json():
            return jsonify({"error": "Erro interno do servidor."}), 500
        return render_template("error.html", code=500, title="Algo deu errado", message="Ocorreu um erro interno inesperado. Tente novamente em instantes."), 500

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(
        host=os.getenv("FLASK_HOST", "127.0.0.1"),
        port=int(os.getenv("FLASK_PORT", "5000")),
        debug=application.config.get("DEBUG", False),
    )
