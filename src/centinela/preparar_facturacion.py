"""Comprueba referencias, moneda y proveedor antes de agregar facturación."""

from pathlib import Path

import duckdb

from calidad_ordenes import FECHA_CORTE
from claves_posiciones import resumir_posiciones
from inspeccionar import COLUMNAS_ESPERADAS
from seleccionar_facturas import seleccionar_facturas


def clasificar_lineas(conexion):
    """Requiere detalle_base_observada y grupos_posicion preparados."""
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
        raise ValueError("Las cabeceras de orden no tienen claves unicas.")

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE lineas_facturacion AS
        WITH normalizadas AS (
            SELECT
                *,
                NULLIF(TRIM(id_orden), '') AS orden_clave,
                NULLIF(TRIM(posicion), '') AS posicion_texto,

                CASE
                    WHEN REGEXP_FULL_MATCH(
                        TRIM(posicion), '[0-9]+([.]0+)?'
                    )
                    AND TRY_CAST(TRIM(posicion) AS BIGINT) > 0
                    THEN TRY_CAST(TRIM(posicion) AS BIGINT)
                END AS posicion_clave

            FROM detalle_base_observada
        ),
        enlazadas AS (
            SELECT
                d.*,
                o.id_orden IS NOT NULL AS tiene_cabecera_orden,
                p.orden_clave IS NOT NULL AS tiene_posicion,
                o.moneda AS moneda_orden,
                o.id_proveedor AS id_proveedor_orden,

                COALESCE(
                    NULLIF(TRIM(d.moneda_factura), '')
                        = NULLIF(TRIM(o.moneda), ''),
                    FALSE
                ) AS moneda_coincide,

                COALESCE(
                    NULLIF(TRIM(d.id_proveedor_factura), '')
                        = NULLIF(TRIM(o.id_proveedor), ''),
                    FALSE
                ) AS proveedor_coincide

            FROM normalizadas AS d

            LEFT JOIN ordenes_compra AS o
                ON d.orden_clave = NULLIF(TRIM(o.id_orden), '')

            LEFT JOIN grupos_posicion AS p
                ON d.orden_clave = p.orden_clave
               AND d.posicion_clave = p.posicion_clave
        )
        SELECT
            *,
            CASE
                WHEN orden_clave IS NULL OR posicion_texto IS NULL
                    THEN 'SIN_REFERENCIA_COMPLETA'
                WHEN posicion_clave IS NULL
                    THEN 'POSICION_INVALIDA'
                WHEN NOT tiene_cabecera_orden
                    THEN 'SIN_CABECERA_ORDEN'
                WHEN NOT tiene_posicion
                    THEN 'SIN_POSICION'
                WHEN NOT moneda_coincide
                    THEN 'MONEDA_NO_COMPARABLE'
                WHEN NOT proveedor_coincide
                    THEN 'PROVEEDOR_NO_COMPARABLE'
                ELSE 'COMPATIBLE'
            END AS grupo_integracion

        FROM enlazadas
        """
    )

    antes = conexion.execute(
        "SELECT COUNT(*) FROM detalle_base_observada"
    ).fetchall()[0][0]

    despues = conexion.execute(
        "SELECT COUNT(*) FROM lineas_facturacion"
    ).fetchall()[0][0]

    if antes != despues:
        raise ValueError("Los cruces multiplicaron o perdieron lineas.")

    columnas = conexion.table("detalle_base_observada").columns
    campos = ", ".join(f'"{nombre}"' for nombre in columnas)

    diferencias = conexion.execute(
        f"""
        SELECT COUNT(*)
        FROM (
            SELECT {campos}
            FROM detalle_base_observada

            EXCEPT ALL

            SELECT {campos}
            FROM lineas_facturacion
        ) AS cambios
        """
    ).fetchall()[0][0]

    if diferencias:
        raise ValueError("Se alteraron datos originales o sus repeticiones.")

    return despues


def comprobar_integracion():
    """Prueba parciales, repeticiones e incompatibilidades."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE ordenes_compra AS
            SELECT *
            FROM (
                VALUES
                    ('OC1', 'COP', 'P1'),
                    ('OC2', 'USD', 'P2')
            ) AS ejemplo(id_orden, moneda, id_proveedor)
            """
        )

        conexion.execute(
            """
            CREATE TABLE grupos_posicion AS
            SELECT *
            FROM (
                VALUES ('OC1', 10), ('OC1', 20), ('OC2', 10)
            ) AS ejemplo(orden_clave, posicion_clave)
            """
        )

        conexion.execute(
            """
            CREATE TABLE detalle_base_observada AS
            SELECT *
            FROM (
                VALUES
                    ('F1', 'OC1', '10', '30', '3', 'COP', 'P1'),
                    ('F1', 'OC1', '10', '30', '3', 'COP', 'P1'),
                    ('F2', 'OC1', '10', '40', '4', 'COP', 'P1'),
                    ('F3', 'OC2', '10', '5', '1', 'USD', 'P2'),
                    ('F4', 'OC1', '10', '7', '1', 'USD', 'P1'),
                    ('F5', 'OC1', '20', '8', '1', 'COP', 'PX'),
                    ('F6', NULL, NULL, '9', '1', 'COP', 'P1'),
                    ('F7', 'OC9', '10', '11', '1', 'COP', 'P1'),
                    ('F8', 'OC1', '30', '12', '1', 'COP', 'P1'),
                    ('F9', 'OC1', '10.5', '13', '1', 'COP', 'P1')
            ) AS ejemplo(
                id_factura,
                id_orden,
                posicion,
                valor_linea,
                cantidad_facturada,
                moneda_factura,
                id_proveedor_factura
            )
            """
        )

        assert clasificar_lineas(conexion) == 10

        resultado = conexion.execute(
            """
            SELECT grupo_integracion, COUNT(*)
            FROM lineas_facturacion
            GROUP BY grupo_integracion
            ORDER BY grupo_integracion
            """
        ).fetchall()

        assert resultado == [
            ("COMPATIBLE", 4),
            ("MONEDA_NO_COMPARABLE", 1),
            ("POSICION_INVALIDA", 1),
            ("PROVEEDOR_NO_COMPARABLE", 1),
            ("SIN_CABECERA_ORDEN", 1),
            ("SIN_POSICION", 1),
            ("SIN_REFERENCIA_COMPLETA", 1),
        ]


def main():
    comprobar_integracion()
    print("Autoprueba de compatibilidad: OK")
    print(f"Fecha de corte: {FECHA_CORTE}\n")

    proyecto = Path(__file__).resolve().parents[2]
    carpeta_datos = proyecto.parent / "datos"

    with duckdb.connect(":memory:") as conexion:
        for nombre in [
            "ordenes_compra.csv",
            "posiciones_orden.csv",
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

        posiciones = resumir_posiciones(conexion)

        if any(posiciones[i] for i in [1, 2, 3, 7]):
            raise ValueError(
                f"Hay claves de posicion sin resolver: {posiciones}"
            )

        seleccionar_facturas(conexion, FECHA_CORTE)
        filas = clasificar_lineas(conexion)

        print(f"Lineas clasificadas de la base: {filas}")
        print("Conservacion del numero de lineas: OK")
        print("Conservacion de todas las columnas anteriores: OK")

        grupos = conexion.execute(
            """
            SELECT grupo_integracion, COUNT(*)
            FROM lineas_facturacion
            GROUP BY grupo_integracion
            ORDER BY grupo_integracion
            """
        ).fetchall()

        print("\nClasificacion:")

        for grupo, cantidad in grupos:
            print(f"  {grupo}: {cantidad}")

        controles = conexion.execute(
            """
            SELECT
                COUNT(*) FILTER (
                    WHERE tiene_cabecera_orden
                        AND tiene_posicion
                        AND NOT moneda_coincide
                ),
                COUNT(*) FILTER (
                    WHERE tiene_cabecera_orden
                        AND tiene_posicion
                        AND NOT proveedor_coincide
                )
            FROM lineas_facturacion
            """
        ).fetchall()[0]

        print("\nProblemas entre lineas con referencias encontradas:")
        print(f"  Moneda distinta o no informada: {controles[0]}")
        print(f"  Proveedor distinto o no informado: {controles[1]}")

    print("\nNo se agregaron importes ni se eliminaron lineas.")
    print("Originales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()