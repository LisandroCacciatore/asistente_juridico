# -*- coding: utf-8 -*-
# ============================================================
#  ACCIONES.PY — Motor del panel "Acciones del secretario"
# ------------------------------------------------------------
#  Cada acción del dashboard entra por acá. Hay dos motores:
#
#    local       → un script del repo, determinista y sin IA.
#                  (cédula desde texto, apertura de cuenta judicial)
#
#    secretario  → hace falta INTERPRETAR un texto (un decreto, una
#                  demanda, un informe de saldos), así que lo resuelve
#                  Hermes cargando la skill del estudio. Corre en un
#                  proceso aparte, acotado en turnos y en tiempo.
#
#  Regla que no se rompe: el secretario PREPARA. No firma, no presenta
#  y no envía: los mails quedan como borradores y los actos
#  irreversibles son del abogado.
# ============================================================

import os
import re
import shutil
import subprocess
import sys
import tempfile

import sesion   # quién opera, y con qué identidad (SPEC D18 y D25)

BASE = os.path.dirname(os.path.abspath(__file__))
SKILLS_DIR = os.path.join(BASE, "skills")


class AccionError(Exception):
    """Falla prevista de una acción: el mensaje se muestra tal cual."""


def _correr(cmd, timeout=900, cwd=BASE, env_extra=None):
    """Corre un proceso y mata TODO el árbol si se pasa de tiempo.

    En Windows los nietos (node, Chrome de Playwright) sobreviven si se
    mata solo el proceso padre: hay que matar el árbol con taskkill /T /F,
    o el job queda colgado para siempre.
    """
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)

    p = subprocess.Popen(
        cmd, cwd=cwd, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
    )
    try:
        out, _ = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)],
                           capture_output=True)
        else:
            p.kill()
        p.communicate()
        raise AccionError(
            f"Se pasó de {timeout // 60} minutos y lo corté. "
            "Revisá la ventana de Chrome y volvé a intentar."
        )
    return p.returncode, (out or "").strip()


# ============================================================
#  Motor local
# ============================================================

def _demandado_de_caratula(caratula):
    """Saca la parte demandada del «X c/ Y s/ Z» de la carátula."""
    m = re.search(r"\bc\s*/\s*(.+?)\s+s\s*/", caratula or "", re.I)
    return m.group(1).strip() if m else ""


def _destinatarios_de_datos(datos, caratula):
    """A quién va la cédula, según lo que se tildó en el panel (D8).

    Si el panel mandó la lista, se respeta tal cual (es la decisión del
    abogado). Si no vino nada —una corrida por consola, la skill vieja—
    se mantiene el comportamiento de siempre: la parte demandada.
    """
    elegidos = datos.get("destinatarios")
    if isinstance(elegidos, list):
        limpios = []
        for d in elegidos:
            if isinstance(d, dict):
                nombre = (d.get("nombre") or "").strip()
                domicilio = (d.get("domicilio") or "").strip()
            else:
                nombre, domicilio = str(d).strip(), ""
            if nombre:
                limpios.append({"nombre": nombre, "domicilio": domicilio})
        if limpios:
            return limpios
    return [{"nombre": _demandado_de_caratula(caratula), "domicilio": "Domicilio constituido"}]


def detectar_destinatarios(datos, pausar=None):
    """Lee el decreto pegado y dice a quién habría que notificar.

    Es el paso previo que pide D8: mostrar la lista para que el abogado
    confirme ANTES de que exista un PDF. No genera nada, no registra
    nada y no toca ningún portal — es sólo lectura del texto.

    Devuelve también lo que se interpretó (carátula, CUIJ, fuero,
    ciudad) para que la confirmación sea sobre datos concretos y no
    sobre un "confiá en mí".
    """
    from cedula_desde_texto import (
        es_sentencia, extraer_caratula, extraer_cuij, extraer_juzgado,
        extraer_ciudad, extraer_fuero, extraer_destinatarios, extraer_peritos,
    )
    from cedulas import es_designacion_perito

    texto = (datos.get("texto") or "").strip()
    if len(texto) < 40:
        raise AccionError("Pegá el decreto completo: encabezado, fecha y parte resolutiva.")

    caratula = extraer_caratula(texto)

    # Domicilio común por defecto: el que el repo venía imprimiendo. Cada
    # fila lo puede pisar desde el panel, y vacío = no se imprime.
    dom = (datos.get("domicilio") or "Domicilio constituido").strip()

    # La cédula de peritos va AL PERITO (así lo dice el acta del sorteo), no a
    # las partes de la carátula: si se ofrecieran las partes, el abogado
    # generaría una cédula a nombre de quien no corresponde.
    if es_designacion_perito(texto):
        peritos = [dict(p, rol="Perito designado (acta del sorteo)", origen="acta",
                        domicilio=p.get("domicilio") or dom)
                   for p in extraer_peritos(texto)]
        return {
            "ok": True,
            "caratula": caratula,
            "cuij": extraer_cuij(texto),
            "juzgado": extraer_juzgado(texto),
            "fuero": extraer_fuero(texto) or "LABORAL",
            "ciudad": extraer_ciudad(texto) or "ROSARIO",
            "es_sentencia": es_sentencia(texto),
            "tipo": "peritos",
            "destinatarios": peritos,
            "aviso": "" if peritos else (
                "Es una designación de perito, pero no pude separar los nombres del "
                "acta. Escribilos a mano abajo."
            ),
        }

    detectados = extraer_destinatarios(texto, caratula) if caratula else []
    for d in detectados:
        d["domicilio"] = dom

    return {
        "ok": True,
        "caratula": caratula,
        "cuij": extraer_cuij(texto),
        "juzgado": extraer_juzgado(texto),
        "fuero": extraer_fuero(texto) or "LABORAL",
        "ciudad": extraer_ciudad(texto) or "ROSARIO",
        "es_sentencia": es_sentencia(texto),
        "destinatarios": detectados,
        "aviso": "" if caratula else (
            "No pude leer la carátula del encabezado. Sin carátula la cédula sale sin "
            "el «autos caratulados»: revisá el texto o escribí la carátula a mano."
        ),
    }


def cedula(datos, pausar=None):
    """Cédula a partir del texto pegado. Motor del repo, sin IA."""
    from cedula_desde_texto import (
        es_sentencia, recortar_sentencia, extraer_caratula,
        extraer_cuij, extraer_fecha_decreto, extraer_juzgado,
        extraer_ciudad, extraer_fuero,
    )
    import generar_cedula

    texto = (datos.get("texto") or "").strip()
    if len(texto) < 40:
        raise AccionError("Pegá el decreto completo: encabezado, fecha y parte resolutiva.")

    es_sent = es_sentencia(texto)
    recortado = recortar_sentencia(texto) if es_sent else texto

    caratula = extraer_caratula(texto) or extraer_caratula(recortado)
    if not caratula:
        raise AccionError(
            "No pude leer la carátula. Pegá el encabezado del decreto, "
            "donde dice «APELLIDO c/ PARTE s/ OBJETO»."
        )
    cuij = extraer_cuij(texto)
    fecha = extraer_fecha_decreto(texto)
    juzgado = extraer_juzgado(texto)
    destinatarios = _destinatarios_de_datos(datos, caratula)

    entrada = {
        "caratula": caratula,
        "cuij": cuij,
        "fecha_decreto": fecha,
        "texto_decreto": recortado,
        "juzgado": juzgado,
        "tipo": "auto",                     # lo deducen las reglas del repo
        "destinatarios": destinatarios,
    }

    # De quién va a ser esta cédula (SPEC D25). Se graba con la identidad del
    # acto de generación; si no hay ninguna, queda vacío y se fija en el
    # primer acto del portal. Nunca se inventa.
    entrada["identidad_cadena"] = sesion.identidad_para_el_acto(datos.get("identidad"))

    # Ciudad y fuero solo si se detectaron: si se pasaran vacíos, la plantilla
    # los tomaría como dato válido e imprimiría un hueco en vez de su default.
    ciudad = extraer_ciudad(texto)
    if ciudad:
        entrada["ciudad"] = ciudad
    fuero = extraer_fuero(texto)
    if fuero:
        entrada["fuero"] = fuero
    registradas = generar_cedula.generar(entrada)
    if not registradas:
        raise AccionError("El generador no devolvió ninguna cédula.")

    primera = registradas[0]
    cuantas = len(registradas)
    etiqueta = primera.get("tipoLabel", "Cédula")
    mensaje = (
        f"{etiqueta} generada — revisala en «Listas para firmar»" if cuantas == 1
        else f"{cuantas} cédulas generadas — revisalas en «Listas para firmar»"
    )
    return {
        "ok": True,
        "mensaje": mensaje,
        "generadas": [r.get("id") for r in registradas],
        "caratula": caratula,
        "cuij": cuij,
        "destinatario": destinatarios[0]["nombre"],
        "destinatarios": [d["nombre"] for d in destinatarios],
        "recortada": es_sent,
        "archivos": [r.get("ruta_pdf") for r in registradas],
    }


def cuenta(datos, pausar=None):
    """Apertura de cuenta judicial en el Banco Municipal (Playwright)."""
    cuij = (datos.get("cuij") or "").strip()
    if not re.fullmatch(r"21-\d{8}-\d", cuij):
        raise AccionError("El CUIJ va con el formato 21-00000001-0.")

    script = os.path.join(
        SKILLS_DIR, "apertura-cuenta-judicial-banco-municipal",
        "scripts", "apertura_cuenta_judicial.py",
    )
    if not os.path.isfile(script):
        raise AccionError("No encuentro el script de apertura de cuenta en el repo.")

    salida = os.path.join(tempfile.gettempdir(), "aj_cuenta_" + cuij.replace("-", "_"))
    os.makedirs(salida, exist_ok=True)
    cmd = [sys.executable, script, "--cuij", cuij, "--out", salida]
    if (datos.get("caratula") or "").strip():
        cmd += ["--caratula", datos["caratula"].strip()]

    if pausar:
        pausar("Se va a abrir el SISFE con tu perfil de Chrome.\n"
               "Si te pide iniciar sesión, hacelo en la ventana y apretá «Ya está, continuar».")

    rc, out = _correr(cmd, timeout=900)
    if rc != 0:
        raise AccionError(f"El script terminó con error (código {rc}).\n{out[-600:]}")

    archivos = []
    if os.path.isdir(salida):
        archivos = sorted(f for f in os.listdir(salida)
                          if f.lower().endswith((".pdf", ".png")))
    return {
        "ok": True,
        "mensaje": "Capturas tomadas y PDF armado — listo para el mail al Banco",
        "salida": salida,
        "archivos": archivos,
        "detalle": out[-400:],
    }


# ============================================================
#  La regla de la cadena (SPEC D25)
# ============================================================

def verificar_cadena(id_cedula, identidad):
    """De quién es esta cédula, y con qué identidad se puede actuar.

    *"Del SISFE que bajé, es el mismo que tiene que firmar."* Una cédula
    pertenece a una sola identidad: la sesión con la que se leyó el
    expediente, la firma que se le pone y la sesión con la que se notifica
    son la misma persona. El operador puede ser cualquiera y puede usar sus
    claves o las de un compañero; lo que no puede es mezclar.

    Si ya está fijada y no es la que se quiere usar, **se frena con el
    motivo** (no se corrige en silencio ni se sigue igual). Si todavía no
    está fijada, devuelve la que corresponde: el que llama la graba.
    """
    if not id_cedula:
        return identidad
    import estado as estado_app

    fijada = estado_app.cadena_de(id_cedula)
    if fijada and identidad and fijada != identidad:
        raise AccionError(
            f"Esta cédula es de {sesion.detalle_identidad(fijada)} y se está "
            f"por usar la identidad de {identidad}.\n"
            "Del SISFE que salió, es el mismo que tiene que firmar y notificar: "
            "no se puede cruzar. Si la cédula está bien, actuá con esa identidad; "
            "si no, hay que rehacer la cédula."
        )
    return fijada or identidad


# ============================================================
#  SISFE: subir la cédula firmada (Fase 6)
# ============================================================

def _datos_de_fila(cedula):
    """Destinatario, titulo y fecha para distinguir LA fila en SISFE."""
    dest = ""
    if cedula.get("dest"):
        dest = (cedula["dest"][0] or {}).get("n", "")
    return {
        "destinatario": dest,
        "titulo": cedula.get("sisfe_descripcion") or cedula.get("tipoLabel") or "",
        "fecha": cedula.get("sisfe_fecha") or "",
    }


def notificar_sisfe(datos, pausar=None):
    """Carga la cédula firmada en el SISFE y deja todo listo para notificar.

    NO notifica: deja la descripción, el adjunto y las partes cargadas, y
    el clic en NOTIFICAR es del abogado (misma regla que el mail). Meta
    Jurídico no participa: sale del circuito (spec D1).
    """
    import estado as estado_app
    import sesion
    import sisfe_notificar

    id_cedula = (datos.get("id_cedula") or "").strip()
    ruta = (datos.get("ruta_pdf") or "").strip()
    cuij = (datos.get("cuij") or "").strip()
    caratula = (datos.get("caratula") or "").strip()

    # Si viene el id de la cédula, el resto sale de estado.json: el panel
    # no tiene que repetir datos ni puede equivocarse en el CUIJ.
    #
    # OJO con el archivo: de estado.json se toma SOLO `ruta_firmada`. Si
    # cayera a `ruta_pdf` cuando todavía no se firmó, subiría al SISFE la
    # cédula SIN FIRMAR — y el portal la aceptaría igual.
    if id_cedula:
        c = estado_app.obtener_cedula(id_cedula) or {}
        if not ruta:
            ruta = c.get("ruta_firmada") or ""
        cuij = cuij or (c.get("cuij") or "")
        caratula = caratula or (c.get("caratula") or "")

    if not ruta:
        raise AccionError(
            "Esa cédula no tiene PDF firmado: firmala primero (el SISFE "
            "recibe la cédula firmada, no el borrador)."
        )
    if not os.path.isfile(ruta):
        raise AccionError(f"No encuentro el PDF firmado en el disco: {ruta}")
    if not cuij:
        raise AccionError(
            "La cédula no tiene CUIJ, y sin CUIJ no se puede encontrar el "
            "expediente en el SISFE."
        )

    # Con qué identidad y con qué perfil se actúa (SPEC D18 y D24). Por
    # defecto, la del que está operando; si alguien opera con la sesión de
    # otro, el panel lo puede decir y queda asentado.
    identidad = sesion.identidad_para_el_acto(datos.get("identidad"))
    identidad = verificar_cadena(id_cedula, identidad)
    perfil = sesion.perfil_de(identidad)

    # La pausa va recién acá: avisa que se va a abrir una ventana. Si algo de
    # lo de arriba falla, no tiene sentido hacerte apretar «continuar» para
    # después contarte que el archivo no estaba.
    if pausar:
        pausar = sesion.pausar_con_identidad(pausar, identidad)

    if id_cedula:
        dup = sisfe_notificar.hay_pendiente_igual(
            cuij, caratula=caratula, pausar=pausar, perfil=perfil,
            **_datos_de_fila(estado_app.obtener_cedula(id_cedula) or {}))
        if dup.get("pendiente"):
            estado_app.marcar_dudosa(
                id_cedula,
                "Ya hay una fila «Pendiente de envio» igual en SISFE: no se duplica.")
            raise AccionError(
                "Ya hay una fila «Pendiente de envio» igual en SISFE. No se "
                "duplica: la cédula quedó marcada como dudosa para revisar.")

    r = sisfe_notificar.subir(ruta, cuij, caratula=caratula, pausar=pausar, perfil=perfil)
    if not r.get("ok"):
        raise AccionError("No quedó cargada: " + (" ".join(r.get("avisos") or [])
                                                  or "sin detalle"))

    if id_cedula:
        estado_app.fijar_cadena(id_cedula, identidad)
        estado_app.marcar_cargada_sisfe(
            id_cedula, descripcion=r.get("descripcion", ""), identidad=identidad)

    return {
        "ok": True,
        "mensaje": "Cargada en el SISFE — falta que aprietes NOTIFICAR",
        "cuij": cuij,
        "id_sisfe": r.get("id_sisfe"),
        "descripcion": r.get("descripcion"),
        "partes": [f'{p["caracter"]}: {p["parte"]}' for p in r.get("partes", [])],
        "tildadas": len(r.get("tildadas", [])),
        "avisos": r.get("avisos", []),
        "identidad": identidad,
        "notificado": False,
    }


def marcar_notificada(datos, pausar=None):
    """El abogado confirma que apretó NOTIFICAR: ahí se cierra la cédula.

    Antes de borrar el PDF se confirma en SISFE (SOLO LECTURA) que la fila
    quedo como «Enviada». Si no figura o no se puede verificar, el PDF se
    conserva y se avisa (decision del estudio, 15/12/2026).
    """
    import estado as estado_app
    import sesion
    import sisfe_notificar

    id_cedula = (datos.get("id_cedula") or "").strip()
    cedula = estado_app.obtener_cedula(id_cedula)
    if not cedula:
        raise AccionError("No encuentro esa cédula en el registro.")

    identidad = sesion.identidad_para_el_acto(datos.get("identidad"))
    perfil = sesion.perfil_de(identidad)

    r = sisfe_notificar.verificar_enviada(
        cedula.get("cuij", ""), caratula=cedula.get("caratula", ""),
        pausar=pausar, perfil=perfil, **_datos_de_fila(cedula),
        reintentos=3, espera=2)
    if not r.get("enviada"):
        detalle = " ".join(r.get("avisos") or []) or "sin detalle"
        raise AccionError(
            "No pude confirmar en SISFE que la fila figure como «Enviada»: "
            + detalle + " El PDF se conserva.")

    estado_app.registrar_log("notificada_en_sisfe", id_cedula,
                             cedula.get("caratula", ""), cedula.get("cuij", ""),
                             identidad=identidad)
    estado_app.marcar_presentada(id_cedula, identidad=identidad)
    return {"ok": True, "mensaje": "Cédula cerrada: notificada en el SISFE"}


# ============================================================
#  Motor "secretario": Hermes con la skill del estudio
# ============================================================
#  Las skills viven en skills/ como texto: es el procedimiento que
#  escribió el estudio. En vez de depender de que Hermes las tenga
#  instaladas, el procedimiento viaja DENTRO del pedido (--query-file,
#  que no interpreta nada de shell). Así la única fuente de verdad
#  sigue siendo skills/ del repo.
_SKILLS_SECRETARIO = {
    "art":           ("cliente-art-nuevo",              "Alta de un cliente nuevo de ART"),
    "boletas":       ("oficio-incumplimiento-boletas",  "Oficios por incumplimiento de boletas"),
    "raeo":          ("oficio-raeo",                    "Oficio al RAEO"),
    "transferencia": ("transferencia-de-capital",       "Transferencia de capital"),
}


def _texto_skill(nombre):
    """Lee el procedimiento de una skill del repo (archivo suelto o carpeta)."""
    candidatos = [
        os.path.join(SKILLS_DIR, nombre, "SKILL.md"),
        os.path.join(SKILLS_DIR, nombre + ".md"),
    ]
    for ruta in candidatos:
        if os.path.isfile(ruta):
            with open(ruta, encoding="utf-8") as f:
                return f.read()
    raise AccionError(f"No encuentro el procedimiento de la skill «{nombre}» en skills/.")


_PROMPT = """Sos el secretario del estudio del Dr. Santiago Segovia. Estás corriendo en la carpeta
del repo asistente_juridico, en la misma máquina donde está el estudio.

SEGUÍ AL PIE DE LA LETRA EL SIGUIENTE PROCEDIMIENTO:
============================================================
{procedimiento}
============================================================

Datos que aportó el abogado ({titulo}):
---8<---
{texto}
---8<---

Reglas que no podés romper, aunque el procedimiento diga otra cosa:
- Escribí TODOS los archivos de salida en: {carpeta}
- NO envíes ningún mail. Si el procedimiento pide dejar un mail, creá un BORRADOR en Gmail
  y nada más: el envío es un acto del abogado.
- No firmes, no presentes y no abras portales: esos actos son del abogado.
- Usá las plantillas y los scripts que ya están en el repo; no inventes formatos nuevos.

Cuando termines, respondé en 3 líneas como máximo:
1) qué archivos generaste (con la ruta completa),
2) qué datos faltaron o quedaron dudosos,
3) qué tiene que hacer el abogado a mano.
"""


def secretario(accion, datos, pausar=None):
    """Corre Hermes en un proceso aparte con el procedimiento de la skill."""
    skill, titulo = _SKILLS_SECRETARIO[accion]
    texto = (datos.get("texto") or "").strip()
    if len(texto) < 30:
        raise AccionError("Pegá el texto completo: el secretario necesita leerlo para armar los documentos.")

    carpeta = os.path.join(tempfile.gettempdir(), f"aj_{accion}")
    os.makedirs(carpeta, exist_ok=True)

    if pausar:
        pausar("El secretario está armando los documentos.\nPuede tardar un par de minutos.")

    prompt = _PROMPT.format(
        procedimiento=_texto_skill(skill), titulo=titulo, texto=texto, carpeta=carpeta,
    )
    ruta_prompt = os.path.join(carpeta, "pedido.txt")
    with open(ruta_prompt, "w", encoding="utf-8") as f:
        f.write(prompt)

    exe = shutil.which("hermes") or "hermes"
    cmd = [
        exe, "chat",
        "--query-file", ruta_prompt,   # el texto no se interpreta: va tal cual
        "-Q",                          # solo la respuesta final
        "--in", BASE,
        "--max-turns", "30",           # acotado: no es una sesión abierta
        "--run-budget", "600",
    ]
    rc, out = _correr(cmd, timeout=700, cwd=BASE)
    if rc != 0:
        raise AccionError(
            "El secretario no pudo terminar el trabajo.\n" + (out[-700:] or f"código {rc}")
        )

    archivos = []
    for nombre in sorted(os.listdir(carpeta)):
        if nombre.lower().endswith((".pdf", ".docx", ".doc", ".json", ".txt")) and nombre != "pedido.txt":
            archivos.append(nombre)
    return {
        "ok": True,
        "mensaje": f"{titulo}: el secretario dejó {len(archivos) or 'los'} archivo(s) listos",
        "salida": carpeta,
        "archivos": archivos,
        "detalle": out[-600:],
    }


# ============================================================
#  Dispatcher
# ============================================================

def ejecutar(accion, datos, pausar=None):
    """Corre una acción del panel y devuelve su resultado."""
    if accion == "destinatarios":
        return detectar_destinatarios(datos, pausar)
    if accion == "cedula":
        return cedula(datos, pausar)
    if accion == "cuenta":
        return cuenta(datos, pausar)
    if accion == "notificar_sisfe":
        return notificar_sisfe(datos, pausar)
    if accion == "marcar_notificada":
        return marcar_notificada(datos, pausar)
    if accion in _SKILLS_SECRETARIO:
        return secretario(accion, datos, pausar)
    raise AccionError(f"Acción desconocida: {accion}")


if __name__ == "__main__":
    import json

    if len(sys.argv) < 3:
        print("Uso: python acciones.py <cedula|cuenta|art|boletas|raeo|transferencia> datos.json")
        raise SystemExit(1)
    with open(sys.argv[2], encoding="utf-8") as f:
        print(json.dumps(ejecutar(sys.argv[1], json.load(f)), ensure_ascii=False, indent=2))
