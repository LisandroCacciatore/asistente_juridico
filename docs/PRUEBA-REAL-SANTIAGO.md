# Prueba real con Santiago — checklist y guia

La hace Lisandro, con Santiago adelante. **No se envia nada a SISFE**: la prueba
termina en "Pendiente de envio".

## 1. Antes de empezar (checklist)

- [ ] Python 3.10+ instalado (`python --version`)
- [ ] `python verificar_instalacion.py` -> todo OK
- [ ] Chrome instalado y con el perfil propio de Santiago abierto
- [ ] FirmAr conectado con el **token fisico** de Santiago
- [ ] Sesion de SISFE abierta en ese perfil
- [ ] **La fila TEST borrada** del expediente real (si quedo de una carga de prueba)
- [ ] `estado.json` copiado (backup) antes de tocar nada

## 2. Cédula de ejemplo

1. Abrir el asistente (`Iniciar_Asistente.bat`).
2. **Generar** una cedula de ejemplo (GONZALEZ c/ ART EJEMPLO).
3. **Firmar** con el token de Santiago: el asistente abre FirmAr y **pausa**;
   el abogado pone el token y continua.
4. **Precargar**: dejar la cedula en **"Pendiente de envio"** en la pantalla
   *Presentacion electronica de cedulas entre partes*.
5. **NO apretar NOTIFICAR / Enviar.**

## 3. Que se verifica a mano

- [ ] En SISFE hay **una sola** fila (no se duplico).
- [ ] El panel muestra la cedula en **"Precargadas: falta enviar en SISFE"**,
      separada de "Presentadas".
- [ ] El estado de la cedula es `precargada`.
- [ ] El log tiene `cargada_en_sisfe`.

## 4. Prueba del borrado

**Caso A — se envia:** Santiago aprieta ENVIAR en SISFE (a mano). Despues, en
el asistente, "Ya la notifique". El asistente:

- verifica en SISFE (solo lectura) que la fila figure **Enviada**;
- si figura: borra el PDF y la cedula pasa a `presentada`.

**Caso B — no se envia:** con otra cedula precargada, apretar "Ya la notifique"
**sin** haber enviado en SISFE. El asistente:

- NO puede confirmar "Enviada";
- **conserva el PDF** y avisa.

## 5. Al terminar

- Anotar el resultado de cada paso.
- Si todo fue bien, arranca el plazo de **7 dias** para borrar los backups con
  credenciales.
