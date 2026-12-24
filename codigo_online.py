"""Búsqueda opcional de códigos de barras en Open Food Facts (sin dependencias extra)."""
import json
import threading
import urllib.error
import urllib.request

_URL_OFF = (
    "https://world.openfoodfacts.org/api/v2/product/{codigo}.json"
    "?fields=product_name,product_name_es,brands,quantity,categories_tags"
)
_HEADERS = {
    "User-Agent": "GestorLocal/2.0 (desktop POS; python urllib)"
}

# Caché en memoria: evita repetir pedidos a internet en la misma sesión
_CACHE: dict[str, dict | None] = {}


def limpiar_codigo(codigo: str) -> str:
    """Deja solo caracteres útiles, sin espacios ni saltos de línea del lector."""
    return "".join(str(codigo or "").strip().split())


def _armar_nombre(prod: dict) -> str:
    nombre = (prod.get("product_name_es") or prod.get("product_name") or "").strip()
    marca = str(prod.get("brands") or "").split(",")[0].strip()
    cantidad = str(prod.get("quantity") or "").strip()

    partes = []
    if nombre:
        partes.append(nombre)
    if marca and marca.lower() not in nombre.lower():
        partes.append(marca)
    if cantidad and cantidad.lower() not in nombre.lower():
        partes.append(cantidad)
    return " - ".join(partes) if len(partes) > 1 and not nombre else " ".join(partes)


def _limpiar_categoria(prod: dict) -> str:
    tags = prod.get("categories_tags") or []
    if not tags or not isinstance(tags, list):
        return ""
    ultimo = str(tags[-1])
    if ":" in ultimo:
        ultimo = ultimo.split(":", 1)[1]
    return ultimo.replace("-", " ").strip().capitalize()


def buscar_codigo_online(codigo: str, timeout: float = 4.0) -> dict | None:
    """Consulta Open Food Facts de forma síncrona.

    Devuelve dict {'codigo', 'nombre', 'marca', 'cantidad', 'categoria'}
    o None si no existe o no hay conexión.
    """
    cod = limpiar_codigo(codigo)
    if not cod or not cod.isdigit() or len(cod) < 8:
        return None

    if cod in _CACHE:
        return _CACHE[cod]

    url = _URL_OFF.format(codigo=cod)
    req = urllib.request.Request(url, headers=_HEADERS)

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None

    if data.get("status") != 1:
        _CACHE[cod] = None
        return None

    prod = data.get("product") or {}
    nombre_completo = _armar_nombre(prod)
    if not nombre_completo:
        _CACHE[cod] = None
        return None

    resultado = {
        "codigo": cod,
        "nombre": nombre_completo,
        "marca": str(prod.get("brands") or "").split(",")[0].strip(),
        "cantidad": str(prod.get("quantity") or "").strip(),
        "categoria": _limpiar_categoria(prod),
    }
    _CACHE[cod] = resultado
    return resultado


def buscar_codigo_async(widget, codigo: str, callback, timeout: float = 4.0):
    """Ejecuta la búsqueda en segundo plano y llama a callback(resultado) en el hilo de UI."""
    def _worker():
        res = buscar_codigo_online(codigo, timeout=timeout)
        try:
            if widget.winfo_exists():
                widget.after(0, lambda: callback(res))
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True).start()