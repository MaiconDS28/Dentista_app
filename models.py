from datetime import datetime, timezone
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()

ACTIVE_APPOINTMENT_STATUSES = ("Agendada", "Confirmada", "Em Atendimento")
ALL_APPOINTMENT_STATUSES = (
    "Agendada",
    "Confirmada",
    "Em Atendimento",
    "Concluída",
    "Cancelada",
    "Faltou",
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(db.Model, UserMixin):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(120), nullable=False, default="Administrador")
    password_hash = db.Column(db.String(256), nullable=False)
    is_admin = db.Column(db.Boolean, default=True, nullable=False)
    must_change_password = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


class Dentist(db.Model):
    __tablename__ = "dentists"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    cro = db.Column(db.String(40), unique=True, nullable=False)
    specialty = db.Column(db.String(120), nullable=False)
    bio = db.Column(db.Text, nullable=True)
    avatar_color = db.Column(db.String(20), nullable=False, default="#0f766e")
    is_active = db.Column(db.Boolean, default=True, nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    appointments = db.relationship("Appointment", back_populates="dentist", lazy="dynamic")

    @property
    def initials(self) -> str:
        parts = [p for p in self.name.replace("Dra.", "").replace("Dr.", "").split() if p]
        if not parts:
            return "DR"
        if len(parts) == 1:
            return parts[0][:2].upper()
        return (parts[0][0] + parts[-1][0]).upper()

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "cro": self.cro,
            "specialty": self.specialty,
            "bio": self.bio,
            "avatar_color": self.avatar_color,
            "is_active": self.is_active,
        }


class Service(db.Model):
    __tablename__ = "services"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    slug = db.Column(db.String(80), unique=True, nullable=False, index=True)
    description = db.Column(db.Text, nullable=True)
    duration_minutes = db.Column(db.Integer, nullable=False, default=30)
    price_cents = db.Column(db.Integer, nullable=False, default=15000)
    icon = db.Column(db.String(50), nullable=False, default="bi-heart-pulse")
    is_active = db.Column(db.Boolean, default=True, nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    appointments = db.relationship("Appointment", back_populates="service", lazy="dynamic")

    @property
    def price_brl(self) -> float:
        return (self.price_cents or 0) / 100.0

    @property
    def price_formatted(self) -> str:
        val = self.price_brl
        formatted = f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"R$ {formatted}"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "slug": self.slug,
            "description": self.description,
            "duration_minutes": self.duration_minutes,
            "price_cents": self.price_cents,
            "price_formatted": self.price_formatted,
            "icon": self.icon,
            "is_active": self.is_active,
        }


class Appointment(db.Model):
    __tablename__ = "appointments"

    id = db.Column(db.Integer, primary_key=True)
    protocol_code = db.Column(db.String(16), unique=True, nullable=False, index=True)
    patient_name = db.Column(db.String(120), nullable=False)
    patient_email = db.Column(db.String(200), nullable=False, index=True)
    patient_phone = db.Column(db.String(30), nullable=True)

    dentist_id = db.Column(db.Integer, db.ForeignKey("dentists.id"), nullable=True, index=True)
    service_id = db.Column(db.Integer, db.ForeignKey("services.id"), nullable=True, index=True)

    starts_at = db.Column(db.DateTime, nullable=False, index=True)
    ends_at = db.Column(db.DateTime, nullable=False, index=True)
    status = db.Column(db.String(24), default="Agendada", nullable=False, index=True)
    notes = db.Column(db.Text, nullable=True)
    admin_notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    updated_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now, nullable=False)

    dentist = db.relationship("Dentist", back_populates="appointments")
    service = db.relationship("Service", back_populates="appointments")

    def overlaps(self, other_start: datetime, other_end: datetime) -> bool:
        return not (self.ends_at <= other_start or self.starts_at >= other_end)

    @property
    def duration_minutes(self) -> int:
        return int((self.ends_at - self.starts_at).total_seconds() // 60)

    @staticmethod
    def has_conflict(
        db_session,
        start: datetime,
        end: datetime,
        dentist_id: int | None = None,
        exclude_id: int | None = None,
    ) -> bool:
        q = db_session.query(Appointment).filter(
            Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES),
            Appointment.starts_at < end,
            Appointment.ends_at > start,
        )
        if dentist_id is not None:
            q = q.filter(Appointment.dentist_id == dentist_id)
        if exclude_id is not None:
            q = q.filter(Appointment.id != exclude_id)
        return q.first() is not None

    def to_dict(self, include_admin: bool = False) -> dict:
        data = {
            "id": self.id,
            "protocol_code": self.protocol_code,
            "patient_name": self.patient_name,
            "patient_email": self.patient_email,
            "patient_phone": self.patient_phone,
            "dentist_id": self.dentist_id,
            "dentist_name": self.dentist.name if self.dentist else None,
            "service_id": self.service_id,
            "service_name": self.service.name if self.service else None,
            "starts_at": self.starts_at.isoformat(),
            "ends_at": self.ends_at.isoformat(),
            "duration_minutes": self.duration_minutes,
            "status": self.status,
            "notes": self.notes,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
        if include_admin:
            data["admin_notes"] = self.admin_notes
        return data
