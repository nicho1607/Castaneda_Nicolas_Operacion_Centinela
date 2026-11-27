"""Comprueba la relación entre posiciones y cabeceras de orden."""

from pathlib import Path

import duckdb

from inspeccionar import COLUMNAS_ESPERADAS


def resumir_relacion(conexion):
    """Cuenta correspondencias sin multiplicar las posiciones."""
    return conexion.execute(
        """
        WITH correspondencias AS (
            SELECT
                p.id_orden,
                NULLIF(TRIM(p.id_orden), '') AS id_recortada,

                EXISTS (
                    SELECT 1
                    FROM ordenes_compra AS o
                    WHERE o.id_orden = p.id_orden
                ) AS coincide_original,

                EXISTS (
                    SELECT 1
                    FROM ordenes_compra AS o
                    WHERE NULLIF(TRIM(o.id_orden), '')
                        = NULLIF(TRIM(p.id_orden), '')
                ) AS coincide_recortada

            FROM posiciones_orden AS p
        )
        SELECT
            COUNT(*) AS total,

            COUNT(*) FILTER (
                WHERE id_recortada IS NULL
            ) AS claves_vacias,

            COUNT(*) FILTER (
                WHERE id_recortada IS NOT NULL
                  AND NOT coincide_original
            ) AS sin_orden_original,

            COUNT(*) FILTER (
                WHERE id_recortada IS NOT NULL
                  AND NOT coincide_recortada
            ) AS sin_orden_recortada,

            COUNT(*) FILTER (
                WHERE id_recortada IS NOT NULL
                  AND NOT coincide_original
                  AND coincide_recortada
            ) AS recuperadas

        FROM correspondencias
        """
    ).fetchall()[0]


def comprobar_relacion():
    """Prueba espacios, un huérfano, un vacío y posiciones repetidas."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE ordenes_compra AS
            SELECT *
            FROM (
                VALUES (' OC1'), ('OC2')
            ) AS ejemplo(id_orden)
            """
        )

        conexion.execute(
            """
            CREATE TABLE posiciones_orden AS
            SELECT *
            FROM (
                VALUES
                    ('OC1'),
                    ('OC1'),
                    ('OC2'),
                    ('OC9'),
                    (NULL)
            ) AS ejemplo(id_orden)
            """
        )

        assert resumir_relacion(conexion) == (
            5,  # Posiciones totales.
            1,  # Clave vacía.
            3,  # Dos OC1 y una OC9 sin coincidencia literal.
            1,  # OC9 sigue sin encontrar cabecera.
            2,  # Las dos OC1 encuentran cabecera al recortar.
        )


def main():
    comprobar_relacion()
    print("Autoprueba de relacion: OK")

    proyecto = Path(__file__).resolve().parents[2]
    carpeta_datos = proyecto.parent / "datos"

    with duckdb.connect(":memory:") as conexion:
        for nombre in [
            "ordenes_compra.csv",
            "posiciones_orden.csv",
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

        resultado = resumir_relacion(conexion)

        etiquetas = [
            "Posiciones totales",
            "Posiciones con clave de orden vacia",
            "Sin cabecera con clave original",
            "Sin cabecera tras recortar espacios",
            "Posiciones recuperadas al recortar",
        ]

        for etiqueta, valor in zip(etiquetas, resultado):
            print(f"{etiqueta}: {valor}")

        ejemplos = conexion.execute(
            """
            SELECT p.id_orden, COUNT(*) AS posiciones
            FROM posiciones_orden AS p
            WHERE NULLIF(TRIM(p.id_orden), '') IS NOT NULL
                AND NOT EXISTS (
                SELECT 1
                    FROM ordenes_compra AS o
                    WHERE o.id_orden = p.id_orden
                )
            GROUP BY p.id_orden
            ORDER BY p.id_orden
            LIMIT 10
            """
        ).fetchall()

        print("\nSin coincidencia original, maximo 10 claves:")

        for id_orden, cantidad in ejemplos:
            print(f"  {id_orden!r}: {cantidad} posiciones")

    print("\nNo se modificaron ni eliminaron registros.")


if __name__ == "__main__":
    main()