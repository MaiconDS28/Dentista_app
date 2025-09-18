from flask_wtf import FlaskForm
from wtforms import StringField, DateTimeLocalField, TextAreaField, PasswordField, SubmitField
from wtforms.validators import DataRequired, Email, Length

class LoginForm(FlaskForm):
    username = StringField("Usuário", validators=[DataRequired()])
    password = PasswordField("Senha", validators=[DataRequired()])
    submit = SubmitField("Entrar")

class AppointmentForm(FlaskForm):
    patient_name = StringField("Nome do paciente", validators=[DataRequired(), Length(max=120)])
    patient_email = StringField("E-mail", validators=[DataRequired(), Email(), Length(max=200)])
    patient_phone = StringField("WhatsApp (+55...)", validators=[Length(max=30)])
    starts_at = DateTimeLocalField("Início", format="%Y-%m-%dT%H:%M", validators=[DataRequired()])
    notes = TextAreaField("Observações")
    submit = SubmitField("Agendar")