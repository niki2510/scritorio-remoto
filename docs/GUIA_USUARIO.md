# Guía de usuario

## Qué hace la aplicación

Escritorio Remoto Bravo permite ver y controlar, desde un navegador, el escritorio del equipo donde se ejecuta el servidor. También transfiere archivos, muestra dispositivos conectados y ofrece clientes nativos para Windows y Linux.

## Puesta en marcha

1. En el equipo remoto, ejecuta `run.sh` (Linux) o `run.bat` (Windows).
2. Guarda las credenciales que aparecen en el primer arranque.
3. En otro equipo, abre `http://IP-DEL-SERVIDOR:5000`.
4. Inicia sesión y abre **Escritorio Web**.
5. Haz clic sobre la imagen antes de utilizar teclado y ratón.

El equipo remoto debe permanecer encendido y con sesión gráfica activa. En Linux usa X11/Xorg.

## Pestañas

- **Escritorio Web:** vídeo en tiempo real, ratón, teclado, envío de texto y pantalla completa.
- **Aplicaciones:** descarga los clientes nativos ya empaquetados cuando estén disponibles.
- **FTP:** mueve archivos entre el dispositivo cliente y el servidor. El navegador exige seleccionar manualmente las carpetas locales.
- **Dispositivos Conectados:** consulta navegadores/agentes, muestra información de red autorizada y permite chat privado.
- **Configuración:** cambia transmisión, credenciales, FTP, acceso directo, Cloudflare Tunnel y archivos del servidor.
- **Ayuda:** guía integrada, seguridad y soluciones a problemas frecuentes.

## Acceso desde Internet

Se recomienda una VPN o un túnel HTTPS. El ejemplo de Nginx está en `deploy/nginx-escritorio-remoto.conf`. La redirección de puertos del router solo debe usarse con HTTPS y contraseña robusta.

## Seguridad

- Cambia la contraseña inicial.
- Usa HTTPS/VPN para conexiones externas.
- No publiques `instance/`, `.env`, tokens de agente ni credenciales FTP.
- Limita `RDWEB_FILE_ROOT` a la carpeta estrictamente necesaria.
- Cierra sesión al terminar en dispositivos compartidos.

## Solución rápida de problemas

- **Pantalla negra:** confirma que existe una sesión gráfica activa y que Linux usa Xorg.
- **Sin control de entrada:** pulsa sobre el lienzo. UAC y el escritorio seguro de Windows no admiten control normal.
- **No conecta:** comprueba puerto 5000, firewall y soporte WebSocket en el proxy/túnel.
- **Va lento:** reduce FPS, calidad JPEG y ancho máximo.
- **Archivos bloqueados:** revisa permisos, espacio y carpeta raíz configurada.

## Verificación por correo y listas de IP

1. En **Configuración > Correo para códigos de verificación** elige Gmail,
   Hotmail/Outlook u otro SMTP, escribe la cuenta y su contraseña y pulsa
   **Guardar y enviar correo de prueba**. Solo se guarda si el correo sale.
   Gmail exige una *contraseña de aplicación*; Microsoft puede rechazar el
   acceso con contraseña en cuentas Hotmail/Outlook.
2. Con la verificación activada, desde una IP pública no autorizada lo
   primero que aparece es la petición de un código de 6 dígitos enviado al
   correo (caduca en 10 min). Si se acierta, la IP pasa a la **lista blanca**
   y se muestra el formulario de usuario y contraseña; con 5 códigos
   incorrectos pasa a la **lista negra**. Se envían como máximo 6 códigos por
   hora y por IP (30 en total).
3. En **Control de acceso por IP pública** se añaden y quitan IP a mano. La IP
   pública del servidor se detecta y autoriza sola (consultando
   `api.ipify.org` o similares). Las listas solo admiten IP públicas: los
   equipos locales entran según la IP pública de su red. En IPv6 se aplica al
   prefijo `/64`.
4. Los agentes de dispositivo se autentican con su token: no necesitan código,
   pero la lista negra también los bloquea. El servidor FTP (puerto 2121) no
   está cubierto por estas listas.

Si te quedas fuera, desde la consola del servidor (y reiniciando después):

```bash
python app.py --allow-ip TU_IP_PUBLICA
python app.py --disable-verification
```

## Uso desde móvil o tableta

| Gesto | Acción |
|---|---|
| Un toque / dos toques | Clic / doble clic |
| Mantener y soltar, o tocar con dos dedos | Clic derecho |
| Mantener y mover | Arrastrar o seleccionar |
| Pellizcar (o botones ＋ － ⤢) | Ampliar, reducir, ajustar o llenar la pantalla |
| Deslizar con dos dedos | Rueda del ratón |
| Deslizar con un dedo | Mover la vista ampliada; sin zoom, desplazar el contenido |

En la barra inferior: **Menú** (pestañas), **Directo/Panel** (el dedo toca el
punto exacto o mueve el cursor como en un portátil), **Teclado** (con Esc, Ctrl,
Alt, flechas, atajos y F1-F12), **Clic der.**, **Texto** (pegar un texto
completo), **Gestos** (ayuda) y **Pantalla** completa. En la pestaña FTP las
carpetas se abren con un toque y los botones ⬇️ ⬆️ sustituyen a arrastrar.
