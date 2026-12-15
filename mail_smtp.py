# -*- coding: utf-8 -*-
"""Envío de correo por SMTP con contraseña de aplicación (Fase B).

Por qué existe: `mail_gmail.py` usa el token de Google de Hermes, que está en
una app en modo Testing y se revoca cada pocos días. El asistente no debería
depender de las credenciales de quien lo construyó.

Este módulo usa una cuenta del estudio con contraseña de aplicación:
  - no depende de OAuth ni de la app de Google;
  - no vence solo;
  - la configuración vive en config.py (fuera del repo).

Variables en config.py:
    SMTP_HOST   (por defecto smtp.gmail.com)
    SMTP_PORT   (por defecto 587, con STARTTLS)
    SMTP_USER   la casilla que envía
    SMTP_PASS   contraseña de aplicación (16 caracteres, sin espacios)
    MAIL_DESDE  remitente visible (si falta, se usa SMTP_USER)
"""
import smtplib
import ssl
from email.message import EmailMessage


class ErrorSMTP(Exception):
    """Falla de configuración o de envío, con mensaje para el usuario."""


def config_smtp(cfg=None):
    """Lee la configuración. `cfg` es para los tests (evita tocar config.py)."""
    if cfg is not None:
        return cfg
    import config as _c
    return {
        "host": getattr(_c, "SMTP_HOST", "") or "smtp.gmail.com",
        "port": int(getattr(_c, "SMTP_PORT", 587) or 587),
        "user": getattr(_c, "SMTP_USER", "") or "",
        "password": getattr(_c, "SMTP_PASS", "") or "",
        "remitente": getattr(_c, "MAIL_DESDE", "") or getattr(_c, "SMTP_USER", "") or "",
    }


def enviar(asunto, cuerpo, destinatarios, cfg=None, smtp_cls=None):
    """Manda un correo de texto plano. Devuelve True si salió.

    `destinatarios` es una lista (o un string con una dirección).
    """
    c = config_smtp(cfg)
    if isinstance(destinatarios, str):
        destinatarios = [destinatarios]
    destinatarios = [d.strip() for d in destinatarios if d and d.strip()]
    if not destinatarios:
        raise ErrorSMTP("No hay destinatarios para el aviso.")
    if not c.get("user") or not c.get("password"):
        raise ErrorSMTP(
            "Falta SMTP_USER o SMTP_PASS en config.py: no se puede mandar el correo."
        )

    msg = EmailMessage()
    msg["Subject"] = asunto
    msg["From"] = c.get("remitente") or c["user"]
    msg["To"] = ", ".join(destinatarios)
    msg.set_content(cuerpo)

    cls = smtp_cls or smtplib.SMTP
    try:
        with cls(c["host"], c["port"], timeout=20) as s:
            s.starttls(context=ssl.create_default_context())
            s.login(c["user"], c["password"])
            s.send_message(msg)
    except ErrorSMTP:
        raise
    except Exception as e:  # smtplib, socket, auth...
        raise ErrorSMTP(f"No se pudo mandar el correo: {e}") from e
    return True
