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

Al importar, cada hoja se agrega como una carpa nueva, aunque el nombre coincida con uno ya registrado. La aplicación asigna IDs internos únicos y conserva todos los registros anteriores. La primera imagen apta de la hoja se selecciona automáticamente como portada; la ilustración técnica repetida en las hojas no se usa como portada y, si es la única imagen, el espacio queda vacío.

En el detalle de una carpa, usa **Usar en portada** debajo de la foto que quieras mostrar en la tarjeta del inventario. Las carpas sin imágenes quedan sin foto.

Al importar, cada carpa conserva el nombre de su hoja de Excel; solo se quitan espacios al principio y al final. Las carpas nuevas pueden tener cualquier título y todos los títulos pueden editarse desde el detalle de cada registro.

Cada carpa puede eliminarse desde su detalle. La aplicación solicita dos confirmaciones antes de borrar el registro, su historial y marcadores; también intenta eliminar las fotos asociadas.

Desde el detalle también se pueden editar la cantidad de personas, las estacas esperadas y la descripción. Las carpas con faltantes u observaciones y puntos de revisión que indican un problema muestran un **!** en la esquina superior derecha de su tarjeta y detallan el motivo.

Para marcar como resueltas las alertas de revisiones anteriores, registra una revisión con `-` como única observación. Las revisiones posteriores pueden volver a generar alertas.
