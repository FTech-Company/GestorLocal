# GestorLocal

Productos, precios y disponibilidad para un local comercial. Funciona sin internet.

## Estructura
```
GestorLocal/
├── main.py              Arranque
├── database.py          SQLite, estados, copias de seguridad
├── importexport.py      Excel, CSV y pegado masivo
├── utils.py             Rutas, números y moneda
├── ui/
│   ├── app.py           Ventana, barra lateral, teclado y tema
│   ├── theme.py         Colores y tipografías
│   ├── widgets.py       Botones, pills, tablas, avisos, diálogos
│   ├── form.py          Formulario de producto
│   ├── dialogs.py       Editar, actualizar stock, ajustar precios
│   ├── inicio.py        Inicio / Resumen
│   ├── productos.py     Productos y Precios
│   ├── carga.py         Carga Rápida
│   ├── importar.py      Importar / Exportar
│   ├── ajustes.py       Ajustes y respaldo
│   └── __init__.py
├── requirements.txt
└── compilar_exe.bat
```

## Compilar por primera vez
1. Instalá Python 3.11 o superior desde python.org y marcá **Add python.exe to PATH**.
2. Descomprimí el proyecto (no lo ejecutes desde adentro del .zip), por ejemplo en `C:\Proyectos\GestorLocal`.
3. Doble clic en `compilar_exe.bat`. La primera vez necesita internet.
4. El programa queda en `dist\GestorLocal.exe`. Copialo a una carpeta fija, como `C:\GestorLocal`.

Para probarlo sin compilar:
```
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python main.py
```

## Prueba rápida
1. Abrí la app: hay 10 productos de ejemplo.
2. En **Productos y Precios**, usá `+`, `−` y el interruptor "Venta".
3. En **Carga Rápida**, cargá un producto usando solo Tab y Enter.
4. En **Pegado masivo**, pegá `Azúcar 1 kg; 1200; 20; Almacén` y mirá la vista previa.
5. Cerrá y volvé a abrir: todo sigue ahí.

## Ícono propio
Guardá un archivo llamado `icono.ico` junto a `main.py` (idealmente con tamaños 16, 32, 48 y 256 px)
y volvé a ejecutar `compilar_exe.bat`. Se usa en el .exe y en la ventana.

## Dónde se guardan los datos
En la carpeta `datos\` junto al .exe. Si esa carpeta no se puede escribir (por ejemplo, en
Archivos de programa), se usa `%LOCALAPPDATA%\GestorLocal`. La ruta exacta figura en **Ajustes**.

- Si movés el programa, mové el .exe **junto con** la carpeta `datos`.
- Las copias quedan en `datos\copias`. Guardá cada tanto una en un pendrive o en la nube.
- Antes de importar, restaurar o cambiar precios en masa se crea una copia automática.

## Reglas de disponibilidad
- **Sin stock:** cantidad 0 o interruptor "Venta" apagado.
- **Stock bajo:** cantidad menor o igual al mínimo del producto (o al general de Ajustes).
- **Stock vacío:** no se cuentan unidades; manda solo el interruptor.
- Si activás "Venta" en un producto con 0 unidades, deja de contar unidades. Con `+` vuelve a contar.
- El valor del inventario suma precio × cantidad de los productos con stock contado.

## Números
`1500`, `1.500` y `1.500,50` se entienden bien. Al pegar líneas separadas por comas,
no uses coma decimal: separá los campos con `;`.

## Si algo falla
- Algunos antivirus marcan por error los .exe de un solo archivo hechos con PyInstaller.
- Los errores quedan anotados en `datos\errores.log`.
