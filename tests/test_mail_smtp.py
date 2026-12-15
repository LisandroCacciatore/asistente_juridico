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
        self.host, self.port = host, port
        self.llamadas = []
        self.mensaje = None
        SMTPFalso.instancias.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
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
