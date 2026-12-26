"""Acceso a datos en SQLite. Toda modificación se confirma al instante."""
import json
import math
import re
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from utils import DB_NAME, data_dir, formato_moneda, normalizar, redondear

MAX_COPIAS_AUTO = 10

TIPOS_MOVIMIENTO = ("precio", "costo", "stock", "venta", "ajuste")
TIPOS_CAJA_MOVIMIENTO = ("ingreso", "retiro")
TIPOS_PROMO = ("nxm", "precio_cantidad", "descuento_cantidad")
MEDIOS_PAGO = ("Efectivo", "Débito", "Transferencia", "QR / Billetera", "Crédito")
MEDIO_CTA_CTE = "Cuenta Corriente"
CUOTAS_OPCIONES = (1, 2, 3, 6, 9, 12)

SCHEMA = """
CREATE TABLE IF NOT EXISTS productos (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    codigo      TEXT    NOT NULL DEFAULT '',
    nombre      TEXT    NOT NULL,
    categoria   TEXT    NOT NULL DEFAULT '',
    precio      REAL    NOT NULL DEFAULT 0 CHECK (precio >= 0),
    stock       INTEGER CHECK (stock IS NULL OR stock >= 0),       -- NULL = no se cuentan unidades
    stock_min   INTEGER CHECK (stock_min IS NULL OR stock_min >= 0), -- NULL = umbral general
    disponible  INTEGER NOT NULL DEFAULT 1,
    nota        TEXT    NOT NULL DEFAULT '',
    es_ejemplo  INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_codigo
    ON productos (codigo COLLATE NOCASE) WHERE codigo <> '';
CREATE INDEX IF NOT EXISTS idx_productos_nombre ON productos (nombre);
CREATE INDEX IF NOT EXISTS idx_productos_categoria ON productos (categoria);
CREATE INDEX IF NOT EXISTS idx_productos_disp_stock ON productos (disponible, stock);
CREATE INDEX IF NOT EXISTS idx_productos_ejemplos
    ON productos (es_ejemplo) WHERE es_ejemplo = 1;
CREATE TABLE IF NOT EXISTS ajustes (
    clave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS movimientos (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha           TEXT    NOT NULL,
    producto_id     INTEGER,
    producto_nombre TEXT    NOT NULL,
    tipo            TEXT    NOT NULL,
    valor_anterior  TEXT    NOT NULL DEFAULT '',
    valor_nuevo     TEXT    NOT NULL DEFAULT '',
    motivo          TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_mov_fecha ON movimientos (fecha DESC);
CREATE INDEX IF NOT EXISTS idx_mov_prod  ON movimientos (producto_id);
CREATE INDEX IF NOT EXISTS idx_mov_prod_id ON movimientos (producto_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_mov_tipo  ON movimientos (tipo);
CREATE INDEX IF NOT EXISTS idx_mov_tipo_fecha ON movimientos (tipo, fecha DESC);
CREATE TABLE IF NOT EXISTS promos (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    producto_id     INTEGER NOT NULL REFERENCES productos(id) ON DELETE CASCADE,
    nombre          TEXT    NOT NULL DEFAULT '',
    tipo            TEXT    NOT NULL CHECK (tipo IN ('nxm', 'precio_cantidad', 'descuento_cantidad')),
    cantidad_min    INTEGER NOT NULL CHECK (cantidad_min >= 2),
    cantidad_paga   INTEGER,
    precio_especial REAL,
    descuento_pct   REAL,
    activa          INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_promos_prod ON promos (producto_id);
CREATE INDEX IF NOT EXISTS idx_promos_activas ON promos (activa, producto_id);
CREATE TABLE IF NOT EXISTS ventas (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha            TEXT    NOT NULL,
    subtotal         REAL    NOT NULL DEFAULT 0 CHECK (subtotal >= 0),
    descuento_promos REAL    NOT NULL DEFAULT 0 CHECK (descuento_promos >= 0),
    descuento_pct    REAL    NOT NULL DEFAULT 0 CHECK (descuento_pct >= 0),
    descuento_monto  REAL    NOT NULL DEFAULT 0 CHECK (descuento_monto >= 0),
    recargo_pct      REAL    NOT NULL DEFAULT 0 CHECK (recargo_pct >= 0),
    recargo_monto    REAL    NOT NULL DEFAULT 0 CHECK (recargo_monto >= 0),
    total            REAL    NOT NULL DEFAULT 0 CHECK (total >= 0),
    medio_pago       TEXT    NOT NULL DEFAULT 'Efectivo',
    cuotas           INTEGER NOT NULL DEFAULT 1 CHECK (cuotas >= 1),
    monto_cuota      REAL    NOT NULL DEFAULT 0 CHECK (monto_cuota >= 0),
    pagado           REAL    NOT NULL DEFAULT 0 CHECK (pagado >= 0),
    vuelto           REAL    NOT NULL DEFAULT 0 CHECK (vuelto >= 0),
    nota             TEXT    NOT NULL DEFAULT '',
    anulada          INTEGER NOT NULL DEFAULT 0,
    fecha_anulacion  TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_ventas_fecha ON ventas (fecha DESC);
CREATE INDEX IF NOT EXISTS idx_ventas_anulada_fecha ON ventas (anulada, fecha DESC);
CREATE TABLE IF NOT EXISTS venta_items (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    venta_id        INTEGER NOT NULL REFERENCES ventas(id) ON DELETE CASCADE,
    producto_id     INTEGER,
    codigo          TEXT    NOT NULL DEFAULT '',
    nombre          TEXT    NOT NULL,
    precio_unitario REAL    NOT NULL DEFAULT 0 CHECK (precio_unitario >= 0),
    costo_unitario  REAL    NOT NULL DEFAULT 0 CHECK (costo_unitario >= 0),
    cantidad        INTEGER NOT NULL CHECK (cantidad >= 1),
    descuento_promo REAL    NOT NULL DEFAULT 0 CHECK (descuento_promo >= 0),
    promo_etiqueta  TEXT    NOT NULL DEFAULT '',
    subtotal        REAL    NOT NULL DEFAULT 0 CHECK (subtotal >= 0),
    desconto_stock  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_venta_items_venta ON venta_items (venta_id);
CREATE INDEX IF NOT EXISTS idx_venta_items_prod  ON venta_items (producto_id);
CREATE TABLE IF NOT EXISTS venta_pagos (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    venta_id      INTEGER NOT NULL REFERENCES ventas(id) ON DELETE CASCADE,
    medio_pago    TEXT    NOT NULL,
    monto_base    REAL    NOT NULL DEFAULT 0 CHECK (monto_base >= 0),
    cuotas        INTEGER NOT NULL DEFAULT 1 CHECK (cuotas >= 1),
    recargo_pct   REAL    NOT NULL DEFAULT 0 CHECK (recargo_pct >= 0),
    recargo_monto REAL    NOT NULL DEFAULT 0 CHECK (recargo_monto >= 0),
    monto_total   REAL    NOT NULL DEFAULT 0 CHECK (monto_total >= 0),
    monto_cuota   REAL    NOT NULL DEFAULT 0 CHECK (monto_cuota >= 0)
);
CREATE INDEX IF NOT EXISTS idx_venta_pagos_venta ON venta_pagos (venta_id);
CREATE INDEX IF NOT EXISTS idx_venta_pagos_medio ON venta_pagos (medio_pago, venta_id);
CREATE TABLE IF NOT EXISTS combos (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    codigo      TEXT    NOT NULL DEFAULT '',
    nombre      TEXT    NOT NULL,
    precio      REAL    NOT NULL DEFAULT 0 CHECK (precio >= 0),
    activo      INTEGER NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_combos_codigo
    ON combos (codigo COLLATE NOCASE) WHERE codigo <> '';
CREATE INDEX IF NOT EXISTS idx_combos_activo ON combos (activo, nombre);
CREATE TABLE IF NOT EXISTS combo_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    combo_id    INTEGER NOT NULL REFERENCES combos(id) ON DELETE CASCADE,
    producto_id INTEGER NOT NULL REFERENCES productos(id) ON DELETE CASCADE,
    cantidad    INTEGER NOT NULL CHECK (cantidad >= 1)
);
CREATE INDEX IF NOT EXISTS idx_combo_items ON combo_items (combo_id);
CREATE INDEX IF NOT EXISTS idx_combo_items_prod ON combo_items (producto_id);
CREATE TABLE IF NOT EXISTS venta_combo_stock (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    venta_id    INTEGER NOT NULL REFERENCES ventas(id) ON DELETE CASCADE,
    producto_id INTEGER NOT NULL,
    cantidad    INTEGER NOT NULL CHECK (cantidad >= 1)
);
CREATE INDEX IF NOT EXISTS idx_vcs_venta ON venta_combo_stock (venta_id);
CREATE INDEX IF NOT EXISTS idx_vcs_prod  ON venta_combo_stock (producto_id);
CREATE TABLE IF NOT EXISTS ventas_espera (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha       TEXT    NOT NULL,
    etiqueta    TEXT    NOT NULL DEFAULT '',
    nota        TEXT    NOT NULL DEFAULT '',
    total       REAL    NOT NULL DEFAULT 0 CHECK (total >= 0),
    unidades    INTEGER NOT NULL DEFAULT 0 CHECK (unidades >= 0),
    payload     TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ventas_espera_fecha ON ventas_espera (fecha DESC, id DESC);
CREATE TABLE IF NOT EXISTS caja_sesiones (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha_apertura    TEXT    NOT NULL,
    fecha_cierre      TEXT    NOT NULL DEFAULT '',
    monto_inicial     REAL    NOT NULL DEFAULT 0 CHECK (monto_inicial >= 0),
    ventas_efectivo   REAL    NOT NULL DEFAULT 0 CHECK (ventas_efectivo >= 0),
    ingresos_efectivo REAL    NOT NULL DEFAULT 0 CHECK (ingresos_efectivo >= 0),
    retiros_efectivo  REAL    NOT NULL DEFAULT 0 CHECK (retiros_efectivo >= 0),
    efectivo_esperado REAL    NOT NULL DEFAULT 0,
    efectivo_contado  REAL    NOT NULL DEFAULT 0,
    diferencia        REAL    NOT NULL DEFAULT 0,
    total_ventas      REAL    NOT NULL DEFAULT 0 CHECK (total_ventas >= 0),
    cantidad_ventas   INTEGER NOT NULL DEFAULT 0 CHECK (cantidad_ventas >= 0),
    denominaciones    TEXT    NOT NULL DEFAULT '[]',
    observaciones     TEXT    NOT NULL DEFAULT '',
    estado            TEXT    NOT NULL DEFAULT 'abierta' CHECK (estado IN ('abierta', 'cerrada'))
);
CREATE INDEX IF NOT EXISTS idx_caja_sesiones_estado ON caja_sesiones (estado, id DESC);
CREATE INDEX IF NOT EXISTS idx_caja_sesiones_fecha  ON caja_sesiones (fecha_apertura DESC);
CREATE TABLE IF NOT EXISTS caja_movimientos (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    sesion_id  INTEGER NOT NULL REFERENCES caja_sesiones(id) ON DELETE CASCADE,
    fecha      TEXT    NOT NULL,
    tipo       TEXT    NOT NULL CHECK (tipo IN ('ingreso', 'retiro')),
    monto      REAL    NOT NULL CHECK (monto > 0),
    motivo     TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_caja_mov_sesion ON caja_movimientos (sesion_id, id DESC);
CREATE TABLE IF NOT EXISTS devoluciones (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    venta_id        INTEGER NOT NULL REFERENCES ventas(id) ON DELETE CASCADE,
    fecha           TEXT    NOT NULL,
    tipo            TEXT    NOT NULL CHECK (tipo IN ('devolucion', 'cambio')),
    monto_devuelto  REAL    NOT NULL DEFAULT 0 CHECK (monto_devuelto >= 0),
    monto_nuevo     REAL    NOT NULL DEFAULT 0 CHECK (monto_nuevo >= 0),
    diferencia      REAL    NOT NULL DEFAULT 0,
    medio_pago      TEXT    NOT NULL DEFAULT 'Efectivo',
    motivo          TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_devoluciones_venta ON devoluciones (venta_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_devoluciones_fecha ON devoluciones (fecha DESC);
CREATE TABLE IF NOT EXISTS devolucion_items (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    devolucion_id   INTEGER NOT NULL REFERENCES devoluciones(id) ON DELETE CASCADE,
    venta_item_id   INTEGER REFERENCES venta_items(id) ON DELETE SET NULL,
    producto_id     INTEGER,
    nombre          TEXT    NOT NULL,
    cantidad        INTEGER NOT NULL CHECK (cantidad >= 1),
    precio_unitario REAL    NOT NULL DEFAULT 0 CHECK (precio_unitario >= 0),
    subtotal        REAL    NOT NULL DEFAULT 0 CHECK (subtotal >= 0),
    destino_stock   TEXT    NOT NULL CHECK (destino_stock IN ('reingresa', 'rotura', 'sin_stock')),
    rol             TEXT    NOT NULL DEFAULT 'devuelto' CHECK (rol IN ('devuelto', 'cambio'))
);
CREATE INDEX IF NOT EXISTS idx_dev_items_dev ON devolucion_items (devolucion_id);
CREATE INDEX IF NOT EXISTS idx_dev_items_vi  ON devolucion_items (venta_item_id);
CREATE TABLE IF NOT EXISTS clientes (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre    TEXT    NOT NULL,
    telefono  TEXT    NOT NULL DEFAULT '',
    documento TEXT    NOT NULL DEFAULT '',
    direccion TEXT    NOT NULL DEFAULT '',
    limite    REAL    CHECK (limite IS NULL OR limite >= 0),
    saldo     REAL    NOT NULL DEFAULT 0 CHECK (saldo >= 0),
    nota      TEXT    NOT NULL DEFAULT '',
    activo    INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_clientes_nombre ON clientes (nombre);
CREATE INDEX IF NOT EXISTS idx_clientes_activo ON clientes (activo, saldo DESC);
CREATE TABLE IF NOT EXISTS cliente_movimientos (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    cliente_id INTEGER NOT NULL REFERENCES clientes(id) ON DELETE CASCADE,
    fecha      TEXT    NOT NULL,
    tipo       TEXT    NOT NULL CHECK (tipo IN ('compra', 'pago', 'ajuste')),
    monto      REAL    NOT NULL CHECK (monto > 0),
    saldo_ant  REAL    NOT NULL DEFAULT 0,
    saldo_nvo  REAL    NOT NULL DEFAULT 0,
    medio_pago TEXT    NOT NULL DEFAULT '',
    venta_id   INTEGER REFERENCES ventas(id) ON DELETE SET NULL,
    nota       TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_cli_mov_cliente ON cliente_movimientos (cliente_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_cli_mov_venta   ON cliente_movimientos (venta_id);
CREATE TABLE IF NOT EXISTS proveedores (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre    TEXT    NOT NULL,
    telefono  TEXT    NOT NULL DEFAULT '',
    cuit      TEXT    NOT NULL DEFAULT '',
    email     TEXT    NOT NULL DEFAULT '',
    direccion TEXT    NOT NULL DEFAULT '',
    nota      TEXT    NOT NULL DEFAULT '',
    activo    INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_proveedores_nombre ON proveedores (nombre);
CREATE TABLE IF NOT EXISTS compras (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha        TEXT    NOT NULL,
    proveedor_id INTEGER REFERENCES proveedores(id) ON DELETE SET NULL,
    comprobante  TEXT    NOT NULL DEFAULT '',
    total        REAL    NOT NULL DEFAULT 0 CHECK (total >= 0),
    medio_pago   TEXT    NOT NULL DEFAULT 'Efectivo',
    nota         TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_compras_fecha ON compras (fecha DESC);
CREATE INDEX IF NOT EXISTS idx_compras_prov  ON compras (proveedor_id);
CREATE TABLE IF NOT EXISTS compra_items (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    compra_id      INTEGER NOT NULL REFERENCES compras(id) ON DELETE CASCADE,
    producto_id    INTEGER,
    nombre         TEXT    NOT NULL,
    cantidad       INTEGER NOT NULL CHECK (cantidad >= 1),
    costo_unitario REAL    NOT NULL DEFAULT 0 CHECK (costo_unitario >= 0),
    subtotal       REAL    NOT NULL DEFAULT 0 CHECK (subtotal >= 0),
    precio_nuevo   REAL
);
CREATE INDEX IF NOT EXISTS idx_compra_items_compra ON compra_items (compra_id);
"""

MIGRACIONES = [
    ("productos", "costo", "REAL NOT NULL DEFAULT 0"),
    ("productos", "proveedor_id", "INTEGER"),
    ("ventas", "descuento_promos", "REAL NOT NULL DEFAULT 0"),
    ("ventas", "cliente_id", "INTEGER"),
    ("ventas", "arca_cae", "TEXT NOT NULL DEFAULT ''"),
    ("ventas", "arca_vto", "TEXT NOT NULL DEFAULT ''"),
    ("ventas", "arca_tipo_cbte", "INTEGER"),
    ("ventas", "arca_pto_vta", "INTEGER"),
    ("ventas", "arca_nro_cbte", "INTEGER"),
    ("ventas", "arca_doc_tipo", "INTEGER"),
    ("ventas", "arca_doc_nro", "TEXT NOT NULL DEFAULT ''"),
    ("ventas", "arca_entorno", "TEXT NOT NULL DEFAULT ''"),
    ("venta_items", "descuento_promo", "REAL NOT NULL DEFAULT 0"),
    ("venta_items", "promo_etiqueta", "TEXT NOT NULL DEFAULT ''"),
]

AJUSTES_INICIALES = {
    "nombre_local": "Mi Local",
    "moneda": "$",
    "decimales": "0",
    "umbral": "5",
    "tema": "dark",
    "local_direccion": "",
    "local_telefono": "",
    "local_cuit": "",
    "local_logo": "",
    "punto_venta": "0001",
    "ticket_pie": "¡Gracias por su compra!",
    "ticket_formato": "80mm",
    "respaldo_activo": "0",
    "respaldo_dir": "",
    "respaldo_max": "10",
    "respaldo_ultimo": "",
    "respaldo_ultimo_error": "",
    "asistente_completado": "0",
    "arca_activo": "0",
    "arca_entorno": "homo",
    "arca_condicion_iva": "monotributo",
    "arca_pto_vta": "1",
    "arca_crt_path": "",
    "arca_key_path": "",
    "arca_emitir_auto": "0",
}


CAMPOS = ("codigo", "nombre", "categoria", "precio", "stock",
          "stock_min", "disponible", "nota", "costo", "proveedor_id")

CAMPOS_BASE = {"codigo", "nombre", "categoria", "precio",
               "stock", "stock_min", "disponible", "nota", "es_ejemplo"}

ETIQUETAS_AJUSTE = {
    "codigo": "Código",
    "nombre": "Nombre",
    "categoria": "Categoría",
    "stock_min": "Mínimo",
    "nota": "Nota",
}

EJEMPLOS = [
    ("BEB001", "Gaseosa cola 2,25 L", "Bebidas", 3200, 24, 6, 1, ""),
    ("BEB002", "Agua mineral 1,5 L", "Bebidas", 1300, 4, 6, 1, ""),
    ("ALM001", "Yerba mate 1 kg", "Almacén", 4800, 15, 5, 1, ""),
    ("ALM002", "Fideos tirabuzón 500 g", "Almacén", 1150, 30, 8, 1, ""),
    ("ALM003", "Aceite de girasol 900 ml", "Almacén", 2600, 0, 5, 1, ""),
    ("LAC001", "Leche entera 1 L", "Lácteos", 1500, 3, 10, 1, ""),
    ("LAC002", "Queso cremoso por kg", "Lácteos", 9800, None, None, 1, "Se vende al peso"),
    ("LIM001", "Lavandina 1 L", "Limpieza", 1100, 12, 4, 1, ""),
    ("LIM002", "Detergente 750 ml", "Limpieza", 1900, 9, 4, 0, "Pausado por el proveedor"),
    ("GOL001", "Alfajor triple", "Golosinas", 900, 48, 12, 1, ""),
]


def estado(producto: dict, umbral: int) -> str:
    stock = producto["stock"]
    if not producto["disponible"] or stock == 0:
        return "sin"
    minimo = producto["stock_min"] if producto["stock_min"] is not None else umbral
    if stock is not None and stock <= minimo:
        return "bajo"
    return "ok"


def _texto(valor) -> str:
    return re.sub(r"[\x00-\x1f]+", " ", str(valor or "")).strip()


def normalizar_codigo(valor) -> str:
    return re.sub(r"[\x00-\x1f\x7f]+", "", str(valor or "")).replace("\u00a0", " ").strip()


def _validar_float(valor, nombre: str, *, permitir_negativo: bool = False) -> float:
    if isinstance(valor, bool):
        raise ValueError(f"{nombre} debe ser un número válido")
    try:
        num = float(valor)
    except (TypeError, ValueError):
        raise ValueError(f"{nombre} debe ser un número válido") from None
    if not math.isfinite(num):
        raise ValueError(f"{nombre} debe ser un número finito")
    if not permitir_negativo and num < 0:
        raise ValueError(f"{nombre} no puede ser negativo")
    return 0.0 if num == 0 else num


def _validar_entero_positivo(valor, nombre: str, minimo: int = 1) -> int:
    if isinstance(valor, bool):
        raise ValueError(f"{nombre} debe ser un número entero")
    if isinstance(valor, float):
        if not math.isfinite(valor) or not valor.is_integer():
            raise ValueError(f"{nombre} debe ser un número entero")
        num = int(valor)
    else:
        try:
            num = int(valor)
        except (TypeError, ValueError):
            raise ValueError(f"{nombre} debe ser un número entero") from None
    if num < minimo:
        raise ValueError(f"{nombre} debe ser al menos {minimo}")
    return num


def _validar_entero_opcional(valor, nombre: str) -> int | None:
    if valor is None or valor == "":
        return None
    return _validar_entero_positivo(valor, nombre, minimo=0)


def _filtro_rango_fecha(
    columna: str, desde: str = "", hasta: str = ""
) -> tuple[list[str], list[str]]:
    clausulas: list[str] = []
    params: list[str] = []
    if desde:
        try:
            datetime.strptime(desde, "%Y-%m-%d")
            clausulas.append(f"{columna} >= ?")
            params.append(desde)
        except ValueError:
            clausulas.append(f"substr({columna}, 1, 10) >= ?")
            params.append(desde)
    if hasta:
        try:
            dia_sig = (
                datetime.strptime(hasta, "%Y-%m-%d").date() + timedelta(days=1)
            ).isoformat()
            clausulas.append(f"{columna} < ?")
            params.append(dia_sig)
        except ValueError:
            clausulas.append(f"substr({columna}, 1, 10) <= ?")
            params.append(hasta)
    return clausulas, params


def _rango_mes(referencia: str) -> tuple[str, str] | None:
    try:
        dt = datetime.strptime(referencia, "%Y-%m")
    except ValueError:
        return None
    inicio = f"{dt.year:04d}-{dt.month:02d}-01"
    if dt.month == 12:
        fin = f"{dt.year + 1:04d}-01-01"
    else:
        fin = f"{dt.year:04d}-{dt.month + 1:02d}-01"
    return inicio, fin


def etiqueta_promo(promo: dict, simbolo: str = "$", decimales: int = 0) -> str:
    tipo = promo.get("tipo")
    c_min = int(promo.get("cantidad_min") or 0)
    if tipo == "nxm":
        return f"{c_min}×{int(promo.get('cantidad_paga') or 0)}"
    if tipo == "precio_cantidad":
        p_esp = formato_moneda(promo.get("precio_especial") or 0, simbolo, decimales)
        return f"≥{c_min} u.: {p_esp} c/u"
    if tipo == "descuento_cantidad":
        pct = float(promo.get("descuento_pct") or 0)
        return f"≥{c_min} u.: −{pct:g}%"
    return promo.get("nombre") or "Promo"


def calcular_linea_promo(
    precio_u: float,
    cantidad: int,
    promos: list[dict] | None,
    decimales: int = 0,
    simbolo: str = "$",
) -> dict:
    cant = max(1, int(cantidad))
    subtotal_base = redondear(precio_u * cant, decimales)
    mejor_ahorro = 0.0
    mejor_promo = None
    sugerencia = None

    for pr in promos or []:
        if not pr.get("activa", 1):
            continue
        tipo = pr.get("tipo")
        c_min = int(pr.get("cantidad_min") or 0)
        if c_min < 2:
            continue
        ahorro = 0.0
        if cant >= c_min:
            if tipo == "nxm":
                c_paga = int(pr.get("cantidad_paga") or 0)
                if 1 <= c_paga < c_min:
                    grupos = cant // c_min
                    resto = cant % c_min
                    unidades_pagas = grupos * c_paga + resto
                    subtotal_pr = redondear(unidades_pagas * precio_u, decimales)
                    ahorro = redondear(max(0.0, subtotal_base - subtotal_pr), decimales)
            elif tipo == "precio_cantidad":
                p_esp = float(pr.get("precio_especial") or 0)
                if math.isfinite(p_esp) and p_esp >= 0:
                    subtotal_pr = redondear(cant * p_esp, decimales)
                    ahorro = redondear(max(0.0, subtotal_base - subtotal_pr), decimales)
            elif tipo == "descuento_cantidad":
                pct = float(pr.get("descuento_pct") or 0)
                if math.isfinite(pct) and 0 < pct <= 100:
                    ahorro = redondear(subtotal_base * pct / 100, decimales)
            if ahorro > mejor_ahorro:
                mejor_ahorro = ahorro
                mejor_promo = pr
        else:
            if sugerencia is None or c_min < sugerencia[0]:
                sugerencia = (c_min, etiqueta_promo(pr, simbolo, decimales))

    subtotal_final = redondear(max(0.0, subtotal_base - mejor_ahorro), decimales)
    etiqueta = ""
    if mejor_promo is not None:
        base_tag = etiqueta_promo(mejor_promo, simbolo, decimales)
        nombre = (mejor_promo.get("nombre") or "").strip()
        etiqueta = f"{nombre} ({base_tag})" if nombre else f"Promo {base_tag}"

    return {
        "subtotal_base": subtotal_base,
        "descuento_promo": mejor_ahorro,
        "subtotal_final": subtotal_final,
        "promo_id": mejor_promo.get("id") if mejor_promo else None,
        "promo_etiqueta": etiqueta,
        "promo_sugerencia": "" if mejor_promo else (sugerencia[1] if sugerencia else ""),
    }


def _recortar_copias_auto(carpeta: Path, max_copias: int) -> None:
    limite = max(1, int(max_copias))
    automaticas = sorted(
        (p for p in carpeta.glob("auto_*.db") if p.is_file()),
        key=lambda p: p.name,
        reverse=True,
    )
    for vieja in automaticas[limite:]:
        try:
            vieja.unlink(missing_ok=True)
        except OSError:
            pass


def _clave_orden_archivo(ruta: Path) -> tuple[float, str]:
    try:
        return (ruta.stat().st_mtime, ruta.name)
    except OSError:
        return (0.0, ruta.name)


class Database:
    def __init__(self, ruta: Path | None = None):
        self.ruta = Path(ruta) if ruta else data_dir() / DB_NAME
        self._epoch = 0
        self._cerrada = False
        self.conn = sqlite3.connect(self.ruta, timeout=10)
        self.conn.row_factory = sqlite3.Row
        try:
            self._configurar_pragma()
            self._inicializar()
        except Exception:
            try:
                self.conn.close()
            except Exception:
                pass
            raise

    def _configurar_pragma(self) -> None:
        self.conn.execute("PRAGMA busy_timeout = 10000")
        self.conn.execute("PRAGMA foreign_keys = ON")
        try:
            self.conn.execute("PRAGMA journal_mode = WAL")
            self.conn.execute("PRAGMA synchronous = NORMAL")
        except sqlite3.OperationalError:
            pass
        try:
            self.conn.execute("PRAGMA temp_store = MEMORY")
            self.conn.execute("PRAGMA cache_size = -16000")
        except sqlite3.OperationalError:
            pass

    def _inicializar(self) -> None:
        self.conn.executescript(SCHEMA)
        self._migrar()
        with self.conn:
            self.conn.executemany(
                "INSERT OR IGNORE INTO ajustes VALUES (?, ?)",
                AJUSTES_INICIALES.items(),
            )
            self.conn.execute(
                "DELETE FROM ajustes WHERE clave IN ('pin_activo', 'pin_hash', 'iniciar_como_vendedor')"
            )
            if self.ajuste("inicializado") != "1":
                for fila in EJEMPLOS:
                    self._insertar(dict(zip(CAMPOS, fila)), ejemplo=True)
                self.conn.execute(
                    "INSERT OR REPLACE INTO ajustes VALUES ('inicializado', '1')"
                )

    def _migrar(self) -> None:
        cambios = False
        for tabla, columna, definicion in MIGRACIONES:
            existentes = {f[1] for f in self.conn.execute(f"PRAGMA table_info({tabla})")}
            if columna not in existentes:
                self.conn.execute(
                    f"ALTER TABLE {tabla} ADD COLUMN {columna} {definicion}"
                )
                cambios = True
        falta_pagos = self.conn.execute(
            """SELECT 1 FROM ventas v
               WHERE NOT EXISTS (SELECT 1 FROM venta_pagos vp WHERE vp.venta_id = v.id)
               LIMIT 1"""
        ).fetchone()
        if falta_pagos is not None:
            self.conn.execute(
                """INSERT INTO venta_pagos
                   (venta_id, medio_pago, monto_base, cuotas, recargo_pct, recargo_monto,
                    monto_total, monto_cuota)
                   SELECT v.id, v.medio_pago,
                          MAX(0, v.total - v.recargo_monto),
                          v.cuotas, v.recargo_pct, v.recargo_monto, v.total, v.monto_cuota
                   FROM ventas v
                   WHERE NOT EXISTS (SELECT 1 FROM venta_pagos vp WHERE vp.venta_id = v.id)"""
            )
            cambios = True
        if cambios:
            self.conn.commit()

    def cerrar(self) -> None:
        if self._cerrada:
            return
        self._cerrada = True
        try:
            if self.conn.in_transaction:
                self.conn.commit()
            self.conn.execute("PRAGMA optimize")
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            pass
        finally:
            try:
                self.conn.close()
            except sqlite3.Error:
                pass

    # ---------- ajustes ----------
    def ajuste(self, clave: str) -> str:
        fila = self.conn.execute(
            "SELECT valor FROM ajustes WHERE clave = ?", (clave,)
        ).fetchone()
        return fila[0] if fila else AJUSTES_INICIALES.get(clave, "")

    def guardar_ajustes(self, **valores) -> None:
        with self.conn:
            self.conn.executemany(
                "INSERT OR REPLACE INTO ajustes VALUES (?, ?)",
                [(k, str(v)) for k, v in valores.items()],
            )

    def config_comprobante(self) -> dict:
        return {
            "nombre_local": self.ajuste("nombre_local"),
            "moneda": self.ajuste("moneda"),
            "decimales": self.ajuste("decimales"),
            "local_direccion": self.ajuste("local_direccion"),
            "local_telefono": self.ajuste("local_telefono"),
            "local_cuit": self.ajuste("local_cuit"),
            "local_logo": self.ajuste("local_logo"),
            "punto_venta": self.ajuste("punto_venta"),
            "ticket_pie": self.ajuste("ticket_pie"),
            "ticket_formato": self.ajuste("ticket_formato"),
        }

    def config_arca(self) -> dict:
        cfg = self.config_comprobante()
        cfg.update({
            "arca_activo": self.ajuste("arca_activo"),
            "arca_entorno": self.ajuste("arca_entorno") or "homo",
            "arca_condicion_iva": self.ajuste("arca_condicion_iva") or "monotributo",
            "arca_pto_vta": self.ajuste("arca_pto_vta") or "1",
            "arca_crt_path": self.ajuste("arca_crt_path"),
            "arca_key_path": self.ajuste("arca_key_path"),
            "arca_emitir_auto": self.ajuste("arca_emitir_auto"),
        })
        return cfg

    def guardar_datos_arca_venta(self, venta_id: int, datos_arca: dict) -> dict:
        with self.conn:
            fila = self.conn.execute(
                "SELECT id FROM ventas WHERE id = ?", (int(venta_id),)
            ).fetchone()
            if fila is None:
                raise ValueError("La venta no existe")
            self.conn.execute(
                """UPDATE ventas
                   SET arca_cae = ?,
                       arca_vto = ?,
                       arca_tipo_cbte = ?,
                       arca_pto_vta = ?,
                       arca_nro_cbte = ?,
                       arca_doc_tipo = ?,
                       arca_doc_nro = ?,
                       arca_entorno = ?
                   WHERE id = ?""",
                (
                    str(datos_arca.get("arca_cae") or ""),
                    str(datos_arca.get("arca_vto") or ""),
                    int(datos_arca.get("arca_tipo_cbte") or 11),
                    int(datos_arca.get("arca_pto_vta") or 1),
                    int(datos_arca.get("arca_nro_cbte") or 0),
                    int(datos_arca.get("arca_doc_tipo") or 99),
                    str(datos_arca.get("arca_doc_nro") or "0"),
                    str(datos_arca.get("arca_entorno") or "homo"),
                    int(venta_id),
                ),
            )
            nro_f = datos_arca.get("numero_formateado") or str(datos_arca.get("arca_nro_cbte") or "")
            self._registrar_movimiento(
                None,
                f"Venta #{venta_id}",
                "ajuste",
                "Comprobante interno",
                f"ARCA {nro_f} · CAE {datos_arca.get('arca_cae', '')}",
                f"Emisión electrónica ({datos_arca.get('arca_entorno', 'homo')})",
            )
        return self.venta_detalle(int(venta_id))  # type: ignore[return-value]

    def _decimales(self) -> int:
        try:
            return max(0, int(self.ajuste("decimales")))
        except (TypeError, ValueError):
            return int(AJUSTES_INICIALES["decimales"])

    @property
    def umbral(self) -> int:
        try:
            return max(0, int(self.ajuste("umbral")))
        except (TypeError, ValueError):
            return int(AJUSTES_INICIALES["umbral"])

    def _fmt_precio(self, valor: float) -> str:
        return formato_moneda(valor, self.ajuste("moneda"), self._decimales())

    def _fmt_costo(self, valor: float) -> str:
        return self._fmt_precio(valor) if valor else "—"

    @staticmethod
    def _fmt_stock(valor: int | None) -> str:
        return "Sin conteo" if valor is None else str(valor)

    @staticmethod
    def _fmt_venta(valor: int | bool) -> str:
        return "Disponible" if valor else "No disponible"

    # ---------- consultas ----------
    def productos(self) -> list[dict]:
        return [dict(f) for f in self.conn.execute("SELECT * FROM productos ORDER BY nombre")]

    def producto(self, pid: int) -> dict | None:
        fila = self.conn.execute(
            "SELECT * FROM productos WHERE id = ?", (pid,)
        ).fetchone()
        return dict(fila) if fila else None

    def buscar_por_codigo(self, codigo: str) -> dict | None:
        buscado = normalizar_codigo(codigo)
        if not buscado:
            return None
        fila = self.conn.execute(
            "SELECT * FROM productos WHERE codigo = ? COLLATE NOCASE AND codigo <> ''",
            (buscado,),
        ).fetchone()
        if fila:
            return dict(fila)
        clave = buscado.casefold()
        for f in self.conn.execute("SELECT id, codigo FROM productos WHERE codigo <> ''"):
            if normalizar_codigo(f["codigo"]).casefold() == clave:
                return self.producto(f["id"])
        return None

    def categorias(self) -> list[str]:
        consulta = "SELECT DISTINCT categoria FROM productos WHERE categoria <> '' ORDER BY 1"
        return [f[0] for f in self.conn.execute(consulta)]

    def resumen(self) -> dict:
        umbral = self.umbral
        fila = self.conn.execute(
            """SELECT
                   COUNT(*) AS total,
                   COALESCE(SUM(CASE WHEN disponible = 0 OR stock = 0 THEN 1 ELSE 0 END), 0) AS sin,
                   COALESCE(SUM(CASE WHEN stock = 0 THEN 1 ELSE 0 END), 0) AS agotados,
                   COALESCE(SUM(CASE WHEN disponible = 0 AND (stock IS NULL OR stock > 0) THEN 1 ELSE 0 END), 0) AS pausados,
                   COALESCE(SUM(CASE WHEN disponible <> 0 AND stock IS NOT NULL AND stock <> 0
                                      AND stock <= COALESCE(stock_min, ?) THEN 1 ELSE 0 END), 0) AS bajo,
                   COALESCE(SUM(CASE WHEN disponible <> 0
                                      AND (stock IS NULL OR stock > COALESCE(stock_min, ?)) THEN 1 ELSE 0 END), 0) AS ok,
                   COALESCE(SUM(CASE WHEN disponible <> 0 AND stock IS NULL THEN 1 ELSE 0 END), 0) AS sin_conteo,
                   COALESCE(SUM(CASE WHEN stock IS NOT NULL AND stock > 0 THEN stock ELSE 0 END), 0) AS unidades,
                   COALESCE(SUM(precio * COALESCE(stock, 0)), 0.0) AS valor,
                   COALESCE(SUM(CASE WHEN COALESCE(costo, 0) > 0
                                      THEN precio * COALESCE(stock, 0) ELSE 0.0 END), 0.0) AS valor_con_costo,
                   COALESCE(SUM(CASE WHEN COALESCE(costo, 0) > 0
                                      THEN costo * COALESCE(stock, 0) ELSE 0.0 END), 0.0) AS costo,
                   COALESCE(SUM(CASE WHEN COALESCE(costo, 0) > 0 THEN 1 ELSE 0 END), 0) AS con_costo
               FROM productos""",
            (umbral, umbral),
        ).fetchone()
        valor = float(fila["valor"])
        valor_con_costo = float(fila["valor_con_costo"])
        costo = float(fila["costo"])
        return {
            "total": int(fila["total"]),
            "ok": int(fila["ok"]),
            "bajo": int(fila["bajo"]),
            "sin": int(fila["sin"]),
            "agotados": int(fila["agotados"]),
            "pausados": int(fila["pausados"]),
            "sin_conteo": int(fila["sin_conteo"]),
            "unidades": int(fila["unidades"]),
            "valor": valor,
            "valor_con_costo": valor_con_costo,
            "costo": costo,
            "con_costo": int(fila["con_costo"]),
            "ganancia_inventario": valor_con_costo - costo,
        }

    # ---------- proveedores, compras y pedido sugerido ----------
    @staticmethod
    def _limpiar_proveedor(datos: dict) -> dict:
        nombre = _texto(datos.get("nombre"))
        if not nombre:
            raise ValueError("El nombre del proveedor es obligatorio")
        return {
            "nombre": nombre,
            "telefono": _texto(datos.get("telefono")),
            "cuit": _texto(datos.get("cuit")),
            "email": _texto(datos.get("email")),
            "direccion": _texto(datos.get("direccion")),
            "nota": _texto(datos.get("nota")),
            "activo": int(bool(datos.get("activo", 1))),
        }

    def proveedores(self, solo_activos: bool = False) -> list[dict]:
        where = "WHERE activo = 1" if solo_activos else ""
        return [
            dict(f)
            for f in self.conn.execute(
                f"SELECT * FROM proveedores {where} ORDER BY nombre COLLATE NOCASE"
            )
        ]

    def proveedor(self, proveedor_id: int) -> dict | None:
        fila = self.conn.execute(
            "SELECT * FROM proveedores WHERE id = ?", (int(proveedor_id),)
        ).fetchone()
        return dict(fila) if fila else None

    def agregar_proveedor(self, datos: dict) -> int:
        d = self._limpiar_proveedor(datos)
        with self.conn:
            pid = self.conn.execute(
                """INSERT INTO proveedores (nombre, telefono, cuit, email, direccion, nota, activo)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (d["nombre"], d["telefono"], d["cuit"], d["email"], d["direccion"], d["nota"], d["activo"]),
            ).lastrowid
            self._registrar_movimiento(
                None, f"Proveedor: {d['nombre']}", "ajuste", "—", "Alta", "Alta de proveedor"
            )
        return pid

    def actualizar_proveedor(self, proveedor_id: int, datos: dict) -> None:
        actual = self.proveedor(proveedor_id)
        if actual is None:
            raise ValueError("El proveedor ya no existe")
        d = self._limpiar_proveedor({**actual, **datos})
        with self.conn:
            self.conn.execute(
                """UPDATE proveedores
                   SET nombre = ?, telefono = ?, cuit = ?, email = ?,
                       direccion = ?, nota = ?, activo = ?
                   WHERE id = ?""",
                (
                    d["nombre"], d["telefono"], d["cuit"], d["email"],
                    d["direccion"], d["nota"], d["activo"], int(proveedor_id),
                ),
            )

    def eliminar_proveedor(self, proveedor_id: int) -> None:
        actual = self.proveedor(proveedor_id)
        if actual is None:
            return
        with self.conn:
            self.conn.execute(
                "UPDATE productos SET proveedor_id = NULL WHERE proveedor_id = ?",
                (int(proveedor_id),),
            )
            self.conn.execute("DELETE FROM proveedores WHERE id = ?", (int(proveedor_id),))
            self._registrar_movimiento(
                None, f"Proveedor: {actual['nombre']}", "ajuste", "Activo", "Eliminado", "Baja de proveedor"
            )

    def registrar_compra(
        self,
        items: list[dict],
        proveedor_id: int | None = None,
        comprobante: str = "",
        medio_pago: str = "Efectivo",
        nota: str = "",
        descontar_caja: bool = False,
    ) -> dict:
        if not items:
            raise ValueError("Agregá al menos un producto a la compra")
        decimales = self._decimales()
        medio_l = _texto(medio_pago) or "Efectivo"
        comp_l = _texto(comprobante)
        nota_l = _texto(nota)
        ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        with self.conn:
            prov_obj = None
            if proveedor_id is not None:
                prov_obj = self.proveedor(int(proveedor_id))
                if prov_obj is None:
                    raise ValueError("El proveedor seleccionado ya no existe")

            total = 0.0
            lineas = []
            for raw in items:
                pid = _validar_entero_positivo(raw.get("producto_id"), "El producto")
                cant = _validar_entero_positivo(raw.get("cantidad"), "La cantidad")
                costo_raw = 0.0 if raw.get("costo_unitario") in (None, "") else _validar_float(
                    raw.get("costo_unitario"), "El costo unitario"
                )
                costo_u = redondear(costo_raw, decimales)
                p = self.producto(pid)
                if p is None:
                    raise ValueError("Uno de los productos elegidos ya no existe")

                precio_nuevo = None
                if raw.get("precio_nuevo") not in (None, ""):
                    precio_nuevo = redondear(
                        _validar_float(raw.get("precio_nuevo"), "El precio nuevo"), decimales
                    )
                elif raw.get("actualizar_precio") and costo_u > 0 and raw.get("margen_pct") not in (None, ""):
                    margen = _validar_float(raw.get("margen_pct"), "El margen %")
                    precio_nuevo = redondear(costo_u * (1 + margen / 100), decimales)

                sub = redondear(costo_u * cant, decimales)
                total = redondear(total + sub, decimales)
                lineas.append((p, cant, costo_u, sub, precio_nuevo))

            compra_id = self.conn.execute(
                """INSERT INTO compras (fecha, proveedor_id, comprobante, total, medio_pago, nota)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (ahora, int(prov_obj["id"]) if prov_obj else None, comp_l, total, medio_l, nota_l),
            ).lastrowid

            etq_compra = f"Compra #{compra_id}" + (f" ({comp_l})" if comp_l else "")
            for p, cant, costo_u, sub, precio_nuevo in lineas:
                stock_ant = p["stock"]
                stock_nvo = cant if stock_ant is None else (int(stock_ant) + cant)
                cambios: dict = {"stock": stock_nvo}
                if costo_u > 0:
                    cambios["costo"] = costo_u
                if precio_nuevo is not None:
                    cambios["precio"] = precio_nuevo
                if prov_obj is not None and not p.get("proveedor_id"):
                    cambios["proveedor_id"] = int(prov_obj["id"])
                self._aplicar_actualizacion(p["id"], cambios, motivo=etq_compra)
                self.conn.execute(
                    """INSERT INTO compra_items
                       (compra_id, producto_id, nombre, cantidad, costo_unitario, subtotal, precio_nuevo)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (compra_id, p["id"], p["nombre"], cant, costo_u, sub, precio_nuevo),
                )

            if descontar_caja and medio_l == "Efectivo" and total > 0:
                sesion = self.conn.execute(
                    "SELECT id FROM caja_sesiones WHERE estado = 'abierta' ORDER BY id DESC LIMIT 1"
                ).fetchone()
                if sesion is not None:
                    prov_txt = f" — {prov_obj['nombre']}" if prov_obj else ""
                    self.conn.execute(
                        """INSERT INTO caja_movimientos (sesion_id, fecha, tipo, monto, motivo)
                           VALUES (?, ?, 'retiro', ?, ?)""",
                        (int(sesion["id"]), ahora, total, f"{etq_compra}{prov_txt}"),
                    )

        return self.compra_detalle(compra_id)  # type: ignore[return-value]

    def compras(self, limite: int = 200) -> list[dict]:
        sql = """
            SELECT c.*,
                   COALESCE(p.nombre, '') AS proveedor_nombre,
                   COALESCE(SUM(ci.cantidad), 0) AS unidades,
                   COUNT(ci.id) AS renglones
            FROM compras c
            LEFT JOIN proveedores p ON p.id = c.proveedor_id
            LEFT JOIN compra_items ci ON ci.compra_id = c.id
            GROUP BY c.id
            ORDER BY c.id DESC
            LIMIT ?
        """
        return [dict(f) for f in self.conn.execute(sql, (max(1, int(limite)),))]

    def compra_detalle(self, compra_id: int) -> dict | None:
        fila = self.conn.execute(
            """SELECT c.*, COALESCE(p.nombre, '') AS proveedor_nombre,
                      COALESCE(p.telefono, '') AS proveedor_telefono
               FROM compras c
               LEFT JOIN proveedores p ON p.id = c.proveedor_id
               WHERE c.id = ?""",
            (int(compra_id),),
        ).fetchone()
        if not fila:
            return None
        d = dict(fila)
        d["items"] = [
            dict(i)
            for i in self.conn.execute(
                "SELECT * FROM compra_items WHERE compra_id = ? ORDER BY id", (d["id"],),
            )
        ]
        return d

    def pedido_sugerido(self, proveedor_id: int | None = None) -> list[dict]:
        umbral = self.umbral
        params: list = [umbral]
        filtro_prov = ""
        if proveedor_id is not None:
            filtro_prov = "AND p.proveedor_id = ?"
            params.append(int(proveedor_id))
        sql = f"""
            SELECT p.*, COALESCE(pr.nombre, '') AS proveedor_nombre
            FROM productos p
            LEFT JOIN proveedores pr ON pr.id = p.proveedor_id
            WHERE p.disponible = 1
              AND p.stock IS NOT NULL
              AND (p.stock = 0 OR p.stock <= COALESCE(p.stock_min, ?))
              {filtro_prov}
            ORDER BY (CASE WHEN p.stock = 0 THEN 0 ELSE 1 END), p.nombre COLLATE NOCASE
        """
        sugeridos = []
        for f in self.conn.execute(sql, params):
            stk = int(f["stock"])
            minimo = int(f["stock_min"]) if f["stock_min"] is not None else umbral
            objetivo = max(minimo * 2, minimo + 5) if minimo > 0 else 5
            sugeridos.append({
                "id": int(f["id"]),
                "codigo": f["codigo"] or "",
                "nombre": f["nombre"],
                "categoria": f["categoria"] or "",
                "stock": stk,
                "stock_min": minimo,
                "costo": float(f["costo"] or 0),
                "precio": float(f["precio"] or 0),
                "proveedor_id": f["proveedor_id"],
                "proveedor_nombre": f["proveedor_nombre"] or "",
                "cantidad": max(1, objetivo - stk),
            })
        return sugeridos

    # ---------- clientes y cuenta corriente ----------
    @staticmethod
    def _limpiar_cliente(datos: dict, decimales: int) -> dict:
        nombre = _texto(datos.get("nombre"))
        if not nombre:
            raise ValueError("El nombre del cliente es obligatorio")
        raw_lim = datos.get("limite")
        limite = None if raw_lim in (None, "") else redondear(_validar_float(raw_lim, "El límite de crédito"), decimales)
        return {
            "nombre": nombre,
            "telefono": _texto(datos.get("telefono")),
            "documento": _texto(datos.get("documento")),
            "direccion": _texto(datos.get("direccion")),
            "limite": limite,
            "nota": _texto(datos.get("nota")),
            "activo": int(bool(datos.get("activo", 1))),
        }

    def clientes(self, solo_activos: bool = False, con_saldo: bool = False) -> list[dict]:
        clausulas = []
        if solo_activos:
            clausulas.append("activo = 1")
        if con_saldo:
            clausulas.append("saldo > 0")
        where = f"WHERE {' AND '.join(clausulas)}" if clausulas else ""
        return [
            dict(f)
            for f in self.conn.execute(
                f"SELECT * FROM clientes {where} ORDER BY saldo DESC, nombre COLLATE NOCASE"
            )
        ]

    def cliente(self, cliente_id: int) -> dict | None:
        fila = self.conn.execute(
            "SELECT * FROM clientes WHERE id = ?", (int(cliente_id),)
        ).fetchone()
        return dict(fila) if fila else None

    def resumen_clientes(self) -> dict:
        decimales = self._decimales()
        fila = self.conn.execute(
            """SELECT
                   COUNT(*) AS total,
                   COALESCE(SUM(CASE WHEN activo = 1 THEN 1 ELSE 0 END), 0) AS activos,
                   COALESCE(SUM(CASE WHEN saldo > 0 THEN 1 ELSE 0 END), 0) AS con_saldo,
                   COALESCE(SUM(CASE WHEN saldo > 0 THEN saldo ELSE 0 END), 0.0) AS deuda_total
               FROM clientes"""
        ).fetchone()
        return {
            "total": int(fila["total"]),
            "activos": int(fila["activos"]),
            "con_saldo": int(fila["con_saldo"]),
            "deuda_total": redondear(float(fila["deuda_total"]), decimales),
        }

    def agregar_cliente(self, datos: dict) -> int:
        d = self._limpiar_cliente(datos, self._decimales())
        with self.conn:
            cid = self.conn.execute(
                """INSERT INTO clientes (nombre, telefono, documento, direccion, limite, nota, activo)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (d["nombre"], d["telefono"], d["documento"], d["direccion"], d["limite"], d["nota"], d["activo"]),
            ).lastrowid
            self._registrar_movimiento(
                None, f"Cliente: {d['nombre']}", "ajuste", "—", "Alta", "Alta de cliente"
            )
        return cid

    def actualizar_cliente(self, cliente_id: int, datos: dict) -> None:
        actual = self.cliente(cliente_id)
        if actual is None:
            raise ValueError("El cliente ya no existe")
        d = self._limpiar_cliente({**actual, **datos}, self._decimales())
        with self.conn:
            self.conn.execute(
                """UPDATE clientes
                   SET nombre = ?, telefono = ?, documento = ?, direccion = ?,
                       limite = ?, nota = ?, activo = ?
                   WHERE id = ?""",
                (d["nombre"], d["telefono"], d["documento"], d["direccion"],
                 d["limite"], d["nota"], d["activo"], int(cliente_id)),
            )

    def cambiar_cliente_activo(self, cliente_id: int, activo: bool) -> None:
        if self.cliente(cliente_id) is None:
            return
        with self.conn:
            self.conn.execute(
                "UPDATE clientes SET activo = ? WHERE id = ?",
                (int(bool(activo)), int(cliente_id)),
            )

    def eliminar_cliente(self, cliente_id: int) -> None:
        actual = self.cliente(cliente_id)
        if actual is None:
            return
        if float(actual["saldo"] or 0) > 0:
            raise ValueError(
                f"«{actual['nombre']}» tiene un saldo adeudado de {self._fmt_precio(actual['saldo'])}. "
                "Cobralo antes de eliminar o desactivalo."
            )
        with self.conn:
            self.conn.execute("DELETE FROM clientes WHERE id = ?", (int(cliente_id),))
            self._registrar_movimiento(
                None, f"Cliente: {actual['nombre']}", "ajuste", "Activo", "Eliminado", "Baja de cliente"
            )

    def cliente_movimientos(self, cliente_id: int, limite: int = 200) -> list[dict]:
        return [
            dict(f)
            for f in self.conn.execute(
                """SELECT * FROM cliente_movimientos
                   WHERE cliente_id = ? ORDER BY id DESC LIMIT ?""",
                (int(cliente_id), max(1, int(limite))),
            )
        ]

    def cliente_movimiento_detalle(self, mov_id: int) -> dict | None:
        fila = self.conn.execute(
            """SELECT cm.*, c.nombre AS cliente_nombre, c.documento AS cliente_documento,
                      c.telefono AS cliente_telefono
               FROM cliente_movimientos cm
               JOIN clientes c ON c.id = cm.cliente_id
               WHERE cm.id = ?""",
            (int(mov_id),),
        ).fetchone()
        if not fila:
            return None
        d = dict(fila)
        d["concepto"] = (
            "Abono a cuenta corriente"
            if d["tipo"] == "pago"
            else (f"Compra en cuenta corriente (Venta #{d['venta_id']})" if d.get("venta_id") else "Ajuste de cuenta corriente")
        )
        d["saldo_anterior"] = d["saldo_ant"]
        d["saldo_actual"] = d["saldo_nvo"]
        return d

    def registrar_pago_cliente(
        self, cliente_id: int, monto: float, medio_pago: str = "Efectivo", nota: str = ""
    ) -> dict:
        decimales = self._decimales()
        monto_r = redondear(_validar_float(monto, "El importe"), decimales)
        if monto_r <= 0:
            raise ValueError("El importe del cobro debe ser mayor a 0")
        medio_l = _texto(medio_pago) or "Efectivo"
        if medio_l == MEDIO_CTA_CTE:
            raise ValueError("Elegí un medio de cobro real (Efectivo, Transferencia, etc.)")
        nota_l = _texto(nota)
        ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        with self.conn:
            cli = self.cliente(int(cliente_id))
            if cli is None:
                raise ValueError("El cliente ya no existe")
            saldo_ant = redondear(float(cli["saldo"] or 0), decimales)
            if saldo_ant <= 0:
                raise ValueError(f"«{cli['nombre']}» no tiene saldo pendiente")
            if monto_r > saldo_ant + 1e-6:
                raise ValueError(f"El importe supera el saldo adeudado ({self._fmt_precio(saldo_ant)})")
            saldo_nvo = redondear(max(0.0, saldo_ant - monto_r), decimales)
            self.conn.execute("UPDATE clientes SET saldo = ? WHERE id = ?", (saldo_nvo, int(cliente_id)))
            mov_id = self.conn.execute(
                """INSERT INTO cliente_movimientos
                   (cliente_id, fecha, tipo, monto, saldo_ant, saldo_nvo, medio_pago, venta_id, nota)
                   VALUES (?, ?, 'pago', ?, ?, ?, ?, NULL, ?)""",
                (int(cliente_id), ahora, monto_r, saldo_ant, saldo_nvo, medio_l, nota_l),
            ).lastrowid

            if medio_l == "Efectivo":
                sesion = self.conn.execute(
                    "SELECT id FROM caja_sesiones WHERE estado = 'abierta' ORDER BY id DESC LIMIT 1"
                ).fetchone()
                if sesion is not None:
                    self.conn.execute(
                        """INSERT INTO caja_movimientos (sesion_id, fecha, tipo, monto, motivo)
                           VALUES (?, ?, 'ingreso', ?, ?)""",
                        (int(sesion["id"]), ahora, monto_r, f"Cobro Cta. Cte. — {cli['nombre']} (Recibo #{mov_id})"),
                    )

            self._registrar_movimiento(
                None, f"Cta. Cte.: {cli['nombre']}", "ajuste",
                f"Saldo {self._fmt_precio(saldo_ant)}",
                f"Pago {self._fmt_precio(monto_r)} → Saldo {self._fmt_precio(saldo_nvo)}",
                nota_l or f"Cobro ({medio_l})", fecha=ahora,
            )

        return self.cliente_movimiento_detalle(mov_id)  # type: ignore[return-value]

    # ---------- reportes, inicio y exportación ----------
    def ventas_por_rango_dias(self, dias: int = 7) -> list[dict]:
        n = max(1, int(dias))
        decimales = self._decimales()
        hoy = datetime.now().date()
        inicio = hoy - timedelta(days=n - 1)
        fin_excl = (hoy + timedelta(days=1)).isoformat()
        filas = self.conn.execute(
            """SELECT substr(fecha, 1, 10) AS dia, COUNT(*) AS cantidad, COALESCE(SUM(total), 0) AS total
               FROM ventas WHERE anulada = 0 AND fecha >= ? AND fecha < ? GROUP BY dia""",
            (inicio.isoformat(), fin_excl),
        ).fetchall()
        mapa = {f["dia"]: (int(f["cantidad"]), float(f["total"])) for f in filas}
        serie = []
        for i in range(n):
            d = inicio + timedelta(days=i)
            iso = d.isoformat()
            cant, tot = mapa.get(iso, (0, 0.0))
            serie.append({"dia": iso, "etiqueta": d.strftime("%d/%m"), "cantidad": cant, "total": redondear(tot, decimales)})
        return serie

    def mas_vendidos(self, dias: int = 30, limite: int = 10) -> list[dict]:
        decimales = self._decimales()
        params: list = []
        filtro = ""
        if dias and int(dias) > 0:
            desde = (datetime.now().date() - timedelta(days=int(dias) - 1)).isoformat()
            filtro = "AND v.fecha >= ?"
            params.append(desde)
        params.append(max(1, int(limite)))
        sql = f"""
            SELECT MAX(vi.producto_id) AS producto_id, MAX(COALESCE(p.nombre, vi.nombre)) AS nombre,
                   MAX(COALESCE(p.codigo, vi.codigo)) AS codigo, SUM(vi.cantidad) AS unidades, SUM(vi.subtotal) AS total
            FROM venta_items vi JOIN ventas v ON v.id = vi.venta_id LEFT JOIN productos p ON p.id = vi.producto_id
            WHERE v.anulada = 0 {filtro}
            GROUP BY CASE WHEN vi.producto_id IS NOT NULL THEN 'P:' || vi.producto_id ELSE 'N:' || vi.nombre END
            ORDER BY unidades DESC, total DESC LIMIT ?
        """
        return [
            {"producto_id": f["producto_id"], "nombre": f["nombre"], "codigo": f["codigo"] or "",
             "unidades": int(f["unidades"] or 0), "total": redondear(float(f["total"] or 0), decimales)}
            for f in self.conn.execute(sql, params)
        ]

    def sin_movimiento(self, dias: int = 30, limite: int = 15, solo_disponibles: bool = True) -> list[dict]:
        hoy = datetime.now().date()
        corte = (hoy - timedelta(days=max(1, int(dias)))).isoformat()
        filtro_disp = "AND p.disponible = 1" if solo_disponibles else ""
        sql = f"""
            SELECT p.id, p.codigo, p.nombre, p.categoria, p.precio, p.stock, p.disponible, uv.ultima_venta
            FROM productos p
            LEFT JOIN (
                SELECT vi.producto_id, MAX(substr(v.fecha, 1, 10)) AS ultima_venta
                FROM venta_items vi JOIN ventas v ON v.id = vi.venta_id
                WHERE v.anulada = 0 AND vi.producto_id IS NOT NULL GROUP BY vi.producto_id
            ) uv ON uv.producto_id = p.id
            WHERE (uv.ultima_venta IS NULL OR uv.ultima_venta < ?) {filtro_disp}
            ORDER BY (CASE WHEN p.stock IS NULL THEN 1 WHEN p.stock > 0 THEN 0 ELSE 2 END), COALESCE(uv.ultima_venta, ''), p.nombre
            LIMIT ?
        """
        resultado = []
        for f in self.conn.execute(sql, (corte, max(1, int(limite)))):
            ultima = f["ultima_venta"] or ""
            dias_sin = None
            if ultima:
                try:
                    dias_sin = (hoy - datetime.strptime(ultima, "%Y-%m-%d").date()).days
                except ValueError:
                    pass
            resultado.append({
                "id": f["id"], "codigo": f["codigo"] or "", "nombre": f["nombre"],
                "categoria": f["categoria"] or "", "precio": float(f["precio"] or 0),
                "stock": f["stock"], "disponible": bool(f["disponible"]),
                "ultima_venta": ultima, "dias_sin": dias_sin,
            })
        return resultado

    def ventas_para_exportar(self, desde: str = "", hasta: str = "", incluir_anuladas: bool = True) -> list[dict]:
        clausulas, params = _filtro_rango_fecha("v.fecha", desde, hasta)
        if not incluir_anuladas:
            clausulas.append("v.anulada = 0")
        where = f"WHERE {' AND '.join(clausulas)}" if clausulas else ""
        sql = f"""
            SELECT v.*, COALESCE(SUM(vi.cantidad), 0) AS unidades, COUNT(vi.id) AS renglones
            FROM ventas v LEFT JOIN venta_items vi ON vi.venta_id = v.id
            {where} GROUP BY v.id ORDER BY v.id DESC
        """
        return [dict(f) for f in self.conn.execute(sql, params)]

    def venta_items_para_exportar(self, desde: str = "", hasta: str = "", incluir_anuladas: bool = True) -> list[dict]:
        clausulas, params = _filtro_rango_fecha("v.fecha", desde, hasta)
        if not incluir_anuladas:
            clausulas.append("v.anulada = 0")
        where = f"WHERE {' AND '.join(clausulas)}" if clausulas else ""
        sql = f"""
            SELECT vi.venta_id, v.fecha, v.anulada, vi.codigo, vi.nombre, vi.cantidad,
                   vi.precio_unitario, vi.costo_unitario, vi.descuento_promo, vi.promo_etiqueta,
                   vi.subtotal, vi.desconto_stock
            FROM venta_items vi JOIN ventas v ON v.id = vi.venta_id
            {where} ORDER BY vi.venta_id DESC, vi.id ASC
        """
        return [dict(f) for f in self.conn.execute(sql, params)]

    def venta_pagos_para_exportar(self, desde: str = "", hasta: str = "", incluir_anuladas: bool = True) -> list[dict]:
        clausulas, params = _filtro_rango_fecha("v.fecha", desde, hasta)
        if not incluir_anuladas:
            clausulas.append("v.anulada = 0")
        where = f"WHERE {' AND '.join(clausulas)}" if clausulas else ""
        sql = f"""
            SELECT vp.venta_id, v.fecha, v.anulada, vp.medio_pago, vp.monto_base, vp.cuotas,
                   vp.recargo_pct, vp.recargo_monto, vp.monto_total, vp.monto_cuota
            FROM venta_pagos vp JOIN ventas v ON v.id = vp.venta_id
            {where} ORDER BY vp.venta_id DESC, vp.id ASC
        """
        return [dict(f) for f in self.conn.execute(sql, params)]

    def movimientos_para_exportar(self, desde: str = "", hasta: str = "", tipo: str | None = None, producto_id: int | None = None) -> list[dict]:
        clausulas, params = _filtro_rango_fecha("fecha", desde, hasta)
        if tipo:
            clausulas.append("tipo = ?")
            params.append(tipo)
        if producto_id is not None:
            clausulas.append("producto_id = ?")
            params.append(int(producto_id))
        where = f"WHERE {' AND '.join(clausulas)}" if clausulas else ""
        return [dict(f) for f in self.conn.execute(f"SELECT * FROM movimientos {where} ORDER BY id DESC", params)]

    # ---------- promos ----------
    @staticmethod
    def _validar_promo(datos: dict, decimales: int | None = None) -> dict:
        tipo = str(datos.get("tipo") or "").strip()
        if tipo not in TIPOS_PROMO:
            raise ValueError("Tipo de promo inválido")
        c_min = _validar_entero_positivo(datos.get("cantidad_min"), "La cantidad mínima", minimo=2)
        c_paga = p_esp = pct = None
        if tipo == "nxm":
            c_paga = _validar_entero_positivo(datos.get("cantidad_paga"), "Lo que paga el cliente", minimo=1)
            if c_paga >= c_min:
                raise ValueError("En una promo N×M, lo que paga debe ser al menos 1 y menor que lo que lleva")
        elif tipo == "precio_cantidad":
            p_esp_raw = _validar_float(datos.get("precio_especial"), "El precio especial")
            p_esp = redondear(p_esp_raw) if decimales is None else redondear(p_esp_raw, decimales)
        elif tipo == "descuento_cantidad":
            pct = redondear(_validar_float(datos.get("descuento_pct"), "El porcentaje de descuento"), 2)
            if not (0 < pct <= 100):
                raise ValueError("El porcentaje debe ser mayor a 0 y hasta 100")
        return {
            "nombre": _texto(datos.get("nombre")), "tipo": tipo, "cantidad_min": c_min,
            "cantidad_paga": c_paga, "precio_especial": p_esp, "descuento_pct": pct,
            "activa": int(bool(datos.get("activa", 1))),
        }

    def promos(self, producto_id: int | None = None, solo_activas: bool = False) -> list[dict]:
        clausulas, params = [], []
        if producto_id is not None:
            clausulas.append("pr.producto_id = ?")
            params.append(int(producto_id))
        if solo_activas:
            clausulas.append("pr.activa = 1")
        where = f"WHERE {' AND '.join(clausulas)}" if clausulas else ""
        sql = f"""
            SELECT pr.*, p.nombre AS producto_nombre, p.precio AS producto_precio, p.codigo AS producto_codigo
            FROM promos pr JOIN productos p ON p.id = pr.producto_id
            {where} ORDER BY p.nombre, pr.cantidad_min, pr.id
        """
        return [dict(f) for f in self.conn.execute(sql, params)]

    def promos_activas_mapa(self) -> dict[int, list[dict]]:
        mapa: dict[int, list[dict]] = {}
        for pr in self.promos(solo_activas=True):
            mapa.setdefault(pr["producto_id"], []).append(pr)
        return mapa

    def agregar_promo(self, producto_id: int, datos: dict) -> int:
        p = self.producto(int(producto_id))
        if p is None:
            raise ValueError("El producto no existe")
        decimales = self._decimales()
        d = self._validar_promo(datos, decimales=decimales)
        with self.conn:
            pid_promo = self.conn.execute(
                """INSERT INTO promos
                   (producto_id, nombre, tipo, cantidad_min, cantidad_paga, precio_especial, descuento_pct, activa)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (p["id"], d["nombre"], d["tipo"], d["cantidad_min"], d["cantidad_paga"], d["precio_especial"], d["descuento_pct"], d["activa"]),
            ).lastrowid
            tag = etiqueta_promo(d, self.ajuste("moneda"), decimales)
            self._registrar_movimiento(
                p["id"], p["nombre"], "ajuste", "—",
                f"Promo: {d['nombre'] + ' · ' if d['nombre'] else ''}{tag}", "Alta de promo",
            )
        return pid_promo

    def cambiar_promo_activa(self, promo_id: int, activa: bool) -> None:
        with self.conn:
            fila = self.conn.execute(
                "SELECT pr.*, p.nombre AS producto_nombre FROM promos pr JOIN productos p ON p.id = pr.producto_id WHERE pr.id = ?",
                (int(promo_id),),
            ).fetchone()
            if fila is None:
                return
            self.conn.execute("UPDATE promos SET activa = ? WHERE id = ?", (int(bool(activa)), int(promo_id)))
            tag = etiqueta_promo(dict(fila), self.ajuste("moneda"), self._decimales())
            self._registrar_movimiento(
                fila["producto_id"], fila["producto_nombre"], "ajuste",
                f"Promo {tag}: {'Activa' if fila['activa'] else 'Pausada'}",
                f"Promo {tag}: {'Activa' if activa else 'Pausada'}", "Estado de promo",
            )

    def eliminar_promo(self, promo_id: int) -> None:
        with self.conn:
            fila = self.conn.execute(
                "SELECT pr.*, p.nombre AS producto_nombre FROM promos pr JOIN productos p ON p.id = pr.producto_id WHERE pr.id = ?",
                (int(promo_id),),
            ).fetchone()
            if fila is None:
                return
            self.conn.execute("DELETE FROM promos WHERE id = ?", (int(promo_id),))
            tag = etiqueta_promo(dict(fila), self.ajuste("moneda"), self._decimales())
            self._registrar_movimiento(fila["producto_id"], fila["producto_nombre"], "ajuste", f"Promo {tag}", "Eliminada", "Baja de promo")

    # ---------- combos ----------
    def combos(self, solo_activos: bool = False) -> list[dict]:
        where = "WHERE activo = 1" if solo_activos else ""
        filas = [dict(f) for f in self.conn.execute(f"SELECT * FROM combos {where} ORDER BY nombre")]
        if not filas:
            return filas
        mapa_items: dict[int, list[dict]] = {c["id"]: [] for c in filas}
        sql_items = """
            SELECT ci.id, ci.combo_id, ci.producto_id, ci.cantidad,
                   p.nombre, p.codigo, p.precio, p.costo, p.stock, p.disponible
            FROM combo_items ci JOIN productos p ON p.id = ci.producto_id
        """
        if solo_activos:
            sql_items += " JOIN combos c ON c.id = ci.combo_id WHERE c.activo = 1"
        sql_items += " ORDER BY ci.combo_id, p.nombre"
        for it in self.conn.execute(sql_items):
            cid = it["combo_id"]
            if cid in mapa_items:
                d = dict(it)
                d.pop("combo_id", None)
                mapa_items[cid].append(d)
        for c in filas:
            c["items"] = mapa_items[c["id"]]
        return filas

    def combo(self, combo_id: int) -> dict | None:
        fila = self.conn.execute("SELECT * FROM combos WHERE id = ?", (int(combo_id),)).fetchone()
        if not fila:
            return None
        c = dict(fila)
        c["items"] = [
            dict(i)
            for i in self.conn.execute(
                """SELECT ci.id, ci.producto_id, ci.cantidad, p.nombre, p.codigo, p.precio, p.costo, p.stock, p.disponible
                   FROM combo_items ci JOIN productos p ON p.id = ci.producto_id
                   WHERE ci.combo_id = ? ORDER BY p.nombre""",
                (c["id"],),
            )
        ]
        return c

    def buscar_combo_por_codigo(self, codigo: str) -> dict | None:
        buscado = normalizar_codigo(codigo)
        if not buscado:
            return None
        fila = self.conn.execute(
            "SELECT id FROM combos WHERE codigo = ? COLLATE NOCASE AND codigo <> '' AND activo = 1", (buscado,),
        ).fetchone()
        if fila:
            return self.combo(fila["id"])
        clave = buscado.casefold()
        for f in self.conn.execute("SELECT id, codigo FROM combos WHERE codigo <> '' AND activo = 1"):
            if normalizar_codigo(f["codigo"]).casefold() == clave:
                return self.combo(f["id"])
        return None

    @staticmethod
    def stock_disponible_combo(combo: dict) -> tuple[int | None, str]:
        items = combo.get("items") or []
        if not items:
            return (0, "Sin productos")
        max_u: int | None = None
        limitante = ""
        for it in items:
            if not it.get("disponible", 1):
                return (0, f"«{it['nombre']}» no disponible")
            stk = it.get("stock")
            if stk is None:
                continue
            posibles = stk // int(it["cantidad"])
            if max_u is None or posibles < max_u:
                max_u = posibles
                limitante = it["nombre"]
        if max_u == 0 and limitante:
            return (0, f"Sin stock de «{limitante}»")
        return (max_u, limitante)

    def agregar_combo(self, nombre: str, precio: float, items: list[dict], codigo: str = "", activo: bool = True) -> int:
        nombre_l = _texto(nombre)
        codigo_l = normalizar_codigo(codigo)
        if not nombre_l:
            raise ValueError("El nombre del combo es obligatorio")
        if not items:
            raise ValueError("Agregá al menos un producto al combo")
        precio_r = redondear(0.0 if precio in (None, "") else _validar_float(precio, "El precio del combo"), self._decimales())
        with self.conn:
            if codigo_l and self.buscar_por_codigo(codigo_l) is not None:
                raise ValueError("Ese código ya pertenece a un producto individual")
            agrupados: dict[int, int] = {}
            for it in items:
                pid = _validar_entero_positivo(it["producto_id"], "El producto")
                cant = _validar_entero_positivo(it["cantidad"], "La cantidad de cada componente")
                if self.producto(pid) is None:
                    raise ValueError("Uno de los productos elegidos ya no existe")
                agrupados[pid] = agrupados.get(pid, 0) + cant
            try:
                cid = self.conn.execute(
                    "INSERT INTO combos (codigo, nombre, precio, activo) VALUES (?, ?, ?, ?)",
                    (codigo_l, nombre_l, precio_r, int(bool(activo))),
                ).lastrowid
            except sqlite3.IntegrityError:
                raise ValueError("Ya existe un combo con ese código") from None
            for pid, cant in agrupados.items():
                self.conn.execute(
                    "INSERT INTO combo_items (combo_id, producto_id, cantidad) VALUES (?, ?, ?)", (cid, pid, cant),
                )
            self._registrar_movimiento(
                None, f"Combo: {nombre_l}", "ajuste", "—",
                f"Precio {self._fmt_precio(precio_r)} ({len(agrupados)} prod.)", "Alta de combo",
            )
        return cid

    def cambiar_combo_activo(self, combo_id: int, activa: bool) -> None:
        with self.conn:
            if self.conn.execute("SELECT nombre FROM combos WHERE id = ?", (int(combo_id),)).fetchone() is None:
                return
            if activa:
                if self.conn.execute("SELECT 1 FROM combo_items WHERE combo_id = ? LIMIT 1", (int(combo_id),)).fetchone() is None:
                    raise ValueError("No se puede activar un combo que se quedó sin productos")
            self.conn.execute("UPDATE combos SET activo = ? WHERE id = ?", (int(bool(activa)), int(combo_id)))

    def eliminar_combo(self, combo_id: int) -> None:
        with self.conn:
            fila = self.conn.execute("SELECT nombre, precio FROM combos WHERE id = ?", (int(combo_id),)).fetchone()
            if fila is None:
                return
            self.conn.execute("DELETE FROM combo_items WHERE combo_id = ?", (int(combo_id),))
            self.conn.execute("DELETE FROM combos WHERE id = ?", (int(combo_id),))
            self._registrar_movimiento(None, f"Combo: {fila['nombre']}", "ajuste", self._fmt_precio(fila["precio"]), "Eliminado", "Baja de combo")

    # ---------- historial ----------
    def _registrar_movimiento(self, producto_id, producto_nombre, tipo, valor_anterior="", valor_nuevo="", motivo="", fecha=None) -> int:
        tipo_limpio = tipo if tipo in TIPOS_MOVIMIENTO else "ajuste"
        momento = fecha or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return self.conn.execute(
            """INSERT INTO movimientos (fecha, producto_id, producto_nombre, tipo, valor_anterior, valor_nuevo, motivo)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (momento, producto_id, _texto(producto_nombre), tipo_limpio, _texto(valor_anterior), _texto(valor_nuevo), _texto(motivo)),
        ).lastrowid

    def registrar_movimiento(self, producto_id, producto_nombre, tipo, valor_anterior="", valor_nuevo="", motivo="") -> int:
        with self.conn:
            return self._registrar_movimiento(producto_id, producto_nombre, tipo, valor_anterior, valor_nuevo, motivo)

    def movimientos(self, producto_id=None, tipo=None, texto="", limite=500) -> list[dict]:
        limite_ok = max(1, int(limite))
        clausulas, params = [], []
        if producto_id is not None:
            clausulas.append("producto_id = ?")
            params.append(producto_id)
        if tipo:
            clausulas.append("tipo = ?")
            params.append(tipo)
        where = f"WHERE {' AND '.join(clausulas)}" if clausulas else ""
        sql = f"SELECT * FROM movimientos {where} ORDER BY id DESC"
        if not texto.strip():
            sql += " LIMIT ?"
            params.append(limite_ok)
            return [dict(f) for f in self.conn.execute(sql, params)]
        tokens = normalizar(texto).split()
        filas = []
        with closing(self.conn.execute(sql, params)) as cur:
            for f in cur:
                fecha_raw = f["fecha"] or ""
                fecha_vis = f"{fecha_raw[8:10]}/{fecha_raw[5:7]}/{fecha_raw[0:4]}" if (len(fecha_raw) >= 10 and fecha_raw[4] == "-" and fecha_raw[7] == "-") else ""
                blob = normalizar(f"{f['producto_nombre']} {f['tipo']} {f['valor_anterior']} {f['valor_nuevo']} {f['motivo']} {fecha_raw} {fecha_vis}")
                if all(t in blob for t in tokens):
                    filas.append(dict(f))
                    if len(filas) >= limite_ok:
                        break
        return filas

    def productos_en_movimientos(self) -> list[dict]:
        existentes = {p["id"]: p["nombre"] for p in self.productos()}
        filas = self.conn.execute(
            "SELECT producto_id, producto_nombre, MAX(id) AS ultimo FROM movimientos WHERE producto_id IS NOT NULL GROUP BY producto_id"
        ).fetchall()
        return sorted(
            [{"id": f["producto_id"], "nombre": existentes[f["producto_id"]] if f["producto_id"] in existentes else f["producto_nombre"], "activo": f["producto_id"] in existentes} for f in filas],
            key=lambda x: normalizar(x["nombre"]),
        )

    # ---------- arqueo Z ----------
    def _resumen_sesion_raw(self, sesion: dict) -> dict:
        decimales = self._decimales()
        sid = int(sesion["id"])
        fecha_ap = sesion["fecha_apertura"]
        fecha_ci = sesion.get("fecha_cierre") or ""
        cerrada = sesion.get("estado") == "cerrada"
        if cerrada and fecha_ci:
            filtro_v, params_v = "v.anulada = 0 AND v.fecha >= ? AND v.fecha <= ?", (fecha_ap, fecha_ci)
        else:
            filtro_v, params_v = "v.anulada = 0 AND v.fecha >= ?", (fecha_ap,)
        pagos = self.conn.execute(
            f"""SELECT vp.medio_pago, COUNT(DISTINCT vp.venta_id) AS cantidad, COALESCE(SUM(vp.monto_total), 0.0) AS total
                FROM venta_pagos vp JOIN ventas v ON v.id = vp.venta_id WHERE {filtro_v} GROUP BY vp.medio_pago""",
            params_v,
        ).fetchall()
        por_medio = {pg["medio_pago"]: {"cantidad": int(pg["cantidad"]), "total": redondear(float(pg["total"]), decimales)} for pg in pagos}
        movimientos = [dict(f) for f in self.conn.execute("SELECT * FROM caja_movimientos WHERE sesion_id = ? ORDER BY id DESC", (sid,))]
        try:
            denoms = json.loads(sesion.get("denominaciones") or "[]")
            if not isinstance(denoms, list):
                denoms = []
        except (TypeError, ValueError):
            denoms = []
        monto_inicial = redondear(float(sesion.get("monto_inicial") or 0), decimales)
        if cerrada:
            ventas_ef = redondear(float(sesion.get("ventas_efectivo") or 0), decimales)
            ingresos = redondear(float(sesion.get("ingresos_efectivo") or 0), decimales)
            retiros = redondear(float(sesion.get("retiros_efectivo") or 0), decimales)
            esperado = redondear(float(sesion.get("efectivo_esperado") or 0), decimales)
            contado = redondear(float(sesion.get("efectivo_contado") or 0), decimales)
            diferencia = redondear(float(sesion.get("diferencia") or 0), decimales)
            total_ventas = redondear(float(sesion.get("total_ventas") or 0), decimales)
            cant_ventas = int(sesion.get("cantidad_ventas") or 0)
        else:
            ventas_ef = por_medio.get("Efectivo", {}).get("total", 0.0)
            ingresos = redondear(sum(float(m["monto"]) for m in movimientos if m["tipo"] == "ingreso"), decimales)
            retiros = redondear(sum(float(m["monto"]) for m in movimientos if m["tipo"] == "retiro"), decimales)
            esperado = redondear(monto_inicial + ventas_ef + ingresos - retiros, decimales)
            contado = diferencia = 0.0
            tot_row = self.conn.execute(f"SELECT COUNT(*) AS cant, COALESCE(SUM(v.total), 0.0) AS tot FROM ventas v WHERE {filtro_v}", params_v).fetchone()
            cant_ventas, total_ventas = int(tot_row["cant"]), redondear(float(tot_row["tot"]), decimales)
        return {
            **sesion, "monto_inicial": monto_inicial, "ventas_efectivo": ventas_ef,
            "ingresos_efectivo": ingresos, "retiros_efectivo": retiros,
            "efectivo_esperado": esperado, "efectivo_contado": contado,
            "diferencia": diferencia, "total_ventas": total_ventas,
            "cantidad_ventas": cant_ventas, "por_medio": por_medio,
            "movimientos": movimientos, "denominaciones": denoms,
        }

    def caja_abierta(self) -> dict | None:
        fila = self.conn.execute("SELECT * FROM caja_sesiones WHERE estado = 'abierta' ORDER BY id DESC LIMIT 1").fetchone()
        return self._resumen_sesion_raw(dict(fila)) if fila else None

    def abrir_caja(self, monto_inicial: float = 0.0, observaciones: str = "") -> dict:
        decimales = self._decimales()
        monto_r = redondear(0.0 if monto_inicial in (None, "") else _validar_float(monto_inicial, "El fondo inicial"), decimales)
        obs = _texto(observaciones)
        ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self.conn:
            if self.conn.execute("SELECT id FROM caja_sesiones WHERE estado = 'abierta' LIMIT 1").fetchone() is not None:
                raise ValueError("Ya hay una caja abierta. Cerrala antes de abrir una nueva.")
            sid = self.conn.execute(
                "INSERT INTO caja_sesiones (fecha_apertura, monto_inicial, observaciones, estado) VALUES (?, ?, ?, 'abierta')",
                (ahora, monto_r, obs),
            ).lastrowid
            self._registrar_movimiento(None, f"Caja #{sid}", "ajuste", "—", f"Apertura {self._fmt_precio(monto_r)}", obs or "Apertura de caja", fecha=ahora)
        return self.arqueo_detalle(sid)  # type: ignore[return-value]

    def registrar_movimiento_caja(self, tipo: str, monto: float, motivo: str = "") -> dict:
        tipo_l = str(tipo or "").strip().lower()
        if tipo_l not in TIPOS_CAJA_MOVIMIENTO:
            raise ValueError("Tipo de movimiento de caja inválido")
        decimales = self._decimales()
        monto_r = redondear(_validar_float(monto, "El importe"), decimales)
        if monto_r <= 0:
            raise ValueError("El importe debe ser mayor a 0")
        motivo_l = _texto(motivo)
        if not motivo_l:
            raise ValueError("Indicá el motivo del movimiento de caja")
        ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self.conn:
            fila = self.conn.execute("SELECT id FROM caja_sesiones WHERE estado = 'abierta' ORDER BY id DESC LIMIT 1").fetchone()
            if fila is None:
                raise ValueError("Abrí la caja antes de registrar un ingreso o retiro")
            sid = int(fila["id"])
            self.conn.execute("INSERT INTO caja_movimientos (sesion_id, fecha, tipo, monto, motivo) VALUES (?, ?, ?, ?, ?)", (sid, ahora, tipo_l, monto_r, motivo_l))
            etq = "Ingreso" if tipo_l == "ingreso" else "Retiro"
            signo = "+" if tipo_l == "ingreso" else "−"
            self._registrar_movimiento(None, f"Caja #{sid}", "ajuste", etq, f"{signo}{self._fmt_precio(monto_r)}", motivo_l, fecha=ahora)
        return self.arqueo_detalle(sid)  # type: ignore[return-value]

    def cerrar_caja(self, efectivo_contado=None, denominaciones=None, observaciones="") -> dict:
        decimales = self._decimales()
        denoms_limpias = []
        suma_denoms = 0.0
        if denominaciones:
            for d in denominaciones:
                val = redondear(_validar_float(d.get("valor"), "La denominación"), decimales)
                cant = _validar_entero_positivo(d.get("cantidad") or 0, "La cantidad", minimo=0)
                if val > 0 and cant > 0:
                    sub = redondear(val * cant, decimales)
                    denoms_limpias.append({"valor": val, "cantidad": cant, "subtotal": sub})
                    suma_denoms = redondear(suma_denoms + sub, decimales)
            denoms_limpias.sort(key=lambda x: x["valor"], reverse=True)
        if efectivo_contado is None:
            if not denominaciones:
                raise ValueError("Ingresá el efectivo contado o completá el conteo de billetes")
            contado_r = suma_denoms
        else:
            contado_r = redondear(_validar_float(efectivo_contado, "El efectivo contado"), decimales)
        ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        obs_cierre = _texto(observaciones)
        with self.conn:
            fila = self.conn.execute("SELECT * FROM caja_sesiones WHERE estado = 'abierta' ORDER BY id DESC LIMIT 1").fetchone()
            if fila is None:
                raise ValueError("No hay ninguna caja abierta para cerrar")
            sesion = dict(fila)
            res = self._resumen_sesion_raw(sesion)
            esperado = res["efectivo_esperado"]
            diferencia = redondear(contado_r - esperado, decimales)
            obs_final = obs_cierre or sesion.get("observaciones") or ""
            sid = int(sesion["id"])
            self.conn.execute(
                """UPDATE caja_sesiones SET fecha_cierre=?, ventas_efectivo=?, ingresos_efectivo=?, retiros_efectivo=?,
                   efectivo_esperado=?, efectivo_contado=?, diferencia=?, total_ventas=?, cantidad_ventas=?,
                   denominaciones=?, observaciones=?, estado='cerrada' WHERE id=?""",
                (ahora, res["ventas_efectivo"], res["ingresos_efectivo"], res["retiros_efectivo"],
                 esperado, contado_r, diferencia, res["total_ventas"], res["cantidad_ventas"],
                 json.dumps(denoms_limpias, ensure_ascii=False), obs_final, sid),
            )
            self._registrar_movimiento(
                None, f"Arqueo Z #{sid}", "ajuste",
                f"Esperado {self._fmt_precio(esperado)}",
                f"Contado {self._fmt_precio(contado_r)} (Dif. {self._fmt_precio(diferencia)})",
                obs_final or "Cierre de caja (Arqueo Z)", fecha=ahora,
            )
        return self.arqueo_detalle(sid)  # type: ignore[return-value]

    def arqueos(self, limite: int = 100) -> list[dict]:
        filas = self.conn.execute("SELECT * FROM caja_sesiones ORDER BY id DESC LIMIT ?", (max(1, int(limite)),)).fetchall()
        return [self._resumen_sesion_raw(dict(f)) if f["estado"] == "abierta" else dict(f) for f in filas]

    def arqueo_detalle(self, sesion_id: int) -> dict | None:
        fila = self.conn.execute("SELECT * FROM caja_sesiones WHERE id = ?", (int(sesion_id),)).fetchone()
        return self._resumen_sesion_raw(dict(fila)) if fila else None

    # ---------- caja / ventas ----------
    def ultima_venta_id(self) -> int | None:
        fila = self.conn.execute("SELECT id FROM ventas ORDER BY id DESC LIMIT 1").fetchone()
        return int(fila["id"]) if fila else None

    def guardar_venta_espera(self, items, combos=None, descuento_tipo="pct", descuento_valor=0.0, nota="", etiqueta="", total=0.0, medio_pago="Efectivo") -> int:
        if not items and not combos:
            raise ValueError("El carrito está vacío")
        decimales = self._decimales()
        desc_tipo = "monto" if descuento_tipo == "monto" else "pct"
        desc_val = 0.0 if descuento_valor in (None, "") else _validar_float(descuento_valor, "El descuento")
        total_val = redondear(0.0 if total in (None, "") else _validar_float(total, "El total"), decimales)
        items_limpios, unidades, nombres_resumen = [], 0, []
        for it in items or []:
            pid = _validar_entero_positivo(it["producto_id"], "El producto")
            cant = _validar_entero_positivo(it["cantidad"], "La cantidad")
            nom = _texto(it.get("nombre")) or f"Producto #{pid}"
            items_limpios.append({"producto_id": pid, "cantidad": cant, "nombre": nom})
            unidades += cant
            if len(nombres_resumen) < 3:
                nombres_resumen.append(f"{cant}× {nom}")
        combos_limpios = []
        for cb in combos or []:
            cid = _validar_entero_positivo(cb.get("combo_id") or cb.get("id"), "El combo")
            cant = _validar_entero_positivo(cb["cantidad"], "La cantidad del combo")
            nom = _texto(cb.get("nombre")) or f"Combo #{cid}"
            combos_limpios.append({"combo_id": cid, "cantidad": cant, "nombre": nom})
            unidades += cant
            if len(nombres_resumen) < 3:
                nombres_resumen.append(f"{cant}× {nom}")
        nota_l = _texto(nota)
        etiqueta_l = _texto(etiqueta) or nota_l or ", ".join(nombres_resumen)
        fecha = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        payload = json.dumps({"items": items_limpios, "combos": combos_limpios, "descuento_tipo": desc_tipo,
                              "descuento_valor": desc_val, "medio_pago": _texto(medio_pago) or "Efectivo", "nota": nota_l}, ensure_ascii=False)
        with self.conn:
            return self.conn.execute(
                "INSERT INTO ventas_espera (fecha, etiqueta, nota, total, unidades, payload) VALUES (?, ?, ?, ?, ?, ?)",
                (fecha, etiqueta_l, nota_l, total_val, unidades, payload),
            ).lastrowid

    def ventas_espera(self) -> list[dict]:
        resultado = []
        for f in self.conn.execute("SELECT * FROM ventas_espera ORDER BY id DESC").fetchall():
            d = dict(f)
            try:
                datos = json.loads(d.get("payload") or "{}")
            except (TypeError, ValueError):
                datos = {}
            d["items"] = datos.get("items") or []
            d["combos"] = datos.get("combos") or []
            d["descuento_tipo"] = datos.get("descuento_tipo") or "pct"
            d["descuento_valor"] = datos.get("descuento_valor") or 0.0
            d["medio_pago"] = datos.get("medio_pago") or "Efectivo"
            resultado.append(d)
        return resultado

    def obtener_venta_espera(self, espera_id: int) -> dict | None:
        fila = self.conn.execute("SELECT * FROM ventas_espera WHERE id = ?", (int(espera_id),)).fetchone()
        if not fila:
            return None
        d = dict(fila)
        try:
            datos = json.loads(d.get("payload") or "{}")
        except (TypeError, ValueError):
            datos = {}
        d["items"] = datos.get("items") or []
        d["combos"] = datos.get("combos") or []
        d["descuento_tipo"] = datos.get("descuento_tipo") or "pct"
        d["descuento_valor"] = datos.get("descuento_valor") or 0.0
        d["medio_pago"] = datos.get("medio_pago") or "Efectivo"
        if not d.get("nota"):
            d["nota"] = datos.get("nota") or ""
        return d

    def eliminar_venta_espera(self, espera_id: int) -> bool:
        with self.conn:
            return self.conn.execute("DELETE FROM ventas_espera WHERE id = ?", (int(espera_id),)).rowcount > 0

    def cantidad_ventas_espera(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM ventas_espera").fetchone()[0])

    def registrar_venta(
        self, items, medio_pago="Efectivo", descuento_tipo="pct", descuento_valor=0.0,
        recargo_pct=0.0, cuotas=1, pagado=None, nota="", pagos=None, combos=None, cliente_id=None,
    ) -> dict:
        if not items and not combos:
            raise ValueError("El carrito está vacío")
        simbolo = self.ajuste("moneda")
        decimales = self._decimales()
        if descuento_tipo not in ("pct", "monto"):
            raise ValueError("Tipo de descuento inválido")
        desc_val = 0.0 if descuento_valor in (None, "") else _validar_float(descuento_valor, "El descuento")
        agrupados: dict[int, int] = {}
        for item in items:
            pid = _validar_entero_positivo(item["producto_id"], "El producto")
            cant = _validar_entero_positivo(item["cantidad"], "La cantidad")
            agrupados[pid] = agrupados.get(pid, 0) + cant

        with self.conn:
            combos_agrup: dict[int, int] = {}
            for cb in combos or []:
                cid = _validar_entero_positivo(cb["combo_id"], "El combo")
                ccant = _validar_entero_positivo(cb["cantidad"], "La cantidad del combo")
                combos_agrup[cid] = combos_agrup.get(cid, 0) + ccant
            requerido_stock: dict[int, int] = dict(agrupados)
            combos_info = []
            for cid, ccant in combos_agrup.items():
                c_obj = self.combo(cid)
                if c_obj is None:
                    raise ValueError("Uno de los combos del carrito ya no existe")
                if not c_obj["activo"] or not c_obj["items"]:
                    raise ValueError(f"El combo «{c_obj['nombre']}» no está activo")
                for ci in c_obj["items"]:
                    requerido_stock[ci["producto_id"]] = requerido_stock.get(ci["producto_id"], 0) + ci["cantidad"] * ccant
                combos_info.append((c_obj, ccant))
            productos_cache: dict[int, dict] = {}
            for pid_req, cant_req in requerido_stock.items():
                act_req = self.producto(pid_req)
                if act_req is None:
                    raise ValueError("Uno de los productos del carrito ya no existe")
                if not act_req["disponible"]:
                    raise ValueError(f"«{act_req['nombre']}» no está disponible")
                if act_req["stock"] is not None and cant_req > act_req["stock"]:
                    raise ValueError(f"Stock insuficiente para «{act_req['nombre']}» (disponible: {act_req['stock']}, necesario: {cant_req})")
                productos_cache[pid_req] = act_req
            promos_por_prod: dict[int, list[dict]] = {}
            if agrupados:
                ids = list(agrupados.keys())
                marcas = ",".join("?" * len(ids))
                for pr_fila in self.conn.execute(
                    f"SELECT * FROM promos WHERE activa = 1 AND producto_id IN ({marcas}) ORDER BY producto_id, cantidad_min, id", ids
                ):
                    promos_por_prod.setdefault(pr_fila["producto_id"], []).append(dict(pr_fila))

            lineas = []
            subtotal = descuento_promos = 0.0
            for pid, cant in agrupados.items():
                actual = productos_cache[pid]
                precio_u = redondear(actual["precio"], decimales)
                costo_u = redondear(actual.get("costo") or 0, decimales)
                res_pr = calcular_linea_promo(precio_u, cant, promos_por_prod.get(pid, []), decimales, simbolo)
                descuento_promos = redondear(descuento_promos + res_pr["descuento_promo"], decimales)
                subtotal = redondear(subtotal + res_pr["subtotal_final"], decimales)
                lineas.append((actual, cant, precio_u, costo_u, res_pr["descuento_promo"], res_pr["promo_etiqueta"], res_pr["subtotal_final"]))

            lineas_combo = []
            for c_obj, ccant in combos_info:
                precio_c = redondear(c_obj["precio"], decimales)
                lista_c = sum(redondear(ci["precio"], decimales) * ci["cantidad"] for ci in c_obj["items"])
                todos_con_costo = all((ci.get("costo") or 0) > 0 for ci in c_obj["items"])
                costo_c = redondear(sum((ci.get("costo") or 0) * ci["cantidad"] for ci in c_obj["items"]), decimales) if todos_con_costo else 0.0
                sub_c = redondear(precio_c * ccant, decimales)
                ahorro_c = redondear(max(0.0, lista_c * ccant - sub_c), decimales)
                detalle_c = ", ".join(f"{ci['cantidad']}×{ci['nombre']}" for ci in c_obj["items"])
                subtotal = redondear(subtotal + sub_c, decimales)
                descuento_promos = redondear(descuento_promos + ahorro_c, decimales)
                lineas_combo.append((c_obj, ccant, precio_c, costo_c, ahorro_c, detalle_c, sub_c))

            if descuento_tipo == "pct":
                if desc_val > 100:
                    raise ValueError("El descuento no puede superar el 100 %")
                descuento_pct = redondear(desc_val, 2)
                descuento_monto = redondear(subtotal * desc_val / 100, decimales)
            else:
                if desc_val > subtotal:
                    raise ValueError("El descuento no puede superar el subtotal")
                descuento_monto = redondear(desc_val, decimales)
                descuento_pct = redondear((descuento_monto / subtotal) * 100, 2) if subtotal > 0 else 0.0
            base = redondear(max(0.0, subtotal - descuento_monto), decimales)

            if pagos is None:
                medio_ind = _texto(medio_pago) or "Efectivo"
                rec_ind = 0.0 if recargo_pct in (None, "") else _validar_float(recargo_pct, "El recargo")
                cuotas_ind = _validar_entero_positivo(1 if cuotas in (None, "") else cuotas, "Las cuotas") if medio_ind == "Crédito" else 1
                legs_entrada = [{"medio_pago": medio_ind, "monto_base": base, "cuotas": cuotas_ind, "recargo_pct": rec_ind if medio_ind == "Crédito" else 0.0}]
            else:
                if not pagos:
                    raise ValueError("Agregá al menos un medio de pago")
                legs_entrada = list(pagos)

            legs, suma_base, recargo_total, total = [], 0.0, 0.0, 0.0
            for raw in legs_entrada:
                m_pago = _texto(raw.get("medio_pago")) or "Efectivo"
                m_base = redondear(0.0 if raw.get("monto_base") in (None, "") else _validar_float(raw.get("monto_base"), "El monto del pago"), decimales)
                r_pct = (0.0 if raw.get("recargo_pct") in (None, "") else _validar_float(raw.get("recargo_pct"), "El recargo")) if m_pago == "Crédito" else 0.0
                c_n = _validar_entero_positivo(1 if raw.get("cuotas") in (None, "") else raw.get("cuotas"), "Las cuotas") if m_pago == "Crédito" else 1
                if base > 0 and m_base == 0:
                    raise ValueError("Cada medio de pago debe tener un monto mayor a 0")
                r_monto = redondear(m_base * r_pct / 100, decimales)
                m_total = redondear(m_base + r_monto, decimales)
                m_cuota = redondear(m_total / c_n, decimales)
                suma_base = redondear(suma_base + m_base, decimales)
                recargo_total = redondear(recargo_total + r_monto, decimales)
                total = redondear(total + m_total, decimales)
                legs.append({"medio_pago": m_pago, "monto_base": m_base, "cuotas": c_n, "recargo_pct": redondear(r_pct, 2),
                             "recargo_monto": r_monto, "monto_total": m_total, "monto_cuota": m_cuota})
            if abs(suma_base - base) > 1e-6:
                raise ValueError(f"La suma de los pagos ({self._fmt_precio(suma_base)}) debe coincidir con el importe a cubrir ({self._fmt_precio(base)})")

            monto_cc = redondear(sum(lg["monto_total"] for lg in legs if lg["medio_pago"] == MEDIO_CTA_CTE), decimales)
            cli_cc = None
            if monto_cc > 0:
                if cliente_id is None:
                    raise ValueError("Seleccioná un cliente para cobrar en Cuenta Corriente")
                cli_cc = self.cliente(int(cliente_id))
                if cli_cc is None:
                    raise ValueError("El cliente seleccionado ya no existe")
                if not cli_cc["activo"]:
                    raise ValueError(f"El cliente «{cli_cc['nombre']}» está inactivo")
                saldo_act = redondear(float(cli_cc["saldo"] or 0), decimales)
                if cli_cc["limite"] is not None:
                    lim = redondear(float(cli_cc["limite"]), decimales)
                    if redondear(saldo_act + monto_cc, decimales) > lim:
                        disp = redondear(max(0.0, lim - saldo_act), decimales)
                        raise ValueError(f"Supera el límite de crédito de «{cli_cc['nombre']}» (límite: {self._fmt_precio(lim)}, disponible: {self._fmt_precio(disp)})")
            elif cliente_id is not None:
                cli_cc = self.cliente(int(cliente_id))

            unicos = []
            for lg in legs:
                if lg["medio_pago"] not in unicos:
                    unicos.append(lg["medio_pago"])
            medio_resumen = unicos[0] if len(unicos) == 1 else f"Mixto ({' + '.join(unicos)})"
            if len(legs) == 1:
                cuotas_resumen, monto_cuota_resumen, rec_pct_resumen = legs[0]["cuotas"], legs[0]["monto_cuota"], legs[0]["recargo_pct"]
            else:
                cuotas_resumen, monto_cuota_resumen = 1, total
                rec_pct_resumen = redondear((recargo_total / base) * 100, 2) if base > 0 else 0.0

            efectivo_base = redondear(sum(lg["monto_base"] for lg in legs if lg["medio_pago"] == "Efectivo"), decimales)
            if efectivo_base > 0 and pagado is not None:
                efectivo_rec = redondear(_validar_float(pagado, "El monto recibido en efectivo"), decimales)
                if efectivo_rec < efectivo_base:
                    raise ValueError("El monto recibido no cubre la parte a pagar en efectivo")
                vuelto = redondear(max(0.0, efectivo_rec - efectivo_base), decimales)
                pagado_val = redondear(total + vuelto, decimales)
            else:
                pagado_val, vuelto = total, 0.0

            fecha = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            venta_id = self.conn.execute(
                """INSERT INTO ventas (fecha, subtotal, descuento_promos, descuento_pct, descuento_monto, recargo_pct,
                   recargo_monto, total, medio_pago, cuotas, monto_cuota, pagado, vuelto, nota, cliente_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (fecha, subtotal, descuento_promos, descuento_pct, descuento_monto, rec_pct_resumen,
                 recargo_total, total, medio_resumen, cuotas_resumen, monto_cuota_resumen, pagado_val, vuelto,
                 _texto(nota), int(cli_cc["id"]) if cli_cc is not None else None),
            ).lastrowid

            for lg in legs:
                self.conn.execute(
                    """INSERT INTO venta_pagos (venta_id, medio_pago, monto_base, cuotas, recargo_pct, recargo_monto, monto_total, monto_cuota)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (venta_id, lg["medio_pago"], lg["monto_base"], lg["cuotas"], lg["recargo_pct"], lg["recargo_monto"], lg["monto_total"], lg["monto_cuota"]),
                )

            if monto_cc > 0 and cli_cc is not None:
                saldo_ant = redondear(float(cli_cc["saldo"] or 0), decimales)
                saldo_nvo = redondear(saldo_ant + monto_cc, decimales)
                self.conn.execute("UPDATE clientes SET saldo = ? WHERE id = ?", (saldo_nvo, int(cli_cc["id"])))
                self.conn.execute(
                    """INSERT INTO cliente_movimientos (cliente_id, fecha, tipo, monto, saldo_ant, saldo_nvo, medio_pago, venta_id, nota)
                       VALUES (?, ?, 'compra', ?, ?, ?, ?, ?, ?)""",
                    (int(cli_cc["id"]), fecha, monto_cc, saldo_ant, saldo_nvo, MEDIO_CTA_CTE, venta_id, _texto(nota) or f"Venta #{venta_id}"),
                )

            for actual, cant, precio_u, costo_u, desc_pr, tag_pr, linea_sub in lineas:
                desconto = 1 if actual["stock"] is not None else 0
                self.conn.execute(
                    """INSERT INTO venta_items (venta_id, producto_id, codigo, nombre, precio_unitario, costo_unitario, cantidad, descuento_promo, promo_etiqueta, subtotal, desconto_stock)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (venta_id, actual["id"], actual["codigo"], actual["nombre"], precio_u, costo_u, cant, desc_pr, tag_pr, linea_sub, desconto),
                )
                if desconto:
                    stock_prev = actual["stock"]
                    nuevo_stock = stock_prev - cant
                    self.conn.execute("UPDATE productos SET stock = ?, es_ejemplo = 0 WHERE id = ?", (nuevo_stock, actual["id"]))
                    actual["stock"] = nuevo_stock
                    self._registrar_movimiento(actual["id"], actual["nombre"], "stock", str(stock_prev), str(nuevo_stock), f"Venta #{venta_id} (-{cant})", fecha=fecha)

            for c_obj, ccant, precio_c, costo_c, ahorro_c, detalle_c, sub_c in lineas_combo:
                self.conn.execute(
                    """INSERT INTO venta_items (venta_id, producto_id, codigo, nombre, precio_unitario, costo_unitario, cantidad, descuento_promo, promo_etiqueta, subtotal, desconto_stock)
                       VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, 0)""",
                    (venta_id, c_obj["codigo"], f"[Combo] {c_obj['nombre']}", precio_c, costo_c, ccant, ahorro_c, f"Pack: {detalle_c}", sub_c),
                )
                for ci in c_obj["items"]:
                    actual_c = productos_cache[ci["producto_id"]]
                    if actual_c["stock"] is not None:
                        desc_u = ci["cantidad"] * ccant
                        stock_prev_c = actual_c["stock"]
                        nuevo_stk = stock_prev_c - desc_u
                        self.conn.execute("UPDATE productos SET stock = ?, es_ejemplo = 0 WHERE id = ?", (nuevo_stk, actual_c["id"]))
                        actual_c["stock"] = nuevo_stk
                        self.conn.execute("INSERT INTO venta_combo_stock (venta_id, producto_id, cantidad) VALUES (?, ?, ?)", (venta_id, actual_c["id"], desc_u))
                        self._registrar_movimiento(actual_c["id"], actual_c["nombre"], "stock", str(stock_prev_c), str(nuevo_stk), f"Venta #{venta_id} · Combo «{c_obj['nombre']}» (-{desc_u})", fecha=fecha)

        return self.venta_detalle(venta_id)

    def ventas(self, desde="", hasta="", incluir_anuladas=True, limite=300) -> list[dict]:
        clausulas, params = _filtro_rango_fecha("v.fecha", desde, hasta)
        if not incluir_anuladas:
            clausulas.append("v.anulada = 0")
        where = f"WHERE {' AND '.join(clausulas)}" if clausulas else ""
        sql = f"""
            SELECT v.*, COALESCE(SUM(vi.cantidad), 0) AS unidades, COUNT(vi.id) AS renglones
            FROM ventas v LEFT JOIN venta_items vi ON vi.venta_id = v.id
            {where} GROUP BY v.id ORDER BY v.id DESC LIMIT ?
        """
        params.append(max(1, int(limite)))
        return [dict(f) for f in self.conn.execute(sql, params)]

    def venta_detalle(self, venta_id: int) -> dict | None:
        fila = self.conn.execute("SELECT * FROM ventas WHERE id = ?", (venta_id,)).fetchone()
        if not fila:
            return None
        datos = dict(fila)
        if datos.get("cliente_id"):
            cli_f = self.conn.execute("SELECT nombre FROM clientes WHERE id = ?", (int(datos["cliente_id"]),)).fetchone()
            datos["cliente_nombre"] = cli_f["nombre"] if cli_f else ""
        else:
            datos["cliente_nombre"] = ""
        dev_por_item = {
            int(r["venta_item_id"]): int(r["cant_dev"] or 0)
            for r in self.conn.execute(
                """SELECT venta_item_id, COALESCE(SUM(cantidad), 0) AS cant_dev FROM devolucion_items
                   WHERE rol = 'devuelto' AND venta_item_id IN (SELECT id FROM venta_items WHERE venta_id = ?)
                   GROUP BY venta_item_id""", (venta_id,),
            ) if r["venta_item_id"] is not None
        }
        items = []
        for i in self.conn.execute("SELECT * FROM venta_items WHERE venta_id = ? ORDER BY id", (venta_id,)):
            d_item = dict(i)
            ya_dev = dev_por_item.get(int(d_item["id"]), 0)
            d_item["cantidad_devuelta"] = ya_dev
            d_item["cantidad_disponible_devolver"] = max(0, int(d_item["cantidad"]) - ya_dev)
            items.append(d_item)
        datos["items"] = items
        datos["pagos"] = [dict(p) for p in self.conn.execute("SELECT * FROM venta_pagos WHERE venta_id = ? ORDER BY id", (venta_id,))]
        datos["devoluciones"] = self.devoluciones(venta_id=venta_id)
        return datos

    def anular_venta(self, venta_id: int, motivo: str = "Anulación de venta") -> dict:
        decimales = self._decimales()
        with self.conn:
            fila = self.conn.execute("SELECT * FROM ventas WHERE id = ?", (venta_id,)).fetchone()
            if fila is None:
                raise ValueError("La venta no existe")
            venta = dict(fila)
            if venta["anulada"]:
                raise ValueError("Esa venta ya está anulada")
            if self.conn.execute("SELECT 1 FROM devoluciones WHERE venta_id = ? LIMIT 1", (venta_id,)).fetchone() is not None:
                raise ValueError("Esta venta ya tiene devoluciones o cambios parciales registrados")
            ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.conn.execute("UPDATE ventas SET anulada = 1, fecha_anulacion = ? WHERE id = ?", (ahora, venta_id))
            for cg in self.conn.execute("SELECT cliente_id, monto FROM cliente_movimientos WHERE venta_id = ? AND tipo = 'compra'", (venta_id,)).fetchall():
                cli = self.cliente(int(cg["cliente_id"]))
                if cli is not None:
                    saldo_ant = redondear(float(cli["saldo"] or 0), decimales)
                    monto_rev = redondear(float(cg["monto"]), decimales)
                    saldo_nvo = redondear(max(0.0, saldo_ant - monto_rev), decimales)
                    self.conn.execute("UPDATE clientes SET saldo = ? WHERE id = ?", (saldo_nvo, int(cli["id"])))
                    self.conn.execute(
                        """INSERT INTO cliente_movimientos (cliente_id, fecha, tipo, monto, saldo_ant, saldo_nvo, medio_pago, venta_id, nota)
                           VALUES (?, ?, 'ajuste', ?, ?, ?, 'Anulación', ?, ?)""",
                        (int(cli["id"]), ahora, monto_rev, saldo_ant, saldo_nvo, venta_id, f"Anulación venta #{venta_id}"),
                    )
            for item in self.conn.execute("SELECT * FROM venta_items WHERE venta_id = ?", (venta_id,)).fetchall():
                if item["desconto_stock"] and item["producto_id"] is not None:
                    p = self.producto(item["producto_id"])
                    if p is not None and p["stock"] is not None:
                        nuevo = p["stock"] + item["cantidad"]
                        self.conn.execute("UPDATE productos SET stock = ?, es_ejemplo = 0 WHERE id = ?", (nuevo, p["id"]))
                        self._registrar_movimiento(p["id"], p["nombre"], "stock", str(p["stock"]), str(nuevo), f"Anulación venta #{venta_id} (+{item['cantidad']})", fecha=ahora)
            for comp in self.conn.execute("SELECT producto_id, cantidad FROM venta_combo_stock WHERE venta_id = ?", (venta_id,)).fetchall():
                p = self.producto(comp["producto_id"])
                if p is not None and p["stock"] is not None:
                    nuevo = p["stock"] + comp["cantidad"]
                    self.conn.execute("UPDATE productos SET stock = ?, es_ejemplo = 0 WHERE id = ?", (nuevo, p["id"]))
                    self._registrar_movimiento(p["id"], p["nombre"], "stock", str(p["stock"]), str(nuevo), f"Anulación venta #{venta_id} (combo +{comp['cantidad']})", fecha=ahora)
            self._registrar_movimiento(None, f"Venta #{venta_id}", "ajuste", self._fmt_precio(venta["total"]), "Anulada", motivo, fecha=ahora)
        return self.venta_detalle(venta_id)

    # ---------- devoluciones y cambios ----------
    def registrar_devolucion(self, venta_id, items_devolver, items_cambio=None, medio_pago="Efectivo", motivo="") -> dict:
        if not items_devolver:
            raise ValueError("Seleccioná al menos un ítem para devolver")
        decimales = self._decimales()
        medio_l = _texto(medio_pago) or "Efectivo"
        motivo_l = _texto(motivo)
        with self.conn:
            venta = self.venta_detalle(int(venta_id))
            if venta is None:
                raise ValueError("La venta no existe")
            if venta["anulada"]:
                raise ValueError("No se puede devolver una venta anulada")
            mapa_vi = {int(i["id"]): i for i in venta["items"]}
            factor_desc = max(0.0, (venta["subtotal"] - venta["descuento_monto"]) / venta["subtotal"]) if venta["subtotal"] > 0 else 1.0
            agrup_dev: dict[int, tuple[int, str]] = {}
            for raw in items_devolver:
                vi_id = _validar_entero_positivo(raw.get("venta_item_id"), "El ítem")
                cant = _validar_entero_positivo(raw.get("cantidad"), "La cantidad a devolver")
                destino = str(raw.get("destino_stock") or "reingresa").strip().lower()
                if destino not in ("reingresa", "rotura", "sin_stock"):
                    raise ValueError("Destino de stock inválido")
                if vi_id not in mapa_vi:
                    raise ValueError("Uno de los ítems seleccionados no pertenece a la venta")
                if vi_id in agrup_dev:
                    cant_prev, dest_prev = agrup_dev[vi_id]
                    cant += cant_prev
                    destino = dest_prev
                disp = int(mapa_vi[vi_id]["cantidad_disponible_devolver"])
                if cant > disp:
                    raise ValueError(f"No podés devolver {cant} u. de «{mapa_vi[vi_id]['nombre']}» (disponibles: {disp})")
                agrup_dev[vi_id] = (cant, destino)
            agrup_cambio: dict[int, int] = {}
            for raw_c in items_cambio or []:
                pid_c = _validar_entero_positivo(raw_c.get("producto_id"), "El producto de cambio")
                cant_c = _validar_entero_positivo(raw_c.get("cantidad"), "La cantidad del cambio")
                agrup_cambio[pid_c] = agrup_cambio.get(pid_c, 0) + cant_c
            ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            lineas_dev, monto_devuelto = [], 0.0
            for vi_id, (cant, destino) in agrup_dev.items():
                vi = mapa_vi[vi_id]
                neto_linea = redondear(float(vi["subtotal"]) * factor_desc, decimales)
                if cant == int(vi["cantidad"]) and int(vi["cantidad_devuelta"]) == 0:
                    sub_dev, pu_dev = neto_linea, redondear(neto_linea / cant, decimales)
                else:
                    pu_dev = redondear(neto_linea / max(1, int(vi["cantidad"])), decimales)
                    max_rest = redondear(max(0.0, neto_linea - pu_dev * int(vi["cantidad_devuelta"])), decimales)
                    sub_dev = min(max_rest, redondear(pu_dev * cant, decimales))
                monto_devuelto = redondear(monto_devuelto + sub_dev, decimales)
                pid = vi.get("producto_id")
                p = self.producto(pid) if pid is not None else None
                dest_final = destino
                if p is None or p["stock"] is None:
                    if dest_final == "reingresa":
                        dest_final = "sin_stock"
                elif dest_final == "sin_stock":
                    dest_final = "reingresa"
                lineas_dev.append((vi, p, cant, pu_dev, sub_dev, dest_final))
            for vi, p, cant, pu_dev, sub_dev, dest_final in lineas_dev:
                if dest_final == "reingresa" and p is not None and p["stock"] is not None:
                    nuevo_stk = p["stock"] + cant
                    self.conn.execute("UPDATE productos SET stock = ?, es_ejemplo = 0 WHERE id = ?", (nuevo_stk, p["id"]))
                    self._registrar_movimiento(p["id"], p["nombre"], "stock", str(p["stock"]), str(nuevo_stk), f"Devolución venta #{venta_id} (+{cant})", fecha=ahora)
                elif dest_final == "rotura":
                    self._registrar_movimiento(p["id"] if p else None, p["nombre"] if p else vi["nombre"], "ajuste", f"Venta #{venta_id}", f"Baja por rotura ({cant} u.)", motivo_l or f"Devolución venta #{venta_id} (rotura/merma)", fecha=ahora)
            lineas_cambio, monto_nuevo = [], 0.0
            for pid_c, cant_c in agrup_cambio.items():
                p_c = self.producto(pid_c)
                if p_c is None:
                    raise ValueError("Uno de los productos elegidos para el cambio ya no existe")
                if not p_c["disponible"]:
                    raise ValueError(f"«{p_c['nombre']}» no está disponible")
                if p_c["stock"] is not None and cant_c > p_c["stock"]:
                    raise ValueError(f"Stock insuficiente para cambio de «{p_c['nombre']}» (disponible: {p_c['stock']}, necesario: {cant_c})")
                pu_c = redondear(p_c["precio"], decimales)
                sub_c = redondear(pu_c * cant_c, decimales)
                monto_nuevo = redondear(monto_nuevo + sub_c, decimales)
                lineas_cambio.append((p_c, cant_c, pu_c, sub_c, "reingresa" if p_c["stock"] is not None else "sin_stock"))
            for p_c, cant_c, pu_c, sub_c, _ in lineas_cambio:
                if p_c["stock"] is not None:
                    nuevo_stk = p_c["stock"] - cant_c
                    self.conn.execute("UPDATE productos SET stock = ?, es_ejemplo = 0 WHERE id = ?", (nuevo_stk, p_c["id"]))
                    self._registrar_movimiento(p_c["id"], p_c["nombre"], "stock", str(p_c["stock"]), str(nuevo_stk), f"Cambio venta #{venta_id} (-{cant_c})", fecha=ahora)
            tipo_op = "cambio" if lineas_cambio else "devolucion"
            diferencia = redondear(monto_nuevo - monto_devuelto, decimales)
            dev_id = self.conn.execute(
                "INSERT INTO devoluciones (venta_id, fecha, tipo, monto_devuelto, monto_nuevo, diferencia, medio_pago, motivo) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (int(venta_id), ahora, tipo_op, monto_devuelto, monto_nuevo, diferencia, medio_l, motivo_l),
            ).lastrowid
            for vi, p, cant, pu_dev, sub_dev, dest_final in lineas_dev:
                self.conn.execute(
                    "INSERT INTO devolucion_items (devolucion_id, venta_item_id, producto_id, nombre, cantidad, precio_unitario, subtotal, destino_stock, rol) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'devuelto')",
                    (dev_id, vi["id"], vi.get("producto_id"), vi["nombre"], cant, pu_dev, sub_dev, dest_final),
                )
            for p_c, cant_c, pu_c, sub_c, dest_c in lineas_cambio:
                self.conn.execute(
                    "INSERT INTO devolucion_items (devolucion_id, venta_item_id, producto_id, nombre, cantidad, precio_unitario, subtotal, destino_stock, rol) VALUES (?, NULL, ?, ?, ?, ?, ?, ?, 'cambio')",
                    (dev_id, p_c["id"], p_c["nombre"], cant_c, pu_c, sub_c, dest_c),
                )
            if diferencia != 0 and medio_l == "Efectivo":
                sesion = self.conn.execute("SELECT id FROM caja_sesiones WHERE estado = 'abierta' ORDER BY id DESC LIMIT 1").fetchone()
                if sesion is not None:
                    self.conn.execute(
                        "INSERT INTO caja_movimientos (sesion_id, fecha, tipo, monto, motivo) VALUES (?, ?, ?, ?, ?)",
                        (int(sesion["id"]), ahora, "ingreso" if diferencia > 0 else "retiro", abs(diferencia), f"{'Cambio' if tipo_op == 'cambio' else 'Devolución'} #{dev_id} · Venta #{venta_id}"),
                    )
            res_txt = f"Cambio +{self._fmt_precio(diferencia)} ({medio_l})" if diferencia > 0 else (f"Reintegro −{self._fmt_precio(abs(diferencia))} ({medio_l})" if diferencia < 0 else "Cambio sin diferencia")
            self._registrar_movimiento(None, f"Venta #{venta_id}", "ajuste", f"Dev. {self._fmt_precio(monto_devuelto)}", res_txt, motivo_l or ("Cambio parcial" if tipo_op == "cambio" else "Devolución parcial"), fecha=ahora)
        return self.devolucion_detalle(dev_id)  # type: ignore[return-value]

    def devolucion_detalle(self, devolucion_id: int) -> dict | None:
        fila = self.conn.execute("SELECT * FROM devoluciones WHERE id = ?", (int(devolucion_id),)).fetchone()
        if not fila:
            return None
        d = dict(fila)
        d["items"] = [dict(i) for i in self.conn.execute("SELECT * FROM devolucion_items WHERE devolucion_id = ? ORDER BY id", (d["id"],))]
        return d

    def devoluciones(self, venta_id=None, limite=300) -> list[dict]:
        clausulas, params = [], []
        if venta_id is not None:
            clausulas.append("venta_id = ?")
            params.append(int(venta_id))
        where = f"WHERE {' AND '.join(clausulas)}" if clausulas else ""
        params.append(max(1, int(limite)))
        filas = [dict(f) for f in self.conn.execute(f"SELECT * FROM devoluciones {where} ORDER BY id DESC LIMIT ?", params)]
        if not filas:
            return filas
        mapa: dict[int, list[dict]] = {int(d["id"]): [] for d in filas}
        ids = list(mapa.keys())
        marcas = ",".join("?" * len(ids))
        for it in self.conn.execute(f"SELECT * FROM devolucion_items WHERE devolucion_id IN ({marcas}) ORDER BY id", ids):
            did = int(it["devolucion_id"])
            if did in mapa:
                mapa[did].append(dict(it))
        for d in filas:
            d["items"] = mapa[int(d["id"])]
        return filas

    def resumen_ventas(self, periodo: str = "dia", referencia: str | None = None) -> dict:
        decimales = self._decimales()
        if periodo == "dia":
            ref = referencia or datetime.now().strftime("%Y-%m-%d")
            claus, params_list = _filtro_rango_fecha("fecha", ref, ref)
            claus_v, _ = _filtro_rango_fecha("v.fecha", ref, ref)
            filtro, filtro_v, params = " AND ".join(claus), " AND ".join(claus_v), tuple(params_list)
        elif periodo == "mes":
            ref = referencia or datetime.now().strftime("%Y-%m")
            rango = _rango_mes(ref)
            if rango is not None:
                filtro, filtro_v, params = "fecha >= ? AND fecha < ?", "v.fecha >= ? AND v.fecha < ?", rango
            else:
                filtro, filtro_v, params = "substr(fecha, 1, 7) = ?", "substr(v.fecha, 1, 7) = ?", (ref,)
        else:
            ref, filtro, filtro_v, params = "", "1=1", "1=1", ()
        tot_row = self.conn.execute(
            f"""SELECT COALESCE(SUM(CASE WHEN anulada = 0 THEN 1 ELSE 0 END), 0) AS cantidad,
                       COALESCE(SUM(CASE WHEN anulada <> 0 THEN 1 ELSE 0 END), 0) AS anuladas,
                       COALESCE(SUM(CASE WHEN anulada = 0 THEN subtotal ELSE 0 END), 0.0) AS subtotal,
                       COALESCE(SUM(CASE WHEN anulada = 0 THEN descuento_monto ELSE 0 END), 0.0) AS descuentos,
                       COALESCE(SUM(CASE WHEN anulada = 0 THEN COALESCE(descuento_promos, 0) ELSE 0 END), 0.0) AS descuento_promos,
                       COALESCE(SUM(CASE WHEN anulada = 0 THEN recargo_monto ELSE 0 END), 0.0) AS recargos,
                       COALESCE(SUM(CASE WHEN anulada = 0 THEN total ELSE 0 END), 0.0) AS total
                FROM ventas WHERE {filtro}""", params,
        ).fetchone()
        cantidad, anuladas = int(tot_row["cantidad"]), int(tot_row["anuladas"])
        total_r = redondear(float(tot_row["total"]), decimales)
        por_dia = [{"dia": f["dia"], "cantidad": int(f["cantidad"]), "total": redondear(float(f["total"]), decimales)}
                   for f in self.conn.execute(f"SELECT substr(fecha, 1, 10) AS dia, COUNT(*) AS cantidad, COALESCE(SUM(total), 0.0) AS total FROM ventas WHERE anulada = 0 AND {filtro} GROUP BY dia ORDER BY dia DESC", params)]
        por_medio = {pg["medio_pago"]: {"cantidad": int(pg["cantidad"]), "total": redondear(float(pg["total"]), decimales)}
                     for pg in self.conn.execute(f"SELECT vp.medio_pago, COUNT(DISTINCT vp.venta_id) AS cantidad, COALESCE(SUM(vp.monto_total), 0.0) AS total FROM venta_pagos vp JOIN ventas v ON v.id = vp.venta_id WHERE v.anulada = 0 AND {filtro_v} GROUP BY vp.medio_pago", params)}
        unidades = items_con_costo = 0
        costo_estimado = ganancia_estimada = 0.0
        for item in self.conn.execute(f"SELECT vi.cantidad, vi.subtotal, vi.costo_unitario, v.subtotal AS v_subtotal, v.descuento_monto AS v_desc FROM venta_items vi JOIN ventas v ON v.id = vi.venta_id WHERE v.anulada = 0 AND {filtro_v}", params):
            unidades += item["cantidad"]
            if item["costo_unitario"] > 0:
                factor_desc = max(0.0, item["v_subtotal"] - item["v_desc"]) / item["v_subtotal"] if item["v_subtotal"] > 0 else 1.0
                costo_linea = item["costo_unitario"] * item["cantidad"]
                costo_estimado += costo_linea
                ganancia_estimada += (item["subtotal"] * factor_desc) - costo_linea
                items_con_costo += 1
        return {
            "periodo": periodo, "referencia": ref, "cantidad": cantidad, "anuladas": anuladas, "unidades": unidades,
            "subtotal": redondear(float(tot_row["subtotal"]), decimales), "descuentos": redondear(float(tot_row["descuentos"]), decimales),
            "descuento_promos": redondear(float(tot_row["descuento_promos"]), decimales), "recargos": redondear(float(tot_row["recargos"]), decimales),
            "total": total_r, "ticket_promedio": redondear(total_r / cantidad, decimales) if cantidad else 0.0,
            "costo_estimado": redondear(costo_estimado, decimales), "ganancia_estimada": redondear(ganancia_estimada, decimales),
            "items_con_costo": items_con_costo, "por_medio": por_medio, "por_dia": por_dia,
        }

    # ---------- altas y cambios ----------
    @staticmethod
    def _limpiar(datos: dict, decimales: int | None = None) -> dict:
        precio_raw = 0.0 if datos.get("precio") in (None, "") else _validar_float(datos.get("precio"), "El precio")
        costo_raw = 0.0 if datos.get("costo") in (None, "") else _validar_float(datos.get("costo"), "El costo")
        precio_r = redondear(precio_raw) if decimales is None else redondear(precio_raw, decimales)
        costo_r = redondear(costo_raw) if decimales is None else redondear(costo_raw, decimales)
        raw_prov = datos.get("proveedor_id")
        prov_id = None if raw_prov in (None, "", 0, "0") else _validar_entero_positivo(raw_prov, "El proveedor")
        limpio = {
            "codigo": normalizar_codigo(datos.get("codigo")), "nombre": _texto(datos.get("nombre")),
            "categoria": _texto(datos.get("categoria")), "precio": precio_r, "costo": costo_r,
            "stock": _validar_entero_opcional(datos.get("stock"), "El stock"),
            "stock_min": _validar_entero_opcional(datos.get("stock_min"), "El stock mínimo"),
            "disponible": int(bool(datos.get("disponible", 1))), "nota": _texto(datos.get("nota")),
            "proveedor_id": prov_id,
        }
        if not limpio["nombre"]:
            raise ValueError("El nombre es obligatorio")
        return limpio

    def _validar_codigo_no_combo(self, codigo: str) -> None:
        if not codigo:
            return
        fila = self.conn.execute("SELECT nombre FROM combos WHERE codigo = ? COLLATE NOCASE AND codigo <> ''", (codigo,)).fetchone()
        if fila is not None:
            raise ValueError(f"Ese código ya pertenece al combo «{fila['nombre']}»")
        clave = codigo.casefold()
        for f in self.conn.execute("SELECT codigo, nombre FROM combos WHERE codigo <> ''"):
            if normalizar_codigo(f["codigo"]).casefold() == clave:
                raise ValueError(f"Ese código ya pertenece al combo «{f['nombre']}»")

    def _ejecutar(self, sql: str, parametros) -> sqlite3.Cursor:
        try:
            return self.conn.execute(sql, parametros)
        except sqlite3.IntegrityError as error:
            if "codigo" in str(error).lower():
                raise ValueError("Ya existe un producto con ese código/SKU") from None
            raise ValueError("Hay un valor fuera de rango") from None

    def _insertar(self, datos: dict, ejemplo: bool = False, motivo: str = "Alta de producto") -> int:
        d = self._limpiar(datos, decimales=self._decimales())
        self._validar_codigo_no_combo(d["codigo"])
        columnas = ", ".join(CAMPOS)
        marcas = ", ".join("?" * (len(CAMPOS) + 1))
        pid = self._ejecutar(f"INSERT INTO productos ({columnas}, es_ejemplo) VALUES ({marcas})", [d[c] for c in CAMPOS] + [int(ejemplo)]).lastrowid
        if not ejemplo:
            resumen = [f"Precio {self._fmt_precio(d['precio'])}"] + ([f"Costo {self._fmt_costo(d['costo'])}"] if d["costo"] else []) + [f"Stock {self._fmt_stock(d['stock'])}"]
            self._registrar_movimiento(pid, d["nombre"], "ajuste", "—", " · ".join(resumen), motivo)
        return pid

    def _aplicar_actualizacion(self, pid: int, datos: dict, motivo: str = "") -> None:
        actual = self.producto(pid)
        if actual is None:
            raise ValueError("El producto ya no existe")
        decimales = self._decimales()
        d = self._limpiar({**actual, **datos}, decimales=decimales)
        if d["codigo"] != normalizar_codigo(actual["codigo"]):
            self._validar_codigo_no_combo(d["codigo"])
        asignaciones = ", ".join(f"{c} = ?" for c in CAMPOS)
        self._ejecutar(f"UPDATE productos SET {asignaciones}, es_ejemplo = 0 WHERE id = ?", [d[c] for c in CAMPOS] + [pid])
        nombre = d["nombre"]
        if redondear(actual["precio"], decimales) != d["precio"]:
            self._registrar_movimiento(pid, nombre, "precio", self._fmt_precio(actual["precio"]), self._fmt_precio(d["precio"]), motivo or "Edición de precio")
        costo_ant = actual.get("costo") or 0
        if redondear(costo_ant, decimales) != d["costo"]:
            self._registrar_movimiento(pid, nombre, "costo", self._fmt_costo(costo_ant), self._fmt_costo(d["costo"]), motivo or "Edición de costo")
        if actual["stock"] != d["stock"]:
            self._registrar_movimiento(pid, nombre, "stock", self._fmt_stock(actual["stock"]), self._fmt_stock(d["stock"]), motivo or "Edición de stock")
        if int(bool(actual["disponible"])) != d["disponible"]:
            self._registrar_movimiento(pid, nombre, "venta", self._fmt_venta(actual["disponible"]), self._fmt_venta(d["disponible"]), motivo or "Cambio de disponibilidad")
        antes_otros, despues_otros = [], []
        for campo, etiqueta in ETIQUETAS_AJUSTE.items():
            v_ant, v_nvo = actual.get(campo), d[campo]
            if v_ant != v_nvo:
                antes_otros.append(f"{etiqueta}: {'—' if v_ant in (None, '') else v_ant}")
                despues_otros.append(f"{etiqueta}: {'—' if v_nvo in (None, '') else v_nvo}")
        if antes_otros:
            self._registrar_movimiento(pid, nombre, "ajuste", " | ".join(antes_otros), " | ".join(despues_otros), motivo or "Edición de datos")

    def agregar(self, datos: dict, motivo: str = "Alta de producto") -> int:
        with self.conn:
            return self._insertar(datos, motivo=motivo)

    def actualizar(self, pid: int, datos: dict, motivo: str = "") -> None:
        with self.conn:
            self._aplicar_actualizacion(pid, datos, motivo=motivo)

    def importar(self, nuevos, cambios, motivo_nuevo="Importación / carga masiva", motivo_cambio="Importación") -> None:
        with self.conn:
            for pid, datos in cambios:
                self._aplicar_actualizacion(pid, datos, motivo=motivo_cambio)
            for datos in nuevos:
                self._insertar(datos, motivo=motivo_nuevo)

    def eliminar(self, pid: int, motivo: str = "Producto eliminado") -> None:
        with self.conn:
            actual = self.producto(pid)
            if actual is None:
                return
            self._registrar_movimiento(pid, actual["nombre"], "ajuste", f"Precio {self._fmt_precio(actual['precio'])} · Stock {self._fmt_stock(actual['stock'])}", "Eliminado", motivo)
            self.conn.execute("DELETE FROM promos WHERE producto_id = ?", (pid,))
            self.conn.execute("UPDATE combos SET activo = 0 WHERE id IN (SELECT combo_id FROM combo_items WHERE producto_id = ?)", (pid,))
            self.conn.execute("DELETE FROM combo_items WHERE producto_id = ?", (pid,))
            self.conn.execute("UPDATE combos SET activo = 0 WHERE NOT EXISTS (SELECT 1 FROM combo_items ci WHERE ci.combo_id = combos.id)")
            self.conn.execute("DELETE FROM productos WHERE id = ?", (pid,))

    def cambiar_stock(self, pid: int, delta: int, motivo: str = "") -> bool:
        if delta == 0:
            return False
        with self.conn:
            p = self.producto(pid)
            if p is None or (p["stock"] is None and delta < 0):
                return False
            nuevo = max(0, (p["stock"] or 0) + delta)
            if p["stock"] is not None and p["stock"] == nuevo:
                return False
            self._aplicar_actualizacion(pid, {"stock": nuevo}, motivo=motivo or f"Ajuste rápido ({delta:+d})")
            return True

    def cambiar_disponible(self, pid: int, disponible: bool, motivo: str = "Switch de venta") -> bool:
        with self.conn:
            p = self.producto(pid)
            if p is None:
                return False
            cambios = {"disponible": int(disponible)}
            sin_conteo = disponible and p["stock"] == 0
            if sin_conteo:
                cambios["stock"] = None
            self._aplicar_actualizacion(pid, cambios, motivo=motivo)
            return sin_conteo

    def aplicar_precios(self, cambios, motivo: str = "Ajuste masivo %") -> None:
        decimales = self._decimales()
        with self.conn:
            for pid, nuevo in cambios:
                actual = self.producto(pid)
                if actual is None:
                    continue
                nuevo_r = redondear(_validar_float(nuevo, "El precio"), decimales)
                self.conn.execute("UPDATE productos SET precio = ?, es_ejemplo = 0 WHERE id = ?", (nuevo_r, pid))
                if redondear(actual["precio"], decimales) != nuevo_r:
                    self._registrar_movimiento(pid, actual["nombre"], "precio", self._fmt_precio(actual["precio"]), self._fmt_precio(nuevo_r), motivo)

    def cantidad_ejemplos(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM productos WHERE es_ejemplo = 1").fetchone()[0]

    def vaciar_ejemplos(self) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM promos WHERE producto_id IN (SELECT id FROM productos WHERE es_ejemplo = 1)")
            self.conn.execute("UPDATE combos SET activo = 0 WHERE id IN (SELECT ci.combo_id FROM combo_items ci JOIN productos p ON p.id = ci.producto_id WHERE p.es_ejemplo = 1)")
            self.conn.execute("DELETE FROM combo_items WHERE producto_id IN (SELECT id FROM productos WHERE es_ejemplo = 1)")
            self.conn.execute("UPDATE combos SET activo = 0 WHERE NOT EXISTS (SELECT 1 FROM combo_items ci WHERE ci.combo_id = combos.id)")
            self.conn.execute("DELETE FROM productos WHERE es_ejemplo = 1")

    # ---------- copias ----------
    def carpeta_copias(self) -> Path:
        carpeta = self.ruta.parent / "copias"
        carpeta.mkdir(parents=True, exist_ok=True)
        return carpeta

    def listar_copias(self) -> list[Path]:
        carpeta = self.ruta.parent / "copias"
        if not carpeta.exists():
            return []
        return sorted((p for p in carpeta.glob("*.db") if p.is_file()), key=_clave_orden_archivo, reverse=True)

    def crear_copia(self, prefijo: str = "manual") -> Path:
        if self.conn.in_transaction:
            self.conn.commit()
        destino = self.carpeta_copias() / f"{prefijo}_{datetime.now():%Y%m%d_%H%M%S_%f}.db"
        temporal = destino.with_name(f"{destino.name}.part")
        try:
            with closing(sqlite3.connect(temporal)) as copia:
                self.conn.backup(copia)
            temporal.replace(destino)
        except Exception:
            temporal.unlink(missing_ok=True)
            raise
        return destino

    def crear_copia_automatica(self) -> Path | None:
        destino = self.crear_copia("auto")
        _recortar_copias_auto(self.carpeta_copias(), MAX_COPIAS_AUTO)
        if self.ajuste("respaldo_activo") == "1" and self.ajuste("respaldo_dir").strip():
            try:
                self.copiar_respaldo_externo(destino)
            except ValueError as err:
                self.guardar_ajustes(respaldo_ultimo_error=str(err)[:240])
        return destino

    def copiar_respaldo_externo(self, origen: Path | None = None) -> Path:
        ruta_txt = self.ajuste("respaldo_dir").strip()
        if not ruta_txt:
            raise ValueError("No hay una carpeta externa configurada")
        carpeta = Path(ruta_txt).expanduser()
        temporal: Path | None = None
        try:
            carpeta.mkdir(parents=True, exist_ok=True)
            if origen is not None:
                origen_path = Path(origen)
                destino = carpeta / origen_path.name
                if origen_path.resolve() != destino.resolve():
                    temporal = destino.with_name(f"{destino.name}.part")
                    shutil.copy2(origen_path, temporal)
                    temporal.replace(destino)
            else:
                if self.conn.in_transaction:
                    self.conn.commit()
                destino = carpeta / f"auto_{datetime.now():%Y%m%d_%H%M%S_%f}.db"
                temporal = destino.with_name(f"{destino.name}.part")
                with closing(sqlite3.connect(temporal)) as copia:
                    self.conn.backup(copia)
                temporal.replace(destino)
        except (OSError, sqlite3.Error) as err:
            if temporal is not None:
                temporal.unlink(missing_ok=True)
            raise ValueError(f"No se pudo guardar la copia externa: {err}") from None
        try:
            max_ext = int(self.ajuste("respaldo_max") or MAX_COPIAS_AUTO)
        except ValueError:
            max_ext = MAX_COPIAS_AUTO
        _recortar_copias_auto(carpeta, max_ext)
        self.guardar_ajustes(respaldo_ultimo=datetime.now().strftime("%Y-%m-%d %H:%M:%S"), respaldo_ultimo_error="")
        return destino

    def listar_copias_todas(self) -> list[tuple[str, Path]]:
        resultado: list[tuple[str, Path]] = [("Local", p) for p in self.listar_copias()]
        ext_txt = self.ajuste("respaldo_dir").strip()
        if ext_txt:
            try:
                ext_dir = Path(ext_txt).expanduser()
                if ext_dir.is_dir() and ext_dir.resolve() != self.carpeta_copias().resolve():
                    for p in ext_dir.glob("*.db"):
                        if p.is_file():
                            resultado.append(("Externa", p))
            except OSError:
                pass
        return sorted(resultado, key=lambda par: _clave_orden_archivo(par[1]), reverse=True)

    def restaurar_copia(self, origen: Path) -> Path:
        origen_path = Path(origen).resolve()
        if not origen_path.is_file():
            raise ValueError("No se encontró el archivo de copia seleccionado")
        if origen_path == self.ruta.resolve():
            raise ValueError("No podés restaurar la base de datos que ya está en uso")
        try:
            uri = origen_path.as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True)) as fuente:
                if fuente.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("La copia está dañada")
                columnas = {f[1] for f in fuente.execute("PRAGMA table_info(productos)")}
                if not CAMPOS_BASE.issubset(columnas):
                    raise ValueError("Ese archivo no es una copia válida de GestorLocal")
                fuente.execute("SELECT 1 FROM productos LIMIT 1")
                fuente.execute("SELECT clave, valor FROM ajustes LIMIT 1")
                if self.conn.in_transaction:
                    self.conn.commit()
                previa = self.crear_copia("antes_de_restaurar")
                fuente.backup(self.conn)
                self.conn.commit()
        except sqlite3.Error:
            raise ValueError("Ese archivo no es una copia válida de GestorLocal") from None
        self._epoch += 1
        self._configurar_pragma()
        self._inicializar()
        return previa