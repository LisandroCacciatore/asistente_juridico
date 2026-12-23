# -*- coding: utf-8 -*-
# ============================================================
#  SERVIDOR.PY — Agente local (FastAPI). Puente entre el
#                dashboard (HTML) y los scripts de Playwright.
# ------------------------------------------------------------
#  La pausa humana se resuelve por HTTP: el trabajo de Playwright
#  corre en segundo plano; cuando llega a la firma o al 2FA, el
#  dashboard muestra un botón "Ya está → continuar" que la destraba.
#
#  ARRANCAR:
#     python servidor.py
#  Luego abrir http://localhost:8000
# ============================================================

import collections
import csv
import datetime
import hmac
import io
import json
import os
import sys
import time
import uuid
import threading
import traceback
from urllib.parse import urlsplit

# Consola Windows a prueba de Unicode (ver nota en _navegador.py).
for _flujo in (sys.stdout, sys.stderr):
    try:
        _flujo.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse, PlainTextResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn

from firma import firmar, firmar_lote
import config
import estado
import sesion
import generar_cedula
import acciones
import faseb_cola
import faseb_acciones
import mail_gmail

app = FastAPI(title="Asistente Jurídico — Estudio Segovia")
BASE = os.path.dirname(os.path.abspath(__file__))

# CORS abierto SIN credentials: permite que el dashboard funcione también
# embebido (webview/preview). El middleware anti-CSRF de abajo sigue
# protegiendo las mutaciones: exige Origin == Host, y deja pasar los
# requests sin Origin (scripts locales) y Origin "null" (webviews locales
# de confianza). Un sitio externo que intente POSTear queda bloqueado.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "http://127.0.0.1:8100",
        "http://localhost:8100",
    ],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.middleware("http")
async def _proteger_csrf(request: Request, call_next):
    """Anti-CSRF mínimo (Fase 0).

    El dashboard corre en localhost y dispara acciones que tocan portales
    (firmar, subir, continuar). Un sitio web malicioso abierto en el mismo
    navegador podría mandar un <form> cross-site a http://localhost:8000
    sin que CORS lo frene (los forms simples no hacen preflight).

    Defensa: en requests con mutación (POST/PUT/PATCH/DELETE), si el
    navegador manda el header Origin, su host debe coincidir con el Host
    del request. Los requests sin Origin (curl, scripts locales, el propio
    fetch same-origin cuando el servidor corre en otra IP) no se tocan:
    el navegador SIEMPRE manda Origin en un POST cross-site.
    """
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        origin = request.headers.get("origin")
        if origin:
            host = request.headers.get("host", "")
            try:
                origen_host = urlsplit(origin).netloc
            except ValueError:
                origen_host = ""
            if origen_host and origen_host != host:
                return JSONResponse(
                    {"ok": False, "error": "Origen no permitido"},
                    status_code=403,
                )
    return await call_next(request)

# --- Token compartido portal -> asistente (Fase B, épica 1) --------
# El portal manda este token en cada pedido. Vive en config.py, que está en
# .gitignore. Si está vacío el servidor no lo exige: es el modo compatible con
# el dashboard actual, que todavía no lo manda.
#
# ALCANCE REAL: esto protege del navegador y de otros hosts, NO de un proceso
# local. `GET /` entrega el token sin credencial, así que cualquier proceso del
# mismo usuario puede leerlo —igual que puede leer config.py—. El objetivo es
# que un sitio web ajeno no pueda disparar acciones ni leer el estado.
TOKEN_ASISTENTE = str(getattr(config, "TOKEN_ASISTENTE", "") or "")
# El portal tiene su propia credencial: sólo puede pedir ACCIONES_PORTAL.
# Así, aunque el portal se vea comprometido, no puede ordenar cualquier cosa.
TOKEN_PORTAL = str(getattr(config, "TOKEN_PORTAL", "") or "")

# Hosts propios. Un dominio que resuelve a 127.0.0.1 (DNS rebinding) manda
# `Host: evil.com` con `Origin: https://evil.com`: ambos coinciden, así que el
# control de Origin solo no alcanza. Esto sí lo frena.
# El host que usa el TestClient de la suite se inyecta en tests/conftest.py:
# no debe existir en el código de producción.
HOSTS_PERMITIDOS = {"127.0.0.1", "localhost", "::1"}
_extra = str(getattr(config, "HOSTS_ASISTENTE", "") or "")
HOSTS_PERMITIDOS |= {h.strip().lower() for h in _extra.split(",") if h.strip()}

# Un POST nuevo queda protegido por olvido: se exige token en TODOS salvo los
# que se listen acá. Hoy no hay excepciones.
POSTS_SIN_TOKEN = frozenset()


def _host_de(request):
    """Host sin puerto, en minúsculas."""
    host = (request.headers.get("host") or "").strip().lower()
    if host.startswith("["):            # IPv6 literal: [::1]:8000
        return host.split("]")[0].lstrip("[")
    return host.split(":")[0]


@app.middleware("http")
async def _validar_host(request: Request, call_next):
    """Rechaza el DNS rebinding: sólo se atiende a hosts propios."""
    if _host_de(request) not in HOSTS_PERMITIDOS:
        try:
            estado.registrar_log(
                "pedido_rechazado", "",
                detalle=f"host no permitido: {_host_de(request)[:40]}",
            )
        except Exception:
            pass
        return JSONResponse(
            {"ok": False, "error": "Host no permitido"},
            status_code=403,
        )
    return await call_next(request)


@app.middleware("http")
async def _exigir_token(request: Request, call_next):
    """Sin token válido no se ejecuta ninguna acción.

    Se aplica a todos los POST salvo `POSTS_SIN_TOKEN`, no a las lecturas: el
    panel del dashboard sigue consultando estado y PDFs. Si TOKEN_ASISTENTE
    está vacío no se exige nada (modo compatible).
    """
    if request.method == "POST" and request.url.path not in POSTS_SIN_TOKEN:
        recibido = request.headers.get("x-asistente-token", "")
        origen = ""
        if TOKEN_ASISTENTE and hmac.compare_digest(recibido, TOKEN_ASISTENTE):
            origen = "asistente"
        elif TOKEN_PORTAL and hmac.compare_digest(recibido, TOKEN_PORTAL):
            origen = "portal"
        elif TOKEN_ASISTENTE or TOKEN_PORTAL:
            try:
                estado.registrar_log(
                    "pedido_rechazado", "",
                    detalle="credencial ausente o invalida",
                )
            except Exception:
                pass  # el rechazo no puede depender del registro
            return JSONResponse(
                {"ok": False, "error": "Credencial invalida"},
                status_code=401,
            )
        request.state.origen = origen
    return await call_next(request)


# --- Registro de trabajos en curso -------------------------------
# job_id -> {status, message, event, result, error, tipo, id_cedula}
JOBS = {}

# Cola persistente (Fase B, épica 3). Es un registro en disco: si falla, el
# dashboard sigue funcionando igual.
COLA = faseb_cola.Cola(faseb_cola.RUTA_POR_DEFECTO)


def _registrar_cola(accion, *args, **kwargs):
    """Toda escritura en la cola pasa por acá: si falla, se loguea y sigue.

    El error NO puede quedar solo en la consola: si la cola falla en silencio,
    los trabajos quedan sin rastro y nadie se entera. Queda en `log_acciones`.
    """
    try:
        return accion(*args, **kwargs)
    except Exception as e:
        traceback.print_exc()
        try:
            estado.registrar_log(
                "cola_error", "", detalle=f"{type(e).__name__}: {e}"[:200]
            )
        except Exception:
            traceback.print_exc()
        return None


def _pausar_factory(job_id, job_cola=None):
    """Devuelve una función de pausa que, en vez de esperar ENTER en
    consola, marca el trabajo como 'esperando' y bloquea hasta que el
    dashboard llame a /api/continuar/{job_id}. Se puede llamar varias
    veces dentro de un mismo trabajo (ej: login + PIN por documento
    en el modo lote).

    `job_cola` es el id del trabajo en la cola persistente: `Cola.crear`
    genera su propio id, que no es el `job_id` de JOBS.
    """
    def pausar(mensaje):
        job = JOBS[job_id]
        job["message"] = mensaje
        job["status"] = "esperando"
        job["event"].clear()
        if job_cola:
            _registrar_cola(COLA.pasar, job_cola, "esperando_humano", mensaje[:200])
        job["event"].wait()          # se destraba desde el dashboard
        job["status"] = "corriendo"
        job["message"] = ""
        if job_cola:
            _registrar_cola(COLA.pasar, job_cola, "corriendo")
    return pausar


def _lanzar(tipo, id_cedula, trabajo, identidad=None):
    """Crea un job y corre `trabajo(pausar)` en un hilo aparte.

    Además lo registra en la cola persistente (Fase B, épica 3), para que un
    reinicio no borre el rastro. Si la cola falla, el job sigue igual.
    """
    job_id = uuid.uuid4().hex[:8]
    JOBS[job_id] = {
        "status": "corriendo", "message": "", "event": threading.Event(),
        "result": None, "error": None, "tipo": tipo, "id_cedula": id_cedula,
    }
    creado = _registrar_cola(COLA.crear, tipo, id_cedula, identidad or "")
    job_cola = creado.get("id") if isinstance(creado, dict) else None
    if job_cola:
        # La cola tiene maquina de estados: pedido -> en_cola -> corriendo.
        _registrar_cola(COLA.pasar, job_cola, "en_cola")
        _registrar_cola(COLA.pasar, job_cola, "corriendo")

    def correr():
        job = JOBS[job_id]
        try:
            job["result"] = trabajo(_pausar_factory(job_id, job_cola))
            job["status"] = "listo"
            if job_cola:
                _registrar_cola(COLA.pasar, job_cola, "listo")
        except Exception as e:
            job["status"] = "error"
            job["error"] = str(e)
            if job_cola:
                _registrar_cola(COLA.pasar, job_cola, "error", str(e)[:200])
            traceback.print_exc()
            # Aviso por mail (sin datos del expediente): si el SMTP no esta
            # configurado, avisos.avisar_trabajo_trabado devuelve False y sigue.
            try:
                import avisos
                avisos.avisar_trabajo_trabado(tipo, str(e)[:150])
            except Exception:
                pass

    threading.Thread(target=correr, daemon=True).start()
    return job_id


# --- Modelos de entrada ------------------------------------------
class DatosFirma(BaseModel):
    id_cedula: str
    ruta_pdf: str
    identidad: str | None = None

class ItemLote(BaseModel):
    id_cedula: str
    ruta_pdf: str
    identidad: str | None = None

class DatosFirmaLote(BaseModel):
    items: list[ItemLote]
    # Con que identidad se firma el lote ENTERO (spec Fase 10a). Es una sola:
    # un lote es una sola ventana de FirmAr, o sea el mismo acto repetido, no
    # actos distintos. Si no viene ninguna, vale la de la jornada (D19).
    identidad: str | None = None

class DatosGenerarDesdePendiente(BaseModel):
    id_pendiente: str
    tipo: str

class DatosAccion(BaseModel):
    datos: dict = {}

class DatosDestinatarios(BaseModel):
    texto: str = ""
    domicilio: str | None = None


class DatosSesion(BaseModel):
    operador: str
    identidad: str | None = None


# --- Dashboard ---------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def dashboard():
    with open(os.path.join(BASE, "asistente_juridico.html"), encoding="utf-8") as f:
        html = f.read()
    # El token se inyecta acá, no en un archivo: un sitio de otro origen no
    # puede leer este HTML, así que no puede obtenerlo.
    return html.replace("__TOKEN_ASISTENTE__", TOKEN_ASISTENTE)


# --- Lista de cédulas (lee estado.json) --------------------------
@app.get("/api/cedulas")
def api_cedulas():
    return estado.cargar()


# --- El PDF de una cédula, para verlo en el panel -----------------
# Hasta ahora el modal «Revisar cédula» mostraba los DATOS de la cédula y
# decía «vista previa del PDF», que era mentira: el navegador no puede
# abrir una ruta del disco del servidor. Esta ruta sirve el archivo real.
#
# SEGURIDAD: la ruta del archivo sale SIEMPRE del registro (estado.json),
# nunca de lo que manda el navegador. Así el panel no puede pedir un
# archivo que no sea el de una cédula suya: no hay forma de armar un
# "../" desde afuera.
#
# `cual`: "firmada" (la que baja de FirmAr), "original" (el borrador) o
# "auto" (el firmado si existe, si no el original). Se sirve inline para
# que el navegador lo muestre en el visor en vez de bajarlo.
@app.get("/api/cedula/{id_cedula}/pdf")
def api_cedula_pdf(id_cedula: str, cual: str = "auto"):
    cedula = estado.obtener_cedula(id_cedula)
    if not cedula:
        return JSONResponse(
            {"error": "No encuentro esa cédula en el registro."}, status_code=404)

    original = cedula.get("ruta_pdf") or ""
    firmada = cedula.get("ruta_firmada") or ""
    if cual == "original":
        ruta = original
    elif cual == "firmada":
        ruta = firmada
    else:
        ruta = firmada or original          # auto: el firmado manda

    if not ruta or not os.path.isfile(ruta):
        # Los PDF son transitorios: al notificar la cédula, se borran.
        return JSONResponse(
            {"error": "El PDF no está en el disco. Puede haberse borrado al "
                      "cerrar la cédula, o todavía no se generó."},
            status_code=404)

    return FileResponse(ruta, media_type="application/pdf",
                        filename=os.path.basename(ruta),
                        content_disposition_type="inline")


# --- Quién está trabajando (SPEC D18 y D19) -----------------------
# El panel lo consulta al abrir y en cada refresco (que además marca
# actividad: si nadie mira el panel por 12 horas, la jornada vence y
# vuelve a preguntar).
#
# OJO: mientras el asistente corra local, esto es una DECLARACIÓN, no un
# login (SPEC D23). El login de verdad llega cuando el panel se sirva
# desde el hub, y recién ahí el log deja de ser "lo que alguien dijo ser".
@app.get("/api/sesion")
def api_sesion():
    return sesion.estado_para_el_panel(tocar=True)


@app.post("/api/sesion")
def api_declarar_sesion(d: DatosSesion):
    try:
        sesion.declarar(d.operador, d.identidad)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    # Queda asentado quién entró, con qué identidad y desde qué máquina.
    estado.registrar_log("sesion_iniciada", "", detalle=f"operador {d.operador}")
    return {"ok": True, **sesion.estado_para_el_panel()}


@app.delete("/api/sesion")
def api_cerrar_sesion():
    sesion.cerrar()
    return {"ok": True, **sesion.estado_para_el_panel()}


# --- Log de acciones (para la sección "Actividad") ----------------
@app.get("/api/log")
def api_log(limite: int = 30):
    return estado.leer_log(limite=limite)


# --- Confirmar el tipo de un pendiente y generar la cédula --------
@app.post("/api/generar_desde_pendiente")
def api_generar_desde_pendiente(d: DatosGenerarDesdePendiente):
    pendiente = estado.obtener_pendiente(d.id_pendiente)
    if not pendiente:
        return {"ok": False, "error": "Ese pendiente ya no está (¿generado o eliminado?)"}

    entrada = dict(pendiente)
    entrada["tipo"] = d.tipo
    entrada.pop("tipo_sugerido", None)

    try:
        regs = generar_cedula.generar(entrada)
    except Exception as e:
        return {"ok": False, "error": str(e)}

    estado.eliminar_pendiente(d.id_pendiente)
    return {"ok": True, "generadas": [r["id"] for r in regs]}


# --- Firmar (una cédula) ------------------------------------------
@app.post("/api/firmar")
def api_firmar(d: DatosFirma):
    def trabajo(pausar):
        # Con qué identidad y con qué perfil: cada uno firma con su Firma
        # Digital y su sesión (SPEC D18 y D24). Antes de abrir el portal se
        # confirma en pantalla con qué identidad se va a actuar (D19).
        # La regla de la cadena (D25): si la cédula ya es de alguien, se firma
        # con esa identidad o no se firma.
        identidad = acciones.verificar_cadena(
            d.id_cedula, sesion.identidad_para_el_acto(d.identidad))
        ruta_firmada = firmar(
            d.ruta_pdf,
            pausar=sesion.pausar_con_identidad(pausar, identidad),
            perfil=sesion.perfil_de(identidad),
        )
        if ruta_firmada:
            # La cédula queda de esta identidad (D25): la notificación va a
            # tener que ser con la misma.
            estado.fijar_cadena(d.id_cedula, identidad)
            estado.marcar_firmada(d.id_cedula, ruta_firmada, identidad=identidad)
        return {"ruta_firmada": ruta_firmada}
    job_id = _lanzar("firma", d.id_cedula, trabajo)
    return {"job_id": job_id}


# --- Firmar en lote (varias cédulas, una sola ventana) ------------
@app.post("/api/firmar_lote")
def api_firmar_lote(d: DatosFirmaLote):
    items = [{"id_cedula": it.id_cedula, "ruta_pdf": it.ruta_pdf} for it in d.items]

    def trabajo(pausar):
        # La identidad del lote la elige el panel (Fase 10a). Antes esto era
        # `identidad_para_el_acto()` sin argumento: el lote entero usaba
        # siempre la identidad de la jornada, y `ItemLote.identidad` existia
        # en el modelo pero se descartaba al armar `items`. No habia forma de
        # decir "esto se firma con la sesion de un companero".
        identidad = sesion.identidad_para_el_acto(d.identidad)

        # Cada cédula del lote tiene que ser de la misma identidad (D25): se
        # firman todas en una sola sesión de FirmAr, así que no se puede
        # mezclar gente en el mismo lote. Si alguna es de otro, se frena acá.
        for it in items:
            identidad = acciones.verificar_cadena(it["id_cedula"], identidad)

        def on_resultado(id_cedula, ruta_firmada):
            # se guarda en estado.json apenas termina CADA documento,
            # no al final del lote (si se corta a mitad de camino, no
            # se pierde lo ya firmado).
            if ruta_firmada:
                estado.fijar_cadena(id_cedula, identidad)
                estado.marcar_firmada(id_cedula, ruta_firmada, identidad=identidad)
        resultados = firmar_lote(
            items,
            pausar=sesion.pausar_con_identidad(pausar, identidad),
            on_resultado=on_resultado,
            perfil=sesion.perfil_de(identidad),
        )
        return {"resultados": resultados}

    job_id = _lanzar("firma_lote", "lote", trabajo)
    return {"job_id": job_id}


# --- Subir la cédula al SISFE --------------------------------------
# Acá NO hay ruta propia: la subida es la acción `notificar_sisfe` y su
# único camino es POST /api/skill/<accion>, que es el que usa el panel.
#
# La ruta vieja POST /api/subir (Meta Jurídico, con su `DatosSubida` y el
# import de `meta_juridico`) se eliminó el 24/09/2026: desde que Meta salió
# del circuito (spec D1) el panel no la llamaba nunca, así que era código
# muerto que igual importaba el módulo dormido al arrancar el servidor.
#
# OJO con una cosa que se malinterpreta: esa ruta era el único lugar que
# marcaba "Solicita Revisión" (`estado.marcar_atencion`). NO es una red de
# seguridad que se pierde al sacarla — es una decisión del 16/09/2026 que
# la reemplazó, y está fijada por test. Ver
# tests/test_acciones_sisfe.py::test_si_el_portal_no_quedo_listo_avisa_y_no_marca_nada
# y el docstring de test_cargarla_en_el_sisfe_no_la_saca_de_la_pantalla:
# si el paso del SISFE le cambiara el estado a la cédula, desaparecería de
# todas las secciones del panel y el abogado se quedaría sin dónde apretar
# «ya la notifiqué». Por eso un fallo del portal AVISA y deja la cédula
# como estaba (en «firmada», lista para reintentar), en vez de esconderla
# en «Solicita Revisión».


# --- Destinatarios de una cédula (paso previo, sin generar nada) ---
# El panel pide esto ANTES de generar: lee el decreto pegado y devuelve
# a quién habría que notificar, para que el abogado destilde lo que no
# va (D8). Es sólo parseo de texto: no hay job, no hay portal, no hay
# archivos. Si el texto no alcanza, el panel muestra el motivo.
@app.post("/api/destinatarios")
def api_destinatarios(d: DatosDestinatarios):
    try:
        return acciones.ejecutar("destinatarios", {"texto": d.texto, "domicilio": d.domicilio or ""})
    except acciones.AccionError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:
        traceback.print_exc()
        return {"ok": False, "error": "No pude leer el texto: " + str(e)[:200]}


# --- Estado de un trabajo (el dashboard lo consulta) -------------
@app.get("/api/estado/{job_id}")
def api_estado(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        return {"status": "desconocido"}
    resp = {"status": job["status"], "message": job["message"], "tipo": job["tipo"]}
    if job["status"] == "listo":
        resp["result"] = job["result"]
    if job["status"] == "error":
        resp["error"] = job["error"]
    return resp


# --- Continuar (el botón "Ya está" del dashboard) ----------------
@app.post("/api/continuar/{job_id}")
def api_continuar(job_id: str):
    job = JOBS.get(job_id)
    if job:
        job["event"].set()
        return {"ok": True}
    return {"ok": False}


# --- Acciones del secretario (las skills del estudio) ------------
# Motor local (scripts del repo) o motor "secretario" (Hermes con la
# skill cargada). Corre en un job: el dashboard muestra el avance y
# las puertas humanas se destraban desde ahí.
@app.post("/api/skill/{accion}")
def api_skill(accion: str, d: DatosAccion, request: Request):
    # Un pedido autenticado con TOKEN_PORTAL sólo puede pedir las acciones de
    # la lista cerrada (épica 2). El dashboard usa TOKEN_ASISTENTE y conserva
    # todas las acciones del asistente.
    if getattr(request.state, "origen", "") == "portal":
        try:
            accion = faseb_acciones.resolver(accion)
        except faseb_acciones.AccionNoPermitida as e:
            try:
                estado.registrar_log("pedido_rechazado", "", detalle=str(e))
            except Exception:
                pass
            return JSONResponse({"ok": False, "error": str(e)}, status_code=400)

    def trabajo(pausar):
        return acciones.ejecutar(accion, d.datos or {}, pausar=pausar)

    job_id = _lanzar("accion:" + accion, accion, trabajo)
    return {"job_id": job_id}


# --- Mail: bandeja y borradores ----------------------------------
# El dashboard NUNCA envía: muestra la bandeja y los borradores que
# preparó el secretario. El envío es un acto del abogado, en Gmail.
CONSULTA_BANDEJA = "in:inbox -category:promotions -category:social newer_than:30d"


def _error_mail(e):
    """Traduce un fallo de Gmail a algo accionable para el abogado."""
    t = str(e)
    if "No hay token" in t:
        return "Falta autorizar la casilla de Gmail en esta máquina."
    if isinstance(e, FileNotFoundError):
        return "Falta autorizar la casilla de Gmail en esta máquina."
    if "invalid_grant" in t or "RefreshError" in type(e).__name__:
        return "La sesión de Gmail venció: hay que volver a autorizar la casilla."
    return "No pude leer la casilla: " + t[:180]


def _avisar_mail(e):
    """Un mail sin autorizar NO es un error inesperado: es lo normal en una
    maquina que todavia no dio el permiso, y en la maquina nueva lo va a ver
    TODAS las veces hasta que lo de (el panel refresca el mail cada 60 s).

    Por eso no se imprime la traza completa: la ventana del servidor es lo
    unico que el abogado tiene a la vista, y una traza de 30 lineas cada minuto
    se lee como "esto esta roto". Se deja una linea. La traza queda para lo que
    si es raro y hay que investigar.
    """
    t = str(e)
    conocido = ("No hay token" in t
                or isinstance(e, FileNotFoundError)
                or "invalid_grant" in t
                or "RefreshError" in type(e).__name__)
    if conocido:
        print("  (mail) " + _error_mail(e))
    else:
        traceback.print_exc()


@app.get("/api/mail/bandeja")
def api_mail_bandeja(max: int = 8):
    try:
        return {"cuenta": mail_gmail.cuenta(),
                "mails": mail_gmail.buscar(CONSULTA_BANDEJA, max)}
    except Exception as e:
        _avisar_mail(e)
        return {"error": _error_mail(e)}


@app.get("/api/mail/borradores")
def api_mail_borradores(max: int = 8):
    try:
        return {"cuenta": mail_gmail.cuenta(),
                "borradores": mail_gmail.listar_borradores(max)}
    except Exception as e:
        _avisar_mail(e)
        return {"error": _error_mail(e)}


@app.get("/api/resumen")
def api_resumen(formato: str = "txt"):
    """Resumen agregado: cantidades por estado y por identidad.

    Sin datos de clientes: no lleva caratulas, CUIJ ni ids. Es lo que se puede
    mandar por correo o archivar en Drive. El CSV completo es de uso interno.
    """
    datos = estado.cargar()
    cedulas = datos.get("cedulas", [])
    por_estado = collections.Counter((c.get("estado") or "sin estado") for c in cedulas)
    por_identidad = collections.Counter((c.get("identidad_cadena") or "sin identidad") for c in cedulas)
    hoy = datetime.date.today().isoformat()
    if formato == "json":
        return {
            "ok": True,
            "fecha": hoy,
            "total": len(cedulas),
            "por_estado": dict(por_estado),
            "por_identidad": dict(por_identidad),
        }
    lineas = [f"Resumen de cedulas - {hoy}", "-" * 40, f"Total: {len(cedulas)}", ""]
    lineas.append("Por estado:")
    for k, v in sorted(por_estado.items()):
        lineas.append(f"  {k}: {v}")
    lineas.append("")
    lineas.append("Por identidad:")
    for k, v in sorted(por_identidad.items()):
        lineas.append(f"  {k}: {v}")
    lineas.append("")
    lineas.append("Sin datos de clientes: solo cantidades.")
    return PlainTextResponse(chr(10).join(lineas) + chr(10))


@app.get("/api/reporte.csv")
def api_reporte_csv():
    """Reporte de cédulas para archivar o enviar al estudio.

    OJO: el archivo contiene datos de clientes (carátula y CUIJ). Es de uso
    interno; no se comparte sin cuidarlo.
    """
    datos = estado.cargar()
    salida = io.StringIO()
    campos = ["id", "caratula", "cuij", "estado", "identidad", "fecha_generada", "tiene_firmado"]
    escritor = csv.DictWriter(salida, fieldnames=campos)
    escritor.writeheader()
    for c in datos.get("cedulas", []):
        escritor.writerow({
            "id": c.get("id", ""),
            "caratula": c.get("caratula", ""),
            "cuij": c.get("cuij", ""),
            "estado": c.get("estado", ""),
            "identidad": c.get("identidad_cadena", ""),
            "fecha_generada": c.get("fecha_generada", ""),
            "tiene_firmado": "si" if c.get("ruta_firmada") else "no",
        })
    nombre = "reporte-" + datetime.date.today().isoformat() + ".csv"
    # BOM: para que Excel abra bien los acentos
    return Response(
        content="\ufeff" + salida.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="' + nombre + '"'},
    )


# --- Fase B, epica 1: traer novedades (solo lectura) ---------------
# Un solo trabajo de lectura por vez, y un tiempo minimo entre pedidos:
# el monitor abre SISFE, y no se lo puede castigar con pedidos repetidos.
TRAER_COOLDOWN_SEG = 300
_RUTA_COOLDOWN = os.path.join(BASE, "data", "traer_novedades.json")


def _leer_cooldown():
    try:
        with open(_RUTA_COOLDOWN, encoding="utf-8") as f:
            return float(json.load(f).get("ts", 0))
    except Exception:
        return 0.0


def _escribir_cooldown(ts):
    try:
        os.makedirs(os.path.dirname(_RUTA_COOLDOWN), exist_ok=True)
        tmp = _RUTA_COOLDOWN + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"ts": ts}, f)
        os.replace(tmp, _RUTA_COOLDOWN)
    except Exception:
        traceback.print_exc()


@app.post("/api/faseb/pedido")
def api_faseb_pedido(d: DatosAccion, request: Request):
    """Pedido del portal. La lista cerrada se aplica aca adentro."""
    if getattr(request.state, "origen", "") != "portal":
        return JSONResponse(
            {"ok": False, "error": "Este pedido es solo para el portal."},
            status_code=403,
        )
    datos = d.datos or {}
    accion = datos.get("accion", "")
    try:
        interna = faseb_acciones.resolver(accion)
    except faseb_acciones.AccionNoPermitida as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)

    if interna == "traer_novedades":
        for j in JOBS.values():
            if j.get("tipo") == "traer_novedades" and j.get("status") in ("corriendo", "esperando"):
                return JSONResponse(
                    {"ok": False, "error": "Ya hay una lectura de SISFE en curso."},
                    status_code=409,
                )
        ahora = time.time()
        falta = TRAER_COOLDOWN_SEG - (ahora - _leer_cooldown())
        if falta > 0:
            return JSONResponse(
                {"ok": False, "error": f"Espera {int(falta)} s antes de volver a pedir."},
                status_code=409,
            )
        _escribir_cooldown(ahora)

        def trabajo(pausar):
            import monitor_playwright
            return monitor_playwright.ciclo()

        job_id = _lanzar("traer_novedades", "", trabajo)
        return {"ok": True, "job_id": job_id}

    return JSONResponse(
        {"ok": False, "error": "Accion sin implementar desde el portal."},
        status_code=400,
    )


@app.get("/api/cola")
def api_cola(estado: str = ""):
    """Trabajos de la cola persistente (Fase B, epica 3).

    Sirve para ver los que quedaron dudosos tras un reinicio: JOBS vive en
    memoria y se vacia, asi que el panel no los mostraria.
    """
    trabajos = _registrar_cola(COLA.listar, estado or None) or []
    return {"ok": True, "trabajos": trabajos}


if __name__ == "__main__":
    # Trabajos que quedaron a medias en la corrida anterior: no se reintentan
    # solos, se marcan como dudosos para que los revise una persona.
    dudosos = _registrar_cola(COLA.recuperar) or []
    if dudosos:
        print(f"  ATENCION: {len(dudosos)} trabajo(s) quedaron a medias.")
        print("  Revisalos en el panel, seccion Atencion, antes de reintentar.")
    print("=" * 52)
    print("  Asistente Jurídico — Estudio Segovia")
    print("  Abrí http://localhost:8000 en el navegador")
    print("  (podés minimizar esta ventana)")
    print("=" * 52)
    if not TOKEN_ASISTENTE:
        print()
        print("  AVISO: TOKEN_ASISTENTE está vacío.")
        print("  Cualquier proceso local puede disparar acciones contra este")
        print("  servidor. Definí el valor en config.py para exigir credencial.")
        try:
            estado.registrar_log(
                "aviso_arranque", "",
                detalle="TOKEN_ASISTENTE vacio: acciones sin credencial",
            )
        except Exception:
            pass
        print()
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
