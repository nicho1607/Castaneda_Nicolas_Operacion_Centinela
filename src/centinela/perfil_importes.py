"""Valida importes y cantidades originales sin sumarlos."""

from pathlib import Path

import duckdb

from inspeccionar import COLUMNAS_ESPERADAS


ESPECIFICACIONES = {
    "valor_factura": ("facturas", 2),
    "valor_linea": ("detalle_facturas", 2),
    "cantidad_facturada": ("detalle_facturas", 6),
}


def perfilar_numero(conexion, campo):
    """Cuenta vacíos, incompatibles, negativos, ceros y espacios."""
    tabla, escala = ESPECIFICACIONES[campo]

    patron = rf"[+-]?[0-9]+([.][0-9]{{1,{escala}}})?"

    return conexion.execute(
        f"""
        WITH valores AS (
            SELECT
                {campo} AS texto_original,
                NULLIF(TRIM({campo}), '') AS texto,

                CASE
                    WHEN REGEXP_FULL_MATCH(TRIM({campo}), '{patron}')
                    THEN TRY_CAST(
                        TRIM({campo}) AS DECIMAL(38, {escala})
                    )
                END AS numero

            FROM {tabla}
        )
        SELECT
            COUNT(*) AS total,

            COUNT(*) FILTER (
                WHERE texto IS NULL
            ) AS vacios,

            COUNT(*) FILTER (
                WHERE texto IS NOT NULL
                  AND numero IS NULL
            ) AS incompatibles,

            COUNT(*) FILTER (
                WHERE numero < 0
            ) AS negativos,

            COUNT(*) FILTER (
                WHERE numero = 0
            ) AS ceros,

            COUNT(*) FILTER (
                WHERE texto_original <> TRIM(texto_original)
            ) AS con_espacios

        FROM valores
        """
    ).fetchall()[0]


def comprobar_numeros():
    """Prueba valores válidos, vacíos y precisión no admitida."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE facturas AS
            SELECT *
            FROM (
                VALUES
                    ('100'),
                    ('-10'),
                    ('0'),
                    ('abc'),
                    (NULL),
                    ('1.001')
            ) AS ejemplo(valor_factura)
            """
        )

        conexion.execute(
            """
            CREATE TABLE detalle_facturas AS
            SELECT *
            FROM (
                VALUES
                    (' 60 ', '1.25'),
                    ('40', '-2'),
                    ('0', '0'),
                    ('abc', 'bad'),
                    (NULL, NULL),
                    ('1.001', '1.0000001')
            ) AS ejemplo(valor_linea, cantidad_facturada)
            """
        )

        assert perfilar_numero(conexion, "valor_factura") == (
            6,  # Registros.
            1,  # Vacío.
            2,  # Texto y exceso de decimales.
            1,  # Negativo.
            1,  # Cero.
            0,  # Espacios.
        )

        assert perfilar_numero(conexion, "valor_linea") == (
            6,
            1,
            2,
            0,
            1,
            1,
        )

        assert perfilar_numero(conexion, "cantidad_facturada") == (
            6,
            1,
            2,
            1,
            1,
            0,
        )


def main():
    comprobar_numeros()
    print("Autoprueba de valores numericos: OK")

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

        hay_problemas = False

        for campo, (tabla, escala) in ESPECIFICACIONES.items():
            resultado = perfilar_numero(conexion, campo)

            total, vacios, incompatibles, negativos, ceros, espacios = resultado

            print(f"\n{tabla}.{campo}")
            print(f"  Precision propuesta: DECIMAL(38,{escala})")
            print(f"  Registros: {total}")
            print(f"  Vacios: {vacios}")
            print(f"  No compatibles: {incompatibles}")
            print(f"  Negativos: {negativos}")
            print(f"  Ceros: {ceros}")
            print(f"  Con espacios en extremos: {espacios}")

            if vacios or incompatibles:
                hay_problemas = True

        if hay_problemas:
            print("\nHay valores pendientes de resolver antes de sumar.")
        else:
            print("\nLos tres campos pueden convertirse sin redondear.")

    print("Negativos y ceros requieren interpretacion funcional.")
    print("No se eliminaron duplicados ni se sumaron valores.")
    print("Originales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()