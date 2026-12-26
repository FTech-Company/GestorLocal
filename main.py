"""GestorLocal: productos, precios y disponibilidad para un local comercial."""
import sys
import traceback

from utils import registrar_error


def _configurar_id_windows() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "FTech.GestorLocal"
        )
    except Exception:
        pass


def _mostrar_error_fatal(mensaje: str) -> None:
    try:
        import tkinter as tk
        from tkinter import messagebox

        raiz_creada = None
        try:
            if tk._default_root is None:
                raiz_creada = tk.Tk()
                raiz_creada.withdraw()
                padre = raiz_creada
            else:
                padre = None
            messagebox.showerror("GestorLocal", mensaje, parent=padre)
        finally:
            if raiz_creada is not None:
                try:
                    raiz_creada.destroy()
                except Exception:
                    pass
        return
    except Exception:
        pass

    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, mensaje, "GestorLocal", 0x10)
            return
        except Exception:
            pass
    print(f"GestorLocal: {mensaje}", file=sys.stderr)


def main() -> None:
    _configurar_id_windows()
    try:
        from ui.app import App

        App().mainloop()
    except Exception:
        detalle = traceback.format_exc()
        try:
            ruta = registrar_error(detalle)
            ubicacion = f"\nEl detalle quedó guardado en:\n{ruta}"
        except Exception:
            ubicacion = ""
        _mostrar_error_fatal(f"No se pudo iniciar la aplicación.{ubicacion}")


if __name__ == "__main__":
    main()