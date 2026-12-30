# Control de stock de carpas

Aplicación local en Flask para importar el inventario desde Excel, extraer las fotos embebidas, registrar revisiones, consultar faltantes y anotar detalles sobre fotos con marcadores.

## Ejecutar desde VS Code

1. Abre esta carpeta en VS Code.
2. En la terminal integrada, crea y activa un entorno virtual (opcional pero recomendado):

   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   ```

3. Instala las dependencias e inicia la aplicación:

   ```powershell
   pip install -r requirements.txt
   python app.py
   ```

4. Abre <http://127.0.0.1:5000> y usa **Importar Excel** para cargar `Carpas Iglú .xlsx`.

El inventario y los cambios se guardan en `data/carpas_db.json`; las imágenes quedan en `static/uploads/carpas/`. Usa **Exportar** para descargar un Excel con una hoja por carpa, datos generales, fotos embebidas en la zona superior y encabezados de revisión. No incluye las filas del historial ni los marcadores.

## Publicar gratis con una URL estable

La configuración usa Render Free para la aplicación y Supabase Free para conservar el inventario y las fotos fuera del sistema de archivos temporal de Render. La URL `onrender.com` permanece asociada al servicio, pero Render lo duerme tras 15 minutos sin tráfico y puede tardar alrededor de un minuto en despertar. Supabase Free puede pausar el proyecto después de una semana de inactividad y tiene límites de uso. No es un servicio con garantía de disponibilidad; no agregues una tarjeta ni cambies a un plan pago si quieres mantener el costo en cero.

1. Sube este proyecto a GitHub sin incluir `data/carpas_db.json` ni `static/uploads/carpas/`; esos datos locales están excluidos por `.gitignore`.
2. Crea un proyecto gratuito en Supabase. En **SQL Editor**, ejecuta el contenido de [`supabase/schema.sql`](supabase/schema.sql).
3. En **Storage**, crea un bucket privado llamado `carpa-photos`. No se necesitan políticas públicas: Flask usa la clave de servidor y sirve las fotos solo a usuarios autenticados.
4. En la configuración/API del proyecto Supabase, copia la URL, la clave secreta de servidor (`service_role`/secret) y la clave pública (`anon`/publishable). No publiques la clave secreta ni la pongas en el código o en GitHub.
5. En **Authentication → Settings**, habilita el registro de usuarios. Puedes dejar activa la confirmación por correo; en ese caso, cada persona confirma su dirección antes de iniciar sesión. La aplicación ofrece registro público con correo y contraseña.
6. En Render, crea un **Blueprint** desde este repositorio. El [`render.yaml`](render.yaml) especifica el plan **Free**, no crea disco y solicita `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` y `SUPABASE_AUTH_KEY`. Completa estos valores en Render; guarda la clave pública en `SUPABASE_AUTH_KEY` y la clave secreta solo en `SUPABASE_SERVICE_ROLE_KEY`. `SECRET_KEY` se genera automáticamente. No selecciones ningún plan pago ni disco.
7. Espera el despliegue y abre la URL `onrender.com` asignada. Cada persona puede crear su cuenta desde la pantalla de acceso.

La versión publicada empieza vacía: no se transfieren la base ni las fotos de este dispositivo. El inventario local continúa guardándose en `data/carpas_db.json` y `static/uploads/carpas/`; los datos agregados a la URL pública se guardan en Supabase.

Render Free ofrece horas y ancho de banda limitados; si se agotan y no hay método de pago, puede suspender el servicio hasta el siguiente período. Supabase Free incluye cuotas limitadas (entre ellas 500 MB de base de datos y 1 GB de archivos) y puede pausar proyectos inactivos. Revisa los paneles de uso y conserva copias exportadas de los datos importantes.

En local, inicia `python app.py` y abre <http://127.0.0.1:5000>.

## Instalar como aplicación

La versión publicada se puede instalar como una PWA desde el botón **Instalar app** de la pantalla de acceso o del inventario. En Android y navegadores compatibles, el botón abre el instalador del navegador. En iPhone o iPad, muestra cómo usar **Compartir → Agregar a pantalla de inicio**; si el navegador no ofrece esa opción, abre la página en Safari. En otros navegadores se muestran los pasos disponibles para ese dispositivo.

Cada persona crea una cuenta con su correo y contraseña y luego inicia sesión. La aplicación consulta el inventario en Supabase y necesita conexión a internet para ver y guardar datos. Solo guarda en caché recursos públicos de la interfaz y una pantalla informativa sin conexión. No almacena el inventario ni las fotos en la caché del navegador.

Al importar, cada hoja se agrega como una carpa nueva, aunque el nombre coincida con uno ya registrado. La aplicación asigna IDs internos únicos y conserva todos los registros anteriores. La primera imagen apta de la hoja se selecciona automáticamente como portada; la ilustración técnica repetida en las hojas no se usa como portada y, si es la única imagen, el espacio queda vacío.

En el detalle de una carpa, usa **Usar en portada** debajo de la foto que quieras mostrar en la tarjeta del inventario. Las carpas sin imágenes quedan sin foto.

Al importar, cada carpa conserva el nombre de su hoja de Excel; solo se quitan espacios al principio y al final. Las carpas nuevas pueden tener cualquier título y todos los títulos pueden editarse desde el detalle de cada registro.

Cada carpa puede eliminarse desde su detalle. La aplicación solicita dos confirmaciones antes de borrar el registro, su historial y marcadores; también intenta eliminar las fotos asociadas.

Desde el detalle también se pueden editar la cantidad de personas, las estacas esperadas y la descripción. Las carpas con faltantes u observaciones y puntos de revisión que indican un problema muestran un **!** en la esquina superior derecha de su tarjeta y detallan el motivo.

Para marcar como resueltas las alertas de revisiones anteriores, registra una revisión con `-` como única observación. Las revisiones posteriores pueden volver a generar alertas.
