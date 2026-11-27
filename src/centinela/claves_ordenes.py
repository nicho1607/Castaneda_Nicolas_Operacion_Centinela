"""Revisa claves de cabecera y el efecto de recortar espacios."""
from pathlib import Path
import duckdb
from inspeccionar import COLUMNAS_ESPERADAS

def resumir_claves(conexion):
    """Conservar la clave original y compartir una versión recortada."""
    conexion.execute(
        """
        CREATE OR REPLACE TEMP VIEW claves_orden AS
        SELECT
            id_orden AS id_original,
            NULLIF(TRIM(id_orden),'')AS id_normalizada
        FROM ordenes_compra        
        """
    )
    return conexion.execute(
        """
        SELECT
            COUNT(*) AS total,

            COUNT(*) FILTER (
                WHERE id_normalizada IS NULL
            ) AS vacias,

            COUNT(*) FILTER (
                WHERE id_original <> TRIM(id_original)
            ) AS con_espacios,

            COUNT(id_normalizada)
                - COUNT(DISTINCT id_original) FILTER (
                    WHERE id_normalizada IS NOT NULL
                ) AS repeticiones_originales,

            COUNT(id_normalizada)
                - COUNT(DISTINCT id_normalizada)
                AS repeticiones_normalizadas,

            (
                SELECT COUNT(*)
                FROM (
                    SELECT id_normalizada
                    FROM claves_orden
                    WHERE id_normalizada IS NOT NULL
                    GROUP BY id_normalizada
                    HAVING COUNT(DISTINCT id_original) > 1
                ) AS grupos_en_colision
            ) AS colisiones

        FROM claves_orden
        """
    ).fetchall()[0]


def comprobar_claves():
    """Prueba vacíos, duplicados originales y colisión por espacios."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE ordenes_compra AS
            SELECT *
            FROM (
                VALUES
                    (NULL),
                    (''),
                    ('   '),
                    ('OC1'),
                    ('OC1'),
                    (' OC1 '),
                    ('OC2')
            ) AS ejemplo(id_orden)
            """
        )

        assert resumir_claves(conexion) == (
            7,  # Filas totales.
            3,  # NULL, texto vacío y solo espacios.
            2,  # Solo espacios y ' OC1 '.
            1,  # Una aparición adicional de 'OC1'.
            2,  # Tres filas se convierten en 'OC1'.
            1,  # Dos textos originales convergen en 'OC1'.
        )

        conservadas = conexion.execute(
            "SELECT COUNT(*) FROM ordenes_compra"
        ).fetchall()[0][0]

        assert conservadas == 7


def main():
    comprobar_claves()
    print("Autoprueba de claves: OK")

    proyecto = Path(__file__).resolve().parents[2]
    ruta = proyecto.parent / "datos" / "ordenes_compra.csv"

    if not ruta.is_file():
        raise FileNotFoundError(f"No existe: {ruta}")

    columnas = {
        columna: "VARCHAR"
        for columna in COLUMNAS_ESPERADAS[
            "ordenes_compra.csv"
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
        ).create_view("ordenes_compra")

        resultado = resumir_claves(conexion)

        etiquetas = [
            "Total de ordenes",
            "Claves vacias",
            "Claves con espacios en los extremos",
            "Repeticiones adicionales de clave original",
            "Repeticiones adicionales tras recortar",
            "Claves normalizadas con colision",
        ]

        for etiqueta, valor in zip(etiquetas, resultado):
            print(f"{etiqueta}: {valor}")

        ejemplos = conexion.execute(
            """
            SELECT id_original, id_normalizada
            FROM claves_orden
            WHERE id_original <> TRIM(id_original)
            ORDER BY id_original
            LIMIT 10
            """
        ).fetchall()

        print("\nEjemplos con espacios, maximo 10:")

        for original, normalizada in ejemplos:
            print(f"  Original: {original!r}")
            print(f"  Recortada: {normalizada!r}")

    print("\nNo se modificaron ni eliminaron registros.")


if __name__ == "__main__":
    main()