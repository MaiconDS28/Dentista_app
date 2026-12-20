from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DateTimeLocalField,
    DecimalField,
    IntegerField,
    PasswordField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import (
    DataRequired,
    Email,
    EqualTo,
    Length,
    NumberRange,
    Optional,
    ValidationError,
)

from models import ALL_APPOINTMENT_STATUSES
from utils import normalize_phone, validate_password_strength


def _validate_phone_field(form, field):
    if not field.data or not field.data.strip():
        return
    try:
        normalize_phone(field.data)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc


class LoginForm(FlaskForm):
    username = StringField("Usuário", validators=[DataRequired(message="Informe o usuário."), Length(max=80)])
    password = PasswordField("Senha", validators=[DataRequired(message="Informe a senha.")])
    remember = BooleanField("Manter conectado neste dispositivo")
    submit = SubmitField("Entrar no Painel")


class AppointmentForm(FlaskForm):
    service_id = SelectField("Procedimento", coerce=int, validators=[DataRequired(message="Selecione um procedimento.")])
    dentist_id = SelectField("Profissional", coerce=int, validators=[DataRequired(message="Selecione um profissional.")])
    patient_name = StringField(
        "Nome completo",
        validators=[
            DataRequired(message="Informe seu nome completo."),
            Length(min=3, max=120, message="O nome deve ter entre 3 e 120 caracteres."),
        ],
    )
    patient_email = StringField(
        "E-mail",
        validators=[
            DataRequired(message="Informe seu e-mail."),
            Email(message="Informe um endereço de e-mail válido."),
            Length(max=200),
        ],
    )
    patient_phone = StringField(
        "WhatsApp / Telefone",
        validators=[Optional(), Length(max=30), _validate_phone_field],
    )
    starts_at = DateTimeLocalField(
        "Data e horário",
        format="%Y-%m-%dT%H:%M",
        validators=[DataRequired(message="Selecione a data e o horário desejados.")],
    )
    notes = TextAreaField(
        "Observações ou sintomas (opcional)",
        validators=[Optional(), Length(max=1000, message="Máximo de 1000 caracteres.")],
    )
    lgpd_consent = BooleanField(
        "Concordo com o uso dos meus dados exclusivamente para agendamento e confirmação da consulta (LGPD).",
        validators=[DataRequired(message="É necessário concordar com o termo de privacidade para agendar.")],
    )
    submit = SubmitField("Confirmar Agendamento")


class ProtocolLookupForm(FlaskForm):
    protocol_code = StringField(
        "Código do Protocolo",
        validators=[
            DataRequired(message="Informe o código do protocolo."),
            Length(min=5, max=20, message="Código de protocolo inválido."),
        ],
    )
    patient_email = StringField(
        "E-mail cadastrado",
        validators=[
            DataRequired(message="Informe o e-mail utilizado no agendamento."),
            Email(message="Informe um e-mail válido."),
            Length(max=200),
        ],
    )
    submit = SubmitField("Consultar Agendamento")


class AdminAppointmentEditForm(FlaskForm):
    service_id = SelectField("Procedimento", coerce=int, validators=[DataRequired()])
    dentist_id = SelectField("Profissional", coerce=int, validators=[DataRequired()])
    starts_at = DateTimeLocalField(
        "Data e horário",
        format="%Y-%m-%dT%H:%M",
        validators=[DataRequired(message="Informe data e horário.")],
    )
    status = SelectField(
        "Status",
        choices=[(s, s) for s in ALL_APPOINTMENT_STATUSES],
        validators=[DataRequired()],
    )
    notes = TextAreaField("Observações do paciente", validators=[Optional(), Length(max=1000)])
    admin_notes = TextAreaField("Anotações internas da clínica (privado)", validators=[Optional(), Length(max=2000)])
    submit = SubmitField("Salvar Alterações")


class DentistForm(FlaskForm):
    name = StringField("Nome completo", validators=[DataRequired(), Length(min=3, max=120)])
    cro = StringField("Registro CRO", validators=[DataRequired(), Length(min=3, max=40)])
    specialty = StringField("Especialidade", validators=[DataRequired(), Length(min=3, max=120)])
    bio = TextAreaField("Resumo profissional", validators=[Optional(), Length(max=600)])
    avatar_color = SelectField(
        "Cor de destaque",
        choices=[
            ("#0f766e", "Verde Clínica"),
            ("#0369a1", "Azul Oceano"),
            ("#4338ca", "Índigo"),
            ("#047857", "Esmeralda"),
            ("#b45309", "Âmbar"),
            ("#be185d", "Rosa Escuro"),
        ],
        default="#0f766e",
    )
    is_active = BooleanField("Profissional ativo para agendamentos", default=True)
    submit = SubmitField("Salvar Profissional")


class ServiceForm(FlaskForm):
    name = StringField("Nome do procedimento", validators=[DataRequired(), Length(min=3, max=120)])
    description = TextAreaField("Descrição", validators=[Optional(), Length(max=500)])
    duration_minutes = IntegerField(
        "Duração (minutos)",
        validators=[DataRequired(), NumberRange(min=15, max=240, message="Duração entre 15 e 240 minutos.")],
        default=30,
    )
    price_brl = DecimalField(
        "Valor estimado (R$)",
        places=2,
        validators=[DataRequired(), NumberRange(min=0, max=50000)],
        default=180.00,
    )
    icon = SelectField(
        "Ícone",
        choices=[
            ("bi-clipboard2-pulse", "Avaliação / Diagnóstico"),
            ("bi-stars", "Limpeza / Estética"),
            ("bi-brightness-high", "Clareamento"),
            ("bi-shield-check", "Restauração / Proteção"),
            ("bi-sliders2", "Ortodontia"),
            ("bi-lightning-charge", "Urgência"),
            ("bi-heart-pulse", "Tratamento Especializado"),
        ],
        default="bi-clipboard2-pulse",
    )
    is_active = BooleanField("Procedimento ativo", default=True)
    submit = SubmitField("Salvar Procedimento")


class ChangePasswordForm(FlaskForm):
    current_password = PasswordField("Senha atual", validators=[DataRequired(message="Informe a senha atual.")])
    new_password = PasswordField("Nova senha", validators=[DataRequired(message="Informe a nova senha.")])
    confirm_password = PasswordField(
        "Confirmar nova senha",
        validators=[
            DataRequired(message="Confirme a nova senha."),
            EqualTo("new_password", message="A confirmação não confere com a nova senha."),
        ],
    )
    submit = SubmitField("Atualizar Senha")

    def validate_new_password(self, field):
        ok, err = validate_password_strength(field.data)
        if not ok:
            raise ValidationError(err)
