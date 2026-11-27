"""Casos de ranking calculables a mano, independientes de la fórmula SQL."""

from datetime import date

import duckdb
import pandas as pd
import pytest

from priorizar import construir_ranking


@pytest.fixture
def con():
    with duckdb.connect(':memory:') as c:
        c.execute("""
            CREATE TABLE ordenes_compra AS
            SELECT id_orden, fecha_orden, moneda, 'ABIERTA' AS estado_orden,
                'P1' AS id_proveedor, 'U1' AS id_usuario_solicitante, '1000' AS sociedad
            FROM (VALUES
                ('OC1','2026-11-01','COP'), ('OC2','2026-10-01','COP'),
                ('OC3','2026-11-01','USD'), ('OC4','2026-13-05','EUR'),
                ('OC5','2026-11-01','COP')
            ) x(id_orden,fecha_orden,moneda)
        """)
        c.execute("CREATE TABLE proveedores AS SELECT 'P1' AS id_proveedor")
        c.execute("""
            CREATE TABLE senales_contables_orden AS
            SELECT id_orden, 0 AS facturas_vinculadas,
                0 AS facturas_compartidas_en_base, 0 AS facturas_con_asignacion_incompleta,
                0 AS facturas_sin_movimientos_disponibles, 0 AS facturas_con_excepcion_contable,
                0 AS facturas_con_cadena_incompleta, 0 AS facturas_con_neto_apto
            FROM ordenes_compra
        """)
        c.execute("""
            CREATE TABLE senales_posicion AS
            SELECT id_orden AS orden_clave, 10 AS posicion_clave,
                'ABIERTA' AS estado_orden_observado, 'GASTO' AS tipo_cuenta,
                10::DECIMAL(38,6) AS cantidad_pedida_validada,
                4::DECIMAL(38,6) AS cantidad_neta,
                CASE WHEN id_orden='OC1' THEN 11::DECIMAL(38,6) END AS cantidad_facturada_total,
                CASE WHEN id_orden='OC2' THEN 200 ELSE 100 END::DECIMAL(38,2) AS valor_posicion_validado,
                CASE WHEN id_orden='OC1' THEN 110::DECIMAL(38,2) END AS importe_facturado,
                CASE WHEN id_orden='OC1' THEN 1::DECIMAL(38,6) END AS brecha_facturado_pedido,
                CASE WHEN id_orden='OC1' THEN 10::DECIMAL(38,2) END AS brecha_importe_facturado,
                CASE WHEN id_orden='OC4' THEN NULL ELSE 29 END AS antiguedad_orden_dias,
                DATE '2026-10-01' AS ultima_recepcion, 60 AS dias_desde_entrega_prevista,
                id_orden='OC4' AS fecha_orden_no_utilizable,
                FALSE AS fecha_entrega_no_utilizable, FALSE AS valores_no_utilizables,
                FALSE AS recepcion_negativa, FALSE AS recepcion_contexto_incierto,
                id_orden='OC2' AS recibido_no_cubierto_factura_base,
                FALSE AS facturado_superior_recibido, FALSE AS recepcion_pendiente_vencida,
                id_orden='OC1' AS facturado_superior_pedido,
                id_orden='OC1' AS importe_facturado_superior_posicion,
                TRUE AS recepcion_evaluable, id_orden='OC1' AS facturacion_evaluable,
                id_orden='OC1' AS tiene_factura_base
            FROM ordenes_compra WHERE id_orden <> 'OC5'
        """)
        yield c


def test_familias_y_formula_manual(con):
    final, fuente = construir_ranking(con, date(2026,11,30), '2026-11-27T00:00:00Z')
    f = final.set_index('id_orden')
    # OC1: S=3, A=29/90, M=0 -> 91.61. OC2: S=2, A=60/90, M=1 -> 68.33.
    assert f.loc['OC1','puntaje_prioridad'] == 91.61
    assert f.loc['OC2','puntaje_prioridad'] == 68.33
    assert f.loc['OC4','puntaje_prioridad'] == 60
    assert f.loc['OC5','nivel_prioridad'] == 'DATOS_INSUFICIENTES'
    assert fuente.set_index('id_orden').loc['OC1','familias_independientes'] == 1
    assert len(final) == 5 and final.id_orden.is_unique


def test_microdiferencia_no_se_elimina_ni_se_escala(con):
    con.execute("UPDATE senales_posicion SET brecha_facturado_pedido=0.01, brecha_importe_facturado=0.01 WHERE orden_clave='OC1'")
    final, _ = construir_ranking(con, date(2026,11,30), 'instante')
    fila = final.set_index('id_orden').loc['OC1']
    assert fila.razon_principal == 'MICRODIFERENCIA'
    assert fila.nivel_prioridad == 'BAJA'


def test_repetibilidad_y_fecha_no_es_predictor(con):
    a, _ = construir_ranking(con, date(2026,11,30), 'A')
    b, _ = construir_ranking(con, date(2026,11,30), 'B')
    pd.testing.assert_frame_equal(a.drop(columns='fecha_generacion'), b.drop(columns='fecha_generacion'))


def test_moneda_separa_percentiles(con):
    con.execute("UPDATE ordenes_compra SET moneda='USD' WHERE id_orden='OC2'")
    _, f = construir_ranking(con, date(2026,11,30), 'instante')
    assert f.set_index('id_orden').loc['OC1','materialidad_relativa'] == 0
    assert f.set_index('id_orden').loc['OC2','materialidad_relativa'] == 0


def test_cadena_se_agrega_una_vez_por_orden(con):
    con.execute("UPDATE senales_contables_orden SET facturas_con_excepcion_contable=1, facturas_con_cadena_incompleta=1 WHERE id_orden='OC3'")
    final, f = construir_ranking(con, date(2026,11,30), 'instante')
    assert final.set_index('id_orden').loc['OC3','razon_principal'] == 'CADENA_CONTABLE_INCOMPLETA'
    assert f.set_index('id_orden').loc['OC3','familias_independientes'] == 1


def test_orden_futura_no_entra_al_universo(con):
    con.execute("UPDATE ordenes_compra SET fecha_orden='2026-12-01' WHERE id_orden='OC1'")
    final, _ = construir_ranking(con, date(2026,11,30), 'instante')
    assert 'OC1' not in set(final.id_orden)
    assert len(final) == 4
