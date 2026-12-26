"""Generación de comprobantes PDF (tickets 58/80 mm, A4 unificado, QR fiscal ARCA, Arqueo Z, recibos, pedidos, etiquetas y carteles)."""
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from database import etiqueta_promo, normalizar_codigo
from utils import data_dir, formatear_numero_comprobante, formato_moneda

try:
    from reportlab.graphics import renderPDF
    from reportlab.graphics.barcode import code128, qr
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader, simpleSplit
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfgen import canvas

    REPORTLAB_OK = True
except ImportError:
    ImageReader = None  # type: ignore[assignment]
    REPORTLAB_OK = False

LEYENDA_NO_FACTURA = "Comprobante interno no válido como factura"

_TIPOS_CBTE_INFO = {
    1: ("FACTURA A", "COD. 001"),
    6: ("FACTURA B", "COD. 006"),
    11: ("FACTURA C", "COD. 011"),
}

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
    s = str(valor or "")
    for origen, dest in _REEMPLAZOS_PDF.items():
        s = s.replace(origen, dest)
    return s.encode("cp1252", errors="ignore").decode("cp1252").strip()


def _fmt_fecha(iso: str) -> str:
    try:
        return datetime.strptime(iso, "%Y-%m-%d %H:%M:%S").strftime("%d/%m/%Y %H:%M")
    except (ValueError, TypeError):
        return _pdf_txt(iso)


def _fmt_vto_cae(yyyymmdd: str) -> str:
    s = str(yyyymmdd or "").strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[6:8]}/{s[4:6]}/{s[0:4]}"
    return _pdf_txt(s)


def _datos_fiscales(venta: dict, config: dict) -> dict | None:
    cae = str(venta.get("arca_cae") or "").strip()
    if not cae:
        return None
    tipo = int(venta.get("arca_tipo_cbte") or 11)
    titulo, cod = _TIPOS_CBTE_INFO.get(tipo, ("FACTURA C", "COD. 011"))
    pv = int(venta.get("arca_pto_vta") or 1)
    nro = int(venta.get("arca_nro_cbte") or venta.get("id") or 1)
    qr_url = ""
    try:
        from arca_client import url_qr_fiscal
        qr_url = url_qr_fiscal(venta, config)
    except Exception:
        qr_url = ""
    return {
        "titulo": titulo,
        "cod": cod,
        "nro_comp": formatear_numero_comprobante(nro, pv),
        "cae": cae,
        "vto": _fmt_vto_cae(venta.get("arca_vto") or ""),
        "entorno": str(venta.get("arca_entorno") or ""),
        "qr_url": qr_url,
    }


def _mon_cfg(valor: float, config: dict) -> str:
    simbolo = config.get("moneda", "$") or "$"
    try:
        decimales = max(0, int(config.get("decimales", 0) or 0))
    except (TypeError, ValueError):
        decimales = 0
    return _pdf_txt(formato_moneda(valor, simbolo, decimales))


def _nro_comprobante(numero: int, config: dict) -> str:
    return _pdf_txt(formatear_numero_comprobante(numero, config.get("punto_venta", "0001")))


def _tamano_ajuste(
    texto: str, fuente: str, max_ancho: float, tam_max: float, tam_min: float = 7.0
) -> float:
    tam = float(tam_max)
    while tam > tam_min and pdfmetrics.stringWidth(texto, fuente, tam) > max_ancho:
        tam -= 0.6
    return tam


def _cargar_logo(config: dict, max_w: float, max_h: float):
    if not REPORTLAB_OK or ImageReader is None:
        return None
    ruta_txt = str(config.get("local_logo") or "").strip()
    if not ruta_txt:
        return None
    try:
        ruta = Path(ruta_txt).expanduser()
        if not ruta.is_file():
            return None
        reader = ImageReader(str(ruta))
        iw, ih = reader.getSize()
        if iw <= 0 or ih <= 0:
            return None
        escala = min(max_w / float(iw), max_h / float(ih))
        return reader, float(iw) * escala, float(ih) * escala
    except Exception:
        return None


def _dibujar_logo(c, logo_info, x: float, y: float) -> None:
    if not logo_info:
        return
    reader, lw, lh = logo_info
    try:
        c.drawImage(reader, x, y, width=lw, height=lh, preserveAspectRatio=True, mask="auto")
    except Exception:
        pass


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


# ==================== PLANTILLA BASE A4 UNIFICADA ====================

def _a4_dibujar_encabezado(
    c,
    config: dict,
    titulo_doc: str,
    numero_txt: str,
    fecha_txt: str = "",
    leyenda: str = LEYENDA_NO_FACTURA,
    badge_alerta: str = "",
    subtitulo_izq: str = "",
) -> float:
    pw, ph = A4
    mx = 16.0 * mm
    my = 16.0 * mm
    util = pw - 2 * mx
    y = ph - my

    box_w = 70.0 * mm
    box_h = 29.0 * mm
    bx = pw - mx - box_w
    by = y - box_h
    izq_max_w = util - box_w - 6.0 * mm

    logo_info = _cargar_logo(config, max_w=22.0 * mm, max_h=20.0 * mm)
    if logo_info is not None:
        _, lw, lh = logo_info
        _dibujar_logo(c, logo_info, mx, y - lh)
        x_txt = mx + lw + 4.0 * mm
        txt_w = max(40.0 * mm, izq_max_w - lw - 4.0 * mm)
    else:
        lh = 0.0
        x_txt = mx
        txt_w = izq_max_w

    c.setFillColor(colors.HexColor("#0F172A"))
    nombre_local = _pdf_txt(config.get("nombre_local") or "Mi Local")
    fs_loc = _tamano_ajuste(nombre_local, "Helvetica-Bold", txt_w, 19.0, 11.0)
    c.setFont("Helvetica-Bold", fs_loc)
    c.drawString(x_txt, y - 5.8 * mm, nombre_local)

    y_info = y - 11.5 * mm
    c.setFillColor(colors.HexColor("#475569"))
    c.setFont("Helvetica", 8.8)
    for dato in (
        config.get("local_direccion") or "",
        f"Tel: {config['local_telefono']}" if config.get("local_telefono") else "",
        f"CUIT: {config['local_cuit']}" if config.get("local_cuit") else "",
        subtitulo_izq,
    ):
        txt = _pdf_txt(dato)
        if txt:
            for ln in simpleSplit(txt, "Helvetica", 8.8, txt_w) or [txt]:
                c.drawString(x_txt, y_info, ln)
                y_info -= 4.2 * mm

    if logo_info is not None:
        y_info = min(y_info, y - lh - 2.0 * mm)

    c.setFillColor(colors.HexColor("#F8FAFC"))
    c.setStrokeColor(colors.HexColor("#CBD5E1"))
    c.setLineWidth(0.8)
    c.roundRect(bx, by, box_w, box_h, 2.5 * mm, stroke=1, fill=1)

    c.setFillColor(colors.HexColor("#0F172A"))
    fs_tit = _tamano_ajuste(_pdf_txt(titulo_doc), "Helvetica-Bold", box_w - 6.0 * mm, 9.5, 7.2)
    c.setFont("Helvetica-Bold", fs_tit)
    c.drawCentredString(bx + box_w / 2.0, by + box_h - 6.0 * mm, _pdf_txt(titulo_doc))

    nro_limpio = _pdf_txt(numero_txt)
    fs_nro = _tamano_ajuste(nro_limpio, "Helvetica-Bold", box_w - 6.0 * mm, 12.2, 8.5)
    c.setFont("Helvetica-Bold", fs_nro)
    c.drawCentredString(bx + box_w / 2.0, by + box_h - 12.2 * mm, nro_limpio)

    c.setFillColor(colors.HexColor("#475569"))
    if fecha_txt:
        c.setFont("Helvetica", 8.0)
        c.drawCentredString(bx + box_w / 2.0, by + 9.4 * mm, _pdf_txt(fecha_txt))

    ley_limpia = _pdf_txt(leyenda)
    if ley_limpia:
        fs_ley = _tamano_ajuste(ley_limpia, "Helvetica", box_w - 6.0 * mm, 6.8, 5.4)
        c.setFont("Helvetica", fs_ley)
        c.drawCentredString(bx + box_w / 2.0, by + 4.0 * mm, ley_limpia)

    if badge_alerta:
        c.setFillColor(colors.HexColor("#DC2626"))
        c.roundRect(bx, by - 8.0 * mm, box_w, 6.2 * mm, 1.5 * mm, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 8.5)
        c.drawCentredString(bx + box_w / 2.0, by - 6.2 * mm, _pdf_txt(badge_alerta))
        return min(y_info, by - 11.0 * mm)
    return min(y_info, by) - 6.0 * mm


def _a4_dibujar_tabla_header(
    c, cols: list[tuple[str, float, str]], y_top: float, mx: float, util: float
) -> float:
    alto_h = 7.5 * mm
    c.setFillColor(colors.HexColor("#1E293B"))
    c.rect(mx, y_top - alto_h, util, alto_h, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 8.5)
    cx = mx
    for titulo, w, align in cols:
        t = _pdf_txt(titulo)
        if align == "center":
            c.drawCentredString(cx + w / 2.0, y_top - 5.2 * mm, t)
        elif align == "right":
            c.drawRightString(cx + w - 2.0 * mm, y_top - 5.2 * mm, t)
        else:
            c.drawString(cx + 2.0 * mm, y_top - 5.2 * mm, t)
        cx += w
    return y_top - alto_h


def _a4_dibujar_pie(
    c, config: dict, y_pos: float | None = None, leyenda: str = LEYENDA_NO_FACTURA
) -> None:
    pw, _ = A4
    mx = 16.0 * mm
    my = 16.0 * mm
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
        _pdf_txt(f"{leyenda} · Generado por GestorLocal el {datetime.now():%d/%m/%Y %H:%M}"),
    )


def _a4_salto_pagina_tabla(
    c,
    config: dict,
    titulo_cont: str,
    cols: list[tuple[str, float, str]],
    mx: float,
    util: float,
    leyenda: str = LEYENDA_NO_FACTURA,
) -> float:
    _, ph = A4
    my = 16.0 * mm
    _a4_dibujar_pie(c, config, leyenda=leyenda)
    c.showPage()
    y = ph - my
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 10.0)
    c.drawString(mx, y - 4.0 * mm, _pdf_txt(titulo_cont))
    return _a4_dibujar_tabla_header(c, cols, y - 8.0 * mm, mx, util)


# ==================== TICKETS TÉRMICOS 58 / 80 mm ====================

def _generar_ticket_termico(
    venta: dict, config: dict, ruta: Path, ancho_mm: float
) -> Path:
    _exigir_reportlab()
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
    fiscal = _datos_fiscales(venta, config)
    nro_comp = fiscal["nro_comp"] if fiscal else _nro_comprobante(venta["id"], config)

    def mon(v: float) -> str:
        return _mon_cfg(v, config)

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

    logo_info = _cargar_logo(
        config,
        max_w=(24.0 if es_58 else 34.0) * mm,
        max_h=(14.0 if es_58 else 18.0) * mm,
    )
    if logo_info is not None:
        ops.append(("logo", logo_info, logo_info[2] + 2.5 * mm))

    add_wrap(config.get("nombre_local") or "Mi Local", "Helvetica-Bold", fs_tit, "center", fs_tit * 1.25)
    if config.get("local_direccion"):
        add_wrap(config["local_direccion"], "Helvetica", fs_sm, "center", lh_sm)
    if config.get("local_telefono"):
        add_wrap(f"Tel: {config['local_telefono']}", "Helvetica", fs_sm, "center", lh_sm)
    if config.get("local_cuit"):
        add_wrap(f"CUIT: {config['local_cuit']}", "Helvetica", fs_sm, "center", lh_sm)
    add_sep()

    if fiscal:
        add_wrap(f"{fiscal['titulo']} ({fiscal['cod']})", "Helvetica-Bold", fs, "center", lh)
        if fiscal["entorno"] == "homo":
            add_wrap("*** COMPROBANTE DE PRUEBA (HOMOLOGACIÓN) ***", "Helvetica-Bold", fs_sm - 0.5, "center", lh_sm)
    else:
        add_wrap("COMPROBANTE INTERNO", "Helvetica-Bold", fs, "center", lh)
        add_wrap(LEYENDA_NO_FACTURA, "Helvetica", fs_sm, "center", lh_sm)
    if venta.get("anulada"):
        ops.append(("esp", 3.0))
        add_wrap("*** VENTA ANULADA ***", "Helvetica-Bold", fs + 1.0, "center", lh + 2.0)
        if venta.get("fecha_anulacion"):
            add_wrap(_fmt_fecha(venta["fecha_anulacion"]), "Helvetica", fs_sm, "center", lh_sm)
    ops.append(("esp", 2.0))
    add_par(f"N° {nro_comp}", _fmt_fecha(venta["fecha"]), "Helvetica", fs_sm, lh_sm)
    add_sep()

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

    if fiscal:
        add_sep()
        add_wrap(f"CAE: {fiscal['cae']}", "Helvetica-Bold", fs_sm, "center", lh_sm)
        add_wrap(f"Vto. CAE: {fiscal['vto']}", "Helvetica", fs_sm, "center", lh_sm)
        if fiscal["qr_url"]:
            lado_qr = (22.0 if es_58 else 26.0) * mm
            ops.append(("qr", fiscal["qr_url"], lado_qr + 3.0 * mm))

    add_sep()
    pie = config.get("ticket_pie") or ""
    if pie:
        add_wrap(pie, "Helvetica-Bold", fs_sm, "center", lh_sm + 0.5)
    add_wrap("Generado con GestorLocal", "Helvetica", fs_sm - 1.0, "center", lh_sm)

    margen_sup = 5.0 * mm
    margen_inf = 8.0 * mm
    alto_total = margen_sup + sum(op[-1] for op in ops) + margen_inf

    c = canvas.Canvas(str(ruta), pagesize=(ancho, alto_total))
    c.setTitle(f"{fiscal['titulo'] if fiscal else 'Ticket'} {nro_comp}")
    y = alto_total - margen_sup
    for op in ops:
        tipo = op[0]
        if tipo == "logo":
            _, info_l, paso = op
            lw, lh_logo = info_l[1], info_l[2]
            _dibujar_logo(c, info_l, (ancho - lw) / 2.0, y - lh_logo)
            y -= paso
        elif tipo == "qr":
            _, url_q, paso = op
            lado = paso - 3.0 * mm
            _dibujar_qr(c, url_q, (ancho - lado) / 2.0, y - lado - 1.0 * mm, lado)
            y -= paso
        elif tipo == "txt":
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


# ==================== COMPROBANTE A4 (INTERNO O FISCAL ARCA) ====================

def _generar_comprobante_a4(venta: dict, config: dict, ruta: Path) -> Path:
    _exigir_reportlab()
    pw, _ = A4
    mx = 16.0 * mm
    my = 16.0 * mm
    util = pw - 2 * mx
    fiscal = _datos_fiscales(venta, config)
    nro_comp = fiscal["nro_comp"] if fiscal else _nro_comprobante(venta["id"], config)
    nombre_local = _pdf_txt(config.get("nombre_local") or "Mi Local")
    leyenda_doc = (
        f"ARCA (ex AFIP) · CAE: {fiscal['cae']} · Vto.: {fiscal['vto']}"
        if fiscal else LEYENDA_NO_FACTURA
    )

    def mon(v: float) -> str:
        return _mon_cfg(v, config)

    c = canvas.Canvas(str(ruta), pagesize=A4)
    c.setTitle(f"{fiscal['titulo'] if fiscal else 'Comprobante'} {nro_comp}")

    cols = [
        ("Cant.", 14.0 * mm, "center"),
        ("Código", 25.0 * mm, "left"),
        ("Producto", 74.0 * mm, "left"),
        ("Precio u.", 22.0 * mm, "right"),
        ("Promo", 20.0 * mm, "right"),
        ("Subtotal", util - 155.0 * mm, "right"),
    ]

    tit_box = f"{fiscal['titulo']} ({fiscal['cod']})" if fiscal else "COMPROBANTE INTERNO"
    ley_box = (
        "HOMOLOGACIÓN - SIN VALIDEZ FISCAL"
        if (fiscal and fiscal["entorno"] == "homo")
        else ("Comprobante electrónico autorizado" if fiscal else LEYENDA_NO_FACTURA)
    )
    y = _a4_dibujar_encabezado(
        c,
        config,
        titulo_doc=tit_box,
        numero_txt=f"N° {nro_comp}",
        fecha_txt=f"Fecha: {_fmt_fecha(venta['fecha'])}",
        leyenda=ley_box,
        badge_alerta="VENTA ANULADA" if venta.get("anulada") else "",
    )
    y = _a4_dibujar_tabla_header(c, cols, y, mx, util)

    for idx, item in enumerate(venta.get("items") or []):
        nombre_ln = simpleSplit(_pdf_txt(item["nombre"]), "Helvetica", 8.6, cols[2][1] - 4.0 * mm) or [""]
        tiene_tag = (item.get("descuento_promo") or 0) > 0 and item.get("promo_etiqueta")
        if tiene_tag:
            nombre_ln.append(_pdf_txt(f"({item['promo_etiqueta']})"))
        alto_fila = max(7.2 * mm, (len(nombre_ln) * 3.8 + 3.4) * mm)
        if y - alto_fila < my + 34.0 * mm:
            y = _a4_salto_pagina_tabla(
                c, config, f"{nombre_local} — {tit_box} {nro_comp} (cont.)", cols, mx, util, leyenda=leyenda_doc
            )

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

    alto_footer = 76.0 * mm if fiscal else 62.0 * mm
    if y - alto_footer < my + 12.0 * mm:
        _a4_dibujar_pie(c, config, leyenda=leyenda_doc)
        c.showPage()
        y = A4[1] - my - 8.0 * mm
    else:
        y -= 8.0 * mm

    izq_w = util * 0.54
    der_w = util * 0.42
    der_x = pw - mx - der_w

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

    # Bloque QR fiscal ARCA arriba del pie
    if fiscal:
        y_qr = my + 14.0 * mm
        if fiscal["qr_url"]:
            _dibujar_qr(c, fiscal["qr_url"], mx, y_qr, 24.0 * mm)
            qx_txt = mx + 28.0 * mm
        else:
            qx_txt = mx
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica-Bold", 10.0)
        c.drawString(qx_txt, y_qr + 18.0 * mm, "ARCA - Comprobante Autorizado")
        c.setFont("Helvetica", 9.0)
        c.drawString(qx_txt, y_qr + 12.0 * mm, f"CAE N°: {fiscal['cae']}")
        c.drawString(qx_txt, y_qr + 7.0 * mm, f"Fecha de Vto. de CAE: {fiscal['vto']}")
        if fiscal["entorno"] == "homo":
            c.setFillColor(colors.HexColor("#B45309"))
            c.setFont("Helvetica-Bold", 8.0)
            c.drawString(qx_txt, y_qr + 2.0 * mm, "ENTORNO DE HOMOLOGACIÓN (SIN VALIDEZ FISCAL)")

    _a4_dibujar_pie(c, config, leyenda=leyenda_doc)
    c.save()
    return Path(ruta)


def generar_ticket_pdf(
    venta: dict, config: dict, ruta: Path | None = None, formato: str = "80mm"
) -> Path:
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


# ==================== PLANTILLA A4: ARQUEO Z / RECIBOS / PEDIDOS ====================

def generar_arqueo_z_pdf(arqueo: dict, config: dict, ruta: Path | None = None) -> Path:
    _exigir_reportlab()
    pw, ph = A4
    mx = 16.0 * mm
    my = 16.0 * mm
    util = pw - 2 * mx
    aid = int(arqueo.get("id") or 0)
    nro_comp = _nro_comprobante(aid, config)
    if ruta is None:
        ruta = carpeta_documentos("arqueos") / f"arqueo_z_{aid:06d}.pdf"
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    def mon(v: float) -> str:
        return _mon_cfg(v or 0.0, config)

    c = canvas.Canvas(str(ruta), pagesize=A4)
    c.setTitle(f"Arqueo Z {nro_comp}")

    fecha_cierre = _fmt_fecha(arqueo.get("fecha_cierre") or "")
    fecha_ap = _fmt_fecha(arqueo.get("fecha_apertura") or "")
    y = _a4_dibujar_encabezado(
        c, config, titulo_doc="ARQUEO DE CAJA (Z)", numero_txt=f"Z {nro_comp}",
        fecha_txt=f"Cierre: {fecha_cierre}" if fecha_cierre else "",
        leyenda=LEYENDA_NO_FACTURA,
        subtitulo_izq=f"Apertura: {fecha_ap}" if fecha_ap else "",
    )

    col_w = (util - 6.0 * mm) / 2.0
    col_der_x = mx + col_w + 6.0 * mm

    def bloque_resumen(x: float, y_top: float, titulo: str, filas: list[tuple[str, str, bool]]) -> float:
        h = (len(filas) * 6.0 + 11.0) * mm
        c.setFillColor(colors.HexColor("#F8FAFC"))
        c.setStrokeColor(colors.HexColor("#CBD5E1"))
        c.setLineWidth(0.7)
        c.roundRect(x, y_top - h, col_w, h, 2.0 * mm, stroke=1, fill=1)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica-Bold", 9.0)
        c.drawString(x + 4.0 * mm, y_top - 5.5 * mm, _pdf_txt(titulo))
        yy = y_top - 11.0 * mm
        for etq, val, dest in filas:
            c.setFillColor(colors.HexColor("#0F172A") if dest else colors.HexColor("#475569"))
            c.setFont("Helvetica-Bold" if dest else "Helvetica", 8.8)
            c.drawString(x + 4.0 * mm, yy, _pdf_txt(etq))
            c.setFont("Helvetica-Bold", 9.0 if dest else 8.8)
            c.drawRightString(x + col_w - 4.0 * mm, yy, _pdf_txt(val))
            yy -= 6.0 * mm
        return y_top - h

    filas_ef = [
        ("Fondo inicial", mon(arqueo.get("monto_inicial") or 0), False),
        ("Ventas en efectivo", f"+ {mon(arqueo.get('ventas_efectivo') or 0)}", False),
        ("Ingresos manuales", f"+ {mon(arqueo.get('ingresos_efectivo') or 0)}", False),
        ("Retiros / egresos", f"- {mon(arqueo.get('retiros_efectivo') or 0)}", False),
        ("Efectivo esperado", mon(arqueo.get("efectivo_esperado") or 0), True),
        ("Efectivo contado", mon(arqueo.get("efectivo_contado") or 0), True),
        ("Diferencia", mon(arqueo.get("diferencia") or 0), True),
    ]
    y_b1 = bloque_resumen(mx, y, "RESUMEN DE EFECTIVO", filas_ef)

    por_medio = arqueo.get("por_medio") or {}
    filas_medios = [
        (m, f"{mon(d.get('total') or 0)} ({int(d.get('cantidad') or 0)})", False)
        for m, d in sorted(por_medio.items(), key=lambda par: par[1].get("total") or 0, reverse=True)
    ]
    if not filas_medios:
        filas_medios.append(("Sin ventas registradas", mon(0), False))
    filas_medios.append(("Total ventas del turno", mon(arqueo.get("total_ventas") or 0), True))
    y_b2 = bloque_resumen(col_der_x, y, "VENTAS POR MEDIO DE PAGO", filas_medios)
    y = min(y_b1, y_b2) - 8.0 * mm

    denominaciones = arqueo.get("denominaciones") or []
    if denominaciones:
        cols_den = [
            ("Denominación", util * 0.45, "left"),
            ("Cantidad", util * 0.25, "center"),
            ("Subtotal", util * 0.30, "right"),
        ]
        y = _a4_dibujar_tabla_header(c, cols_den, y, mx, util)
        for idx, den in enumerate(denominaciones):
            alto_f = 6.8 * mm
            if y - alto_f < my + 24.0 * mm:
                y = _a4_salto_pagina_tabla(c, config, f"Arqueo Z {nro_comp} (cont.)", cols_den, mx, util)
            if idx % 2 == 1:
                c.setFillColor(colors.HexColor("#F8FAFC"))
                c.rect(mx, y - alto_f, util, alto_f, stroke=0, fill=1)
            c.setFillColor(colors.HexColor("#0F172A"))
            c.setFont("Helvetica", 8.5)
            ym = y - 4.5 * mm
            c.drawString(mx + 2.0 * mm, ym, mon(den.get("valor") or 0))
            c.drawCentredString(mx + cols_den[0][1] + cols_den[1][1] / 2.0, ym, str(den.get("cantidad") or 0))
            c.setFont("Helvetica-Bold", 8.5)
            c.drawRightString(pw - mx - 2.0 * mm, ym, mon(den.get("subtotal") or 0))
            y -= alto_f
        y -= 6.0 * mm

    movimientos = arqueo.get("movimientos") or []
    if movimientos:
        cols_mov = [
            ("Hora", 34.0 * mm, "left"),
            ("Tipo", 24.0 * mm, "left"),
            ("Descripción", util - 86.0 * mm, "left"),
            ("Importe", 28.0 * mm, "right"),
        ]
        if y - 20.0 * mm < my + 20.0 * mm:
            _a4_dibujar_pie(c, config)
            c.showPage()
            y = ph - my
        y = _a4_dibujar_tabla_header(c, cols_mov, y, mx, util)
        for idx, mv in enumerate(movimientos):
            alto_f = 6.8 * mm
            if y - alto_f < my + 20.0 * mm:
                y = _a4_salto_pagina_tabla(c, config, f"Movimientos de caja {nro_comp} (cont.)", cols_mov, mx, util)
            if idx % 2 == 1:
                c.setFillColor(colors.HexColor("#F8FAFC"))
                c.rect(mx, y - alto_f, util, alto_f, stroke=0, fill=1)
            ym = y - 4.5 * mm
            cx = mx
            c.setFillColor(colors.HexColor("#475569"))
            c.setFont("Helvetica", 8.0)
            c.drawString(cx + 2.0 * mm, ym, _fmt_fecha(mv.get("fecha") or ""))
            cx += cols_mov[0][1]
            c.setFillColor(colors.HexColor("#0F172A"))
            c.drawString(cx + 2.0 * mm, ym, _pdf_txt(mv.get("tipo") or "").capitalize())
            cx += cols_mov[1][1]
            c.drawString(cx + 2.0 * mm, ym, _pdf_txt(mv.get("motivo") or "-")[:56])
            cx += cols_mov[2][1]
            c.setFont("Helvetica-Bold", 8.3)
            c.drawRightString(cx + cols_mov[3][1] - 2.0 * mm, ym, mon(mv.get("monto") or 0))
            y -= alto_f
        y -= 6.0 * mm

    obs = _pdf_txt(arqueo.get("observaciones") or "")
    if obs and y > my + 22.0 * mm:
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica-Bold", 8.8)
        c.drawString(mx, y, "OBSERVACIONES")
        y -= 5.0 * mm
        c.setFillColor(colors.HexColor("#475569"))
        c.setFont("Helvetica", 8.4)
        for ln in simpleSplit(obs, "Helvetica", 8.4, util):
            c.drawString(mx, y, ln)
            y -= 4.2 * mm

    _a4_dibujar_pie(c, config)
    c.save()
    return Path(ruta)


def generar_recibo_cc_pdf(recibo: dict, config: dict, ruta: Path | None = None) -> Path:
    _exigir_reportlab()
    pw, _ = A4
    mx = 16.0 * mm
    util = pw - 2 * mx
    rid = int(recibo.get("id") or 0)
    nro_comp = _nro_comprobante(rid, config)
    if ruta is None:
        ruta = carpeta_documentos("recibos") / f"recibo_cc_{rid:06d}.pdf"
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    def mon(v: float) -> str:
        return _mon_cfg(v or 0.0, config)

    c = canvas.Canvas(str(ruta), pagesize=A4)
    c.setTitle(f"Recibo {nro_comp}")

    y = _a4_dibujar_encabezado(
        c, config, titulo_doc="RECIBO DE PAGO", numero_txt=f"N° {nro_comp}",
        fecha_txt=f"Fecha: {_fmt_fecha(recibo.get('fecha') or '')}", leyenda=LEYENDA_NO_FACTURA,
    )

    box_cli_h = 24.0 * mm
    c.setFillColor(colors.HexColor("#F8FAFC"))
    c.setStrokeColor(colors.HexColor("#CBD5E1"))
    c.setLineWidth(0.7)
    c.roundRect(mx, y - box_cli_h, util, box_cli_h, 2.0 * mm, stroke=1, fill=1)
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(mx + 5.0 * mm, y - 6.0 * mm, "RECIBIMOS DE:")
    c.setFont("Helvetica-Bold", 11.5)
    c.drawString(mx + 5.0 * mm, y - 12.0 * mm, _pdf_txt(recibo.get("cliente_nombre") or "Cliente"))
    c.setFillColor(colors.HexColor("#475569"))
    c.setFont("Helvetica", 8.8)
    datos_cli = []
    if recibo.get("cliente_documento"):
        datos_cli.append(f"DNI/CUIT: {recibo['cliente_documento']}")
    if recibo.get("cliente_telefono"):
        datos_cli.append(f"Tel: {recibo['cliente_telefono']}")
    if datos_cli:
        c.drawString(mx + 5.0 * mm, y - 18.5 * mm, _pdf_txt("   ·   ".join(datos_cli)))
    y -= box_cli_h + 8.0 * mm

    box_pago_h = 38.0 * mm
    c.setFillColor(colors.white)
    c.setStrokeColor(colors.HexColor("#CBD5E1"))
    c.roundRect(mx, y - box_pago_h, util, box_pago_h, 2.0 * mm, stroke=1, fill=1)
    c.setFillColor(colors.HexColor("#475569"))
    c.setFont("Helvetica", 9.2)
    c.drawString(mx + 5.0 * mm, y - 7.5 * mm, f"Concepto: {_pdf_txt(recibo.get('concepto') or 'Abono a cuenta corriente')}")
    c.drawString(mx + 5.0 * mm, y - 14.0 * mm, f"Medio de pago: {_pdf_txt(recibo.get('medio_pago') or 'Efectivo')}")
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 10.0)
    c.drawString(mx + 5.0 * mm, y - 24.5 * mm, "IMPORTE ABONADO:")
    c.setFont("Helvetica-Bold", 16.0)
    c.drawRightString(pw - mx - 5.0 * mm, y - 25.0 * mm, mon(recibo.get("monto") or 0))
    c.setStrokeColor(colors.HexColor("#E2E8F0"))
    c.line(mx + 4.0 * mm, y - 29.0 * mm, pw - mx - 4.0 * mm, y - 29.0 * mm)
    c.setFillColor(colors.HexColor("#475569"))
    c.setFont("Helvetica", 8.8)
    c.drawString(mx + 5.0 * mm, y - 34.5 * mm, f"Saldo anterior: {mon(recibo.get('saldo_anterior') or 0)}")
    c.setFont("Helvetica-Bold", 9.0)
    c.setFillColor(colors.HexColor("#0F172A"))
    c.drawRightString(pw - mx - 5.0 * mm, y - 34.5 * mm, f"Saldo actual: {mon(recibo.get('saldo_actual') or 0)}")
    y -= box_pago_h + 8.0 * mm

    if recibo.get("nota"):
        c.setFillColor(colors.HexColor("#475569"))
        c.setFont("Helvetica", 8.5)
        for ln in simpleSplit(_pdf_txt(f"Nota: {recibo['nota']}"), "Helvetica", 8.5, util):
            c.drawString(mx, y, ln)
            y -= 4.2 * mm

    _a4_dibujar_pie(c, config)
    c.save()
    return Path(ruta)


def generar_pedido_reposicion_pdf(pedido: dict, config: dict, ruta: Path | None = None) -> Path:
    _exigir_reportlab()
    pw, _ = A4
    mx = 16.0 * mm
    my = 16.0 * mm
    util = pw - 2 * mx
    pid_doc = int(pedido.get("id") or 1)
    nro_comp = _nro_comprobante(pid_doc, config)
    if ruta is None:
        ruta = carpeta_documentos("pedidos") / f"pedido_{datetime.now():%Y%m%d_%H%M%S}.pdf"
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)

    def mon(v: float) -> str:
        return _mon_cfg(v or 0.0, config)

    c = canvas.Canvas(str(ruta), pagesize=A4)
    c.setTitle(f"Pedido de reposición {nro_comp}")

    prov_nom = pedido.get("proveedor_nombre") or ""
    sub_izq = f"Proveedor: {prov_nom}" if prov_nom else "Pedido interno de reposición"
    if pedido.get("proveedor_telefono"):
        sub_izq += f" · Tel: {pedido['proveedor_telefono']}"

    y = _a4_dibujar_encabezado(
        c, config, titulo_doc="PEDIDO DE REPOSICIÓN", numero_txt=f"N° {nro_comp}",
        fecha_txt=f"Fecha: {_fmt_fecha(pedido.get('fecha') or datetime.now().strftime('%Y-%m-%d %H:%M:%S'))}",
        leyenda=LEYENDA_NO_FACTURA, subtitulo_izq=sub_izq,
    )

    cols = [
        ("Código", 26.0 * mm, "left"),
        ("Producto", 78.0 * mm, "left"),
        ("Stock act.", 19.0 * mm, "center"),
        ("Pedir", 16.0 * mm, "center"),
        ("Costo u.", 19.0 * mm, "right"),
        ("Subtotal", util - 158.0 * mm, "right"),
    ]
    y = _a4_dibujar_tabla_header(c, cols, y, mx, util)

    total_est = 0.0
    for idx, it in enumerate(pedido.get("items") or []):
        nom_ln = simpleSplit(_pdf_txt(it.get("nombre") or ""), "Helvetica", 8.5, cols[1][1] - 4.0 * mm) or [""]
        alto_f = max(7.0 * mm, (len(nom_ln) * 3.8 + 3.2) * mm)
        if y - alto_f < my + 24.0 * mm:
            y = _a4_salto_pagina_tabla(c, config, f"Pedido de reposición {nro_comp} (cont.)", cols, mx, util)
        if idx % 2 == 1:
            c.setFillColor(colors.HexColor("#F8FAFC"))
            c.rect(mx, y - alto_f, util, alto_f, stroke=0, fill=1)
        c.setStrokeColor(colors.HexColor("#E2E8F0"))
        c.setLineWidth(0.4)
        c.line(mx, y - alto_f, pw - mx, y - alto_f)

        ym = y - 4.6 * mm
        cx = mx
        c.setFillColor(colors.HexColor("#475569"))
        c.setFont("Helvetica", 7.8)
        c.drawString(cx + 2.0 * mm, ym, _pdf_txt(it.get("codigo") or "-")[:14])
        cx += cols[0][1]
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica", 8.5)
        ytx = ym
        for ln in nom_ln:
            c.drawString(cx + 2.0 * mm, ytx, ln)
            ytx -= 3.7 * mm
        cx += cols[1][1]
        stk = it.get("stock")
        c.drawCentredString(cx + cols[2][1] / 2.0, ym, "-" if stk is None else str(stk))
        cx += cols[2][1]
        cant = int(it.get("cantidad") or 0)
        c.setFont("Helvetica-Bold", 8.5)
        c.drawCentredString(cx + cols[3][1] / 2.0, ym, str(cant))
        cx += cols[3][1]
        costo_u = float(it.get("costo") or 0)
        sub = costo_u * cant
        total_est += sub
        c.setFont("Helvetica", 8.4)
        c.drawRightString(cx + cols[4][1] - 2.0 * mm, ym, mon(costo_u) if costo_u > 0 else "-")
        cx += cols[4][1]
        c.setFont("Helvetica-Bold", 8.5)
        c.drawRightString(cx + cols[5][1] - 2.0 * mm, ym, mon(sub) if sub > 0 else "-")
        y -= alto_f

    y -= 8.0 * mm
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 11.0)
    c.drawRightString(pw - mx, y, f"TOTAL ESTIMADO:  {mon(total_est)}")

    if pedido.get("nota"):
        c.setFillColor(colors.HexColor("#475569"))
        c.setFont("Helvetica", 8.5)
        c.drawString(mx, y, _pdf_txt(f"Nota: {pedido['nota']}")[:70])

    _a4_dibujar_pie(c, config)
    c.save()
    return Path(ruta)


# ==================== ETIQUETAS Y CARTELES ====================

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
    _exigir_reportlab()
    if not items:
        raise ValueError("Seleccioná al menos un producto")
    simbolo = config.get("moneda", "$")
    decimales = int(config.get("decimales", 0))
    _, cols, rows, cw_mm, ch_mm, gx_mm, gy_mm = PRESETS_ETIQUETAS.get(preset, PRESETS_ETIQUETAS["mediana"])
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
                _dibujar_qr(c, cod_val, cx + (cw - lado) / 2.0, y_bot + (area_h - lado) / 2.0, lado)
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
    _exigir_reportlab()
    if not productos:
        raise ValueError("Seleccioná al menos un producto")
    simbolo = config.get("moneda", "$")
    decimales = int(config.get("decimales", 0))
    _, cols, rows, cw_mm, ch_mm, gx_mm, gy_mm = PRESETS_CARTELES.get(preset, PRESETS_CARTELES["gondola"])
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
        promo_txts = [_pdf_txt(etiqueta_promo(pr, simbolo, decimales)) for pr in promos_p[:2]]
        tiene_promo = bool(promo_txts)
        color_acento = colors.HexColor("#DC2626") if tiene_promo else colors.HexColor("#1E3A8A")

        c.setFillColor(colors.white)
        c.setStrokeColor(color_acento)
        c.setLineWidth(1.6 if preset == "gondola" else 2.5)
        c.roundRect(cx, cy, cw, ch, 2.5 * mm, stroke=1, fill=1)

        pad = (4.0 if preset == "gondola" else (8.0 if preset == "oferta" else 12.0)) * mm
        banner_h = (10.0 if preset == "gondola" else (22.0 if preset == "oferta" else 34.0)) * mm
        txt_banner = _pdf_txt(titulo_banner) or (
            "PROMOCIÓN" if tiene_promo else (_pdf_txt(prod.get("categoria")) or _pdf_txt(config.get("nombre_local") or "PRECIO"))
        )

        c.setFillColor(color_acento)
        c.roundRect(cx, cy + ch - banner_h, cw, banner_h, 2.5 * mm, stroke=0, fill=1)
        c.rect(cx, cy + ch - banner_h, cw, banner_h * 0.45, stroke=0, fill=1)
        c.setFillColor(colors.white)
        fs_ban = _tamano_ajuste(
            txt_banner.upper(), "Helvetica-Bold", cw - 2 * pad,
            10.5 if preset == "gondola" else (24.0 if preset == "oferta" else 36.0), 8.0,
        )
        c.setFont("Helvetica-Bold", fs_ban)
        c.drawCentredString(cx + cw / 2.0, cy + ch - banner_h / 2.0 - fs_ban * 0.34, txt_banner.upper())

        y_top = cy + ch - banner_h - (3.5 if preset == "gondola" else 7.0) * mm
        y_bot = cy + pad

        pie_h = (13.0 if (mostrar_codigo_barras and preset == "gondola") else (10.0 if preset == "gondola" else 22.0)) * mm
        if mostrar_codigo_barras:
            lado_qr = min(pie_h, 12.5 * mm if preset == "gondola" else (20.0 * mm if preset == "oferta" else 28.0 * mm))
            cod_val, _ = _valor_codigo(prod)
            _dibujar_qr(c, cod_val, cx + cw - pad - lado_qr, y_bot, lado_qr)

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

        precio_txt = _pdf_txt(formato_moneda(prod["precio"], simbolo, decimales))
        fs_p_max = 31.0 if preset == "gondola" else (64.0 if preset == "oferta" else 98.0)
        fs_p = _tamano_ajuste(precio_txt, "Helvetica-Bold", cw - 2 * pad, fs_p_max, 14.0)
        y_centro = (y_top + y_lim_inf) / 2.0
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica-Bold", fs_p)
        c.drawCentredString(cx + cw / 2.0, y_centro - fs_p * 0.35, precio_txt)

    c.save()
    return Path(ruta)