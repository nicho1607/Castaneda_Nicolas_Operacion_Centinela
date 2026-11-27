"""Comprueba fecha de ordenes sin corregir ni excluir registros. """
from datetime import date
from pathlib import Path
import duckdb
from inspeccionar import COLUMNAS_ESPERADAS
FECHA_CORTE=date(2026,11,30)
def resumir_fechas(conexion, fecha_corte):
    """Cuenta fechas vacías, inválidas y posteriores al corte."""
    return conexion.execute(
        """
        WITH fechas AS (
            SELECT
                fecha_orden,
                TRY_CAST(fecha_orden AS DATE) AS fecha_validada
            FROM ordenes_compra
        )
        SELECT
            COUNT(*) AS total,
            COUNT(*) FILTER (
                WHERE fecha_orden IS NULL
                   OR TRIM(fecha_orden) = ''
            ) AS vacias,
            COUNT(*) FILTER (
                WHERE fecha_orden IS NOT NULL
                  AND TRIM(fecha_orden) <> ''
                  AND fecha_validada IS NULL
            ) AS invalidas,
            COUNT(*) FILTER (
                WHERE fecha_validada > ?
            ) AS posteriores,
            MIN(fecha_validada) AS primera_fecha,
            MAX(fecha_validada) AS ultima_fecha
        FROM fechas
        """,
        [fecha_corte],
    ).fetchall()[0]


def comprobar_fechas():
    """Prueba con una fecha válida, una imposible, una futura y un vacío."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE ordenes_compra AS
            SELECT *
            FROM (
                VALUES
                    ('2026-11-20'),
                    ('2026-13-05'),
                    ('2026-12-01'),
                    (NULL)
            ) AS ejemplo(fecha_orden)
            """
        )

        resultado = resumir_fechas(conexion, FECHA_CORTE)

        assert resultado == (
            4,
            1,
            1,
            1,
            date(2026, 11, 20),
            date(2026, 12, 1),
        )


def main():
    comprobar_fechas()
    print("Autoprueba de fechas: OK")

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

        resultado = resumir_fechas(conexion, FECHA_CORTE)

        etiquetas = [
            "Total de ordenes",
            "Fechas vacias",
            "Fechas invalidas",
            "Fechas posteriores al corte",
            "Primera fecha valida",
            "Ultima fecha valida",
        ]

        print(f"Fecha de corte propuesta: {FECHA_CORTE}\n")

        for etiqueta, valor in zip(etiquetas, resultado):
            print(f"{etiqueta}: {valor}")

        invalidas = conexion.execute(
            """
            SELECT id_orden, fecha_orden
            FROM ordenes_compra
            WHERE fecha_orden IS NOT NULL
                AND TRIM(fecha_orden) <> ''
                AND TRY_CAST(fecha_orden AS DATE) IS NULL
            ORDER BY id_orden
            LIMIT 10
            """
        ).fetchall()

        print("\nEjemplos de fechas invalidas, maximo 10:")

        for id_orden, fecha_original in invalidas:
            print(f"  {id_orden}: {fecha_original}")

    print("\nNo se corrigieron ni eliminaron registros.")


if __name__ == "__main__":
    main()