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

## Publicar una versión protegida en Render

El repositorio incluye `render.yaml` para crear un servicio Flask con almacenamiento persistente. El servicio pide una contraseña de acceso y guarda allí las carpas y las fotos que se carguen en la versión publicada.

1. Sube el código a GitHub.
2. En Render, crea un **Blueprint** y conecta este repositorio. Render leerá `render.yaml`.
3. Cuando lo solicite, define una contraseña larga y única (al menos 16 caracteres) para `APP_PASSWORD`. `SECRET_KEY` se genera automáticamente.
4. Revisa y confirma el plan y el disco persistente de 1 GB; Render cobra por los servicios con disco persistente según el plan vigente.
5. Espera el despliegue y abre la URL `onrender.com` que Render asigne. Comparte la URL y la contraseña solo con quienes deban administrar el inventario.

La versión publicada comienza vacía: la base y las fotos que ya existen en el dispositivo no se copian ni se suben al repositorio. Los datos cargados después en Render se guardan en su disco persistente, separados del inventario local. En local, inicia `python app.py` y abre <http://127.0.0.1:5000>.

Al importar, cada hoja se agrega como una carpa nueva, aunque el nombre coincida con uno ya registrado. La aplicación asigna IDs internos únicos y conserva todos los registros anteriores. La primera imagen apta de la hoja se selecciona automáticamente como portada; la ilustración técnica repetida en las hojas no se usa como portada y, si es la única imagen, el espacio queda vacío.

En el detalle de una carpa, usa **Usar en portada** debajo de la foto que quieras mostrar en la tarjeta del inventario. Las carpas sin imágenes quedan sin foto.

Al importar, cada carpa conserva el nombre de su hoja de Excel; solo se quitan espacios al principio y al final. Las carpas nuevas pueden tener cualquier título y todos los títulos pueden editarse desde el detalle de cada registro.

Cada carpa puede eliminarse desde su detalle. La aplicación solicita dos confirmaciones antes de borrar el registro, su historial y marcadores; también intenta eliminar las fotos asociadas.

Desde el detalle también se pueden editar la cantidad de personas, las estacas esperadas y la descripción. Las carpas con faltantes u observaciones y puntos de revisión que indican un problema muestran un **!** en la esquina superior derecha de su tarjeta y detallan el motivo.

Para marcar como resueltas las alertas de revisiones anteriores, registra una revisión con `-` como única observación. Las revisiones posteriores pueden volver a generar alertas.
