"""Construye señales descriptivas por posición, sin asignar puntajes."""

from pathlib import Path

import duckdb

from agregar_facturacion import agregar_facturacion
from calidad_ordenes import FECHA_CORTE
from comparar_recepciones import comparar_recepciones
from contexto_posiciones import contextualizar
from inspeccionar import COLUMNAS_ESPERADAS
from integrar_facturacion import integrar_facturacion
from perfil_posiciones import perfilar_posiciones
from preparar_facturacion import clasificar_lineas
from seleccionar_facturas import seleccionar_facturas


SENALES = (
    "fecha_orden_no_utilizable",
    "fecha_entrega_no_utilizable",
    "valores_no_utilizables",
    "recepcion_negativa",
    "recepcion_contexto_incierto",
    "recepcion_pendiente_vencida",
    "recibido_no_cubierto_factura_base",
    "facturado_superior_recibido",
    "facturado_superior_pedido",
    "importe_facturado_superior_posicion",
)


def crear_senales_posicion(conexion, fecha_corte):
    """Requiere posiciones_integradas y perfil_posiciones preparados."""
    tamanos = {}

    for tabla in ["posiciones_integradas", "perfil_posiciones"]:
        filas, claves = conexion.execute(
            f"""
            SELECT
                COUNT(*),
                COUNT(DISTINCT ROW(orden_clave, posicion_clave))
            FROM {tabla}
            """
        ).fetchall()[0]

        if filas != claves:
            raise ValueError(f"{tabla}: claves repetidas.")

        tamanos[tabla] = filas

    sin_perfil = conexion.execute(
        """
        SELECT COUNT(*)
        FROM posiciones_integradas AS i
        WHERE NOT EXISTS (
            SELECT 1
            FROM perfil_posiciones AS p
            WHERE p.orden_clave = i.orden_clave
              AND p.posicion_clave = i.posicion_clave
        )
        """
    ).fetchall()[0][0]

    if sin_perfil or len(set(tamanos.values())) != 1:
        raise ValueError("Los universos de posiciones no coinciden.")

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE senales_posicion AS
        WITH base AS (
            SELECT
                i.*,
                p.fecha_orden_validada AS fecha_orden_perfilada,
                p.fecha_entrega_prevista_validada,
                p.antiguedad_orden_dias,
                p.dias_desde_entrega_prevista,
                p.valor_unitario_validado,
                p.valor_posicion_validado,
                p.diferencia_valor_posicion
            FROM posiciones_integradas AS i
            LEFT JOIN perfil_posiciones AS p
                ON i.orden_clave = p.orden_clave
               AND i.posicion_clave = p.posicion_clave
        ),
        calidad AS (
            SELECT
                *,

                (
                    fecha_orden_perfilada IS NULL
                    OR fecha_orden_perfilada > ?
                ) AS fecha_orden_no_utilizable,

                (
                    fecha_entrega_prevista_validada IS NULL
                    OR (
                        fecha_orden_perfilada IS NOT NULL
                        AND fecha_entrega_prevista_validada
                            < fecha_orden_perfilada
                    )
                ) AS fecha_entrega_no_utilizable,

                (
                    cantidad_pedida_validada IS NULL
                    OR cantidad_pedida_validada <= 0
                    OR valor_unitario_validado IS NULL
                    OR valor_unitario_validado <= 0
                    OR valor_posicion_validado IS NULL
                    OR valor_posicion_validado <= 0
                    OR diferencia_valor_posicion IS NULL
                    OR diferencia_valor_posicion <> 0
                ) AS valores_no_utilizables,

                (
                    COALESCE(eventos_negativos, 0) > 0
                    OR COALESCE(cantidad_neta < 0, FALSE)
                ) AS recepcion_negativa,

                (
                    tiene_recepcion
                    AND (
                        NOT tiene_catalogo
                        OR COALESCE(TRIM(admite_recepcion), '') <> '1'
                    )
                ) AS recepcion_contexto_incierto

            FROM base
        ),
        evaluables AS (
            SELECT
                *,

                (
                    NOT fecha_orden_no_utilizable
                    AND cantidad_pedida_validada IS NOT NULL
                    AND cantidad_pedida_validada > 0
                    AND tiene_cabecera
                    AND tiene_catalogo
                    AND COALESCE(TRIM(admite_recepcion) = '1', FALSE)
                    AND NOT recepcion_negativa
                ) AS recepcion_evaluable,

                (
                    NOT fecha_orden_no_utilizable
                    AND cantidad_pedida_validada IS NOT NULL
                    AND cantidad_pedida_validada > 0
                    AND tiene_factura_base
                    AND cantidad_facturada_total IS NOT NULL
                    AND cantidad_facturada_total >= 0
                ) AS facturacion_evaluable

            FROM calidad
        ),
        brechas AS (
            SELECT
                *,

                CASE
                    WHEN recepcion_evaluable
                     AND (
                         NOT tiene_factura_base
                         OR facturacion_evaluable
                     )
                    THEN COALESCE(cantidad_neta, 0)
                        - COALESCE(cantidad_facturada_total, 0)
                END AS brecha_recibido_facturado,

                CASE
                    WHEN facturacion_evaluable
                    THEN cantidad_facturada_total
                        - cantidad_pedida_validada
                END AS brecha_facturado_pedido,

                CASE
                    WHEN NOT fecha_orden_no_utilizable
                     AND NOT valores_no_utilizables
                     AND tiene_factura_base
                     AND importe_facturado IS NOT NULL
                    THEN importe_facturado - valor_posicion_validado
                END AS brecha_importe_facturado,

                CASE
                    WHEN recepcion_evaluable
                     AND NOT fecha_entrega_no_utilizable
                     AND estado_orden_observado IN ('ABIERTA', 'CERRADA')
                    THEN dias_desde_entrega_prevista > 0
                     AND COALESCE(cantidad_neta, 0)
                        < cantidad_pedida_validada
                END AS recepcion_pendiente_vencida

            FROM evaluables
        )
        SELECT
            *,

            brecha_recibido_facturado > 0
                AS recibido_no_cubierto_factura_base,

            brecha_recibido_facturado < 0
                AS facturado_superior_recibido,

            brecha_facturado_pedido > 0
                AS facturado_superior_pedido,

            brecha_importe_facturado > 0
                AS importe_facturado_superior_posicion

        FROM brechas
        """,
        [fecha_corte],
    )

    filas, claves = conexion.execute(
        """
        SELECT
            COUNT(*),
            COUNT(DISTINCT ROW(orden_clave, posicion_clave))
        FROM senales_posicion
        """
    ).fetchall()[0]

    if filas != tamanos["posiciones_integradas"] or claves != filas:
        raise ValueError("Se altero la cardinalidad o unicidad.")

    columnas = conexion.table("posiciones_integradas").columns
    campos = ", ".join(f'"{nombre}"' for nombre in columnas)

    cambios = conexion.execute(
        f"""
        SELECT COUNT(*)
        FROM (
            SELECT {campos}
            FROM posiciones_integradas

            EXCEPT ALL

            SELECT {campos}
            FROM senales_posicion
        ) AS diferencias
        """
    ).fetchall()[0][0]

    if cambios:
        raise ValueError("Se alteraron datos de las posiciones integradas.")

    return filas


def comprobar_senales():
    """Prueba futuro, parciales, exceso, negativo, cancelación y contexto."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE posiciones_integradas AS
            SELECT
                'OC1' AS orden_clave,
                posicion_clave,
                CAST(10 AS DECIMAL(38, 6)) AS cantidad_pedida_validada,
                CAST(recibido AS DECIMAL(38, 6)) AS cantidad_neta,
                recibido IS NOT NULL AS tiene_recepcion,

                CASE
                    WHEN recibido IS NULL THEN NULL
                    WHEN CAST(recibido AS DECIMAL(38, 6)) < 0 THEN 1
                    ELSE 0
                END AS eventos_negativos,

                facturado IS NOT NULL AS tiene_factura_base,
                CAST(facturado AS DECIMAL(38, 6))
                    AS cantidad_facturada_total,
                CAST(importe AS DECIMAL(38, 2)) AS importe_facturado,
                TRUE AS tiene_cabecera,
                TRUE AS tiene_catalogo,
                admite_recepcion,
                estado_orden_observado

            FROM (
                VALUES
                    (10, '4', NULL, NULL, '1', 'ABIERTA'),
                    (20, NULL, NULL, NULL, '1', 'ABIERTA'),
                    (30, '10', '12', '120', '1', 'ABIERTA'),
                    (40, '-2', NULL, NULL, '1', 'ABIERTA'),
                    (50, NULL, NULL, NULL, '1', 'CANCELADA'),
                    (60, '8', NULL, NULL, '0', 'ABIERTA'),
                    (70, '4', NULL, NULL, '1', 'ABIERTA'),
                    (80, '10', NULL, NULL, '1', 'CERRADA')
            ) AS ejemplo(
                posicion_clave,
                recibido,
                facturado,
                importe,
                admite_recepcion,
                estado_orden_observado
            )
            """
        )

        conexion.execute(
            """
            CREATE TABLE perfil_posiciones AS
            SELECT
                orden_clave,
                posicion_clave,

                CASE
                    WHEN posicion_clave = 70 THEN NULL
                    ELSE DATE '2026-11-01'
                END AS fecha_orden_validada,

                CASE
                    WHEN posicion_clave = 20 THEN DATE '2026-12-05'
                    ELSE DATE '2026-11-10'
                END AS fecha_entrega_prevista_validada,

                CASE
                    WHEN posicion_clave = 70 THEN NULL
                    ELSE 29
                END AS antiguedad_orden_dias,

                CASE
                    WHEN posicion_clave = 20 THEN -5
                    ELSE 20
                END AS dias_desde_entrega_prevista,

                CAST(10 AS DECIMAL(38, 2)) AS valor_unitario_validado,
                CAST(100 AS DECIMAL(38, 2)) AS valor_posicion_validado,
                CAST(0 AS DECIMAL(38, 2)) AS diferencia_valor_posicion

            FROM posiciones_integradas
            """
        )

        assert crear_senales_posicion(conexion, FECHA_CORTE) == 8

        resultado = conexion.execute(
            """
            SELECT
                posicion_clave,
                recepcion_pendiente_vencida,
                recibido_no_cubierto_factura_base,
                facturado_superior_recibido,
                facturado_superior_pedido,
                recepcion_negativa
            FROM senales_posicion
            ORDER BY posicion_clave
            """
        ).fetchall()

        assert resultado == [
            (10, True, True, False, None, False),
            (20, False, False, False, None, False),
            (30, False, False, True, True, False),
            (40, None, None, None, None, True),
            (50, None, False, False, None, False),
            (60, None, None, None, None, False),
            (70, None, None, None, None, False),
            (80, False, True, False, None, False),
        ]

        exceso_importe = conexion.execute(
            """
            SELECT importe_facturado_superior_posicion
            FROM senales_posicion
            WHERE posicion_clave = 30
            """
        ).fetchall()[0][0]

        assert exceso_importe is True


def main():
    comprobar_senales()
    print("Autoprueba de senales por posicion: OK")
    print(f"Fecha de corte: {FECHA_CORTE}\n")

    proyecto = Path(__file__).resolve().parents[2]
    carpeta_datos = proyecto.parent / "datos"

    with duckdb.connect(":memory:") as conexion:
        for nombre in [
            "ordenes_compra.csv",
            "posiciones_orden.csv",
            "recepciones.csv",
            "catalogo_cuentas.csv",
            "facturas.csv",
            "detalle_facturas.csv",
        ]:
            ruta = carpeta_datos / nombre

            if not ruta.is_file():
                raise FileNotFoundError(f"No existe: {ruta}")

            columnas = {
                columna: "VARCHAR"
                for columna in COLUMNAS_ESPERADAS[nombre].split(",")
            }

            conexion.read_csv(
                str(ruta),
                header=True,
                delimiter=",",
                columns=columnas,
                na_values="",
                strict_mode=True,
                ignore_errors=False,
            ).create_view(ruta.stem)

        comparar_recepciones(conexion, FECHA_CORTE)
        contextualizar(conexion, FECHA_CORTE)

        seleccionar_facturas(conexion, FECHA_CORTE)
        clasificar_lineas(conexion)

        bloqueantes = conexion.execute(
            """
            SELECT COUNT(*)
            FROM lineas_facturacion
            WHERE grupo_integracion <> 'COMPATIBLE'
              AND orden_clave IS NOT NULL
              AND posicion_clave IS NOT NULL
            """
        ).fetchall()[0][0]

        if bloqueantes:
            raise ValueError(
                "Hay lineas referenciadas incompatibles. "
                "Resolverlas antes de interpretar ausencia de factura."
            )

        agregar_facturacion(conexion)
        integrar_facturacion(conexion)
        perfilar_posiciones(conexion, FECHA_CORTE)

        filas = crear_senales_posicion(conexion, FECHA_CORTE)

        print(f"Posiciones conservadas: {filas}")
        print("Cardinalidad y unicidad: OK")
        print("Conservacion de todas las columnas anteriores: OK")

        print("\nSENAL / VERDADERAS / NO EVALUABLES")

        for campo in SENALES:
            verdaderas, no_evaluables = conexion.execute(
                f"""
                SELECT
                    COUNT(*) FILTER (WHERE {campo}),
                    COUNT(*) FILTER (WHERE {campo} IS NULL)
                FROM senales_posicion
                """
            ).fetchall()[0]

            print(f"  {campo}: {verdaderas} | {no_evaluables}")

    print("\nLas senales pueden coincidir en una misma posicion.")
    print("No se calcularon puntajes ni provisiones.")
    print("Originales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()