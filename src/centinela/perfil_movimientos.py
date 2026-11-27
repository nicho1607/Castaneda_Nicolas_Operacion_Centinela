"""Perfila signos y temporalidad contable sin calcular saldos."""

from pathlib import Path

import duckdb

from calidad_ordenes import FECHA_CORTE
from claves_movimientos import revisar_movimientos
from inspeccionar import COLUMNAS_ESPERADAS


CAMPOS_FECHA = (
    "fecha_contabilizacion",
    "fecha_extraccion",
)


def perfilar_movimientos(conexion, fecha_corte):
    """Conserva movimientos y añade diagnóstico temporal y de referencias."""
    identificadores, _ = revisar_movimientos(conexion)

    conversiones = []

    for campo in CAMPOS_FECHA:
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
        CREATE OR REPLACE TEMP TABLE movimientos_validados AS
        WITH valores AS (
            SELECT
                *,
                {expresiones},

                CASE
                    WHEN REGEXP_FULL_MATCH(
                        TRIM(importe), '[+-]?[0-9]+([.][0-9]{{1,2}})?'
                    )
                    THEN TRY_CAST(TRIM(importe) AS DECIMAL(38, 2))
                END AS importe_validado

            FROM movimientos_clave
        )
        SELECT
            *,

            CASE
                WHEN fecha_contabilizacion_validada IS NULL
                  OR fecha_extraccion_validada IS NULL
                    THEN 'FECHAS_NO_VALIDAS'
                WHEN GREATEST(
                    fecha_contabilizacion_validada,
                    fecha_extraccion_validada
                ) > ?
                    THEN 'FUERA_DEL_CORTE'
                ELSE 'HASTA_EL_CORTE'
            END AS situacion_temporal,

            CASE
                WHEN importe_validado IS NULL
                    THEN 'IMPORTE_NO_VALIDO'
                WHEN importe_validado = 0
                    THEN 'CERO'
                WHEN tipo_normalizado = 'REVERSO'
                  AND importe_validado < 0
                    THEN 'ESPERADO'
                WHEN tipo_normalizado IN ('REGISTRO', 'RECONTABILIZACION')
                  AND importe_validado > 0
                    THEN 'ESPERADO'
                ELSE 'SIGNO_O_TIPO_POR_REVISAR'
            END AS situacion_signo

        FROM valores
        """,
        [fecha_corte],
    )

    conexion.execute(
        """
        CREATE OR REPLACE TEMP TABLE perfil_movimientos AS
        SELECT
            m.*,
            p.movimiento_clave AS movimiento_referido_encontrado,
            p.fecha_contabilizacion_validada AS fecha_contable_referida,
            p.fecha_extraccion_validada AS fecha_extraccion_referida,

            CASE
                WHEN m.referencia_clave IS NULL
                    THEN 'SIN_REFERENCIA'
                WHEN p.movimiento_clave IS NULL
                    THEN 'REFERENCIA_INEXISTENTE'
                WHEN m.movimiento_clave = m.referencia_clave
                    THEN 'AUTORREFERENCIA'
                WHEN p.factura_clave IS DISTINCT FROM m.factura_clave
                  OR p.cuenta_clave IS DISTINCT FROM m.cuenta_clave
                    THEN 'REFERENCIA_INCOHERENTE'
                WHEN p.situacion_temporal = 'FECHAS_NO_VALIDAS'
                    THEN 'REFERENCIA_FECHAS_NO_VALIDAS'
                WHEN p.situacion_temporal = 'FUERA_DEL_CORTE'
                    THEN 'REFERENCIA_FUERA_DEL_CORTE'
                ELSE 'REFERENCIA_HASTA_EL_CORTE'
            END AS situacion_referencia

        FROM movimientos_validados AS m

        LEFT JOIN movimientos_validados AS p
            ON m.referencia_clave = p.movimiento_clave
        """
    )

    despues = conexion.execute(
        "SELECT COUNT(*) FROM perfil_movimientos"
    ).fetchall()[0][0]

    if despues != identificadores[0]:
        raise ValueError("El cruce de referencias altero las filas.")

    campos = COLUMNAS_ESPERADAS["movimientos_contables.csv"]

    diferencias = conexion.execute(
        f"""
        SELECT COUNT(*)
        FROM (
            SELECT {campos}
            FROM movimientos_contables

            EXCEPT ALL

            SELECT {campos}
            FROM perfil_movimientos
        ) AS cambios
        """
    ).fetchall()[0][0]

    if diferencias:
        raise ValueError("Se alteraron datos originales de movimientos.")

    return despues


def comprobar_perfil():
    """Prueba signos, fechas futuras y referencia no disponible al corte."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE facturas AS
            SELECT 'F1' AS id_factura
            """
        )

        conexion.execute(
            """
            CREATE TABLE catalogo_cuentas AS
            SELECT '240800' AS cuenta_contable
            """
        )

        conexion.execute(
            """
            CREATE TABLE movimientos_contables AS
            SELECT
                *,
                id_movimiento AS documento_contable,
                'F1' AS id_factura,
                '240800' AS cuenta_contable
            FROM (
                VALUES
                    ('M1', '2026-11-01', '2026-11-02', '100', 'REGISTRO', NULL),
                    ('M2', '2026-11-03', '2026-11-04', '-100', 'REVERSO', 'M1'),
                    ('M3', '2026-11-05', '2026-12-01', '80', 'RECONTABILIZACION', 'M1'),
                    ('M4', '2026-11-20', '2026-12-02', '50', 'REGISTRO', NULL),
                    ('M5', '2026-11-25', '2026-11-26', '-50', 'REVERSO', 'M4'),
                    ('M6', '2026-13-05', '2026-11-01', 'abc', 'REGISTRO', NULL),
                    ('M7', '2026-11-05', '2026-11-04', '10', 'REVERSO', 'M1'),
                    ('M8', '2026-11-06', '2026-11-07', '0', 'RECONTABILIZACION', 'M1'),
                    ('M9', '2026-11-08', '2026-11-09', '1.001', 'REGISTRO', NULL)
            ) AS ejemplo(
                id_movimiento,
                fecha_contabilizacion,
                fecha_extraccion,
                importe,
                tipo_movimiento,
                referencia_movimiento
            )
            """
        )

        assert perfilar_movimientos(conexion, FECHA_CORTE) == 9

        filas = conexion.execute(
            """
            SELECT
                movimiento_clave,
                situacion_temporal,
                situacion_signo,
                situacion_referencia
            FROM perfil_movimientos
            """
        ).fetchall()

        casos = {fila[0]: fila[1:] for fila in filas}

        assert casos["M2"] == (
            "HASTA_EL_CORTE", "ESPERADO", "REFERENCIA_HASTA_EL_CORTE"
        )

        assert casos["M3"] == (
            "FUERA_DEL_CORTE", "ESPERADO", "REFERENCIA_HASTA_EL_CORTE"
        )

        assert casos["M5"] == (
            "HASTA_EL_CORTE", "ESPERADO", "REFERENCIA_FUERA_DEL_CORTE"
        )

        assert casos["M6"] == (
            "FECHAS_NO_VALIDAS", "IMPORTE_NO_VALIDO", "SIN_REFERENCIA"
        )

        assert casos["M7"][1] == "SIGNO_O_TIPO_POR_REVISAR"
        assert casos["M8"][1] == "CERO"
        assert casos["M9"][1] == "IMPORTE_NO_VALIDO"


def main():
    comprobar_perfil()
    print("Autoprueba del perfil contable: OK")
    print(f"Fecha de corte: {FECHA_CORTE}\n")

    proyecto = Path(__file__).resolve().parents[2]
    carpeta_datos = proyecto.parent / "datos"

    with duckdb.connect(":memory:") as conexion:
        for nombre in [
            "movimientos_contables.csv",
            "facturas.csv",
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

        filas = perfilar_movimientos(conexion, FECHA_CORTE)

        print(f"Movimientos perfilados: {filas}")
        print("Conservacion de filas y campos originales: OK")

        controles = conexion.execute(
            """
            SELECT
                COUNT(*) FILTER (
                    WHERE NULLIF(TRIM(importe), '') IS NULL
                ),

                COUNT(*) FILTER (
                    WHERE NULLIF(TRIM(importe), '') IS NOT NULL
                      AND importe_validado IS NULL
                ),

                COUNT(*) FILTER (
                    WHERE fecha_extraccion_validada
                        < fecha_contabilizacion_validada
                ),

                COUNT(*) FILTER (
                    WHERE fecha_contabilizacion_validada
                        < fecha_contable_referida
                )

            FROM perfil_movimientos
            """
        ).fetchall()[0]

        etiquetas = [
            "Importes vacios",
            "Importes no compatibles con DECIMAL(38,2)",
            "Extraccion anterior a contabilizacion",
            "Movimiento contabilizado antes que su referido",
        ]

        for etiqueta, valor in zip(etiquetas, controles):
            print(f"{etiqueta}: {valor}")

        print("\nSIGNOS")

        signos = conexion.execute(
            """
            SELECT tipo_normalizado, situacion_signo, COUNT(*)
            FROM perfil_movimientos
            GROUP BY tipo_normalizado, situacion_signo
            ORDER BY tipo_normalizado, situacion_signo
            """
        ).fetchall()

        for tipo, situacion, cantidad in signos:
            print(f"  {tipo} | {situacion}: {cantidad}")

        for campo in CAMPOS_FECHA:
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

                FROM perfil_movimientos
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

        temporalidad = conexion.execute(
            """
            SELECT situacion_temporal, COUNT(*)
            FROM perfil_movimientos
            GROUP BY situacion_temporal
            ORDER BY situacion_temporal
            """
        ).fetchall()

        print("\nCONDICION TEMPORAL CONJUNTA")

        for situacion, cantidad in temporalidad:
            print(f"  {situacion}: {cantidad}")

        referencias = conexion.execute(
            """
            SELECT situacion_referencia, COUNT(*)
            FROM perfil_movimientos
            WHERE situacion_temporal = 'HASTA_EL_CORTE'
                AND referencia_clave IS NOT NULL
            GROUP BY situacion_referencia
            ORDER BY situacion_referencia
            """
        ).fetchall()

        print("\nREFERENCIAS DE MOVIMIENTOS CON FECHAS HASTA EL CORTE")

        for situacion, cantidad in referencias:
            print(f"  {situacion}: {cantidad}")

    print("\nNo se calcularon saldos ni se excluyeron movimientos.")
    print("Originales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()