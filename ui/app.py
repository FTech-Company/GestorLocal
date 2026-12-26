"""Ventana principal: barra lateral, navegación con flechas (menú y pestañas), splash y atajos."""
import sys
import traceback

import customtkinter as ctk

import actualizador
from database import Database
from ui import theme as T
from ui.acerca import AcercaDialog
from ui.ajustes import AjustesPage
from ui.arqueo import ArqueoPage
from ui.caja import CajaPage
from ui.carga import CargaPage
from ui.clientes import ClientesPage
from ui.dialogs import ProductDialog
from ui.historial import HistorialPage
from ui.importar import ImportarPage
from ui.inicio import InicioPage
from ui.inicio_app import AsistenteInicialDialog, SplashWindow
from ui.productos import ProductosPage
from ui.proveedores import ProveedoresPage
from ui.seguridad import SeguridadDialog
from ui.widgets import Modal, button, card, estilizar_tablas, label, toast
from utils import APP_VERSION, registrar_error, resource_path

SECCIONES = [
    ("inicio", "🏠  Inicio", InicioPage),
    ("caja", "🛒  Caja y ventas", CajaPage),
    ("arqueo", "🧮  Arqueo de caja", ArqueoPage),
    ("clientes", "👥  Clientes", ClientesPage),
    ("proveedores", "🚚  Proveedores", ProveedoresPage),
    ("productos", "📦  Productos", ProductosPage),
    ("carga", "⚡  Carga rápida", CargaPage),
    ("historial", "🕒  Historial", HistorialPage),
    ("importar", "🔁  Importar / Exportar", ImportarPage),
    ("ajustes", "⚙  Ajustes", AjustesPage),
]

ATAJOS = [
    ("↑ / ↓", "Moverse entre secciones del menú lateral"),
    ("← / →", "Cambiar entre pestañas o filtros de la pantalla actual"),
    ("Alt + ↑ / ↓", "Moverse por el menú incluso desde un campo de texto"),
    ("Alt + ← / →", "Cambiar de pestaña incluso desde un campo de texto"),
    ("Enter", "Entrar al campo principal, buscar/escanear o guardar en Carga rápida"),
    ("Esc", "Cerrar ventana emergente o salir del campo para navegar con flechas"),
    ("Ctrl + N", "Nuevo producto desde cualquier pantalla"),
    ("Ctrl + F", "Ir a Productos y enfocar el buscador"),
    ("F2", "En Caja: buscar producto · En catálogos: buscador · Otras: ir a Caja"),
    ("F9", "En Caja (Cobrar): cobrar venta · Otras pantallas: ir a Caja"),
    ("F11", "Alternar modo pantalla completa / normal"),
    ("Ctrl + Enter", "En Caja (Cobrar): cobrar · En Carga/Ajustes: guardar"),
    ("Ctrl + S", "Guardar pantalla actual / Cobrar en Caja"),
    ("Ctrl + 1 … 9", "Cambiar rápido entre las primeras 9 secciones del menú"),
    ("F1", "Mostrar esta ayuda de atajos"),
]


class AtajosDialog(Modal):
    """Guía rápida de atajos de teclado."""

    def __init__(self, app):
        super().__init__(app, "Atajos de teclado")
        label(self, "Atajos de teclado", size=18, bold=True).pack(
            anchor="w", padx=20, pady=(18, 10)
        )
        caja = card(self, fg_color=T.CARD, corner_radius=10)
        caja.pack(fill="x", padx=20, pady=(0, 14))
        cuerpo = ctk.CTkFrame(caja, fg_color="transparent")
        cuerpo.pack(fill="x", padx=16, pady=12)
        cuerpo.grid_columnconfigure(1, weight=1)
        for fila, (tecla, descripcion) in enumerate(ATAJOS):
            pill = ctk.CTkLabel(
                cuerpo, text=tecla, width=116, height=26, corner_radius=6,
                fg_color=T.BG, text_color=T.TEXT, font=T.font(12, True),
            )
            pill.grid(row=fila, column=0, sticky="w", padx=(0, 14), pady=4)
            label(cuerpo, descripcion, size=13, wraplength=440).grid(
                row=fila, column=1, sticky="w", pady=4
            )
        button(self, "Cerrar  (Esc)", self.destroy, "ghost").pack(
            anchor="e", padx=20, pady=(0, 16)
        )


class App(ctk.CTk):
    perfil = "dueno"

    def __init__(self):
        super().__init__(fg_color=T.BG)
        self.db = Database()
        self._copia_automatica()
        ctk.set_appearance_mode(self.db.ajuste("tema"))
        estilizar_tablas(self)
        self.title(f"GestorLocal v{APP_VERSION}")
        self.geometry("1240x720")
        self.minsize(1080, 600)
        icono = resource_path("icono.ico")
        if icono.exists() and self.tk.call("tk", "windowingsystem") == "win32":
            try:
                self.iconbitmap(str(icono))
            except Exception:
                pass

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._navegando_teclado = False
        self._pantalla_completa = False
        self._estaba_zoomed = False
        self._saliendo = False
        self._job_update: str | None = None
        self._jobs_foco_menu: list[str] = []
        self.indicadores = {}
        self._armar_barra()
        self.paginas, self.actual = {}, None

        for tecla in ("<Return>", "<KP_Enter>", "<Control-s>", "<Control-S>"):
            self.bind(tecla, self._enviar)
        for tecla in ("<Control-Return>", "<Control-KP_Enter>"):
            self.bind(tecla, self._confirmar_atajo)
        for tecla in ("<Control-f>", "<Control-F>"):
            self.bind(tecla, self._buscar_global)
        for tecla in ("<Control-n>", "<Control-N>"):
            self.bind(tecla, self._nuevo_producto)
        self.bind("<F1>", self._mostrar_atajos)
        self.bind("<F2>", self._accion_f2)
        self.bind("<F9>", self._accion_f9)
        self.bind("<F11>", self._alternar_pantalla_completa)
        self.bind("<Up>", lambda e: self._mover_menu(e, -1, False))
        self.bind("<Down>", lambda e: self._mover_menu(e, 1, False))
        self.bind("<Alt-Up>", lambda e: self._mover_menu(e, -1, True))
        self.bind("<Alt-Down>", lambda e: self._mover_menu(e, 1, True))
        self.bind("<Left>", lambda e: self._mover_pestana(e, -1, False))
        self.bind("<Right>", lambda e: self._mover_pestana(e, 1, False))
        self.bind("<Alt-Left>", lambda e: self._mover_pestana(e, -1, True))
        self.bind("<Alt-Right>", lambda e: self._mover_pestana(e, 1, True))
        self.bind("<Escape>", self._volver_al_menu)
        self.bind_all("<Button-1>", self._al_hacer_clic, add="+")
        for idx, (clave, _, _) in enumerate(SECCIONES, start=1):
            if idx <= 9:
                self.bind(f"<Control-Key-{idx}>", lambda e, c=clave: self._ir_atajo(e, c))

        self.protocol("WM_DELETE_WINDOW", self._salir)
        self.ir("inicio")
        self.withdraw()
        SplashWindow(self, self.db.ajuste("nombre_local"), self._despues_de_splash)

    def _despues_de_splash(self):
        if self._saliendo:
            return
        self.deiconify()
        if self.tk.call("tk", "windowingsystem") == "win32":
            try:
                if not self._hay_modal_abierto():
                    self.state("zoomed")
            except Exception:
                pass
        if self.db.ajuste("asistente_completado") != "1":
            self.after(120, lambda: None if self._saliendo else AsistenteInicialDialog(self))
        else:
            self.after(90, lambda: None if self._saliendo else self._enfocar_ventana_inicial())
        self._job_update = self.after(3000, self._chequear_actualizacion_inicio)

    def _chequear_actualizacion_inicio(self):
        self._job_update = None
        if self._saliendo:
            return
        actualizador.buscar_actualizacion_async(self, self._avisar_actualizacion)

    def _avisar_actualizacion(self, res: dict):
        if self._saliendo:
            return
        if res.get("ok") and res.get("hay_actualizacion"):
            ver = res.get("version_remota", "")
            toast(
                self,
                f"Nueva versión v{ver} disponible (Acerca de o Ajustes)",
                "info",
            )

    def _alternar_pantalla_completa(self, event=None):
        if event is not None and not self._evento_de_app(event):
            return
        self._pantalla_completa = not self._pantalla_completa
        try:
            if self._pantalla_completa:
                try:
                    self._estaba_zoomed = self.state() == "zoomed"
                except Exception:
                    self._estaba_zoomed = False
                self.attributes("-fullscreen", True)
            else:
                self.attributes("-fullscreen", False)
                if (
                    getattr(self, "_estaba_zoomed", False)
                    and self.tk.call("tk", "windowingsystem") == "win32"
                ):
                    self.after(
                        20,
                        lambda: None if (self._saliendo or self._hay_modal_abierto()) else self.state("zoomed"),
                    )
        except Exception:
            pass
        return "break"

    def _enfocar_ventana_inicial(self):
        if self._saliendo or self._hay_modal_abierto():
            return
        try:
            self.focus_force()
            self.focus_set()
        except Exception:
            pass

    def _armar_barra(self):
        barra = ctk.CTkFrame(self, width=232, corner_radius=0, fg_color=T.SIDEBAR)
        barra.grid(row=0, column=0, sticky="nsw")
        barra.pack_propagate(False)

        cab = ctk.CTkFrame(barra, fg_color="transparent")
        cab.pack(fill="x", padx=16, pady=(16, 10))
        badge = ctk.CTkFrame(cab, width=32, height=32, corner_radius=8, fg_color=T.ACCENT)
        badge.pack(side="left", padx=(0, 10))
        badge.pack_propagate(False)
        ctk.CTkLabel(badge, text="GL", font=T.font(13, True), text_color="#FFFFFF").pack(
            expand=True
        )
        self.titulo_local = ctk.CTkLabel(
            cab, text="", font=T.font(15, True), text_color=T.TEXT,
            wraplength=154, justify="left", anchor="w",
        )
        self.titulo_local.pack(side="left", fill="x", expand=True)

        ctk.CTkFrame(barra, height=1, fg_color=T.HOVER).pack(fill="x", padx=16, pady=(0, 8))

        self.botones = {}
        for clave, texto, _ in SECCIONES:
            fila_btn = ctk.CTkFrame(barra, fg_color="transparent", height=34)
            fila_btn.pack(fill="x", padx=(8, 12), pady=1)
            fila_btn.pack_propagate(False)

            indicador = ctk.CTkFrame(
                fila_btn, width=4, height=20, corner_radius=2, fg_color="transparent"
            )
            indicador.pack(side="left", padx=(0, 6))

            boton = ctk.CTkButton(
                fila_btn, text=texto, anchor="w", height=32, corner_radius=8,
                font=T.font(13), fg_color="transparent", hover_color=T.HOVER,
                text_color=T.TEXT, command=lambda c=clave: self.ir(c),
            )
            boton.pack(side="left", fill="both", expand=True)
            self.botones[clave] = boton
            self.indicadores[clave] = indicador

        button(
            barra, f"ℹ  Acerca de · v{APP_VERSION}", self._mostrar_acerca, "ghost",
            height=26, anchor="w", font=T.font(11),
            border_width=0, text_color=T.MUTED,
        ).pack(side="bottom", fill="x", padx=14, pady=(0, 6))
        label(
            barra, "↑↓ Menú  ·  ←→ Pestañas  ·  F1", size=10, muted=True, anchor="center"
        ).pack(side="bottom", fill="x", padx=12, pady=(0, 2))
        self.switch_tema = ctk.CTkSwitch(
            barra, text="Modo oscuro", font=T.font(12),
            text_color=T.TEXT, progress_color=T.ACCENT,
            command=lambda: self.cambiar_tema("dark" if self.switch_tema.get() else "light"),
        )
        self.switch_tema.pack(side="bottom", anchor="w", padx=18, pady=(6, 4))
        button(
            barra, "⌨  Atajos (F1)", self._mostrar_atajos, "ghost",
            height=28, anchor="w", font=T.font(12),
        ).pack(side="bottom", fill="x", padx=14, pady=(0, 2))
        button(
            barra, "💾  Copias de seguridad", self._mostrar_seguridad, "ghost",
            height=28, anchor="w", font=T.font(12),
        ).pack(side="bottom", fill="x", padx=14, pady=(0, 4))

        if self.db.ajuste("tema") == "dark":
            self.switch_tema.select()
        self.actualizar_nombre()

    # ---------- respaldos y compatibilidad temporal ----------
    def es_dueno(self) -> bool:
        return True

    def con_dueno(self, _accion: str, al_autorizar, al_cerrar=None):
        al_autorizar()

    def actualizar_perfil_ui(self):
        pagina = self.paginas.get(self.actual)
        if pagina is not None and hasattr(pagina, "refresh"):
            pagina.refresh()

    def _mostrar_seguridad(self):
        self._cancelar_foco_menu()
        SeguridadDialog(self)

    def _mostrar_acerca(self, event=None):
        if event is not None and not self._evento_de_app(event):
            return
        self._cancelar_foco_menu()
        AcercaDialog(self)
        return "break"

    def _copia_automatica(self):
        try:
            self.db.crear_copia_automatica()
        except Exception as error:
            registrar_error(f"Respaldo automático: {error!r}")

    @staticmethod
    def _tiene_alt(event) -> bool:
        if event is None:
            return False
        state = int(getattr(event, "state", 0) or 0)
        mask = 0x20000 if sys.platform == "win32" else 0x0008
        return bool(state & mask)

    def _hay_modal_abierto(self) -> bool:
        try:
            hijos = self.winfo_children()
        except Exception:
            return False
        for w in hijos:
            try:
                if isinstance(w, ctk.CTkToplevel) and w.winfo_exists():
                    if not getattr(w, "_modal_cerrado", False):
                        return True
            except Exception:
                pass
        return False

    def _evento_de_app(self, event) -> bool:
        if event is not None:
            widget = getattr(event, "widget", None)
            if widget is not None and hasattr(widget, "winfo_toplevel"):
                try:
                    if widget.winfo_toplevel() is not self:
                        return False
                except Exception:
                    return False
        return not self._hay_modal_abierto()

    def _cancelar_foco_menu(self):
        for job in self._jobs_foco_menu:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        self._jobs_foco_menu.clear()

    def _mantener_foco_menu(self):
        self._cancelar_foco_menu()

        def _reclamar():
            if not self._saliendo and self._navegando_teclado and not self._hay_modal_abierto():
                try:
                    self.focus_set()
                except Exception:
                    pass

        _reclamar()
        for ms in (10, 60, 150, 260, 400):
            self._jobs_foco_menu.append(self.after(ms, _reclamar))

    def _al_hacer_clic(self, event):
        if not self._navegando_teclado and not self._jobs_foco_menu:
            return
        widget = getattr(event, "widget", None)
        if widget is not None and hasattr(widget, "winfo_toplevel"):
            try:
                if widget.winfo_toplevel() is not self:
                    return
            except Exception:
                return
        self._cancelar_foco_menu()
        self._navegando_teclado = False

    def _widget_en_edicion(self) -> bool:
        if self._navegando_teclado:
            return False
        try:
            widget = self.focus_get()
        except (KeyError, AttributeError):
            return False
        if widget is None:
            return False
        return widget.winfo_class() in (
            "Entry", "Text", "TEntry", "Treeview",
            "Listbox", "Spinbox", "TCombobox", "Menu",
        )

    @classmethod
    def _obtener_tabview(cls, contenedor):
        tab = getattr(contenedor, "pestanas", None)
        if isinstance(tab, ctk.CTkTabview):
            try:
                if tab.winfo_exists() and tab.winfo_ismapped():
                    return tab
            except Exception:
                pass
        try:
            hijos = contenedor.winfo_children()
        except Exception:
            return None
        for w in hijos:
            if isinstance(w, ctk.CTkTabview):
                try:
                    if w.winfo_exists() and w.winfo_ismapped():
                        return w
                except Exception:
                    pass
            hallado = cls._obtener_tabview(w)
            if hallado is not None:
                return hallado
        return None

    @classmethod
    def _buscar_primer_campo_visible(cls, contenedor):
        try:
            hijos = contenedor.winfo_children()
        except Exception:
            return None
        for w in hijos:
            if isinstance(w, (ctk.CTkEntry, ctk.CTkTextbox)):
                try:
                    if w.winfo_exists() and w.winfo_ismapped() and w.cget("state") != "disabled":
                        return w
                except Exception:
                    pass
            else:
                hallado = cls._buscar_primer_campo_visible(w)
                if hallado is not None:
                    return hallado
        return None

    @classmethod
    def _enfocar_busqueda(cls, pagina):
        candidatos = (
            getattr(pagina, "scan_entrada", None),
            getattr(pagina, "busqueda", None),
            getattr(getattr(pagina, "form", None), "nombre", None),
        )
        elegido = None
        for campo in candidatos:
            if campo is not None:
                try:
                    if campo.winfo_exists() and campo.winfo_ismapped():
                        elegido = campo
                        break
                except Exception:
                    pass
        if elegido is None:
            tabview = cls._obtener_tabview(pagina)
            if tabview is not None:
                try:
                    elegido = cls._buscar_primer_campo_visible(tabview.tab(tabview.get()))
                except Exception:
                    elegido = None
        if elegido is None:
            elegido = cls._buscar_primer_campo_visible(pagina)
        if elegido is not None:
            try:
                elegido.focus_set()
                if isinstance(elegido, ctk.CTkEntry):
                    elegido.select_range(0, "end")
                    elegido.icursor("end")
            except Exception:
                pass

    def actualizar_nombre(self):
        self.titulo_local.configure(text=self.db.ajuste("nombre_local"))

    def cambiar_tema(self, tema: str):
        self.db.guardar_ajustes(tema=tema)
        ctk.set_appearance_mode(tema)
        estilizar_tablas(self)
        self.switch_tema.select() if tema == "dark" else self.switch_tema.deselect()
        if self.actual in ("ajustes", "inicio") and self.actual in self.paginas:
            self.paginas[self.actual].refresh()

    def ir(self, clave: str, buscar: bool = False):
        if clave not in self.paginas:
            clase = next((c for k, _, c in SECCIONES if k == clave), None)
            if clase is None:
                return
            self.paginas[clave] = clase(self, self)
        if self.actual and self.actual in self.paginas:
            self.paginas[self.actual].grid_forget()
        self.actual = clave
        pagina = self.paginas[clave]
        pagina.grid(row=0, column=1, sticky="nsew", padx=22, pady=18)
        for nombre, boton in self.botones.items():
            activo = nombre == clave
            boton.configure(
                fg_color=T.SELECTED if activo else "transparent",
                text_color=T.TEXT,
                hover_color=T.SELECTED_HOVER if activo else T.HOVER,
                font=T.font(13, activo),
            )
            self.indicadores[nombre].configure(
                fg_color=T.ACCENT if activo else "transparent"
            )
        try:
            if not self._hay_modal_abierto():
                self.focus_set()
        except Exception:
            pass
        pagina.refresh()
        if buscar:
            self._cancelar_foco_menu()
            self._navegando_teclado = False
            self.after(
                50,
                lambda p=pagina: None if (self._saliendo or self._hay_modal_abierto()) else self._enfocar_busqueda(p),
            )
        elif self._navegando_teclado:
            self._mantener_foco_menu()

    # ---------- navegación con flechas (formularios + pestañas + menú) ----------
    def _posicion_cursor_en_inicio(self, widget) -> bool:
        try:
            if widget.winfo_class() in ("Entry", "TEntry"):
                return int(widget.index("insert")) == 0
            if widget.winfo_class() == "Text":
                return str(widget.index("insert")) == "1.0"
        except Exception:
            pass
        return True

    def _mover_menu(self, event, delta: int, forzar: bool = False):
        if not self._evento_de_app(event):
            return

        if not forzar and self._widget_en_edicion():
            try:
                widget = self.focus_get()
            except Exception:
                widget = None
            if widget is not None and widget.winfo_class() in ("Entry", "TEntry"):
                destino = widget.tk_focusNext() if delta > 0 else widget.tk_focusPrev()
                if destino is not None:
                    destino.focus_set()
                    return "break"
            return

        claves = [c for c, _, _ in SECCIONES]
        if self.actual not in claves:
            return
        self._navegando_teclado = True
        nuevo_idx = (claves.index(self.actual) + delta) % len(claves)
        self.ir(claves[nuevo_idx])
        return "break"

    def _mover_pestana(self, event, delta: int, forzar: bool = False):
        if not self._evento_de_app(event):
            return

        if not forzar and self._widget_en_edicion():
            try:
                widget = self.focus_get()
            except Exception:
                widget = None
            if (
                delta < 0
                and widget is not None
                and widget.winfo_class() in ("Entry", "TEntry", "Text")
                and self._posicion_cursor_en_inicio(widget)
            ):
                self._navegando_teclado = True
                self._mantener_foco_menu()
                return "break"
            return

        pagina = self.paginas.get(self.actual)
        if pagina is None:
            return

        tabview = self._obtener_tabview(pagina)
        if tabview is not None:
            try:
                nombres = list(
                    getattr(tabview, "_name_list", None)
                    or tabview._segmented_button.cget("values")
                )
            except Exception:
                nombres = []
            if len(nombres) >= 2:
                actual = tabview.get()
                if actual in nombres:
                    self._navegando_teclado = True
                    nuevo = nombres[(nombres.index(actual) + delta) % len(nombres)]
                    tabview.set(nuevo)
                    cmd = getattr(tabview, "_command", None)
                    if callable(cmd):
                        cmd()
                    self._mantener_foco_menu()
                    return "break"

        filtro = getattr(pagina, "filtro", None)
        if isinstance(filtro, ctk.CTkSegmentedButton):
            try:
                visible = filtro.winfo_exists() and filtro.winfo_ismapped()
                valores = list(filtro.cget("values") or [])
            except Exception:
                visible, valores = False, []
            if visible and len(valores) >= 2:
                actual = filtro.get()
                if actual in valores:
                    self._navegando_teclado = True
                    nuevo = valores[(valores.index(actual) + delta) % len(valores)]
                    filtro.set(nuevo)
                    cmd = getattr(filtro, "_command", None)
                    if callable(cmd):
                        cmd(nuevo)
                    self._mantener_foco_menu()
                    return "break"

        if not forzar and delta > 0:
            return self._entrar_a_pagina(event)

    def _entrar_a_pagina(self, event):
        if not self._evento_de_app(event):
            return
        self._cancelar_foco_menu()
        self._navegando_teclado = False
        pagina = self.paginas.get(self.actual)
        if pagina is not None:
            self._enfocar_busqueda(pagina)
        return "break"

    def _volver_al_menu(self, event):
        if not self._evento_de_app(event):
            return
        self._navegando_teclado = True
        self._mantener_foco_menu()
        return "break"

    # ---------- atajos globales ----------
    def _ir_atajo(self, event, clave: str):
        if not self._evento_de_app(event) or self._tiene_alt(event):
            return
        self._cancelar_foco_menu()
        self._navegando_teclado = False
        self.ir(clave)
        return "break"

    def _buscar_global(self, event):
        if not self._evento_de_app(event) or self._tiene_alt(event):
            return
        self._cancelar_foco_menu()
        self._navegando_teclado = False
        self.ir("productos", buscar=True)
        return "break"

    def _nuevo_producto(self, event):
        if not self._evento_de_app(event) or self._tiene_alt(event):
            return
        self._cancelar_foco_menu()
        ProductDialog(self, self._al_crear_desde_atajo)
        return "break"

    def _al_crear_desde_atajo(self):
        if self.actual == "ajustes":
            return
        if self.actual == "carga":
            self.paginas["carga"].form.set_categories(self.db.categorias())
            return
        pagina = self.paginas.get(self.actual)
        if pagina is not None and hasattr(pagina, "refresh"):
            pagina.refresh()

    def _accion_f2(self, event):
        if not self._evento_de_app(event):
            return
        self._cancelar_foco_menu()
        self._navegando_teclado = False
        if self.actual == "caja":
            self.paginas["caja"].accion_f2()
        elif self.actual in ("productos", "historial", "clientes", "proveedores"):
            self._enfocar_busqueda(self.paginas[self.actual])
        else:
            self.ir("caja")
            self.paginas["caja"].ir_a_cobrar()
        return "break"

    def _accion_f9(self, event):
        if not self._evento_de_app(event):
            return
        self._cancelar_foco_menu()
        self._navegando_teclado = False
        if self.actual == "caja":
            self.paginas["caja"].accion_f9()
        else:
            self.ir("caja")
            self.paginas["caja"].ir_a_cobrar()
            toast(self, "Caja lista — presioná F9 o Ctrl+Enter para cobrar")
        return "break"

    def _confirmar_atajo(self, event):
        if not self._evento_de_app(event) or self._tiene_alt(event):
            return
        enviar = getattr(self.paginas.get(self.actual), "on_submit", None)
        if enviar:
            enviar(event)
        return "break"

    def _mostrar_atajos(self, event=None):
        if event is not None and not self._evento_de_app(event):
            return
        self._cancelar_foco_menu()
        AtajosDialog(self)
        return "break"

    def _enviar(self, event):
        if not self._evento_de_app(event):
            return
        if event.keysym in ("s", "S") and self._tiene_alt(event):
            return
        if self._navegando_teclado and event.keysym in ("Return", "KP_Enter"):
            return self._entrar_a_pagina(event)
        enviar = getattr(self.paginas.get(self.actual), "on_submit", None)
        if enviar:
            enviar(event)

    def report_callback_exception(self, tipo, valor, tb):
        registrar_error("".join(traceback.format_exception(tipo, valor, tb)))
        if not self._saliendo:
            toast(self, f"Ocurrió un error: {valor}", "error")

    def _salir(self):
        if self._saliendo:
            return
        self._saliendo = True
        if self._job_update is not None:
            try:
                self.after_cancel(self._job_update)
            except Exception:
                pass
            self._job_update = None
        timer_toast = getattr(self, "_toast_after", None)
        if timer_toast is not None:
            try:
                self.after_cancel(timer_toast)
            except Exception:
                pass
            self._toast_after = None
        self._cancelar_foco_menu()
        try:
            self._copia_automatica()
        finally:
            try:
                self.db.cerrar()
            except Exception:
                pass
            try:
                self.destroy()
            except Exception:
                pass