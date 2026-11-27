"""Perfila temporalidad, estados y monedas sin excluir facturas."""

from pathlib import Path

import duckdb

from calidad_ordenes import FECHA_CORTE
from inspeccionar import COLUMNAS_ESPERADAS


CAMPOS_FECHA = (
    "fecha_documento",
    "fecha_registro",
    "fecha_carga_sistema",
)


def preparar_perfil(conexion, fecha_corte):
    """Conserva originales y añade fechas validadas y situación temporal."""
    conversiones = []

    for campo in CAMPOS_FECHA:
        conversiones.append(
            f"""
            CASE
                WHEN REGEXP_FULL_MATCH(
                    TRIM({campo}), '[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}'
                )
                THEN TRY_CAST(TRIM({campo}) AS DATE)
            END AS {campo}_validada
            """
        )

    expresiones = ",\n".join(conversiones)

    conexion.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE perfil_facturas AS
        WITH validadas AS (
            SELECT
                *,
                {expresiones},
                NULLIF(TRIM(estado_factura), '') AS estado_observado,
                NULLIF(TRIM(moneda), '') AS moneda_normalizada
            FROM facturas
        )
        SELECT
            *,
            CASE
                WHEN fecha_documento_validada IS NULL
                  OR fecha_registro_validada IS NULL
                  OR fecha_carga_sistema_validada IS NULL
                    THEN 'FECHAS_NO_VALIDAS'

                WHEN GREATEST(
                    fecha_documento_validada,
                    fecha_registro_validada,
                    fecha_carga_sistema_validada
                ) > ?
                    THEN 'FUERA_DEL_CORTE'

                ELSE 'HASTA_EL_CORTE'
            END AS situacion_temporal
        FROM validadas
        """,
        [fecha_corte],
    )


def comprobar_perfil():
    """Prueba fechas futuras, inválidas y estados sin excluir."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE facturas AS
            SELECT *
            FROM (
                VALUES
                    (
                        'F1', '2026-11-01', '2026-11-02',
                        '2026-11-03', 'REGISTRADA', 'COP'
                    ),
                    (
                        'F2', '2026-11-01', '2026-12-01',
                        '2026-11-03', 'PAGADA', 'USD'
                    ),
                    (
                        'F3', '2026-11-01', '2026-11-02',
                        '2026-12-01', 'REGISTRADA', 'COP'
                    ),
                    (
                        'F4', '2026-13-05', '2026-11-02',
                        '2026-11-03', 'REGISTRADA', 'COP'
                    ),
                    (
                        'F5', '2026-11-01', NULL,
                        '2026-11-03', 'REGISTRADA', 'COP'
                    ),
                    (
                        'F6', '2026-11-30', '2026-11-30',
                        '2026-11-30', 'ANULADA', 'EUR'
                    ),
                    (
                        'F7', '2026-11-01', '2026-11-02',
                        '2026-11-03', 'EN_REVISION', 'JPY'
                    )
            ) AS ejemplo(
                id_factura,
                fecha_documento,
                fecha_registro,
                fecha_carga_sistema,
                estado_factura,
                moneda
            )
            """
        )

        preparar_perfil(conexion, FECHA_CORTE)

        resultado = conexion.execute(
            """
            SELECT id_factura, situacion_temporal
            FROM perfil_facturas
            ORDER BY id_factura
            """
        ).fetchall()

        assert resultado == [
            ("F1", "HASTA_EL_CORTE"),
            ("F2", "FUERA_DEL_CORTE"),
            ("F3", "FUERA_DEL_CORTE"),
            ("F4", "FECHAS_NO_VALIDAS"),
            ("F5", "FECHAS_NO_VALIDAS"),
            ("F6", "HASTA_EL_CORTE"),
            ("F7", "HASTA_EL_CORTE"),
        ]

        excepcion = conexion.execute(
            """
            SELECT estado_factura, moneda
            FROM perfil_facturas
            WHERE id_factura = 'F7'
            """
        ).fetchall()[0]

        assert excepcion == ("EN_REVISION", "JPY")


def main():
    comprobar_perfil()
    print("Autoprueba del perfil de facturas: OK")
    print(f"Fecha de corte: {FECHA_CORTE}\n")

    proyecto = Path(__file__).resolve().parents[2]
    ruta = proyecto.parent / "datos" / "facturas.csv"

    if not ruta.is_file():
        raise FileNotFoundError(f"No existe: {ruta}")

    columnas = {
        columna: "VARCHAR"
        for columna in COLUMNAS_ESPERADAS["facturas.csv"].split(",")
    }

    with duckdb.connect(":memory:") as conexion:
        conexion.read_csv(
            str(ruta),
            header=True,
            delimiter=",",
            columns=columnas,
            na_values="",
            strict_mode=True,
            ignore_errors=False,
        ).create_view("facturas")

        preparar_perfil(conexion, FECHA_CORTE)

        print("PERFIL POR FECHA")

        for campo in CAMPOS_FECHA:
            resultado = conexion.execute(
                f"""
                SELECT
                    COUNT(*),

                    COUNT(*) FILTER (
                        WHERE NULLIF(TRIM({campo}), '') IS NULL
                    ),

                    COUNT(*) FILTER (
                        WHERE NULLIF(TRIM({campo}), '') IS NOT NULL
                          AND {campo}_validada IS NULL
                    ),

                    COUNT(*) FILTER (
                        WHERE {campo}_validada > ?
                    ),

                    MIN({campo}_validada),
                    MAX({campo}_validada)

                FROM perfil_facturas
                """,
                [FECHA_CORTE],
            ).fetchall()[0]

            total, vacias, invalidas, futuras, minima, maxima = resultado

            print(f"\n{campo}")
            print(f"  Total: {total}")
            print(f"  Vacias: {vacias}")
            print(f"  Invalidas: {invalidas}")
            print(f"  Posteriores al corte: {futuras}")
            print(f"  Minima: {minima}")
            print(f"  Maxima: {maxima}")

        situaciones = conexion.execute(
            """
            SELECT situacion_temporal, COUNT(*)
            FROM perfil_facturas
            GROUP BY situacion_temporal
            ORDER BY situacion_temporal
            """
        ).fetchall()

        print("\nCONDICION TEMPORAL CONJUNTA")

        for situacion, cantidad in situaciones:
            print(f"  {situacion}: {cantidad}")

        controles = conexion.execute(
            """
            SELECT
                COUNT(*) FILTER (
                    WHERE fecha_carga_sistema_validada
                        < fecha_registro_validada
                ),

                COUNT(*) FILTER (
                    WHERE fecha_registro_validada
                        < fecha_documento_validada
                ),

                COUNT(*) FILTER (
                    WHERE fecha_carga_sistema_validada
                        < fecha_documento_validada
                ),

                COUNT(*) FILTER (
                    WHERE estado_observado IS NULL
                ),

                COUNT(*) FILTER (
                    WHERE estado_observado NOT IN (
                        'REGISTRADA', 'PAGADA', 'ANULADA'
                    )
                ),

                COUNT(*) FILTER (
                    WHERE moneda_normalizada IS NULL
                ),

                COUNT(*) FILTER (
                    WHERE moneda_normalizada NOT IN ('COP', 'USD', 'EUR')
                )

            FROM perfil_facturas
            """
        ).fetchall()[0]

        etiquetas = [
            "Carga anterior al registro",
            "Registro anterior al documento",
            "Carga anterior al documento",
            "Estados vacios",
            "Estados distintos de los observados inicialmente",
            "Monedas vacias",
            "Monedas fuera de COP, USD y EUR",
        ]

        print("\nCONTROLES ADICIONALES")

        for etiqueta, valor in zip(etiquetas, controles):
            print(f"  {etiqueta}: {valor}")

        distribucion = conexion.execute(
            """
            SELECT estado_factura, moneda, COUNT(*)
            FROM perfil_facturas
            GROUP BY estado_factura, moneda
            ORDER BY estado_factura, moneda
            """
        ).fetchall()

        print("\nESTADO Y MONEDA ORIGINALES")

        for estado, moneda, cantidad in distribucion:
            print(f"  {estado!r} | {moneda!r}: {cantidad}")

    print("\nNo se excluyeron facturas ni se sumaron importes.")
    print("Originales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()