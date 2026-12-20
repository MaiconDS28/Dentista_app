import re
from datetime import date, datetime, time, timedelta

import pytest

from app import create_app
from config import TestingConfig
from models import Appointment, Dentist, Service, User, db
from utils import normalize_phone, sanitize_csv_cell, validate_business_hours


def next_weekday(days_ahead: int = 3) -> date:
    d = date.today() + timedelta(days=days_ahead)
    while d.weekday() >= 5:  # pula sábado/domingo
        d += timedelta(days=1)
    return d


def extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert match, "CSRF token não encontrado no HTML"
    return match.group(1)


@pytest.fixture
def app():
    application = create_app(TestingConfig)
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def login_as_admin(client):
    resp = client.get("/login")
    token = extract_csrf(resp.get_data(as_text=True))
    return client.post(
        "/login",
        data={
            "csrf_token": token,
            "username": "admin",
            "password": "Admin@2026",
        },
        follow_redirects=True,
    )


def test_homepage_renders_seeded_services_and_dentists(client):
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Dra. Camila Mendes" in body
    assert "Limpeza e Profilaxia" in body
    # Verifica cabeçalhos de segurança
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert "Content-Security-Policy" in resp.headers


def test_status_redirects_and_does_not_leak_pii(client, app):
    # Cria um agendamento
    with app.app_context():
        service = Service.query.first()
        dentist = Dentist.query.first()
        start = datetime.combine(next_weekday(), time(10, 0))
        appt = Appointment(
            protocol_code="ODN-PRIV01",
            patient_name="Paciente Sigiloso",
            patient_email="sigiloso@example.com",
            dentist_id=dentist.id,
            service_id=service.id,
            starts_at=start,
            ends_at=start + timedelta(minutes=service.duration_minutes),
            status="Agendada",
        )
        db.session.add(appt)
        db.session.commit()

    resp = client.get("/status", follow_redirects=True)
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Paciente Sigiloso" not in body
    assert "sigiloso@example.com" not in body
    assert "Consultar Agendamento" in body


def test_booking_conflict_and_cancelled_slot_release(client, app):
    target = next_weekday()
    start_str = f"{target.isoformat()}T09:00"

    with app.app_context():
        service = Service.query.filter_by(duration_minutes=30).first()
        dentists = Dentist.query.order_by(Dentist.id).all()
        d1_id, d2_id = dentists[0].id, dentists[1].id
        s_id = service.id

    # 1) Primeiro agendamento com sucesso
    page = client.get("/agendar")
    csrf = extract_csrf(page.get_data(as_text=True))
    resp = client.post(
        "/agendar",
        data={
            "csrf_token": csrf,
            "service_id": str(s_id),
            "dentist_id": str(d1_id),
            "patient_name": "Ana Paula Souza",
            "patient_email": "ana@example.com",
            "patient_phone": "(61) 99876-5432",
            "starts_at": start_str,
            "notes": "Primeira avaliação",
            "lgpd_consent": "y",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Ana Paula Souza" in body
    assert "ODN-" in body

    # 2) Conflito no mesmo dentista e horário
    page2 = client.get("/agendar")
    csrf2 = extract_csrf(page2.get_data(as_text=True))
    resp_conflict = client.post(
        "/agendar",
        data={
            "csrf_token": csrf2,
            "service_id": str(s_id),
            "dentist_id": str(d1_id),
            "patient_name": "Carlos Lima",
            "patient_email": "carlos@example.com",
            "starts_at": start_str,
            "lgpd_consent": "y",
        },
    )
    assert resp_conflict.status_code == 409

    # 3) Mesmo horário com OUTRO dentista deve ser permitido!
    resp_other_dentist = client.post(
        "/agendar",
        data={
            "csrf_token": csrf2,
            "service_id": str(s_id),
            "dentist_id": str(d2_id),
            "patient_name": "Carlos Lima",
            "patient_email": "carlos@example.com",
            "starts_at": start_str,
            "lgpd_consent": "y",
        },
        follow_redirects=True,
    )
    assert resp_other_dentist.status_code == 200
    assert "Carlos Lima" in resp_other_dentist.get_data(as_text=True)

    # 4) Cancelar o primeiro libera o slot para o dentista 1
    with app.app_context():
        first = Appointment.query.filter_by(patient_email="ana@example.com").first()
        first.status = "Cancelada"
        db.session.commit()

    resp_rebook = client.post(
        "/agendar",
        data={
            "csrf_token": csrf2,
            "service_id": str(s_id),
            "dentist_id": str(d1_id),
            "patient_name": "Beatriz Silva",
            "patient_email": "bia@example.com",
            "starts_at": start_str,
            "lgpd_consent": "y",
        },
        follow_redirects=True,
    )
    assert resp_rebook.status_code == 200
    assert "Beatriz Silva" in resp_rebook.get_data(as_text=True)


def test_protocol_lookup_ics_and_patient_self_cancel(client, app):
    with app.app_context():
        service = Service.query.first()
        dentist = Dentist.query.first()
        start = datetime.combine(next_weekday(5), time(14, 0))
        appt = Appointment(
            protocol_code="ODN-TEST99",
            patient_name="João Pedro",
            patient_email="joao@example.com",
            dentist_id=dentist.id,
            service_id=service.id,
            starts_at=start,
            ends_at=start + timedelta(minutes=30),
            status="Agendada",
        )
        db.session.add(appt)
        db.session.commit()

    # Acesso direto sem verificação deve redirecionar para /consultar
    direct = client.get("/agendamento/ODN-TEST99")
    assert direct.status_code == 302
    assert "/consultar" in direct.headers["Location"]

    # ICS sem verificação deve retornar 403
    ics_denied = client.get("/consultar/ODN-TEST99/calendario.ics")
    assert ics_denied.status_code == 403

    # Lookup com e-mail errado falha
    page = client.get("/consultar")
    csrf = extract_csrf(page.get_data(as_text=True))
    wrong = client.post(
        "/consultar",
        data={"csrf_token": csrf, "protocol_code": "ODN-TEST99", "patient_email": "outro@example.com"},
    )
    assert "João Pedro" not in wrong.get_data(as_text=True)

    # Lookup correto libera visualização, ICS e cancelamento
    ok = client.post(
        "/consultar",
        data={"csrf_token": csrf, "protocol_code": "ODN-TEST99", "patient_email": "joao@example.com"},
    )
    assert ok.status_code == 200
    assert "João Pedro" in ok.get_data(as_text=True)

    ics_ok = client.get("/consultar/ODN-TEST99/calendario.ics")
    assert ics_ok.status_code == 200
    assert "BEGIN:VCALENDAR" in ics_ok.get_data(as_text=True)

    cancel_resp = client.post(
        "/consultar/ODN-TEST99/cancelar",
        data={"csrf_token": csrf},
        follow_redirects=True,
    )
    assert cancel_resp.status_code == 200
    assert "Cancelada" in cancel_resp.get_data(as_text=True)


def test_api_security_and_availability(client, app):
    # Endpoints administrativos bloqueiam sem autenticação
    assert client.get("/api/appointments").status_code == 401
    assert client.patch("/api/appointments/1/status", json={"status": "Confirmada"}).status_code == 401

    # Endpoints públicos funcionam sem PII
    assert client.get("/api/services").status_code == 200
    assert client.get("/api/dentists").status_code == 200

    target = next_weekday(4)
    avail = client.get(f"/api/availability?date={target.isoformat()}")
    assert avail.status_code == 200
    slots = avail.get_json()["slots"]
    assert len(slots) > 0
    # Horário de almoço (12:00) não pode aparecer
    assert all(s["time"] != "12:00" for s in slots)

    # Criar via API pública (status forçado para Agendada mesmo se cliente tentar Confirmada)
    create_resp = client.post(
        "/api/appointments",
        json={
            "patient_name": "Fernanda Costa",
            "patient_email": "fernanda@example.com",
            "patient_phone": "61991234567",
            "starts_at": f"{target.isoformat()}T10:00",
            "status": "Confirmada",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.get_json()
    assert created["status"] == "Agendada"
    assert created["patient_phone"] == "+5561991234567"

    # Bearer token administrativo libera GET e PATCH
    headers = {"Authorization": f"Bearer {TestingConfig.API_ADMIN_TOKEN}"}
    list_resp = client.get("/api/appointments", headers=headers)
    assert list_resp.status_code == 200
    assert len(list_resp.get_json()) == 1

    patch_resp = client.patch(
        f"/api/appointments/{created['id']}/status",
        json={"status": "Confirmada"},
        headers=headers,
    )
    assert patch_resp.status_code == 200
    assert patch_resp.get_json()["status"] == "Confirmada"


def test_admin_csrf_csv_formula_sanitization_and_password_change(client, app):
    # Cria paciente com tentativa de CSV Formula Injection
    with app.app_context():
        service = Service.query.first()
        dentist = Dentist.query.first()
        start = datetime.combine(next_weekday(2), time(15, 0))
        appt = Appointment(
            protocol_code="ODN-CSV001",
            patient_name="=cmd|' /C calc'!A0",
            patient_email="inject@example.com",
            dentist_id=dentist.id,
            service_id=service.id,
            starts_at=start,
            ends_at=start + timedelta(minutes=30),
            status="Agendada",
        )
        db.session.add(appt)
        db.session.commit()
        appt_id = appt.id

    login_resp = login_as_admin(client)
    assert login_resp.status_code == 200
    assert "Painel Administrativo" in login_resp.get_data(as_text=True)

    # POST sem CSRF token deve falhar com 400
    no_csrf = client.post(f"/admin/{appt_id}/status", data={"status": "Confirmada"})
    assert no_csrf.status_code == 400

    # POST com CSRF token atualiza status sem erro de Mail()
    admin_html = client.get("/admin").get_data(as_text=True)
    csrf = extract_csrf(admin_html)
    with_csrf = client.post(
        f"/admin/{appt_id}/status",
        data={"csrf_token": csrf, "status": "Confirmada"},
        follow_redirects=True,
    )
    assert with_csrf.status_code == 200
    assert "Confirmada" in with_csrf.get_data(as_text=True)

    # Exportação CSV neutraliza fórmula perigosa
    csv_resp = client.get("/admin/exportar.csv")
    assert csv_resp.status_code == 200
    csv_text = csv_resp.get_data(as_text=True)
    assert "'=cmd|" in csv_text

    # Alterar senha do admin
    settings_html = client.get("/admin/configuracoes").get_data(as_text=True)
    csrf_settings = extract_csrf(settings_html)
    pw_resp = client.post(
        "/admin/configuracoes",
        data={
            "csrf_token": csrf_settings,
            "current_password": "Admin@2026",
            "new_password": "NovaSenhaForte2026",
            "confirm_password": "NovaSenhaForte2026",
        },
        follow_redirects=True,
    )
    assert pw_resp.status_code == 200
    assert "atualizada com sucesso" in pw_resp.get_data(as_text=True)

    with app.app_context():
        admin_user = User.query.filter_by(username="admin").first()
        assert admin_user.check_password("NovaSenhaForte2026")
        assert admin_user.must_change_password is False


def test_utilities_validation():
    assert normalize_phone("(61) 99999-8888") == "+5561999998888"
    assert normalize_phone("+5561999998888") == "+5561999998888"
    assert sanitize_csv_cell("=SUM(A1:A2)") == "'=SUM(A1:A2)"
    assert sanitize_csv_cell("Maria") == "Maria"

    # Domingo deve ser rejeitado
    sunday = date.today()
    while sunday.weekday() != 6:
        sunday += timedelta(days=1)
    ok, msg = validate_business_hours(
        datetime.combine(sunday, time(10, 0)),
        datetime.combine(sunday, time(10, 30)),
        TestingConfig.__dict__,
        allow_past=True,
    )
    assert not ok
    assert "domingo" in msg.lower()


def test_admin_dentists_services_edit_and_logout_csrf(client, app):
    login_as_admin(client)

    # Adicionar novo profissional
    equipe_html = client.get("/admin/equipe").get_data(as_text=True)
    csrf = extract_csrf(equipe_html)
    resp_d = client.post(
        "/admin/equipe",
        data={
            "csrf_token": csrf,
            "name": "Dr. Marcos Vinícius",
            "cro": "CRO-DF 99881",
            "specialty": "Implantodontia",
            "bio": "Especialista em implantes guiados.",
            "avatar_color": "#0369a1",
            "is_active": "y",
        },
        follow_redirects=True,
    )
    assert resp_d.status_code == 200
    assert "Dr. Marcos Vinícius" in resp_d.get_data(as_text=True)

    # Adicionar novo serviço
    serv_html = client.get("/admin/servicos").get_data(as_text=True)
    csrf_s = extract_csrf(serv_html)
    resp_s = client.post(
        "/admin/servicos",
        data={
            "csrf_token": csrf_s,
            "name": "Profilaxia Infantil",
            "description": "Limpeza suave para crianças.",
            "duration_minutes": "45",
            "price_brl": "175.00",
            "icon": "bi-stars",
            "is_active": "y",
        },
        follow_redirects=True,
    )
    assert resp_s.status_code == 200
    assert "Profilaxia Infantil" in resp_s.get_data(as_text=True)

    # Logout via GET deve ser recusado (405)
    assert client.get("/logout").status_code == 405

    # Logout via POST com CSRF funciona
    admin_html = client.get("/admin").get_data(as_text=True)
    csrf_out = extract_csrf(admin_html)
    out_resp = client.post("/logout", data={"csrf_token": csrf_out}, follow_redirects=True)
    assert out_resp.status_code == 200
    # Depois de sair, /admin redireciona para /login
    assert client.get("/admin").status_code == 302


def test_error_handlers_html_and_json(client):
    html_404 = client.get("/rota-que-nao-existe")
    assert html_404.status_code == 404
    assert "Página não encontrada" in html_404.get_data(as_text=True)

    api_404 = client.get("/api/nao-existe")
    assert api_404.status_code == 404
    assert api_404.get_json() == {"error": "Recurso não encontrado."}

