"""Añade cabeceras y cuentas sin alterar la conciliación de cantidades."""

from pathlib import Path

import duckdb

from calidad_ordenes import FECHA_CORTE
from comparar_recepciones import comparar_recepciones
from inspeccionar import COLUMNAS_ESPERADAS


def contextualizar(conexion, fecha_corte):
    """Exige dimensiones únicas y conserva las posiciones sin referencia."""
    for tabla, clave in [
        ("ordenes_compra", "id_orden"),
        ("catalogo_cuentas", "cuenta_contable"),
    ]:
        total, informadas, distintas = conexion.execute(
            f"""
            SELECT
                COUNT(*),
                COUNT(NULLIF(TRIM({clave}), '')),
                COUNT(DISTINCT NULLIF(TRIM({clave}), ''))
            FROM {tabla}
            """
        ).fetchall()[0]

        if total != informadas or total != distintas:
            raise ValueError(
                f"{tabla}: hay claves vacias o repetidas "
                "despues de recortar espacios."
            )

    antes, claves_antes = conexion.execute(
        """
        SELECT
            COUNT(*),
            COUNT(DISTINCT ROW(orden_clave, posicion_clave))
        FROM comparacion_recepciones
        """
    ).fetchall()[0]

    if antes != claves_antes:
        raise ValueError("La comparacion de entrada no es unica por posicion.")

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE posiciones_contexto AS
        SELECT
            c.*,

            o.id_orden IS NOT NULL AS tiene_cabecera,
            o.id_orden AS id_orden_cabecera_original,
            o.fecha_orden,
            TRY_CAST(o.fecha_orden AS DATE) AS fecha_orden_validada,
            o.estado_orden AS estado_orden_observado,
            o.id_proveedor AS id_proveedor_orden,
            o.id_usuario_solicitante,
            o.moneda,
            o.sociedad,

            a.cuenta_contable IS NOT NULL AS tiene_catalogo,
            a.cuenta_contable AS cuenta_catalogo_original,
            a.nombre_cuenta,
            a.tipo_cuenta,
            a.naturaleza,
            a.admite_recepcion,

            CASE
                WHEN o.id_orden IS NULL
                    THEN 'SIN_CABECERA'
                WHEN NULLIF(TRIM(o.fecha_orden), '') IS NULL
                    THEN 'FECHA_VACIA'
                WHEN TRY_CAST(o.fecha_orden AS DATE) IS NULL
                    THEN 'FECHA_INVALIDA'
                WHEN TRY_CAST(o.fecha_orden AS DATE) > ?
                    THEN 'POSTERIOR_AL_CORTE'
                ELSE 'FECHA_HASTA_CORTE'
            END AS situacion_fecha_orden

        FROM comparacion_recepciones AS c

        LEFT JOIN ordenes_compra AS o
            ON c.orden_clave = TRIM(o.id_orden)

        LEFT JOIN catalogo_cuentas AS a
            ON NULLIF(TRIM(c.cuenta_contable), '')
                = NULLIF(TRIM(a.cuenta_contable), '')
        """,
        [fecha_corte],
    )

    despues, claves_despues = conexion.execute(
        """
        SELECT
            COUNT(*),
            COUNT(DISTINCT ROW(orden_clave, posicion_clave))
        FROM posiciones_contexto
        """
    ).fetchall()[0]

    if despues != antes or claves_despues != antes:
        raise ValueError("Los cruces alteraron la cardinalidad o unicidad.")

    columnas = conexion.table("comparacion_recepciones").columns
    campos = ", ".join(f'"{nombre}"' for nombre in columnas)

    diferencias = conexion.execute(
        f"""
        SELECT COUNT(*)
        FROM (
            SELECT {campos}
            FROM comparacion_recepciones

            EXCEPT ALL

            SELECT {campos}
            FROM posiciones_contexto
        ) AS cambios
        """
    ).fetchall()[0][0]

    if diferencias:
        raise ValueError("Los cruces alteraron datos de la comparacion.")

    return despues


def comprobar_contexto():
    """Prueba espacios, referencias ausentes y rechazo de claves repetidas."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE comparacion_recepciones AS
            SELECT *
            FROM (
                VALUES
                    ('OC1', 10, '520100', FALSE, NULL),
                    ('OC2', 10, '140100', TRUE, 1),
                    ('OC9', 10, '999999', FALSE, NULL)
            ) AS ejemplo(
                orden_clave,
                posicion_clave,
                cuenta_contable,
                tiene_recepcion,
                cantidad_neta
            )
            """
        )

        conexion.execute(
            """
            CREATE TABLE ordenes_compra AS
            SELECT
                id_orden,
                fecha_orden,
                estado_orden,
                moneda,
                'P1' AS id_proveedor,
                'U1' AS id_usuario_solicitante,
                '1000' AS sociedad
            FROM (
                VALUES
                    (' OC1', '2026-11-01', 'ABIERTA', 'COP'),
                    ('OC2', '2026-13-05', 'CANCELADA', 'USD')
            ) AS ejemplo(id_orden, fecha_orden, estado_orden, moneda)
            """
        )

        conexion.execute(
            """
            CREATE TABLE catalogo_cuentas AS
            SELECT *
            FROM (
                VALUES
                    ('520100', 'Suministros', 'GASTO', 'BIEN', '1'),
                    ('140100', 'Inventarios', 'ACTIVO', 'BIEN', '0')
            ) AS ejemplo(
                cuenta_contable,
                nombre_cuenta,
                tipo_cuenta,
                naturaleza,
                admite_recepcion
            )
            """
        )

        assert contextualizar(conexion, FECHA_CORTE) == 3

        resultado = conexion.execute(
            """
            SELECT
                orden_clave,
                tiene_cabecera,
                tiene_catalogo,
                estado_orden_observado,
                tipo_cuenta,
                situacion_fecha_orden
            FROM posiciones_contexto
            ORDER BY orden_clave
            """
        ).fetchall()

        assert resultado == [
            ("OC1", True, True, "ABIERTA", "GASTO", "FECHA_HASTA_CORTE"),
            ("OC2", True, True, "CANCELADA", "ACTIVO", "FECHA_INVALIDA"),
            ("OC9", False, False, None, None, "SIN_CABECERA"),
        ]

        conexion.execute(
            """
            INSERT INTO catalogo_cuentas
            SELECT *
            FROM catalogo_cuentas
            WHERE cuenta_contable = '520100'
            """
        )

        try:
            contextualizar(conexion, FECHA_CORTE)
        except ValueError:
            pass
        else:
            raise AssertionError("Se acepto una dimension con clave repetida.")


def main():
    comprobar_contexto()
    print("Autoprueba del contexto: OK")
    print(f"Fecha de corte: {FECHA_CORTE}\n")

    proyecto = Path(__file__).resolve().parents[2]
    carpeta_datos = proyecto.parent / "datos"

    with duckdb.connect(":memory:") as conexion:
        for nombre in [
            "posiciones_orden.csv",
            "recepciones.csv",
            "ordenes_compra.csv",
            "catalogo_cuentas.csv",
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

        comparar_recepciones(conexion, FECHA_CORTE)
        filas = contextualizar(conexion, FECHA_CORTE)

        print(f"Posiciones con contexto: {filas}")
        print("Cardinalidad y unicidad: OK")
        print("Conservacion de todas las columnas anteriores: OK")

        controles = conexion.execute(
            """
            SELECT
                COUNT(*) FILTER (WHERE NOT tiene_cabecera),
                COUNT(*) FILTER (WHERE NOT tiene_catalogo),
                COUNT(*) FILTER (
                    WHERE situacion_fecha_orden = 'FECHA_INVALIDA'
                ),
                COUNT(*) FILTER (
                    WHERE situacion_fecha_orden = 'FECHA_VACIA'
                ),
                COUNT(*) FILTER (
                    WHERE situacion_fecha_orden = 'POSTERIOR_AL_CORTE'
                ),
                COUNT(*) FILTER (
                    WHERE tiene_recepcion
                      AND TRIM(admite_recepcion) = '0'
                )
            FROM posiciones_contexto
            """
        ).fetchall()[0]

        etiquetas = [
            "Posiciones sin cabecera",
            "Posiciones sin catalogo",
            "Posiciones con fecha de orden invalida",
            "Posiciones con fecha de orden vacia",
            "Posiciones con orden posterior al corte",
            "Posiciones con recepcion y admite_recepcion=0",
        ]

        for etiqueta, valor in zip(etiquetas, controles):
            print(f"{etiqueta}: {valor}")

        distribucion = conexion.execute(
            """
            SELECT
                estado_orden_observado,
                tipo_cuenta,
                estado_comparacion,
                COUNT(*) AS posiciones
            FROM posiciones_contexto
            GROUP BY
                estado_orden_observado,
                tipo_cuenta,
                estado_comparacion
            ORDER BY
                estado_orden_observado,
                tipo_cuenta,
                estado_comparacion
            """
        ).fetchall()

        print("\nEstado observado / tipo de cuenta / comparacion:")

        for estado, tipo, comparacion, cantidad in distribucion:
            print(f"  {estado} | {tipo} | {comparacion}: {cantidad}")

    print("\nOriginales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()