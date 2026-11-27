"""Comprueba claves y referencias de facturas sin sumar importes."""

from pathlib import Path

import duckdb

from claves_posiciones import resumir_posiciones
from inspeccionar import COLUMNAS_ESPERADAS


def revisar_facturas(conexion):
    """Devuelve controles de cabecera y detalle sin eliminar filas."""
    conexion.execute(
        """
        CREATE OR REPLACE TEMP VIEW facturas_clave AS
        SELECT
            *,
            NULLIF(TRIM(id_factura), '') AS factura_clave
        FROM facturas
        """
    )

    cabeceras = conexion.execute(
        """
        SELECT
            COUNT(*),
            COUNT(*) FILTER (WHERE factura_clave IS NULL),
            COUNT(*) FILTER (
                WHERE id_factura <> TRIM(id_factura)
            ),
            COUNT(factura_clave) - COUNT(DISTINCT factura_clave)
        FROM facturas_clave
        """
    ).fetchall()[0]

    conexion.execute(
        """
        CREATE OR REPLACE TEMP VIEW detalle_clave AS
        SELECT
            *,
            NULLIF(TRIM(id_factura), '') AS factura_clave,
            NULLIF(TRIM(id_orden), '') AS orden_clave,
            NULLIF(TRIM(posicion), '') AS posicion_texto,

            CASE
                WHEN REGEXP_FULL_MATCH(
                    TRIM(posicion), '[0-9]+([.]0+)?'
                )
                AND TRY_CAST(TRIM(posicion) AS BIGINT) > 0
                THEN TRY_CAST(TRIM(posicion) AS BIGINT)
            END AS posicion_clave

        FROM detalle_facturas
        """
    )

    detalle = conexion.execute(
        """
        SELECT
            COUNT(*) AS filas,

            COUNT(*) FILTER (
                WHERE factura_clave IS NULL
            ) AS factura_vacia,

            COUNT(*) FILTER (
                WHERE factura_clave IS NOT NULL
                  AND NOT EXISTS (
                      SELECT 1
                      FROM facturas_clave AS f
                      WHERE f.factura_clave = d.factura_clave
                  )
            ) AS sin_cabecera,

            COUNT(*) FILTER (
                WHERE orden_clave IS NULL
                  AND posicion_texto IS NULL
            ) AS sin_orden_ni_posicion,

            COUNT(*) FILTER (
                WHERE (orden_clave IS NULL)
                    <> (posicion_texto IS NULL)
            ) AS referencia_incompleta,

            COUNT(*) FILTER (
                WHERE posicion_texto IS NOT NULL
                  AND posicion_clave IS NULL
            ) AS posicion_invalida,

            COUNT(*) FILTER (
                WHERE orden_clave IS NOT NULL
                  AND posicion_clave IS NOT NULL
                  AND NOT EXISTS (
                      SELECT 1
                      FROM grupos_posicion AS p
                      WHERE p.orden_clave = d.orden_clave
                        AND p.posicion_clave = d.posicion_clave
                  )
            ) AS sin_posicion_correspondiente,

            COUNT(*) - COUNT(DISTINCT ROW(
                id_factura,
                id_orden,
                posicion,
                valor_linea,
                cantidad_facturada
            )) AS repeticiones_exactas

        FROM detalle_clave AS d
        """
    ).fetchall()[0]

    return cabeceras, detalle


def comprobar_facturas():
    """Prueba múltiples líneas, vacíos, huérfanos y duplicados."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE facturas AS
            SELECT *
            FROM (
                VALUES (' F1'), ('F2'), ('F3')
            ) AS ejemplo(id_factura)
            """
        )

        conexion.execute(
            """
            CREATE TABLE grupos_posicion AS
            SELECT *
            FROM (
                VALUES ('OC1', 10), ('OC1', 20)
            ) AS ejemplo(orden_clave, posicion_clave)
            """
        )

        conexion.execute(
            """
            CREATE TABLE detalle_facturas AS
            SELECT
                id_factura,
                id_orden,
                posicion,
                '100' AS valor_linea,
                '1' AS cantidad_facturada
            FROM (
                VALUES
                    ('F1', 'OC1', '10'),
                    ('F1', 'OC1', '10'),
                    ('F1', 'OC1', '20.0'),
                    ('F2', NULL, NULL),
                    ('F9', 'OC9', '10'),
                    ('F2', 'OC1', '10.5'),
                    ('F2', 'OC1', NULL),
                    (NULL, 'OC1', '10')
            ) AS ejemplo(id_factura, id_orden, posicion)
            """
        )

        cabeceras, detalle = revisar_facturas(conexion)

        assert cabeceras == (
            3,  # Cabeceras.
            0,  # Identificadores vacíos.
            1,  # Identificador con espacios.
            0,  # Repeticiones de clave normalizada.
        )

        assert detalle == (
            8,  # Líneas originales.
            1,  # Identificador de factura vacío.
            1,  # F9 no tiene cabecera.
            1,  # Sin orden ni posición.
            1,  # Orden informada, posición vacía.
            1,  # Posición fraccionaria.
            1,  # OC9/10 no existe.
            1,  # Una copia exacta adicional.
        )

        conexion.execute("INSERT INTO facturas VALUES ('F1')")

        cabeceras_repetidas, _ = revisar_facturas(conexion)

        assert cabeceras_repetidas[3] == 1


def main():
    comprobar_facturas()
    print("Autoprueba de facturas: OK\n")

    proyecto = Path(__file__).resolve().parents[2]
    carpeta_datos = proyecto.parent / "datos"

    with duckdb.connect(":memory:") as conexion:
        for nombre in [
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

        cabeceras, detalle = revisar_facturas(conexion)

        etiquetas_cabecera = [
            "Cabeceras de factura",
            "Identificadores vacios",
            "Identificadores con espacios",
            "Repeticiones adicionales de clave normalizada",
        ]

        print("CABECERAS")

        for etiqueta, valor in zip(etiquetas_cabecera, cabeceras):
            print(f"{etiqueta}: {valor}")

        etiquetas_detalle = [
            "Lineas originales",
            "Lineas con identificador de factura vacio",
            "Lineas con factura informada sin cabecera",
            "Lineas sin orden ni posicion",
            "Lineas con referencia parcialmente informada",
            "Lineas con posicion invalida",
            "Referencias validas sin posicion correspondiente",
            "Repeticiones exactas adicionales",
        ]

        print("\nDETALLE")

        for etiqueta, valor in zip(etiquetas_detalle, detalle):
            print(f"{etiqueta}: {valor}")

        if cabeceras[1] or cabeceras[3]:
            raise ValueError(
                "Las cabeceras no son aptas para un cruce: "
                "resolver identificadores vacios o repetidos."
            )

    print("\nNo se eliminaron lineas ni se sumaron importes.")
    print("Originales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()