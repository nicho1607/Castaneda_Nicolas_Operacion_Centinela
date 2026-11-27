import csv
import sys
from io import StringIO
from pathlib import Path
from time import perf_counter
COLUMNAS_ESPERADAS={
    "catalogo_cuentas.csv":(
        "cuenta_contable,nombre_cuenta,tipo_cuenta,naturaleza,admite_recepcion"
    ),
    "detalle_facturas.csv":(
        "id_factura,id_orden,posicion,valor_linea,cantidad_facturada"
    ),
    "facturas.csv":(
        "id_factura,id_proveedor,fecha_documento,fecha_registro,"
        "moneda,valor_factura,estado_factura,fecha_carga_sistema"
    ),
    "incidencias_historicas.csv":(
        "id_orden,tuvo_incidencia,tipo_incidencia,severidad,"
        "estado_gestion,fecha_cierre_incidencia"
    ),
    "movimientos_contables.csv":(
        "id_movimiento,documento_contable,id_factura,fecha_contabilizacion,"
        "cuenta_contable,importe,tipo_movimiento,referencia_movimiento," 
        "fecha_extraccion"   
    ),
    "ordenes_compra.csv":(
        "id_orden,fecha_orden,id_proveedor,id_usuario_solicitante,"
        "moneda,estado_orden,sociedad"
    ),
    "posiciones_orden.csv":(
        "id_orden,posicion,cuenta_contable,cantidad_pedida,valor_unitario,"
        "valor_posicion,centro_costo,fecha_entrega_prevista"
    ),
    "proveedores.csv":(
        "id_proveedor,nombre_proveedor,pais,segmento,fecha_alta,"
        "estado,riesgo_maestro"
    ),
    "recepciones.csv":(
        "id_recepcion,id_orden,posicion,fecha_recepcion,"
        "cantidad_recibida,usuario_recepcion,estado_recepcion"
    ),
    "usuarios_areas.csv":(
        "id_usuario,area_id,area_nombre,nivel_experiencia,activo"
    ),
}
def contar_registros(archivo,columnas_esperadas):
    """Valida encabezado y ancho de cada registro;devuelve su cantidad """
    lector=csv.reader(archivo,delimiter=",",strict=True)
    encabezado=next(lector,None)

    if encabezado!= columnas_esperadas:
        raise ValueError(
            "Encabezado inesperado.\n"
            f"Esperado:¨{columnas_esperadas}\n"
            f"Encontrado:{encabezado}"
        )
    cantidad=0
    for numero_registro,fila in enumerate(lector,start=1):
        if len(fila) != len(columnas_esperadas):
            raise ValueError(
                f"Registro de datos{numero_registro}:"
                f"se esperaban{len(columnas_esperadas)}campos"
                f"y se encontraron{len(fila)}."
                f"Termina en la linea fisoca{lector.line_num}."
            )
        cantidad +=1
    if cantidad==0:
        raise ValueError("El archivo tiene encabezado,pero no registros.")
    return cantidad
def comprobar_contador():
    """Autoprueba pequeña con resultados calculados manualmente"""
    ejemplo=StringIO('id,texto\n1,"hola,mundo"\n2,"dos\nlineas"\n')
    assert contar_registros(ejemplo,["id","texto"])==2

    ejemplo_invalidos=[
        "otro,texto\n1,valor\n",
        "id,texto\n1,valor,sobrante\n",
        "id,texto\n",
    ]

    for contenido in ejemplo_invalidos:
        try:
            contar_registros(StringIO(contenido), ["id", "texto"])
        except ValueError:
            continue

        raise AssertionError("El contador acepto un ejemplo invalido.")
def main():
    inicio = perf_counter()
    comprobar_contador()
    print("Autoprueba del contador: OK")

    proyecto = Path(__file__).resolve().parents[2]
    carpeta_datos = proyecto.parent / "datos"

    print(f"Proyecto: {proyecto}")
    print(f"Datos:    {carpeta_datos}\n")

    if not carpeta_datos.is_dir():
        raise FileNotFoundError(
            f"No existe la carpeta de datos: {carpeta_datos}"
        )

    esperados = set(COLUMNAS_ESPERADAS)
    encontrados = {
        ruta.name
        for ruta in carpeta_datos.iterdir()
        if ruta.is_file() and ruta.suffix.lower() == ".csv"
    }

    faltantes = sorted(esperados - encontrados)
    adicionales = sorted(encontrados - esperados)

    if faltantes:
        raise FileNotFoundError(
            "Faltan archivos obligatorios: " + ", ".join(faltantes)
        )

    if adicionales:
        raise ValueError(
            "Hay CSV adicionales no contemplados: " + ", ".join(adicionales)
        )

    total = 0
    print(f"{'Archivo':<30} {'Registros':>12} {'Columnas':>10}")
    print("-" * 54)

    for nombre, encabezado in COLUMNAS_ESPERADAS.items():
        ruta = carpeta_datos / nombre
        columnas = encabezado.split(",")

        try:
            with ruta.open(
                mode="r",
                encoding="utf-8-sig",
                newline="",
            ) as archivo:
                cantidad = contar_registros(archivo, columnas)
        except (OSError, UnicodeError, csv.Error, ValueError) as error:
            raise ValueError(f"{nombre}: {error}") from error

        total += cantidad
        print(f"{nombre:<30} {cantidad:>12,} {len(columnas):>10}")

    segundos = perf_counter() - inicio

    print("-" * 54)
    print(f"Archivos comprobados: {len(COLUMNAS_ESPERADAS)}")
    print(f"Total de registros:   {total:,}")
    print(f"Tiempo de inspeccion: {segundos:.2f} segundos")
    print("Lectura completa terminada. No se modificaron los CSV.")
    print("Este control no valida todavia tipos, claves ni conciliaciones.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, UnicodeError, csv.Error, ValueError, AssertionError) as error:
        print(f"\nERROR: {error}", file=sys.stderr)
        sys.exit(1)