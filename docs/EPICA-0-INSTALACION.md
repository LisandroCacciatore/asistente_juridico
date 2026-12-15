# Épica 0 — portal en la instalación real

Fecha: 15/12/2026. Sobre `C:\Users\Torso\asistente_juridico` (main).

## Qué se hizo

- Backup del `config.py` real antes de tocar nada (md5 `b7534a97208b67e09b869de535b3ff61`).
- **11 variables `PORTAL_*`** agregadas al `config.py` real con rutas portables
  (`os.path.dirname(__file__)`), no absolutas.
- `portal.db` creado con `portal.inicializar()`.
- Cuenta `santiago` (persona + credencial) con `debe_cambiar=1`; la clave temporal
  se guardó en `C:\Users\Torso\work\claves-portal-temporales.txt` (fuera del repo).
- Portal arrancado con `python -u -m portal.servidor_portal` en 127.0.0.1:8100.

## Dos hallazgos del arranque real

1. `PORTAL_HASH='sha256'` **no es válido**: el portal acepta `argon2` o `bcrypt`.
   Se puso `argon2` (es el que está instalado).
2. Las 5 cédulas del estado real tenían `identidad_cadena` **vacía**: el portal le
   mostraba 0 a Santiago. Se fijó la identidad con `estado.fijar_cadena(id, 'Santiago')`
   (backup: `estado.json.bak-antes-identidad`). Ahora ve las 5.

## Verificación

- `GET /` -> 200 · `/api/salud` -> ok
- login con la clave temporal -> 303 · `/panel` -> 303 (redirige a cambiar clave)
- `hub.cedulas()` -> 5 · `filtrar_cedulas` para santiago -> 5

## Pendiente

- Entregar la clave temporal en persona; el primer ingreso obliga a cambiarla.
- En la PC de Jr y del Socio se repite lo mismo con su persona (no se crean acá).
