# -*- coding: utf-8 -*-
"""Cuando se borra el PDF de una cedula presentada (Fase B, tarea 1).

Tres cosas que tienen que valer:

1. El PDF NO se borra al hacer clic: borrarlo es de `marcar_notificada`, la
   accion donde la persona confirma que apreto NOTIFICAR en SISFE.
2. Si la presentacion falla o queda dudosa, el PDF se conserva.
3. Cuando si se borra, queda el registro (fecha, estado, identidad) y no el
   archivo.

Todo por la puerta real: `acciones.ejecutar(...)`.
"""
import os
import sys

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)

import acciones  # noqa: E402
import estado  # noqa: E402
import sesion  # noqa: E402

CUIJ = "21-00000011-1"
CARATULA = "GONZALEZ C/ ART EJEMPLO S/ ENFERMEDAD LABORAL"


@pytest.fixture(autouse=True)
def _archivos_temporales(tmp_path, monkeypatch):
    monkeypatch.setattr(estado, "ARCHIVO", str(tmp_path / "estado.json"))
    monkeypatch.setattr(estado, "ARCHIVO_LOG", str(tmp_path / "log_acciones.jsonl"))
    monkeypatch.setattr(sesion, "ARCHIVO", str(tmp_path / "sesion.json"))
    yield tmp_path


def _cedula_firmada(tmp_path):
    ruta_pdf = tmp_path / "cedula.pdf"
    ruta_pdf.write_bytes(b"%PDF-1.4\n")
    firmada = tmp_path / "cedula_FIRMADO.pdf"
    firmada.write_bytes(b"%PDF-1.4\n% firmada\n")
    estado.registrar_cedula({
        "id": "quiroga_000001", "caratula": CARATULA, "cuij": CUIJ,
        "ruta_pdf": str(ruta_pdf), "ruta_firmada": str(firmada),
        "estado": "firmada",
    })
    return "quiroga_000001", str(firmada), str(ruta_pdf)


def _subida_falsa(monkeypatch, resultado):
    import sisfe_notificar

    def falso(*a, **k):
        return resultado

    monkeypatch.setattr(sisfe_notificar, "subir", falso)
    monkeypatch.setattr(
        sisfe_notificar, "hay_pendiente_igual",
        lambda *a, **k: {"ok": True, "pendiente": False, "avisos": []})


def _enviada_falsa(monkeypatch, enviada=True):
    import sisfe_notificar
    def falso(cuij, caratula=None, usar_chrome=True, pausar=None, perfil=None, **k):
        return {"ok": enviada, "enviada": enviada,
                "avisos": [] if enviada else ["La fila no figura como Enviada."]}
    monkeypatch.setattr(sisfe_notificar, "verificar_enviada", falso)


def _ok():
    return {"ok": True, "cuij": CUIJ, "caratula_portal": CARATULA,
            "id_sisfe": "10000000000", "descripcion": "16/09/2026",
            "adjuntado": True, "partes": []}


def test_el_pdf_no_se_borra_al_hacer_clic(monkeypatch, tmp_path):
    """`notificar_sisfe` sube y pausa; el PDF sigue ahi hasta que una persona confirma."""
    id_cedula, firmada, original = _cedula_firmada(tmp_path)
    _subida_falsa(monkeypatch, _ok())

    acciones.ejecutar("notificar_sisfe", {"id_cedula": id_cedula})

    assert os.path.isfile(firmada), "el planteo del PDF no puede borrarse al subir"
    assert os.path.isfile(original)
    assert estado.obtener_cedula(id_cedula)["estado"] == "precargada"


def test_si_la_presentacion_falla_el_pdf_se_conserva(monkeypatch, tmp_path):
    id_cedula, firmada, original = _cedula_firmada(tmp_path)
    _subida_falsa(monkeypatch, {"ok": False, "error": "SISFE no respondio"})

    with pytest.raises(acciones.AccionError):
        acciones.ejecutar("notificar_sisfe", {"id_cedula": id_cedula})

    assert os.path.isfile(firmada)
    assert os.path.isfile(original)
    assert estado.obtener_cedula(id_cedula)["estado"] == "firmada"


def test_al_confirmar_queda_el_registro_sin_el_archivo(monkeypatch, tmp_path):
    id_cedula, firmada, original = _cedula_firmada(tmp_path)
    _subida_falsa(monkeypatch, _ok())
    acciones.ejecutar("notificar_sisfe", {"id_cedula": id_cedula})
    _enviada_falsa(monkeypatch)

    acciones.ejecutar("marcar_notificada", {"id_cedula": id_cedula})

    cedula = estado.obtener_cedula(id_cedula)
    assert cedula["estado"] == "presentada"
    assert cedula.get("fecha_presentada"), "tiene que quedar la fecha"
    assert not os.path.isfile(firmada)
    assert not os.path.isfile(original)
    entradas = [l for l in estado.leer_log() if l["accion"] == "presentada"]
    assert entradas, "tiene que quedar el registro de la presentacion"
    assert entradas[0]["id"] == id_cedula


def test_si_en_sisfe_no_figura_enviada_el_pdf_se_conserva(monkeypatch, tmp_path):
    """Decision 15/12/2026: antes de borrar hay que ver «Enviada» en SISFE."""
    id_cedula, firmada, original = _cedula_firmada(tmp_path)
    _subida_falsa(monkeypatch, _ok())
    acciones.ejecutar("notificar_sisfe", {"id_cedula": id_cedula})
    _enviada_falsa(monkeypatch, enviada=False)

    with pytest.raises(acciones.AccionError) as e:
        acciones.ejecutar("marcar_notificada", {"id_cedula": id_cedula})

    assert "Enviada" in str(e.value)
    assert os.path.isfile(firmada)
    assert estado.obtener_cedula(id_cedula)["estado"] != "presentada"


def test_si_ya_hay_una_fila_pendiente_igual_no_se_duplica(monkeypatch, tmp_path):
    """Decision 15/12/2026: no se duplica; la cedula queda dudosa."""
    import sisfe_notificar
    id_cedula, _, _ = _cedula_firmada(tmp_path)
    _subida_falsa(monkeypatch, _ok())
    monkeypatch.setattr(sisfe_notificar, "hay_pendiente_igual",
                        lambda *a, **k: {"ok": True, "pendiente": True, "avisos": []})

    with pytest.raises(acciones.AccionError) as e:
        acciones.ejecutar("notificar_sisfe", {"id_cedula": id_cedula})

    assert "dudosa" in str(e.value).lower()
    assert estado.obtener_cedula(id_cedula)["estado"] == "dudosa"
