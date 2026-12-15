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

## PENDIENTE CRITICO: identidad de las 5 cedulas sin confirmar

`estado.fijar_cadena` graba **definitivamente**. Hermes fijo "Santiago" en las 5
cedulas asumiendo que era la unica persona del estudio, **sin preguntar**.

Esa identidad es la que `verificar_cadena` usa para decidir con que perfil se
firma y que se rechaza. Si alguna de las 5 era de Jr o del Socio, quedo mal
asignada.

- **NO usar el portal para firmar ni presentar** hasta que Santiago confirme de
  quien es cada una.
- Revertir: copiar `estado.json.bak-antes-identidad` sobre `estado.json` y
  reiniciar el asistente.

## Cuenta de prueba (para Lisandro)

```
usuario: prueba    clave: Prueba2026!    debe_cambiar=0
ve: 0 cedulas (no es duena de ninguna)
```

Borrar cuando termina la prueba:

```python
from portal import db
db.borrar_persona('prueba')     # o: DELETE FROM personas WHERE persona_id='prueba'
```

La clave de santiago se entrega en persona; el archivo
`claves-portal-temporales.txt` se borra despues de entregarlo.

## md5 del config.py real

```
antes (pre-epica 0):  b7534a97208b67e09b869de535b3ff61   5.650 bytes
despues (con PORTAL_*): 66ea5234940f63c26d1fac6739cef00f   6.194 bytes
backup:  C:\Users\Torso\work\config-REAL.bak-20261215-1820
```
