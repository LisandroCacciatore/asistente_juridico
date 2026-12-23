# -*- coding: utf-8 -*-
"""Aviso por mail cuando un trabajo se traba (Fase B, D15)."""
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)
os.chdir(RAIZ)

import avisos
import mail_smtp


def test_el_cuerpo_no_lleva_datos_de_clientes():
    t = avisos.cuerpo("firmar", "se corto mientras corria")
    assert "firmar" in t
    assert "no incluye datos del expediente" in t.lower()
    for dato in ("CUIJ", "caratula", "Perez", "Gonzalez"):
        assert dato not in t


def test_avisa_a_los_destinatarios(monkeypatch):
    enviados = {}

    def falso(asunto, cuerpo, destinatarios, cfg=None):
        enviados["asunto"], enviados["cuerpo"], enviados["dest"] = asunto, cuerpo, destinatarios
        return True

    monkeypatch.setattr(mail_smtp, "enviar", falso)
    monkeypatch.setattr(avisos, "destinatarios", lambda: ["estudio@ejemplo.test"])
    assert avisos.avisar_trabajo_trabado("firmar", "error de SISFE") is True
    assert enviados["dest"] == ["estudio@ejemplo.test"]
    assert "trabado" in enviados["asunto"].lower()


def test_sin_destinatarios_no_hace_nada(monkeypatch):
    monkeypatch.setattr(avisos, "destinatarios", lambda: [])
    assert avisos.avisar_trabajo_trabado("firmar", "x") is False


def test_si_el_smtp_falla_no_rompe(monkeypatch):
    def revienta(*a, **k):
        raise RuntimeError("SMTP caido")

    monkeypatch.setattr(mail_smtp, "enviar", revienta)
    monkeypatch.setattr(avisos, "destinatarios", lambda: ["estudio@ejemplo.test"])
    assert avisos.avisar_trabajo_trabado("firmar", "x") is False
