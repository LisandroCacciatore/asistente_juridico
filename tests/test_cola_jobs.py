# -*- coding: utf-8 -*-
"""Regresion del bug de integracion de la cola (PR #8 / #11).

`_lanzar` le pasaba a `Cola.crear` el job_id como si fuera el tipo: la cola
creaba un trabajo con OTRO id y los `pasar` fallaban en silencio. La cola
quedaba sin seguir los trabajos, y un reinicio no marcaba los dudosos.
"""
import os
import sys
import time

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)
os.chdir(RAIZ)

import estado
import faseb_cola
import servidor


@pytest.fixture
def cola_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(servidor, "COLA", faseb_cola.Cola(str(tmp_path / "c.json")))
    monkeypatch.setattr(servidor, "JOBS", {})
    return servidor.COLA


def _esperar(cond, timeout=4.0):
    fin = time.time() + timeout
    while time.time() < fin:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_la_cola_termina_en_listo(cola_tmp):
    servidor._lanzar("firmar", "c1", lambda pausar: None)
    assert _esperar(lambda: bool(cola_tmp.listar("listo"))), cola_tmp.listar()
    trabajo = cola_tmp.listar("listo")[0]
    assert trabajo["tipo"] == "firmar", trabajo
    assert trabajo["id_cedula"] == "c1", trabajo


def test_la_pausa_mueve_la_cola(cola_tmp):
    def trabajo(pausar):
        pausar("poner el token")

    import threading
    listo = threading.Event()

    def correr():
        servidor._lanzar("firmar", "c1", trabajo)
        listo.set()

    correr()
    assert _esperar(lambda: any(t["estado"] == "esperando_humano" for t in cola_tmp.listar()))
    job_id = next(iter(servidor.JOBS))
    servidor.JOBS[job_id]["event"].set()
    assert _esperar(lambda: bool(cola_tmp.listar("listo")))


class _ColaQueFalla:
    """Simula la cola rota: todo lo que se le pide lanza."""

    def crear(self, *a, **k):
        raise RuntimeError("disco lleno")

    def pasar(self, *a, **k):
        raise RuntimeError("disco lleno")


def test_error_de_cola_queda_en_log(tmp_path, monkeypatch):
    monkeypatch.setattr(servidor, "COLA", _ColaQueFalla())
    monkeypatch.setattr(servidor, "JOBS", {})
    monkeypatch.setattr(estado, "ARCHIVO_LOG", str(tmp_path / "log.jsonl"))

    servidor._lanzar("firmar", "c1", lambda pausar: None)

    contenido = open(str(tmp_path / "log.jsonl"), encoding="utf-8").read()
    assert "cola_error" in contenido, contenido
    assert "disco lleno" in contenido
