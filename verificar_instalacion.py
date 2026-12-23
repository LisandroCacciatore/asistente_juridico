# -*- coding: utf-8 -*-
"""Verificacion de la instalacion del asistente. SOLO LECTURA.

No modifica nada: ni el estado, ni la config, ni los archivos. Solo mira y
responde OK o FALTA por item.

    python verificar_instalacion.py

Lo corre quien instala, antes de usar el asistente y despues de actualizar.
"""
import importlib
import os
import socket
import sys

RAIZ = os.path.dirname(os.path.abspath(__file__))
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)

MIN_PYTHON = (3, 10)
PUERTOS = (8000, 8100)
DEPENDENCIAS = ("fastapi", "uvicorn", "playwright", "pypdf", "reportlab", "filelock",
                "argon2", "multipart", "httpx")
VARIABLES = ("TOKEN_ASISTENTE", "TOKEN_PORTAL", "PORTAL_DB", "PORTAL_UPLOADS",
             "PORTAL_SECRETO", "PORTAL_PUERTO", "PERSONAS")
CLAVES_SECRETAS = ("TOKEN_ASISTENTE", "TOKEN_PORTAL", "PORTAL_SECRETO", "SMTP_PASS",
                   "PORTAL_CLAVE", "SISFE_CLAVE")


class Chequeo:
    def __init__(self):
        self.items = []

    def ok(self, nombre, detalle=""):
        self.items.append(("OK", nombre, detalle))

    def falta(self, nombre, detalle=""):
        self.items.append(("FALTA", nombre, detalle))

    def imprimir(self):
        print()
        for estado, nombre, detalle in self.items:
            marca = "[OK]   " if estado == "OK" else "[FALTA]"
            print(f"{marca} {nombre}" + (f" — {detalle}" if detalle else ""))
        print()
        faltan = sum(1 for e, _, _ in self.items if e == "FALTA")
        if faltan:
            print(f"{faltan} item(s) por resolver. Revisar docs/INSTALACION-PC.md.")
        else:
            print("Instalacion lista.")
        return 0 if faltan == 0 else 1


def _puerto_libre(puerto):
    s = socket.socket()
    try:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", puerto)) != 0
    finally:
        s.close()


def main():
    c = Chequeo()

    # --- Python ---
    if sys.version_info >= MIN_PYTHON:
        c.ok("Python", f"{sys.version_info.major}.{sys.version_info.minor}")
    else:
        c.falta("Python", f"se necesita >= {MIN_PYTHON[0]}.{MIN_PYTHON[1]}")

    # --- Dependencias ---
    faltan = []
    for mod in DEPENDENCIAS:
        try:
            importlib.import_module(mod)
        except Exception:
            faltan.append(mod)
    if faltan:
        c.falta("Dependencias", "pip install -r requirements.txt — faltan: " + ", ".join(faltan))
    else:
        c.ok("Dependencias", "todas instaladas")

    # --- Chrome (playwright) ---
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
        c.ok("Playwright", "modulo presente")
        chrome = os.environ.get("PROGRAMFILES", "")
        exe = os.path.join(chrome, "Google", "Chrome", "Application", "chrome.exe")
        if os.path.isfile(exe):
            c.ok("Chrome", "instalado")
        else:
            c.falta("Chrome", "no se encontro chrome.exe (playwright install chromium)")
    except Exception as e:
        c.falta("Playwright", str(e)[:60])

    # --- Config (SOLO NOMBRES, nunca valores) ---
    try:
        import config
        c.ok("config.py", "importa")
        presentes = [v for v in VARIABLES if hasattr(config, v)]
        ausentes = [v for v in VARIABLES if not hasattr(config, v)]
        if ausentes:
            c.falta("Variables del config", "faltan: " + ", ".join(ausentes))
        else:
            c.ok("Variables del config", ", ".join(presentes))
        # tokens no vacios (sin decir cuantas letras ni mostrar nada)
        token = getattr(config, "TOKEN_ASISTENTE", "")
        if isinstance(token, str) and token.strip():
            c.ok("TOKEN_ASISTENTE", "cargado (no se imprime)")
        else:
            c.falta("TOKEN_ASISTENTE", "vacio: generar en el paso 5 de la guia")
        if hasattr(config, "TOKEN_PORTAL"):
            tp = getattr(config, "TOKEN_PORTAL", "")
            c.ok("TOKEN_PORTAL", "cargado" if str(tp).strip() else "vacio (solo si corre el portal)")
    except Exception as e:
        c.falta("config.py", f"no importa: {type(e).__name__}")

    # --- Perfil de Chrome propio ---
    perfiles = [d for d in os.listdir(RAIZ)
                if d.startswith("chrome_profile_") and os.path.isdir(os.path.join(RAIZ, d))]
    if perfiles:
        c.ok("Perfil de Chrome", ", ".join(perfiles))
    else:
        c.falta("Perfil de Chrome", "no hay chrome_profile_* en la carpeta")

    # --- Puertos libres ---
    for p in PUERTOS:
        if _puerto_libre(p):
            c.ok(f"Puerto {p}", "libre")
        else:
            c.falta(f"Puerto {p}", "ocupado: cerrar el asistente/portal antes de probar")

    return c.imprimir()


if __name__ == "__main__":
    sys.exit(main())
