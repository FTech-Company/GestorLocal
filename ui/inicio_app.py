"""Animación inicial (Splash) y asistente de configuración de primera vez."""
import customtkinter as ctk

from ui import theme as T
from ui.widgets import Modal, button, card, entry, label, option_menu, segmented


class SplashWindow(ctk.CTkToplevel):
    """Pantalla de bienvenida animada al iniciar GestorLocal."""

    def __init__(self, master, nombre_local: str, al_terminar):
        super().__init__(master, fg_color=T.BG)
        self.al_terminar = al_terminar
        self._cerrado = False
        self._paso = 0
        self._total_pasos = 34
        self._alpha = 0.0

        self.overrideredirect(True)
        self.attributes("-topmost", True)

        ancho, alto = 460, 268
        self.update_idletasks()
        sx = (self.winfo_screenwidth() - ancho) // 2
        sy = (self.winfo_screenheight() - alto) // 2
        self.geometry(f"{ancho}x{alto}+{sx}+{sy}")

        try:
            self.attributes("-alpha", 0.0)
            self._soporta_alpha = True
        except Exception:
            self._soporta_alpha = False

        marco = ctk.CTkFrame(
            self,
            fg_color=T.CARD,
            corner_radius=16,
            border_width=1,
            border_color=T.ACCENT,
        )
        marco.pack(fill="both", expand=True, padx=2, pady=2)

        badge = ctk.CTkFrame(
            marco,
            width=58,
            height=58,
            corner_radius=14,
            fg_color=T.ACCENT,
        )
        badge.pack(pady=(34, 12))
        badge.pack_propagate(False)
        ctk.CTkLabel(
            badge,
            text="GL",
            font=T.font(22, True),
            text_color="#FFFFFF",
        ).pack(expand=True)

        label(marco, nombre_local or "GestorLocal", size=22, bold=True).pack()
        self.lbl_estado = label(
            marco, "Iniciando base de datos...", size=12, muted=True
        )
        self.lbl_estado.pack(pady=(6, 18))

        self.barra = ctk.CTkProgressBar(
            marco,
            width=310,
            height=7,
            corner_radius=4,
            progress_color=T.ACCENT,
            fg_color=T.BG,
        )
        self.barra.set(0.0)
        self.barra.pack()

        label(
            marco, "Clic o Esc para omitir", size=10, muted=True
        ).pack(side="bottom", pady=(0, 12))

        for secuencia in ("<Button-1>", "<Escape>", "<Return>", "<space>"):
            self.bind(secuencia, lambda _e: self._cerrar())

        self.lift()
        self.focus_force()
        self._animar()

    def _animar(self):
        if self._cerrado:
            return
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return

        self._paso += 1
        t = min(1.0, self._paso / self._total_pasos)
        progreso = 1.0 - (1.0 - t) ** 3  # Ease-out suave
        self.barra.set(progreso)

        if self._soporta_alpha and self._alpha < 1.0:
            self._alpha = min(1.0, self._alpha + 0.14)
            try:
                self.attributes("-alpha", self._alpha)
            except Exception:
                pass

        if self._paso == 8:
            self.lbl_estado.configure(text="Cargando catálogo, combos y promos...")
        elif self._paso == 18:
            self.lbl_estado.configure(text="Verificando copias de seguridad...")
        elif self._paso == 28:
            self.lbl_estado.configure(text="¡Listo!")

        if self._paso < self._total_pasos:
            self.after(28, self._animar)
        else:
            self.after(140, self._fade_out)

    def _fade_out(self):
        if self._cerrado:
            return
        if self._soporta_alpha and self._alpha > 0.15:
            self._alpha = max(0.0, self._alpha - 0.22)
            try:
                self.attributes("-alpha", self._alpha)
                self.after(20, self._fade_out)
                return
            except Exception:
                pass
        self._cerrar()

    def _cerrar(self):
        if self._cerrado:
            return
        self._cerrado = True
        try:
            self.destroy()
        finally:
            self.al_terminar()


class AsistenteInicialDialog(Modal):
    """Configuración inicial que se muestra únicamente la primera vez."""

    def __init__(self, app, al_finalizar=None):
        super().__init__(app, "Configuración inicial — GestorLocal")
        self.app = app
        self.al_finalizar = al_finalizar
        self.protocol("WM_DELETE_WINDOW", self._omitir)

        label(self, "Configuración inicial", size=20, bold=True).pack(
            anchor="w", padx=22, pady=(16, 2)
        )
        label(
            self,
            "Solo se abre la primera vez. Después podés modificar todo desde Ajustes.",
            size=12,
            muted=True,
        ).pack(anchor="w", padx=22, pady=(0, 12))

        caja = card(self, fg_color=T.CARD, corner_radius=12)
        caja.pack(fill="x", padx=22, pady=(0, 12))
        f = ctk.CTkFrame(caja, fg_color="transparent")
        f.pack(fill="x", padx=16, pady=12)

        label(f, "Nombre del local", size=12, bold=True).pack(anchor="w")
        self.nombre = entry(f, "Ej.: Almacén Don Pepe", height=34)
        self.nombre.pack(fill="x", pady=(3, 10))
        self.nombre.insert(0, app.db.ajuste("nombre_local") or "Mi Local")

        fila = ctk.CTkFrame(f, fg_color="transparent")
        fila.pack(fill="x", pady=(0, 10))
        fila.grid_columnconfigure((0, 1, 2), weight=1)

        c1 = ctk.CTkFrame(fila, fg_color="transparent")
        c1.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        label(c1, "Moneda", size=12, bold=True).pack(anchor="w")
        self.moneda = entry(c1, "$", height=32)
        self.moneda.pack(fill="x", pady=(3, 0))
        self.moneda.insert(0, app.db.ajuste("moneda") or "$")

        c2 = ctk.CTkFrame(fila, fg_color="transparent")
        c2.grid(row=0, column=1, sticky="ew", padx=6)
        label(c2, "Decimales", size=12, bold=True).pack(anchor="w")
        self.decimales = option_menu(c2, ["0", "2"], lambda _v: None)
        self.decimales.set(app.db.ajuste("decimales") or "0")
        self.decimales.pack(fill="x", pady=(3, 0))

        c3 = ctk.CTkFrame(fila, fg_color="transparent")
        c3.grid(row=0, column=2, sticky="ew", padx=(6, 0))
        label(c3, "Umbral stock bajo", size=12, bold=True).pack(anchor="w")
        self.umbral = entry(c3, "5", height=32)
        self.umbral.pack(fill="x", pady=(3, 0))
        self.umbral.insert(0, app.db.ajuste("umbral") or "5")

        # Datos opcionales para tickets PDF
        label(
            f, "Datos para tickets (opcional)", size=12, bold=True, muted=True
        ).pack(anchor="w", pady=(2, 4))
        grid_tk = ctk.CTkFrame(f, fg_color="transparent")
        grid_tk.pack(fill="x", pady=(0, 10))
        grid_tk.grid_columnconfigure((0, 1), weight=1)

        self.direccion = entry(grid_tk, "Dirección", height=32)
        self.direccion.grid(row=0, column=0, sticky="ew", padx=(0, 6), pady=(0, 6))
        if app.db.ajuste("local_direccion"):
            self.direccion.insert(0, app.db.ajuste("local_direccion"))

        self.telefono = entry(grid_tk, "Teléfono / WhatsApp", height=32)
        self.telefono.grid(row=0, column=1, sticky="ew", padx=(6, 0), pady=(0, 6))
        if app.db.ajuste("local_telefono"):
            self.telefono.insert(0, app.db.ajuste("local_telefono"))

        self.cuit = entry(grid_tk, "CUIT (opcional)", height=32)
        self.cuit.grid(row=1, column=0, sticky="ew", padx=(0, 6))
        if app.db.ajuste("local_cuit"):
            self.cuit.insert(0, app.db.ajuste("local_cuit"))

        self.pie = entry(grid_tk, "Pie del ticket", height=32)
        self.pie.grid(row=1, column=1, sticky="ew", padx=(6, 0))
        self.pie.insert(0, app.db.ajuste("ticket_pie") or "¡Gracias por su compra!")

        fila_tema = ctk.CTkFrame(f, fg_color="transparent")
        fila_tema.pack(fill="x", pady=(2, 0))
        label(fila_tema, "Apariencia:", size=12, bold=True).pack(
            side="left", padx=(0, 10)
        )
        self.tema = segmented(fila_tema, ["Oscuro", "Claro"], lambda _v: None)
        self.tema.set("Oscuro" if app.db.ajuste("tema") != "light" else "Claro")
        self.tema.pack(side="left")

        self.chk_vaciar = None
        cant_ej = app.db.cantidad_ejemplos()
        if cant_ej > 0:
            self.chk_vaciar = ctk.CTkCheckBox(
                f,
                text=f"Empezar con catálogo vacío (borrar los {cant_ej} productos de ejemplo)",
                font=T.font(12),
                text_color=T.TEXT,
                fg_color=T.ACCENT,
            )
            self.chk_vaciar.pack(anchor="w", pady=(10, 0))

        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=22, pady=(0, 16))
        button(pie, "Omitir por ahora", self._omitir, "ghost", width=136).pack(
            side="left"
        )
        button(
            pie, "Guardar y comenzar", self._guardar, height=36, width=176
        ).pack(side="right")

    def al_mostrar(self):
        self.focus_force()
        self.nombre.focus_set()
        self.nombre.select_range(0, "end")

    def _omitir(self):
        self.app.db.guardar_ajustes(asistente_completado="1")
        self.destroy()
        if self.al_finalizar:
            self.al_finalizar()

    def _guardar(self):
        nombre = self.nombre.get().strip() or "Mi Local"
        moneda = self.moneda.get().strip() or "$"
        decimales = self.decimales.get()
        try:
            umbral = max(0, int(self.umbral.get().strip() or "5"))
        except ValueError:
            umbral = 5
        tema = "dark" if self.tema.get() == "Oscuro" else "light"

        self.app.db.guardar_ajustes(
            nombre_local=nombre,
            moneda=moneda,
            decimales=decimales,
            umbral=str(umbral),
            local_direccion=self.direccion.get().strip(),
            local_telefono=self.telefono.get().strip(),
            local_cuit=self.cuit.get().strip(),
            ticket_pie=self.pie.get().strip() or "¡Gracias por su compra!",
            tema=tema,
            asistente_completado="1",
        )
        if self.chk_vaciar is not None and self.chk_vaciar.get():
            self.app.db.vaciar_ejemplos()

        self.app.actualizar_nombre()
        self.app.cambiar_tema(tema)
        pagina = self.app.paginas.get(self.app.actual)
        if pagina is not None and hasattr(pagina, "refresh"):
            pagina.refresh()
        self.destroy()
        if self.al_finalizar:
            self.al_finalizar()