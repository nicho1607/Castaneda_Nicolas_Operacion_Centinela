"""Clasifica facturas y conserva las exclusiones y todas sus líneas."""

from pathlib import Path

import duckdb

from calidad_ordenes import FECHA_CORTE
from conciliar_facturas import conciliar_facturas
from inspeccionar import COLUMNAS_ESPERADAS


def seleccionar_facturas(conexion, fecha_corte, incluir_anuladas=False):
    """Construye una base condicionada por el estado observado."""
    conciliar_facturas(conexion, fecha_corte)

    conexion.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE facturas_clasificadas AS
        SELECT
            *,
            TRIM(id_factura) AS factura_clave,

            CASE
                WHEN situacion_temporal = 'FECHAS_NO_VALIDAS'
                    THEN 'FECHAS_POR_REVISAR'

                WHEN situacion_temporal = 'FUERA_DEL_CORTE'
                    THEN 'FUERA_DEL_CORTE'

                WHEN moneda_normalizada IS NULL
                  OR moneda_normalizada NOT IN ('COP', 'USD', 'EUR')
                    THEN 'MONEDA_POR_REVISAR'

                WHEN estado_observado IS NULL
                  OR estado_observado NOT IN (
                      'REGISTRADA', 'PAGADA', 'ANULADA'
                  )
                    THEN 'ESTADO_POR_REVISAR'

                WHEN estado_observado = 'ANULADA' AND {not incluir_anuladas}
                    THEN 'ANULADA_OBSERVADA'

                ELSE 'BASE_ESTADO_OBSERVADO'
            END AS grupo_seleccion

        FROM perfil_facturas
        """
    )

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE detalle_clasificado AS
        SELECT
            d.*,
            f.grupo_seleccion
        FROM detalle_enriquecido AS d
        LEFT JOIN facturas_clasificadas AS f
            ON d.factura_clave = f.factura_clave
        """
    )

    for origen, destino, archivo in [
        (
            "perfil_facturas",
            "facturas_clasificadas",
            "facturas.csv",
        ),
        (
            "detalle_enriquecido",
            "detalle_clasificado",
            "detalle_facturas.csv",
        ),
    ]:
        antes = conexion.execute(
            f"SELECT COUNT(*) FROM {origen}"
        ).fetchall()[0][0]

        despues = conexion.execute(
            f"SELECT COUNT(*) FROM {destino}"
        ).fetchall()[0][0]

        if antes != despues:
            raise ValueError(f"La clasificacion altero las filas de {origen}.")

        campos = COLUMNAS_ESPERADAS[archivo]

        diferencias = conexion.execute(
            f"""
            SELECT COUNT(*)
            FROM (
                SELECT {campos}
                FROM {origen}

                EXCEPT ALL

                SELECT {campos}
                FROM {destino}
            ) AS cambios
            """
        ).fetchall()[0][0]

        if diferencias:
            raise ValueError(
                f"La clasificacion altero los datos originales de {origen}."
            )

        sin_clasificar = conexion.execute(
            f"""
            SELECT COUNT(*)
            FROM {destino}
            WHERE grupo_seleccion IS NULL
            """
        ).fetchall()[0][0]

        if sin_clasificar:
            raise ValueError(f"Quedaron filas sin clasificar en {destino}.")

    conexion.execute(
        """
        CREATE OR REPLACE TEMP VIEW facturas_base_observada AS
        SELECT *
        FROM facturas_clasificadas
        WHERE grupo_seleccion = 'BASE_ESTADO_OBSERVADO'
        """
    )

    conexion.execute(
        """
        CREATE OR REPLACE TEMP VIEW detalle_base_observada AS
        SELECT *
        FROM detalle_clasificado
        WHERE grupo_seleccion = 'BASE_ESTADO_OBSERVADO'
        """
    )


def comprobar_seleccion():
    """Prueba estados, temporalidad, moneda y conservación de líneas."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE facturas AS
            SELECT
                id_factura,
                estado_factura,
                moneda,
                fecha_documento,
                fecha_carga_sistema,
                '2026-11-02' AS fecha_registro,
                'P1' AS id_proveedor,
                '100' AS valor_factura
            FROM (
                VALUES
                    (
                        'F1', 'REGISTRADA', 'COP',
                        '2026-11-01', '2026-11-03'
                    ),
                    (
                        'F2', 'PAGADA', 'USD',
                        '2026-11-01', '2026-11-03'
                    ),
                    (
                        'F3', 'ANULADA', 'EUR',
                        '2026-11-01', '2026-11-03'
                    ),
                    (
                        'F4', 'ANULADA', 'COP',
                        '2026-11-01', '2026-12-01'
                    ),
                    (
                        'F5', 'EN_REVISION', 'COP',
                        '2026-11-01', '2026-11-03'
                    ),
                    (
                        'F6', 'REGISTRADA', 'JPY',
                        '2026-11-01', '2026-11-03'
                    ),
                    (
                        'F7', 'REGISTRADA', 'COP',
                        '2026-13-05', '2026-11-03'
                    )
            ) AS ejemplo(
                id_factura,
                estado_factura,
                moneda,
                fecha_documento,
                fecha_carga_sistema
            )
            """
        )

        conexion.execute(
            """
            CREATE TABLE detalle_facturas AS
            SELECT
                id_factura,
                id_orden,
                posicion,
                valor_linea,
                '1' AS cantidad_facturada
            FROM (
                VALUES
                    ('F1', 'OC1', '10', '50'),
                    ('F1', 'OC1', '10', '50'),
                    ('F2', NULL, NULL, '100'),
                    ('F3', 'OC1', '10', '100'),
                    ('F4', 'OC1', '10', '100'),
                    ('F5', 'OC1', '10', '100'),
                    ('F6', 'OC1', '10', '100'),
                    ('F7', 'OC1', '10', '100')
            ) AS ejemplo(id_factura, id_orden, posicion, valor_linea)
            """
        )

        seleccionar_facturas(conexion, FECHA_CORTE)

        grupos = conexion.execute(
            """
            SELECT factura_clave, grupo_seleccion
            FROM facturas_clasificadas
            ORDER BY factura_clave
            """
        ).fetchall()

        assert grupos == [
            ("F1", "BASE_ESTADO_OBSERVADO"),
            ("F2", "BASE_ESTADO_OBSERVADO"),
            ("F3", "ANULADA_OBSERVADA"),
            ("F4", "FUERA_DEL_CORTE"),
            ("F5", "ESTADO_POR_REVISAR"),
            ("F6", "MONEDA_POR_REVISAR"),
            ("F7", "FECHAS_POR_REVISAR"),
        ]

        conteos = conexion.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM facturas_clasificadas),
                (SELECT COUNT(*) FROM detalle_clasificado),
                (SELECT COUNT(*) FROM facturas_base_observada),
                (SELECT COUNT(*) FROM detalle_base_observada)
            """
        ).fetchall()[0]

        assert conteos == (7, 8, 2, 3)


def main():
    comprobar_seleccion()
    print("Autoprueba de seleccion: OK")
    print(f"Fecha de corte: {FECHA_CORTE}\n")

    proyecto = Path(__file__).resolve().parents[2]
    carpeta_datos = proyecto.parent / "datos"

    with duckdb.connect(":memory:") as conexion:
        for nombre in [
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

        seleccionar_facturas(conexion, FECHA_CORTE)

        print("Conservacion de cabeceras y lineas originales: OK")
        print("Todas las filas tienen clasificacion: OK")

        for tabla, etiqueta in [
            ("facturas_clasificadas", "FACTURAS"),
            ("detalle_clasificado", "LINEAS"),
        ]:
            grupos = conexion.execute(
                f"""
                SELECT grupo_seleccion, COUNT(*)
                FROM {tabla}
                GROUP BY grupo_seleccion
                ORDER BY grupo_seleccion
                """
            ).fetchall()

            print(f"\n{etiqueta}")

            for grupo, cantidad in grupos:
                print(f"  {grupo}: {cantidad}")

        sin_orden = conexion.execute(
            """
            SELECT COUNT(*)
            FROM detalle_base_observada
            WHERE NULLIF(TRIM(id_orden), '') IS NULL
                AND NULLIF(TRIM(posicion), '') IS NULL
            """
        ).fetchall()[0][0]

        print(f"\nLineas de la base sin orden ni posicion: {sin_orden}")

    print("\nLas anuladas permanecen en las tablas clasificadas.")
    print("Las repeticiones del detalle se conservaron.")
    print("Originales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()
