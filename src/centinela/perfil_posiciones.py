"""Valida fechas previstas y valores antes de construir prioridades."""

from pathlib import Path

import duckdb

from calidad_ordenes import FECHA_CORTE
from claves_ordenes import resumir_claves
from claves_posiciones import resumir_posiciones
from inspeccionar import COLUMNAS_ESPERADAS


NUMERICOS = {
    "cantidad_pedida": ("cantidad_pedida_validada", 6),
    "valor_unitario": ("valor_unitario_validado", 2),
    "valor_posicion": ("valor_posicion_validado", 2),
}

FECHAS = (
    "fecha_orden",
    "fecha_entrega_prevista",
)


def perfilar_posiciones(conexion, fecha_corte):
    """Conserva posiciones únicas y añade fechas y valores interpretables."""
    ordenes = resumir_claves(conexion)

    if ordenes[1] or ordenes[4]:
        raise ValueError("Hay claves de orden vacias o repetidas.")

    posiciones = resumir_posiciones(conexion)

    if any(posiciones[i] for i in [1, 2, 3, 7]):
        raise ValueError(
            f"Hay claves de posicion sin resolver: {posiciones}"
        )

    conversiones = []

    for campo, (alias, escala) in NUMERICOS.items():
        patron = rf"[+-]?[0-9]+([.][0-9]{{1,{escala}}})?"

        conversiones.append(
            f"""
            CASE
                WHEN REGEXP_FULL_MATCH(TRIM({campo}), '{patron}')
                THEN TRY_CAST(TRIM({campo}) AS DECIMAL(38, {escala}))
            END AS {alias}
            """
        )

    for campo in FECHAS:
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
        CREATE OR REPLACE TEMP TABLE perfil_posiciones AS
        WITH originales AS (
            SELECT
                p.*,
                o.id_orden IS NOT NULL AS tiene_cabecera,
                o.fecha_orden,
                o.moneda,
                o.estado_orden AS estado_orden_observado

            FROM (
                SELECT DISTINCT *
                FROM posiciones_clave
            ) AS p

            LEFT JOIN ordenes_compra AS o
                ON p.orden_clave = TRIM(o.id_orden)
        ),
        validadas AS (
            SELECT
                *,
                {expresiones}
            FROM originales
        )
        SELECT
            *,

            CASE
                WHEN fecha_orden_validada <= ?
                THEN DATE_DIFF('day', fecha_orden_validada, ?)
            END AS antiguedad_orden_dias,

            DATE_DIFF(
                'day', fecha_entrega_prevista_validada, ?
            ) AS dias_desde_entrega_prevista,

            valor_posicion_validado
                - ROUND(
                    cantidad_pedida_validada * valor_unitario_validado,
                    2
                ) AS diferencia_valor_posicion

        FROM validadas
        """,
        [fecha_corte, fecha_corte, fecha_corte],
    )

    filas, claves = conexion.execute(
        """
        SELECT
            COUNT(*),
            COUNT(DISTINCT ROW(orden_clave, posicion_clave))
        FROM perfil_posiciones
        """
    ).fetchall()[0]

    if filas != posiciones[4] or claves != filas:
        raise ValueError("Se altero la cardinalidad o unicidad de posiciones.")

    campos = COLUMNAS_ESPERADAS["posiciones_orden.csv"]

    diferencias = conexion.execute(
        f"""
        SELECT COUNT(*)
        FROM (
            SELECT DISTINCT {campos}
            FROM posiciones_orden

            EXCEPT ALL

            SELECT {campos}
            FROM perfil_posiciones
        ) AS cambios
        """
    ).fetchall()[0][0]

    if diferencias:
        raise ValueError("Se alteraron datos originales de posiciones.")

    return filas


def comprobar_perfil():
    """Prueba fechas futuras, fechas inválidas y diferencias monetarias."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE ordenes_compra AS
            SELECT
                id_orden,
                fecha_orden,
                moneda,
                'ABIERTA' AS estado_orden
            FROM (
                VALUES
                    ('OC1', '2026-11-01', 'COP'),
                    ('OC2', '2026-13-05', 'USD'),
                    ('OC3', '2026-12-01', 'EUR')
            ) AS ejemplo(id_orden, fecha_orden, moneda)
            """
        )

        conexion.execute(
            """
            CREATE TABLE posiciones_orden AS
            SELECT
                *,
                '520100' AS cuenta_contable,
                'CC1' AS centro_costo
            FROM (
                VALUES
                    ('OC1', '10', '3', '10.25', '30.75', '2026-11-10'),
                    ('OC1', '10', '3', '10.25', '30.75', '2026-11-10'),
                    ('OC1', '20', '2', '5', '10', '2026-12-05'),
                    ('OC1', '30', '2', '5', '12', NULL),
                    ('OC2', '10', '2', '-5', '10', '2026-13-05'),
                    ('OC3', '10', '1', 'abc', '1', '2026-11-20')
            ) AS ejemplo(
                id_orden,
                posicion,
                cantidad_pedida,
                valor_unitario,
                valor_posicion,
                fecha_entrega_prevista
            )
            """
        )

        assert perfilar_posiciones(conexion, FECHA_CORTE) == 5

        resultado = conexion.execute(
            """
            SELECT
                orden_clave,
                posicion_clave,
                antiguedad_orden_dias,
                dias_desde_entrega_prevista,
                diferencia_valor_posicion
            FROM perfil_posiciones
            ORDER BY orden_clave, posicion_clave
            """
        ).fetchall()

        assert resultado == [
            ("OC1", 10, 29, 20, 0),
            ("OC1", 20, 29, -5, 0),
            ("OC1", 30, 29, None, 2),
            ("OC2", 10, None, None, 20),
            ("OC3", 10, None, 10, None),
        ]


def main():
    comprobar_perfil()
    print("Autoprueba del perfil de posiciones: OK")
    print(f"Fecha de corte: {FECHA_CORTE}\n")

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

        filas = perfilar_posiciones(conexion, FECHA_CORTE)

        print(f"Posiciones unicas perfiladas: {filas}")
        print("Cardinalidad, unicidad y conservacion: OK")

        for campo in FECHAS:
            resultado = conexion.execute(
                f"""
                SELECT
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
                FROM perfil_posiciones
                """,
                [FECHA_CORTE],
            ).fetchall()[0]

            vacias, invalidas, futuras, minima, maxima = resultado

            print(f"\n{campo}")
            print(f"  Vacias: {vacias}")
            print(f"  Invalidas: {invalidas}")
            print(f"  Posteriores al corte: {futuras}")
            print(f"  Minima: {minima}")
            print(f"  Maxima: {maxima}")

        for campo, (alias, escala) in NUMERICOS.items():
            resultado = conexion.execute(
                f"""
                SELECT
                    COUNT(*) FILTER (
                        WHERE NULLIF(TRIM({campo}), '') IS NULL
                    ),
                    COUNT(*) FILTER (
                        WHERE NULLIF(TRIM({campo}), '') IS NOT NULL
                          AND {alias} IS NULL
                    ),
                    COUNT(*) FILTER (WHERE {alias} < 0),
                    COUNT(*) FILTER (WHERE {alias} = 0)
                FROM perfil_posiciones
                """
            ).fetchall()[0]

            vacios, incompatibles, negativos, ceros = resultado

            print(f"\n{campo}: DECIMAL(38,{escala})")
            print(f"  Vacios: {vacios}")
            print(f"  No compatibles: {incompatibles}")
            print(f"  Negativos: {negativos}")
            print(f"  Ceros: {ceros}")

        controles = conexion.execute(
            """
            SELECT
                COUNT(*) FILTER (WHERE NOT tiene_cabecera),

                COUNT(*) FILTER (
                    WHERE fecha_entrega_prevista_validada
                        < fecha_orden_validada
                ),

                COUNT(*) FILTER (
                    WHERE diferencia_valor_posicion <> 0
                ),

                MIN(antiguedad_orden_dias),
                MAX(antiguedad_orden_dias)

            FROM perfil_posiciones
            """
        ).fetchall()[0]

        print("\nCONTROLES ADICIONALES")
        print(f"Posiciones sin cabecera: {controles[0]}")
        print(f"Entrega prevista anterior a la orden: {controles[1]}")
        print(f"Diferencias entre valor declarado y calculado: {controles[2]}")
        print(f"Antiguedad minima de orden, dias: {controles[3]}")
        print(f"Antiguedad maxima de orden, dias: {controles[4]}")

        rangos = conexion.execute(
            """
            SELECT
                moneda,
                COUNT(*),
                MIN(valor_posicion_validado),
                MAX(valor_posicion_validado)
            FROM perfil_posiciones
            WHERE fecha_orden_validada <= ?
                AND cantidad_pedida_validada > 0
                AND valor_unitario_validado > 0
                AND valor_posicion_validado > 0
                AND diferencia_valor_posicion = 0
            GROUP BY moneda
            ORDER BY moneda
            """,
            [FECHA_CORTE],
        ).fetchall()

        print("\nRANGOS DECLARADOS CONSISTENTES, TODOS LOS ESTADOS")

        for moneda, cantidad, minimo, maximo in rangos:
            print(
                f"  {moneda}: posiciones={cantidad}, "
                f"minimo={minimo}, maximo={maximo}"
            )

    print("\nNo se calcularon puntajes ni importes de provision.")
    print("Originales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()