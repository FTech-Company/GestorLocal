# Política de Privacidad — GestorLocal

**Última actualización:** 28 de diciembre de 2026  
**Desarrollador:** FTech-Company  
**Repositorio oficial:** https://github.com/FTech-Company/GestorLocal

---

## 1. Resumen general

**GestorLocal** es una aplicación de escritorio de gestión comercial diseñada con enfoque **100 % local (local-first)**. El desarrollador **no recopila, almacena, vende ni comparte** datos personales, información comercial, métricas de uso ni telemetría de ningún tipo.

## 2. Datos que maneja la aplicación

Toda la información que cargás en GestorLocal permanece exclusivamente en tu computadora, dentro de una base de datos SQLite local (`gestor.db`) y carpetas locales de la aplicación:

* Catálogo de productos, precios, costos, stock, combos y promociones.
* Registro de ventas, arqueos de caja (Z), devoluciones, compras y movimientos de inventario.
* Datos de clientes, cuenta corriente y proveedores que el usuario decida registrar.
* Configuración del comercio (nombre, dirección, teléfono, CUIT, logotipo) y comprobantes PDF generados.
* Usuarios locales y PINs de acceso, los cuales se almacenan únicamente de forma cifrada mediante hash criptográfico (`PBKDF2-HMAC-SHA256` con *salt* aleatorio), nunca en texto plano.
* Registros técnicos locales de errores (`errores.log`) generados únicamente en el dispositivo para diagnóstico.

En la versión distribuida a través de **Microsoft Store**, los datos se guardan en la carpeta local del usuario (`%LOCALAPPDATA%\GestorLocal`) y en las carpetas adicionales que el usuario elija expresamente para copias de seguridad externas o exportaciones.

## 3. Conexiones de red opcionales

GestorLocal funciona sin conexión a internet. La aplicación solo realiza conexiones salientes cuando el usuario las activa o solicita de manera explícita:

* **Facturación electrónica ARCA (ex AFIP) — opcional:** Si el usuario configura voluntariamente sus propios certificados digitales (`.crt` y `.key`) y solicita emitir comprobantes electrónicos, la aplicación se comunica directamente con los servicios oficiales de ARCA/AFIP (WSAA y WSFEv1) para obtener el ticket de acceso y el CAE. No intervienen servidores del desarrollador ni terceros intermediarios.
* **Compartir resúmenes por WhatsApp — opcional:** Cuando el usuario hace clic en enviar un ticket, saldo o pedido por WhatsApp, la aplicación abre el enlace oficial `https://wa.me/` en el navegador predeterminado con el texto armado localmente. El envío final depende exclusivamente de la confirmación del usuario.
* **Actualizaciones:** En la versión de **Microsoft Store**, las actualizaciones son gestionadas íntegramente por la plataforma de Microsoft Store y la aplicación no consulta servidores externos de actualización.

## 4. Control, copias de seguridad y eliminación de datos

El usuario mantiene el control total sobre su información en todo momento:

* Podés crear, exportar o restaurar copias de seguridad locales y externas desde la propia aplicación.
* Podés eliminar todos los datos en cualquier momento desinstalando la aplicación y borrando la carpeta de datos locales (`%LOCALAPPDATA%\GestorLocal`) junto con cualquier copia de seguridad externa que hayas guardado.

## 5. Privacidad de menores

GestorLocal es una herramienta administrativa de punto de venta e inventario destinada a comercios y no recopila información personal de menores ni de ningún usuario en servidores remotos.

## 6. Cambios en esta política

Si futuras versiones de GestorLocal incorporan funciones que modifiquen el tratamiento de datos, esta política será actualizada en el repositorio oficial indicando la nueva fecha de vigencia.

## 7. Contacto

Ante cualquier consulta relacionada con la privacidad o el funcionamiento de la aplicación, podés comunicarte a través del repositorio oficial:  
https://github.com/FTech-Company/GestorLocal/issues