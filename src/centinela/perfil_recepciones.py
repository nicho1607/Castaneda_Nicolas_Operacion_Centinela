"""Perfila fechas, estados y cantidades sin modificar recepciones."""

from pathlib import Path

import duckdb

from calidad_ordenes import FECHA_CORTE
from inspeccionar import COLUMNAS_ESPERADAS


def resumir_perfil(conexion, fecha_corte):
    """Convierte en columnas auxiliares y cuenta problemas."""
    conexion.execute(
        """
        CREATE OR REPLACE TEMP VIEW perfil_recepciones AS
        WITH textos AS (
            SELECT
                *,
                NULLIF(TRIM(fecha_recepcion), '') AS fecha_texto,
                NULLIF(TRIM(cantidad_recibida), '') AS cantidad_texto,
                NULLIF(TRIM(estado_recepcion), '') AS estado_texto
            FROM recepciones
        )
        SELECT
            *,
            CASE
                WHEN REGEXP_FULL_MATCH(
                    fecha_texto, '[0-9]{4}-[0-9]{2}-[0-9]{2}'
                )
                THEN TRY_CAST(fecha_texto AS DATE)
            END AS fecha_validada,

            CASE
                WHEN REGEXP_FULL_MATCH(
                    cantidad_texto, '[+-]?[0-9]+([.][0-9]{1,6})?'
                )
                THEN TRY_CAST(cantidad_texto AS DECIMAL(38, 6))
            END AS cantidad_validada

        FROM textos
        """
    )

    return conexion.execute(
        """
        SELECT
            COUNT(*) AS total,

            COUNT(*) FILTER (
                WHERE fecha_texto IS NULL
            ) AS fechas_vacias,

            COUNT(*) FILTER (
                WHERE fecha_texto IS NOT NULL
                  AND fecha_validada IS NULL
            ) AS fechas_invalidas,

            COUNT(*) FILTER (
                WHERE fecha_validada > ?
            ) AS fechas_posteriores,

            COUNT(*) FILTER (
                WHERE cantidad_texto IS NULL
            ) AS cantidades_vacias,

            COUNT(*) FILTER (
                WHERE cantidad_texto IS NOT NULL
                  AND cantidad_validada IS NULL
            ) AS cantidades_no_compatibles,

            COUNT(*) FILTER (
                WHERE cantidad_validada < 0
            ) AS cantidades_negativas,

            COUNT(*) FILTER (
                WHERE cantidad_validada = 0
            ) AS cantidades_cero,

            COUNT(*) FILTER (
                WHERE estado_texto IS NULL
            ) AS estados_vacios,

            COUNT(*) FILTER (
                WHERE estado_texto <> 'REGISTRADA'
            ) AS otros_estados,

            COUNT(*) FILTER (
                WHERE estado_recepcion <> TRIM(estado_recepcion)
            ) AS estados_con_espacios

        FROM perfil_recepciones
        """,
        [fecha_corte],
    ).fetchall()[0]


def comprobar_perfil():
    """Comprueba fechas futuras, valores inválidos y precisión."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE recepciones AS
            SELECT *
            FROM (
                VALUES
                    ('2026-11-01', '2.5', 'REGISTRADA'),
                    ('2026-12-01', '-1', 'REGISTRADA'),
                    ('2026-13-05', '0', 'ANULADA'),
                    (NULL, 'abc', NULL),
                    ('2026-11-01', '1.0000001', 'REGISTRADA'),
                    ('2026-11-01', NULL, ' REGISTRADA ')
            ) AS ejemplo(
                fecha_recepcion,
                cantidad_recibida,
                estado_recepcion
            )
            """
        )

        assert resumir_perfil(conexion, FECHA_CORTE) == (
            6,  # Filas totales.
            1,  # Fecha vacía.
            1,  # Fecha imposible.
            1,  # Fecha posterior al corte.
            1,  # Cantidad vacía.
            2,  # Texto y cantidad con más de seis decimales.
            1,  # Cantidad negativa.
            1,  # Cantidad cero.
            1,  # Estado vacío.
            1,  # Estado distinto de REGISTRADA.
            1,  # Estado con espacios.
        )


def main():
    comprobar_perfil()
    print("Autoprueba del perfil: OK")
    print(f"Fecha de corte: {FECHA_CORTE}\n")

    proyecto = Path(__file__).resolve().parents[2]
    ruta = proyecto.parent / "datos" / "recepciones.csv"

    if not ruta.is_file():
        raise FileNotFoundError(f"No existe: {ruta}")

    columnas = {
        columna: "VARCHAR"
        for columna in COLUMNAS_ESPERADAS[
            "recepciones.csv"
        ].split(",")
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
        ).create_view("recepciones")

        resultado = resumir_perfil(conexion, FECHA_CORTE)

        etiquetas = [
            "Filas originales",
            "Fechas vacias",
            "Fechas invalidas",
            "Fechas posteriores al corte",
            "Cantidades vacias",
            "Cantidades no compatibles con DECIMAL(38,6)",
            "Cantidades negativas",
            "Cantidades cero",
            "Estados vacios",
            "Estados distintos de REGISTRADA",
            "Estados con espacios",
        ]

        for etiqueta, valor in zip(etiquetas, resultado):
            print(f"{etiqueta}: {valor}")

        fechas = conexion.execute(
            """
            SELECT MIN(fecha_validada), MAX(fecha_validada)
            FROM perfil_recepciones
            """
        ).fetchall()[0]

        print(f"\nPrimera fecha valida: {fechas[0]}")
        print(f"Ultima fecha valida: {fechas[1]}")

        estados = conexion.execute(
            """
            SELECT estado_recepcion, COUNT(*) AS filas
            FROM recepciones
            GROUP BY estado_recepcion
            ORDER BY estado_recepcion
            """
        ).fetchall()

        print("\nEstados originales:")

        for estado, filas in estados:
            print(f"  {estado!r}: {filas}")

    print("\nNo se modificaron ni eliminaron registros.")


if __name__ == "__main__":
    main()