# SIGOC — Sistema de Gestión de Ofertas Comerciales

Aplicación Flask para consultar campañas en PVUDB, preparar promociones y administrar ofertas en DWO. Conserva la experiencia visual del prototipo elegido y separa frontend, autenticación, reglas comerciales y repositorios Oracle.

## Estado real

Clasificación actual: **backend implementado con lectura real y escritura DWO versionada, protegida por compuerta y pendiente de activación corporativa**.

- El flujo visual completo funciona en `SIGOC_DEMO_MODE=true` y se identifica permanentemente como simulación.
- Oracle Thick, pools PVUDB/DWO, LDAP/NTLM, seguridad de sesiones, roles, auditoría y diagnósticos están implementados.
- La escritura Oracle permanece cerrada por configuración y no se activa automáticamente. El repositorio ya implementa versionado transaccional: desactiva la versión `A`, inserta una nueva `A`, confirma el lote completo o revierte todo.
- La consulta se recuperó de `00_CAMPAÑAS_HFC 1.sql`, coincidente con la estructura descrita; falta que el dueño técnico confirme que es la versión autorizada equivalente a `Texto pegado(5).txt`.
- Faltan acceso de red, secretos, Oracle Instant Client 19 x64 y metadatos reales de la tabla DWO.
- La inspección real confirmó las 23 columnas, códigos `M/P`, estados `A/D`, fórmulas y unicidad de la versión activa por LLAVE. Las operaciones de vigencia y edición manual de estado continúan pendientes; el registro versionado de ofertas ya está implementado pero deshabilitado por defecto.

## Arquitectura

```text
Navegador (HTML/CSS/JS, CSRF)
         |
         v
Flask: sesión + RBAC + endpoints
   |           |            |
   v           v            v
LDAP/NTLM   Servicio     Auditoría SQLite/log
             ofertas
          /           \
       PVUDB          DWO
    solo lectura   lectura/escritura con compuerta
```

- Python: 3.9+; recomendado 3.12 x64 en Windows.
- Framework: Flask 3.
- Servidor Windows: Waitress.
- Sesiones: cookie firmada, `HttpOnly`, `SameSite=Lax`, `Secure` configurable, expiración de 30 minutos.
- Usuarios y auditoría local: SQLite. No se almacenan contraseñas de dominio.
- Roles: `consulta`, `editor`, `administrador`.

## Instalación local

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp .env.example .env
flask --app wsgi create-local-user --username editor --display-name "Editor local" --role editor
flask --app wsgi run
```

Abra `http://127.0.0.1:5000`. La contraseña del usuario local se solicita de forma interactiva.

## Instalación en Windows

En PowerShell, desde la raíz del proyecto:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\install-windows.ps1
Copy-Item .env.example .env
.\.venv\Scripts\Activate.ps1
python -m flask --app wsgi create-local-user --username soporte --display-name "Soporte SIGOC" --role consulta
python -m flask --app wsgi diagnose
python -m pytest -q
.\scripts\start-windows.ps1 -Bind "0.0.0.0:8009" -Threads 8
```

El inicio interactivo sirve para diagnóstico. La publicación permanente utiliza la tarea programada exclusiva `SIGOC-Portal-8009`, descrita a continuación.

## Publicación permanente en Windows — puerto 8009

SIGOC es Flask, no Django. Por ello no usa `manage.py`, migraciones Django, `collectstatic`, WhiteNoise ni `ALLOWED_HOSTS`. Los controles equivalentes son la carga de `wsgi:app`, `pip check`, las pruebas automatizadas, la verificación de ambos pools Oracle y el arranque con Waitress.

El mecanismo de producción incluye:

- Waitress en `0.0.0.0:8009`, con 8 hilos por defecto.
- Tarea programada `SIGOC-Portal-8009`, ejecutada al iniciar Windows aunque no haya una sesión abierta.
- Supervisor con reinicio controlado tras 10 segundos si Waitress termina inesperadamente.
- Bloqueo de instancia doble mediante archivo exclusivo y configuración `IgnoreNew` de la tarea.
- Detención persistente: después de `portal.cmd stop` no vuelve a levantarse hasta ejecutar `portal.cmd start`.
- Logs y PID exclusivos en `C:\ProgramData\SIGOC-Portal-8009`.
- Retención de logs de 30 días y máximo de 120 archivos.
- Regla opcional de Firewall de Windows, limitada al puerto TCP 8009 y perfil `Domain`.

### Preparación

Antes de publicar, confirme en `.env`:

```dotenv
APP_ENV=production
APP_BASE_URL=http://172.19.194.219:8009
SESSION_COOKIE_SECURE=false
SIGOC_DEMO_MODE=false
```

El publicador actualiza automáticamente las tres primeras variables de acuerdo con `-PublicUrl`; no modifica usuarios, contraseñas, hosts Oracle, reglas comerciales ni configuración LDAP. Para HTTP interno se exige `-AllowInternalHttp`. Cuando exista HTTPS real terminado por un proxy corporativo, publique con una URL `https://` y el script activará la cookie segura.

Los secretos continúan en archivos separados mediante `APP_SECRET_KEY_FILE`, `PVUDB_PASSWORD_FILE` y `DWO_PASSWORD_FILE`. La cuenta del servicio recibe lectura sobre `secrets`, lectura/ejecución sobre el proyecto y modificación únicamente sobre `instance` y `C:\ProgramData\SIGOC-Portal-8009`.

### Primera publicación

Abra PowerShell **como administrador**, sitúese en la raíz de SIGOC y ejecute, reemplazando la cuenta por la autorizada:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File ".\scripts\publicar_portal_windows.ps1" `
  -ServiceAccount "DOMINIO\usuario_servicio" `
  -PublicUrl "http://172.19.194.219:8009" `
  -Port 8009 `
  -AllowInternalHttp
```

La contraseña de una cuenta de dominio normal se solicita interactivamente como `SecureString` y solo se entrega en memoria a Task Scheduler. No se escribe en `.env`, comandos, código ni logs. Las cuentas administradas cuyo nombre termina en `$` se registran con `LogonType ServiceAccount` sin pedir contraseña. Si la contraseña de la misma cuenta cambia posteriormente, vuelva a publicar agregando `-RefreshServiceCredential`.

Si Infraestructura autoriza crear la regla local del firewall, agregue explícitamente:

```powershell
-ConfigureFirewall
```

No use esa opción si el firewall se administra centralmente. El script no modifica reglas de otros portales.

El publicador es idempotente: valida dependencias, WSGI, pruebas, conectividad PVUDB/DWO, puerto, permisos y proceso antes de registrar o actualizar la tarea. Si una validación falla, no crea una tarea nueva incompleta.

URL final:

```text
http://172.19.194.219:8009
```

### Administración

Desde la raíz del proyecto:

```powershell
.\scripts\portal.cmd start
.\scripts\portal.cmd stop
.\scripts\portal.cmd restart
.\scripts\portal.cmd status
.\scripts\portal.cmd logs
```

`status` muestra el nombre y estado de la tarea, último inicio, resultado, puerto 8009, PID y ruta de logs. `logs` muestra las últimas 200 líneas del supervisor y de la ejecución reciente de Waitress.

### Actualización segura del código

1. Respalde `instance\sigoc.db`, `.env` y los archivos de secretos sin copiarlos al repositorio.
2. Ejecute `.\scripts\portal.cmd stop`.
3. Actualice únicamente el código del portal; conserve `.env`, `secrets` e `instance`.
4. Vuelva a ejecutar `publicar_portal_windows.ps1` con los mismos parámetros. Si la cuenta de la tarea no cambia, conserva sus credenciales registradas.
5. Compruebe `.\scripts\portal.cmd status` y `.\scripts\portal.cmd logs`.

### Solución de problemas

- **Tarea en `Ready` y puerto cerrado:** ejecute `portal.cmd start`, luego `portal.cmd status` y `portal.cmd logs`. Un `stop` manual deja una marca persistente hasta el siguiente `start`.
- **Waitress termina:** el supervisor registra el código de salida y reintenta después de 10 segundos. Revise el `.err.log` más reciente.
- **Puerto ocupado:** el publicador se detiene sin matar el proceso ajeno e informa el PID. Revíselo con `Get-NetTCPConnection -LocalPort 8009`.
- **Error de permisos:** vuelva a ejecutar el publicador como administrador con la misma `-ServiceAccount`; los permisos exclusivos se corrigen de forma idempotente.
- **Error de inicio de sesión de la tarea:** vuelva a ejecutar el publicador con `-RefreshServiceCredential`; solicitará la contraseña nueva de forma segura. Nunca coloque la contraseña en un `.ps1` o `.cmd`.
- **Acceso local funciona pero otro equipo no:** confirme primero `portal.cmd status`; luego valide la política corporativa de red/firewall. Use `-ConfigureFirewall` únicamente con autorización.
- **HTTPS:** SIGOC no simula TLS. Mantenga HTTP solo en la red interna o termine HTTPS en IIS/proxy corporativo y cambie `PublicUrl` a `https://`.

## Configuración Oracle Thick

1. Instale Oracle Instant Client 19 x64 en una ruta aprobada.
2. Use Python x64 (`python -c "import struct; print(struct.calcsize('P')*8)"`).
3. Configure `ORACLE_CLIENT_LIB_DIR` en `.env`.
4. Instale los secretos como archivos protegidos y configure únicamente sus rutas en `.env`:

```dotenv
APP_SECRET_KEY_FILE=C:\SIGOC\secrets\app_secret_key.txt
PVUDB_PASSWORD_FILE=C:\SIGOC\secrets\pvudb_password.txt
DWO_PASSWORD_FILE=C:\SIGOC\secrets\dwo_password.txt
```

   Cada archivo contiene una sola línea. SIGOC da prioridad al archivo y nunca muestra su contenido. Consulte `secrets/README.md`.
5. Confirme la procedencia del SQL incluido en `sql/pvudb_campaign.sql` siguiendo [sql/README.md](sql/README.md).
6. Ejecute:

```powershell
python -c "import oracledb; print(oracledb.__version__)"
python -c "import oracledb, os; oracledb.init_oracle_client(lib_dir=os.environ['ORACLE_CLIENT_LIB_DIR']); print(oracledb.clientversion())"
python -m flask --app wsgi diagnose
```

PVUDB usa `scan-pvu.tim.com.pe:1521/PVUDB`, usuario `C27826`, exclusivamente para `SELECT`. DWO usa `scan-dwo.tim.com.pe:1521/DWO`, usuario `USRFACDOC`, esquema `USRFACT`.

## Inspección y habilitación DWO

`flask --app wsgi diagnose` ejecuta `SELECT 1 FROM DUAL` e inspecciona `ALL_TAB_COLUMNS` sin escribir. Antes de habilitar cualquier cambio:

1. Validar columnas, restricciones, índices y triggers de `USRFACT.TBL_MAESTRA_CONFIGURACION_OFERTA_PROMOCIONAL`.
2. Completar y aprobar la matriz de [docs/MAPEO_DWO.md](docs/MAPEO_DWO.md).
3. Aprobar el patrón confirmado: una versión activa por `PLAN-CAMPANA-SNCODE` y anteriores en estado `D`.
4. Aprobar las fórmulas y códigos documentados en `docs/MAPEO_DWO.md`.
5. Ejecutar pruebas de integración en un ambiente no productivo con una campaña autorizada.
6. Solo entonces establecer las cuatro variables:

```dotenv
DWO_WRITE_ENABLED=true
DWO_MAPPING_VERIFIED=true
DWO_BUSINESS_RULES_VERIFIED=true
DWO_KEY_VERIFIED=true
```

Si una sola permanece en `false`, el backend bloquea la escritura. No se utilizan pruebas de escritura para verificar conectividad.

## Active Directory

- `C27826`, `E12345` y correos con esos códigos usan exclusivamente NTLM (`CLARO\\CODIGO`).
- Un correo nominal `@claro.com.pe` solo se acepta si existe una correspondencia única con un usuario LDAP previamente sincronizado.
- Nunca existe fallback local para identidades corporativas.
- Después del bind se busca `(sAMAccountName=CODIGO)` con escape LDAP, se valida cuenta habilitada y se sincronizan nombre/correo sin tocar rol ni datos organizacionales.
- `LDAP_MODO` admite `plano`, `starttls` y `ldaps`. Producción debería migrar a StartTLS/LDAPS con certificado válido.

Validación:

```powershell
python -c "import ldap3; print(ldap3.__version__)"
python -c "from Crypto.Hash import MD4; print(MD4.new(b'test').hexdigest())"
```

## API

- `POST /login`, `POST /logout`
- `GET /api/status`
- `GET /api/campanas/<codigo>`
- `POST /api/ofertas/previsualizar`
- `POST /api/ofertas/guardar`
- `GET /api/ofertas?q=&state=&page=`
- `GET /api/dwo/campanas`
- `GET /api/dwo/campanas/<codigo>/ofertas`
- `POST /api/ofertas/adjuntos`
- `GET /api/adjuntos?campaigns=<codigo,...>`
- `GET /api/adjuntos/<id>`
- `PATCH /api/ofertas/<llave>/vigencia`
- `PATCH /api/ofertas/<llave>/estado`

Los importes originales nunca se aceptan del navegador: el backend vuelve a consultar la campaña y recalcula la previsualización. Guardar exige una previsualización con la misma huella, lo que reduce dobles clics y solicitudes obsoletas.

## Pruebas

```bash
python -m pytest -q
python -m pytest --cov=app --cov-report=term-missing
```

Las pruebas usan proveedores locales; nunca contactan AD ni Oracle. Cubren autenticación local, rechazo de identidades corporativas al backend local, CSRF, permisos, búsqueda, validaciones monetarias con `Decimal`, selección duplicada, vista previa/guardado y requisito de previsualización.

## Seguridad y operación

- `.env`, archivos secretos, certificados privados y bases locales están ignorados por Git.
- Las contraseñas Oracle y la clave de sesión se leen preferentemente desde archivos protegidos mediante variables `*_FILE`; `.env` solo contiene sus rutas.
- Los logs nunca incluyen contraseñas.
- El SQL PVUDB se valida como solo lectura y requiere parámetros enlazados.
- Las consultas DWO usan binds y paginación.
- Los documentos Word `.docx` se validan, se registran en SQLite y se guardan juntos en `ATTACHMENT_STORAGE_PATH` (por defecto `instance/attachments`). El nombre físico es único para evitar sobrescrituras; el nombre original se conserva al descargar.
- Producción debe configurar `APP_SECRET_KEY_FILE` con una clave aleatoria, `SESSION_COOKIE_SECURE=true`, HTTPS y un almacenamiento central de rate limiting si hay varios procesos.
- Para rollback de aplicación, detenga el servicio, restaure la versión de código aprobada y reinicie. No se requieren migraciones DWO. La base SQLite local debe respaldarse antes de una actualización; el código solo crea tablas locales idempotentes.

## Archivos clave

- `app/web.py`: rutas y control de permisos.
- `app/services/auth.py`: LDAP/NTLM y autenticación local restringida.
- `app/services/offers.py`: validación y cálculo con `Decimal`.
- `app/repositories/pvudb.py`: consulta parametrizada, validación de SQL y procesamiento.
- `app/repositories/dwo.py`: consulta/paginación, metadatos y compuerta de escritura.
- `app/templates/app.html`, `app/static/`: interfaz SIGOC responsive.
- `tests/`: pruebas automatizadas sin conexiones reales.

