# -*- coding: utf-8 -*-
"""La fila de la lista se distingue por destinatario + titulo + fecha.

No alcanza con el CUIJ ni con la caratula: en un mismo expediente puede haber
varias cedulas y las filas se parecen entre si (decision 15/12/2026).
"""
import os
import sys

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)
os.chdir(RAIZ)

import sisfe_notificar as sn

FILA = "Cedula 16/12/2026  Caja Forense  Notificacion del decreto  Enviada"


def test_fila_coincide_con_los_tres_datos():
    assert sn._fila_coincide(FILA, "Caja Forense", "Notificacion del decreto", "16/12/2026")


def test_fila_no_coincide_con_otra_parte():
    assert not sn._fila_coincide(FILA, "Prevencion ART", "Notificacion del decreto", "16/12/2026")
    assert not sn._fila_coincide(FILA, "Caja Forense", "Otro titulo", "16/12/2026")
    assert not sn._fila_coincide(FILA, "Caja Forense", "Notificacion del decreto", "17/12/2026")


def test_fila_sin_datos_no_coincide():
    assert not sn._fila_coincide(FILA)


class _Ctx:
    def __enter__(self):
        return (None, None)

    def __exit__(self, *a):
        return False


def _simular_sisfe(monkeypatch, filas):
    monkeypatch.setattr(sn, "abrir_navegador", lambda *a, **k: _Ctx())
    monkeypatch.setattr(sn, "_entrar", lambda page, pausar: True)
    monkeypatch.setattr(sn, "_id_del_expediente", lambda page, cuij, pausar: "1")
    monkeypatch.setattr(sn, "_leer_filas", lambda page, id_exp, pausar: filas)


def test_verificar_enviada_distingue_otra_parte(monkeypatch):
    _simular_sisfe(monkeypatch, [FILA])
    r = sn.verificar_enviada("21-00000011-1", destinatario="Prevencion ART",
                             titulo="Notificacion del decreto", fecha="16/12/2026")
    assert r["enviada"] is False


def test_verificar_enviada_encuentra_la_propia(monkeypatch):
    _simular_sisfe(monkeypatch, [FILA])
    r = sn.verificar_enviada("21-00000011-1", destinatario="Caja Forense",
                             titulo="Notificacion del decreto", fecha="16/12/2026")
    assert r["enviada"] is True


def test_hay_pendiente_igual_distingue_otra_parte(monkeypatch):
    _simular_sisfe(monkeypatch, ["Cedula 16/12/2026  Otra Parte  Tildeo  Pendiente de envio"])
    r = sn.hay_pendiente_igual("21-00000011-1", destinatario="Caja Forense",
                               titulo="Notificacion del decreto", fecha="16/12/2026")
    assert r["pendiente"] is False


def test_reintenta_si_sisfe_no_responde(monkeypatch):
    """Si SISFE no responde, reintenta antes de rendirse (sin tocar el PDF)."""
    intentos = {"n": 0}

    def abrir(*a, **k):
        intentos["n"] += 1
        if intentos["n"] < 3:
            raise RuntimeError("SISFE no responde")
        return _Ctx()

    monkeypatch.setattr(sn, "abrir_navegador", abrir)
    monkeypatch.setattr(sn, "_entrar", lambda page, pausar: True)
    monkeypatch.setattr(sn, "_id_del_expediente", lambda *a: "1")
    monkeypatch.setattr(sn, "_leer_filas", lambda *a: [FILA])

    r = sn.verificar_enviada("21-00000011-1", destinatario="Caja Forense",
                             titulo="Notificacion del decreto", fecha="16/12/2026",
                             reintentos=3, espera=0)
    assert r["enviada"] is True
    assert intentos["n"] == 3


def test_si_falla_siempre_no_confirma(monkeypatch):
    def abrir(*a, **k):
        raise RuntimeError("SISFE no responde")

    monkeypatch.setattr(sn, "abrir_navegador", abrir)
    r = sn.verificar_enviada("21-00000011-1", destinatario="Caja Forense",
                             titulo="Notificacion del decreto", fecha="16/12/2026",
                             reintentos=2, espera=0)
    assert r["enviada"] is False
    assert r["ok"] is False
    assert "no pude verificar" in r["avisos"][0].lower()
