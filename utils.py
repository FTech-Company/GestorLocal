"""Rutas, versión, sonido, números y texto. Sin dependencias de la interfaz."""
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import unicodedata
import urllib.parse
import webbrowser
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

APP_NAME = "GestorLocal"
APP_VERSION = "3.0.0"
GITHUB_REPO = "FTech-Company/GestorLocal"
GITHUB_RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases"
DB_NAME = "gestor.db"

_MAX_LOG_BYTES = 2 * 1024 * 1024
_LOG_LOCK = threading.Lock()


def resource_path(relativa: str) -> Path:
    """Recursos de solo lectura empaquetados dentro del .exe (por ejemplo, el ícono)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / relativa


def app_dir() -> Path:
    """Carpeta del .exe (compilado) o del código fuente. Nunca la carpeta temporal."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def data_dir() -> Path:
    """Carpeta persistente: 'datos' junto al .exe, o %LOCALAPPDATA% si no se puede escribir."""
    portable = app_dir() / "datos"
    local = (
        Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".local" / "share"))
        / APP_NAME
    )
    if (portable / DB_NAME).is_file():
        return portable
    if (local / DB_NAME).is_file():
        return local
    prueba = portable / ".prueba"
    try:
        portable.mkdir(parents=True, exist_ok=True)
        prueba.write_text("ok", encoding="utf-8")
        return portable
    except OSError:
        local.mkdir(parents=True, exist_ok=True)
        return local
    finally:
        try:
            prueba.unlink(missing_ok=True)
        except OSError:
            pass


def abrir_carpeta(ruta: Path) -> bool:
    """Abre una carpeta en el explorador del sistema. Devuelve True si pudo iniciarla."""
    try:
        destino = Path(ruta).resolve()
        if destino.is_file():
            destino = destino.parent
        if not destino.exists():
            return False
        if sys.platform == "win32":
            os.startfile(str(destino))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(destino)])
        else:
            subprocess.Popen(["xdg-open", str(destino)])
        return True
    except Exception:
        return False


def mostrar_archivo_en_carpeta(ruta: Path) -> bool:
    """Abre el explorador del sistema con el archivo seleccionado si existe."""
    try:
        destino = Path(ruta).resolve()
        if not destino.exists():
            return abrir_carpeta(destino.parent)
        if destino.is_file():
            if sys.platform == "win32":
                subprocess.Popen(["explorer", f"/select,{destino}"])
                return True
            if sys.platform == "darwin":
                subprocess.Popen(["open", "-R", str(destino)])
                return True
        return abrir_carpeta(destino)
    except Exception:
        return False


def sanitizar_ruta_usuario(texto: str) -> str:
    """Oculta la carpeta personal del sistema operativo en textos exportados para soporte."""
    resultado = str(texto or "")
    try:
        home = Path.home()
        home_str = str(home)
    except Exception:
        return resultado
    if len(home_str) <= 3:
        return resultado
    marcador = "%USERPROFILE%" if sys.platform == "win32" else "~"
    variantes = {
        home_str,
        home.as_posix(),
        home_str.replace("\\", "\\\\"),
    }
    flags = re.IGNORECASE if sys.platform == "win32" else 0
    for var in sorted(variantes, key=len, reverse=True):
        if var:
            resultado = re.sub(re.escape(var), lambda _m, m=marcador: m, resultado, flags=flags)
    return resultado


def reproducir_sonido(tipo: str = "ok") -> None:
    """Beep corto no bloqueante al escanear ('ok' o 'error')."""
    if sys.platform != "win32":
        return

    def _sonar():
        try:
            import winsound

            if tipo == "error":
                winsound.Beep(420, 140)
                winsound.Beep(320, 180)
            else:
                winsound.Beep(1150, 80)
        except Exception:
            pass

    threading.Thread(target=_sonar, daemon=True).start()


def _rotar_log(ruta: Path) -> None:
    respaldo = ruta.with_name(f"{ruta.name}.1")
    try:
        if ruta.is_file() and ruta.stat().st_size > _MAX_LOG_BYTES:
            respaldo.unlink(missing_ok=True)
            ruta.replace(respaldo)
    except OSError:
        pass


def registrar_error(detalle: str) -> Path:
    """Registra errores en errores.log con rotación simple por tamaño."""
    try:
        carpeta = data_dir()
    except OSError:
        carpeta = Path(tempfile.gettempdir())
    ruta = carpeta / "errores.log"
    encabezado = f"--- {datetime.now():%Y-%m-%d %H:%M:%S} | v{APP_VERSION} ---"
    bloque = f"{encabezado}\n{detalle or ''}\n"
    with _LOG_LOCK:
        _rotar_log(ruta)
        try:
            with ruta.open("a", encoding="utf-8") as archivo:
                archivo.write(bloque)
        except OSError:
            alternativa = Path(tempfile.gettempdir()) / f"{APP_NAME}_errores.log"
            _rotar_log(alternativa)
            with alternativa.open("a", encoding="utf-8") as archivo:
                archivo.write(bloque)
            return alternativa
    return ruta


def rutas_logs_errores() -> list[Path]:
    """Devuelve los archivos de log existentes (principal, rotado y respaldo en %TEMP%)."""
    candidatos: list[Path] = []
    try:
        carpeta = data_dir()
        candidatos.extend((carpeta / "errores.log", carpeta / "errores.log.1"))
    except OSError:
        pass
    tmp = Path(tempfile.gettempdir())
    candidatos.extend((tmp / f"{APP_NAME}_errores.log", tmp / f"{APP_NAME}_errores.log.1"))
    vistos: set[str] = set()
    existentes: list[Path] = []
    for ruta in candidatos:
        try:
            if not ruta.is_file():
                continue
            clave = str(ruta.resolve()).casefold()
            if clave not in vistos:
                vistos.add(clave)
                existentes.append(ruta)
        except OSError:
            pass
    return existentes


def ruta_log_errores() -> Path:
    """Devuelve el errores.log más reciente (carpeta de datos o respaldo en %TEMP%)."""
    candidatos: list[Path] = []
    try:
        candidatos.append(data_dir() / "errores.log")
    except OSError:
        pass
    candidatos.append(Path(tempfile.gettempdir()) / f"{APP_NAME}_errores.log")
    existentes: list[tuple[float, Path]] = []
    for ruta in candidatos:
        try:
            if ruta.is_file():
                existentes.append((ruta.stat().st_mtime, ruta))
        except OSError:
            pass
    if existentes:
        existentes.sort(key=lambda par: par[0], reverse=True)
        return existentes[0][1]
    return candidatos[0]


def leer_ultimos_errores(max_lineas: int = 40, max_bytes: int = 16384) -> tuple[Path, str]:
    """Lee la cola de errores.log sin cargar archivos grandes en memoria."""
    ruta = ruta_log_errores()
    limite_bytes = max(1, int(max_bytes))
    try:
        if not ruta.is_file():
            return ruta, ""
        tam = ruta.stat().st_size
        with ruta.open("rb") as archivo:
            if tam > limite_bytes:
                archivo.seek(tam - limite_bytes)
            contenido = archivo.read().decode("utf-8", errors="replace")
    except OSError:
        return ruta, ""
    lineas = contenido.splitlines()
    if tam > limite_bytes and len(lineas) > 1:
        lineas = lineas[1:]  # descarta posible línea cortada al inicio
    return ruta, "\n".join(lineas[-max(1, int(max_lineas)):]).strip()


def normalizar(texto) -> str:
    """Minúsculas y sin acentos, para buscar y comparar."""
    if not texto:
        return ""
    plano = unicodedata.normalize("NFKD", str(texto))
    return "".join(c for c in plano if not unicodedata.combining(c)).casefold().strip()


def parse_numero(valor, simbolo: str = "$") -> float:
    """Acepta 1500, '1.500', '1.500,50', '1500.50', '$ 1.500', '-$ 1.500'."""
    if valor is None:
        raise ValueError("Falta un número válido")
    if isinstance(valor, bool):
        raise ValueError(f"'{valor}' no es un número válido")
    if isinstance(valor, (int, float, Decimal)):
        numero = float(valor)
    else:
        texto = str(valor).strip().replace("\u00a0", "").replace(" ", "")
        signo = ""
        if texto.startswith("-"):
            signo = "-"
            texto = texto[1:]
        elif texto.startswith("+"):
            signo = "+"
            texto = texto[1:]
        marca_simbolo = (simbolo or "").replace(" ", "")
        for marca in (marca_simbolo, "US$", "U$S", "AR$", "ARS", "$", "€"):
            if marca and texto.upper().startswith(marca.upper()):
                texto = texto[len(marca):]
                break
        if texto.startswith(("-", "+")):
            if signo:
                raise ValueError(f"'{valor}' no es un número válido")
            signo = texto[0]
            texto = texto[1:]
        if signo == "+":
            signo = ""
        texto = signo + texto
        if not re.fullmatch(r"-?[\d.,]*\d[\d.,]*", texto):
            raise ValueError(f"'{valor}' no es un número válido")
        if "." in texto and "," in texto:
            decimal = "," if texto.rfind(",") > texto.rfind(".") else "."
            miles = "." if decimal == "," else ","
            texto = texto.replace(miles, "").replace(decimal, ".")
        elif texto.count(".") > 1 or texto.count(",") > 1:
            if not re.fullmatch(r"-?\d{1,3}([.,]\d{3})+", texto):
                raise ValueError(f"'{valor}' no es un número válido")
            texto = texto.replace(".", "").replace(",", "")
        elif re.fullmatch(r"-?[1-9]\d{0,2}\.\d{3}", texto):
            texto = texto.replace(".", "")  # 1.500 = mil quinientos
        else:
            texto = texto.replace(",", ".")
        try:
            numero = float(texto)
        except ValueError:
            raise ValueError(f"'{valor}' no es un número válido") from None
    if not math.isfinite(numero):
        raise ValueError("El número no es válido")
    return 0.0 if numero == 0 else numero


def parse_entero(valor) -> int:
    numero = parse_numero(valor)
    if numero < 0 or numero != int(numero):
        raise ValueError(f"'{valor}' debe ser un número entero, 0 o mayor")
    return int(numero)


def redondear(valor: float, decimales: int = 2) -> float:
    if isinstance(valor, bool):
        raise ValueError("El valor numérico no es válido")
    if not isinstance(valor, Decimal):
        numero = float(valor)
        if not math.isfinite(numero):
            raise ValueError("El valor numérico no es válido")
        origen = Decimal(str(numero))
    else:
        if not valor.is_finite():
            raise ValueError("El valor numérico no es válido")
        origen = valor
    dec = max(0, int(decimales))
    paso = Decimal(1).scaleb(-dec)
    try:
        resultado = float(origen.quantize(paso, ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        raise ValueError("El valor numérico no es válido") from None
    return 0.0 if resultado == 0 else resultado


def formato_moneda(valor: float, simbolo: str = "$", decimales: int = 0) -> str:
    dec = max(0, int(decimales))
    redondeado = redondear(valor, dec)
    signo = "-" if redondeado < 0 else ""
    texto = f"{abs(redondeado):,.{dec}f}"
    texto = texto.replace(",", "_").replace(".", ",").replace("_", ".")
    cuerpo = f"{simbolo} {texto}".strip()
    return f"{signo}{cuerpo}"


def numero_a_texto(valor: float) -> str:
    """Formato para campos editables y CSV: 1500 o 1500,50."""
    if isinstance(valor, bool):
        return "0"
    try:
        num = redondear(float(valor), 2)
    except (TypeError, ValueError):
        return "0"
    if num == 0:
        return "0"
    if num.is_integer():
        return str(int(num))
    return f"{num:.2f}".replace(".", ",")


def recortar(texto: str, largo: int) -> str:
    cadena = str(texto or "")
    if largo <= 0:
        return ""
    return cadena if len(cadena) <= largo else cadena[: largo - 1] + "…"


def normalizar_punto_venta(valor) -> str:
    """Valida y formatea el punto de venta en 4 dígitos ('0001' .. '9999')."""
    crudo = str(valor or "").strip()
    if not crudo:
        return "0001"
    digitos = re.sub(r"\D+", "", crudo)
    if not digitos:
        raise ValueError("El punto de venta debe ser un número entre 1 y 9999")
    num = int(digitos)
    if not (1 <= num <= 9999):
        raise ValueError("El punto de venta debe estar entre 1 y 9999")
    return f"{num:04d}"


def formatear_numero_comprobante(numero: int, punto_venta: str | int = 1) -> str:
    """Devuelve el número de comprobante interno formateado, ej.: 0001-00000003."""
    try:
        pv = normalizar_punto_venta(punto_venta)
    except ValueError:
        pv = "0001"
    try:
        n = max(0, int(numero or 0))
    except (TypeError, ValueError):
        n = 0
    return f"{pv}-{n:08d}"


def limpiar_telefono_whatsapp(telefono: str, codigo_pais: str = "549") -> str:
    """Normaliza un teléfono para enlaces wa.me (por defecto Argentina +54 9)."""
    crudo = str(telefono or "").strip()
    if not crudo:
        return ""
    tiene_mas = crudo.startswith("+")
    digitos = re.sub(r"\D+", "", crudo)
    if not digitos:
        return ""
    if digitos.startswith("00"):
        digitos = digitos[2:]
        tiene_mas = True
    if tiene_mas:
        return digitos
    if codigo_pais == "549":
        if digitos.startswith("549") and len(digitos) >= 12:
            return digitos
        if digitos.startswith("0"):
            digitos = digitos.lstrip("0")
        if len(digitos) == 12 and not digitos.startswith("54"):
            if digitos.startswith("1115"):
                digitos = "11" + digitos[4:]
            elif digitos[3:5] == "15":
                digitos = digitos[:3] + digitos[5:]
            elif digitos[4:6] == "15":
                digitos = digitos[:4] + digitos[6:]
        if digitos.startswith("54") and not digitos.startswith("549") and len(digitos) >= 11:
            return "549" + digitos[2:]
        if len(digitos) <= 11 and not digitos.startswith("549"):
            return f"549{digitos}"
        return digitos
    if codigo_pais and not digitos.startswith(codigo_pais) and len(digitos) <= 11:
        return f"{codigo_pais}{digitos}"
    return digitos


def url_whatsapp(telefono: str = "", mensaje: str = "", codigo_pais: str = "549") -> str:
    """Construye la URL wa.me con número opcional y texto codificado."""
    tel = limpiar_telefono_whatsapp(telefono, codigo_pais=codigo_pais) if telefono else ""
    base = f"https://wa.me/{tel}" if tel else "https://wa.me/"
    texto = str(mensaje or "").strip()
    if texto:
        return f"{base}?text={urllib.parse.quote(texto, safe='')}"
    return base


def abrir_whatsapp(telefono: str = "", mensaje: str = "", codigo_pais: str = "549") -> bool:
    """Abre WhatsApp Web / Desktop en el navegador predeterminado."""
    try:
        url = url_whatsapp(telefono, mensaje, codigo_pais=codigo_pais)
        return bool(webbrowser.open(url))
    except Exception:
        return False


def resumen_venta_whatsapp(venta: dict, config: dict | None = None) -> str:
    """Genera un resumen limpio de la venta listo para enviar por WhatsApp."""
    cfg = config or {}
    nombre_local = (cfg.get("nombre_local") or "Mi Local").strip()
    simbolo = cfg.get("moneda") or "$"
    try:
        decimales = max(0, int(cfg.get("decimales") or 0))
    except (TypeError, ValueError):
        decimales = 0
    nro_comp = formatear_numero_comprobante(
        venta.get("id") or 0, cfg.get("punto_venta", "0001")
    )

    fecha_raw = str(venta.get("fecha") or "")
    try:
        fecha_txt = datetime.strptime(fecha_raw, "%Y-%m-%d %H:%M:%S").strftime("%d/%m/%Y %H:%M")
    except ValueError:
        fecha_txt = fecha_raw

    lineas = [f"*{nombre_local}*"]
    encabezado = f"Comprobante N° {nro_comp}"
    if fecha_txt:
        encabezado += f" ({fecha_txt})"
    if venta.get("anulada"):
        encabezado += " · ANULADA"
    lineas.append(encabezado)
    lineas.append("")

    for item in venta.get("items") or []:
        sub_txt = formato_moneda(item.get("subtotal") or 0, simbolo, decimales)
        linea = f"• {item.get('cantidad', 1)}× {item.get('nombre', '')} — {sub_txt}"
        desc_pr = float(item.get("descuento_promo") or 0)
        if desc_pr > 0:
            linea += f" (promo −{formato_moneda(desc_pr, simbolo, decimales)})"
        lineas.append(linea)

    lineas.append("")
    desc_promos = float(venta.get("descuento_promos") or 0)
    if desc_promos > 0:
        lineas.append(
            f"Ahorro promos/packs: −{formato_moneda(desc_promos, simbolo, decimales)}"
        )
    desc_monto = float(venta.get("descuento_monto") or 0)
    if desc_monto > 0:
        pct = float(venta.get("descuento_pct") or 0)
        lineas.append(
            f"Descuento ({pct:g} %): −{formato_moneda(desc_monto, simbolo, decimales)}"
        )
    rec_monto = float(venta.get("recargo_monto") or 0)
    if rec_monto > 0:
        pct_r = float(venta.get("recargo_pct") or 0)
        lineas.append(
            f"Recargo ({pct_r:g} %): +{formato_moneda(rec_monto, simbolo, decimales)}"
        )

    total_txt = formato_moneda(venta.get("total") or 0, simbolo, decimales)
    lineas.append(f"*Total: {total_txt}*")

    pagos = venta.get("pagos") or []
    if len(pagos) > 1:
        detalle_p = ", ".join(
            f"{p.get('medio_pago', '')} {formato_moneda(p.get('monto_total') or 0, simbolo, decimales)}"
            for p in pagos
        )
        lineas.append(f"Pago: {detalle_p}")
    else:
        medio = str(venta.get("medio_pago") or "")
        cuotas = int(venta.get("cuotas") or 1)
        if cuotas > 1:
            cuota_txt = formato_moneda(venta.get("monto_cuota") or 0, simbolo, decimales)
            lineas.append(f"Pago: {medio} ({cuotas}×{cuota_txt})")
        elif medio:
            lineas.append(f"Pago: {medio}")

    vuelto = float(venta.get("vuelto") or 0)
    if vuelto > 0:
        pagado_txt = formato_moneda(venta.get("pagado") or 0, simbolo, decimales)
        vuelto_txt = formato_moneda(vuelto, simbolo, decimales)
        lineas.append(f"Recibido: {pagado_txt} · Vuelto: {vuelto_txt}")

    nota = str(venta.get("nota") or "").strip()
    if nota:
        lineas.append(f"Nota: {nota}")

    pie = str(cfg.get("ticket_pie") or "").strip()
    if pie:
        lineas.append("")
        lineas.append(pie)

    return "\n".join(lineas)


def resumen_saldo_whatsapp(
    cliente: dict,
    movimientos: list[dict] | None = None,
    config: dict | None = None,
) -> str:
    """Arma el mensaje de estado de Cuenta Corriente para enviar por WhatsApp."""
    cfg = config or {}
    nombre_local = (cfg.get("nombre_local") or "Mi Local").strip()
    simbolo = cfg.get("moneda") or "$"
    try:
        decimales = max(0, int(cfg.get("decimales") or 0))
    except (TypeError, ValueError):
        decimales = 0

    nombre_cli = str(cliente.get("nombre") or "Cliente").strip()
    saldo = float(cliente.get("saldo") or 0)
    saldo_txt = formato_moneda(saldo, simbolo, decimales)
    hoy_txt = datetime.now().strftime("%d/%m/%Y")

    lineas = [
        f"Hola {nombre_cli}, te enviamos el resumen de tu cuenta en *{nombre_local}* ({hoy_txt}):",
        "",
        f"*Saldo adeudado actual: {saldo_txt}*",
    ]

    ultimos = list(movimientos or [])[:5]
    if ultimos:
        lineas.append("")
        lineas.append("Últimos movimientos:")
        for m in ultimos:
            f_raw = str(m.get("fecha") or "")
            try:
                f_txt = datetime.strptime(f_raw, "%Y-%m-%d %H:%M:%S").strftime("%d/%m")
            except ValueError:
                f_txt = f_raw[:10]
            tipo = str(m.get("tipo") or "")
            monto_txt = formato_moneda(m.get("monto") or 0, simbolo, decimales)
            if tipo == "compra":
                tag = f"Compra (+{monto_txt})"
                if m.get("venta_id"):
                    tag += f" · Venta #{m['venta_id']}"
            elif tipo == "pago":
                tag = f"Pago (−{monto_txt})"
            else:
                tag = f"Ajuste ({monto_txt})"
            lineas.append(f"• {f_txt}: {tag}")

    lineas.append("")
    if saldo > 0:
        lineas.append("Cuando puedas pasar a saldarlo o transferirnos, avisanos. ¡Gracias!")
    else:
        lineas.append("Tu cuenta se encuentra al día. ¡Gracias!")
    return "\n".join(lineas)


def resumen_pedido_whatsapp(pedido: dict, config: dict | None = None) -> str:
    """Arma el texto de un pedido de reposición listo para enviar por WhatsApp al proveedor."""
    cfg = config or {}
    nombre_local = (cfg.get("nombre_local") or "Mi Local").strip()
    prov_nom = str(pedido.get("proveedor_nombre") or "").strip()
    hoy_txt = datetime.now().strftime("%d/%m/%Y")

    saludo = f"Hola {prov_nom}, " if prov_nom else "Hola, "
    lineas = [
        f"{saludo}te paso el pedido de reposición de *{nombre_local}* ({hoy_txt}):",
        "",
    ]
    for it in pedido.get("items") or []:
        cant = int(it.get("cantidad") or 0)
        if cant <= 0:
            continue
        cod = f" [{it['codigo']}]" if it.get("codigo") else ""
        lineas.append(f"• {cant} u. — {it.get('nombre', '')}{cod}")
    nota = str(pedido.get("nota") or "").strip()
    if nota:
        lineas.append("")
        lineas.append(f"Nota: {nota}")
    lineas.append("")
    lineas.append("Confirmame disponibilidad y precio cuando puedas. ¡Gracias!")
    return "\n".join(lineas)