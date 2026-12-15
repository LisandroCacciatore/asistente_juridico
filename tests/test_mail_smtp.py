# -*- coding: utf-8 -*-
"""Envío por SMTP: no depende del token de Google de Hermes."""
import os
import sys

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)
os.chdir(RAIZ)

import mail_smtp

CFG = {
    "host": "smtp.gmail.com",
    "port": 587,
    "user": "cuenta@ejemplo.test",
    "password": "app-password-falsa",
    "remitente": "Estudio Segovia <cuenta@ejemplo.test>",
}


class SMTPFalso:
    """Registra lo que le piden, sin abrir conexión."""

    instancias = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port, self.timeout = host, port, timeout
        self.llamadas = []
        self.mensaje = None
        SMTPFalso.instancias.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        self.contexto = context
        self.llamadas.append("starttls")

    def login(self, user, password):
        self.llamadas.append(("login", user))

    def send_message(self, msg):
        self.mensaje = msg
        self.llamadas.append("send")


def test_envia_con_config_valida():
    SMTPFalso.instancias.clear()
    ok = mail_smtp.enviar(
        "Trabajo sin terminar",
        "Cuerpo del aviso",
        ["dueno@ejemplo.test", "estudio@ejemplo.test"],
        cfg=CFG,
        smtp_cls=SMTPFalso,
    )
    assert ok is True
    s = SMTPFalso.instancias[0]
    assert s.host == "smtp.gmail.com" and s.port == 587
    assert s.llamadas[0] == "starttls"
    assert s.llamadas[1] == ("login", "cuenta@ejemplo.test")
    assert "dueno@ejemplo.test" in s.mensaje["To"]
    assert "estudio@ejemplo.test" in s.mensaje["To"]
    assert s.mensaje["Subject"] == "Trabajo sin terminar"


def test_destinatario_unico_como_string():
    SMTPFalso.instancias.clear()
    mail_smtp.enviar("Asunto", "Cuerpo", "uno@ejemplo.test", cfg=CFG, smtp_cls=SMTPFalso)
    assert SMTPFalso.instancias[0].mensaje["To"] == "uno@ejemplo.test"


def test_sin_credenciales_avisa_claro():
    malo = dict(CFG, password="")
    with pytest.raises(mail_smtp.ErrorSMTP) as e:
        mail_smtp.enviar("Asunto", "Cuerpo", ["a@ejemplo.test"], cfg=malo)
    assert "SMTP_PASS" in str(e.value)


def test_sin_destinatarios_avisa():
    with pytest.raises(mail_smtp.ErrorSMTP):
        mail_smtp.enviar("Asunto", "Cuerpo", [], cfg=CFG, smtp_cls=SMTPFalso)


def test_falla_de_smtp_se_convierte_en_ErrorSMTP():
    class Roto(SMTPFalso):
        def login(self, user, password):
            raise RuntimeError("auth rechazada")

    with pytest.raises(mail_smtp.ErrorSMTP) as e:
        mail_smtp.enviar("Asunto", "Cuerpo", ["a@ejemplo.test"], cfg=CFG, smtp_cls=Roto)
    assert "No se pudo mandar el correo" in str(e.value)


def test_starttls_va_antes_del_login():
    """Sin starttls no se manda nada: no hay envío en claro."""
    SMTPFalso.instancias.clear()
    mail_smtp.enviar("asunto", "cuerpo", ["a@b.test"], cfg=CFG, smtp_cls=SMTPFalso)
    llamadas = [c[0] if isinstance(c, tuple) else c for c in SMTPFalso.instancias[0].llamadas]
    assert llamadas.index("starttls") < llamadas.index("login")


def test_timeout_configurado():
    SMTPFalso.instancias.clear()
    mail_smtp.enviar("asunto", "cuerpo", ["a@b.test"], cfg=CFG, smtp_cls=SMTPFalso)
    assert SMTPFalso.instancias[0].timeout == 20


class SMTPQueRechaza(SMTPFalso):
    def login(self, user, password):
        import smtplib
        raise smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")


def test_error_no_expone_la_password():
    """El mensaje de error no puede llevar la contraseña."""
    SMTPFalso.instancias.clear()
    with pytest.raises(mail_smtp.ErrorSMTP) as e:
        mail_smtp.enviar("asunto", "cuerpo", ["a@b.test"], cfg=CFG, smtp_cls=SMTPQueRechaza)
    assert CFG["password"] not in str(e.value)


def test_starttls_verifica_certificado():
    """No se asume que smtplib verifique: el contexto lo exige explicitamente."""
    import ssl

    SMTPFalso.instancias.clear()
    mail_smtp.enviar("asunto", "cuerpo", ["a@b.test"], cfg=CFG, smtp_cls=SMTPFalso)
    ctx = SMTPFalso.instancias[0].contexto
    assert ctx is not None, "starttls() se llamo sin context"
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True
