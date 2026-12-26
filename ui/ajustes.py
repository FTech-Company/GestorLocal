"""Datos del local, comprobantes, ARCA opcional, apariencia, sonido, respaldo y actualizaciones."""
import os
import re
import threading
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import TclError, filedialog

import customtkinter as ctk

import actualizador
from database import MAX_COPIAS_AUTO
from ui import theme as T
from ui.acerca import AcercaDialog
from ui.impresion import FORMATOS_TICKET, INV_FORMATOS
from ui.importar import exportar_con_dialogo
from ui.widgets import (
    button,
    card,
    confirm,
    entry,
    info,
    label,
    option_menu,
    segmented,
    toast,
)
from utils import (
    APP_NAME,
    APP_VERSION,
    GITHUB_RELEASES_URL,
    normalizar_punto_venta,
    parse_entero,
    reproducir_sonido,
)

try:
    import arca_client
except Exception:
    arca_client = None

DECIMALES = {"Sin decimales": "0", "2 decimales": "2"}
TEMAS = {"Oscuro": "dark", "Claro": "light"}

ARCA_ENTORNOS = {
    "Homologación (pruebas)": "homo",
    "Producción (fiscal)": "prod",
}
INV_ARCA_ENTORNOS = {v: k for k, v in ARCA_ENTORNOS.items()}

ARCA_CONDICIONES = {
    "Monotributo (Fact. C)": "monotributo",
    "Resp. Inscripto (A / B)": "responsable_inscripto",
}
INV_ARCA_CONDICIONES = {v: k for k, v in ARCA_CONDICIONES.items()}

PREFIJOS_COPIA = (
    ("antes_de_restaurar_", "Pre-restauración"),
    ("antes_de_precios_", "Pre-precios"),
    ("antes_de_importar_", "Pre-importación"),
    ("auto_", "Auto"),
    ("manual_", "Manual"),
    ("copia_", "Manual"),
)


def _etiqueta_copia(ruta: Path) -> str | None:
    try:
        st = ruta.stat()
    except OSError:
        return None
    nombre = ruta.stem
    etiqueta, resto = None, ""
    for prefijo, texto in PREFIJOS_COPIA:
        if nombre.startswith(prefijo):
            etiqueta, resto = texto, nombre[len(prefijo):]
            break
    fecha_txt = ""
    if resto:
        try:
            fecha_txt = datetime.strptime(resto[:15], "%Y%m%d_%H%M%S").strftime(
                "%d/%m/%Y %H:%M:%S"
            )
        except ValueError:
            fecha_txt = ""
    if not fecha_txt:
        fecha_txt = datetime.fromtimestamp(st.st_mtime).strftime("%d/%m/%Y %H:%M:%S")
    kb = max(1, round(st.st_size / 1024))
    if etiqueta:
        return f"{etiqueta} — {fecha_txt} ({kb} KB)"
    return f"{ruta.name} — {fecha_txt} ({kb} KB)"


def _abrir_directorio(app, carpeta: Path) -> None:
    if not hasattr(os, "startfile"):
        toast(app, f"Carpeta: {carpeta}", "info")
        return
    try:
        carpeta.mkdir(parents=True, exist_ok=True)
        os.startfile(carpeta)
    except OSError as err:
        toast(app, f"No se pudo abrir la carpeta: {err}", "error")


class AjustesPage(ctk.CTkFrame):
    SIN_COPIAS = "Todavía no hay copias guardadas"

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._mapa_copias: dict[str, Path] = {}
        self._update_info: dict | None = None
        self._probando_arca = False

        label(self, "Ajustes", size=24, bold=True).pack(anchor="w", pady=(0, 12))
        zona = ctk.CTkScrollableFrame(self, fg_color="transparent")
        zona.pack(fill="both", expand=True)

        local = self._seccion(zona, "Datos del local y comprobantes")
        local.grid_columnconfigure(1, weight=1)
        self.nombre = entry(local, "Mi Local", width=340)
        self.direccion = entry(local, "Ej.: Av. San Martín 1234", width=340)
        self.telefono = entry(local, "Ej.: 341 555-0123", width=340)
        self.cuit = entry(local, "Opcional (11 dígitos para ARCA)", width=240)
        self.punto_venta = entry(local, "0001", width=100)

        fila_logo = ctk.CTkFrame(local, fg_color="transparent")
        self.logo = entry(fila_logo, "Opcional (.png / .jpg)", width=260)
        self.logo.pack(side="left", padx=(0, 8))
        button(fila_logo, "Elegir imagen…", self._elegir_logo, "ghost", width=122).pack(
            side="left", padx=(0, 6)
        )
        button(fila_logo, "Quitar", self._quitar_logo, "ghost", width=74).pack(side="left")

        self.ticket_pie = entry(local, "¡Gracias por su compra!", width=340)
        self.ticket_formato = segmented(local, list(FORMATOS_TICKET), width=340)
        self.moneda = entry(local, "$", width=100)
        self.decimales = segmented(local, list(DECIMALES))
        self.umbral = entry(local, "5", width=100)

        campos_local = [
            ("Nombre del local", self.nombre),
            ("Dirección", self.direccion),
            ("Teléfono / WhatsApp", self.telefono),
            ("CUIT / ID fiscal", self.cuit),
            ("Punto de venta (4 dígitos)", self.punto_venta),
            ("Logo del local", fila_logo),
            ("Mensaje al pie del ticket", self.ticket_pie),
            ("Formato por defecto", self.ticket_formato),
            ("Símbolo de moneda", self.moneda),
            ("Formato de precios", self.decimales),
            ("Stock bajo cuando quedan (o menos)", self.umbral),
        ]
        for n, (titulo, widget) in enumerate(campos_local):
            label(local, titulo).grid(row=n, column=0, sticky="w", pady=5, padx=(0, 20))
            widget.grid(row=n, column=1, sticky="w", pady=5)
        button(local, "Guardar ajustes", self.guardar).grid(
            row=len(campos_local), column=1, sticky="w", pady=(10, 0)
        )

        # ---------- Facturación electrónica ARCA (opcional) ----------
        arca = self._seccion(zona, "Facturación electrónica ARCA (ex AFIP — opcional)")
        arca.grid_columnconfigure(1, weight=1)
        label(
            arca,
            "Módulo opcional: si permanece desactivado, la caja sigue emitiendo comprobantes internos "
            "como siempre. Para usarlo cargá tu CUIT (11 dígitos) arriba y los certificados .crt / .key.",
            size=12, muted=True, wraplength=760, justify="left",
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))

        self.arca_activo = ctk.CTkSwitch(
            arca,
            text="Activar facturación electrónica ARCA (WSAA / WSFEv1)",
            font=T.font(13),
        )
        self.arca_activo.grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 8))

        self.arca_entorno = segmented(arca, list(ARCA_ENTORNOS), width=360)
        self.arca_condicion = segmented(arca, list(ARCA_CONDICIONES), width=360)
        self.arca_pto_vta = entry(arca, "1", width=100)

        fila_crt = ctk.CTkFrame(arca, fg_color="transparent")
        self.arca_crt = entry(fila_crt, "Ruta del certificado (.crt / .pem)", width=300)
        self.arca_crt.pack(side="left", padx=(0, 8))
        button(fila_crt, "Elegir .crt…", self._elegir_arca_crt, "ghost", width=106).pack(
            side="left", padx=(0, 6)
        )
        button(fila_crt, "Quitar", lambda: self.arca_crt.delete(0, "end"), "ghost", width=68).pack(
            side="left"
        )

        fila_key = ctk.CTkFrame(arca, fg_color="transparent")
        self.arca_key = entry(fila_key, "Ruta de la clave privada (.key)", width=300)
        self.arca_key.pack(side="left", padx=(0, 8))
        button(fila_key, "Elegir .key…", self._elegir_arca_key, "ghost", width=106).pack(
            side="left", padx=(0, 6)
        )
        button(fila_key, "Quitar", lambda: self.arca_key.delete(0, "end"), "ghost", width=68).pack(
            side="left"
        )

        self.arca_emitir_auto = ctk.CTkSwitch(
            arca,
            text="Abrir ventana de facturación ARCA automáticamente después de cada cobro",
            font=T.font(12),
        )

        campos_arca = [
            ("Entorno", self.arca_entorno),
            ("Condición frente al IVA", self.arca_condicion),
            ("Punto de venta ARCA", self.arca_pto_vta),
            ("Certificado (.crt / .pem)", fila_crt),
            ("Clave privada (.key)", fila_key),
        ]
        for idx, (titulo, widget) in enumerate(campos_arca, start=2):
            label(arca, titulo).grid(row=idx, column=0, sticky="w", pady=5, padx=(0, 20))
            widget.grid(row=idx, column=1, sticky="w", pady=5)

        fila_auto = 2 + len(campos_arca)
        self.arca_emitir_auto.grid(row=fila_auto, column=0, columnspan=2, sticky="w", pady=(8, 10))

        fila_btns_arca = ctk.CTkFrame(arca, fg_color="transparent")
        fila_btns_arca.grid(row=fila_auto + 1, column=0, columnspan=2, sticky="w")
        button(fila_btns_arca, "Guardar config. ARCA", self.guardar_arca).pack(
            side="left", padx=(0, 10)
        )
        self.btn_probar_arca = button(
            fila_btns_arca, "Probar conexión ARCA", self.probar_conexion_arca, "ghost"
        )
        self.btn_probar_arca.pack(side="left")

        self.lbl_estado_arca = label(
            arca,
            "",
            size=12, muted=True, wraplength=760, justify="left",
        )
        self.lbl_estado_arca.grid(row=fila_auto + 2, column=0, columnspan=2, sticky="w", pady=(8, 0))

        apariencia = self._seccion(zona, "Apariencia y pantalla")
        fila_ap = ctk.CTkFrame(apariencia, fg_color="transparent")
        fila_ap.pack(anchor="w", fill="x")
        self.tema = segmented(fila_ap, list(TEMAS), lambda v: app.cambiar_tema(TEMAS[v]))
        self.tema.pack(side="left", padx=(0, 16))
        button(
            fila_ap, "Pantalla completa (F11)",
            lambda: getattr(app, "_alternar_pantalla_completa", lambda _e=None: None)(),
            "ghost",
        ).pack(side="left")

        sonido = self._seccion(zona, "Escáner y sonido")
        fila_son = ctk.CTkFrame(sonido, fg_color="transparent")
        fila_son.pack(anchor="w")
        self.switch_sonido = ctk.CTkSwitch(
            fila_son, text="Sonido al escanear (beep de confirmación y error)",
            font=T.font(13), command=self._guardar_sonido,
        )
        self.switch_sonido.pack(side="left", padx=(0, 16))
        button(
            fila_son, "Probar beep", lambda: reproducir_sonido("ok"), "ghost", width=110
        ).pack(side="left")

        respaldo = self._seccion(zona, "Respaldo y exportación")
        botones = ctk.CTkFrame(respaldo, fg_color="transparent")
        botones.pack(anchor="w")
        for texto, comando, estilo in [
                ("Crear copia manual", self.copiar, "primary"),
                ("Exportar a Excel", lambda: exportar_con_dialogo(app, ".xlsx"), "ghost"),
                ("Exportar a CSV", lambda: exportar_con_dialogo(app, ".csv"), "ghost")]:
            button(botones, texto, comando, estilo).pack(side="left", padx=(0, 10))

        label(respaldo, "Restaurar una copia anterior:", size=12, muted=True).pack(
            anchor="w", pady=(12, 4))
        fila_restaurar = ctk.CTkFrame(respaldo, fg_color="transparent")
        fila_restaurar.pack(anchor="w")
        self.selector_copia = option_menu(fila_restaurar, [self.SIN_COPIAS], width=320)
        self.selector_copia.pack(side="left", padx=(0, 10))
        self.btn_restaurar_sel = button(
            fila_restaurar, "Restaurar seleccionada", self.restaurar_seleccionada, "ghost")
        self.btn_restaurar_sel.pack(side="left", padx=(0, 10))
        button(fila_restaurar, "Elegir archivo...", self.restaurar, "ghost").pack(side="left")

        self.info_copias = label(respaldo, "", size=12, muted=True)
        self.info_copias.pack(anchor="w", pady=(10, 2))
        label(respaldo, f"Tus datos están en: {app.db.ruta}", size=12, muted=True,
              wraplength=760, justify="left").pack(anchor="w", pady=(0, 8))
        carpetas = ctk.CTkFrame(respaldo, fg_color="transparent")
        carpetas.pack(anchor="w")
        button(carpetas, "Abrir carpeta de datos", self.abrir_carpeta, "ghost").pack(
            side="left", padx=(0, 10))
        button(carpetas, "Abrir carpeta de copias", self.abrir_carpeta_copias, "ghost").pack(
            side="left")

        ejemplos = self._seccion(zona, "Productos de ejemplo")
        self.vaciar_boton = button(ejemplos, "Vaciar ejemplos", self.vaciar, "danger")
        self.vaciar_boton.pack(anchor="w")

        acerca = self._seccion(zona, "Versión, actualizaciones y soporte")
        label(acerca, f"{APP_NAME} — Versión {APP_VERSION}", size=14, bold=True).pack(anchor="w")
        self.lbl_estado_update = label(
            acerca,
            "Comprobá si hay una versión nueva disponible en GitHub.",
            size=12, muted=True, wraplength=740, justify="left",
        )
        self.lbl_estado_update.pack(anchor="w", pady=(4, 10))
        fila_upd = ctk.CTkFrame(acerca, fg_color="transparent")
        fila_upd.pack(anchor="w")
        self.btn_buscar_upd = button(
            fila_upd, "Buscar actualizaciones", self.buscar_actualizacion, "primary"
        )
        self.btn_buscar_upd.pack(side="left", padx=(0, 10))
        self.btn_instalar_upd = button(
            fila_upd, "Actualizar ahora", self.instalar_actualizacion, "ghost"
        )
        button(
            fila_upd, "Acerca de / Diagnóstico", lambda: AcercaDialog(self.app), "ghost"
        ).pack(side="left", padx=(0, 10))
        button(
            fila_upd, "Ver en GitHub",
            lambda: webbrowser.open(GITHUB_RELEASES_URL), "ghost"
        ).pack(side="left")

    @staticmethod
    def _seccion(master, titulo):
        caja = card(master)
        caja.pack(fill="x", pady=(0, 12), padx=(0, 6))
        label(caja, titulo, size=16, bold=True).pack(anchor="w", padx=18, pady=(14, 8))
        cuerpo = ctk.CTkFrame(caja, fg_color="transparent")
        cuerpo.pack(fill="x", padx=18, pady=(0, 16))
        return cuerpo

    def _elegir_logo(self):
        elegido = filedialog.askopenfilename(
            parent=self.app,
            title="Seleccionar logo del local",
            filetypes=[
                ("Imágenes", "*.png *.jpg *.jpeg *.webp *.bmp"),
                ("Todos los archivos", "*.*"),
            ],
        )
        if not elegido:
            return
        self.logo.delete(0, "end")
        self.logo.insert(0, elegido)

    def _quitar_logo(self):
        self.logo.delete(0, "end")

    def _elegir_arca_crt(self):
        elegido = filedialog.askopenfilename(
            parent=self.app,
            title="Seleccionar certificado ARCA (.crt / .pem)",
            filetypes=[
                ("Certificados", "*.crt *.pem *.cer"),
                ("Todos los archivos", "*.*"),
            ],
        )
        if not elegido:
            return
        self.arca_crt.delete(0, "end")
        self.arca_crt.insert(0, elegido)

    def _elegir_arca_key(self):
        elegido = filedialog.askopenfilename(
            parent=self.app,
            title="Seleccionar clave privada ARCA (.key)",
            filetypes=[
                ("Clave privada", "*.key *.pem"),
                ("Todos los archivos", "*.*"),
            ],
        )
        if not elegido:
            return
        self.arca_key.delete(0, "end")
        self.arca_key.insert(0, elegido)

    def _recopilar_arca(self, exigir_completo: bool = False) -> dict:
        activo = bool(self.arca_activo.get())
        entorno = ARCA_ENTORNOS.get(self.arca_entorno.get(), "homo")
        condicion = ARCA_CONDICIONES.get(self.arca_condicion.get(), "monotributo")
        raw_pv = self.arca_pto_vta.get().strip() or "1"
        try:
            pv_num = parse_entero(raw_pv)
        except ValueError:
            raise ValueError("El punto de venta ARCA debe ser un número entero (1 a 99999)") from None
        if not (1 <= pv_num <= 99999):
            raise ValueError("El punto de venta ARCA debe estar entre 1 y 99999")

        crt_txt = self.arca_crt.get().strip()
        key_txt = self.arca_key.get().strip()
        cuit_txt = self.cuit.get().strip()
        cuit_dig = re.sub(r"\D+", "", cuit_txt)

        if exigir_completo or activo:
            if len(cuit_dig) != 11:
                raise ValueError(
                    "Para usar ARCA cargá un CUIT válido de 11 dígitos en «Datos del local»."
                )
            if not crt_txt:
                raise ValueError("Seleccioná el archivo de certificado (.crt / .pem).")
            if not Path(crt_txt).expanduser().is_file():
                raise ValueError(f"No se encontró el certificado: {crt_txt}")
            if not key_txt:
                raise ValueError("Seleccioná el archivo de clave privada (.key).")
            if not Path(key_txt).expanduser().is_file():
                raise ValueError(f"No se encontró la clave privada: {key_txt}")
        else:
            if crt_txt and not Path(crt_txt).expanduser().is_file():
                raise ValueError(f"No se encontró el certificado: {crt_txt}")
            if key_txt and not Path(key_txt).expanduser().is_file():
                raise ValueError(f"No se encontró la clave privada: {key_txt}")

        return {
            "local_cuit": cuit_txt,
            "arca_activo": "1" if activo else "0",
            "arca_entorno": entorno,
            "arca_condicion_iva": condicion,
            "arca_pto_vta": str(pv_num),
            "arca_crt_path": crt_txt,
            "arca_key_path": key_txt,
            "arca_emitir_auto": "1" if self.arca_emitir_auto.get() else "0",
        }

    def guardar_arca(self):
        try:
            datos = self._recopilar_arca(exigir_completo=False)
        except ValueError as err:
            toast(self.app, str(err), "error")
            self.lbl_estado_arca.configure(text=f"⚠ {err}", text_color=T.ESTADOS["sin"][2])
            return

        self.app.db.guardar_ajustes(**datos)
        self.arca_pto_vta.delete(0, "end")
        self.arca_pto_vta.insert(0, datos["arca_pto_vta"])

        estado_txt = (
            f"ARCA activado en {INV_ARCA_ENTORNOS.get(datos['arca_entorno'], datos['arca_entorno'])} "
            f"· Pto. Vta. {int(datos['arca_pto_vta']):04d}"
            if datos["arca_activo"] == "1"
            else "ARCA desactivado (modo comprobante interno)."
        )
        self.lbl_estado_arca.configure(
            text=estado_txt,
            text_color=T.ESTADOS["ok"][2] if datos["arca_activo"] == "1" else T.MUTED,
        )
        toast(self.app, "Configuración de ARCA guardada")

        pag_caja = self.app.paginas.get("caja")
        if pag_caja is not None and hasattr(pag_caja, "refresh"):
            pag_caja.refresh()

    def probar_conexion_arca(self):
        if self._probando_arca:
            return
        if arca_client is None:
            msg = "No se encontró el módulo arca_client.py."
            self.lbl_estado_arca.configure(text=f"⚠ {msg}", text_color=T.ESTADOS["sin"][2])
            toast(self.app, msg, "error")
            return
        try:
            datos = self._recopilar_arca(exigir_completo=True)
        except ValueError as err:
            self.lbl_estado_arca.configure(text=f"⚠ {err}", text_color=T.ESTADOS["sin"][2])
            toast(self.app, str(err), "error")
            return

        cfg = self.app.db.config_arca()
        cfg.update(datos)

        self._probando_arca = True
        self.btn_probar_arca.configure(state="disabled", text="Probando conexión…")
        self.lbl_estado_arca.configure(
            text="Conectando con WSAA y WSFEv1 de ARCA…",
            text_color=T.MUTED,
        )

        def _worker():
            try:
                res = arca_client.probar_conexion(cfg)
                self._despachar_prueba_arca(True, res)
            except Exception as err:
                self._despachar_prueba_arca(False, str(err))

        threading.Thread(target=_worker, daemon=True).start()

    def _despachar_prueba_arca(self, ok: bool, payload):
        try:
            self.after(0, lambda: self._al_terminar_prueba_arca(ok, payload))
        except TclError:
            pass

    def _al_terminar_prueba_arca(self, ok: bool, payload):
        self._probando_arca = False
        if not self.winfo_exists():
            return
        self.btn_probar_arca.configure(state="normal", text="Probar conexión ARCA")
        if not ok:
            self.lbl_estado_arca.configure(
                text=f"✗ Error de conexión ARCA: {payload}",
                text_color=T.ESTADOS["sin"][2],
            )
            toast(self.app, "No se pudo conectar con ARCA", "error")
            return

        ent = "Producción" if payload.get("entorno") == "prod" else "Homologación"
        srv = payload.get("servidores") or {}
        pv = int(payload.get("pto_vta") or 1)
        tipo = int(payload.get("tipo_cbte") or 11)
        tipo_nom = (
            arca_client.TIPOS_CBTE.get(tipo, (f"Tipo {tipo}", "", ""))[0]
            if arca_client is not None
            else f"Tipo {tipo}"
        )
        ultimo = int(payload.get("ultimo_nro") or 0)
        resumen = (
            f"✓ Conexión OK ({ent}) · App:{srv.get('app', '?')} / Db:{srv.get('db', '?')} / "
            f"Auth:{srv.get('auth', '?')} · Pto. Vta. {pv:04d} · Último {tipo_nom}: N° {ultimo}"
        )
        self.lbl_estado_arca.configure(text=resumen, text_color=T.ESTADOS["ok"][2])
        toast(self.app, f"Conexión ARCA exitosa ({ent})")

    def _guardar_sonido(self):
        activo = "1" if self.switch_sonido.get() else "0"
        self.app.db.guardar_ajustes(sonido_escaneo=activo)
        if activo == "1":
            reproducir_sonido("ok")

    def buscar_actualizacion(self):
        self.btn_buscar_upd.configure(state="disabled", text="Buscando...")
        self.btn_instalar_upd.pack_forget()
        self.lbl_estado_update.configure(text="Consultando GitHub Releases...")
        actualizador.buscar_actualizacion_async(self, self._al_recibir_update)

    def _al_recibir_update(self, res: dict):
        if not self.winfo_exists():
            return
        self.btn_buscar_upd.configure(state="normal", text="Buscar actualizaciones")
        if not res.get("ok"):
            self.lbl_estado_update.configure(text=res.get("error", "No se pudo verificar."))
            toast(self.app, res.get("error", "No se pudo verificar"), "error")
            return
        self._update_info = res
        if res.get("hay_actualizacion"):
            remota = res.get("version_remota", "")
            if actualizador.puede_auto_instalar() and res.get("exe_url"):
                texto_btn = f"Descargar e instalar v{remota}"
            else:
                texto_btn = f"Abrir descarga v{remota}"
            notas = (res.get("notas") or "").strip().splitlines()
            detalle = f" · {notas[0][:120]}" if notas else ""
            self.lbl_estado_update.configure(
                text=f"¡Hay una nueva versión disponible: v{remota}! (Tenés v{APP_VERSION}).{detalle}"
            )
            self.btn_instalar_upd.configure(text=texto_btn, state="normal")
            self.btn_instalar_upd.pack(
                side="left", padx=(0, 10), after=self.btn_buscar_upd
            )
            toast(self.app, f"Nueva versión disponible: v{remota}", "info")
        else:
            self.lbl_estado_update.configure(
                text=f"Tenés la última versión (v{APP_VERSION})."
            )
            toast(self.app, "GestorLocal está actualizado", "ok")

    def instalar_actualizacion(self):
        info_upd = self._update_info or {}
        url_exe = info_upd.get("exe_url") or ""
        url_pagina = info_upd.get("url_pagina") or GITHUB_RELEASES_URL
        if not actualizador.puede_auto_instalar() or not url_exe:
            webbrowser.open(url_pagina)
            return
        if not confirm(
            self.app,
            "Actualizar GestorLocal",
            f"Se va a descargar la versión v{info_upd.get('version_remota')} y la app se reiniciará sola para instalarla.",
            "Actualizar ahora",
        ):
            return
        self.btn_instalar_upd.configure(state="disabled", text="Descargando 0%...")
        self.btn_buscar_upd.configure(state="disabled")
        actualizador.descargar_e_instalar_async(
            url_exe,
            self,
            al_progreso=self._al_progreso_descarga,
            al_terminar=self._al_terminar_descarga,
            al_error=self._al_fallar_descarga,
            sha256_esperado=info_upd.get("exe_sha256", ""),
        )

    def _al_progreso_descarga(self, pct: int):
        if self.winfo_exists():
            self.btn_instalar_upd.configure(text=f"Descargando {pct}%...")

    def _al_terminar_descarga(self, ruta_exe: Path):
        if not self.winfo_exists():
            return
        self.lbl_estado_update.configure(text="Descarga completa. Reiniciando para actualizar...")
        try:
            actualizador.lanzar_reemplazo_exe(ruta_exe)
        except Exception as err:
            self._al_fallar_descarga(f"No se pudo iniciar el reemplazo: {err}")
            return
        self.app._salir()

    def _al_fallar_descarga(self, err: str):
        if not self.winfo_exists():
            return
        self.btn_buscar_upd.configure(state="normal")
        self.btn_instalar_upd.configure(state="normal", text="Reintentar descarga")
        self.lbl_estado_update.configure(text=f"No se pudo descargar: {err}")
        toast(self.app, "Error al descargar la actualización", "error")

    def _actualizar_copias(self):
        copias = self.app.db.listar_copias()
        self._mapa_copias = {}
        for ruta in copias:
            texto = _etiqueta_copia(ruta)
            if texto is None:
                continue
            if texto in self._mapa_copias:
                texto = f"{texto} [{ruta.stem[-6:]}]"
            base, contador = texto, 2
            while texto in self._mapa_copias:
                texto = f"{base} ({contador})"
                contador += 1
            self._mapa_copias[texto] = ruta

        if self._mapa_copias:
            etiquetas = list(self._mapa_copias.keys())
            actual = self.selector_copia.get()
            self.selector_copia.configure(values=etiquetas, state="normal")
            self.selector_copia.set(actual if actual in self._mapa_copias else etiquetas[0])
            self.btn_restaurar_sel.configure(state="normal")
        else:
            self.selector_copia.configure(values=[self.SIN_COPIAS], state="disabled")
            self.selector_copia.set(self.SIN_COPIAS)
            self.btn_restaurar_sel.configure(state="disabled")

        auto = sum(1 for c in copias if c.name.startswith("auto_"))
        self.info_copias.configure(
            text=f"Respaldos automáticos: {auto} (se conservan los últimos {MAX_COPIAS_AUTO}) "
                 f"· Total en copias/: {len(self._mapa_copias)}"
        )

    def refresh(self):
        db = self.app.db
        pares = (
            (self.nombre, "nombre_local"),
            (self.direccion, "local_direccion"),
            (self.telefono, "local_telefono"),
            (self.cuit, "local_cuit"),
            (self.punto_venta, "punto_venta"),
            (self.logo, "local_logo"),
            (self.ticket_pie, "ticket_pie"),
            (self.moneda, "moneda"),
            (self.umbral, "umbral"),
            (self.arca_pto_vta, "arca_pto_vta"),
            (self.arca_crt, "arca_crt_path"),
            (self.arca_key, "arca_key_path"),
        )
        for campo, clave in pares:
            campo.delete(0, "end")
            campo.insert(0, db.ajuste(clave))

        self.ticket_formato.set(INV_FORMATOS.get(db.ajuste("ticket_formato"), "Ticket 80 mm"))
        self.decimales.set(
            next((k for k, v in DECIMALES.items() if v == db.ajuste("decimales")), "Sin decimales")
        )
        self.tema.set(next((k for k, v in TEMAS.items() if v == db.ajuste("tema")), "Oscuro"))

        if db.ajuste("arca_activo") == "1":
            self.arca_activo.select()
        else:
            self.arca_activo.deselect()
        self.arca_entorno.set(
            INV_ARCA_ENTORNOS.get(db.ajuste("arca_entorno"), "Homologación (pruebas)")
        )
        self.arca_condicion.set(
            INV_ARCA_CONDICIONES.get(db.ajuste("arca_condicion_iva"), "Monotributo (Fact. C)")
        )
        if db.ajuste("arca_emitir_auto") == "1":
            self.arca_emitir_auto.select()
        else:
            self.arca_emitir_auto.deselect()

        if db.ajuste("arca_activo") == "1":
            ent_vis = INV_ARCA_ENTORNOS.get(db.ajuste("arca_entorno"), "Homologación (pruebas)")
            pv_vis = db.ajuste("arca_pto_vta") or "1"
            self.lbl_estado_arca.configure(
                text=f"Estado: ARCA activo ({ent_vis}) · Pto. Vta. {pv_vis}",
                text_color=T.ESTADOS["ok"][2],
            )
        else:
            self.lbl_estado_arca.configure(
                text="Estado: desactivado (modo comprobante interno).",
                text_color=T.MUTED,
            )

        if db.ajuste("sonido_escaneo") != "0":
            self.switch_sonido.select()
        else:
            self.switch_sonido.deselect()
        self.vaciar_boton.configure(state="normal" if db.cantidad_ejemplos() else "disabled")
        self._actualizar_copias()

    def guardar(self):
        try:
            umbral = parse_entero(self.umbral.get())
        except ValueError:
            toast(self.app, "El umbral debe ser un número entero, 0 o mayor", "error")
            return
        try:
            pv = normalizar_punto_venta(self.punto_venta.get())
        except ValueError as err:
            toast(self.app, str(err), "error")
            self.punto_venta.focus_set()
            return
        logo_ruta = self.logo.get().strip()
        if logo_ruta and not Path(logo_ruta).expanduser().is_file():
            toast(self.app, "El archivo de logo seleccionado no existe", "error")
            return

        self.app.db.guardar_ajustes(
            nombre_local=self.nombre.get().strip() or "Mi Local",
            local_direccion=self.direccion.get().strip(),
            local_telefono=self.telefono.get().strip(),
            local_cuit=self.cuit.get().strip(),
            punto_venta=pv,
            local_logo=logo_ruta,
            ticket_pie=self.ticket_pie.get().strip(),
            ticket_formato=FORMATOS_TICKET.get(self.ticket_formato.get(), "80mm"),
            moneda=self.moneda.get().strip() or "$",
            decimales=DECIMALES[self.decimales.get()],
            umbral=umbral,
        )
        self.punto_venta.delete(0, "end")
        self.punto_venta.insert(0, pv)
        self.app.actualizar_nombre()
        toast(self.app, "Ajustes guardados")

    def on_submit(self, _evento):
        self.guardar()

    def copiar(self):
        try:
            destino = self.app.db.crear_copia()
        except Exception as err:
            toast(self.app, f"No se pudo crear la copia: {err}", "error")
            return
        self._actualizar_copias()
        toast(self.app, f"Copia creada: copias/{destino.name}")

    def restaurar_seleccionada(self):
        ruta = self._mapa_copias.get(self.selector_copia.get())
        if not ruta:
            toast(self.app, "No hay una copia válida seleccionada", "error")
            return
        self._restaurar_ruta(ruta)

    def restaurar(self):
        ruta = filedialog.askopenfilename(
            parent=self.app, initialdir=self.app.db.carpeta_copias(),
            filetypes=[("Copia de GestorLocal", "*.db")])
        if not ruta:
            return
        self._restaurar_ruta(Path(ruta))

    def _restaurar_ruta(self, ruta: Path):
        if not confirm(
                self.app, "Restaurar copia",
                f"Los datos actuales se reemplazan por los de:\n{ruta.name}\n\n"
                "Antes se guarda un respaldo de lo que tenés ahora.", "Restaurar", True):
            return
        try:
            previa = self.app.db.restaurar_copia(ruta)
        except ValueError as error:
            info(self.app, "No se pudo restaurar", str(error))
            return
        self.app.actualizar_nombre()
        self.app.cambiar_tema(self.app.db.ajuste("tema"))
        self.refresh()
        toast(self.app, f"Copia restaurada (respaldo previo: {previa.name})")

    def abrir_carpeta(self):
        _abrir_directorio(self.app, self.app.db.ruta.parent)

    def abrir_carpeta_copias(self):
        _abrir_directorio(self.app, self.app.db.carpeta_copias())

    def vaciar(self):
        if confirm(self.app, "Vaciar ejemplos",
                   "Se borran los productos de ejemplo que no hayas modificado.", "Vaciar", True):
            self.app.db.vaciar_ejemplos()
            self.refresh()
            toast(self.app, "Ejemplos eliminados")