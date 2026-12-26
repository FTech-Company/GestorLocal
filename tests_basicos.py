"""Tests automáticos de utilidades, SQLite y reglas de negocio de GestorLocal."""
import tempfile
import unittest
from pathlib import Path

from database import Database, MEDIO_CTA_CTE, calcular_linea_promo
from importexport import planificar
from utils import (
    formatear_numero_comprobante,
    limpiar_telefono_whatsapp,
    parse_numero,
    redondear,
    resumen_pedido_whatsapp,
    resumen_saldo_whatsapp,
    resumen_venta_whatsapp,
    url_whatsapp,
)


class TestUtils(unittest.TestCase):
    def test_parse_numero_argentino(self):
        self.assertEqual(parse_numero("1.500"), 1500.0)
        self.assertEqual(parse_numero("1.500,50"), 1500.5)
        self.assertEqual(parse_numero("-$ 1.500"), -1500.0)
        self.assertEqual(parse_numero("$ 2.345,75"), 2345.75)
        with self.assertRaises(ValueError):
            parse_numero("abc")

    def test_redondear_half_up(self):
        self.assertEqual(redondear(2.5, 0), 3.0)
        self.assertEqual(redondear(1.005, 2), 1.01)

    def test_numeracion_comprobante(self):
        self.assertEqual(formatear_numero_comprobante(3, "1"), "0001-00000003")
        self.assertEqual(formatear_numero_comprobante(42, "12"), "0012-00000042")

    def test_whatsapp_helpers(self):
        self.assertEqual(limpiar_telefono_whatsapp("0341 15 555-0123"), "5493415550123")
        self.assertEqual(limpiar_telefono_whatsapp("+54 9 11 4444-5555"), "5491144445555")
        self.assertIn("wa.me/5493415550123?text=", url_whatsapp("3415550123", "Hola"))


class TestDatabase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test.db"
        self.db = Database(self.db_path)
        self.db.vaciar_ejemplos()

    def tearDown(self):
        self.db.cerrar()
        self._tmp.cleanup()

    def _crear_prod(self, nombre="Prod A", precio=1000, costo=600, stock=10, codigo="", stock_min=3, proveedor_id=None):
        return self.db.agregar({
            "codigo": codigo,
            "nombre": nombre,
            "categoria": "General",
            "precio": precio,
            "costo": costo,
            "stock": stock,
            "stock_min": stock_min,
            "disponible": 1,
            "nota": "",
            "proveedor_id": proveedor_id,
        })

    def test_productos_crud_y_codigo_unico(self):
        pid = self._crear_prod("Yerba", 4000, 2500, 12, codigo="ALM001")
        with self.assertRaises(ValueError):
            self._crear_prod("Otra", 1000, 500, 5, codigo="alm001")
        self.db.actualizar(pid, {"precio": 4500})
        self.assertEqual(self.db.producto(pid)["precio"], 4500.0)
        self.assertEqual(self.db.producto(pid)["stock"], 12)
        self.db.eliminar(pid)
        self.assertIsNone(self.db.producto(pid))

    def test_promos_y_calculo(self):
        res = calcular_linea_promo(
            1000, 3,
            [
                {"id": 1, "nombre": "3x2", "tipo": "nxm", "cantidad_min": 3, "cantidad_paga": 2, "activa": 1},
                {"id": 2, "nombre": "10%", "tipo": "descuento_cantidad", "cantidad_min": 2, "descuento_pct": 10, "activa": 1},
            ],
            decimales=0,
        )
        self.assertEqual(res["descuento_promo"], 1000.0)
        self.assertEqual(res["subtotal_final"], 2000.0)

    def test_combos_y_desactivacion_al_borrar_componente(self):
        p1 = self._crear_prod("Fernet", 10000, 6000, 5)
        p2 = self._crear_prod("Cola", 3000, 1500, 5)
        cid = self.db.agregar_combo(
            "Previa", 11500,
            [{"producto_id": p1, "cantidad": 1}, {"producto_id": p2, "cantidad": 1}],
        )
        v = self.db.registrar_venta([], combos=[{"combo_id": cid, "cantidad": 1}], medio_pago="Efectivo")
        self.assertEqual(v["total"], 11500.0)
        self.assertEqual(self.db.producto(p1)["stock"], 4)
        self.assertEqual(self.db.producto(p2)["stock"], 4)
        self.db.eliminar(p2)
        self.assertEqual(self.db.combo(cid)["activo"], 0)

    def test_venta_mixta_y_ultima_venta(self):
        pid = self._crear_prod("Café", 5000, 3000, 10)
        v = self.db.registrar_venta(
            [{"producto_id": pid, "cantidad": 2}],
            pagos=[
                {"medio_pago": "Efectivo", "monto_base": 4000, "cuotas": 1, "recargo_pct": 0},
                {"medio_pago": "Crédito", "monto_base": 6000, "cuotas": 3, "recargo_pct": 10},
            ],
            pagado=5000,
        )
        self.assertEqual(v["total"], 10600.0)
        self.assertEqual(v["vuelto"], 1000.0)
        self.assertEqual(self.db.ultima_venta_id(), v["id"])
        txt = resumen_venta_whatsapp(v, self.db.config_comprobante())
        self.assertIn("10.600", txt)

    def test_ventas_en_espera(self):
        pid = self._crear_prod("Pan", 1200, 600, 20)
        eid = self.db.guardar_venta_espera(
            items=[{"producto_id": pid, "cantidad": 3, "nombre": "Pan"}],
            etiqueta="Mesa 2",
            total=3600,
        )
        self.assertEqual(self.db.cantidad_ventas_espera(), 1)
        esp = self.db.obtener_venta_espera(eid)
        self.assertEqual(esp["etiqueta"], "Mesa 2")
        self.assertTrue(self.db.eliminar_venta_espera(eid))
        self.assertEqual(self.db.cantidad_ventas_espera(), 0)

    def test_arqueo_z_completo(self):
        self.db.abrir_caja(10000, "Inicio")
        pid = self._crear_prod("Jugo", 2000, 1000, 10)
        self.db.registrar_venta([{"producto_id": pid, "cantidad": 2}], medio_pago="Efectivo")
        self.db.registrar_venta([{"producto_id": pid, "cantidad": 1}], medio_pago="Transferencia")
        self.db.registrar_movimiento_caja("ingreso", 1000, "Cambio")
        self.db.registrar_movimiento_caja("retiro", 500, "Flete")
        abierta = self.db.caja_abierta()
        self.assertEqual(abierta["ventas_efectivo"], 4000.0)
        self.assertEqual(abierta["efectivo_esperado"], 14500.0)
        cerrada = self.db.cerrar_caja(
            denominaciones=[{"valor": 10000, "cantidad": 1}, {"valor": 2000, "cantidad": 2}],
            observaciones="Faltan $ 500",
        )
        self.assertEqual(cerrada["efectivo_contado"], 14000.0)
        self.assertEqual(cerrada["diferencia"], -500.0)
        self.assertIsNone(self.db.caja_abierta())

    def test_devolucion_parcial_rotura_cambio_y_arqueo(self):
        self.db.abrir_caja(5000)
        p1 = self._crear_prod("Remera", 10000, 5000, 5)
        p2 = self._crear_prod("Buzo", 15000, 8000, 3)
        v = self.db.registrar_venta(
            [{"producto_id": p1, "cantidad": 2}],
            medio_pago="Efectivo",
        )
        vi_id = v["items"][0]["id"]
        # Devolver 1 con rotura (no reingresa stock, retira $ 10.000 de caja)
        dev1 = self.db.registrar_devolucion(
            v["id"],
            [{"venta_item_id": vi_id, "cantidad": 1, "destino_stock": "rotura"}],
            medio_pago="Efectivo",
            motivo="Manchada",
        )
        self.assertEqual(dev1["diferencia"], -10000.0)
        self.assertEqual(self.db.producto(p1)["stock"], 3)
        # No permite anular venta luego de devolución parcial
        with self.assertRaises(ValueError):
            self.db.anular_venta(v["id"])
        # Cambiar la otra unidad (reingresa p1, entrega p2 más caro: +$ 5.000 en caja)
        dev2 = self.db.registrar_devolucion(
            v["id"],
            [{"venta_item_id": vi_id, "cantidad": 1, "destino_stock": "reingresa"}],
            items_cambio=[{"producto_id": p2, "cantidad": 1}],
            medio_pago="Efectivo",
        )
        self.assertEqual(dev2["diferencia"], 5000.0)
        self.assertEqual(self.db.producto(p1)["stock"], 4)
        self.assertEqual(self.db.producto(p2)["stock"], 2)
        # Esperado caja = 5000 + 20000 - 10000 + 5000 = 20000
        self.assertEqual(self.db.caja_abierta()["efectivo_esperado"], 20000.0)

    def test_clientes_cuenta_corriente(self):
        self.db.abrir_caja(0)
        cid = self.db.agregar_cliente({"nombre": "Juan", "telefono": "3415550123", "limite": 10000})
        pid = self._crear_prod("Leche", 4000, 2000, 20)
        # Mixto: $ 2.000 Ef. + $ 6.000 Cta. Cte.
        v = self.db.registrar_venta(
            [{"producto_id": pid, "cantidad": 2}],
            pagos=[
                {"medio_pago": "Efectivo", "monto_base": 2000, "cuotas": 1, "recargo_pct": 0},
                {"medio_pago": MEDIO_CTA_CTE, "monto_base": 6000, "cuotas": 1, "recargo_pct": 0},
            ],
            cliente_id=cid,
        )
        self.assertEqual(self.db.cliente(cid)["saldo"], 6000.0)
        self.assertEqual(self.db.caja_abierta()["efectivo_esperado"], 2000.0)
        # Exceder límite debe fallar
        with self.assertRaises(ValueError):
            self.db.registrar_venta(
                [{"producto_id": pid, "cantidad": 2}],
                medio_pago=MEDIO_CTA_CTE,
                cliente_id=cid,
            )
        # No permite borrar con saldo pendiente
        with self.assertRaises(ValueError):
            self.db.eliminar_cliente(cid)
        # Cobro parcial de $ 2.500 en Efectivo -> suma al Arqueo Z
        rec = self.db.registrar_pago_cliente(cid, 2500, medio_pago="Efectivo", nota="A cuenta")
        self.assertEqual(rec["saldo_actual"], 3500.0)
        self.assertEqual(self.db.caja_abierta()["efectivo_esperado"], 4500.0)
        self.assertIn("3.500", resumen_saldo_whatsapp(self.db.cliente(cid), self.db.cliente_movimientos(cid)))
        # Anular venta original revierte el cargo de $ 6.000 (tope en 0)
        self.db.anular_venta(v["id"])
        self.assertEqual(self.db.cliente(cid)["saldo"], 0.0)

    def test_proveedores_compras_y_pedido_sugerido(self):
        self.db.abrir_caja(10000)
        prov_id = self.db.agregar_proveedor({"nombre": "Distribuidora Sur", "telefono": "3415559999"})
        pid = self._crear_prod("Harina", 1200, 800, 2, stock_min=5, proveedor_id=prov_id)
        sug = self.db.pedido_sugerido(proveedor_id=prov_id)
        self.assertEqual(len(sug), 1)
        self.assertIn("Distribuidora Sur", resumen_pedido_whatsapp({"proveedor_nombre": "Distribuidora Sur", "items": sug}))
        self.db.registrar_compra(
            [{"producto_id": pid, "cantidad": 10, "costo_unitario": 1000, "actualizar_precio": True, "margen_pct": 50}],
            proveedor_id=prov_id,
            medio_pago="Efectivo",
            descontar_caja=True,
        )
        p_act = self.db.producto(pid)
        self.assertEqual(p_act["stock"], 12)
        self.assertEqual(p_act["costo"], 1000.0)
        self.assertEqual(p_act["precio"], 1500.0)
        # 10000 - (10 * 1000) = 0
        self.assertEqual(self.db.caja_abierta()["efectivo_esperado"], 0.0)

    def test_importexport_detecta_mismo_id_en_archivo(self):
        self._crear_prod("Gaseosa", 2000, 1000, 5, codigo="BEB01")
        nuevos, cambios, errores = planificar(self.db, [
            (2, {"codigo": "BEB01", "nombre": "Gaseosa", "precio": "2100"}),
            (3, {"nombre": "Gaseosa", "precio": "2200"}),
        ])
        self.assertEqual(len(cambios), 1)
        self.assertEqual(len(errores), 1)
        self.assertEqual(len(nuevos), 0)

    def test_copia_y_restauracion(self):
        pid = self._crear_prod("Aceite", 3000, 2000, 8)
        copia = self.db.crear_copia("test")
        self.db.eliminar(pid)
        self.assertIsNone(self.db.producto(pid))
        self.db.restaurar_copia(copia)
        self.assertIsNotNone(self.db.producto(pid))


if __name__ == "__main__":
    unittest.main(verbosity=2)