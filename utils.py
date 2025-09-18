from flask_mail import Message
from twilio.rest import Client
from datetime import timedelta

def send_email(mail, to, subject, body):
    if not mail or not to:
        return
    try:
        msg = Message(subject=subject, recipients=[to], body=body)
        mail.send(msg)
    except Exception:
        # Em produção, logue a exceção
        pass

def format_datetime_br(dt):
    return dt.strftime("%d/%m/%Y %H:%M")

def send_whatsapp(current_app, to_whatsapp, text):
    if not to_whatsapp:
        return
    sid = current_app.config.get("TWILIO_ACCOUNT_SID")
    token = current_app.config.get("TWILIO_AUTH_TOKEN")
    from_whatsapp = current_app.config.get("TWILIO_WHATSAPP_FROM")
    if not (sid and token and from_whatsapp):
        return
    try:
        client = Client(sid, token)
        client.messages.create(
            body=text,
            from_=from_whatsapp,
            to=f"whatsapp:{to_whatsapp}" if not to_whatsapp.startswith("whatsapp:") else to_whatsapp
        )
    except Exception:
        # Em produção, logue a exceção
        pass

def build_confirmation_text(appt):
    quando = f"{format_datetime_br(appt.starts_at)}"
    return f"Olá {appt.patient_name}, sua consulta foi agendada para {quando}. Status: {appt.status}."

def build_reminder_text(appt, hours=24):
    quando = f"{format_datetime_br(appt.starts_at)}"
    return f"Lembrete: consulta marcada para {quando}. Se precisar reagendar, responda esta mensagem."