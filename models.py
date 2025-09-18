from datetime import datetime, timedelta
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()

class User(db.Model, UserMixin):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    is_admin = db.Column(db.Boolean, default=True)

    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

class Appointment(db.Model):
    __tablename__ = "appointments"
    id = db.Column(db.Integer, primary_key=True)
    patient_name = db.Column(db.String(120), nullable=False)
    patient_email = db.Column(db.String(200), nullable=False)
    patient_phone = db.Column(db.String(30), nullable=True)  # +55DDDNUMERO
    starts_at = db.Column(db.DateTime, nullable=False, index=True)
    ends_at = db.Column(db.DateTime, nullable=False, index=True)
    status = db.Column(db.String(20), default="Agendada", index=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def overlaps(self, other_start, other_end) -> bool:
        # Conflito se existir interseção no intervalo [start, end)
        return not (self.ends_at <= other_start or self.starts_at >= other_end)

    @staticmethod
    def has_conflict(db_session, start, end, exclude_id=None):
        q = Appointment.query
        if exclude_id:
            q = q.filter(Appointment.id != exclude_id)
        # Filtro básico de interseção
        candidates = q.filter(Appointment.starts_at < end, Appointment.ends_at > start).all()
        return len(candidates) > 0

    def to_dict(self):
        return {
            "id": self.id,
            "patient_name": self.patient_name,
            "patient_email": self.patient_email,
            "patient_phone": self.patient_phone,
            "starts_at": self.starts_at.isoformat(),
            "ends_at": self.ends_at.isoformat(),
            "status": self.status,
            "notes": self.notes,
            "created_at": self.created_at.isoformat(),
        }