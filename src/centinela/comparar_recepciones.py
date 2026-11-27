"""Compara posiciones con recepciones al corte sin multiplicar filas."""

from pathlib import Path

import duckdb

from agregar_recepciones import agregar_recepciones
from calidad_ordenes import FECHA_CORTE
from claves_posiciones import resumir_posiciones
from inspeccionar import COLUMNAS_ESPERADAS


def comparar_recepciones(conexion, fecha_corte):
    """Prepara posiciones únicas, agrega recepciones y comprueba el cruce."""
    resumen = resumir_posiciones(conexion)

    if any(resumen[i] for i in [1, 2, 3, 7]):
        raise ValueError(
            f"Hay claves de posicion sin resolver: {resumen}"
        )

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE posiciones_base AS
        SELECT
            *,
            CASE
                WHEN REGEXP_FULL_MATCH(
                    TRIM(cantidad_pedida),
                    '[+-]?[0-9]+([.][0-9]{1,6})?'
                )
                THEN TRY_CAST(cantidad_pedida AS DECIMAL(38, 6))
            END AS cantidad_pedida_validada
        FROM (
            SELECT DISTINCT *
            FROM posiciones_clave
        ) AS sin_copias
        """
    )

    base = conexion.execute(
        "SELECT COUNT(*) FROM posiciones_base"
    ).fetchall()[0][0]

    if base != resumen[4]:
        raise ValueError(
            "Persisten varias filas para una clave normalizada. "
            "Revisar representaciones originales antes de continuar."
        )

    cantidades_problematicas = conexion.execute(
        """
        SELECT COUNT(*)
        FROM posiciones_base
        WHERE cantidad_pedida_validada IS NULL
           OR cantidad_pedida_validada <= 0
        """
    ).fetchall()[0][0]

    if cantidades_problematicas:
        raise ValueError(
            "Hay cantidades pedidas vacias, no compatibles "
            "o no positivas. Revisarlas antes de comparar."
        )

    agregar_recepciones(conexion, fecha_corte)

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE comparacion_recepciones AS
        SELECT
            p.*,
            r.id_orden IS NOT NULL AS tiene_recepcion,
            r.eventos_recepcion,
            r.cantidad_neta,
            r.eventos_negativos,
            r.primera_recepcion,
            r.ultima_recepcion,

            CASE
                WHEN r.eventos_negativos > 0 THEN NULL
                ELSE p.cantidad_pedida_validada
                    - COALESCE(r.cantidad_neta, 0)
            END AS diferencia_cantidad,

            CASE
                WHEN r.eventos_negativos > 0
                    THEN 'REVISAR_NEGATIVOS'
                WHEN r.id_orden IS NULL
                    THEN 'SIN_RECEPCION_AL_CORTE'
                WHEN r.cantidad_neta < p.cantidad_pedida_validada
                    THEN 'RECEPCION_PARCIAL'
                WHEN r.cantidad_neta = p.cantidad_pedida_validada
                    THEN 'CANTIDAD_COINCIDENTE'
                ELSE 'RECIBIDO_SUPERIOR_A_PEDIDO'
            END AS estado_comparacion

        FROM posiciones_base AS p
        LEFT JOIN recepciones_por_posicion AS r
            ON p.orden_clave = r.id_orden
           AND p.posicion_clave = r.posicion
        """
    )

    filas, claves = conexion.execute(
        """
        SELECT
            COUNT(*),
            COUNT(DISTINCT ROW(orden_clave, posicion_clave))
        FROM comparacion_recepciones
        """
    ).fetchall()[0]

    if filas != base or claves != base:
        raise ValueError(
            "El cruce altero el numero de posiciones "
            "o produjo claves repetidas."
        )

    campos = COLUMNAS_ESPERADAS["posiciones_orden.csv"]
    campos += ", orden_clave, posicion_clave, cantidad_pedida_validada"

    posiciones_alteradas = conexion.execute(
        f"""
        SELECT COUNT(*)
        FROM (
            SELECT {campos}
            FROM posiciones_base
            EXCEPT ALL
            SELECT {campos}
            FROM comparacion_recepciones
        ) AS diferencias
        """
    ).fetchall()[0][0]

    if posiciones_alteradas:
        raise ValueError(
            "El cruce perdio o altero datos de las posiciones."
        )

    recepciones_alteradas = conexion.execute(
        """
        SELECT COUNT(*)
        FROM (
            SELECT
                id_orden,
                posicion,
                eventos_recepcion,
                cantidad_neta,
                eventos_negativos,
                primera_recepcion,
                ultima_recepcion
            FROM recepciones_por_posicion

            EXCEPT ALL

            SELECT
                orden_clave,
                posicion_clave,
                eventos_recepcion,
                cantidad_neta,
                eventos_negativos,
                primera_recepcion,
                ultima_recepcion
            FROM comparacion_recepciones
            WHERE tiene_recepcion
        ) AS diferencias
        """
    ).fetchall()[0][0]

    if recepciones_alteradas:
        raise ValueError(
            "El cruce perdio o altero recepciones agregadas."
        )

    con_recepcion = conexion.execute(
        """
        SELECT COUNT(*)
        FROM comparacion_recepciones
        WHERE tiene_recepcion
        """
    ).fetchall()[0][0]

    return (
        resumen[0],
        base,
        filas,
        con_recepcion,
        filas - con_recepcion,
    )


def comprobar_comparacion():
    """Caso manual: duplicado, parcial, ausencia, exceso y negativo."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE posiciones_orden AS
            SELECT
                id_orden,
                posicion,
                cantidad_pedida,
                '520100' AS cuenta_contable,
                '1' AS valor_unitario,
                cantidad_pedida AS valor_posicion,
                'CC1' AS centro_costo,
                '2026-11-01' AS fecha_entrega_prevista
            FROM (
                VALUES
                    ('OC1', '10', '10'),
                    ('OC1', '10', '10'),
                    ('OC1', '20', '4'),
                    ('OC1', '30', '2'),
                    ('OC1', '40', '2'),
                    ('OC2', '10', '26')
            ) AS ejemplo(id_orden, posicion, cantidad_pedida)
            """
        )

        conexion.execute(
            """
            CREATE TABLE recepciones AS
            SELECT
                id_recepcion,
                id_orden,
                posicion,
                fecha_recepcion,
                cantidad_recibida,
                'U1' AS usuario_recepcion,
                'REGISTRADA' AS estado_recepcion
            FROM (
                VALUES
                    ('R1', 'OC1', '10', '2026-11-01', '3'),
                    ('R2', 'OC1', '10', '2026-11-02', '2'),
                    ('R2', 'OC1', '10', '2026-11-02', '2'),
                    ('R3', 'OC1', '30', '2026-11-03', '3'),
                    ('R4', 'OC2', '10', '2026-11-04', '-2'),
                    ('R5', 'OC1', '40', '2026-12-01', '2')
            ) AS ejemplo(
                id_recepcion,
                id_orden,
                posicion,
                fecha_recepcion,
                cantidad_recibida
            )
            """
        )

        assert comparar_recepciones(
            conexion, FECHA_CORTE
        ) == (6, 5, 5, 3, 2)

        resultado = conexion.execute(
            """
            SELECT
                orden_clave,
                posicion_clave,
                cantidad_neta,
                diferencia_cantidad,
                estado_comparacion
            FROM comparacion_recepciones
            ORDER BY orden_clave, posicion_clave
            """
        ).fetchall()

        assert resultado == [
            ("OC1", 10, 5, 5, "RECEPCION_PARCIAL"),
            ("OC1", 20, None, 4, "SIN_RECEPCION_AL_CORTE"),
            ("OC1", 30, 3, -1, "RECIBIDO_SUPERIOR_A_PEDIDO"),
            ("OC1", 40, None, 2, "SIN_RECEPCION_AL_CORTE"),
            ("OC2", 10, -2, None, "REVISAR_NEGATIVOS"),
        ]


def main():
    comprobar_comparacion()
    print("Autoprueba del LEFT JOIN: OK")
    print(f"Fecha de corte: {FECHA_CORTE}\n")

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

        resultado = comparar_recepciones(conexion, FECHA_CORTE)

        etiquetas = [
            "Filas originales de posiciones",
            "Posiciones sin copias exactas",
            "Filas despues del LEFT JOIN",
            "Posiciones con recepcion al corte",
            "Posiciones sin recepcion al corte",
        ]

        for etiqueta, valor in zip(etiquetas, resultado):
            print(f"{etiqueta}: {valor}")

        print("\nCardinalidad y unicidad del cruce: OK")
        print("Conservacion de datos y cantidades pedidas: OK")
        print("Conservacion de recepciones por posicion: OK")

        estados = conexion.execute(
            """
            SELECT estado_comparacion, COUNT(*) AS posiciones
            FROM comparacion_recepciones
            GROUP BY estado_comparacion
            ORDER BY estado_comparacion
            """
        ).fetchall()

        print("\nComparacion descriptiva:")

        for estado, posiciones in estados:
            print(f"  {estado}: {posiciones}")

    print("\nOriginales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()