# -*- coding: utf-8 -*-
"""Aviso por mail cuando un trabajo se traba (Fase B).

Usa `mail_smtp` (contrasena de aplicacion de Gmail), NO `mail_gmail.py`, que
depende del token de Google de Hermes.

El cuerpo **no lleva datos de clientes**: ni caratula, ni CUIJ, ni nombres.
Solo el tipo de trabajo y un motivo corto. El que avisa es el asistente de esa
PC; los destinatarios se configuran en `MAIL_AVISOS` del config.py.
"""
import mail_smtp

ASUNTO = "Asistente juridico: un trabajo quedo trabado"


def cuerpo(tipo, motivo=""):
    """Texto del aviso. Sin datos del expediente, a proposito."""
    return "\n".join([
        "El asistente juridico tiene un trabajo trabado.",
        "",
        f"Tipo: {tipo}",
        f"Motivo: {motivo or 'sin detalle'}",
        "",
        "Revisar la seccion Atencion del panel, en esa PC.",
        "",
        "Este aviso no incluye datos del expediente.",
    ])


def destinatarios():
    try:
        import config
    except Exception:
        return []
    d = getattr(config, "MAIL_AVISOS", None) or []
    if isinstance(d, str):
        d = [d]
    return [x for x in d if str(x).strip()]


def avisar_trabajo_trabado(tipo, motivo="", cfg=None):
    """Manda el aviso si hay destinatarios y SMTP. Nunca rompe: devuelve bool."""
    dest = destinatarios()
    if not dest:
        return False
    try:
        return bool(mail_smtp.enviar(ASUNTO, cuerpo(tipo, motivo), dest, cfg=cfg))
    except Exception:
        return False
