"""Integra facturación agregada conservando posiciones y recepciones."""

from decimal import Decimal
from pathlib import Path

import duckdb

from agregar_facturacion import agregar_facturacion
from calidad_ordenes import FECHA_CORTE
from comparar_recepciones import comparar_recepciones
from contexto_posiciones import contextualizar
from inspeccionar import COLUMNAS_ESPERADAS
from preparar_facturacion import clasificar_lineas
from seleccionar_facturas import seleccionar_facturas


def integrar_facturacion(conexion):
    """Requiere posiciones_contexto y facturacion_por_posicion."""
    tamanos = {}

    for tabla, claves in [
        ("posiciones_contexto", "orden_clave, posicion_clave"),
        ("facturacion_por_posicion", "id_orden, posicion, moneda"),
    ]:
        filas, distintas = conexion.execute(
            f"""
            SELECT COUNT(*), COUNT(DISTINCT ROW({claves}))
            FROM {tabla}
            """
        ).fetchall()[0]

        if filas != distintas:
            raise ValueError(f"{tabla}: hay claves repetidas.")

        tamanos[tabla] = filas

    sin_destino = conexion.execute(
        """
        SELECT COUNT(*)
        FROM facturacion_por_posicion AS f
        WHERE NOT EXISTS (
            SELECT 1
            FROM posiciones_contexto AS p
            WHERE p.orden_clave = f.id_orden
              AND p.posicion_clave = f.posicion
              AND NULLIF(TRIM(p.moneda), '') = f.moneda
        )
        """
    ).fetchall()[0][0]

    if sin_destino:
        raise ValueError(
            f"Hay {sin_destino} agregados sin posicion y moneda destino."
        )

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE posiciones_integradas AS
        SELECT
            p.*,
            f.id_orden IS NOT NULL AS tiene_factura_base,
            f.lineas_factura,
            f.facturas_distintas,
            f.importe_facturado,
            f.cantidad_facturada_total

        FROM posiciones_contexto AS p

        LEFT JOIN facturacion_por_posicion AS f
            ON p.orden_clave = f.id_orden
           AND p.posicion_clave = f.posicion
           AND NULLIF(TRIM(p.moneda), '') = f.moneda
        """
    )

    filas, claves = conexion.execute(
        """
        SELECT
            COUNT(*),
            COUNT(DISTINCT ROW(orden_clave, posicion_clave))
        FROM posiciones_integradas
        """
    ).fetchall()[0]

    if filas != tamanos["posiciones_contexto"] or claves != filas:
        raise ValueError("El cruce altero la cardinalidad o unicidad.")

    columnas = conexion.table("posiciones_contexto").columns
    campos = ", ".join(f'"{nombre}"' for nombre in columnas)

    posiciones_alteradas = conexion.execute(
        f"""
        SELECT COUNT(*)
        FROM (
            SELECT {campos}
            FROM posiciones_contexto

            EXCEPT ALL

            SELECT {campos}
            FROM posiciones_integradas
        ) AS cambios
        """
    ).fetchall()[0][0]

    if posiciones_alteradas:
        raise ValueError("Se alteraron posiciones, recepciones o contexto.")

    facturacion_alterada = conexion.execute(
        """
        SELECT COUNT(*)
        FROM (
            SELECT
                id_orden,
                posicion,
                moneda,
                lineas_factura,
                facturas_distintas,
                importe_facturado,
                cantidad_facturada_total
            FROM facturacion_por_posicion

            EXCEPT ALL

            SELECT
                orden_clave,
                posicion_clave,
                TRIM(moneda),
                lineas_factura,
                facturas_distintas,
                importe_facturado,
                cantidad_facturada_total
            FROM posiciones_integradas
            WHERE tiene_factura_base
        ) AS cambios
        """
    ).fetchall()[0][0]

    asignadas = conexion.execute(
        """
        SELECT COUNT(*)
        FROM posiciones_integradas
        WHERE tiene_factura_base
        """
    ).fetchall()[0][0]

    if facturacion_alterada or asignadas != tamanos["facturacion_por_posicion"]:
        raise ValueError("Se perdieron, multiplicaron o alteraron agregados.")

    antes = conexion.execute(
        """
        SELECT
            moneda,
            COUNT(*) AS grupos,
            SUM(lineas_factura) AS lineas,
            SUM(importe_facturado) AS importe
        FROM facturacion_por_posicion
        GROUP BY moneda
        ORDER BY moneda
        """
    ).fetchall()

    despues = conexion.execute(
        """
        SELECT
            TRIM(moneda) AS moneda,
            COUNT(*) AS grupos,
            SUM(lineas_factura) AS lineas,
            SUM(importe_facturado) AS importe
        FROM posiciones_integradas
        WHERE tiene_factura_base
        GROUP BY TRIM(moneda)
        ORDER BY TRIM(moneda)
        """
    ).fetchall()

    if antes != despues:
        raise ValueError("El cruce altero los totales de facturacion por moneda.")

    return despues


def comprobar_integracion():
    """Prueba ausencia de factura, dos monedas y rechazo de duplicados."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE posiciones_contexto AS
            SELECT *
            FROM (
                VALUES
                    ('OC1', 10, 'COP', 8),
                    ('OC1', 20, 'COP', NULL),
                    ('OC2', 10, 'USD', -2)
            ) AS ejemplo(
                orden_clave,
                posicion_clave,
                moneda,
                cantidad_neta
            )
            """
        )

        conexion.execute(
            """
            CREATE TABLE facturacion_por_posicion AS
            SELECT *
            FROM (
                VALUES
                    ('OC1', 10, 'COP', 3, 2, 100.00, 10.0),
                    ('OC2', 10, 'USD', 1, 1, 2.50, 0.5)
            ) AS ejemplo(
                id_orden,
                posicion,
                moneda,
                lineas_factura,
                facturas_distintas,
                importe_facturado,
                cantidad_facturada_total
            )
            """
        )

        control = integrar_facturacion(conexion)

        assert control == [
            ("COP", 1, 3, Decimal("100.00")),
            ("USD", 1, 1, Decimal("2.50")),
        ]

        resultado = conexion.execute(
            """
            SELECT
                orden_clave,
                posicion_clave,
                cantidad_neta,
                tiene_factura_base,
                importe_facturado
            FROM posiciones_integradas
            ORDER BY orden_clave, posicion_clave
            """
        ).fetchall()

        assert resultado == [
            ("OC1", 10, 8, True, 100),
            ("OC1", 20, None, False, None),
            ("OC2", 10, -2, True, Decimal("2.50")),
        ]

        conexion.execute(
            """
            INSERT INTO facturacion_por_posicion
            SELECT *
            FROM facturacion_por_posicion
            WHERE id_orden = 'OC1'
            """
        )

        try:
            integrar_facturacion(conexion)
        except ValueError:
            pass
        else:
            raise AssertionError("Se aceptaron agregados repetidos.")


def main():
    comprobar_integracion()
    print("Autoprueba de integracion: OK")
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
        agregar_facturacion(conexion)

        control = integrar_facturacion(conexion)

        resumen = conexion.execute(
            """
            SELECT
                COUNT(*),
                COUNT(*) FILTER (WHERE tiene_factura_base),
                COUNT(*) FILTER (WHERE NOT tiene_factura_base)
            FROM posiciones_integradas
            """
        ).fetchall()[0]

        print(f"Posiciones integradas: {resumen[0]}")
        print(f"Con factura asignada en la base: {resumen[1]}")
        print(f"Sin factura asignada en la base: {resumen[2]}")

        print("\nCardinalidad y unicidad: OK")
        print("Conservacion de posiciones, recepciones y contexto: OK")
        print("Conservacion de facturacion por clave: OK")
        print("Conservacion de importes por moneda: OK")

        print("\nFacturacion asignada a posiciones:")

        for moneda, grupos, lineas, importe in control:
            print(
                f"  {moneda}: grupos={grupos}, "
                f"lineas={lineas}, importe={importe}"
            )

    print("\nLas excepciones siguen separadas, sin asignacion artificial.")
    print("Originales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()