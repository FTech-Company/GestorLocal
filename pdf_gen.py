"""Generación de tickets térmicos, comprobantes A4, etiquetas (Code 128/QR) y carteles PDF."""
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from database import etiqueta_promo, normalizar_codigo
from utils import data_dir, formato_moneda

try:
    from reportlab.graphics import renderPDF
    from reportlab.graphics.barcode import code128, qr
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfgen import canvas

    REPORTLAB_OK = True
except ImportError:
    REPORTLAB_OK = False

_REEMPLAZOS_PDF = {
    "\u2212": "-",
    "\u2013": "-",
    "\u2014": "-",
    "\u2026": "...",
    "\u2265": ">=",
    "\u2264": "<=",
    "\u2192": "->",
    "\u00a0": " ",
    "\u201c": '"',
    "\u201d": '"',
    "\u2018": "'",
    "\u2019": "'",
}

PRESETS_ETIQUETAS = {
    "pequena": ("Pequeña (48×28 mm · 36/hoja)", 4, 9, 47.0, 28.0, 2.0, 2.0),
    "mediana": ("Mediana (64×33 mm · 24/hoja)", 3, 8, 64.0, 33.0, 2.0, 2.0),
    "grande": ("Grande (96×45 mm · 12/hoja)", 2, 6, 96.0, 45.0, 2.0, 2.0),
}

PRESETS_CARTELES = {
    "gondola": ("Góndola (8/hoja · 2×4)", 2, 4, 96.0, 66.0, 4.0, 4.0),
    "oferta": ("Oferta media hoja (2/hoja)", 1, 2, 190.0, 135.0, 0.0, 7.0),
    "grande": ("Cartel grande (1/hoja)", 1, 1, 190.0, 275.0, 0.0, 0.0),
}


def _exigir_reportlab() -> None:
    if not REPORTLAB_OK:
        raise RuntimeError(
            "Falta instalar reportlab.\n"
            r"Ejecutá en cmd: .venv\Scripts\pip install reportlab"
        )


def _pdf_txt(valor) -> str:
    """Normaliza texto para fuentes Type-1 WinAnsi (Helvetica/Courier)."""
    s = str(valor or "")
    for origen, dest in _REEMPLAZOS_PDF.items():
        s = s.replace(origen, dest)
    return s.encode("cp1252", errors="ignore").decode("cp1252").strip()


def _fmt_fecha(iso: str) -> str:
    try:
        return datetime.strptime(iso, "%Y-%m-%d %H:%M:%S").strftime("%d/%m/%Y %H:%M")
    except (ValueError, TypeError):
        return _pdf_txt(iso)


def _tamano_ajuste(
    texto: str, fuente: str, max_ancho: float, tam_max: float, tam_min: float = 8.0
) -> float:
    tam = float(tam_max)
    while tam > tam_min and pdfmetrics.stringWidth(texto, fuente, tam) > max_ancho:
        tam -= 0.8
    return tam


def _valor_codigo(producto: dict) -> tuple[str, bool]:
    raw = normalizar_codigo(producto.get("codigo", ""))
    if raw:
        return raw, False
    return f"P{int(producto['id']):05d}", True


def _ascii_barcode(texto: str) -> str:
    limpio = re.sub(r"[^\x20-\x7e]", "", str(texto or "")).strip()
    return limpio or "000000"


def _dibujar_qr(c, valor: str, x: float, y: float, lado: float) -> None:
    qw = qr.QrCodeWidget(_pdf_txt(valor) or "0", barBorder=1)
    x0, y0, x1, y1 = qw.getBounds()
    w, h = max(1.0, x1 - x0), max(1.0, y1 - y0)
    sx, sy = lado / w, lado / h
    d = Drawing(lado, lado, transform=[sx, 0, 0, sy, -x0 * sx, -y0 * sy])
    d.add(qw)
    renderPDF.draw(d, c, x, y)


def _dibujar_code128(c, valor: str, x: float, y: float, max_ancho: float, alto: float) -> None:
    data = _ascii_barcode(valor)
    bc = code128.Code128(data, barHeight=alto, barWidth=0.95, humanReadable=False, quiet=False)
    if bc.width > max_ancho and bc.width > 0:
        nuevo_bw = max(0.35, 0.95 * (max_ancho / bc.width))
        bc = code128.Code128(data, barHeight=alto, barWidth=nuevo_bw, humanReadable=False, quiet=False)
    if bc.width > max_ancho and bc.width > 0:
        c.saveState()
        c.translate(x, y)
        c.scale(max_ancho / bc.width, 1.0)
        bc.drawOn(c, 0, 0)
        c.restoreState()
    else:
        dx = x + (max_ancho - bc.width) / 2.0
        bc.drawOn(c, dx, y)


def carpeta_documentos(subcarpeta: str = "tickets") -> Path:
    carpeta = data_dir() / "documentos" / subcarpeta
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


def abrir_archivo(ruta: Path) -> None:
    ruta_s = str(Path(ruta).resolve())
    if sys.platform == "win32":
        os.startfile(ruta_s)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", ruta_s])
    else:
        subprocess.Popen(["xdg-open", ruta_s])


# ==================== TICKETS TÉRMICOS 58 / 80 mm ====================

def _generar_ticket_termico(
    venta: dict, config: dict, ruta: Path, ancho_mm: float
) -> Path:
    _exigir_reportlab()
    simbolo = config.get("moneda", "$")
    decimales = int(config.get("decimales", 0))
    es_58 = ancho_mm <= 60
    ancho = ancho_mm * mm
    margen = (3.5 if es_58 else 4.5) * mm
    util = ancho - 2 * margen
    fs = 7.2 if es_58 else 8.4
    fs_sm = 6.2 if es_58 else 7.2
    fs_tit = 10.0 if es_58 else 12.0
    fs_tot = 10.5 if es_58 else 12.5
    lh = fs * 1.32
    lh_sm = fs_sm * 1.30

    def mon(v: float) -> str:
        return _pdf_txt(formato_moneda(v, simbolo, decimales))

    ops: list[tuple] = []

    def add_wrap(texto: str, fuente: str, tam: float, align: str = "left", paso: float | None = None):
        t = _pdf_txt(texto)
        if not t:
            return
        lineas = simpleSplit(t, fuente, tam, util) or [t]
        p = paso or tam * 1.30
        for ln in lineas:
            ops.append(("txt", ln, fuente, tam, align, p))

    def add_par(izq: str, der: str, fuente: str, tam: float, paso: float | None = None):
        ti, td = _pdf_txt(izq), _pdf_txt(der)
        p = paso or tam * 1.32
        der_w = pdfmetrics.stringWidth(td, fuente, tam)
        max_izq = max(20.0, util - der_w - 5.0)
        lineas = simpleSplit(ti, fuente, tam, max_izq) or [ti]
        for idx, ln in enumerate(lineas):
            ops.append(("par", ln, td if idx == len(lineas) - 1 else "", fuente, tam, p))

    def add_sep():
        ops.append(("sep", 6.0))

    # Encabezado
    add_wrap(config.get("nombre_local") or "Mi Local", "Helvetica-Bold", fs_tit, "center", fs_tit * 1.25)
    if config.get("local_direccion"):
        add_wrap(config["local_direccion"], "Helvetica", fs_sm, "center", lh_sm)
    if config.get("local_telefono"):
        add_wrap(f"Tel: {config['local_telefono']}", "Helvetica", fs_sm, "center", lh_sm)
    if config.get("local_cuit"):
        add_wrap(f"CUIT: {config['local_cuit']}", "Helvetica", fs_sm, "center", lh_sm)
    add_sep()

    add_wrap("COMPROBANTE INTERNO", "Helvetica-Bold", fs, "center", lh)
    add_wrap("No válido como factura fiscal", "Helvetica", fs_sm, "center", lh_sm)
    if venta.get("anulada"):
        ops.append(("esp", 3.0))
        add_wrap("*** VENTA ANULADA ***", "Helvetica-Bold", fs + 1.0, "center", lh + 2.0)
        if venta.get("fecha_anulacion"):
            add_wrap(_fmt_fecha(venta["fecha_anulacion"]), "Helvetica", fs_sm, "center", lh_sm)
    ops.append(("esp", 2.0))
    add_par(f"Ticket #{venta['id']}", _fmt_fecha(venta["fecha"]), "Helvetica", fs_sm, lh_sm)
    add_sep()

    # Detalle de ítems
    add_par("PRODUCTO", "IMPORTE", "Helvetica-Bold", fs_sm, lh_sm + 1.0)
    ops.append(("esp", 1.5))
    for item in venta.get("items") or []:
        add_wrap(item["nombre"], "Helvetica-Bold", fs, "left", lh - 0.5)
        cant_txt = f"{item['cantidad']} x {mon(item['precio_unitario'])}"
        add_par(f"  {cant_txt}", mon(item["subtotal"]), "Helvetica", fs_sm, lh_sm)
        if (item.get("descuento_promo") or 0) > 0:
            etq = item.get("promo_etiqueta") or "Promo"
            add_par(f"  {etq}", f"-{mon(item['descuento_promo'])}", "Helvetica", fs_sm, lh_sm)
        ops.append(("esp", 2.0))

    add_sep()

    # Totales
    if (venta.get("descuento_promos") or 0) > 0:
        add_par("Ahorro promos", f"-{mon(venta['descuento_promos'])}", "Helvetica", fs_sm, lh_sm)
    add_par("Subtotal", mon(venta["subtotal"]), "Helvetica", fs, lh)
    if (venta.get("descuento_monto") or 0) > 0:
        add_par(
            f"Descuento ({venta.get('descuento_pct', 0):g}%)",
            f"-{mon(venta['descuento_monto'])}",
            "Helvetica", fs_sm, lh_sm,
        )
    if (venta.get("recargo_monto") or 0) > 0:
        add_par(
            f"Recargo ({venta.get('recargo_pct', 0):g}%)",
            f"+{mon(venta['recargo_monto'])}",
            "Helvetica", fs_sm, lh_sm,
        )
    ops.append(("esp", 2.5))
    add_par("TOTAL", mon(venta["total"]), "Helvetica-Bold", fs_tot, fs_tot * 1.25)
    add_sep()

    # Pagos
    pagos = venta.get("pagos") or []
    if len(pagos) > 1:
        add_wrap("Medios de pago:", "Helvetica-Bold", fs_sm, "left", lh_sm)
        for pg in pagos:
            nombre_pg = pg["medio_pago"]
            if pg["cuotas"] > 1:
                nombre_pg = f"{nombre_pg} ({pg['cuotas']}x{mon(pg['monto_cuota'])})"
            add_par(f"  {nombre_pg}", mon(pg["monto_total"]), "Helvetica", fs_sm, lh_sm)
    elif pagos:
        pg = pagos[0]
        add_par(f"Pago: {pg['medio_pago']}", mon(pg["monto_total"]), "Helvetica", fs_sm, lh_sm)
        if pg["cuotas"] > 1:
            add_wrap(
                f"  {pg['cuotas']} cuotas de {mon(pg['monto_cuota'])}",
                "Helvetica", fs_sm, "left", lh_sm,
            )
    else:
        add_par(f"Pago: {venta.get('medio_pago', '')}", mon(venta["total"]), "Helvetica", fs_sm, lh_sm)

    tiene_ef = any(p["medio_pago"] == "Efectivo" for p in pagos) or venta.get("medio_pago") == "Efectivo"
    if tiene_ef and ((venta.get("vuelto") or 0) > 0 or venta.get("medio_pago") == "Efectivo"):
        add_par("Recibido", mon(venta.get("pagado", venta["total"])), "Helvetica", fs_sm, lh_sm)
        add_par("Vuelto", mon(venta.get("vuelto", 0)), "Helvetica-Bold", fs_sm, lh_sm)

    if venta.get("nota"):
        add_sep()
        add_wrap(f"Nota: {venta['nota']}", "Helvetica", fs_sm, "left", lh_sm)

    add_sep()
    pie = config.get("ticket_pie") or ""
    if pie:
        add_wrap(pie, "Helvetica-Bold", fs_sm, "center", lh_sm + 0.5)
    add_wrap("Generado con GestorLocal", "Helvetica", fs_sm - 1.0, "center", lh_sm)

    # Pasada 1: alto exacto
    margen_sup = 5.0 * mm
    margen_inf = 8.0 * mm
    alto_total = margen_sup + sum(op[-1] for op in ops) + margen_inf

    # Pasada 2: dibujo
    c = canvas.Canvas(str(ruta), pagesize=(ancho, alto_total))
    c.setTitle(f"Ticket #{venta['id']}")
    y = alto_total - margen_sup
    for op in ops:
        tipo = op[0]
        if tipo == "txt":
            _, ln, fuente, tam, align, paso = op
            c.setFont(fuente, tam)
            c.setFillColor(colors.black)
            baseline = y - tam * 0.92
            if align == "center":
                c.drawCentredString(ancho / 2.0, baseline, ln)
            elif align == "right":
                c.drawRightString(ancho - margen, baseline, ln)
            else:
                c.drawString(margen, baseline, ln)
            y -= paso
        elif tipo == "par":
            _, ln, der, fuente, tam, paso = op
            c.setFont(fuente, tam)
            c.setFillColor(colors.black)
            baseline = y - tam * 0.92
            c.drawString(margen, baseline, ln)
            if der:
                c.drawRightString(ancho - margen, baseline, der)
            y -= paso
        elif tipo == "sep":
            _, paso = op
            c.setStrokeColor(colors.HexColor("#555555"))
            c.setLineWidth(0.5)
            c.setDash([2, 2])
            ym = y - paso / 2.0
            c.line(margen, ym, ancho - margen, ym)
            c.setDash([])
            y -= paso
        elif tipo == "esp":
            y -= op[1]

    c.save()
    return Path(ruta)


# ==================== COMPROBANTE INTERNO A4 ====================

def _generar_comprobante_a4(venta: dict, config: dict, ruta: Path) -> Path:
    _exigir_reportlab()
    simbolo = config.get("moneda", "$")
    decimales = int(config.get("decimales", 0))
    pw, ph = A4
    mx = 16.0 * mm
    my = 16.0 * mm
    util = pw - 2 * mx

    def mon(v: float) -> str:
        return _pdf_txt(formato_moneda(v, simbolo, decimales))

    c = canvas.Canvas(str(ruta), pagesize=A4)
    c.setTitle(f"Comprobante #{venta['id']}")

    cols = [
        ("Cant.", 14.0 * mm, "center"),
        ("Código", 25.0 * mm, "left"),
        ("Producto", 74.0 * mm, "left"),
        ("Precio u.", 22.0 * mm, "right"),
        ("Promo", 20.0 * mm, "right"),
        ("Subtotal", util - 155.0 * mm, "right"),
    ]

    def dibujar_encabezado_tabla(y_top: float) -> float:
        alto_h = 7.5 * mm
        c.setFillColor(colors.HexColor("#1E293B"))
        c.rect(mx, y_top - alto_h, util, alto_h, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 8.5)
        cx = mx
        for titulo, w, align in cols:
            if align == "center":
                c.drawCentredString(cx + w / 2.0, y_top - 5.2 * mm, titulo)
            elif align == "right":
                c.drawRightString(cx + w - 2.0 * mm, y_top - 5.2 * mm, titulo)
            else:
                c.drawString(cx + 2.0 * mm, y_top - 5.2 * mm, titulo)
            cx += w
        return y_top - alto_h

    def dibujar_pie_pagina(y_pos: float | None = None):
        yp = y_pos or (my + 2.0 * mm)
        pie = _pdf_txt(config.get("ticket_pie") or "")
        c.setStrokeColor(colors.HexColor("#CBD5E1"))
        c.setLineWidth(0.6)
        c.line(mx, yp + 8.0 * mm, pw - mx, yp + 8.0 * mm)
        c.setFillColor(colors.HexColor("#475569"))
        if pie:
            c.setFont("Helvetica-Bold", 8.5)
            c.drawCentredString(pw / 2.0, yp + 3.5 * mm, pie)
        c.setFont("Helvetica", 7.2)
        c.drawCentredString(
            pw / 2.0, yp - 0.5 * mm,
            f"Comprobante interno no fiscal · Generado por GestorLocal el {datetime.now():%d/%m/%Y %H:%M}",
        )

    # Encabezado superior
    y = ph - my
    c.setFillColor(colors.HexColor("#0F172A"))
    nombre_local = _pdf_txt(config.get("nombre_local") or "Mi Local")
    fs_loc = _tamano_ajuste(nombre_local, "Helvetica-Bold", util * 0.56, 20.0, 12.0)
    c.setFont("Helvetica-Bold", fs_loc)
    c.drawString(mx, y - 6.0 * mm, nombre_local)

    y_info = y - 12.0 * mm
    c.setFillColor(colors.HexColor("#475569"))
    c.setFont("Helvetica", 9.0)
    for dato in (
        config.get("local_direccion") or "",
        f"Tel: {config['local_telefono']}" if config.get("local_telefono") else "",
        f"CUIT: {config['local_cuit']}" if config.get("local_cuit") else "",
    ):
        txt = _pdf_txt(dato)
        if txt:
            c.drawString(mx, y_info, txt)
            y_info -= 4.4 * mm

    # Recuadro derecho del comprobante
    box_w = 66.0 * mm
    box_h = 26.0 * mm
    bx = pw - mx - box_w
    by = y - box_h
    c.setFillColor(colors.HexColor("#F8FAFC"))
    c.setStrokeColor(colors.HexColor("#CBD5E1"))
    c.setLineWidth(0.8)
    c.roundRect(bx, by, box_w, box_h, 2.5 * mm, stroke=1, fill=1)
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 9.5)
    c.drawCentredString(bx + box_w / 2.0, by + box_h - 6.0 * mm, "COMPROBANTE INTERNO")
    c.setFont("Helvetica-Bold", 13.0)
    c.drawCentredString(bx + box_w / 2.0, by + box_h - 12.0 * mm, f"N° {venta['id']:06d}")
    c.setFillColor(colors.HexColor("#475569"))
    c.setFont("Helvetica", 8.2)
    c.drawCentredString(bx + box_w / 2.0, by + 8.5 * mm, f"Fecha: {_fmt_fecha(venta['fecha'])}")
    c.setFont("Helvetica", 7.0)
    c.drawCentredString(bx + box_w / 2.0, by + 3.8 * mm, "No válido como factura fiscal")

    if venta.get("anulada"):
        c.setFillColor(colors.HexColor("#DC2626"))
        c.roundRect(bx, by - 8.0 * mm, box_w, 6.2 * mm, 1.5 * mm, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 8.5)
        c.drawCentredString(bx + box_w / 2.0, by - 6.2 * mm, "VENTA ANULADA")
        y = min(y_info, by - 11.0 * mm)
    else:
        y = min(y_info, by) - 6.0 * mm

    y = dibujar_encabezado_tabla(y)

    # Filas de productos con paginación automática
    for idx, item in enumerate(venta.get("items") or []):
        nombre_ln = simpleSplit(_pdf_txt(item["nombre"]), "Helvetica", 8.6, cols[2][1] - 4.0 * mm) or [""]
        tiene_tag = (item.get("descuento_promo") or 0) > 0 and item.get("promo_etiqueta")
        if tiene_tag:
            nombre_ln.append(_pdf_txt(f"({item['promo_etiqueta']})"))
        alto_fila = max(7.2 * mm, (len(nombre_ln) * 3.8 + 3.4) * mm)
        if y - alto_fila < my + 24.0 * mm:
            dibujar_pie_pagina()
            c.showPage()
            y = ph - my
            c.setFillColor(colors.HexColor("#0F172A"))
            c.setFont("Helvetica-Bold", 10.0)
            c.drawString(mx, y - 4.0 * mm, f"{nombre_local} — Comprobante #{venta['id']:06d} (cont.)")
            y = dibujar_encabezado_tabla(y - 8.0 * mm)

        if idx % 2 == 1:
            c.setFillColor(colors.HexColor("#F8FAFC"))
            c.rect(mx, y - alto_fila, util, alto_fila, stroke=0, fill=1)
        c.setStrokeColor(colors.HexColor("#E2E8F0"))
        c.setLineWidth(0.4)
        c.line(mx, y - alto_fila, pw - mx, y - alto_fila)

        y_mid = y - 4.7 * mm
        cx = mx
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica", 8.5)
        c.drawCentredString(cx + cols[0][1] / 2.0, y_mid, str(item["cantidad"]))
        cx += cols[0][1]
        c.setFillColor(colors.HexColor("#475569"))
        c.setFont("Helvetica", 7.8)
        c.drawString(cx + 2.0 * mm, y_mid, _pdf_txt(item["codigo"] or "-")[:14])
        cx += cols[1][1]
        c.setFillColor(colors.HexColor("#0F172A"))
        y_tx = y - 4.7 * mm
        for n_i, ln in enumerate(nombre_ln):
            if tiene_tag and n_i == len(nombre_ln) - 1:
                c.setFillColor(colors.HexColor("#15803D"))
                c.setFont("Helvetica", 7.2)
            else:
                c.setFillColor(colors.HexColor("#0F172A"))
                c.setFont("Helvetica", 8.6)
            c.drawString(cx + 2.0 * mm, y_tx, ln)
            y_tx -= 3.7 * mm
        cx += cols[2][1]
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica", 8.5)
        c.drawRightString(cx + cols[3][1] - 2.0 * mm, y_mid, mon(item["precio_unitario"]))
        cx += cols[3][1]
        desc_p = item.get("descuento_promo") or 0
        c.setFillColor(colors.HexColor("#15803D") if desc_p > 0 else colors.HexColor("#94A3B8"))
        c.drawRightString(cx + cols[4][1] - 2.0 * mm, y_mid, f"-{mon(desc_p)}" if desc_p > 0 else "-")
        cx += cols[4][1]
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica-Bold", 8.6)
        c.drawRightString(cx + cols[5][1] - 2.0 * mm, y_mid, mon(item["subtotal"]))
        y -= alto_fila

    # Si no entra el bloque de resumen, saltar de hoja
    if y - 62.0 * mm < my + 12.0 * mm:
        dibujar_pie_pagina()
        c.showPage()
        y = ph - my - 8.0 * mm
    else:
        y -= 8.0 * mm

    # Bloque inferior: izq = pagos + nota, der = totales
    izq_w = util * 0.54
    der_w = util * 0.42
    der_x = pw - mx - der_w

    # Izquierda: formas de pago
    y_izq = y
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 9.0)
    c.drawString(mx, y_izq - 3.5 * mm, "FORMAS DE PAGO")
    y_izq -= 7.0 * mm
    c.setFont("Helvetica", 8.5)
    pagos = venta.get("pagos") or []
    if pagos:
        for pg in pagos:
            txt_p = _pdf_txt(pg["medio_pago"])
            if pg["cuotas"] > 1:
                txt_p += f" ({pg['cuotas']} cuotas de {mon(pg['monto_cuota'])})"
            if (pg.get("recargo_monto") or 0) > 0:
                txt_p += f" · rec. +{mon(pg['recargo_monto'])}"
            c.setFillColor(colors.HexColor("#334155"))
            c.drawString(mx + 2.0 * mm, y_izq - 3.0 * mm, txt_p)
            c.setFont("Helvetica-Bold", 8.5)
            c.drawRightString(mx + izq_w - 2.0 * mm, y_izq - 3.0 * mm, mon(pg["monto_total"]))
            c.setFont("Helvetica", 8.5)
            y_izq -= 5.0 * mm
    else:
        c.drawString(mx + 2.0 * mm, y_izq - 3.0 * mm, _pdf_txt(venta.get("medio_pago", "")))
        y_izq -= 5.0 * mm

    tiene_ef = any(p["medio_pago"] == "Efectivo" for p in pagos) or venta.get("medio_pago") == "Efectivo"
    if tiene_ef and ((venta.get("vuelto") or 0) > 0 or venta.get("medio_pago") == "Efectivo"):
        c.setFillColor(colors.HexColor("#475569"))
        c.setFont("Helvetica", 8.2)
        c.drawString(
            mx + 2.0 * mm, y_izq - 3.0 * mm,
            f"Recibido: {mon(venta.get('pagado', venta['total']))}   ·   Vuelto: {mon(venta.get('vuelto', 0))}",
        )
        y_izq -= 5.5 * mm

    if venta.get("nota"):
        y_izq -= 3.0 * mm
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica-Bold", 8.5)
        c.drawString(mx, y_izq - 3.0 * mm, "NOTA")
        y_izq -= 6.5 * mm
        c.setFillColor(colors.HexColor("#475569"))
        c.setFont("Helvetica", 8.2)
        for ln in simpleSplit(_pdf_txt(venta["nota"]), "Helvetica", 8.2, izq_w - 2.0 * mm):
            c.drawString(mx + 2.0 * mm, y_izq - 2.8 * mm, ln)
            y_izq -= 4.0 * mm

    # Derecha: totales
    lineas_tot = []
    if (venta.get("descuento_promos") or 0) > 0:
        lineas_tot.append(("Ahorro en promos", f"- {mon(venta['descuento_promos'])}", colors.HexColor("#15803D")))
    lineas_tot.append(("Subtotal", mon(venta["subtotal"]), colors.HexColor("#0F172A")))
    if (venta.get("descuento_monto") or 0) > 0:
        lineas_tot.append((
            f"Descuento ({venta.get('descuento_pct', 0):g}%)",
            f"- {mon(venta['descuento_monto'])}",
            colors.HexColor("#15803D"),
        ))
    if (venta.get("recargo_monto") or 0) > 0:
        lineas_tot.append((
            f"Recargo ({venta.get('recargo_pct', 0):g}%)",
            f"+ {mon(venta['recargo_monto'])}",
            colors.HexColor("#B45309"),
        ))

    box_tot_h = (len(lineas_tot) * 5.6 + 15.0) * mm
    c.setFillColor(colors.HexColor("#F8FAFC"))
    c.setStrokeColor(colors.HexColor("#CBD5E1"))
    c.setLineWidth(0.7)
    c.roundRect(der_x, y - box_tot_h, der_w, box_tot_h, 2.0 * mm, stroke=1, fill=1)

    yt = y - 5.5 * mm
    for etq, val, col in lineas_tot:
        c.setFillColor(colors.HexColor("#475569"))
        c.setFont("Helvetica", 8.8)
        c.drawString(der_x + 4.0 * mm, yt, etq)
        c.setFillColor(col)
        c.setFont("Helvetica-Bold", 8.8)
        c.drawRightString(der_x + der_w - 4.0 * mm, yt, val)
        yt -= 5.6 * mm

    c.setStrokeColor(colors.HexColor("#CBD5E1"))
    c.line(der_x + 3.0 * mm, yt + 1.5 * mm, der_x + der_w - 3.0 * mm, yt + 1.5 * mm)
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 12.5)
    c.drawString(der_x + 4.0 * mm, yt - 5.0 * mm, "TOTAL")
    c.drawRightString(der_x + der_w - 4.0 * mm, yt - 5.0 * mm, mon(venta["total"]))

    dibujar_pie_pagina()
    c.save()
    return Path(ruta)


def generar_ticket_pdf(
    venta: dict, config: dict, ruta: Path | None = None, formato: str = "80mm"
) -> Path:
    """Genera un ticket térmico ('58mm' / '80mm') o un comprobante 'a4'."""
    _exigir_reportlab()
    fmt = (formato or "80mm").lower()
    if ruta is None:
        ruta = carpeta_documentos("tickets") / f"ticket_{int(venta['id']):06d}_{fmt}.pdf"
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "58mm":
        return _generar_ticket_termico(venta, config, ruta, ancho_mm=58.0)
    if fmt == "a4":
        return _generar_comprobante_a4(venta, config, ruta)
    return _generar_ticket_termico(venta, config, ruta, ancho_mm=80.0)


# ==================== ETIQUETAS DE CÓDIGO DE BARRAS / QR ====================

def generar_etiquetas_pdf(
    items: list[tuple[dict, int]],
    config: dict,
    ruta: Path | None = None,
    preset: str = "mediana",
    tipo_codigo: str = "code128",
    mostrar_precio: bool = True,
    mostrar_codigo: bool = True,
    borde_corte: bool = True,
    inicio_casillero: int = 1,
) -> Path:
    """Genera plancha A4 de etiquetas adhesivas con Code 128, QR o solo texto."""
    _exigir_reportlab()
    if not items:
        raise ValueError("Seleccioná al menos un producto")
    simbolo = config.get("moneda", "$")
    decimales = int(config.get("decimales", 0))
    _, cols, rows, cw_mm, ch_mm, gx_mm, gy_mm = PRESETS_ETIQUETAS.get(
        preset, PRESETS_ETIQUETAS["mediana"]
    )
    pw, ph = A4
    cw, ch = cw_mm * mm, ch_mm * mm
    gx, gy = gx_mm * mm, gy_mm * mm
    mx = (pw - (cols * cw + (cols - 1) * gx)) / 2.0
    my = (ph - (rows * ch + (rows - 1) * gy)) / 2.0
    por_hoja = cols * rows

    expandidos: list[dict] = []
    for prod, cant in items:
        for _ in range(max(0, int(cant))):
            expandidos.append(prod)
    if not expandidos:
        raise ValueError("Las cantidades a imprimir deben ser mayores a 0")

    if ruta is None:
        ruta = carpeta_documentos("etiquetas") / f"etiquetas_{datetime.now():%Y%m%d_%H%M%S}.pdf"
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    c = canvas.Canvas(str(ruta), pagesize=A4)
    c.setTitle("Etiquetas de productos")
    pad = (2.2 if preset == "pequena" else 3.0) * mm
    offset = max(0, int(inicio_casillero) - 1)

    for idx_abs, prod in enumerate(expandidos):
        slot_total = offset + idx_abs
        if idx_abs > 0 and slot_total % por_hoja == 0:
            c.showPage()
        slot = slot_total % por_hoja
        fila = slot // cols
        col = slot % cols
        cx = mx + col * (cw + gx)
        cy = ph - my - (fila + 1) * ch - fila * gy

        if borde_corte:
            c.setStrokeColor(colors.HexColor("#CBD5E1"))
            c.setLineWidth(0.5)
            c.setDash([2, 2])
            c.rect(cx, cy, cw, ch, stroke=1, fill=0)
            c.setDash([])

        cod_val, _ = _valor_codigo(prod)
        nombre = _pdf_txt(prod["nombre"])
        precio_txt = _pdf_txt(formato_moneda(prod["precio"], simbolo, decimales))

        max_w = cw - 2 * pad
        y_top = cy + ch - pad
        y_bot = cy + pad

        fs_nom = 6.8 if preset == "pequena" else (8.0 if preset == "mediana" else 10.5)
        max_ln = 1 if preset == "pequena" else 2
        lineas_nom = (simpleSplit(nombre, "Helvetica-Bold", fs_nom, max_w) or [nombre])[:max_ln]
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", fs_nom)
        for ln in lineas_nom:
            c.drawCentredString(cx + cw / 2.0, y_top - fs_nom * 0.9, ln)
            y_top -= fs_nom * 1.15
        y_top -= 1.0 * mm

        if tipo_codigo == "qr":
            area_h = max(8.0 * mm, y_top - y_bot)
            lado = min(area_h, max_w * (0.46 if (mostrar_precio or mostrar_codigo) else 0.90))
            if not mostrar_precio and not mostrar_codigo:
                qx = cx + (cw - lado) / 2.0
                qy = y_bot + (area_h - lado) / 2.0
                _dibujar_qr(c, cod_val, qx, qy, lado)
            else:
                qx = cx + pad
                qy = y_bot + (area_h - lado) / 2.0
                _dibujar_qr(c, cod_val, qx, qy, lado)
                tx = qx + lado + 2.2 * mm
                tw = max(10.0, cx + cw - pad - tx)
                yc = qy + lado / 2.0
                if mostrar_precio and mostrar_codigo:
                    fs_p = _tamano_ajuste(precio_txt, "Helvetica-Bold", tw, 11.0 if preset == "pequena" else (14.0 if preset == "mediana" else 20.0), 7.5)
                    c.setFont("Helvetica-Bold", fs_p)
                    c.drawString(tx, yc + 0.8 * mm, precio_txt)
                    fs_c = _tamano_ajuste(_pdf_txt(cod_val), "Helvetica", tw, 6.8 if preset == "pequena" else 7.8, 5.2)
                    c.setFillColor(colors.HexColor("#475569"))
                    c.setFont("Helvetica", fs_c)
                    c.drawString(tx, yc - 3.6 * mm, _pdf_txt(cod_val)[:20])
                elif mostrar_precio:
                    fs_p = _tamano_ajuste(precio_txt, "Helvetica-Bold", tw, 12.0 if preset == "pequena" else (15.0 if preset == "mediana" else 22.0), 8.0)
                    c.setFont("Helvetica-Bold", fs_p)
                    c.drawString(tx, yc - fs_p * 0.35, precio_txt)
                else:
                    fs_c = _tamano_ajuste(_pdf_txt(cod_val), "Helvetica", tw, 7.5 if preset == "pequena" else 9.0, 5.5)
                    c.setFont("Helvetica", fs_c)
                    c.drawString(tx, yc - fs_c * 0.35, _pdf_txt(cod_val)[:22])
        elif tipo_codigo == "texto":
            yc = y_bot + (y_top - y_bot) / 2.0
            if mostrar_precio:
                fs_p = _tamano_ajuste(precio_txt, "Helvetica-Bold", max_w, 16.0 if preset == "pequena" else (22.0 if preset == "mediana" else 32.0), 9.0)
                c.setFont("Helvetica-Bold", fs_p)
                c.drawCentredString(cx + cw / 2.0, yc + (1.0 * mm if mostrar_codigo else -fs_p * 0.35), precio_txt)
            if mostrar_codigo:
                c.setFillColor(colors.HexColor("#475569"))
                c.setFont("Helvetica", 7.2 if preset == "pequena" else 8.8)
                c.drawCentredString(cx + cw / 2.0, yc - (4.0 * mm if mostrar_precio else 1.5 * mm), _pdf_txt(cod_val)[:24])
        else:
            # Code 128
            if mostrar_precio:
                fs_p = _tamano_ajuste(precio_txt, "Helvetica-Bold", max_w, 9.5 if preset == "pequena" else (12.0 if preset == "mediana" else 17.0), 7.5)
                c.setFillColor(colors.black)
                c.setFont("Helvetica-Bold", fs_p)
                c.drawCentredString(cx + cw / 2.0, y_bot, precio_txt)
                y_bot += fs_p * 1.15
            if mostrar_codigo:
                fs_c = 5.6 if preset == "pequena" else (6.8 if preset == "mediana" else 8.5)
                c.setFillColor(colors.HexColor("#334155"))
                c.setFont("Helvetica", fs_c)
                c.drawCentredString(cx + cw / 2.0, y_bot, _pdf_txt(cod_val)[:28])
                y_bot += fs_c * 1.25
            bc_h = max(7.0 * mm, (y_top - y_bot) - 0.6 * mm)
            bc_w = max(12.0 * mm, cw - 2 * max(pad, 2.8 * mm))
            _dibujar_code128(c, cod_val, cx + (cw - bc_w) / 2.0, y_bot + 0.3 * mm, bc_w, bc_h)

    c.save()
    return Path(ruta)


# ==================== CARTELES DE GÓNDOLA / PRECIOS ====================

def generar_carteles_pdf(
    productos: list[dict],
    promos_mapa: dict[int, list[dict]],
    config: dict,
    ruta: Path | None = None,
    preset: str = "gondola",
    mostrar_promo: bool = True,
    mostrar_codigo_barras: bool = False,
    mostrar_sku: bool = True,
    mostrar_fecha: bool = True,
    titulo_banner: str = "",
) -> Path:
    """Genera carteles de góndola / oferta imprimibles en hoja A4."""
    _exigir_reportlab()
    if not productos:
        raise ValueError("Seleccioná al menos un producto")
    simbolo = config.get("moneda", "$")
    decimales = int(config.get("decimales", 0))
    _, cols, rows, cw_mm, ch_mm, gx_mm, gy_mm = PRESETS_CARTELES.get(
        preset, PRESETS_CARTELES["gondola"]
    )
    pw, ph = A4
    cw, ch = cw_mm * mm, ch_mm * mm
    gx, gy = gx_mm * mm, gy_mm * mm
    mx = (pw - (cols * cw + (cols - 1) * gx)) / 2.0
    my = (ph - (rows * ch + (rows - 1) * gy)) / 2.0
    por_hoja = cols * rows
    hoy_txt = datetime.now().strftime("%d/%m/%Y")

    if ruta is None:
        ruta = carpeta_documentos("etiquetas") / f"carteles_{datetime.now():%Y%m%d_%H%M%S}.pdf"
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    c = canvas.Canvas(str(ruta), pagesize=A4)
    c.setTitle("Carteles de góndola")

    for idx, prod in enumerate(productos):
        if idx > 0 and idx % por_hoja == 0:
            c.showPage()
        slot = idx % por_hoja
        fila = slot // cols
        col = slot % cols
        cx = mx + col * (cw + gx)
        cy = ph - my - (fila + 1) * ch - fila * gy

        promos_p = promos_mapa.get(prod["id"], []) if mostrar_promo else []
        promo_txts = [
            _pdf_txt(etiqueta_promo(pr, simbolo, decimales))
            for pr in promos_p[:2]
        ]
        tiene_promo = bool(promo_txts)
        color_acento = colors.HexColor("#DC2626") if tiene_promo else colors.HexColor("#1E3A8A")

        # Marco
        c.setFillColor(colors.white)
        c.setStrokeColor(color_acento)
        c.setLineWidth(1.6 if preset == "gondola" else 2.5)
        c.roundRect(cx, cy, cw, ch, 2.5 * mm, stroke=1, fill=1)

        pad = (4.0 if preset == "gondola" else (8.0 if preset == "oferta" else 12.0)) * mm
        banner_h = (10.0 if preset == "gondola" else (22.0 if preset == "oferta" else 34.0)) * mm
        txt_banner = _pdf_txt(titulo_banner) or (
            "PROMOCIÓN" if tiene_promo else (_pdf_txt(prod.get("categoria")) or _pdf_txt(config.get("nombre_local") or "PRECIO"))
        )

        # Banda superior
        c.setFillColor(color_acento)
        c.roundRect(cx, cy + ch - banner_h, cw, banner_h, 2.5 * mm, stroke=0, fill=1)
        # Rectángulo inferior de la banda para esquinas rectas abajo
        c.rect(cx, cy + ch - banner_h, cw, banner_h * 0.45, stroke=0, fill=1)
        c.setFillColor(colors.white)
        fs_ban = _tamano_ajuste(
            txt_banner.upper(), "Helvetica-Bold", cw - 2 * pad,
            10.5 if preset == "gondola" else (24.0 if preset == "oferta" else 36.0), 8.0,
        )
        c.setFont("Helvetica-Bold", fs_ban)
        c.drawCentredString(
            cx + cw / 2.0,
            cy + ch - banner_h / 2.0 - fs_ban * 0.34,
            txt_banner.upper(),
        )

        y_top = cy + ch - banner_h - (3.5 if preset == "gondola" else 7.0) * mm
        y_bot = cy + pad

        # Pie del cartel (SKU/fecha + QR opcional)
        pie_h = (13.0 if (mostrar_codigo_barras and preset == "gondola") else (10.0 if preset == "gondola" else 22.0)) * mm
        if mostrar_codigo_barras:
            lado_qr = min(pie_h, 12.5 * mm if preset == "gondola" else (20.0 * mm if preset == "oferta" else 28.0 * mm))
            cod_val, _ = _valor_codigo(prod)
            _dibujar_qr(c, cod_val, cx + cw - pad - lado_qr, y_bot, lado_qr)
            info_max_w = cw - 2 * pad - lado_qr - 4.0 * mm
        else:
            info_max_w = cw - 2 * pad

        partes_pie = []
        if mostrar_sku and prod.get("codigo"):
            partes_pie.append(f"Cód.: {_pdf_txt(prod['codigo'])}")
        if mostrar_fecha:
            partes_pie.append(hoy_txt)
        if partes_pie:
            c.setFillColor(colors.HexColor("#64748B"))
            fs_pie = 7.0 if preset == "gondola" else (9.5 if preset == "oferta" else 12.0)
            c.setFont("Helvetica", fs_pie)
            c.drawString(cx + pad, y_bot + 1.0 * mm, _pdf_txt("  ·  ".join(partes_pie))[:48])

        y_lim_inf = y_bot + (pie_h + 2.0 * mm if (mostrar_codigo_barras or partes_pie) else 1.0 * mm)

        # Nombre del producto
        nombre = _pdf_txt(prod["nombre"])
        fs_nom_max = 12.0 if preset == "gondola" else (25.0 if preset == "oferta" else 38.0)
        lineas_nom = (simpleSplit(nombre, "Helvetica-Bold", fs_nom_max, cw - 2 * pad) or [nombre])[:2]
        if len(lineas_nom) == 2 and preset == "gondola":
            fs_nom = _tamano_ajuste(max(lineas_nom, key=len), "Helvetica-Bold", cw - 2 * pad, 10.8, 8.2)
            lineas_nom = (simpleSplit(nombre, "Helvetica-Bold", fs_nom, cw - 2 * pad) or [nombre])[:2]
        else:
            fs_nom = fs_nom_max
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica-Bold", fs_nom)
        for ln in lineas_nom:
            c.drawCentredString(cx + cw / 2.0, y_top - fs_nom * 0.9, ln)
            y_top -= fs_nom * 1.18

        # Caja promo (si aplica)
        if tiene_promo:
            pr_txt = "  |  ".join(promo_txts)
            ph_box = (6.8 if preset == "gondola" else (12.0 if preset == "oferta" else 18.0)) * mm
            y_pr = y_lim_inf + 1.0 * mm
            c.setFillColor(colors.HexColor("#FEF2F2"))
            c.setStrokeColor(colors.HexColor("#DC2626"))
            c.setLineWidth(0.8)
            c.roundRect(cx + pad, y_pr, cw - 2 * pad, ph_box, 1.5 * mm, stroke=1, fill=1)
            fs_pr = _tamano_ajuste(
                pr_txt, "Helvetica-Bold", cw - 2 * pad - 4.0 * mm,
                8.2 if preset == "gondola" else (14.0 if preset == "oferta" else 22.0), 6.5,
            )
            c.setFillColor(colors.HexColor("#B91C1C"))
            c.setFont("Helvetica-Bold", fs_pr)
            c.drawCentredString(cx + cw / 2.0, y_pr + ph_box / 2.0 - fs_pr * 0.34, pr_txt)
            y_lim_inf = y_pr + ph_box + 2.0 * mm

        # Precio gigante centrado en el espacio libre restante
        precio_txt = _pdf_txt(formato_moneda(prod["precio"], simbolo, decimales))
        fs_p_max = 31.0 if preset == "gondola" else (64.0 if preset == "oferta" else 98.0)
        fs_p = _tamano_ajuste(precio_txt, "Helvetica-Bold", cw - 2 * pad, fs_p_max, 14.0)
        y_centro = (y_top + y_lim_inf) / 2.0
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica-Bold", fs_p)
        c.drawCentredString(cx + cw / 2.0, y_centro - fs_p * 0.35, precio_txt)

    c.save()
    return Path(ruta)