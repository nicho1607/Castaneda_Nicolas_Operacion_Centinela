"""Comprueba la clave compuesta de las posiciones de orden."""

from pathlib import Path

import duckdb

from inspeccionar import COLUMNAS_ESPERADAS


def resumir_posiciones(conexion):
    """Valida claves y cuenta repeticiones sin eliminar registros."""
    conexion.execute(
        """
        CREATE OR REPLACE TEMP VIEW posiciones_clave AS
        WITH originales AS (
            SELECT
                *,
                NULLIF(TRIM(id_orden), '') AS orden_clave,
                NULLIF(TRIM(posicion), '') AS posicion_texto
            FROM posiciones_orden
        )
        SELECT
            *,
            CASE
                WHEN REGEXP_FULL_MATCH(
                    posicion_texto, '[0-9]+([.]0+)?'
                )
                AND TRY_CAST(posicion_texto AS BIGINT) > 0
                THEN TRY_CAST(posicion_texto AS BIGINT)
            END AS posicion_clave
        FROM originales
        """
    )

    conexion.execute(
        """
        CREATE OR REPLACE TEMP VIEW grupos_posicion AS
        SELECT
            orden_clave,
            posicion_clave,
            COUNT(*) AS filas,
            COUNT(DISTINCT ROW(
                cuenta_contable,
                cantidad_pedida,
                valor_unitario,
                valor_posicion,
                centro_costo,
                fecha_entrega_prevista
            )) AS variantes_contenido
        FROM posiciones_clave
        WHERE orden_clave IS NOT NULL
          AND posicion_clave IS NOT NULL
        GROUP BY orden_clave, posicion_clave
        """
    )

    return conexion.execute(
        """
        SELECT
            COUNT(*) AS total,

            COUNT(*) FILTER (
                WHERE orden_clave IS NULL
            ) AS orden_vacia,

            COUNT(*) FILTER (
                WHERE posicion_texto IS NULL
            ) AS posicion_vacia,

            COUNT(*) FILTER (
                WHERE posicion_texto IS NOT NULL
                  AND posicion_clave IS NULL
            ) AS posicion_invalida,

            (
                SELECT COUNT(*)
                FROM grupos_posicion
            ) AS claves_distintas,

            (
                SELECT COUNT(*)
                FROM grupos_posicion
                WHERE filas > 1
            ) AS claves_repetidas,

            (
                SELECT COALESCE(SUM(filas - 1), 0)
                FROM grupos_posicion
            ) AS repeticiones_adicionales,

            (
                SELECT COUNT(*)
                FROM grupos_posicion
                WHERE variantes_contenido > 1
            ) AS claves_con_variantes

        FROM posiciones_clave
        """
    ).fetchall()[0]


def comprobar_posiciones():
    """Prueba duplicados, normalización y claves inválidas."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE posiciones_orden AS
            SELECT
                id_orden,
                posicion,
                valor_posicion,
                '510100' AS cuenta_contable,
                '1' AS cantidad_pedida,
                '100' AS valor_unitario,
                'CC1' AS centro_costo,
                '2026-11-01' AS fecha_entrega_prevista
            FROM (
                VALUES
                    ('OC1', '10', '100'),
                    ('OC1', '10', '100'),
                    (' OC1 ', '10.0', '100'),
                    ('OC1', '10', '200'),
                    ('OC1', '20', '100'),
                    ('OC2', '10.5', '100'),
                    (NULL, '10', '100'),
                    ('OC3', NULL, '100')
            ) AS ejemplo(id_orden, posicion, valor_posicion)
            """
        )

        assert resumir_posiciones(conexion) == (
            8,  # Filas originales.
            1,  # Orden vacía.
            1,  # Posición vacía.
            1,  # Posición fraccionaria.
            2,  # Claves válidas: OC1/10 y OC1/20.
            1,  # Una clave aparece varias veces.
            3,  # Cuatro filas en OC1/10: tres adicionales.
            1,  # OC1/10 tiene dos valores diferentes.
        )


def main():
    comprobar_posiciones()
    print("Autoprueba de posiciones: OK")

    proyecto = Path(__file__).resolve().parents[2]
    ruta = proyecto.parent / "datos" / "posiciones_orden.csv"

    if not ruta.is_file():
        raise FileNotFoundError(f"No existe: {ruta}")

    columnas = {
        columna: "VARCHAR"
        for columna in COLUMNAS_ESPERADAS[
            "posiciones_orden.csv"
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
        ).create_view("posiciones_orden")

        resultado = resumir_posiciones(conexion)

        etiquetas = [
            "Filas originales",
            "Filas con orden vacia",
            "Filas con posicion vacia",
            "Filas con posicion invalida",
            "Claves compuestas validas distintas",
            "Claves compuestas repetidas",
            "Repeticiones adicionales de clave",
            "Claves con variantes de contenido",
        ]

        for etiqueta, valor in zip(etiquetas, resultado):
            print(f"{etiqueta}: {valor}")

        ejemplos = conexion.execute(
            """
            SELECT
                orden_clave,
                posicion_clave,
                filas,
                variantes_contenido
            FROM grupos_posicion
            WHERE filas > 1
            ORDER BY orden_clave, posicion_clave
            LIMIT 10
            """
        ).fetchall()

        print("\nClaves repetidas, maximo 10 ejemplos:")

        for orden, posicion, filas, variantes in ejemplos:
            print(
                f"  {orden} / {posicion}: "
                f"{filas} filas, {variantes} variantes"
            )

    print("\nNo se modificaron ni eliminaron registros.")


if __name__ == "__main__":
    main()