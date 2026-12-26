"""Actualizador automático contra GitHub Releases (FTech-Company/GestorLocal)."""
import hashlib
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
from tkinter import TclError

from utils import APP_VERSION, GITHUB_RELEASES_URL, GITHUB_REPO

API_LATEST = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
USER_AGENT = f"GestorLocal/{APP_VERSION}"
_DESCARGA_LOCK = threading.Lock()


def _separar_version(texto: str) -> tuple[tuple[int, ...], str]:
    limpio = str(texto or "").strip().lstrip("vV").split("+", 1)[0]
    partes = limpio.split("-", 1)
    nums = [int(n) for n in re.findall(r"\d+", partes[0])]
    pre = partes[1].strip().lower() if len(partes) > 1 else ""
    return (tuple(nums) if nums else (0,), pre)


def _es_mas_nueva(remota: str, local: str = APP_VERSION) -> bool:
    r_core, r_pre = _separar_version(remota)
    l_core, l_pre = _separar_version(local)
    r = list(r_core)
    l = list(l_core)
    largo = max(len(r), len(l))
    r.extend([0] * (largo - len(r)))
    l.extend([0] * (largo - len(l)))
    if tuple(r) != tuple(l):
        return tuple(r) > tuple(l)
    return bool(l_pre) and not bool(r_pre)


def _notificar_ui(widget, accion) -> None:
    def _ejecutar():
        try:
            if widget.winfo_exists():
                accion()
        except (TclError, RuntimeError):
            pass

    try:
        widget.after(0, _ejecutar)
    except (TclError, RuntimeError):
        pass


def _escapar_bat(texto: str) -> str:
    return str(texto).replace("%", "%%")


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
        if not isinstance(datos, dict):
            raise ValueError("Respuesta inesperada")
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
    except urllib.error.URLError:
        return {
            "ok": False,
            "error": "Sin conexión o no se pudo consultar GitHub.",
            "version_actual": APP_VERSION,
        }
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
        return {
            "ok": False,
            "error": "GitHub devolvió una respuesta inesperada.",
            "version_actual": APP_VERSION,
        }
    except Exception:
        return {
            "ok": False,
            "error": "No se pudo consultar GitHub en este momento.",
            "version_actual": APP_VERSION,
        }

    tag = str(datos.get("tag_name") or "").strip()
    version_remota = tag.lstrip("vV")
    url_raw = str(datos.get("html_url") or GITHUB_RELEASES_URL)
    url_pagina = url_raw if url_raw.startswith(("https://", "http://")) else GITHUB_RELEASES_URL
    notas = str(datos.get("body") or "").strip()
    publicado_en = str(datos.get("published_at") or "").strip()

    exe_url = ""
    exe_nombre = ""
    exe_size = 0
    exe_sha256 = ""
    candidatos_exe = [
        asset for asset in (datos.get("assets") or [])
        if isinstance(asset, dict)
        and str(asset.get("name") or "").lower().endswith(".exe")
        and str(asset.get("browser_download_url") or "").startswith("https://")
    ]
    if candidatos_exe:
        elegido = next(
            (a for a in candidatos_exe if "gestorlocal" in str(a.get("name") or "").lower()),
            candidatos_exe[0],
        )
        exe_url = str(elegido.get("browser_download_url") or "")
        exe_nombre = str(elegido.get("name") or "")
        try:
            exe_size = int(elegido.get("size") or 0)
        except (TypeError, ValueError):
            exe_size = 0
        digest = str(elegido.get("digest") or "")
        if digest.lower().startswith("sha256:"):
            exe_sha256 = digest.split(":", 1)[1].strip().lower()

    return {
        "ok": True,
        "hay_actualizacion": bool(version_remota and _es_mas_nueva(version_remota, APP_VERSION)),
        "version_actual": APP_VERSION,
        "version_remota": version_remota or tag,
        "tag": tag,
        "url_pagina": url_pagina,
        "exe_url": exe_url,
        "exe_nombre": exe_nombre,
        "exe_size": exe_size,
        "exe_sha256": exe_sha256,
        "notas": notas,
        "publicado_en": publicado_en,
    }


def buscar_actualizacion_async(widget, callback) -> None:
    def _hilo():
        resultado = buscar_actualizacion()
        _notificar_ui(widget, lambda: callback(resultado))

    threading.Thread(target=_hilo, daemon=True).start()


def puede_auto_instalar() -> bool:
    return bool(getattr(sys, "frozen", False)) and sys.platform == "win32"


def carpeta_exe_escribible() -> bool:
    if not puede_auto_instalar():
        return False
    carpeta = Path(sys.executable).resolve().parent
    prueba = carpeta / f".gestorlocal_write_{os.getpid()}.tmp"
    try:
        prueba.write_text("ok", encoding="utf-8")
        return True
    except OSError:
        return False
    finally:
        try:
            prueba.unlink(missing_ok=True)
        except OSError:
            pass


def descargar_e_instalar_async(
    url_exe: str,
    widget,
    al_progreso,
    al_terminar,
    al_error,
    sha256_esperado: str = "",
    exe_size_esperado: int = 0,
) -> None:
    """Descarga el nuevo .exe, valida integridad y prepara el reemplazo al cerrar."""
    def _hilo():
        if not str(url_exe or "").startswith("https://"):
            _notificar_ui(widget, lambda: al_error("La URL de descarga no usa HTTPS."))
            return
        if not _DESCARGA_LOCK.acquire(blocking=False):
            _notificar_ui(widget, lambda: al_error("Ya hay una descarga de actualización en curso."))
            return

        tmp_dir = Path(tempfile.gettempdir())
        destino_tmp = tmp_dir / "GestorLocal_actualizacion.exe"
        parcial = tmp_dir / "GestorLocal_actualizacion.exe.part"
        hash_obj = hashlib.sha256()
        ultimo_pct = -1

        try:
            req = urllib.request.Request(url_exe, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as resp:
                if not str(resp.geturl() or "").startswith("https://"):
                    raise ValueError("La descarga fue redirigida a una conexión no segura.")
                try:
                    total = int(resp.headers.get("Content-Length") or 0)
                except ValueError:
                    total = 0
                if total <= 0 and exe_size_esperado > 0:
                    total = int(exe_size_esperado)
                descargado = 0
                bloque = 64 * 1024
                cabecera = b""
                with parcial.open("wb") as salida:
                    while True:
                        chunk = resp.read(bloque)
                        if not chunk:
                            break
                        if len(cabecera) < 2:
                            cabecera += chunk[: 2 - len(cabecera)]
                        salida.write(chunk)
                        hash_obj.update(chunk)
                        descargado += len(chunk)
                        if total > 0:
                            pct = min(100, int(descargado * 100 / total))
                            if pct != ultimo_pct:
                                ultimo_pct = pct
                                _notificar_ui(widget, lambda p=pct: al_progreso(p))

            if descargado == 0:
                raise ValueError("El archivo descargado está vacío.")
            if total > 0 and descargado != total:
                raise ValueError("La descarga se interrumpió antes de completarse.")
            if cabecera != b"MZ":
                raise ValueError("El archivo descargado no es un ejecutable válido.")
            esperado = str(sha256_esperado or "").strip().lower().removeprefix("sha256:")
            if esperado and hash_obj.hexdigest().lower() != esperado:
                raise ValueError("La verificación de integridad (SHA-256) no coincidió.")

            parcial.replace(destino_tmp)
            _notificar_ui(widget, lambda: al_terminar(destino_tmp))
        except Exception as err:
            for ruta in (parcial, destino_tmp):
                try:
                    ruta.unlink(missing_ok=True)
                except OSError:
                    pass
            mensaje = str(err)
            _notificar_ui(widget, lambda e=mensaje: al_error(e))
        finally:
            _DESCARGA_LOCK.release()

    threading.Thread(target=_hilo, daemon=True).start()


def lanzar_reemplazo_exe(exe_nuevo: Path) -> None:
    """Crea un .bat con respaldo y rollback que reemplaza el .exe al cerrar y relanza la app."""
    origen = Path(exe_nuevo).resolve()
    if not origen.is_file():
        raise FileNotFoundError("No se encontró el ejecutable descargado.")
    if not carpeta_exe_escribible():
        raise PermissionError(
            "No hay permisos de escritura en la carpeta del ejecutable. "
            "Descargá la nueva versión manualmente desde GitHub."
        )

    exe_actual = Path(sys.executable).resolve()
    exe_backup = exe_actual.with_name(f"{exe_actual.name}.bak")
    bat_path = Path(tempfile.gettempdir()) / "gestorlocal_update.bat"
    pid = os.getpid()

    src = _escapar_bat(origen)
    dst = _escapar_bat(exe_actual)
    bak = _escapar_bat(exe_backup)
    dst_dir = _escapar_bat(exe_actual.parent)

    contenido = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "setlocal\r\n"
        f'set "SRC={src}"\r\n'
        f'set "DST={dst}"\r\n'
        f'set "BAK={bak}"\r\n'
        f'set "DST_DIR={dst_dir}"\r\n'
        "set /a INTENTOS=0\r\n"
        ":esperar\r\n"
        "set /a INTENTOS+=1\r\n"
        "if %INTENTOS% GEQ 45 goto reemplazar\r\n"
        f'tasklist /NH /FI "PID eq {pid}" 2>nul | findstr /R /C:" {pid} " >nul\r\n'
        "if not errorlevel 1 (\r\n"
        "    ping 127.0.0.1 -n 2 >nul\r\n"
        "    goto esperar\r\n"
        ")\r\n"
        ":reemplazar\r\n"
        'if not exist "%SRC%" goto fin\r\n'
        "set /a REINT=0\r\n"
        "set TIENE_BAK=0\r\n"
        ":intento_bak\r\n"
        "set /a REINT+=1\r\n"
        'if exist "%DST%" (\r\n'
        '    move /Y "%DST%" "%BAK%" >nul 2>&1\r\n'
        "    if errorlevel 1 (\r\n"
        "        if %REINT% LSS 15 (\r\n"
        "            ping 127.0.0.1 -n 2 >nul\r\n"
        "            goto intento_bak\r\n"
        "        )\r\n"
        "        goto fin\r\n"
        "    )\r\n"
        "    set TIENE_BAK=1\r\n"
        ")\r\n"
        "set /a REINT=0\r\n"
        ":intento_move\r\n"
        "set /a REINT+=1\r\n"
        'move /Y "%SRC%" "%DST%" >nul 2>&1\r\n'
        "if errorlevel 1 (\r\n"
        "    if %REINT% LSS 10 (\r\n"
        "        ping 127.0.0.1 -n 2 >nul\r\n"
        "        goto intento_move\r\n"
        "    )\r\n"
        '    if "%TIENE_BAK%"=="1" move /Y "%BAK%" "%DST%" >nul 2>&1\r\n'
        "    goto abrir\r\n"
        ")\r\n"
        'if "%TIENE_BAK%"=="1" del /F /Q "%BAK%" >nul 2>&1\r\n'
        ":abrir\r\n"
        'cd /d "%DST_DIR%"\r\n'
        'if exist "%DST%" start "" "%DST%"\r\n'
        ":fin\r\n"
        'del "%~f0" >nul 2>&1\r\n'
    )
    bat_path.write_text(contenido, encoding="utf-8", newline="")

    env = os.environ.copy()
    for clave in list(env):
        if clave.startswith(("_PYI_", "_MEI")):
            env.pop(clave, None)

    subprocess.Popen(
        ["cmd.exe", "/c", str(bat_path)],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        close_fds=True,
        env=env,
    )