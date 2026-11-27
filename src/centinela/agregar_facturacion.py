"""Agrega facturación compatible y conserva las excepciones."""

from decimal import Decimal
from pathlib import Path

import duckdb

from calidad_ordenes import FECHA_CORTE
from claves_posiciones import resumir_posiciones
from inspeccionar import COLUMNAS_ESPERADAS
from preparar_facturacion import clasificar_lineas
from seleccionar_facturas import seleccionar_facturas


def agregar_facturacion(conexion):
    """Requiere lineas_facturacion con valores previamente validados."""
    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE facturacion_por_posicion AS
        SELECT
            orden_clave AS id_orden,
            posicion_clave AS posicion,
            moneda_factura AS moneda,
            COUNT(*) AS lineas_factura,
            COUNT(DISTINCT factura_clave) AS facturas_distintas,

            SUM(
                CAST(valor_linea AS DECIMAL(38, 2))
            ) AS importe_facturado,

            SUM(
                CAST(cantidad_facturada AS DECIMAL(38, 6))
            ) AS cantidad_facturada_total

        FROM lineas_facturacion
        WHERE grupo_integracion = 'COMPATIBLE'

        GROUP BY
            orden_clave,
            posicion_clave,
            moneda_factura
        """
    )

    conexion.execute(
        """
        CREATE OR REPLACE TEMP VIEW excepciones_facturacion AS
        SELECT *
        FROM lineas_facturacion
        WHERE grupo_integracion <> 'COMPATIBLE'
        """
    )

    antes = conexion.execute(
        """
        SELECT
            moneda_factura,
            COUNT(*) AS lineas,
            SUM(CAST(valor_linea AS DECIMAL(38, 2))) AS importe,
            SUM(CAST(cantidad_facturada AS DECIMAL(38, 6))) AS cantidad
        FROM lineas_facturacion
        GROUP BY moneda_factura
        ORDER BY moneda_factura NULLS FIRST
        """
    ).fetchall()

    despues = conexion.execute(
        """
        SELECT
            moneda,
            SUM(lineas),
            SUM(importe),
            SUM(cantidad)
        FROM (
            SELECT
                moneda,
                lineas_factura AS lineas,
                importe_facturado AS importe,
                cantidad_facturada_total AS cantidad
            FROM facturacion_por_posicion

            UNION ALL

            SELECT
                moneda_factura AS moneda,
                1 AS lineas,
                CAST(valor_linea AS DECIMAL(38, 2)) AS importe,
                CAST(cantidad_facturada AS DECIMAL(38, 6)) AS cantidad
            FROM excepciones_facturacion
        ) AS partes
        GROUP BY moneda
        ORDER BY moneda NULLS FIRST
        """
    ).fetchall()

    if antes != despues:
        raise ValueError(
            "Agregados y excepciones no conservan "
            "lineas, importes o cantidades por moneda."
        )

    filas, claves = conexion.execute(
        """
        SELECT
            COUNT(*),
            COUNT(DISTINCT ROW(id_orden, posicion, moneda))
        FROM facturacion_por_posicion
        """
    ).fetchall()[0]

    if filas != claves:
        raise ValueError("El agregado tiene claves repetidas.")

    return antes


def comprobar_agregacion():
    """Prueba repeticiones, varias facturas, monedas y excepciones."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE lineas_facturacion AS
            SELECT *
            FROM (
                VALUES
                    (
                        'F1', 'OC1', 10, 'COP',
                        '30', '3', 'COMPATIBLE'
                    ),
                    (
                        'F1', 'OC1', 10, 'COP',
                        '30', '3', 'COMPATIBLE'
                    ),
                    (
                        'F2', 'OC1', 10, 'COP',
                        '40', '4', 'COMPATIBLE'
                    ),
                    (
                        'F3', 'OC1', 20, 'COP',
                        '5', '1', 'COMPATIBLE'
                    ),
                    (
                        'F4', 'OC2', 10, 'USD',
                        '2.50', '0.5', 'COMPATIBLE'
                    ),
                    (
                        'F5', NULL, NULL, 'COP',
                        '9', '1', 'SIN_REFERENCIA_COMPLETA'
                    ),
                    (
                        'F6', 'OC1', 10, 'USD',
                        '7', '1', 'MONEDA_NO_COMPARABLE'
                    )
            ) AS ejemplo(
                factura_clave,
                orden_clave,
                posicion_clave,
                moneda_factura,
                valor_linea,
                cantidad_facturada,
                grupo_integracion
            )
            """
        )

        control = agregar_facturacion(conexion)

        assert control == [
            ("COP", 5, Decimal("114"), Decimal("12")),
            ("USD", 2, Decimal("9.50"), Decimal("1.5")),
        ]

        resultado = conexion.execute(
            """
            SELECT
                id_orden,
                posicion,
                moneda,
                lineas_factura,
                facturas_distintas,
                importe_facturado,
                cantidad_facturada_total
            FROM facturacion_por_posicion
            ORDER BY id_orden, posicion, moneda
            """
        ).fetchall()

        assert resultado == [
            ("OC1", 10, "COP", 3, 2, 100, 10),
            ("OC1", 20, "COP", 1, 1, 5, 1),
            (
                "OC2", 10, "USD", 1, 1,
                Decimal("2.50"), Decimal("0.5")
            ),
        ]

        excepciones = conexion.execute(
            "SELECT COUNT(*) FROM excepciones_facturacion"
        ).fetchall()[0][0]

        assert excepciones == 2


def main():
    comprobar_agregacion()
    print("Autoprueba de facturacion agregada: OK")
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
        clasificar_lineas(conexion)
        control = agregar_facturacion(conexion)

        resumen = conexion.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM lineas_facturacion),

                (
                    SELECT COUNT(*)
                    FROM lineas_facturacion
                    WHERE grupo_integracion = 'COMPATIBLE'
                ),

                (SELECT COUNT(*) FROM excepciones_facturacion),
                (SELECT COUNT(*) FROM facturacion_por_posicion)
            """
        ).fetchall()[0]

        etiquetas = [
            "Lineas originales de la base",
            "Lineas compatibles agregadas",
            "Lineas conservadas como excepciones",
            "Grupos de orden, posicion y moneda",
        ]

        for etiqueta, valor in zip(etiquetas, resumen):
            print(f"{etiqueta}: {valor}")

        print("\nUnicidad del agregado: OK")
        print("Conservacion de lineas por moneda: OK")
        print("Conservacion de importes por moneda: OK")
        print("Conservacion tecnica de cantidades por moneda: OK")

        print("\nBase completa: agregados mas excepciones")

        for moneda, lineas, importe, _ in control:
            print(f"  {moneda}: lineas={lineas}, importe={importe}")

    print("\nNo se eliminaron repeticiones del detalle.")
    print("Originales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()