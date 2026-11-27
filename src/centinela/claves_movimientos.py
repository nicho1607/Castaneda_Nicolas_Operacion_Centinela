"""Comprueba identificadores, referencias y cuentas de movimientos."""

from pathlib import Path

import duckdb

from inspeccionar import COLUMNAS_ESPERADAS


def revisar_movimientos(conexion):
    """Conserva originales y comprueba relaciones sin sumar importes."""
    conexion.execute(
        """
        CREATE OR REPLACE TEMP VIEW movimientos_clave AS
        SELECT
            *,
            NULLIF(TRIM(id_movimiento), '') AS movimiento_clave,
            NULLIF(TRIM(id_factura), '') AS factura_clave,
            NULLIF(TRIM(cuenta_contable), '') AS cuenta_clave,
            NULLIF(TRIM(referencia_movimiento), '') AS referencia_clave,
            NULLIF(TRIM(tipo_movimiento), '') AS tipo_normalizado
        FROM movimientos_contables
        """
    )

    identificadores = conexion.execute(
        """
        SELECT
            COUNT(*),
            COUNT(*) FILTER (WHERE movimiento_clave IS NULL),
            COUNT(*) FILTER (
                WHERE id_movimiento <> TRIM(id_movimiento)
            ),
            COUNT(movimiento_clave)
                - COUNT(DISTINCT movimiento_clave)
        FROM movimientos_clave
        """
    ).fetchall()[0]

    if identificadores[1] or identificadores[3]:
        raise ValueError(
            "Hay identificadores de movimiento vacios o repetidos. "
            f"Resumen: {identificadores}"
        )

    referencias = conexion.execute(
        """
        SELECT
            COUNT(*) FILTER (
                WHERE factura_clave IS NULL
            ),

            COUNT(*) FILTER (
                WHERE factura_clave IS NOT NULL
                  AND NOT EXISTS (
                      SELECT 1
                      FROM facturas AS f
                      WHERE NULLIF(TRIM(f.id_factura), '')
                          = m.factura_clave
                  )
            ),

            COUNT(*) FILTER (
                WHERE cuenta_clave IS NULL
            ),

            COUNT(*) FILTER (
                WHERE cuenta_clave IS NOT NULL
                  AND NOT EXISTS (
                      SELECT 1
                      FROM catalogo_cuentas AS c
                      WHERE NULLIF(TRIM(c.cuenta_contable), '')
                          = m.cuenta_clave
                  )
            ),

            COUNT(*) FILTER (
                WHERE referencia_clave IS NOT NULL
            ),

            COUNT(*) FILTER (
                WHERE referencia_clave IS NOT NULL
                  AND NOT EXISTS (
                      SELECT 1
                      FROM movimientos_clave AS p
                      WHERE p.movimiento_clave = m.referencia_clave
                  )
            ),

            COUNT(*) FILTER (
                WHERE referencia_clave = movimiento_clave
            ),

            COUNT(*) FILTER (
                WHERE referencia_clave IS NOT NULL
                  AND EXISTS (
                      SELECT 1
                      FROM movimientos_clave AS p
                      WHERE p.movimiento_clave = m.referencia_clave
                        AND (
                            p.factura_clave
                                IS DISTINCT FROM m.factura_clave
                            OR p.cuenta_clave
                                IS DISTINCT FROM m.cuenta_clave
                        )
                  )
            ),

            COUNT(*) FILTER (
                WHERE tipo_normalizado = 'REGISTRO'
                  AND referencia_clave IS NOT NULL
            ),

            COUNT(*) FILTER (
                WHERE tipo_normalizado IN (
                    'REVERSO', 'RECONTABILIZACION'
                )
                  AND referencia_clave IS NULL
            ),

            COUNT(*) FILTER (
                WHERE tipo_normalizado IS NULL
            ),

            COUNT(*) FILTER (
                WHERE tipo_normalizado NOT IN (
                    'REGISTRO', 'REVERSO', 'RECONTABILIZACION'
                )
            )

        FROM movimientos_clave AS m
        """
    ).fetchall()[0]

    return identificadores, referencias


def comprobar_referencias():
    """Prueba referencias válidas, ausentes, propias y cruzadas."""
    with duckdb.connect(":memory:") as conexion:
        conexion.execute(
            """
            CREATE TABLE facturas AS
            SELECT *
            FROM (VALUES ('F1'), ('F2')) AS ejemplo(id_factura)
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
            SELECT *
            FROM (
                VALUES
                    ('M1', 'F1', '240800', 'REGISTRO', NULL),
                    ('M2', 'F1', '240800', 'REVERSO', 'M1'),
                    ('M3', 'F1', '240800', 'RECONTABILIZACION', 'M1'),
                    ('M4', 'F9', '999999', 'REGISTRO', NULL),
                    ('M5', 'F1', '240800', 'REVERSO', 'MX'),
                    ('M6', 'F1', '240800', 'REVERSO', 'M6'),
                    ('M7', 'F2', '240800', 'REVERSO', 'M1'),
                    ('M8', 'F1', '240800', 'REVERSO', NULL),
                    (' M9 ', NULL, NULL, 'AJUSTE', 'M1')
            ) AS ejemplo(
                id_movimiento,
                id_factura,
                cuenta_contable,
                tipo_movimiento,
                referencia_movimiento
            )
            """
        )

        identificadores, referencias = revisar_movimientos(conexion)

        assert identificadores == (
            9,  # Movimientos.
            0,  # Identificadores vacíos.
            1,  # Identificador con espacios.
            0,  # Repeticiones de clave normalizada.
        )

        assert referencias == (
            1,  # Factura vacía.
            1,  # Factura inexistente.
            1,  # Cuenta vacía.
            1,  # Cuenta inexistente.
            6,  # Referencias informadas.
            1,  # Referencia inexistente.
            1,  # Referencia al propio movimiento.
            2,  # Factura o cuenta distinta respecto al referido.
            0,  # Registros iniciales con referencia.
            1,  # Reverso sin referencia.
            0,  # Tipos vacíos.
            1,  # Tipo desconocido.
        )

        conexion.execute(
            """
            INSERT INTO movimientos_contables
            SELECT *
            FROM movimientos_contables
            WHERE id_movimiento = 'M1'
            """
        )

        try:
            revisar_movimientos(conexion)
        except ValueError:
            pass
        else:
            raise AssertionError("Se aceptaron movimientos repetidos.")


def main():
    comprobar_referencias()
    print("Autoprueba de referencias contables: OK\n")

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

        identificadores, referencias = revisar_movimientos(conexion)

        etiquetas_id = [
            "Movimientos originales",
            "Identificadores vacios",
            "Identificadores con espacios",
            "Repeticiones adicionales de clave normalizada",
        ]

        for etiqueta, valor in zip(etiquetas_id, identificadores):
            print(f"{etiqueta}: {valor}")

        etiquetas_ref = [
            "Movimientos con factura vacia",
            "Facturas informadas sin cabecera",
            "Movimientos con cuenta vacia",
            "Cuentas informadas fuera del catalogo",
            "Referencias de movimiento informadas",
            "Referencias sin movimiento correspondiente",
            "Referencias al propio movimiento",
            "Referencias con factura o cuenta distinta o ausente",
            "Registros iniciales con referencia",
            "Reversos o recontabilizaciones sin referencia",
            "Tipos de movimiento vacios",
            "Tipos de movimiento no previstos",
        ]

        print("\nREFERENCIAS")

        for etiqueta, valor in zip(etiquetas_ref, referencias):
            print(f"{etiqueta}: {valor}")

        distribucion = conexion.execute(
            """
            SELECT cuenta_clave, tipo_normalizado, COUNT(*)
            FROM movimientos_clave
            GROUP BY cuenta_clave, tipo_normalizado
            ORDER BY cuenta_clave, tipo_normalizado
            """
        ).fetchall()

        print("\nCUENTA / TIPO / MOVIMIENTOS")

        for cuenta, tipo, cantidad in distribucion:
            print(f"  {cuenta} | {tipo}: {cantidad}")

        cuentas = conexion.execute(
            """
            SELECT cuenta_contable, nombre_cuenta, tipo_cuenta
            FROM catalogo_cuentas
            WHERE NULLIF(TRIM(cuenta_contable), '') IN (
                SELECT cuenta_clave
                FROM movimientos_clave
            )
            ORDER BY cuenta_contable
            """
        ).fetchall()

        print("\nNATURALEZA SEGUN CATALOGO")

        for cuenta, nombre, tipo in cuentas:
            print(f"  {cuenta} | {nombre} | {tipo}")

    print("\nNo se sumaron importes ni se excluyeron movimientos.")
    print("Originales intactos. No se exportaron archivos.")


if __name__ == "__main__":
    main()