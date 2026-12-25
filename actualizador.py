"""Actualizador automático contra GitHub Releases (FTech-Company/GestorLocal)."""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

from utils import APP_VERSION, GITHUB_RELEASES_URL, GITHUB_REPO

API_LATEST = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
USER_AGENT = f"GestorLocal/{APP_VERSION}"


def _tupla_version(texto: str) -> tuple[int, ...]:
    nums = [int(n) for n in re.findall(r"\d+", str(texto or ""))]
    return tuple(nums) if nums else (0,)


def _es_mas_nueva(remota: str, local: str = APP_VERSION) -> bool:
    r = list(_tupla_version(remota))
    l = list(_tupla_version(local))
    largo = max(len(r), len(l))
    r.extend([0] * (largo - len(r)))
    l.extend([0] * (largo - len(l)))
    return tuple(r) > tuple(l)


def buscar_actualizacion() -> dict:
    """Consulta la API de GitHub Releases. Devuelve un diccionario con el estado."""
    req = urllib.request.Request(
        API_LATEST,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            datos = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return {
                "ok": False,
                "error": "Todavía no hay releases publicados en GitHub.",
                "version_actual": APP_VERSION,
            }
        return {
            "ok": False,
            "error": f"GitHub respondió con error {err.code}.",
            "version_actual": APP_VERSION,
        }
    except Exception:
        return {
            "ok": False,
            "error": "Sin conexión o no se pudo consultar GitHub.",
            "version_actual": APP_VERSION,
        }

    tag = str(datos.get("tag_name") or "").strip()
    version_remota = tag.lstrip("vV")
    url_pagina = str(datos.get("html_url") or GITHUB_RELEASES_URL)
    notas = str(datos.get("body") or "").strip()

    exe_url = ""
    exe_nombre = ""
    for asset in datos.get("assets") or []:
        nombre = str(asset.get("name") or "")
        if nombre.lower().endswith(".exe"):
            exe_url = str(asset.get("browser_download_url") or "")
            exe_nombre = nombre
            break

    return {
        "ok": True,
        "hay_actualizacion": bool(version_remota and _es_mas_nueva(version_remota, APP_VERSION)),
        "version_actual": APP_VERSION,
        "version_remota": version_remota or tag,
        "tag": tag,
        "url_pagina": url_pagina,
        "exe_url": exe_url,
        "exe_nombre": exe_nombre,
        "notas": notas,
    }


def buscar_actualizacion_async(widget, callback) -> None:
    """Ejecuta buscar_actualizacion en segundo plano y llama callback(resultado) en la UI."""
    def _hilo():
        resultado = buscar_actualizacion()
        try:
            if widget.winfo_exists():
                widget.after(0, lambda: callback(resultado))
        except Exception:
            pass

    threading.Thread(target=_hilo, daemon=True).start()


def puede_auto_instalar() -> bool:
    """True solo cuando la app corre compilada como .exe."""
    return bool(getattr(sys, "frozen", False)) and sys.platform == "win32"


def descargar_e_instalar_async(url_exe: str, widget, al_progreso, al_terminar, al_error) -> None:
    """Descarga el nuevo .exe y prepara el reemplazo automático al cerrar."""
    def _hilo():
        tmp_dir = Path(tempfile.gettempdir())
        destino_tmp = tmp_dir / "GestorLocal_actualizacion.exe"
        try:
            req = urllib.request.Request(url_exe, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                descargado = 0
                bloque = 64 * 1024
                with destino_tmp.open("wb") as salida:
                    while True:
                        chunk = resp.read(bloque)
                        if not chunk:
                            break
                        salida.write(chunk)
                        descargado += len(chunk)
                        if total > 0:
                            pct = int(descargado * 100 / total)
                            widget.after(0, lambda p=pct: al_progreso(p))
            widget.after(0, lambda: al_terminar(destino_tmp))
        except Exception as err:
            try:
                destino_tmp.unlink(missing_ok=True)
            except OSError:
                pass
            widget.after(0, lambda e=str(err): al_error(e))

    threading.Thread(target=_hilo, daemon=True).start()


def lanzar_reemplazo_exe(exe_nuevo: Path) -> None:
    """Crea un .bat que espera el cierre, reemplaza el .exe actual y vuelve a abrir la app."""
    exe_actual = Path(sys.executable).resolve()
    bat_path = Path(tempfile.gettempdir()) / "gestorlocal_update.bat"
    pid = os.getpid()

    contenido = f"""@echo off
chcp 65001 >nul
:esperar
tasklist /FI "PID eq {pid}" 2>nul | find "{pid}" >nul
if not errorlevel 1 (
    timeout /t 1 /nobreak >nul
    goto esperar
)
timeout /t 1 /nobreak >nul
move /Y "{exe_nuevo}" "{exe_actual}" >nul
start "" "{exe_actual}"
del "%~f0"
"""
    bat_path.write_text(contenido, encoding="utf-8")
    subprocess.Popen(
        ["cmd.exe", "/c", str(bat_path)],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        close_fds=True,
    )