"""GestorLocal: productos, precios y disponibilidad para un local comercial."""
import traceback
from tkinter import messagebox

from utils import registrar_error


def main() -> None:
    try:
        from ui.app import App

        App().mainloop()
    except Exception:
        ruta = registrar_error(traceback.format_exc())
        messagebox.showerror(
            "GestorLocal",
            f"No se pudo iniciar la aplicación.\nEl detalle quedó guardado en:\n{ruta}",
        )


if __name__ == "__main__":
    main()
