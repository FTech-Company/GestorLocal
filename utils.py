"""Rutas, versión, sonido, números y texto. Sin dependencias de la interfaz."""
import math
import os
import re
import sys
import threading
import unicodedata
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

APP_NAME = "GestorLocal"
APP_VERSION = "2.3.3"
GITHUB_REPO = "FTech-Company/GestorLocal"
GITHUB_RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases"
DB_NAME = "gestor.db"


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
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / APP_NAME
    if (portable / DB_NAME).exists():
        return portable
    if (local / DB_NAME).exists():
        return local
    try:
        portable.mkdir(parents=True, exist_ok=True)
        prueba = portable / ".prueba"
        prueba.write_text("ok", encoding="utf-8")
        prueba.unlink()
        return portable
    except OSError:
        local.mkdir(parents=True, exist_ok=True)
        return local


def reproducir_sonido(tipo: str = "ok") -> None:
    """Beep corto no bloqueante al escanear ('ok' o 'error')."""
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


def registrar_error(detalle: str) -> Path:
    ruta = data_dir() / "errores.log"
    with ruta.open("a", encoding="utf-8") as archivo:
        archivo.write(f"--- {datetime.now():%Y-%m-%d %H:%M:%S} ---\n{detalle}\n")
    return ruta


def normalizar(texto) -> str:
    """Minúsculas y sin acentos, para buscar y comparar."""
    plano = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in plano if not unicodedata.combining(c)).casefold().strip()


def parse_numero(valor, simbolo: str = "$") -> float:
    """Acepta 1500, '1.500', '1.500,50', '1500.50', '$ 1.500'."""
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        numero = float(valor)
    else:
        texto = str(valor).strip().replace("\u00a0", "").replace(" ", "")
        for marca in (simbolo.replace(" ", ""), "US$", "U$S", "AR$", "ARS", "$", "€"):
            if marca and texto.upper().startswith(marca.upper()):
                texto = texto[len(marca):]
                break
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
    return numero


def parse_entero(valor) -> int:
    numero = parse_numero(valor)
    if numero < 0 or numero != int(numero):
        raise ValueError(f"'{valor}' debe ser un número entero, 0 o mayor")
    return int(numero)


def redondear(valor: float, decimales: int = 2) -> float:
    paso = Decimal(1).scaleb(-decimales)
    return float(Decimal(str(valor)).quantize(paso, ROUND_HALF_UP))


def formato_moneda(valor: float, simbolo: str = "$", decimales: int = 0) -> str:
    texto = f"{redondear(valor, decimales):,.{decimales}f}"
    texto = texto.replace(",", "_").replace(".", ",").replace("_", ".")
    return f"{simbolo} {texto}".strip()


def numero_a_texto(valor: float) -> str:
    """Formato para campos editables y CSV: 1500 o 1500,50."""
    if valor == int(valor):
        return str(int(valor))
    return f"{valor:.2f}".replace(".", ",")


def recortar(texto: str, largo: int) -> str:
    return texto if len(texto) <= largo else texto[: largo - 1] + "…"