"""Piezas reutilizables: botones, tarjetas, pills, tablas, avisos y diálogos."""
import ctypes
import sys
import tkinter as tk
from tkinter import TclError, ttk

import customtkinter as ctk

from ui import theme as T


def button(master, text, command=None, kind="primary", **kw):
    estilos = {
        "primary": dict(fg_color=T.ACCENT, hover_color=T.ACCENT_HOVER, text_color="#FFFFFF"),
        "ghost": dict(fg_color="transparent", hover_color=T.HOVER, text_color=T.TEXT,
                      border_width=1, border_color=T.BORDER),
        "danger": dict(fg_color=T.DANGER, hover_color=T.DANGER_HOVER, text_color="#FFFFFF"),
        "success": dict(fg_color="#16A34A", hover_color="#15803D", text_color="#FFFFFF"),
    }
    opciones = dict(height=36, corner_radius=8, font=T.font(13, True))
    opciones.update(estilos[kind])
    opciones.update(kw)
    return ctk.CTkButton(master, text=text, command=command, **opciones)


def label(master, text="", size=13, bold=False, muted=False, **kw):
    kw.setdefault("text_color", T.MUTED if muted else T.TEXT)
    kw.setdefault("anchor", "w")
    return ctk.CTkLabel(master, text=text, font=T.font(size, bold), **kw)


def entry(master, placeholder="", **kw):
    opciones = dict(height=38, corner_radius=8, border_width=1, border_color=T.BORDER,
                    fg_color=T.INPUT, text_color=T.TEXT, font=T.font(14),
                    placeholder_text=placeholder)
    opciones.update(kw)
    return ctk.CTkEntry(master, **opciones)


def card(master, **kw):
    kw.setdefault("fg_color", T.CARD)
    kw.setdefault("corner_radius", 12)
    return ctk.CTkFrame(master, **kw)


def option_menu(master, values, command=None, **kw):
    opciones = dict(height=34, corner_radius=8, font=T.font(13), fg_color=T.CARD,
                    button_color=T.BORDER, button_hover_color=T.ACCENT, text_color=T.TEXT,
                    dynamic_resizing=False)
    opciones.update(kw)
    return ctk.CTkOptionMenu(master, values=values, command=command, **opciones)


def segmented(master, values, command=None, **kw):
    return ctk.CTkSegmentedButton(
        master, values=values, command=command, height=34, corner_radius=8, font=T.font(13),
        fg_color=T.CARD, unselected_color=T.CARD, unselected_hover_color=T.HOVER,
        selected_color=T.SELECTED, selected_hover_color=T.SELECTED_HOVER, text_color=T.TEXT, **kw)


class Badge(ctk.CTkLabel):
    def __init__(self, master, **kw):
        super().__init__(master, text="", width=92, height=26, corner_radius=13,
                         font=T.font(12, True), **kw)
        self._estado = None

    def set(self, estado: str):
        if estado != self._estado:
            self._estado = estado
            texto, fondo, color = T.ESTADOS[estado]
            self.configure(text=texto, fg_color=fondo, text_color=color)


# ---------- tabla de vista previa ----------
def _alto_fila_dpi(widget=None) -> int:
    referencia = widget if widget is not None else tk._default_root
    if referencia is None:
        return 30
    try:
        dpi = float(referencia.winfo_fpixels("1i"))
        escala = dpi / 96.0
        return max(28, min(48, round(30 * escala)))
    except Exception:
        return 30


def estilizar_tablas(widget=None):
    """Los Treeview no siguen el tema de CustomTkinter: se colorean a mano."""
    estilo = ttk.Style()
    estilo.theme_use("clam")
    estilo.layout("App.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])  # sin borde
    estilo.configure(
        "App.Treeview",
        background=T.color(T.CARD),
        fieldbackground=T.color(T.CARD),
        foreground=T.color(T.TEXT),
        rowheight=_alto_fila_dpi(widget),
        borderwidth=0,
        font=T.font(11),
    )
    estilo.configure(
        "App.Treeview.Heading",
        background=T.color(T.SIDEBAR),
        foreground=T.color(T.TEXT),
        relief="flat",
        borderwidth=0,
        padding=(8, 6),
        font=T.font(11, True),
    )
    estilo.map(
        "App.Treeview",
        background=[("selected", T.color(T.ACCENT))],
        foreground=[("selected", "#FFFFFF")],
    )
    estilo.map(
        "App.Treeview.Heading",
        background=[("active", T.color(T.HOVER))],
        foreground=[("active", T.color(T.TEXT))],
    )


class Tabla(ctk.CTkFrame):
    def __init__(self, master, columnas: list[tuple[str, int]], alto: int = 8):
        super().__init__(master, fg_color=T.CARD, corner_radius=10)
        ids = [f"c{n}" for n in range(len(columnas))]
        self.tree = ttk.Treeview(self, columns=ids, show="headings", height=alto,
                                 style="App.Treeview")
        for cid, (titulo, ancho) in zip(ids, columnas):
            self.tree.heading(cid, text=titulo, anchor="w")
            self.tree.column(cid, width=ancho, minwidth=min(60, max(36, ancho)), anchor="w")
        barra = ctk.CTkScrollbar(self, command=self.tree.yview)
        self.tree.configure(yscrollcommand=barra.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        barra.pack(side="right", fill="y", padx=4, pady=8)

    def cargar(self, filas):
        self.tree.delete(*self.tree.get_children())
        for fila in filas:
            self.tree.insert("", "end", values=fila)


# ---------- avisos ----------
_TOAST_DURACIONES = {
    "ok": 2400,
    "info": 3200,
    "warn": 3500,
    "error": 5000,
}


def toast(root, mensaje: str, tipo: str = "ok", duracion: int | None = None):
    if getattr(root, "_saliendo", False):
        return
    try:
        if not root.winfo_exists():
            return
    except TclError:
        return

    texto = str(mensaje or "").strip()
    if not texto:
        return

    timer_ant = getattr(root, "_toast_after", None)
    if timer_ant is not None:
        try:
            root.after_cancel(timer_ant)
        except TclError:
            pass
        root._toast_after = None

    anterior = getattr(root, "_toast", None)
    if anterior is not None:
        try:
            if anterior.winfo_exists():
                anterior.destroy()
        except TclError:
            pass
        root._toast = None

    icono, fondo, color_txt, borde = T.TOAST_ESTILOS.get(tipo, T.TOAST_ESTILOS["ok"])
    espera = duracion if duracion is not None else _TOAST_DURACIONES.get(tipo, 2400)

    aviso = ctk.CTkFrame(
        root, fg_color=fondo, corner_radius=10,
        border_width=1, border_color=borde, cursor="hand2",
    )
    lbl_icono = ctk.CTkLabel(
        aviso, text=icono, font=T.font(14, True), text_color=color_txt,
        width=20, anchor="center", cursor="hand2",
    )
    lbl_icono.pack(side="left", padx=(14, 6), pady=10)

    lbl_msg = ctk.CTkLabel(
        aviso, text=texto, font=T.font(13, True), text_color=color_txt,
        wraplength=400, justify="left", anchor="w", cursor="hand2",
    )
    lbl_msg.pack(side="left", padx=(0, 8), pady=10)

    lbl_cerrar = ctk.CTkLabel(
        aviso, text="×", font=T.font(16, True), text_color=color_txt,
        width=22, anchor="center", cursor="hand2",
    )
    lbl_cerrar.pack(side="left", padx=(2, 10), pady=8)

    aviso.place(relx=1.0, rely=1.0, x=-20, y=-20, anchor="se")
    try:
        aviso.lift()
    except TclError:
        pass
    root._toast = aviso

    def _cerrar(_event=None):
        timer = getattr(root, "_toast_after", None)
        if timer is not None:
            try:
                root.after_cancel(timer)
            except TclError:
                pass
            root._toast_after = None
        if getattr(root, "_toast", None) is aviso:
            root._toast = None
        try:
            if aviso.winfo_exists():
                aviso.destroy()
        except TclError:
            pass

    for w in (aviso, lbl_icono, lbl_msg, lbl_cerrar):
        w.bind("<Button-1>", _cerrar)

    root._toast_after = root.after(max(600, int(espera)), _cerrar)


class Modal(ctk.CTkToplevel):
    _MAX_INTENTOS_GRAB = 12

    def __init__(self, root, titulo: str):
        self._titulo_color_mode = None
        self._modal_cerrado = False
        self._cerrado = False
        self._grab_anterior = None
        self._intentos_mostrar = 0
        self._timer_mostrar = None
        self._timer_asegurar = None
        self._soporta_alpha = False

        super().__init__(root, fg_color=T.BG)
        self.root = root
        self._windows_set_titlebar_color_called = False
        self._withdraw_called_after_windows_set_titlebar_color = False

        # Oculta sin pelear con los timers withdraw/deiconify internos de CTk 5.2.2
        try:
            self.attributes("-alpha", 0.0)
            self._soporta_alpha = True
        except TclError:
            self.withdraw()

        self.title(titulo)
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Escape>", self._al_escapar)
        self._timer_mostrar = self.after(30, self._mostrar)

    def _windows_set_titlebar_color(self, color_mode: str):
        """Guarda el modo de color sin disparar el withdraw/deiconify interno de CTk 5.2.2."""
        self._titulo_color_mode = color_mode
        self._windows_set_titlebar_color_called = False

    def _windows_set_titlebar_icon(self):
        """Evita que CTk 5.2.2 cambie el ícono a los 200 ms y reordene la ventana en Windows."""
        pass

    def _aplicar_barra_titulo_win(self):
        if sys.platform != "win32" or self._modal_cerrado:
            return
        try:
            modo = self._titulo_color_mode or self._get_appearance_mode()
            oscuro = 1 if str(modo).lower() == "dark" else 0
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            if not hwnd:
                hwnd = self.winfo_id()
            val = ctypes.c_int(oscuro)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, 20, ctypes.byref(val), ctypes.sizeof(val)
            )
        except Exception:
            pass

    def _al_escapar(self, _evento=None):
        self.destroy()
        return "break"

    def _asegurar_frente(self):
        self._timer_asegurar = None
        if self._modal_cerrado:
            return
        try:
            if not self.winfo_exists():
                return
            if self.root.winfo_exists() and self.root.state() == "normal":
                if self.state() == "withdrawn":
                    self.deiconify()
                if self._soporta_alpha:
                    self.attributes("-alpha", 1.0)
                self.lift()
        except TclError:
            pass

    def _mostrar(self):
        self._timer_mostrar = None
        if self._modal_cerrado:
            return
        try:
            if not self.winfo_exists() or not self.root.winfo_exists():
                return
        except TclError:
            return

        # Solo se vuelve transient si el padre está visible (evita modales ocultos en startup)
        try:
            if self.root.state() != "withdrawn":
                self.transient(self.root)
        except TclError:
            pass

        self.update_idletasks()
        ancho = max(self.winfo_width(), self.winfo_reqwidth(), 1)
        alto = max(self.winfo_height(), self.winfo_reqheight(), 1)
        rx = self.root.winfo_rootx()
        ry = self.root.winfo_rooty()
        rw = max(1, self.root.winfo_width())
        rh = max(1, self.root.winfo_height())
        x = rx + (rw - ancho) // 2
        y = ry + (rh - alto) // 3
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        if rx < sw and (rx + rw) > 0:
            x = max(0, min(x, max(0, sw - ancho)))
        if ry < sh and (ry + rh) > 0:
            y = max(10, min(y, max(10, sh - alto - 40)))
        self.geometry(f"+{x}+{y}")

        self.deiconify()
        self.lift()
        self.update_idletasks()
        self._aplicar_barra_titulo_win()

        if self._soporta_alpha:
            try:
                self.attributes("-alpha", 1.0)
            except TclError:
                pass

        try:
            if not self.winfo_ismapped() or self.state() != "normal":
                raise TclError("Modal aún no visible")
            actual = self.root.grab_current()
            if actual is not None and actual is not self:
                self._grab_anterior = actual
            self.grab_set()
        except TclError:
            self._intentos_mostrar += 1
            if self._intentos_mostrar < self._MAX_INTENTOS_GRAB:
                self._timer_mostrar = self.after(60, self._mostrar)
            return

        if self._timer_asegurar is not None:
            try:
                self.after_cancel(self._timer_asegurar)
            except TclError:
                pass
        self._timer_asegurar = self.after(260, self._asegurar_frente)
        self.al_mostrar()

    def al_mostrar(self):
        try:
            self.focus_force()
        except TclError:
            pass

    def destroy(self):
        if self._modal_cerrado:
            return
        self._modal_cerrado = True
        self._cerrado = True
        for attr in ("_timer_mostrar", "_timer_asegurar"):
            timer = getattr(self, attr, None)
            if timer is not None:
                try:
                    self.after_cancel(timer)
                except TclError:
                    pass
                setattr(self, attr, None)
        grab_ant = self._grab_anterior
        self._grab_anterior = None
        try:
            if self.winfo_exists() and self.grab_current() is self:
                self.grab_release()
        except TclError:
            pass
        super().destroy()
        if grab_ant is not None and grab_ant is not self:
            try:
                if (
                    grab_ant.winfo_exists()
                    and grab_ant.winfo_ismapped()
                    and grab_ant.state() != "withdrawn"
                ):
                    grab_ant.lift()
                    grab_ant.grab_set()
                    grab_ant.focus_force()
            except TclError:
                pass


class _Confirm(Modal):
    def __init__(self, root, titulo, mensaje, si, peligro, solo_aceptar):
        super().__init__(root, titulo)
        self.resultado = False
        label(self, mensaje, size=14, wraplength=440, justify="left").pack(padx=24, pady=(22, 16))
        botones = ctk.CTkFrame(self, fg_color="transparent")
        botones.pack(fill="x", padx=24, pady=(0, 18))
        button(botones, si, self._aceptar, "danger" if peligro else "primary").pack(side="right")
        if not solo_aceptar:
            button(botones, "Cancelar", self.destroy, "ghost").pack(side="right", padx=(0, 10))
        else:
            self.bind("<Return>", lambda _e: self._aceptar())
            self.bind("<KP_Enter>", lambda _e: self._aceptar())

    def _aceptar(self):
        self.resultado = True
        self.destroy()


def confirm(root, titulo, mensaje, si="Aceptar", peligro=False, solo_aceptar=False) -> bool:
    dialogo = _Confirm(root, titulo, mensaje, si, peligro, solo_aceptar)
    try:
        root.wait_window(dialogo)
    except TclError:
        return False
    return dialogo.resultado


def info(root, titulo, mensaje):
    confirm(root, titulo, mensaje, "Entendido", solo_aceptar=True)