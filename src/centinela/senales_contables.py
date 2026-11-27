"""Traslada indicadores contables a órdenes sin distribuir netos."""

from pathlib import Path

import duckdb

from cadenas_movimientos import analizar_cadenas
from calidad_ordenes import FECHA_CORTE
from claves_posiciones import resumir_posiciones
from contexto_netos import vincular_netos
from inspeccionar import COLUMNAS_ESPERADAS
from perfil_movimientos import perfilar_movimientos
from preparar_facturacion import clasificar_lineas
from seleccionar_facturas import seleccionar_facturas


def crear_senales(conexion):
    """Requiere líneas clasificadas y contexto de netos preparados."""
    total, informadas, distintas = conexion.execute(
        """
        SELECT
            COUNT(*),
            COUNT(NULLIF(TRIM(id_orden), '')),
            COUNT(DISTINCT NULLIF(TRIM(id_orden), ''))
        FROM ordenes_compra
        """
    ).fetchall()[0]

    if total != informadas or total != distintas:
        raise ValueError("Las claves de cabecera de orden no son validas.")

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE puente_factura_orden AS
        SELECT DISTINCT
            factura_clave,
            orden_clave
        FROM lineas_facturacion
        WHERE grupo_integracion = 'COMPATIBLE'
        """
    )

    sin_orden = conexion.execute(
        """
        SELECT COUNT(*)
        FROM puente_factura_orden AS p
        WHERE NOT EXISTS (
            SELECT 1
            FROM ordenes_compra AS o
            WHERE TRIM(o.id_orden) = p.orden_clave
        )
        """
    ).fetchall()[0][0]

    if sin_orden:
        raise ValueError("El puente contiene referencias sin orden destino.")

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE senales_por_factura AS
        WITH cobertura AS (
            SELECT
                factura_clave,
                COUNT(*) FILTER (
                    WHERE grupo_integracion <> 'COMPATIBLE'
                ) AS lineas_sin_asignacion
            FROM lineas_facturacion
            GROUP BY factura_clave
        ),
        ordenes AS (
            SELECT factura_clave, COUNT(*) AS ordenes_distintas
            FROM puente_factura_orden
            GROUP BY factura_clave
        ),
        contabilidad AS (
            SELECT
                factura_clave,

                BOOL_OR(
                    grupo_neto = 'APTO_BAJO_SUPUESTOS'
                ) AS tiene_neto_apto,

                BOOL_OR(
                    grupo_neto <> 'APTO_BAJO_SUPUESTOS'
                ) AS tiene_excepcion_contable,

                BOOL_OR(
                    cadenas_incompletas > 0
                ) AS tiene_cadena_incompleta

            FROM netos_factura_contexto
            GROUP BY factura_clave
        )
        SELECT
            c.factura_clave,
            c.lineas_sin_asignacion,
            COALESCE(o.ordenes_distintas, 0) AS ordenes_distintas,

            k.factura_clave IS NOT NULL
                AS tiene_movimientos_disponibles,

            COALESCE(k.tiene_neto_apto, FALSE)
                AS tiene_neto_apto,

            COALESCE(k.tiene_excepcion_contable, FALSE)
                AS tiene_excepcion_contable,

            COALESCE(k.tiene_cadena_incompleta, FALSE)
                AS tiene_cadena_incompleta

        FROM cobertura AS c
        LEFT JOIN ordenes AS o
            ON c.factura_clave = o.factura_clave
        LEFT JOIN contabilidad AS k
            ON c.factura_clave = k.factura_clave
        """
    )

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE senales_contables_orden AS
        WITH agrupadas AS (
            SELECT
                p.orden_clave,
                COUNT(*) AS facturas_vinculadas,

                COUNT(*) FILTER (
                    WHERE s.ordenes_distintas > 1
                ) AS facturas_compartidas_en_base,

                COUNT(*) FILTER (
                    WHERE s.lineas_sin_asignacion > 0
                ) AS facturas_con_asignacion_incompleta,

                COUNT(*) FILTER (
                    WHERE NOT s.tiene_movimientos_disponibles
                ) AS facturas_sin_movimientos_disponibles,

                COUNT(*) FILTER (
                    WHERE s.tiene_excepcion_contable
                ) AS facturas_con_excepcion_contable,

                COUNT(*) FILTER (
                    WHERE s.tiene_cadena_incompleta
                ) AS facturas_con_cadena_incompleta,

                COUNT(*) FILTER (
                    WHERE s.tiene_neto_apto
                ) AS facturas_con_neto_apto

            FROM puente_factura_orden AS p
            JOIN senales_por_factura AS s
                ON p.factura_clave = s.factura_clave
            GROUP BY p.orden_clave
        )
        SELECT
            TRIM(o.id_orden) AS id_orden,

            COALESCE(a.facturas_vinculadas, 0)
                AS facturas_vinculadas,

            COALESCE(a.facturas_compartidas_en_base, 0)
                AS facturas_compartidas_en_base,

            COALESCE(a.facturas_con_asignacion_incompleta, 0)
                AS facturas_con_asignacion_incompleta,

            COALESCE(a.facturas_sin_movimientos_disponibles, 0)
                AS facturas_sin_movimientos_disponibles,

            COALESCE(a.facturas_con_excepcion_contable, 0)
                AS facturas_con_excepcion_contable,

            COALESCE(a.facturas_con_cadena_incompleta, 0)
                AS facturas_con_cadena_incompleta,

            COALESCE(a.facturas_con_neto_apto, 0)
                AS facturas_con_neto_apto

        FROM ordenes_compra AS o
        LEFT JOIN agrupadas AS a
            ON TRIM(o.id_orden) = a.orden_clave
        """
    )

    filas, claves, vinculos = conexion.execute(
        """
        SELECT
            COUNT(*),
            COUNT(DISTINCT id_orden),
            COALESCE(SUM(facturas_vinculadas), 0)
        FROM senales_contables_orden
        """
    ).fetchall()[0]

    pares = conexion.execute(
        "SELECT COUNT(*) FROM puente_factura_orden"
    ).fetchall()[0][0]

    if filas != total or claves != total:
        raise ValueError("Se altero el universo o la unicidad de ordenes.")

    if vinculos != pares:
        raise ValueError("Se perdieron o multiplicaron vinculos factura-orden.")

    return filas


def comprobar_senales():
    """Prueba factura compartida, posiciones repetidas y varias cuentas."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE ordenes_compra AS
            SELECT *
            FROM (
                VALUES (' OC1'), ('OC2'), ('OC3')
            ) AS ejemplo(id_orden)
            """
        )

        conexion.execute(
            """
            CREATE TABLE lineas_facturacion AS
            SELECT *
            FROM (
                VALUES
                    ('F1', 'OC1', 'COMPATIBLE'),
                    ('F1', 'OC1', 'COMPATIBLE'),
                    ('F1', 'OC1', 'COMPATIBLE'),
                    ('F2', 'OC1', 'COMPATIBLE'),
                    ('F2', 'OC2', 'COMPATIBLE'),
                    ('F2', NULL, 'SIN_REFERENCIA_COMPLETA'),
                    ('F3', 'OC2', 'COMPATIBLE'),
                    ('F4', NULL, 'SIN_REFERENCIA_COMPLETA')
            ) AS ejemplo(
                factura_clave,
                orden_clave,
                grupo_integracion
            )
            """
        )

        conexion.execute(
            """
            CREATE TABLE netos_factura_contexto AS
            SELECT *
            FROM (
                VALUES
                    ('F1', '240800', 'APTO_BAJO_SUPUESTOS', 0),
                    ('F1', '999999', 'CUENTA_POR_REVISAR', 0),
                    ('F2', '240800', 'CADENA_POR_REVISAR', 1),
                    ('F4', '240800', 'APTO_BAJO_SUPUESTOS', 0)
            ) AS ejemplo(
                factura_clave,
                cuenta_clave,
                grupo_neto,
                cadenas_incompletas
            )
            """
        )

        assert crear_senales(conexion) == 3

        resultado = conexion.execute(
            """
            SELECT *
            FROM senales_contables_orden
            ORDER BY id_orden
            """
        ).fetchall()

        assert resultado == [
            ("OC1", 2, 1, 1, 0, 2, 1, 1),
            ("OC2", 2, 1, 1, 1, 1, 1, 0),
            ("OC3", 0, 0, 0, 0, 0, 0, 0),
        ]

        sin_destino = conexion.execute(
            """
            SELECT factura_clave
            FROM senales_por_factura
            WHERE ordenes_distintas = 0
            ORDER BY factura_clave
            """
        ).fetchall()

        assert sin_destino == [("F4",)]


def main():
    comprobar_senales()
    print("Autoprueba de senales contables: OK")
    print(f"Fecha de corte: {FECHA_CORTE}\n")

    proyecto = Path(__file__).resolve().parents[2]
    carpeta_datos = proyecto.parent / "datos"

    with duckdb.connect(":memory:") as conexion:
        for nombre in [
            "ordenes_compra.csv",
            "posiciones_orden.csv",
            "facturas.csv",
            "detalle_facturas.csv",
            "movimientos_contables.csv",
            "catalogo_cuentas.csv",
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

        posiciones = resumir_posiciones(conexion)

        if any(posiciones[i] for i in [1, 2, 3, 7]):
            raise ValueError(
                f"Hay claves de posicion sin resolver: {posiciones}"
            )

        seleccionar_facturas(conexion, FECHA_CORTE)
        clasificar_lineas(conexion)

        perfilar_movimientos(conexion, FECHA_CORTE)
        analizar_cadenas(conexion)
        vincular_netos(conexion)

        filas = crear_senales(conexion)

        print(f"Ordenes conservadas: {filas}")
        print("Una fila por orden: OK")
        print("Conservacion de vinculos factura-orden: OK")

        cobertura = conexion.execute(
            """
            SELECT
                COUNT(*),
                COUNT(*) FILTER (WHERE ordenes_distintas > 1),
                COUNT(*) FILTER (
                    WHERE ordenes_distintas > 0
                      AND lineas_sin_asignacion > 0
                ),
                COUNT(*) FILTER (WHERE ordenes_distintas = 0)
            FROM senales_por_factura
            """
        ).fetchall()[0]

        etiquetas = [
            "Facturas de la base examinadas",
            "Facturas compartidas entre ordenes compatibles",
            "Facturas parcialmente asignadas",
            "Facturas sin orden compatible",
        ]

        print("\nCOBERTURA DE FACTURAS")

        for etiqueta, valor in zip(etiquetas, cobertura):
            print(f"{etiqueta}: {valor}")

        resumen = conexion.execute(
            """
            SELECT
                COUNT(*) FILTER (WHERE facturas_vinculadas > 0),

                COUNT(*) FILTER (
                    WHERE facturas_compartidas_en_base > 0
                ),

                COUNT(*) FILTER (
                    WHERE facturas_sin_movimientos_disponibles > 0
                ),

                COUNT(*) FILTER (
                    WHERE facturas_con_excepcion_contable > 0
                ),

                COUNT(*) FILTER (
                    WHERE facturas_con_cadena_incompleta > 0
                )

            FROM senales_contables_orden
            """
        ).fetchall()[0]

        etiquetas_orden = [
            "Ordenes con facturas vinculadas",
            "Ordenes con factura compartida",
            "Ordenes con alguna factura sin movimientos disponibles",
            "Ordenes con alguna excepcion contable",
            "Ordenes con alguna cadena incompleta",
        ]

        print("\nCOBERTURA DE ORDENES")

        for etiqueta, valor in zip(etiquetas_orden, resumen):
            print(f"{etiqueta}: {valor}")

    print("\nSolo se trasladaron indicadores, no importes contables.")
    print("Los netos permanecen por factura y cuenta.")
    print("Originales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()
    