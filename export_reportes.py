"""Exportación de ventas, ítems, pagos e historial de movimientos a Excel (.xlsx) y CSV."""
import csv
from datetime import datetime, timedelta
from pathlib import Path

from utils import data_dir

try:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    OPENPYXL_OK = True
except ImportError:
    OPENPYXL_OK = False


def carpeta_exportaciones() -> Path:
    carpeta = data_dir() / "exportaciones"
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


def rango_periodo(clave: str) -> tuple[str, str]:
    """Devuelve (desde_iso, hasta_iso) según período ('dia', '7d', '30d', 'mes', 'todo')."""
    hoy = datetime.now().date()
    if clave == "dia":
        iso = hoy.isoformat()
        return iso, iso
    if clave == "7d":
        return (hoy - timedelta(days=6)).isoformat(), hoy.isoformat()
    if clave == "30d":
        return (hoy - timedelta(days=29)).isoformat(), hoy.isoformat()
    if clave == "mes":
        return hoy.replace(day=1).isoformat(), hoy.isoformat()
    return "", ""


def _decimales(db) -> int:
    try:
        return max(0, int(db.ajuste("decimales") or 0))
    except (TypeError, ValueError):
        return 0


def _exigir_openpyxl() -> None:
    if not OPENPYXL_OK:
        raise RuntimeError(
            "Falta instalar openpyxl para exportar en Excel (.xlsx).\n"
            r"Ejecutá en cmd: .venv\Scripts\python -m pip install openpyxl"
            "\n(O elegí formato CSV, que no requiere librerías extra.)"
        )


def _separar_fecha_hora(iso: str) -> tuple[str, str]:
    try:
        dt = datetime.strptime(iso, "%Y-%m-%d %H:%M:%S")
        return dt.strftime("%d/%m/%Y"), dt.strftime("%H:%M:%S")
    except (ValueError, TypeError):
        s = str(iso or "")
        return (s[:10], s[11:19]) if len(s) >= 10 else (s, "")


def _fmt_csv_val(valor, decimales: int) -> str:
    if valor is None:
        return ""
    if isinstance(valor, bool):
        return "Sí" if valor else "No"
    if isinstance(valor, float):
        if decimales == 0 and valor.is_integer():
            return str(int(valor))
        return f"{valor:.{decimales}f}".replace(".", ",")
    return str(valor)


def _filas_ventas(ventas: list[dict]) -> tuple[list[str], list[list]]:
    headers = [
        "N° venta", "Fecha", "Hora", "Estado", "Unidades", "Renglones",
        "Medio de pago", "Subtotal", "Desc. promos", "Desc. %", "Desc. $",
        "Recargo %", "Recargo $", "Total", "Pagado", "Vuelto", "Nota", "Fecha anulación",
    ]
    filas = []
    for v in ventas:
        f_txt, h_txt = _separar_fecha_hora(v["fecha"])
        f_anu = ""
        if v.get("fecha_anulacion"):
            fa, ha = _separar_fecha_hora(v["fecha_anulacion"])
            f_anu = f"{fa} {ha}".strip()
        filas.append([
            int(v["id"]),
            f_txt,
            h_txt,
            "Anulada" if v["anulada"] else "Activa",
            int(v.get("unidades") or 0),
            int(v.get("renglones") or 0),
            v["medio_pago"],
            float(v.get("subtotal") or 0),
            float(v.get("descuento_promos") or 0),
            float(v.get("descuento_pct") or 0),
            float(v.get("descuento_monto") or 0),
            float(v.get("recargo_pct") or 0),
            float(v.get("recargo_monto") or 0),
            float(v.get("total") or 0),
            float(v.get("pagado") or 0),
            float(v.get("vuelto") or 0),
            v.get("nota") or "",
            f_anu,
        ])
    return headers, filas


def _filas_items(items: list[dict]) -> tuple[list[str], list[list]]:
    headers = [
        "N° venta", "Fecha", "Hora", "Estado venta", "Código", "Producto",
        "Cantidad", "Precio unit.", "Costo unit.", "Desc. promo", "Promo",
        "Subtotal", "Descontó stock",
    ]
    filas = []
    for i in items:
        f_txt, h_txt = _separar_fecha_hora(i["fecha"])
        filas.append([
            int(i["venta_id"]),
            f_txt,
            h_txt,
            "Anulada" if i["anulada"] else "Activa",
            i.get("codigo") or "",
            i["nombre"],
            int(i["cantidad"]),
            float(i.get("precio_unitario") or 0),
            float(i.get("costo_unitario") or 0),
            float(i.get("descuento_promo") or 0),
            i.get("promo_etiqueta") or "",
            float(i.get("subtotal") or 0),
            "Sí" if i.get("desconto_stock") else "No",
        ])
    return headers, filas


def _filas_pagos(pagos: list[dict]) -> tuple[list[str], list[list]]:
    headers = [
        "N° venta", "Fecha", "Hora", "Estado venta", "Medio de pago",
        "Monto base", "Cuotas", "Recargo %", "Recargo $", "Total tramo", "Valor cuota",
    ]
    filas = []
    for p in pagos:
        f_txt, h_txt = _separar_fecha_hora(p["fecha"])
        filas.append([
            int(p["venta_id"]),
            f_txt,
            h_txt,
            "Anulada" if p["anulada"] else "Activa",
            p["medio_pago"],
            float(p.get("monto_base") or 0),
            int(p.get("cuotas") or 1),
            float(p.get("recargo_pct") or 0),
            float(p.get("recargo_monto") or 0),
            float(p.get("monto_total") or 0),
            float(p.get("monto_cuota") or 0),
        ])
    return headers, filas


def _filas_movimientos(movs: list[dict]) -> tuple[list[str], list[list]]:
    headers = [
        "ID", "Fecha", "Hora", "Tipo", "ID producto", "Producto",
        "Valor anterior", "Valor nuevo", "Motivo",
    ]
    filas = []
    for m in movs:
        f_txt, h_txt = _separar_fecha_hora(m["fecha"])
        filas.append([
            int(m["id"]),
            f_txt,
            h_txt,
            m["tipo"],
            "" if m["producto_id"] is None else int(m["producto_id"]),
            m["producto_nombre"],
            m.get("valor_anterior") or "",
            m.get("valor_nuevo") or "",
            m.get("motivo") or "",
        ])
    return headers, filas


def _escribir_csv(ruta: Path, headers: list[str], filas: list[list], decimales: int) -> Path:
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(f"{ruta.name}.part")
    try:
        with open(temporal, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(headers)
            for fila in filas:
                w.writerow([_fmt_csv_val(v, decimales) for v in fila])
        temporal.replace(ruta)
    except Exception:
        temporal.unlink(missing_ok=True)
        raise
    return ruta


def _guardar_workbook_atomico(wb, ruta: Path) -> Path:
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(f"{ruta.name}.part")
    try:
        wb.save(temporal)
        temporal.replace(ruta)
    except Exception:
        temporal.unlink(missing_ok=True)
        raise
    return ruta


def _escribir_hoja_xlsx(
    ws,
    headers: list[str],
    filas: list[list],
    cols_moneda: set[int] | None = None,
    cols_pct: set[int] | None = None,
    decimales: int = 0,
    fila_total: list | None = None,
) -> None:
    fill_head = PatternFill("solid", fgColor="1E293B")
    font_head = Font(bold=True, color="FFFFFF", size=10)
    fill_tot = PatternFill("solid", fgColor="E2E8F0")
    font_tot = Font(bold=True, color="0F172A", size=10)
    fmt_mon = "#,##0" if decimales == 0 else f"#,##0.{'0' * decimales}"
    cols_moneda = cols_moneda or set()
    cols_pct = cols_pct or set()

    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = fill_head
        cell.font = font_head
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 22
    ws.freeze_panes = "A2"

    for row_idx, fila in enumerate(filas, start=2):
        for col_idx, val in enumerate(fila, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=val)
            if isinstance(val, str) and val.startswith("="):
                cell.data_type = "s"
            elif col_idx in cols_moneda and isinstance(val, (int, float)):
                cell.number_format = fmt_mon
            elif col_idx in cols_pct and isinstance(val, (int, float)):
                cell.number_format = '0.##"%"'

    if fila_total is not None:
        r_tot = len(filas) + 2
        for col_idx, val in enumerate(fila_total, start=1):
            cell = ws.cell(row=r_tot, column=col_idx, value=val)
            cell.fill = fill_tot
            cell.font = font_tot
            if isinstance(val, str) and val.startswith("="):
                cell.data_type = "s"
            elif col_idx in cols_moneda and isinstance(val, (int, float)):
                cell.number_format = fmt_mon

    for col_idx, header in enumerate(headers, start=1):
        max_len = len(str(header))
        for fila in filas[:400]:
            val = fila[col_idx - 1]
            max_len = max(max_len, len(str(val or "")))
        if fila_total is not None:
            max_len = max(max_len, len(str(fila_total[col_idx - 1] or "")))
        ws.column_dimensions[get_column_letter(col_idx)].width = min(46, max(10, max_len + 3))


def exportar_ventas_xlsx(
    db,
    ruta: Path,
    desde: str = "",
    hasta: str = "",
    incluir_anuladas: bool = True,
) -> tuple[Path, dict]:
    _exigir_openpyxl()
    decimales = _decimales(db)
    ventas = db.ventas_para_exportar(desde=desde, hasta=hasta, incluir_anuladas=incluir_anuladas)
    items = db.venta_items_para_exportar(desde=desde, hasta=hasta, incluir_anuladas=incluir_anuladas)
    pagos = db.venta_pagos_para_exportar(desde=desde, hasta=hasta, incluir_anuladas=incluir_anuladas)

    wb = openpyxl.Workbook()
    h_v, f_v = _filas_ventas(ventas)
    activas = [v for v in ventas if not v["anulada"]]
    fila_tot = [
        "TOTALES", "(solo activas)", "", f"{len(activas)} activas",
        sum(int(v.get("unidades") or 0) for v in activas), "",
        "",
        sum(float(v.get("subtotal") or 0) for v in activas),
        sum(float(v.get("descuento_promos") or 0) for v in activas),
        "",
        sum(float(v.get("descuento_monto") or 0) for v in activas),
        "",
        sum(float(v.get("recargo_monto") or 0) for v in activas),
        sum(float(v.get("total") or 0) for v in activas),
        sum(float(v.get("pagado") or 0) for v in activas),
        sum(float(v.get("vuelto") or 0) for v in activas),
        "", "",
    ]
    ws_v = wb.active
    ws_v.title = "Ventas"
    _escribir_hoja_xlsx(
        ws_v, h_v, f_v,
        cols_moneda={8, 9, 11, 13, 14, 15, 16},
        cols_pct={10, 12},
        decimales=decimales,
        fila_total=fila_tot,
    )

    h_i, f_i = _filas_items(items)
    ws_i = wb.create_sheet("Detalle ítems")
    _escribir_hoja_xlsx(ws_i, h_i, f_i, cols_moneda={8, 9, 10, 12}, decimales=decimales)

    h_p, f_p = _filas_pagos(pagos)
    ws_p = wb.create_sheet("Pagos")
    _escribir_hoja_xlsx(ws_p, h_p, f_p, cols_moneda={6, 9, 10, 11}, cols_pct={8}, decimales=decimales)

    destino = _guardar_workbook_atomico(wb, Path(ruta))
    return destino, {"ventas": len(ventas), "items": len(items), "pagos": len(pagos)}


def exportar_ventas_csv(
    db,
    ruta: Path,
    parte: str = "ventas",
    desde: str = "",
    hasta: str = "",
    incluir_anuladas: bool = True,
) -> tuple[Path, int]:
    decimales = _decimales(db)
    if parte == "items":
        datos = db.venta_items_para_exportar(desde=desde, hasta=hasta, incluir_anuladas=incluir_anuladas)
        h, f = _filas_items(datos)
    elif parte == "pagos":
        datos = db.venta_pagos_para_exportar(desde=desde, hasta=hasta, incluir_anuladas=incluir_anuladas)
        h, f = _filas_pagos(datos)
    else:
        datos = db.ventas_para_exportar(desde=desde, hasta=hasta, incluir_anuladas=incluir_anuladas)
        h, f = _filas_ventas(datos)
    _escribir_csv(ruta, h, f, decimales)
    return Path(ruta), len(f)


def exportar_ventas_csv_lote(
    db,
    carpeta: Path,
    desde: str = "",
    hasta: str = "",
    incluir_anuladas: bool = True,
) -> list[Path]:
    sello = datetime.now().strftime("%Y%m%d_%H%M%S")
    carpeta = Path(carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)
    rutas = []
    for parte in ("ventas", "items", "pagos"):
        dest = carpeta / f"ventas_{parte}_{sello}.csv"
        r, _ = exportar_ventas_csv(db, dest, parte=parte, desde=desde, hasta=hasta, incluir_anuladas=incluir_anuladas)
        rutas.append(r)
    return rutas


def exportar_historial_xlsx(
    db,
    ruta: Path,
    desde: str = "",
    hasta: str = "",
    tipo: str | None = None,
) -> tuple[Path, int]:
    _exigir_openpyxl()
    movs = db.movimientos_para_exportar(desde=desde, hasta=hasta, tipo=tipo)
    h, f = _filas_movimientos(movs)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Historial"
    _escribir_hoja_xlsx(ws, h, f)
    destino = _guardar_workbook_atomico(wb, Path(ruta))
    return destino, len(f)


def exportar_historial_csv(
    db,
    ruta: Path,
    desde: str = "",
    hasta: str = "",
    tipo: str | None = None,
) -> tuple[Path, int]:
    decimales = _decimales(db)
    movs = db.movimientos_para_exportar(desde=desde, hasta=hasta, tipo=tipo)
    h, f = _filas_movimientos(movs)
    _escribir_csv(ruta, h, f, decimales)
    return Path(ruta), len(f)