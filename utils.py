import logging
import re
import secrets
from datetime import date, datetime, time, timedelta
from urllib.parse import quote, urljoin, urlparse

from flask import request
from flask_mail import Message

logger = logging.getLogger("dentista_app")

_PROTOCOL_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CSV_DANGEROUS_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

STATUS_META = {
    "Agendada": {
        "badge": "status-agendada",
        "icon": "bi-calendar-event",
        "label": "Agendada",
        "step": 1,
    },
    "Confirmada": {
        "badge": "status-confirmada",
        "icon": "bi-check-circle-fill",
        "label": "Confirmada",
        "step": 2,
    },
    "Em Atendimento": {
        "badge": "status-atendimento",
        "icon": "bi-heart-pulse-fill",
        "label": "Em Atendimento",
        "step": 3,
    },
    "Concluída": {
        "badge": "status-concluida",
        "icon": "bi-patch-check-fill",
        "label": "Concluída",
        "step": 4,
    },
    "Cancelada": {
        "badge": "status-cancelada",
        "icon": "bi-x-circle-fill",
        "label": "Cancelada",
        "step": 0,
    },
    "Faltou": {
        "badge": "status-faltou",
        "icon": "bi-exclamation-triangle-fill",
        "label": "Faltou",
        "step": 0,
    },
}


def generate_protocol_code(prefix: str = "ODN") -> str:
    body = "".join(secrets.choice(_PROTOCOL_ALPHABET) for _ in range(6))
    return f"{prefix}-{body}"


def slugify(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return cleaned or f"item-{secrets.token_hex(3)}"


def normalize_phone(raw_phone: str | None) -> str | None:
    if not raw_phone:
        return None
    digits = re.sub(r"\D", "", raw_phone)
    if not digits:
        return None
    # Se o usuário digitou DDD + número (10 ou 11 dígitos), assume Brasil (+55)
    if len(digits) in (10, 11):
        digits = "55" + digits
    if len(digits) < 12 or len(digits) > 15:
        raise ValueError("Informe um telefone/WhatsApp válido com DDD (ex.: +5561999999999).")
    return f"+{digits}"


def format_phone_br(phone: str | None) -> str:
    if not phone:
        return "—"
    digits = re.sub(r"\D", "", phone)
    if digits.startswith("55") and len(digits) == 13:
        return f"({digits[2:4]}) {digits[4:9]}-{digits[9:]}"
    if digits.startswith("55") and len(digits) == 12:
        return f"({digits[2:4]}) {digits[4:8]}-{digits[8:]}"
    return phone


def format_datetime_br(dt: datetime | None) -> str:
    if not dt:
        return "—"
    return dt.strftime("%d/%m/%Y às %H:%M")


def format_date_br(dt: datetime | date | None) -> str:
    if not dt:
        return "—"
    return dt.strftime("%d/%m/%Y")


def format_time_br(dt: datetime | None) -> str:
    if not dt:
        return "—"
    return dt.strftime("%H:%M")


def sanitize_csv_cell(value) -> str:
    text = "" if value is None else str(value)
    if text and text[0] in _CSV_DANGEROUS_PREFIXES:
        return "'" + text
    return text


def is_safe_redirect_url(target: str | None) -> bool:
    if not target:
        return False
    ref_url = urlparse(request.host_url)
    test_url = urlparse(urljoin(request.host_url, target))
    return test_url.scheme in ("http", "https") and ref_url.netloc == test_url.netloc


def validate_password_strength(password: str) -> tuple[bool, str | None]:
    if not password or len(password) < 8:
        return False, "A senha deve ter pelo menos 8 caracteres."
    if not re.search(r"[A-Z]", password):
        return False, "A senha deve conter pelo menos uma letra maiúscula."
    if not re.search(r"[a-z]", password):
        return False, "A senha deve conter pelo menos uma letra minúscula."
    if not re.search(r"\d", password):
        return False, "A senha deve conter pelo menos um número."
    return True, None


def validate_business_hours(
    start: datetime,
    end: datetime,
    config,
    now: datetime | None = None,
    allow_past: bool = False,
) -> tuple[bool, str | None]:
    current = now or datetime.now()
    if not allow_past and start <= current:
        return False, "Escolha uma data e horário futuros para a consulta."

    if end <= start:
        return False, "O horário final deve ser posterior ao horário inicial."

    if start.date() != end.date():
        return False, "A consulta deve começar e terminar no mesmo dia."

    weekday = start.weekday()  # 0=Seg ... 5=Sáb, 6=Dom
    if weekday == 6:
        return False, "A clínica não funciona aos domingos. Escolha de segunda a sábado."

    work_start = int(config.get("WORK_START_HOUR", 8))
    work_end = int(config.get("WORK_END_HOUR", 18))
    sat_end = int(config.get("SATURDAY_END_HOUR", 13))
    lunch_start = int(config.get("LUNCH_START_HOUR", 12))
    lunch_end = int(config.get("LUNCH_END_HOUR", 13))

    day_open = datetime.combine(start.date(), time(work_start, 0))
    day_close = datetime.combine(start.date(), time(sat_end if weekday == 5 else work_end, 0))

    if start < day_open or end > day_close:
        if weekday == 5:
            return False, f"Aos sábados atendemos das {work_start:02d}:00 às {sat_end:02d}:00."
        return False, f"Atendemos de segunda a sexta das {work_start:02d}:00 às {work_end:02d}:00."

    if weekday < 5:
        lunch_open = datetime.combine(start.date(), time(lunch_start, 0))
        lunch_close = datetime.combine(start.date(), time(lunch_end, 0))
        if start < lunch_close and end > lunch_open:
            return False, f"Intervalo de almoço das {lunch_start:02d}:00 às {lunch_end:02d}:00."

    return True, None


def get_available_slots(
    target_date: date,
    duration_minutes: int,
    config,
    existing_appointments,
    now: datetime | None = None,
) -> list[dict]:
    weekday = target_date.weekday()
    if weekday == 6:
        return []

    current = now or datetime.now()
    step = max(15, int(config.get("SLOT_MINUTES", 30)))
    work_start = int(config.get("WORK_START_HOUR", 8))
    work_end = int(config.get("WORK_END_HOUR", 18))
    sat_end = int(config.get("SATURDAY_END_HOUR", 13))
    lunch_start = int(config.get("LUNCH_START_HOUR", 12))
    lunch_end = int(config.get("LUNCH_END_HOUR", 13))

    cursor = datetime.combine(target_date, time(work_start, 0))
    close_dt = datetime.combine(target_date, time(sat_end if weekday == 5 else work_end, 0))
    lunch_open = datetime.combine(target_date, time(lunch_start, 0))
    lunch_close = datetime.combine(target_date, time(lunch_end, 0))

    slots = []
    while cursor + timedelta(minutes=duration_minutes) <= close_dt:
        slot_end = cursor + timedelta(minutes=duration_minutes)

        in_lunch = weekday < 5 and (cursor < lunch_close and slot_end > lunch_open)
        in_past = cursor <= current
        has_overlap = any(appt.overlaps(cursor, slot_end) for appt in existing_appointments)

        if not in_lunch and not in_past and not has_overlap:
            slots.append(
                {
                    "time": cursor.strftime("%H:%M"),
                    "end_time": slot_end.strftime("%H:%M"),
                    "starts_at": cursor.strftime("%Y-%m-%dT%H:%M"),
                }
            )
        cursor += timedelta(minutes=step)

    return slots


def build_ics_calendar(appt, clinic_name: str, clinic_address: str) -> str:
    def _fmt(dt: datetime) -> str:
        return dt.strftime("%Y%m%dT%H%M%S")

    def _esc(text: str) -> str:
        return (
            (text or "")
            .replace("\\", "\\\\")
            .replace(";", "\\;")
            .replace(",", "\\,")
            .replace("\n", "\\n")
        )

    service_name = appt.service.name if appt.service else "Consulta Odontológica"
    dentist_name = appt.dentist.name if appt.dentist else clinic_name
    summary = f"{service_name} - {clinic_name}"
    description = (
        f"Protocolo: {appt.protocol_code}\n"
        f"Profissional: {dentist_name}\n"
        f"Status: {appt.status}"
    )

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//OdontoCare//Agendamento//PT-BR",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{appt.protocol_code}@odontocare.local",
        f"DTSTAMP:{_fmt(datetime.now())}",
        f"DTSTART:{_fmt(appt.starts_at)}",
        f"DTEND:{_fmt(appt.ends_at)}",
        f"SUMMARY:{_esc(summary)}",
        f"DESCRIPTION:{_esc(description)}",
        f"LOCATION:{_esc(clinic_address)}",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return "\r\n".join(lines) + "\r\n"


def build_whatsapp_link(phone: str | None, text: str) -> str | None:
    if not phone:
        return None
    digits = re.sub(r"\D", "", phone)
    if not digits:
        return None
    return f"https://wa.me/{digits}?text={quote(text)}"


def send_email(mail, to: str | None, subject: str, body: str, html: str | None = None) -> bool:
    if not mail or not to:
        return False
    try:
        msg = Message(subject=subject, recipients=[to], body=body, html=html)
        mail.send(msg)
        return True
    except Exception as exc:
        logger.warning("Falha ao enviar e-mail para %s: %s", to, exc)
        return False


def send_whatsapp(app_obj, to_whatsapp: str | None, text: str) -> bool:
    if not to_whatsapp:
        return False
    sid = app_obj.config.get("TWILIO_ACCOUNT_SID")
    token = app_obj.config.get("TWILIO_AUTH_TOKEN")
    from_whatsapp = app_obj.config.get("TWILIO_WHATSAPP_FROM")
    if not (sid and token and from_whatsapp):
        return False
    # Ignora placeholders de exemplo
    if sid.startswith("ACxxxx") or token.startswith("xxxx"):
        return False
    try:
        from twilio.rest import Client

        client = Client(sid, token)
        client.messages.create(
            body=text,
            from_=from_whatsapp,
            to=f"whatsapp:{to_whatsapp}" if not to_whatsapp.startswith("whatsapp:") else to_whatsapp,
        )
        return True
    except Exception as exc:
        logger.warning("Falha ao enviar WhatsApp para %s: %s", to_whatsapp, exc)
        return False


def build_confirmation_text(appt, clinic_name: str = "Clínica Odontológica") -> str:
    quando = format_datetime_br(appt.starts_at)
    service = appt.service.name if appt.service else "Consulta Odontológica"
    dentist = f" com {appt.dentist.name}" if appt.dentist else ""
    return (
        f"Olá {appt.patient_name}! Sua consulta ({service}{dentist}) na {clinic_name} "
        f"foi agendada para {quando}. Protocolo: {appt.protocol_code}. Status: {appt.status}."
    )


def build_reminder_text(appt, clinic_name: str = "Clínica Odontológica") -> str:
    quando = format_datetime_br(appt.starts_at)
    service = appt.service.name if appt.service else "sua consulta"
    return (
        f"Olá {appt.patient_name}, lembrete da {clinic_name}: {service} marcada para {quando} "
        f"(Protocolo {appt.protocol_code}). Caso precise reagendar, avise-nos com antecedência."
    )
