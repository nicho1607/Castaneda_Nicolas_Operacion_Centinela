"""Compara detalle completo contra cabecera, conservando repeticiones."""

from pathlib import Path

import duckdb

from calidad_ordenes import FECHA_CORTE
from enriquecer_detalle import enriquecer_detalle
from inspeccionar import COLUMNAS_ESPERADAS
from perfil_importes import ESPECIFICACIONES, perfilar_numero


def conciliar_facturas(conexion, fecha_corte):
    """Compara por factura y controla cantidades de líneas e importes."""
    for campo in ESPECIFICACIONES:
        perfil = perfilar_numero(conexion, campo)

        if perfil[1] or perfil[2]:
            raise ValueError(
                f"{campo}: hay vacios o valores no compatibles."
            )

    enriquecer_detalle(conexion, fecha_corte)

    sin_cabecera = conexion.execute(
        """
        SELECT COUNT(*)
        FROM detalle_enriquecido
        WHERE NOT tiene_cabecera
        """
    ).fetchall()[0][0]

    if sin_cabecera:
        raise ValueError(
            "Hay lineas sin cabecera. Resolverlas antes de conciliar."
        )

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE totales_detalle AS
        SELECT
            factura_clave,
            COUNT(*) AS lineas,
            SUM(
                CAST(valor_linea AS DECIMAL(38, 2))
            ) AS total_detalle
        FROM detalle_enriquecido
        GROUP BY factura_clave
        """
    )

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE conciliacion_facturas AS
        WITH cabeceras AS (
            SELECT
                *,
                TRIM(id_factura) AS factura_clave,
                CAST(valor_factura AS DECIMAL(38, 2))
                    AS importe_cabecera
            FROM perfil_facturas
        )
        SELECT
            f.factura_clave,
            f.id_factura AS id_factura_original,
            f.moneda_normalizada AS moneda,
            f.estado_observado,
            f.situacion_temporal,
            f.importe_cabecera,
            d.lineas,
            d.total_detalle,
            d.total_detalle - f.importe_cabecera AS diferencia,

            CASE
                WHEN d.factura_clave IS NULL
                    THEN 'SIN_DETALLE'
                WHEN d.total_detalle = f.importe_cabecera
                    THEN 'COINCIDE_EXACTO'
                ELSE 'DIFERENCIA_POR_EXPLICAR'
            END AS resultado_conciliacion

        FROM cabeceras AS f
        LEFT JOIN totales_detalle AS d
            ON f.factura_clave = d.factura_clave
        """
    )

    cabeceras = conexion.execute(
        "SELECT COUNT(*) FROM facturas"
    ).fetchall()[0][0]

    filas, claves = conexion.execute(
        """
        SELECT COUNT(*), COUNT(DISTINCT factura_clave)
        FROM conciliacion_facturas
        """
    ).fetchall()[0]

    if filas != cabeceras or claves != cabeceras:
        raise ValueError("La conciliacion no conserva una fila por factura.")

    antes = conexion.execute(
        """
        SELECT
            moneda_factura,
            COUNT(*) AS lineas,
            SUM(CAST(valor_linea AS DECIMAL(38, 2))) AS importe
        FROM detalle_enriquecido
        GROUP BY moneda_factura
        ORDER BY moneda_factura NULLS FIRST
        """
    ).fetchall()

    despues = conexion.execute(
        """
        SELECT
            moneda,
            SUM(lineas) AS lineas,
            SUM(total_detalle) AS importe
        FROM conciliacion_facturas
        WHERE lineas IS NOT NULL
        GROUP BY moneda
        ORDER BY moneda NULLS FIRST
        """
    ).fetchall()

    if antes != despues:
        raise ValueError(
            "Se alteraron lineas o importes al agregar, "
            "segun los controles por moneda."
        )

    return filas


def comprobar_conciliacion():
    """Prueba coincidencia, repetición, ausencia y factura futura."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE facturas AS
            SELECT
                id_factura,
                valor_factura,
                moneda,
                fecha_carga_sistema,
                '2026-11-01' AS fecha_documento,
                '2026-11-02' AS fecha_registro,
                'P1' AS id_proveedor,
                'REGISTRADA' AS estado_factura
            FROM (
                VALUES
                    ('F1', '100', 'COP', '2026-11-03'),
                    ('F2', '100', 'COP', '2026-11-03'),
                    ('F3', '50', 'USD', '2026-11-03'),
                    ('F4', '10', 'EUR', '2026-12-01')
            ) AS ejemplo(
                id_factura,
                valor_factura,
                moneda,
                fecha_carga_sistema
            )
            """
        )

        conexion.execute(
            """
            CREATE TABLE detalle_facturas AS
            SELECT
                id_factura,
                posicion,
                valor_linea,
                'OC1' AS id_orden,
                '1' AS cantidad_facturada
            FROM (
                VALUES
                    ('F1', '10', '60'),
                    ('F1', '20', '40'),
                    ('F2', '10', '60'),
                    ('F2', '10', '60'),
                    ('F2', '20', '40'),
                    ('F4', '10', '10')
            ) AS ejemplo(id_factura, posicion, valor_linea)
            """
        )

        assert conciliar_facturas(conexion, FECHA_CORTE) == 4

        resultado = conexion.execute(
            """
            SELECT
                factura_clave,
                total_detalle,
                diferencia,
                resultado_conciliacion,
                situacion_temporal
            FROM conciliacion_facturas
            ORDER BY factura_clave
            """
        ).fetchall()

        assert resultado == [
            ("F1", 100, 0, "COINCIDE_EXACTO", "HASTA_EL_CORTE"),
            ("F2", 160, 60, "DIFERENCIA_POR_EXPLICAR", "HASTA_EL_CORTE"),
            ("F3", None, None, "SIN_DETALLE", "HASTA_EL_CORTE"),
            ("F4", 10, 0, "COINCIDE_EXACTO", "FUERA_DEL_CORTE"),
        ]


def main():
    comprobar_conciliacion()
    print("Autoprueba de conciliacion: OK")
    print(f"Fecha de corte de referencia: {FECHA_CORTE}\n")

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

        filas = conciliar_facturas(conexion, FECHA_CORTE)

        print(f"Facturas en la conciliacion: {filas}")
        print("Una fila por factura: OK")
        print("Conservacion de lineas e importes por moneda: OK")

        distribucion = conexion.execute(
            """
            SELECT
                moneda,
                situacion_temporal,
                resultado_conciliacion,
                COUNT(*) AS facturas
            FROM conciliacion_facturas
            GROUP BY
                moneda,
                situacion_temporal,
                resultado_conciliacion
            ORDER BY
                moneda,
                situacion_temporal,
                resultado_conciliacion
            """
        ).fetchall()

        print("\nMoneda / condicion temporal / resultado:")

        for moneda, temporal, resultado, cantidad in distribucion:
            print(f"  {moneda} | {temporal} | {resultado}: {cantidad}")

        ejemplos = conexion.execute(
            """
            SELECT
                factura_clave,
                moneda,
                importe_cabecera,
                total_detalle,
                diferencia
            FROM conciliacion_facturas
            WHERE resultado_conciliacion = 'DIFERENCIA_POR_EXPLICAR'
            ORDER BY moneda, factura_clave
            LIMIT 10
            """
        ).fetchall()

        print("\nDiferencias, maximo 10 ejemplos por orden de clave:")

        for factura, moneda, cabecera, detalle, diferencia in ejemplos:
            print(
                f"  {factura} | {moneda} | "
                f"cabecera={cabecera} | detalle={detalle} | "
                f"diferencia={diferencia}"
            )

    print("\nSe conservaron todas las repeticiones del detalle.")
    print("No se seleccionaron facturas elegibles.")
    print("Originales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()