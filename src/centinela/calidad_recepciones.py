"""Comprueba identificadores y referencias de recepciones."""

from pathlib import Path

import duckdb

from claves_posiciones import resumir_posiciones
from inspeccionar import COLUMNAS_ESPERADAS


def resumir_recepciones(conexion):
    """Conserva originales y crea claves de diagnóstico."""
    conexion.execute(
        """
        CREATE OR REPLACE TEMP VIEW recepciones_clave AS
        SELECT
            *,
            NULLIF(TRIM(id_recepcion), '') AS recepcion_clave,
            NULLIF(TRIM(id_orden), '') AS orden_clave,
            NULLIF(TRIM(posicion), '') AS posicion_texto,

            CASE
                WHEN REGEXP_FULL_MATCH(
                    TRIM(posicion), '[0-9]+([.]0+)?'
                )
                AND TRY_CAST(TRIM(posicion) AS BIGINT) > 0
                THEN TRY_CAST(TRIM(posicion) AS BIGINT)
            END AS posicion_clave

        FROM recepciones
        """
    )

    conexion.execute(
        """
        CREATE OR REPLACE TEMP VIEW grupos_recepcion AS
        SELECT
            recepcion_clave,
            COUNT(*) AS filas,
            COUNT(DISTINCT ROW(
                id_recepcion,
                id_orden,
                posicion,
                fecha_recepcion,
                cantidad_recibida,
                usuario_recepcion,
                estado_recepcion
            )) AS variantes_originales
        FROM recepciones_clave
        WHERE recepcion_clave IS NOT NULL
        GROUP BY recepcion_clave
        """
    )

    return conexion.execute(
        """
        SELECT
            COUNT(*) AS total,

            COUNT(*) FILTER (
                WHERE recepcion_clave IS NULL
            ) AS identificadores_vacios,

            COUNT(*) FILTER (
                WHERE id_recepcion <> TRIM(id_recepcion)
            ) AS identificadores_con_espacios,

            (
                SELECT COUNT(*)
                FROM grupos_recepcion
                WHERE filas > 1
            ) AS identificadores_repetidos,

            (
                SELECT COALESCE(SUM(filas - 1), 0)
                FROM grupos_recepcion
            ) AS repeticiones_adicionales,

            (
                SELECT COUNT(*)
                FROM grupos_recepcion
                WHERE variantes_originales > 1
            ) AS identificadores_con_variantes,

            COUNT(*) FILTER (
                WHERE orden_clave IS NULL
                   OR posicion_texto IS NULL
            ) AS referencias_incompletas,

            COUNT(*) FILTER (
                WHERE posicion_texto IS NOT NULL
                  AND posicion_clave IS NULL
            ) AS posiciones_invalidas,

            COUNT(*) FILTER (
                WHERE orden_clave IS NOT NULL
                  AND posicion_clave IS NOT NULL
                  AND NOT EXISTS (
                      SELECT 1
                      FROM grupos_posicion AS p
                      WHERE p.orden_clave = r.orden_clave
                        AND p.posicion_clave = r.posicion_clave
                  )
            ) AS referencias_sin_posicion

        FROM recepciones_clave AS r
        """
    ).fetchall()[0]


def comprobar_recepciones():
    """Prueba duplicados, variantes y referencias problemáticas."""
    with duckdb.connect(":memory:") as conexion:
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
            CREATE TABLE recepciones AS
            SELECT
                id_recepcion,
                id_orden,
                posicion,
                cantidad_recibida,
                '2026-11-01' AS fecha_recepcion,
                'U1' AS usuario_recepcion,
                'REGISTRADA' AS estado_recepcion
            FROM (
                VALUES
                    ('R1', 'OC1', '10', '5'),
                    ('R1', 'OC1', '10', '5'),
                    ('R2', 'OC1', '20', '2'),
                    ('R2', 'OC1', '20', '3'),
                    ('R3', 'OC1', '10.5', '1'),
                    (NULL, 'OC9', '10', '1'),
                    (' R4 ', 'OC1', '', '1'),
                    ('R5', '', '10', '1')
            ) AS ejemplo(
                id_recepcion,
                id_orden,
                posicion,
                cantidad_recibida
            )
            """
        )

        assert resumir_recepciones(conexion) == (
            8,  # Filas originales.
            1,  # Identificador vacío.
            1,  # Identificador con espacios.
            2,  # R1 y R2 están repetidos.
            2,  # Una aparición adicional de cada uno.
            1,  # R2 tiene cantidades diferentes.
            2,  # Falta posición en R4 y orden en R5.
            1,  # 10.5 no es una posición entera.
            1,  # OC9/10 no existe.
        )


def main():
    comprobar_recepciones()
    print("Autoprueba de recepciones: OK")

    proyecto = Path(__file__).resolve().parents[2]
    carpeta_datos = proyecto.parent / "datos"

    with duckdb.connect(":memory:") as conexion:
        for nombre in [
            "posiciones_orden.csv",
            "recepciones.csv",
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

        resumir_posiciones(conexion)
        resultado = resumir_recepciones(conexion)

        etiquetas = [
            "Filas de recepcion",
            "Identificadores vacios",
            "Identificadores con espacios",
            "Identificadores repetidos",
            "Repeticiones adicionales de identificador",
            "Identificadores con variantes originales",
            "Referencias incompletas",
            "Posiciones invalidas",
            "Referencias validas sin posicion correspondiente",
        ]

        for etiqueta, valor in zip(etiquetas, resultado):
            print(f"{etiqueta}: {valor}")

        ejemplos = conexion.execute(
            """
            SELECT recepcion_clave, filas, variantes_originales
            FROM grupos_recepcion
            WHERE filas > 1
            ORDER BY recepcion_clave
            LIMIT 10
            """
        ).fetchall()

        print("\nIdentificadores repetidos, maximo 10:")

        for identificador, filas, variantes in ejemplos:
            print(
                f"  {identificador}: "
                f"{filas} filas, {variantes} variantes"
            )

    print("\nNo se modificaron ni eliminaron registros.")


if __name__ == "__main__":
    main()