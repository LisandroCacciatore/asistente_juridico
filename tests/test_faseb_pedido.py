# -*- coding: utf-8 -*-
"""Epica 1 de la Fase B: traer_novedades por el punto unico.

Nada de esto toca SISFE: el monitor se reemplaza por un doble.
"""
import os
import sys

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)
os.chdir(RAIZ)

from fastapi.testclient import TestClient

import servidor

TOKEN_PORTAL = "tok-portal-de-prueba"
TOKEN_ASISTENTE = "tok-asistente-de-prueba"


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    monkeypatch.setattr(servidor, "TOKEN_ASISTENTE", TOKEN_ASISTENTE, raising=False)
    monkeypatch.setattr(servidor, "TOKEN_PORTAL", TOKEN_PORTAL, raising=False)
    monkeypatch.setattr(servidor, "_RUTA_COOLDOWN", str(tmp_path / "cooldown.json"))
    monkeypatch.setattr(servidor, "JOBS", {})
    return TestClient(servidor.app)


def _pedir(c, accion, token=TOKEN_PORTAL):
    return c.post(
        "/api/faseb/pedido",
        json={"datos": {"accion": accion}},
        headers={"X-Asistente-Token": token},
    )


def test_pedido_sin_token_es_401(cliente):
    r = cliente.post("/api/faseb/pedido", json={"datos": {"accion": "traer_novedades"}})
    assert r.status_code == 401


def test_pedido_con_host_ajeno_es_403():
    c = TestClient(servidor.app, base_url="http://evil.example")
    r = c.post(
        "/api/faseb/pedido",
        json={"datos": {"accion": "traer_novedades"}},
        headers={"X-Asistente-Token": TOKEN_PORTAL},
    )
    assert r.status_code == 403


def test_token_del_dashboard_no_puede_pedir(cliente):
    r = _pedir(cliente, "traer_novedades", token=TOKEN_ASISTENTE)
    assert r.status_code == 403


def test_accion_fuera_de_lista_es_400(cliente):
    r = _pedir(cliente, "borrar_todo")
    assert r.status_code == 400
    assert "no permitida" in r.json()["error"]


def test_traer_novedades_lanza_el_ciclo(cliente, monkeypatch):
    llamadas = []
    import monitor_playwright
    monkeypatch.setattr(monitor_playwright, "ciclo", lambda *a, **k: llamadas.append(1))

    r = _pedir(cliente, "traer_novedades")
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert r.json().get("job_id")

    for j in list(servidor.JOBS.values()):
        j["event"].set()
    assert llamadas == [1]


def test_segundo_pedido_inmediato_es_409(cliente, monkeypatch):
    import monitor_playwright
    monkeypatch.setattr(monitor_playwright, "ciclo", lambda *a, **k: None)

    assert _pedir(cliente, "traer_novedades").status_code == 200
    for j in list(servidor.JOBS.values()):
        j["event"].set()
    r2 = _pedir(cliente, "traer_novedades")
    assert r2.status_code == 409
    assert "Espera" in r2.json()["error"]


def test_un_solo_trabajo_de_lectura_a_la_vez(cliente, monkeypatch):
    import threading

    import monitor_playwright

    liberar = threading.Event()
    monkeypatch.setattr(monitor_playwright, "ciclo", lambda *a, **k: liberar.wait(5))
    monkeypatch.setattr(servidor, "_leer_cooldown", lambda: 0.0)

    assert _pedir(cliente, "traer_novedades").status_code == 200
    r2 = _pedir(cliente, "traer_novedades")
    liberar.set()
    assert r2.status_code == 409
    assert "en curso" in r2.json()["error"]
    for j in list(servidor.JOBS.values()):
        j["event"].set()


def test_el_trabajo_queda_listo_en_la_cola(cliente, monkeypatch):
    """Regresion: Cola.crear genera su propio id. Usar el de JOBS fallaba."""
    import time as _time

    import monitor_playwright
    monkeypatch.setattr(monitor_playwright, "ciclo", lambda *a, **k: None)

    r = _pedir(cliente, "traer_novedades")
    assert r.status_code == 200
    jid = r.json()["job_id"]
    estados = []
    for _ in range(80):
        estados = [(t.get("tipo"), t.get("estado")) for t in servidor.COLA.listar()]
        if any(e == "listo" for _, e in estados):
            break
        _time.sleep(0.05)
    assert any(e == "listo" for _, e in estados), estados
