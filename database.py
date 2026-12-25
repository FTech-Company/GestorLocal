"""Acceso a datos en SQLite. Toda modificación se confirma al instante."""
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
TIPOS_PROMO = ("nxm", "precio_cantidad", "descuento_cantidad")
MEDIOS_PAGO = ("Efectivo", "Débito", "Transferencia", "QR / Billetera", "Crédito")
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
CREATE INDEX IF NOT EXISTS idx_mov_tipo  ON movimientos (tipo);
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
CREATE TABLE IF NOT EXISTS combos (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    codigo      TEXT    NOT NULL DEFAULT '',
    nombre      TEXT    NOT NULL,
    precio      REAL    NOT NULL DEFAULT 0 CHECK (precio >= 0),
    activo      INTEGER NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_combos_codigo
    ON combos (codigo COLLATE NOCASE) WHERE codigo <> '';
CREATE TABLE IF NOT EXISTS combo_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    combo_id    INTEGER NOT NULL REFERENCES combos(id) ON DELETE CASCADE,
    producto_id INTEGER NOT NULL REFERENCES productos(id) ON DELETE CASCADE,
    cantidad    INTEGER NOT NULL CHECK (cantidad >= 1)
);
CREATE INDEX IF NOT EXISTS idx_combo_items ON combo_items (combo_id);
CREATE TABLE IF NOT EXISTS venta_combo_stock (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    venta_id    INTEGER NOT NULL REFERENCES ventas(id) ON DELETE CASCADE,
    producto_id INTEGER NOT NULL,
    cantidad    INTEGER NOT NULL CHECK (cantidad >= 1)
);
CREATE INDEX IF NOT EXISTS idx_vcs_venta ON venta_combo_stock (venta_id);
"""

MIGRACIONES = [
    ("productos", "costo", "REAL NOT NULL DEFAULT 0"),
    ("ventas", "descuento_promos", "REAL NOT NULL DEFAULT 0"),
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
    "ticket_pie": "¡Gracias por su compra!",
    "ticket_formato": "80mm",
    "respaldo_activo": "0",
    "respaldo_dir": "",
    "respaldo_max": "10",
    "respaldo_ultimo": "",
    "respaldo_ultimo_error": "",
    "asistente_completado": "0",
}


CAMPOS = ("codigo", "nombre", "categoria", "precio", "stock",
          "stock_min", "disponible", "nota", "costo")

CAMPOS_BASE = {"codigo", "nombre", "categoria", "precio",
               "stock", "stock_min", "disponible", "nota", "es_ejemplo"}

ETIQUETAS_AJUSTE = {
    "codigo": "Código",
    "nombre": "Nombre",
    "categoria": "Categoría",
    "stock_min": "Mínimo",
    "nota": "Nota",
}

# (codigo, nombre, categoria, precio, stock, stock_min, disponible, nota)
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
    """'sin' (rojo), 'bajo' (amarillo) u 'ok' (verde)."""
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
    """Limpia saltos de línea, caracteres de control y espacios externos de un escaneo."""
    return re.sub(r"[\x00-\x1f\x7f]+", "", str(valor or "")).replace("\u00a0", " ").strip()


def _validar_entero_opcional(valor, nombre: str) -> int | None:
    if valor is None or valor == "":
        return None
    if isinstance(valor, bool):
        raise ValueError(f"{nombre} inválido")
    if isinstance(valor, float) and (not math.isfinite(valor) or not valor.is_integer()):
        raise ValueError(f"{nombre} debe ser un número entero")
    try:
        num = int(valor)
    except (TypeError, ValueError):
        raise ValueError(f"{nombre} debe ser un número entero") from None
    if num < 0:
        raise ValueError(f"{nombre} no puede ser negativo")
    return num


def etiqueta_promo(promo: dict, simbolo: str = "$", decimales: int = 0) -> str:
    """Descripción corta y legible de una promo o precio por cantidad."""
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
    """Aplica la promo activa más conveniente para esa cantidad (sin acumular)."""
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
                if p_esp >= 0:
                    subtotal_pr = redondear(cant * p_esp, decimales)
                    ahorro = redondear(max(0.0, subtotal_base - subtotal_pr), decimales)
            elif tipo == "descuento_cantidad":
                pct = float(pr.get("descuento_pct") or 0)
                if 0 < pct <= 100:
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


class Database:
    def __init__(self, ruta: Path | None = None):
        self.ruta = Path(ruta) if ruta else data_dir() / DB_NAME
        self._epoch = 0
        self.conn = sqlite3.connect(self.ruta, timeout=10)
        self.conn.row_factory = sqlite3.Row
        self._configurar_pragma()
        self._inicializar()

    # ---------- inicialización ----------
    def _configurar_pragma(self) -> None:
        self.conn.execute("PRAGMA busy_timeout = 10000")
        self.conn.execute("PRAGMA foreign_keys = ON")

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
            if self.ajuste("inicializado") != "1":  # los ejemplos se cargan una sola vez
                for fila in EJEMPLOS:
                    self._insertar(dict(zip(CAMPOS, fila)), ejemplo=True)
                self.conn.execute(
                    "INSERT OR REPLACE INTO ajustes VALUES ('inicializado', '1')"
                )

    def _migrar(self) -> None:
        """Agrega columnas nuevas y completa venta_pagos históricos sin perder datos."""
        for tabla, columna, definicion in MIGRACIONES:
            existentes = {f[1] for f in self.conn.execute(f"PRAGMA table_info({tabla})")}
            if columna not in existentes:
                self.conn.execute(
                    f"ALTER TABLE {tabla} ADD COLUMN {columna} {definicion}"
                )
        # Migración automática de ventas previas a la tabla venta_pagos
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
        self.conn.commit()

    def cerrar(self) -> None:
        self.conn.close()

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

    # ---------- formateo interno para historial ----------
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
        """Busca coincidencia exacta por código/SKU/EAN/QR sin distinguir mayúsculas."""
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
        for p in self.productos():
            if p["codigo"] and normalizar_codigo(p["codigo"]).casefold() == clave:
                return p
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

    # ---------- reportes, inicio y exportación ----------
    def ventas_por_rango_dias(self, dias: int = 7) -> list[dict]:
        """Serie diaria continua de ventas activas para los últimos `dias` días."""
        n = max(1, int(dias))
        decimales = self._decimales()
        hoy = datetime.now().date()
        inicio = hoy - timedelta(days=n - 1)
        filas = self.conn.execute(
            """SELECT substr(fecha, 1, 10) AS dia,
                      COUNT(*) AS cantidad,
                      COALESCE(SUM(total), 0) AS total
               FROM ventas
               WHERE anulada = 0
                 AND substr(fecha, 1, 10) >= ?
                 AND substr(fecha, 1, 10) <= ?
               GROUP BY dia""",
            (inicio.isoformat(), hoy.isoformat()),
        ).fetchall()
        mapa = {f["dia"]: (int(f["cantidad"]), float(f["total"])) for f in filas}
        serie = []
        for i in range(n):
            d = inicio + timedelta(days=i)
            iso = d.isoformat()
            cant, tot = mapa.get(iso, (0, 0.0))
            serie.append({
                "dia": iso,
                "etiqueta": d.strftime("%d/%m"),
                "cantidad": cant,
                "total": redondear(tot, decimales),
            })
        return serie

    def mas_vendidos(self, dias: int = 30, limite: int = 10) -> list[dict]:
        """Ranking de productos más vendidos en ventas activas."""
        decimales = self._decimales()
        params: list = []
        filtro = ""
        if dias and int(dias) > 0:
            desde = (datetime.now().date() - timedelta(days=int(dias) - 1)).isoformat()
            filtro = "AND substr(v.fecha, 1, 10) >= ?"
            params.append(desde)
        params.append(int(limite))
        sql = f"""
            SELECT MAX(vi.producto_id) AS producto_id,
                   MAX(COALESCE(p.nombre, vi.nombre)) AS nombre,
                   MAX(COALESCE(p.codigo, vi.codigo)) AS codigo,
                   SUM(vi.cantidad) AS unidades,
                   SUM(vi.subtotal) AS total
            FROM venta_items vi
            JOIN ventas v ON v.id = vi.venta_id
            LEFT JOIN productos p ON p.id = vi.producto_id
            WHERE v.anulada = 0 {filtro}
            GROUP BY CASE WHEN vi.producto_id IS NOT NULL
                          THEN 'P:' || vi.producto_id
                          ELSE 'N:' || vi.nombre END
            ORDER BY unidades DESC, total DESC
            LIMIT ?
        """
        return [
            {
                "producto_id": f["producto_id"],
                "nombre": f["nombre"],
                "codigo": f["codigo"] or "",
                "unidades": int(f["unidades"] or 0),
                "total": redondear(float(f["total"] or 0), decimales),
            }
            for f in self.conn.execute(sql, params)
        ]

    def sin_movimiento(
        self, dias: int = 30, limite: int = 15, solo_disponibles: bool = True
    ) -> list[dict]:
        """Productos sin ventas activas en los últimos `dias` días."""
        hoy = datetime.now().date()
        corte = (hoy - timedelta(days=max(1, int(dias)))).isoformat()
        filtro_disp = "AND p.disponible = 1" if solo_disponibles else ""
        sql = f"""
            SELECT p.id, p.codigo, p.nombre, p.categoria, p.precio, p.stock, p.disponible,
                   uv.ultima_venta
            FROM productos p
            LEFT JOIN (
                SELECT vi.producto_id, MAX(substr(v.fecha, 1, 10)) AS ultima_venta
                FROM venta_items vi
                JOIN ventas v ON v.id = vi.venta_id
                WHERE v.anulada = 0 AND vi.producto_id IS NOT NULL
                GROUP BY vi.producto_id
            ) uv ON uv.producto_id = p.id
            WHERE (uv.ultima_venta IS NULL OR uv.ultima_venta < ?) {filtro_disp}
            ORDER BY (CASE WHEN p.stock IS NULL THEN 1 WHEN p.stock > 0 THEN 0 ELSE 2 END),
                     COALESCE(uv.ultima_venta, ''),
                     p.nombre
            LIMIT ?
        """
        resultado = []
        for f in self.conn.execute(sql, (corte, int(limite))):
            ultima = f["ultima_venta"] or ""
            if ultima:
                try:
                    dias_sin = (hoy - datetime.strptime(ultima, "%Y-%m-%d").date()).days
                except ValueError:
                    dias_sin = None
            else:
                dias_sin = None
            resultado.append({
                "id": f["id"],
                "codigo": f["codigo"] or "",
                "nombre": f["nombre"],
                "categoria": f["categoria"] or "",
                "precio": float(f["precio"] or 0),
                "stock": f["stock"],
                "disponible": bool(f["disponible"]),
                "ultima_venta": ultima,
                "dias_sin": dias_sin,
            })
        return resultado

    def ventas_para_exportar(
        self, desde: str = "", hasta: str = "", incluir_anuladas: bool = True
    ) -> list[dict]:
        """Listado completo de ventas sin límite fijo para exportación."""
        clausulas, params = [], []
        if desde:
            clausulas.append("substr(v.fecha, 1, 10) >= ?")
            params.append(desde)
        if hasta:
            clausulas.append("substr(v.fecha, 1, 10) <= ?")
            params.append(hasta)
        if not incluir_anuladas:
            clausulas.append("v.anulada = 0")
        where = f"WHERE {' AND '.join(clausulas)}" if clausulas else ""
        sql = f"""
            SELECT v.*,
                   COALESCE(SUM(vi.cantidad), 0) AS unidades,
                   COUNT(vi.id) AS renglones
            FROM ventas v
            LEFT JOIN venta_items vi ON vi.venta_id = v.id
            {where}
            GROUP BY v.id
            ORDER BY v.id DESC
        """
        return [dict(f) for f in self.conn.execute(sql, params)]

    def venta_items_para_exportar(
        self, desde: str = "", hasta: str = "", incluir_anuladas: bool = True
    ) -> list[dict]:
        clausulas, params = [], []
        if desde:
            clausulas.append("substr(v.fecha, 1, 10) >= ?")
            params.append(desde)
        if hasta:
            clausulas.append("substr(v.fecha, 1, 10) <= ?")
            params.append(hasta)
        if not incluir_anuladas:
            clausulas.append("v.anulada = 0")
        where = f"WHERE {' AND '.join(clausulas)}" if clausulas else ""
        sql = f"""
            SELECT vi.venta_id, v.fecha, v.anulada,
                   vi.codigo, vi.nombre, vi.cantidad,
                   vi.precio_unitario, vi.costo_unitario,
                   vi.descuento_promo, vi.promo_etiqueta,
                   vi.subtotal, vi.desconto_stock
            FROM venta_items vi
            JOIN ventas v ON v.id = vi.venta_id
            {where}
            ORDER BY vi.venta_id DESC, vi.id ASC
        """
        return [dict(f) for f in self.conn.execute(sql, params)]

    def venta_pagos_para_exportar(
        self, desde: str = "", hasta: str = "", incluir_anuladas: bool = True
    ) -> list[dict]:
        clausulas, params = [], []
        if desde:
            clausulas.append("substr(v.fecha, 1, 10) >= ?")
            params.append(desde)
        if hasta:
            clausulas.append("substr(v.fecha, 1, 10) <= ?")
            params.append(hasta)
        if not incluir_anuladas:
            clausulas.append("v.anulada = 0")
        where = f"WHERE {' AND '.join(clausulas)}" if clausulas else ""
        sql = f"""
            SELECT vp.venta_id, v.fecha, v.anulada,
                   vp.medio_pago, vp.monto_base, vp.cuotas,
                   vp.recargo_pct, vp.recargo_monto,
                   vp.monto_total, vp.monto_cuota
            FROM venta_pagos vp
            JOIN ventas v ON v.id = vp.venta_id
            {where}
            ORDER BY vp.venta_id DESC, vp.id ASC
        """
        return [dict(f) for f in self.conn.execute(sql, params)]

    def movimientos_para_exportar(
        self,
        desde: str = "",
        hasta: str = "",
        tipo: str | None = None,
        producto_id: int | None = None,
    ) -> list[dict]:
        clausulas, params = [], []
        if desde:
            clausulas.append("substr(fecha, 1, 10) >= ?")
            params.append(desde)
        if hasta:
            clausulas.append("substr(fecha, 1, 10) <= ?")
            params.append(hasta)
        if tipo:
            clausulas.append("tipo = ?")
            params.append(tipo)
        if producto_id is not None:
            clausulas.append("producto_id = ?")
            params.append(int(producto_id))
        where = f"WHERE {' AND '.join(clausulas)}" if clausulas else ""
        sql = f"SELECT * FROM movimientos {where} ORDER BY id DESC"
        return [dict(f) for f in self.conn.execute(sql, params)]

    # ---------- promos y precio por cantidad ----------
    @staticmethod
    def _validar_promo(datos: dict, decimales: int | None = None) -> dict:
        tipo = str(datos.get("tipo") or "").strip()
        if tipo not in TIPOS_PROMO:
            raise ValueError("Tipo de promo inválido")
        raw_min = datos.get("cantidad_min")
        if isinstance(raw_min, bool):
            raise ValueError("La cantidad mínima debe ser un número entero")
        try:
            c_min = int(raw_min)
        except (TypeError, ValueError):
            raise ValueError("La cantidad mínima debe ser un número entero") from None
        if c_min < 2:
            raise ValueError("La cantidad mínima debe ser al menos 2")

        c_paga = None
        p_esp = None
        pct = None
        if tipo == "nxm":
            raw_paga = datos.get("cantidad_paga")
            if isinstance(raw_paga, bool):
                raise ValueError("Indicá cuántas unidades paga el cliente")
            try:
                c_paga = int(raw_paga)
            except (TypeError, ValueError):
                raise ValueError("Indicá cuántas unidades paga el cliente") from None
            if not (1 <= c_paga < c_min):
                raise ValueError(
                    "En una promo N×M, lo que paga debe ser al menos 1 y menor que lo que lleva"
                )
        elif tipo == "precio_cantidad":
            try:
                p_esp_raw = float(datos.get("precio_especial"))
            except (TypeError, ValueError):
                raise ValueError("Indicá un precio especial válido") from None
            if not math.isfinite(p_esp_raw) or p_esp_raw < 0:
                raise ValueError("Indicá un precio especial válido y no negativo")
            p_esp = (
                redondear(p_esp_raw)
                if decimales is None
                else redondear(p_esp_raw, decimales)
            )
        elif tipo == "descuento_cantidad":
            try:
                pct_raw = float(datos.get("descuento_pct"))
            except (TypeError, ValueError):
                raise ValueError("Indicá un porcentaje de descuento válido") from None
            if not math.isfinite(pct_raw):
                raise ValueError("Indicá un porcentaje de descuento válido")
            pct = redondear(pct_raw, 2)
            if not (0 < pct <= 100):
                raise ValueError("El porcentaje debe ser mayor a 0 y hasta 100")

        return {
            "nombre": _texto(datos.get("nombre")),
            "tipo": tipo,
            "cantidad_min": c_min,
            "cantidad_paga": c_paga,
            "precio_especial": p_esp,
            "descuento_pct": pct,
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
            SELECT pr.*, p.nombre AS producto_nombre, p.precio AS producto_precio,
                   p.codigo AS producto_codigo
            FROM promos pr
            JOIN productos p ON p.id = pr.producto_id
            {where}
            ORDER BY p.nombre, pr.cantidad_min, pr.id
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
                   (producto_id, nombre, tipo, cantidad_min, cantidad_paga,
                    precio_especial, descuento_pct, activa)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    p["id"], d["nombre"], d["tipo"], d["cantidad_min"],
                    d["cantidad_paga"], d["precio_especial"], d["descuento_pct"], d["activa"],
                ),
            ).lastrowid
            tag = etiqueta_promo(d, self.ajuste("moneda"), decimales)
            self._registrar_movimiento(
                p["id"], p["nombre"], "ajuste", "—",
                f"Promo: {d['nombre'] + ' · ' if d['nombre'] else ''}{tag}",
                "Alta de promo",
            )
        return pid_promo

    def cambiar_promo_activa(self, promo_id: int, activa: bool) -> None:
        with self.conn:
            fila = self.conn.execute(
                "SELECT pr.*, p.nombre AS producto_nombre FROM promos pr "
                "JOIN productos p ON p.id = pr.producto_id WHERE pr.id = ?",
                (int(promo_id),),
            ).fetchone()
            if fila is None:
                return
            self.conn.execute(
                "UPDATE promos SET activa = ? WHERE id = ?",
                (int(bool(activa)), int(promo_id)),
            )
            tag = etiqueta_promo(dict(fila), self.ajuste("moneda"), self._decimales())
            self._registrar_movimiento(
                fila["producto_id"], fila["producto_nombre"], "ajuste",
                f"Promo {tag}: {'Activa' if fila['activa'] else 'Pausada'}",
                f"Promo {tag}: {'Activa' if activa else 'Pausada'}",
                "Estado de promo",
            )

    def eliminar_promo(self, promo_id: int) -> None:
        with self.conn:
            fila = self.conn.execute(
                "SELECT pr.*, p.nombre AS producto_nombre FROM promos pr "
                "JOIN productos p ON p.id = pr.producto_id WHERE pr.id = ?",
                (int(promo_id),),
            ).fetchone()
            if fila is None:
                return
            self.conn.execute("DELETE FROM promos WHERE id = ?", (int(promo_id),))
            tag = etiqueta_promo(dict(fila), self.ajuste("moneda"), self._decimales())
            self._registrar_movimiento(
                fila["producto_id"], fila["producto_nombre"], "ajuste",
                f"Promo {tag}", "Eliminada", "Baja de promo",
            )

    # ---------- combos / packs ----------
    def combos(self, solo_activos: bool = False) -> list[dict]:
        where = "WHERE activo = 1" if solo_activos else ""
        filas = [
            dict(f)
            for f in self.conn.execute(f"SELECT * FROM combos {where} ORDER BY nombre")
        ]
        for c in filas:
            c["items"] = [
                dict(i)
                for i in self.conn.execute(
                    """SELECT ci.id, ci.producto_id, ci.cantidad,
                              p.nombre, p.codigo, p.precio, p.costo, p.stock, p.disponible
                       FROM combo_items ci
                       JOIN productos p ON p.id = ci.producto_id
                       WHERE ci.combo_id = ?
                       ORDER BY p.nombre""",
                    (c["id"],),
                )
            ]
        return filas

    def combo(self, combo_id: int) -> dict | None:
        fila = self.conn.execute(
            "SELECT * FROM combos WHERE id = ?", (int(combo_id),)
        ).fetchone()
        if not fila:
            return None
        c = dict(fila)
        c["items"] = [
            dict(i)
            for i in self.conn.execute(
                """SELECT ci.id, ci.producto_id, ci.cantidad,
                          p.nombre, p.codigo, p.precio, p.costo, p.stock, p.disponible
                   FROM combo_items ci
                   JOIN productos p ON p.id = ci.producto_id
                   WHERE ci.combo_id = ?
                   ORDER BY p.nombre""",
                (c["id"],),
            )
        ]
        return c

    def buscar_combo_por_codigo(self, codigo: str) -> dict | None:
        buscado = normalizar_codigo(codigo)
        if not buscado:
            return None
        fila = self.conn.execute(
            "SELECT id FROM combos WHERE codigo = ? COLLATE NOCASE AND codigo <> '' AND activo = 1",
            (buscado,),
        ).fetchone()
        if fila:
            return self.combo(fila["id"])
        clave = buscado.casefold()
        for c in self.combos(solo_activos=True):
            if c["codigo"] and normalizar_codigo(c["codigo"]).casefold() == clave:
                return c
        return None

    @staticmethod
    def stock_disponible_combo(combo: dict) -> tuple[int | None, str]:
        """Devuelve (máximo de combos armables o None si sin conteo, motivo)."""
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

    def agregar_combo(
        self,
        nombre: str,
        precio: float,
        items: list[dict],
        codigo: str = "",
        activo: bool = True,
    ) -> int:
        nombre_l = _texto(nombre)
        codigo_l = normalizar_codigo(codigo)
        if not nombre_l:
            raise ValueError("El nombre del combo es obligatorio")
        if not items:
            raise ValueError("Agregá al menos un producto al combo")
        try:
            precio_raw = float(precio or 0)
        except (TypeError, ValueError):
            raise ValueError("El precio del combo debe ser un número válido") from None
        if not math.isfinite(precio_raw) or precio_raw < 0:
            raise ValueError("El precio del combo debe ser un número válido y no negativo")
        precio_r = redondear(precio_raw, self._decimales())
        if codigo_l and self.buscar_por_codigo(codigo_l) is not None:
            raise ValueError("Ese código ya pertenece a un producto individual")

        agrupados: dict[int, int] = {}
        for it in items:
            pid = int(it["producto_id"])
            cant = int(it["cantidad"])
            if cant < 1:
                raise ValueError("La cantidad de cada componente debe ser al menos 1")
            if self.producto(pid) is None:
                raise ValueError("Uno de los productos elegidos ya no existe")
            agrupados[pid] = agrupados.get(pid, 0) + cant

        with self.conn:
            try:
                cid = self.conn.execute(
                    "INSERT INTO combos (codigo, nombre, precio, activo) VALUES (?, ?, ?, ?)",
                    (codigo_l, nombre_l, precio_r, int(bool(activo))),
                ).lastrowid
            except sqlite3.IntegrityError:
                raise ValueError("Ya existe un combo con ese código") from None
            for pid, cant in agrupados.items():
                self.conn.execute(
                    "INSERT INTO combo_items (combo_id, producto_id, cantidad) VALUES (?, ?, ?)",
                    (cid, pid, cant),
                )
            self._registrar_movimiento(
                None,
                f"Combo: {nombre_l}",
                "ajuste",
                "—",
                f"Precio {self._fmt_precio(precio_r)} ({len(agrupados)} prod.)",
                "Alta de combo",
            )
        return cid

    def cambiar_combo_activo(self, combo_id: int, activa: bool) -> None:
        with self.conn:
            fila = self.conn.execute(
                "SELECT nombre FROM combos WHERE id = ?", (int(combo_id),)
            ).fetchone()
            if fila is None:
                return
            self.conn.execute(
                "UPDATE combos SET activo = ? WHERE id = ?",
                (int(bool(activa)), int(combo_id)),
            )

    def eliminar_combo(self, combo_id: int) -> None:
        with self.conn:
            fila = self.conn.execute(
                "SELECT nombre, precio FROM combos WHERE id = ?", (int(combo_id),)
            ).fetchone()
            if fila is None:
                return
            self.conn.execute("DELETE FROM combo_items WHERE combo_id = ?", (int(combo_id),))
            self.conn.execute("DELETE FROM combos WHERE id = ?", (int(combo_id),))
            self._registrar_movimiento(
                None,
                f"Combo: {fila['nombre']}",
                "ajuste",
                self._fmt_precio(fila["precio"]),
                "Eliminado",
                "Baja de combo",
            )

    # ---------- historial de movimientos ----------
    def _registrar_movimiento(
        self,
        producto_id: int | None,
        producto_nombre: str,
        tipo: str,
        valor_anterior: str = "",
        valor_nuevo: str = "",
        motivo: str = "",
        fecha: str | None = None,
    ) -> int:
        tipo_limpio = tipo if tipo in TIPOS_MOVIMIENTO else "ajuste"
        momento = fecha or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return self.conn.execute(
            """INSERT INTO movimientos
               (fecha, producto_id, producto_nombre, tipo, valor_anterior, valor_nuevo, motivo)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                momento,
                producto_id,
                _texto(producto_nombre),
                tipo_limpio,
                _texto(valor_anterior),
                _texto(valor_nuevo),
                _texto(motivo),
            ),
        ).lastrowid

    def registrar_movimiento(
        self,
        producto_id: int | None,
        producto_nombre: str,
        tipo: str,
        valor_anterior: str = "",
        valor_nuevo: str = "",
        motivo: str = "",
    ) -> int:
        with self.conn:
            return self._registrar_movimiento(
                producto_id, producto_nombre, tipo, valor_anterior, valor_nuevo, motivo
            )

    def movimientos(
        self,
        producto_id: int | None = None,
        tipo: str | None = None,
        texto: str = "",
        limite: int = 500,
    ) -> list[dict]:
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
            params.append(int(limite))
            return [dict(f) for f in self.conn.execute(sql, params)]
        tokens = normalizar(texto).split()
        filas = []
        with closing(self.conn.execute(sql, params)) as cur:
            for f in cur:
                fecha_raw = f["fecha"] or ""
                if len(fecha_raw) >= 10 and fecha_raw[4] == "-" and fecha_raw[7] == "-":
                    fecha_vis = f"{fecha_raw[8:10]}/{fecha_raw[5:7]}/{fecha_raw[0:4]}"
                else:
                    fecha_vis = ""
                blob = normalizar(
                    f"{f['producto_nombre']} {f['tipo']} {f['valor_anterior']} "
                    f"{f['valor_nuevo']} {f['motivo']} {fecha_raw} {fecha_vis}"
                )
                if all(t in blob for t in tokens):
                    filas.append(dict(f))
                    if len(filas) >= limite:
                        break
        return filas

    def productos_en_movimientos(self) -> list[dict]:
        """Lista de productos con historial (incluye eliminados)."""
        existentes = {p["id"]: p["nombre"] for p in self.productos()}
        filas = self.conn.execute(
            """SELECT producto_id, producto_nombre, MAX(id) AS ultimo
               FROM movimientos
               WHERE producto_id IS NOT NULL
               GROUP BY producto_id"""
        ).fetchall()
        resultado = []
        for f in filas:
            pid = f["producto_id"]
            activo = pid in existentes
            nombre = existentes[pid] if activo else f["producto_nombre"]
            resultado.append({"id": pid, "nombre": nombre, "activo": activo})
        return sorted(resultado, key=lambda x: normalizar(x["nombre"]))

    # ---------- caja / ventas ----------
    def registrar_venta(
        self,
        items: list[dict],
        medio_pago: str = "Efectivo",
        descuento_tipo: str = "pct",
        descuento_valor: float = 0.0,
        recargo_pct: float = 0.0,
        cuotas: int = 1,
        pagado: float | None = None,
        nota: str = "",
        pagos: list[dict] | None = None,
        combos: list[dict] | None = None,
    ) -> dict:
        """Registra una venta con promos, combos y pago único o mixto en una transacción."""
        if not items and not combos:
            raise ValueError("El carrito está vacío")
        simbolo = self.ajuste("moneda")
        decimales = self._decimales()
        if descuento_tipo not in ("pct", "monto"):
            raise ValueError("Tipo de descuento inválido")
        try:
            desc_val = float(descuento_valor or 0)
        except (TypeError, ValueError):
            raise ValueError("El descuento debe ser un número válido") from None
        if not math.isfinite(desc_val) or desc_val < 0:
            raise ValueError("El descuento no puede ser negativo")

        agrupados: dict[int, int] = {}
        for item in items:
            pid = int(item["producto_id"])
            cant = int(item["cantidad"])
            if cant < 1:
                raise ValueError("La cantidad debe ser mayor o igual a 1")
            agrupados[pid] = agrupados.get(pid, 0) + cant

        with self.conn:
            combos_agrup: dict[int, int] = {}
            for cb in combos or []:
                cid = int(cb["combo_id"])
                ccant = int(cb["cantidad"])
                if ccant < 1:
                    raise ValueError("La cantidad del combo debe ser mayor o igual a 1")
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
                    pid_c = ci["producto_id"]
                    requerido_stock[pid_c] = requerido_stock.get(pid_c, 0) + ci["cantidad"] * ccant
                combos_info.append((c_obj, ccant))

            # Validar disponibilidad y stock combinado (productos sueltos + componentes de combos)
            for pid_req, cant_req in requerido_stock.items():
                act_req = self.producto(pid_req)
                if act_req is None:
                    raise ValueError("Uno de los productos del carrito ya no existe")
                if not act_req["disponible"]:
                    raise ValueError(f"«{act_req['nombre']}» no está disponible")
                if act_req["stock"] is not None and cant_req > act_req["stock"]:
                    raise ValueError(
                        f"Stock insuficiente para «{act_req['nombre']}» "
                        f"(disponible: {act_req['stock']}, necesario: {cant_req})"
                    )

            lineas = []
            subtotal = 0.0
            descuento_promos = 0.0
            for pid, cant in agrupados.items():
                actual = self.producto(pid)
                if actual is None:
                    raise ValueError("Uno de los productos del carrito ya no existe")
                precio_u = redondear(actual["precio"], decimales)
                costo_u = redondear(actual.get("costo") or 0, decimales)
                promos_prod = self.promos(producto_id=pid, solo_activas=True)
                res_pr = calcular_linea_promo(precio_u, cant, promos_prod, decimales, simbolo)
                linea_sub = res_pr["subtotal_final"]
                descuento_promos = redondear(descuento_promos + res_pr["descuento_promo"], decimales)
                subtotal = redondear(subtotal + linea_sub, decimales)
                lineas.append((
                    actual, cant, precio_u, costo_u,
                    res_pr["descuento_promo"], res_pr["promo_etiqueta"], linea_sub,
                ))

            lineas_combo = []
            for c_obj, ccant in combos_info:
                precio_c = redondear(c_obj["precio"], decimales)
                lista_c = sum(ci["precio"] * ci["cantidad"] for ci in c_obj["items"])
                costo_c = redondear(
                    sum((ci.get("costo") or 0) * ci["cantidad"] for ci in c_obj["items"]),
                    decimales,
                )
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
                descuento_pct = (
                    redondear((descuento_monto / subtotal) * 100, 2) if subtotal > 0 else 0.0
                )

            base = redondear(max(0.0, subtotal - descuento_monto), decimales)

            # Normalizar y validar tramos de pago (único o mixto)
            if pagos is None:
                medio_ind = _texto(medio_pago) or "Efectivo"
                try:
                    rec_ind = float(recargo_pct or 0)
                    cuotas_ind = max(1, int(cuotas or 1)) if medio_ind == "Crédito" else 1
                except (TypeError, ValueError):
                    raise ValueError("El recargo y las cuotas deben ser numéricos") from None
                if not math.isfinite(rec_ind) or rec_ind < 0:
                    raise ValueError("El recargo no puede ser negativo")
                legs_entrada = [{
                    "medio_pago": medio_ind,
                    "monto_base": base,
                    "cuotas": cuotas_ind,
                    "recargo_pct": rec_ind if medio_ind == "Crédito" else 0.0,
                }]
            else:
                if not pagos:
                    raise ValueError("Agregá al menos un medio de pago")
                legs_entrada = list(pagos)

            legs = []
            suma_base = 0.0
            recargo_total = 0.0
            total = 0.0
            for raw in legs_entrada:
                m_pago = _texto(raw.get("medio_pago")) or "Efectivo"
                try:
                    m_base_raw = float(raw.get("monto_base") or 0)
                    r_pct = float(raw.get("recargo_pct") or 0) if m_pago == "Crédito" else 0.0
                    c_n = max(1, int(raw.get("cuotas") or 1)) if m_pago == "Crédito" else 1
                except (TypeError, ValueError):
                    raise ValueError("Los montos, cuotas y recargos de pago deben ser numéricos") from None
                if not math.isfinite(m_base_raw) or not math.isfinite(r_pct):
                    raise ValueError("Los montos y recargos de pago deben ser finitos")
                m_base = redondear(m_base_raw, decimales)
                if m_base < 0:
                    raise ValueError("El monto de cada medio de pago no puede ser negativo")
                if base > 0 and m_base == 0:
                    raise ValueError("Cada medio de pago debe tener un monto mayor a 0")
                if r_pct < 0:
                    raise ValueError("El recargo no puede ser negativo")
                r_monto = redondear(m_base * r_pct / 100, decimales)
                m_total = redondear(m_base + r_monto, decimales)
                m_cuota = redondear(m_total / c_n, decimales)
                suma_base = redondear(suma_base + m_base, decimales)
                recargo_total = redondear(recargo_total + r_monto, decimales)
                total = redondear(total + m_total, decimales)
                legs.append({
                    "medio_pago": m_pago,
                    "monto_base": m_base,
                    "cuotas": c_n,
                    "recargo_pct": redondear(r_pct, 2),
                    "recargo_monto": r_monto,
                    "monto_total": m_total,
                    "monto_cuota": m_cuota,
                })

            if abs(suma_base - base) > 1e-6:
                raise ValueError(
                    f"La suma de los pagos ({self._fmt_precio(suma_base)}) debe coincidir "
                    f"con el importe a cubrir ({self._fmt_precio(base)})"
                )

            unicos = []
            for lg in legs:
                if lg["medio_pago"] not in unicos:
                    unicos.append(lg["medio_pago"])
            if len(unicos) == 1:
                medio_resumen = unicos[0]
            else:
                medio_resumen = f"Mixto ({' + '.join(unicos)})"

            if len(legs) == 1:
                cuotas_resumen = legs[0]["cuotas"]
                monto_cuota_resumen = legs[0]["monto_cuota"]
                rec_pct_resumen = legs[0]["recargo_pct"]
            else:
                cuotas_resumen = 1
                monto_cuota_resumen = total
                rec_pct_resumen = (
                    redondear((recargo_total / base) * 100, 2) if base > 0 else 0.0
                )

            efectivo_base = redondear(
                sum(lg["monto_base"] for lg in legs if lg["medio_pago"] == "Efectivo"),
                decimales,
            )
            if efectivo_base > 0 and pagado is not None:
                try:
                    efectivo_rec_raw = float(pagado)
                except (TypeError, ValueError):
                    raise ValueError("El monto recibido en efectivo debe ser numérico") from None
                if not math.isfinite(efectivo_rec_raw):
                    raise ValueError("El monto recibido en efectivo debe ser un número válido")
                efectivo_rec = redondear(efectivo_rec_raw, decimales)
                if efectivo_rec < efectivo_base:
                    raise ValueError(
                        "El monto recibido no cubre la parte a pagar en efectivo"
                    )
                vuelto = redondear(max(0.0, efectivo_rec - efectivo_base), decimales)
                pagado_val = redondear(total + vuelto, decimales)
            else:
                pagado_val = total
                vuelto = 0.0

            fecha = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            venta_id = self.conn.execute(
                """INSERT INTO ventas
                   (fecha, subtotal, descuento_promos, descuento_pct, descuento_monto,
                    recargo_pct, recargo_monto, total, medio_pago, cuotas, monto_cuota,
                    pagado, vuelto, nota)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    fecha, subtotal, descuento_promos, descuento_pct, descuento_monto,
                    rec_pct_resumen, recargo_total, total, medio_resumen,
                    cuotas_resumen, monto_cuota_resumen, pagado_val, vuelto, _texto(nota),
                ),
            ).lastrowid

            for lg in legs:
                self.conn.execute(
                    """INSERT INTO venta_pagos
                       (venta_id, medio_pago, monto_base, cuotas, recargo_pct,
                        recargo_monto, monto_total, monto_cuota)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        venta_id, lg["medio_pago"], lg["monto_base"], lg["cuotas"],
                        lg["recargo_pct"], lg["recargo_monto"],
                        lg["monto_total"], lg["monto_cuota"],
                    ),
                )

            for actual, cant, precio_u, costo_u, desc_pr, tag_pr, linea_sub in lineas:
                desconto = 1 if actual["stock"] is not None else 0
                self.conn.execute(
                    """INSERT INTO venta_items
                       (venta_id, producto_id, codigo, nombre, precio_unitario,
                        costo_unitario, cantidad, descuento_promo, promo_etiqueta,
                        subtotal, desconto_stock)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        venta_id, actual["id"], actual["codigo"], actual["nombre"],
                        precio_u, costo_u, cant, desc_pr, tag_pr, linea_sub, desconto,
                    ),
                )
                if desconto:
                    nuevo_stock = actual["stock"] - cant
                    self.conn.execute(
                        "UPDATE productos SET stock = ?, es_ejemplo = 0 WHERE id = ?",
                        (nuevo_stock, actual["id"]),
                    )
                    self._registrar_movimiento(
                        actual["id"], actual["nombre"], "stock",
                        str(actual["stock"]), str(nuevo_stock),
                        f"Venta #{venta_id} (-{cant})", fecha=fecha,
                    )

            for c_obj, ccant, precio_c, costo_c, ahorro_c, detalle_c, sub_c in lineas_combo:
                self.conn.execute(
                    """INSERT INTO venta_items
                       (venta_id, producto_id, codigo, nombre, precio_unitario,
                        costo_unitario, cantidad, descuento_promo, promo_etiqueta,
                        subtotal, desconto_stock)
                       VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, 0)""",
                    (
                        venta_id,
                        c_obj["codigo"],
                        f"[Combo] {c_obj['nombre']}",
                        precio_c,
                        costo_c,
                        ccant,
                        ahorro_c,
                        f"Pack: {detalle_c}",
                        sub_c,
                    ),
                )
                for ci in c_obj["items"]:
                    actual_c = self.producto(ci["producto_id"])
                    if actual_c is not None and actual_c["stock"] is not None:
                        desc_u = ci["cantidad"] * ccant
                        nuevo_stk = actual_c["stock"] - desc_u
                        self.conn.execute(
                            "UPDATE productos SET stock = ?, es_ejemplo = 0 WHERE id = ?",
                            (nuevo_stk, actual_c["id"]),
                        )
                        self.conn.execute(
                            """INSERT INTO venta_combo_stock (venta_id, producto_id, cantidad)
                               VALUES (?, ?, ?)""",
                            (venta_id, actual_c["id"], desc_u),
                        )
                        self._registrar_movimiento(
                            actual_c["id"],
                            actual_c["nombre"],
                            "stock",
                            str(actual_c["stock"]),
                            str(nuevo_stk),
                            f"Venta #{venta_id} · Combo «{c_obj['nombre']}» (-{desc_u})",
                            fecha=fecha,
                        )

        return self.venta_detalle(venta_id)

    def ventas(
        self,
        desde: str = "",
        hasta: str = "",
        incluir_anuladas: bool = True,
        limite: int = 300,
    ) -> list[dict]:
        clausulas, params = [], []
        if desde:
            clausulas.append("substr(v.fecha, 1, 10) >= ?")
            params.append(desde)
        if hasta:
            clausulas.append("substr(v.fecha, 1, 10) <= ?")
            params.append(hasta)
        if not incluir_anuladas:
            clausulas.append("v.anulada = 0")
        where = f"WHERE {' AND '.join(clausulas)}" if clausulas else ""
        sql = f"""
            SELECT v.*,
                   COALESCE(SUM(vi.cantidad), 0) AS unidades,
                   COUNT(vi.id) AS renglones
            FROM ventas v
            LEFT JOIN venta_items vi ON vi.venta_id = v.id
            {where}
            GROUP BY v.id
            ORDER BY v.id DESC
            LIMIT ?
        """
        params.append(int(limite))
        return [dict(f) for f in self.conn.execute(sql, params)]

    def venta_detalle(self, venta_id: int) -> dict | None:
        fila = self.conn.execute(
            "SELECT * FROM ventas WHERE id = ?", (venta_id,)
        ).fetchone()
        if not fila:
            return None
        datos = dict(fila)
        datos["items"] = [
            dict(i) for i in self.conn.execute(
                "SELECT * FROM venta_items WHERE venta_id = ? ORDER BY id",
                (venta_id,),
            )
        ]
        datos["pagos"] = [
            dict(p) for p in self.conn.execute(
                "SELECT * FROM venta_pagos WHERE venta_id = ? ORDER BY id",
                (venta_id,),
            )
        ]
        return datos

    def anular_venta(self, venta_id: int, motivo: str = "Anulación de venta") -> dict:
        with self.conn:
            fila = self.conn.execute(
                "SELECT * FROM ventas WHERE id = ?", (venta_id,)
            ).fetchone()
            if fila is None:
                raise ValueError("La venta no existe")
            venta = dict(fila)
            if venta["anulada"]:
                raise ValueError("Esa venta ya está anulada")
            ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.conn.execute(
                "UPDATE ventas SET anulada = 1, fecha_anulacion = ? WHERE id = ?",
                (ahora, venta_id),
            )
            items = self.conn.execute(
                "SELECT * FROM venta_items WHERE venta_id = ?", (venta_id,)
            ).fetchall()
            for item in items:
                if item["desconto_stock"] and item["producto_id"] is not None:
                    p = self.producto(item["producto_id"])
                    if p is not None and p["stock"] is not None:
                        nuevo = p["stock"] + item["cantidad"]
                        self.conn.execute(
                            "UPDATE productos SET stock = ?, es_ejemplo = 0 WHERE id = ?",
                            (nuevo, p["id"]),
                        )
                        self._registrar_movimiento(
                            p["id"], p["nombre"], "stock",
                            str(p["stock"]), str(nuevo),
                            f"Anulación venta #{venta_id} (+{item['cantidad']})", fecha=ahora,
                        )
            comp_combos = self.conn.execute(
                "SELECT producto_id, cantidad FROM venta_combo_stock WHERE venta_id = ?",
                (venta_id,),
            ).fetchall()
            for comp in comp_combos:
                p = self.producto(comp["producto_id"])
                if p is not None and p["stock"] is not None:
                    nuevo = p["stock"] + comp["cantidad"]
                    self.conn.execute(
                        "UPDATE productos SET stock = ?, es_ejemplo = 0 WHERE id = ?",
                        (nuevo, p["id"]),
                    )
                    self._registrar_movimiento(
                        p["id"],
                        p["nombre"],
                        "stock",
                        str(p["stock"]),
                        str(nuevo),
                        f"Anulación venta #{venta_id} (combo +{comp['cantidad']})",
                        fecha=ahora,
                    )
            self._registrar_movimiento(
                None, f"Venta #{venta_id}", "ajuste",
                self._fmt_precio(venta["total"]), "Anulada", motivo, fecha=ahora,
            )
        return self.venta_detalle(venta_id)

    def resumen_ventas(self, periodo: str = "dia", referencia: str | None = None) -> dict:
        """Resumen de ventas por 'dia', 'mes' o 'todo' desglosado por venta_pagos."""
        decimales = self._decimales()
        if periodo == "dia":
            ref = referencia or datetime.now().strftime("%Y-%m-%d")
            filtro = "substr(fecha, 1, 10) = ?"
            filtro_v = "substr(v.fecha, 1, 10) = ?"
            params = (ref,)
        elif periodo == "mes":
            ref = referencia or datetime.now().strftime("%Y-%m")
            filtro = "substr(fecha, 1, 7) = ?"
            filtro_v = "substr(v.fecha, 1, 7) = ?"
            params = (ref,)
        else:
            ref = ""
            filtro = "1=1"
            filtro_v = "1=1"
            params = ()

        filas = [
            dict(f) for f in self.conn.execute(
                f"SELECT * FROM ventas WHERE {filtro} ORDER BY id DESC", params
            )
        ]

        cantidad = anuladas = 0
        subtotal = descuentos = descuento_promos = recargos = total = 0.0
        por_dia_map: dict[str, dict] = {}

        for v in filas:
            if v["anulada"]:
                anuladas += 1
                continue
            cantidad += 1
            subtotal += v["subtotal"]
            descuentos += v["descuento_monto"]
            descuento_promos += v.get("descuento_promos") or 0.0
            recargos += v["recargo_monto"]
            total += v["total"]

            dia = v["fecha"][:10]
            gd = por_dia_map.setdefault(dia, {"dia": dia, "cantidad": 0, "total": 0.0})
            gd["cantidad"] += 1
            gd["total"] += v["total"]

        pagos_activos = self.conn.execute(
            f"""SELECT vp.venta_id, vp.medio_pago, vp.monto_total
                FROM venta_pagos vp
                JOIN ventas v ON v.id = vp.venta_id
                WHERE v.anulada = 0 AND {filtro_v}""",
            params,
        ).fetchall()
        por_medio_sets: dict[str, set[int]] = {}
        por_medio: dict[str, dict] = {}
        for pg in pagos_activos:
            medio = pg["medio_pago"]
            grupo = por_medio.setdefault(medio, {"cantidad": 0, "total": 0.0})
            grupo["total"] += pg["monto_total"]
            por_medio_sets.setdefault(medio, set()).add(pg["venta_id"])
        for medio, grupo in por_medio.items():
            grupo["cantidad"] = len(por_medio_sets[medio])
            grupo["total"] = redondear(grupo["total"], decimales)

        items_activos = self.conn.execute(
            f"""SELECT vi.cantidad, vi.subtotal, vi.costo_unitario,
                       v.subtotal AS v_subtotal, v.descuento_monto AS v_desc
                FROM venta_items vi
                JOIN ventas v ON v.id = vi.venta_id
                WHERE v.anulada = 0 AND {filtro_v}""",
            params,
        ).fetchall()

        unidades = items_con_costo = 0
        costo_estimado = ganancia_estimada = 0.0
        for item in items_activos:
            unidades += item["cantidad"]
            if item["costo_unitario"] > 0:
                factor_desc = (
                    (item["v_subtotal"] - item["v_desc"]) / item["v_subtotal"]
                    if item["v_subtotal"] > 0 else 1.0
                )
                costo_linea = item["costo_unitario"] * item["cantidad"]
                ingreso_linea = item["subtotal"] * factor_desc
                costo_estimado += costo_linea
                ganancia_estimada += ingreso_linea - costo_linea
                items_con_costo += 1

        por_dia = []
        for dia in sorted(por_dia_map.keys(), reverse=True):
            gd = por_dia_map[dia]
            por_dia.append({
                "dia": dia,
                "cantidad": gd["cantidad"],
                "total": redondear(gd["total"], decimales),
            })

        total_r = redondear(total, decimales)
        return {
            "periodo": periodo,
            "referencia": ref,
            "cantidad": cantidad,
            "anuladas": anuladas,
            "unidades": unidades,
            "subtotal": redondear(subtotal, decimales),
            "descuentos": redondear(descuentos, decimales),
            "descuento_promos": redondear(descuento_promos, decimales),
            "recargos": redondear(recargos, decimales),
            "total": total_r,
            "ticket_promedio": redondear(total_r / cantidad, decimales) if cantidad else 0.0,
            "costo_estimado": redondear(costo_estimado, decimales),
            "ganancia_estimada": redondear(ganancia_estimada, decimales),
            "items_con_costo": items_con_costo,
            "por_medio": por_medio,
            "por_dia": por_dia,
        }

    # ---------- altas y cambios ----------
    @staticmethod
    def _limpiar(datos: dict, decimales: int | None = None) -> dict:
        try:
            precio_raw = float(datos.get("precio") or 0)
            costo_raw = float(datos.get("costo") or 0)
        except (TypeError, ValueError):
            raise ValueError("El precio y el costo deben ser números válidos") from None
        if not math.isfinite(precio_raw) or not math.isfinite(costo_raw):
            raise ValueError("El precio y el costo deben ser números finitos")
        precio_r = redondear(precio_raw) if decimales is None else redondear(precio_raw, decimales)
        costo_r = redondear(costo_raw) if decimales is None else redondear(costo_raw, decimales)
        limpio = {
            "codigo": normalizar_codigo(datos.get("codigo")),
            "nombre": _texto(datos.get("nombre")),
            "categoria": _texto(datos.get("categoria")),
            "precio": precio_r,
            "costo": costo_r,
            "stock": _validar_entero_opcional(datos.get("stock"), "El stock"),
            "stock_min": _validar_entero_opcional(datos.get("stock_min"), "El stock mínimo"),
            "disponible": int(bool(datos.get("disponible", 1))),
            "nota": _texto(datos.get("nota")),
        }
        if not limpio["nombre"]:
            raise ValueError("El nombre es obligatorio")
        if limpio["precio"] < 0:
            raise ValueError("El precio no puede ser negativo")
        if limpio["costo"] < 0:
            raise ValueError("El costo no puede ser negativo")
        return limpio

    def _validar_codigo_no_combo(self, codigo: str) -> None:
        if not codigo:
            return
        fila = self.conn.execute(
            "SELECT nombre FROM combos WHERE codigo = ? COLLATE NOCASE AND codigo <> ''",
            (codigo,),
        ).fetchone()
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
        pid = self._ejecutar(
            f"INSERT INTO productos ({columnas}, es_ejemplo) VALUES ({marcas})",
            [d[c] for c in CAMPOS] + [int(ejemplo)],
        ).lastrowid
        if not ejemplo:
            resumen = [f"Precio {self._fmt_precio(d['precio'])}"]
            if d["costo"]:
                resumen.append(f"Costo {self._fmt_costo(d['costo'])}")
            resumen.append(f"Stock {self._fmt_stock(d['stock'])}")
            self._registrar_movimiento(
                pid, d["nombre"], "ajuste", "—", " · ".join(resumen), motivo
            )
        return pid

    def _aplicar_actualizacion(self, pid: int, datos: dict, motivo: str = "") -> None:
        """Actualización parcial: mezcla los campos nuevos con los actuales y registra historial."""
        actual = self.producto(pid)
        if actual is None:
            raise ValueError("El producto ya no existe")
        decimales = self._decimales()
        d = self._limpiar({**actual, **datos}, decimales=decimales)
        if d["codigo"] != normalizar_codigo(actual["codigo"]):
            self._validar_codigo_no_combo(d["codigo"])
        asignaciones = ", ".join(f"{c} = ?" for c in CAMPOS)
        self._ejecutar(
            f"UPDATE productos SET {asignaciones}, es_ejemplo = 0 WHERE id = ?",
            [d[c] for c in CAMPOS] + [pid],
        )

        nombre = d["nombre"]
        if redondear(actual["precio"], decimales) != d["precio"]:
            self._registrar_movimiento(
                pid, nombre, "precio",
                self._fmt_precio(actual["precio"]),
                self._fmt_precio(d["precio"]),
                motivo or "Edición de precio",
            )
        costo_ant = actual.get("costo") or 0
        if redondear(costo_ant, decimales) != d["costo"]:
            self._registrar_movimiento(
                pid, nombre, "costo",
                self._fmt_costo(costo_ant),
                self._fmt_costo(d["costo"]),
                motivo or "Edición de costo",
            )
        if actual["stock"] != d["stock"]:
            self._registrar_movimiento(
                pid, nombre, "stock",
                self._fmt_stock(actual["stock"]),
                self._fmt_stock(d["stock"]),
                motivo or "Edición de stock",
            )
        if int(bool(actual["disponible"])) != d["disponible"]:
            self._registrar_movimiento(
                pid, nombre, "venta",
                self._fmt_venta(actual["disponible"]),
                self._fmt_venta(d["disponible"]),
                motivo or "Cambio de disponibilidad",
            )
        antes_otros, despues_otros = [], []
        for campo, etiqueta in ETIQUETAS_AJUSTE.items():
            v_ant = actual.get(campo)
            v_nvo = d[campo]
            if v_ant != v_nvo:
                antes_otros.append(f"{etiqueta}: {'—' if v_ant in (None, '') else v_ant}")
                despues_otros.append(f"{etiqueta}: {'—' if v_nvo in (None, '') else v_nvo}")
        if antes_otros:
            self._registrar_movimiento(
                pid, nombre, "ajuste",
                " | ".join(antes_otros),
                " | ".join(despues_otros),
                motivo or "Edición de datos",
            )

    def agregar(self, datos: dict, motivo: str = "Alta de producto") -> int:
        with self.conn:
            return self._insertar(datos, motivo=motivo)

    def actualizar(self, pid: int, datos: dict, motivo: str = "") -> None:
        """Cambios parciales: solo se aplican las claves presentes en `datos`."""
        with self.conn:
            self._aplicar_actualizacion(pid, datos, motivo=motivo)

    def importar(
        self,
        nuevos: list[dict],
        cambios: list[tuple[int, dict]],
        motivo_nuevo: str = "Importación / carga masiva",
        motivo_cambio: str = "Importación",
    ) -> None:
        """Todo o nada: si una fila falla, no se guarda ninguna."""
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
            detalle = (
                f"Precio {self._fmt_precio(actual['precio'])} · "
                f"Stock {self._fmt_stock(actual['stock'])}"
            )
            self._registrar_movimiento(
                pid, actual["nombre"], "ajuste", detalle, "Eliminado", motivo
            )
            self.conn.execute("DELETE FROM promos WHERE producto_id = ?", (pid,))
            self.conn.execute(
                "UPDATE combos SET activo = 0 "
                "WHERE id IN (SELECT combo_id FROM combo_items WHERE producto_id = ?)",
                (pid,),
            )
            self.conn.execute("DELETE FROM combo_items WHERE producto_id = ?", (pid,))
            self.conn.execute(
                "UPDATE combos SET activo = 0 "
                "WHERE id NOT IN (SELECT DISTINCT combo_id FROM combo_items)"
            )
            self.conn.execute("DELETE FROM productos WHERE id = ?", (pid,))

    def cambiar_stock(self, pid: int, delta: int, motivo: str = "") -> bool:
        with self.conn:
            p = self.producto(pid)
            if p is None or (p["stock"] is None and delta < 0):
                return False
            nuevo = max(0, (p["stock"] or 0) + delta)
            if p["stock"] is not None and p["stock"] == nuevo:
                return False
            etiqueta = motivo or (f"Ajuste rápido ({delta:+d})" if delta else "Ajuste rápido")
            self._aplicar_actualizacion(pid, {"stock": nuevo}, motivo=etiqueta)
            return True

    def cambiar_disponible(
        self, pid: int, disponible: bool, motivo: str = "Switch de venta"
    ) -> bool:
        """Devuelve True si, al activarlo con stock 0, dejó de contar unidades."""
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

    def aplicar_precios(
        self, cambios: list[tuple[int, float]], motivo: str = "Ajuste masivo %"
    ) -> None:
        decimales = self._decimales()
        with self.conn:
            for pid, nuevo in cambios:
                actual = self.producto(pid)
                if actual is None:
                    continue
                try:
                    nuevo_raw = float(nuevo)
                except (TypeError, ValueError):
                    raise ValueError("El precio debe ser un número válido") from None
                if not math.isfinite(nuevo_raw) or nuevo_raw < 0:
                    raise ValueError("El precio debe ser un número válido y no negativo")
                nuevo_r = redondear(nuevo_raw, decimales)
                self.conn.execute(
                    "UPDATE productos SET precio = ?, es_ejemplo = 0 WHERE id = ?",
                    (nuevo_r, pid),
                )
                if redondear(actual["precio"], decimales) != nuevo_r:
                    self._registrar_movimiento(
                        pid, actual["nombre"], "precio",
                        self._fmt_precio(actual["precio"]),
                        self._fmt_precio(nuevo_r),
                        motivo,
                    )

    def cantidad_ejemplos(self) -> int:
        return self.conn.execute(
            "SELECT COUNT(*) FROM productos WHERE es_ejemplo = 1"
        ).fetchone()[0]

    def vaciar_ejemplos(self) -> None:
        with self.conn:
            self.conn.execute(
                "DELETE FROM promos WHERE producto_id IN "
                "(SELECT id FROM productos WHERE es_ejemplo = 1)"
            )
            self.conn.execute(
                "UPDATE combos SET activo = 0 "
                "WHERE id IN ("
                "    SELECT ci.combo_id FROM combo_items ci "
                "    JOIN productos p ON p.id = ci.producto_id "
                "    WHERE p.es_ejemplo = 1"
                ")"
            )
            self.conn.execute(
                "DELETE FROM combo_items WHERE producto_id IN "
                "(SELECT id FROM productos WHERE es_ejemplo = 1)"
            )
            self.conn.execute(
                "UPDATE combos SET activo = 0 "
                "WHERE id NOT IN (SELECT DISTINCT combo_id FROM combo_items)"
            )
            self.conn.execute("DELETE FROM productos WHERE es_ejemplo = 1")

    # ---------- copias de seguridad ----------
    def carpeta_copias(self) -> Path:
        carpeta = self.ruta.parent / "copias"
        carpeta.mkdir(parents=True, exist_ok=True)
        return carpeta

    def listar_copias(self) -> list[Path]:
        carpeta = self.ruta.parent / "copias"
        if not carpeta.exists():
            return []
        copias = [p for p in carpeta.glob("*.db") if p.is_file()]
        return sorted(copias, key=lambda p: (p.stat().st_mtime, p.name), reverse=True)

    def crear_copia(self, prefijo: str = "manual") -> Path:
        if self.conn.in_transaction:
            self.conn.commit()
        destino = self.carpeta_copias() / f"{prefijo}_{datetime.now():%Y%m%d_%H%M%S_%f}.db"
        with closing(sqlite3.connect(destino)) as copia:
            self.conn.backup(copia)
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
        try:
            carpeta.mkdir(parents=True, exist_ok=True)
            if origen is not None:
                origen_path = Path(origen)
                destino = carpeta / origen_path.name
                if origen_path.resolve() != destino.resolve():
                    shutil.copy2(origen_path, destino)
            else:
                if self.conn.in_transaction:
                    self.conn.commit()
                destino = carpeta / f"auto_{datetime.now():%Y%m%d_%H%M%S_%f}.db"
                with closing(sqlite3.connect(destino)) as copia:
                    self.conn.backup(copia)
        except (OSError, sqlite3.Error) as err:
            raise ValueError(f"No se pudo guardar la copia externa: {err}") from None
        try:
            max_ext = int(self.ajuste("respaldo_max") or MAX_COPIAS_AUTO)
        except ValueError:
            max_ext = MAX_COPIAS_AUTO
        _recortar_copias_auto(carpeta, max_ext)
        self.guardar_ajustes(
            respaldo_ultimo=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            respaldo_ultimo_error="",
        )
        return destino

    def listar_copias_todas(self) -> list[tuple[str, Path]]:
        resultado: list[tuple[str, Path]] = [
            ("Local", p) for p in self.listar_copias()
        ]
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

        def _orden(par: tuple[str, Path]):
            try:
                return (par[1].stat().st_mtime, par[1].name)
            except OSError:
                return (0.0, par[1].name)

        return sorted(resultado, key=_orden, reverse=True)

    def restaurar_copia(self, origen: Path) -> Path:
        """Valida el archivo, respalda el estado actual y recién entonces restaura."""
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