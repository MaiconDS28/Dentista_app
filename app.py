import os
from datetime import datetime, timedelta

from flask import Flask, render_template, redirect, url_for, request, flash, jsonify, Response
from flask_mail import Mail
from flask_login import LoginManager, login_user, login_required, logout_user, current_user
from dotenv import load_dotenv

from config import Config
from models import db, User, Appointment
from forms import LoginForm, AppointmentForm
from utils import send_email, send_whatsapp, build_confirmation_text, build_reminder_text

load_dotenv()

def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    db.init_app(app)
    mail = Mail(app)

    login_manager = LoginManager(app)
    login_manager.login_view = "login"

    @login_manager.user_loader
    def load_user(user_id):
        return User.query.get(int(user_id))

    @app.before_first_request
    def init_db():
        db.create_all()
        # Cria usuário admin padrão se não existir
        if not User.query.filter_by(username="admin").first():
            admin = User(username="admin", is_admin=True)
            admin.set_password("admin123")  # troque após o primeiro login
            db.session.add(admin)
            db.session.commit()

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/agendar", methods=["GET", "POST"])
    def agendar():
        form = AppointmentForm()
        if form.validate_on_submit():
            slot_minutes = int(app.config.get("SLOT_MINUTES", 30))
            start = form.starts_at.data
            end = start + timedelta(minutes=slot_minutes)

            # evita conflito
            if Appointment.has_conflict(db.session, start, end):
                flash("Conflito de horário. Escolha outro horário.", "danger")
                return render_template("agendar.html", form=form)

            appt = Appointment(
                patient_name=form.patient_name.data,
                patient_email=form.patient_email.data,
                patient_phone=form.patient_phone.data.strip() if form.patient_phone.data else None,
                starts_at=start,
                ends_at=end,
                status="Agendada",
                notes=form.notes.data
            )
            db.session.add(appt)
            db.session.commit()

            # Notificações
            send_email(mail, appt.patient_email, "Confirmação de Consulta", build_confirmation_text(appt))
            if appt.patient_phone:
                send_whatsapp(app, appt.patient_phone, build_confirmation_text(appt))

            flash("Consulta agendada com sucesso!", "success")
            return redirect(url_for("status"))
        return render_template("agendar.html", form=form)

    @app.route("/status")
    def status():
        # Lista públicas (sem login)
        appts = Appointment.query.order_by(Appointment.starts_at).all()
        return render_template("status.html", appointments=appts)

    # Autenticação
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("admin"))
        form = LoginForm()
        if form.validate_on_submit():
            user = User.query.filter_by(username=form.username.data).first()
            if user and user.check_password(form.password.data):
                login_user(user)
                return redirect(url_for("admin"))
            flash("Credenciais inválidas.", "danger")
        return render_template("login.html", form=form)

    @app.route("/logout")
    @login_required
    def logout():
        logout_user()
        return redirect(url_for("index"))

    # Painel admin
    @app.route("/admin", methods=["GET"])
    @login_required
    def admin():
        appts = Appointment.query.order_by(Appointment.starts_at.desc()).all()
        return render_template("admin.html", appointments=appts)

    @app.post("/admin/<int:appt_id>/status")
    @login_required
    def update_status(appt_id):
        appt = Appointment.query.get_or_404(appt_id)
        new_status = request.form.get("status")
        if new_status not in ["Agendada", "Confirmada", "Concluída", "Cancelada"]:
            flash("Status inválido.", "danger")
            return redirect(url_for("admin"))
        appt.status = new_status
        db.session.commit()

        # Notificar alteração de status
        send_email(Mail(current_app=None), appt.patient_email, "Atualização de Status", f"Novo status: {new_status}")
        if appt.patient_phone:
            send_whatsapp(app, appt.patient_phone, f"Status da sua consulta foi atualizado para: {new_status}")
        flash("Status atualizado.", "success")
        return redirect(url_for("admin"))

    @app.post("/admin/<int:appt_id>/cancelar")
    @login_required
    def cancel_appointment(appt_id):
        appt = Appointment.query.get_or_404(appt_id)
        appt.status = "Cancelada"
        db.session.commit()
        send_email(Mail(current_app=None), appt.patient_email, "Consulta Cancelada", "Sua consulta foi cancelada.")
        if appt.patient_phone:
            send_whatsapp(app, appt.patient_phone, "Sua consulta foi cancelada.")
        flash("Consulta cancelada.", "warning")
        return redirect(url_for("admin"))

    # Exportação CSV
    @app.route("/admin/exportar.csv")
    @login_required
    def export_csv():
        appts = Appointment.query.order_by(Appointment.starts_at).all()

        def generate():
            yield "ID,Nome,Email,Telefone,Inicio,Fim,Status,Observacoes\n"
            for a in appts:
                row = [
                    str(a.id),
                    f'"{a.patient_name}"',
                    f'"{a.patient_email}"',
                    f'"{a.patient_phone or ""}"',
                    a.starts_at.isoformat(),
                    a.ends_at.isoformat(),
                    a.status,
                    f'"{(a.notes or "").replace(chr(34), chr(39))}"',
                ]
                yield ",".join(row) + "\n"

        return Response(generate(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=consultas.csv"})

    # API REST
    @app.get("/api/appointments")
    def api_list():
        appts = Appointment.query.order_by(Appointment.starts_at).all()
        return jsonify([a.to_dict() for a in appts])

    @app.post("/api/appointments")
    def api_create():
        data = request.get_json() or {}
        required = ["patient_name", "patient_email", "starts_at"]
        if not all(k in data for k in required):
            return jsonify({"error": "Campos obrigatórios: patient_name, patient_email, starts_at"}), 400
        try:
            start = datetime.fromisoformat(data["starts_at"])
        except Exception:
            return jsonify({"error": "starts_at inválido. Use ISO 8601."}), 400

        slot_minutes = int(app.config.get("SLOT_MINUTES", 30))
        end = start + timedelta(minutes=slot_minutes)

        if Appointment.has_conflict(db.session, start, end):
            return jsonify({"error": "Conflito de horário"}), 409

        appt = Appointment(
            patient_name=data["patient_name"],
            patient_email=data["patient_email"],
            patient_phone=data.get("patient_phone"),
            starts_at=start,
            ends_at=end,
            status=data.get("status", "Agendada"),
            notes=data.get("notes"),
        )
        db.session.add(appt)
        db.session.commit()
        return jsonify(appt.to_dict()), 201

    @app.get("/api/appointments/<int:appt_id>")
    def api_get(appt_id):
        appt = Appointment.query.get_or_404(appt_id)
        return jsonify(appt.to_dict())

    @app.patch("/api/appointments/<int:appt_id>/status")
    def api_patch_status(appt_id):
        appt = Appointment.query.get_or_404(appt_id)
        data = request.get_json() or {}
        new_status = data.get("status")
        if new_status not in ["Agendada", "Confirmada", "Concluída", "Cancelada"]:
            return jsonify({"error": "Status inválido"}), 400
        appt.status = new_status
        db.session.commit()
        return jsonify(appt.to_dict())

    return app

if __name__ == "__main__":
    app = create_app()
    app.run(debug=True)