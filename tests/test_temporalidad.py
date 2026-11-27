"""Mutaciones de información futura no deben cambiar la base disponible."""

from datetime import date

import duckdb

from cadenas_movimientos import analizar_cadenas
from perfil_movimientos import perfilar_movimientos
from seleccionar_facturas import seleccionar_facturas


def test_importe_del_original_futuro_no_cambia_neto_disponible():
    with duckdb.connect(':memory:') as c:
        c.execute("CREATE TABLE facturas AS SELECT 'F1' AS id_factura")
        c.execute("CREATE TABLE catalogo_cuentas AS SELECT '240800' AS cuenta_contable")
        c.execute("""
            CREATE TABLE movimientos_contables AS
            SELECT *, id_movimiento AS documento_contable, 'F1' AS id_factura, '240800' AS cuenta_contable
            FROM (VALUES
                ('P','2026-11-01','2026-12-01','100','REGISTRO',NULL),
                ('R','2026-11-02','2026-11-03','-100','REVERSO','P'),
                ('C','2026-11-04','2026-11-05','100','RECONTABILIZACION','R')
            ) x(id_movimiento,fecha_contabilizacion,fecha_extraccion,importe,tipo_movimiento,referencia_movimiento)
        """)
        def observar():
            perfilar_movimientos(c, date(2026,11,30))
            analizar_cadenas(c)
            return c.execute('SELECT id_cadena,movimientos,neto_observado,resolucion FROM resumen_cadenas').fetchall()
        antes = observar()
        c.execute("UPDATE movimientos_contables SET importe='999999' WHERE id_movimiento='P'")
        assert observar() == antes == [('P',2,0,'REFERENCIA_NO_DISPONIBLE')]


def test_factura_futura_no_altera_detalle_base_y_anulacion_es_sensibilidad():
    with duckdb.connect(':memory:') as c:
        c.execute("""
            CREATE TABLE facturas AS SELECT *, 'P1' AS id_proveedor,
                '2026-11-01' AS fecha_documento, '2026-11-02' AS fecha_registro, 'COP' AS moneda
            FROM (VALUES
                ('F1','2026-11-03','100','REGISTRADA'),
                ('F2','2026-12-01','50','REGISTRADA'),
                ('F3','2026-11-03','20','ANULADA')
            ) x(id_factura,fecha_carga_sistema,valor_factura,estado_factura)
        """)
        c.execute("""
            CREATE TABLE detalle_facturas AS SELECT id_factura,'OC1' AS id_orden,'10' AS posicion,
                valor_factura AS valor_linea,'1' AS cantidad_facturada FROM facturas
        """)
        seleccionar_facturas(c,date(2026,11,30))
        consulta='SELECT id_factura,valor_linea FROM detalle_base_observada ORDER BY id_factura'
        antes=c.execute(consulta).fetchall()
        c.execute("UPDATE facturas SET valor_factura='9999' WHERE id_factura='F2'")
        c.execute("UPDATE detalle_facturas SET valor_linea='9999' WHERE id_factura='F2'")
        seleccionar_facturas(c,date(2026,11,30))
        assert c.execute(consulta).fetchall() == antes == [('F1','100')]
        seleccionar_facturas(c,date(2026,11,30),incluir_anuladas=True)
        assert c.execute(consulta).fetchall() == [('F1','100'),('F3','20')]
