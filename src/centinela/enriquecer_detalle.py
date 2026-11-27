"""Añade contexto de factura conservando todas las líneas del detalle."""

from pathlib import Path

import duckdb

from calidad_ordenes import FECHA_CORTE
from inspeccionar import COLUMNAS_ESPERADAS
from perfil_facturas import preparar_perfil


def enriquecer_detalle(conexion, fecha_corte):
    """Exige cabeceras únicas y comprueba conservación del detalle."""
    total, informadas, distintas = conexion.execute(
        """
        SELECT
            COUNT(*),
            COUNT(NULLIF(TRIM(id_factura), '')),
            COUNT(DISTINCT NULLIF(TRIM(id_factura), ''))
        FROM facturas
        """
    ).fetchall()[0]

    if total != informadas or total != distintas:
        raise ValueError(
            "Las cabeceras tienen identificadores vacios "
            "o repetidos despues de recortar espacios."
        )

    preparar_perfil(conexion, fecha_corte)

    antes = conexion.execute(
        "SELECT COUNT(*) FROM detalle_facturas"
    ).fetchall()[0][0]

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE detalle_enriquecido AS
        SELECT
            d.*,
            NULLIF(TRIM(d.id_factura), '') AS factura_clave,

            f.id_factura IS NOT NULL AS tiene_cabecera,
            f.id_factura AS id_factura_cabecera_original,
            f.id_proveedor AS id_proveedor_factura,

            f.fecha_documento,
            f.fecha_registro,
            f.fecha_carga_sistema,
            f.fecha_documento_validada,
            f.fecha_registro_validada,
            f.fecha_carga_sistema_validada,

            f.estado_factura AS estado_factura_original,
            f.estado_observado AS estado_factura_observado,
            f.moneda AS moneda_factura_original,
            f.moneda_normalizada AS moneda_factura,
            f.situacion_temporal

        FROM detalle_facturas AS d

        LEFT JOIN perfil_facturas AS f
            ON NULLIF(TRIM(d.id_factura), '')
                = NULLIF(TRIM(f.id_factura), '')
        """
    )

    despues = conexion.execute(
        "SELECT COUNT(*) FROM detalle_enriquecido"
    ).fetchall()[0][0]

    if antes != despues:
        raise ValueError(
            f"El cruce altero las filas: antes={antes}, despues={despues}."
        )

    campos = COLUMNAS_ESPERADAS["detalle_facturas.csv"]

    diferencias = conexion.execute(
        f"""
        SELECT COUNT(*)
        FROM (
            SELECT {campos}
            FROM detalle_facturas

            EXCEPT ALL

            SELECT {campos}
            FROM detalle_enriquecido
        ) AS cambios
        """
    ).fetchall()[0][0]

    if diferencias:
        raise ValueError(
            "El cruce altero o perdio campos originales del detalle."
        )

    return despues


def comprobar_enriquecimiento():
    """Prueba repeticiones, referencias ausentes y cabeceras duplicadas."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE facturas AS
            SELECT
                id_factura,
                fecha_documento,
                fecha_registro,
                fecha_carga_sistema,
                moneda,
                'P1' AS id_proveedor,
                'REGISTRADA' AS estado_factura,
                '100' AS valor_factura
            FROM (
                VALUES
                    (
                        ' F1', '2026-11-01', '2026-11-02',
                        '2026-11-03', 'COP'
                    ),
                    (
                        'F2', '2026-11-01', '2026-11-02',
                        '2026-12-01', 'USD'
                    )
            ) AS ejemplo(
                id_factura,
                fecha_documento,
                fecha_registro,
                fecha_carga_sistema,
                moneda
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
                    ('F1', 'OC1', '10', '60'),
                    ('F1', 'OC1', '10', '60'),
                    ('F1', 'OC1', '20', '40'),
                    ('F2', NULL, NULL, '5'),
                    ('F9', 'OC9', '10', '10'),
                    (NULL, 'OC1', '10', '1')
            ) AS ejemplo(id_factura, id_orden, posicion, valor_linea)
            """
        )

        assert enriquecer_detalle(conexion, FECHA_CORTE) == 6

        asociaciones = conexion.execute(
            """
            SELECT
                factura_clave,
                moneda_factura,
                situacion_temporal,
                COUNT(*)
            FROM detalle_enriquecido
            WHERE tiene_cabecera
            GROUP BY
                factura_clave,
                moneda_factura,
                situacion_temporal
            ORDER BY factura_clave
            """
        ).fetchall()

        assert asociaciones == [
            ("F1", "COP", "HASTA_EL_CORTE", 3),
            ("F2", "USD", "FUERA_DEL_CORTE", 1),
        ]

        sin_cabecera = conexion.execute(
            """
            SELECT COUNT(*)
            FROM detalle_enriquecido
            WHERE NOT tiene_cabecera
            """
        ).fetchall()[0][0]

        assert sin_cabecera == 2

        sin_orden = conexion.execute(
            """
            SELECT COUNT(*)
            FROM detalle_enriquecido
            WHERE id_orden IS NULL
              AND posicion IS NULL
            """
        ).fetchall()[0][0]

        assert sin_orden == 1

        conexion.execute(
            """
            INSERT INTO facturas
            SELECT *
            FROM facturas
            WHERE TRIM(id_factura) = 'F1'
            """
        )

        try:
            enriquecer_detalle(conexion, FECHA_CORTE)
        except ValueError:
            pass
        else:
            raise AssertionError("Se aceptaron cabeceras repetidas.")


def main():
    comprobar_enriquecimiento()
    print("Autoprueba del enriquecimiento: OK")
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

        filas = enriquecer_detalle(conexion, FECHA_CORTE)

        print(f"Lineas despues del LEFT JOIN: {filas}")
        print("Conservacion del numero de lineas: OK")
        print("Conservacion de los cinco campos originales: OK")

        controles = conexion.execute(
            """
            SELECT
                COUNT(*) FILTER (WHERE tiene_cabecera),
                COUNT(*) FILTER (WHERE NOT tiene_cabecera),

                COUNT(*) FILTER (
                    WHERE NULLIF(TRIM(id_factura), '') IS NULL
                ),

                COUNT(*) FILTER (
                    WHERE NULLIF(TRIM(id_orden), '') IS NULL
                      AND NULLIF(TRIM(posicion), '') IS NULL
                ),

                COUNT(*) - COUNT(DISTINCT ROW(
                    id_factura,
                    id_orden,
                    posicion,
                    valor_linea,
                    cantidad_facturada
                ))

            FROM detalle_enriquecido
            """
        ).fetchall()[0]

        etiquetas = [
            "Lineas con cabecera",
            "Lineas sin cabecera",
            "Lineas con identificador de factura vacio",
            "Lineas sin orden ni posicion",
            "Repeticiones exactas adicionales conservadas",
        ]

        for etiqueta, valor in zip(etiquetas, controles):
            print(f"{etiqueta}: {valor}")

        situaciones = conexion.execute(
            """
            SELECT
                CASE
                    WHEN NOT tiene_cabecera THEN 'SIN_CABECERA'
                    ELSE situacion_temporal
                END AS situacion,
                COUNT(*) AS lineas
            FROM detalle_enriquecido
            GROUP BY 1
            ORDER BY 1
            """
        ).fetchall()

        print("\nCondicion temporal: conteo de LINEAS")

        for situacion, cantidad in situaciones:
            print(f"  {situacion}: {cantidad}")

    print("\nNo se excluyeron lineas ni se sumaron importes.")
    print("Originales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()