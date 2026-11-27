"""Agrega recepciones al corte y comprueba conservación."""

from pathlib import Path

import duckdb

from calidad_ordenes import FECHA_CORTE
from calidad_recepciones import resumir_recepciones
from claves_posiciones import resumir_posiciones
from inspeccionar import COLUMNAS_ESPERADAS
from perfil_recepciones import resumir_perfil


def agregar_recepciones(conexion, fecha_corte):
    """Requiere grupos_posicion preparado por resumir_posiciones."""
    claves = resumir_recepciones(conexion)
    perfil = resumir_perfil(conexion, fecha_corte)

    if any(claves[i] for i in [1, 5, 6, 7, 8]):
        raise ValueError(
            "Hay identificadores o referencias sin resolver. "
            f"Resumen de claves: {claves}"
        )

    if any(perfil[i] for i in [1, 2, 4, 5, 8, 9]):
        raise ValueError(
            "Hay fechas, cantidades o estados sin resolver. "
            f"Resumen del perfil: {perfil}"
        )

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE recepciones_clasificadas AS
        WITH copias AS (
            SELECT
                *,
                ROW_NUMBER() OVER (
                    PARTITION BY
                        id_recepcion,
                        id_orden,
                        posicion,
                        fecha_recepcion,
                        cantidad_recibida,
                        usuario_recepcion,
                        estado_recepcion
                    ORDER BY id_recepcion
                ) AS numero_copia
            FROM perfil_recepciones
        )
        SELECT
            *,
            CASE
                WHEN numero_copia > 1 THEN 'duplicado'
                WHEN fecha_validada > ? THEN 'posterior'
                ELSE 'al_corte'
            END AS grupo
        FROM copias
        """,
        [fecha_corte],
    )

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE recepciones_por_posicion AS
        SELECT
            TRIM(id_orden) AS id_orden,
            CAST(TRIM(posicion) AS BIGINT) AS posicion,
            COUNT(*) AS eventos_recepcion,
            SUM(cantidad_validada) AS cantidad_neta,
            COUNT(*) FILTER (
                WHERE cantidad_validada < 0
            ) AS eventos_negativos,
            MIN(fecha_validada) AS primera_recepcion,
            MAX(fecha_validada) AS ultima_recepcion
        FROM recepciones_clasificadas
        WHERE grupo = 'al_corte'
        GROUP BY
            TRIM(id_orden),
            CAST(TRIM(posicion) AS BIGINT)
        """
    )

    controles = conexion.execute(
        """
        WITH origen AS (
            SELECT
                COUNT(*) AS filas,
                COALESCE(SUM(cantidad_validada), 0) AS cantidad
            FROM perfil_recepciones
        ),
        clasificado AS (
            SELECT
                COUNT(*) AS filas,
                COALESCE(SUM(cantidad_validada), 0) AS cantidad
            FROM recepciones_clasificadas
        ),
        incluidas AS (
            SELECT
                COUNT(*) AS filas,
                COALESCE(SUM(cantidad_validada), 0) AS cantidad
            FROM recepciones_clasificadas
            WHERE grupo = 'al_corte'
        ),
        agregado AS (
            SELECT
                COALESCE(SUM(eventos_recepcion), 0) AS filas,
                COALESCE(SUM(cantidad_neta), 0) AS cantidad,
                MAX(ultima_recepcion) AS ultima_fecha
            FROM recepciones_por_posicion
        )
        SELECT
            o.filas = c.filas,
            o.cantidad = c.cantidad,
            i.filas = a.filas,
            i.cantidad = a.cantidad,
            COALESCE(a.ultima_fecha <= ?, TRUE)
        FROM origen AS o
        CROSS JOIN clasificado AS c
        CROSS JOIN incluidas AS i
        CROSS JOIN agregado AS a
        """,
        [fecha_corte],
    ).fetchall()[0]

    if not all(controles):
        raise ValueError(
            f"Fallo en controles de conservación o corte: {controles}"
        )

    return conexion.execute(
        """
        SELECT grupo, COUNT(*) AS filas
        FROM recepciones_clasificadas
        GROUP BY grupo
        ORDER BY grupo
        """
    ).fetchall()


def comprobar_agregacion():
    """Prueba parciales, duplicados futuros, corte inclusivo y negativos."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE grupos_posicion AS
            SELECT *
            FROM (
                VALUES ('OC1', 10), ('OC1', 20), ('OC2', 10)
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
                fecha_recepcion,
                cantidad_recibida,
                'U1' AS usuario_recepcion,
                'REGISTRADA' AS estado_recepcion
            FROM (
                VALUES
                    ('R1', 'OC1', '10', '2026-11-01', '5'),
                    ('R1', 'OC1', '10', '2026-11-01', '5'),
                    ('R2', 'OC1', '10.0', '2026-11-10', '3'),
                    ('R3', 'OC1', '10', '2026-12-01', '9'),
                    ('R3', 'OC1', '10', '2026-12-01', '9'),
                    ('R4', 'OC2', '10', '2026-11-15', '-2'),
                    ('R5', 'OC1', '20', '2026-11-30', '1')
            ) AS ejemplo(
                id_recepcion,
                id_orden,
                posicion,
                fecha_recepcion,
                cantidad_recibida
            )
            """
        )

        conteos = dict(agregar_recepciones(conexion, FECHA_CORTE))

        assert conteos == {
            "al_corte": 4,
            "duplicado": 2,
            "posterior": 1,
        }

        resultado = conexion.execute(
            """
            SELECT
                id_orden,
                posicion,
                eventos_recepcion,
                cantidad_neta,
                eventos_negativos
            FROM recepciones_por_posicion
            ORDER BY id_orden, posicion
            """
        ).fetchall()

        assert resultado == [
            ("OC1", 10, 2, 8, 0),
            ("OC1", 20, 1, 1, 0),
            ("OC2", 10, 1, -2, 1),
        ]


def main():
    comprobar_agregacion()
    print("Autoprueba de agregacion: OK")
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

        posiciones = resumir_posiciones(conexion)

        if any(posiciones[i] for i in [1, 2, 3, 7]):
            raise ValueError(
                f"Hay claves de posicion sin resolver: {posiciones}"
            )

        conteos = agregar_recepciones(conexion, FECHA_CORTE)

        print("Particion de las filas originales:")

        for grupo, filas in conteos:
            print(f"  {grupo}: {filas}")

        total_posiciones = conexion.execute(
            "SELECT COUNT(*) FROM recepciones_por_posicion"
        ).fetchall()[0][0]

        print(f"\nPosiciones con recepciones al corte: {total_posiciones}")
        print("Conservacion de filas al clasificar: OK")
        print("Conservacion de cantidades al clasificar: OK")
        print("Conservacion de eventos al agregar: OK")
        print("Conservacion del neto al agregar: OK")
        print("Ausencia de eventos posteriores en agregado: OK")

        negativos = conexion.execute(
            """
            SELECT
                id_orden,
                posicion,
                cantidad_neta,
                eventos_negativos
            FROM recepciones_por_posicion
            WHERE eventos_negativos > 0
            ORDER BY id_orden, posicion
            LIMIT 10
            """
        ).fetchall()

        print("\nPosiciones con eventos negativos, maximo 10:")

        for orden, posicion, neto, eventos in negativos:
            print(
                f"  {orden} / {posicion}: "
                f"neto={neto}, eventos negativos={eventos}"
            )

    print("\nOriginales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()