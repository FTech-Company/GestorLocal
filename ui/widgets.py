"""Piezas reutilizables: botones, tarjetas, pills, tablas, avisos y diálogos."""
from tkinter import TclError, ttk

import customtkinter as ctk

from ui import theme as T


def button(master, text, command=None, kind="primary", **kw):
    estilos = {
        "primary": dict(fg_color=T.ACCENT, hover_color=T.ACCENT_HOVER, text_color="#FFFFFF"),
        "ghost": dict(fg_color="transparent", hover_color=T.HOVER, text_color=T.TEXT,
                      border_width=1, border_color=T.BORDER),
        "danger": dict(fg_color=T.DANGER, hover_color=T.DANGER_HOVER, text_color="#FFFFFF"),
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
def estilizar_tablas():
    """Los Treeview no siguen el tema de CustomTkinter: se colorean a mano."""
    i = 1 if ctk.get_appearance_mode().lower() == "dark" else 0
    acento = T.ACCENT[i] if isinstance(T.ACCENT, (tuple, list)) else T.ACCENT
    estilo = ttk.Style()
    estilo.theme_use("clam")
    estilo.layout("App.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])  # sin borde
    estilo.configure("App.Treeview", background=T.CARD[i], fieldbackground=T.CARD[i],
                     foreground=T.TEXT[i], rowheight=30, borderwidth=0, font=T.font(11))
    estilo.configure("App.Treeview.Heading", background=T.SIDEBAR[i], foreground=T.TEXT[i],
                     relief="flat", font=T.font(11, True))
    estilo.map("App.Treeview",
               background=[("selected", acento)],
               foreground=[("selected", "#FFFFFF")])
    estilo.map("App.Treeview.Heading", background=[("active", T.HOVER[i])])


class Tabla(ctk.CTkFrame):
    def __init__(self, master, columnas: list[tuple[str, int]], alto: int = 8):
        super().__init__(master, fg_color=T.CARD, corner_radius=10)
        ids = [f"c{n}" for n in range(len(columnas))]
        self.tree = ttk.Treeview(self, columns=ids, show="headings", height=alto,
                                 style="App.Treeview")
        for cid, (titulo, ancho) in zip(ids, columnas):
            self.tree.heading(cid, text=titulo, anchor="w")
            self.tree.column(cid, width=ancho, minwidth=60, anchor="w")
        barra = ctk.CTkScrollbar(self, command=self.tree.yview)
        self.tree.configure(yscrollcommand=barra.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        barra.pack(side="right", fill="y", padx=4, pady=8)

    def cargar(self, filas):
        self.tree.delete(*self.tree.get_children())
        for fila in filas:
            self.tree.insert("", "end", values=fila)


# ---------- avisos ----------
def toast(root, mensaje: str, tipo: str = "ok"):
    try:
        if not root.winfo_exists():
            return
    except TclError:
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
    clave = "sin" if tipo == "error" else ("bajo" if tipo == "warn" else "ok")
    _, fondo, color = T.ESTADOS[clave]
    aviso = ctk.CTkFrame(root, fg_color=fondo, corner_radius=10)
    ctk.CTkLabel(aviso, text=mensaje, font=T.font(13, True), text_color=color,
                 wraplength=420, justify="left").pack(padx=18, pady=10)
    aviso.place(relx=1.0, rely=1.0, x=-20, y=-20, anchor="se")
    aviso.lift()
    root._toast = aviso

    def _cerrar():
        root._toast_after = None
        try:
            if aviso.winfo_exists():
                aviso.destroy()
        except TclError:
            pass

    root._toast_after = root.after(4000 if tipo == "error" else 2200, _cerrar)


class Modal(ctk.CTkToplevel):
    _MAX_INTENTOS_GRAB = 10

    def __init__(self, root, titulo: str):
        super().__init__(root, fg_color=T.BG)
        self.root = root
        self._cerrado = False
        self._grab_anterior = None
        self._intentos_mostrar = 0
        self.title(titulo)
        self.resizable(False, False)
        self.transient(root)
        self.bind("<Escape>", lambda _e: self.destroy())
        self._timer_mostrar = self.after(150, self._mostrar)

    def _mostrar(self):
        self._timer_mostrar = None
        if self._cerrado:
            return
        try:
            if not self.winfo_exists() or not self.root.winfo_exists():
                return
        except TclError:
            return
        self.update_idletasks()
        ancho = max(1, self.winfo_width())
        alto = max(1, self.winfo_height())
        rx = self.root.winfo_rootx()
        ry = self.root.winfo_rooty()
        rw = max(1, self.root.winfo_width())
        rh = max(1, self.root.winfo_height())
        x = rx + (rw - ancho) // 2
        y = ry + (rh - alto) // 3
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        if rx >= 0:
            x = max(0, min(x, max(0, sw - ancho)))
        if ry >= 0:
            y = max(0, min(y, max(0, sh - alto - 40)))
        self.geometry(f"+{x}+{y}")
        self.lift()
        try:
            actual = self.root.grab_current()
            if actual is not None and actual is not self:
                self._grab_anterior = actual
            self.grab_set()
        except TclError:
            self._intentos_mostrar += 1
            if self._intentos_mostrar < self._MAX_INTENTOS_GRAB:
                self._timer_mostrar = self.after(100, self._mostrar)
                return
        self.al_mostrar()

    def al_mostrar(self):
        try:
            self.focus_force()
        except TclError:
            pass

    def destroy(self):
        self._cerrado = True
        if self._timer_mostrar is not None:
            try:
                self.after_cancel(self._timer_mostrar)
            except TclError:
                pass
            self._timer_mostrar = None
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
                if grab_ant.winfo_exists():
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