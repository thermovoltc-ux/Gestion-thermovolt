from decimal import Decimal, ROUND_HALF_UP


def precio_venta_desde_costo(costo, categoria):
    if categoria not in {'repuestos', 'maquinaria', 'frio', 'locativos'}:
        return costo
    return (costo / Decimal('0.7')).quantize(
        Decimal('0.01'),
        rounding=ROUND_HALF_UP,
    )
