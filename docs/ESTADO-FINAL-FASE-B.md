# Estado final — Fase B local (15/12/2026)

## Que quedo hecho

- **Portal local por PC**: asistente + portal en la misma carpeta, compartiendo
  `estado.json` y `portal_uploads`. Sin portal central, sin VPS.
- **Credenciales**: `TOKEN_ASISTENTE` (dashboard) y `TOKEN_PORTAL` (solo las
  acciones de la lista cerrada, por `/api/faseb/pedido`).
- **Circuito**: asistente genera -> FirmAr firma -> portal sube el firmado ->
  asistente **precarga** en SISFE (estado `precargada`, "Pendiente de envio") y
  **se detiene**. El envio lo hace una persona.
- **Borrado del PDF**: en `marcar_notificada`, previa verificacion en SISFE (solo
  lectura) de que la fila figure **Enviada** (destinatario + titulo + fecha).
  Si no se puede verificar, el PDF se conserva.
- **Aviso por mail** si un trabajo se traba (`avisos.py` + `mail_smtp.py`, con
  contrasena de aplicacion; cuerpo sin datos de clientes).
- **Instalacion**: `verificar_instalacion.py`, `Parar_Asistente.bat`,
  `docs/INSTALACION-PC.md` (secciones 10 y 11).
- **Prueba real**: `docs/PRUEBA-REAL-SANTIAGO.md`.
- **Reporte**: `/api/reporte.csv` (uso interno) y `/api/resumen` (agregado, sin
  datos de clientes).

## Que queda para despues

- **Portal en la PC de Santiago**: instalado y probado solo en la maquina de
  Lisandro. La instalacion en la PC del estudio es tarea futura
  (`docs/INSTALACION-PC.md`).
- **Usuarios**: solo Santiago. Jr (posiblemente no contratado) y Socio quedan
  para cuando el estudio lo decida; el codigo ya es por persona.
- **VPS / hosting**: n8n no corre en cPanel compartido. Opciones: VPS chico o
  Google Apps Script (solo el formulario).
- **Firmar desde el portal** y **presentar desde el portal**: no construidos
  (epicas 3 y 4 originales); hoy el portal sube el PDF firmado y el asistente
  precarga.

## Backups con credenciales

Con la prueba real aprobada arranca el plazo de **7 dias** para borrar los
backups de `config.py` que contienen credenciales (por ejemplo
`config-REAL.bak-*` en `C:\Users\Torso\work\`). Despues de ese plazo, borrarlos.
