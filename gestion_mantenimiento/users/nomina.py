"""Motor de cálculo de nómina.

Funciones puras que convierten registros de asistencia, configuración de pago y
descuentos en un desglose auditable de salario para un técnico y un período.
"""

from calendar import monthrange
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.utils import timezone

CERO = Decimal('0.00')
CIEN = Decimal('100')
HORA_NOCTURNA_INICIO = 19
HORA_NOCTURNA_FIN = 6
MINUTOS_ALMUERZO = Decimal('30')


def _redondear(valor):
    """Redondea un valor decimal a dos decimales."""
    if valor is None:
        return CERO
    return Decimal(valor).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def _horas_entre(inicio, fin):
    return Decimal((fin - inicio).total_seconds()) / Decimal('3600')


def _hora_local(valor):
    if timezone.is_aware(valor):
        return timezone.localtime(valor)
    return valor


def calcular_horas_efectivas(fecha, hora_entrada, hora_salida):
    """Calcula presencia redondeada menos almuerzo desde la fecha de vigencia."""
    if not hora_entrada or not hora_salida:
        return None

    horas_presencia = _redondear(max(_horas_entre(hora_entrada, hora_salida), CERO))
    fecha_vigencia = date.fromisoformat(settings.NOMINA_FECHA_VIGENCIA_ALMUERZO)
    descuento_almuerzo = (
        MINUTOS_ALMUERZO / Decimal('60')
        if fecha >= fecha_vigencia
        else CERO
    )
    return _redondear(max(horas_presencia - descuento_almuerzo, CERO))


def horas_trabajadas_en_registro(registro):
    """Devuelve las horas trabajadas de un RegistroAsistencia."""
    if registro.hora_entrada and registro.hora_salida:
        return calcular_horas_efectivas(
            registro.fecha,
            registro.hora_entrada,
            registro.hora_salida,
        )
    if registro.horas_trabajadas is not None:
        return _redondear(registro.horas_trabajadas)
    return CERO


def horas_nocturnas_en_registro(registro):
    """Calcula el solapamiento local con las franjas 19:00-24:00 y 00:00-06:00."""
    if not registro.hora_entrada or not registro.hora_salida:
        return CERO

    entrada = _hora_local(registro.hora_entrada)
    salida = _hora_local(registro.hora_salida)
    if salida <= entrada:
        return CERO

    horas_nocturnas = CERO
    dia_actual = entrada.date()
    while dia_actual <= salida.date():
        medianoche = datetime.combine(
            dia_actual,
            time.min.replace(tzinfo=entrada.tzinfo),
        )
        siguiente_medianoche = medianoche + timedelta(days=1)
        franjas = (
            (medianoche, medianoche + timedelta(hours=HORA_NOCTURNA_FIN)),
            (
                medianoche + timedelta(hours=HORA_NOCTURNA_INICIO),
                siguiente_medianoche,
            ),
        )
        for inicio_franja, fin_franja in franjas:
            inicio_solapado = max(entrada, inicio_franja)
            fin_solapado = min(salida, fin_franja)
            if fin_solapado > inicio_solapado:
                horas_nocturnas += _horas_entre(inicio_solapado, fin_solapado)
        dia_actual += timedelta(days=1)

    return min(
        _redondear(horas_nocturnas),
        horas_trabajadas_en_registro(registro),
    )


def es_dia_festivo(fecha, dias_especiales_map=None):
    """Considera festivos los domingos y los días marcados como feriado."""
    dia_especial = (dias_especiales_map or {}).get(fecha)
    return fecha.weekday() == 6 or bool(
        dia_especial and dia_especial.tipo == 'feriado'
    )


def rango_quincena(fecha, corte):
    """Devuelve el corte y asigna el último día del mes al corte siguiente."""
    ultimo_dia = monthrange(fecha.year, fecha.month)[1]
    if corte == 'q1':
        ultimo_dia_mes_anterior = fecha.replace(day=1) - timedelta(days=1)
        return ultimo_dia_mes_anterior, fecha.replace(day=14)
    if corte == 'q2':
        return fecha.replace(day=15), fecha.replace(day=ultimo_dia - 1)
    raise ValueError(f'Corte quincenal inválido: {corte}')


def rango_quincena_actual(fecha):
    """Devuelve el rango predeterminado según la quincena actual."""
    corte = 'q1' if fecha.day <= 15 else 'q2'
    return rango_quincena(fecha, corte)


def calcular_periodo(usuario, fecha_inicio, fecha_fin):
    """Calcula el salario, compensaciones y descuentos de un técnico."""
    from .models import (
        CalendarioTecnico,
        ConfiguracionPago,
        Descuento,
        RegistroAsistencia,
    )

    try:
        config = usuario.configuracion_pago
    except ConfiguracionPago.DoesNotExist:
        config = None

    registros = RegistroAsistencia.objects.filter(
        usuario=usuario,
        fecha__gte=fecha_inicio,
        fecha__lte=fecha_fin,
    ).order_by('fecha')
    dias_especiales = CalendarioTecnico.objects.filter(
        usuario=usuario,
        fecha__gte=fecha_inicio,
        fecha__lte=fecha_fin,
    )
    dias_especiales_map = {dia.fecha: dia for dia in dias_especiales}

    if config:
        limite_diario = _redondear(
            Decimal(config.horas_semana_estandar or 0) / Decimal('6')
        )
    else:
        limite_diario = Decimal('7.00')
    limite_diario = max(limite_diario, CERO)

    horas_efectivas_total = CERO
    horas_normales = CERO
    horas_extras_brutas_total = CERO
    horas_faltantes_total = CERO
    horas_nocturnas_total = CERO
    horas_festivas_total = CERO
    horas_esperadas_total = CERO
    dias_trabajados = 0
    dias_descanso = 0
    detalle_dias = []

    fecha_vigencia = date.fromisoformat(settings.NOMINA_FECHA_VIGENCIA_ALMUERZO)
    descuento_almuerzo_fijo = MINUTOS_ALMUERZO / Decimal('60')

    for registro in registros:
        if not registro.hora_entrada or not registro.hora_salida:
            continue

        entrada_local = _hora_local(registro.hora_entrada)
        salida_local = _hora_local(registro.hora_salida)
        horas_presencia = _redondear(
            max(_horas_entre(entrada_local, salida_local), CERO)
        )
        almuerzo = (
            descuento_almuerzo_fijo
            if registro.fecha >= fecha_vigencia
            else CERO
        )
        horas = _redondear(max(horas_presencia - almuerzo, CERO))

        dia_especial = dias_especiales_map.get(registro.fecha)
        if (
            dia_especial
            and dia_especial.tipo != 'feriado'
            and dia_especial.horas_esperadas is not None
        ):
            esperada_dia = _redondear(Decimal(dia_especial.horas_esperadas))
        else:
            esperada_dia = limite_diario

        normales = min(horas, esperada_dia)
        extra_bruta = max(horas - esperada_dia, CERO)
        faltante = max(esperada_dia - horas, CERO)
        nocturnas = horas_nocturnas_en_registro(registro)
        festivo = es_dia_festivo(registro.fecha, dias_especiales_map)

        horas_efectivas_total += horas
        horas_normales += normales
        horas_extras_brutas_total += extra_bruta
        horas_faltantes_total += faltante
        horas_nocturnas_total += nocturnas
        horas_esperadas_total += esperada_dia
        if festivo:
            horas_festivas_total += horas
        dias_trabajados += 1
        detalle_dias.append({
            'fecha': str(registro.fecha),
            'hora_entrada': entrada_local.strftime('%H:%M'),
            'hora_salida': salida_local.strftime('%H:%M'),
            'horas_presencia': float(horas_presencia),
            'almuerzo': float(almuerzo),
            'horas': float(horas),
            'horas_esperadas': float(esperada_dia),
            'horas_normales': float(normales),
            'horas_faltantes': float(faltante),
            'horas_extras': float(extra_bruta),
            'nocturnas': float(nocturnas),
            'festivo': festivo,
        })

    for dia in dias_especiales_map.values():
        if dia.tipo == 'descanso':
            dias_descanso += 1

    horas_normales = _redondear(horas_normales)
    horas_efectivas_total = _redondear(horas_efectivas_total)
    horas_extras_brutas_total = _redondear(horas_extras_brutas_total)
    horas_faltantes_total = _redondear(horas_faltantes_total)
    horas_nocturnas_total = _redondear(horas_nocturnas_total)
    horas_festivas_total = _redondear(horas_festivas_total)
    horas_esperadas_total = _redondear(horas_esperadas_total)

    if not config or config.tipo_pago in ('por_dia', 'salario_fijo'):
        horas_compensadas = _redondear(
            min(horas_extras_brutas_total, horas_faltantes_total)
        )
        horas_extras = _redondear(
            horas_extras_brutas_total - horas_compensadas
        )
        horas_faltantes_sin_cubrir = _redondear(
            horas_faltantes_total - horas_compensadas
        )
    else:
        horas_compensadas = CERO
        horas_extras = horas_extras_brutas_total
        horas_faltantes_sin_cubrir = CERO

    dias_periodo = (fecha_fin - fecha_inicio).days + 1
    if config:
        valor_dia = Decimal(config.valor_dia or 0)
        salario_mensual = Decimal(config.salario_mensual or 0)
        valor_hora_normal = Decimal(config.valor_hora_normal or 0)
        valor_hora_extra = Decimal(config.valor_hora_extra or 0)
        recargo_nocturno_pct = Decimal(config.recargo_nocturno_porcentaje or 0)
        recargo_festivo_pct = Decimal(config.recargo_festivo_porcentaje or 0)
        tipo_pago = config.tipo_pago
    else:
        valor_dia = CERO
        salario_mensual = CERO
        valor_hora_normal = CERO
        valor_hora_extra = CERO
        recargo_nocturno_pct = CERO
        recargo_festivo_pct = CERO
        tipo_pago = None

    if tipo_pago == 'por_dia':
        monto_base = valor_dia * Decimal(dias_trabajados)
    elif tipo_pago == 'salario_fijo':
        monto_base = _redondear(
            salario_mensual * Decimal(dias_periodo) / Decimal('30')
        )
    else:
        monto_base = valor_hora_normal * horas_normales

    if valor_hora_normal > 0:
        tarifa_hora_base = valor_hora_normal
    elif tipo_pago == 'por_dia' and valor_dia > 0 and limite_diario > 0:
        tarifa_hora_base = valor_dia / limite_diario
    elif (
        tipo_pago == 'salario_fijo'
        and salario_mensual > 0
        and limite_diario > 0
    ):
        tarifa_hora_base = salario_mensual / (
            limite_diario * Decimal('30')
        )
    else:
        tarifa_hora_base = CERO
    tarifa_hora_base = _redondear(tarifa_hora_base)

    monto_extras = _redondear(valor_hora_extra * horas_extras)
    monto_recargo_nocturno = CERO
    if tarifa_hora_base > 0 and recargo_nocturno_pct > 0:
        monto_recargo_nocturno = _redondear(
            tarifa_hora_base
            * horas_nocturnas_total
            * recargo_nocturno_pct
            / CIEN
        )
    monto_recargo_festivo = CERO
    if tarifa_hora_base > 0 and recargo_festivo_pct > 0:
        monto_recargo_festivo = _redondear(
            tarifa_hora_base
            * horas_festivas_total
            * recargo_festivo_pct
            / CIEN
        )
    monto_descuento_faltantes = CERO
    if horas_faltantes_sin_cubrir > 0 and tarifa_hora_base > 0:
        monto_descuento_faltantes = _redondear(
            tarifa_hora_base * horas_faltantes_sin_cubrir
        )

    bruto = _redondear(
        monto_base
        + monto_extras
        + monto_recargo_nocturno
        + monto_recargo_festivo
    )

    descuentos = list(Descuento.objects.filter(
        usuario=usuario,
        fecha_aplicacion__gte=fecha_inicio,
        fecha_aplicacion__lte=fecha_fin,
        activo=True,
    ))
    total_descuentos = sum(
        (Decimal(descuento.monto) for descuento in descuentos),
        CERO,
    )
    detalles_descuentos = [
        {
            'tipo': descuento.tipo,
            'monto': float(descuento.monto),
            'descripcion': descuento.descripcion,
        }
        for descuento in descuentos
    ]
    if monto_descuento_faltantes > 0:
        detalles_descuentos.append({
            'tipo': 'horas_faltantes',
            'monto': float(monto_descuento_faltantes),
            'descripcion': (
                f'Horas faltantes sin cubrir ({horas_faltantes_sin_cubrir} h)'
            ),
        })
        total_descuentos += monto_descuento_faltantes

    total_descuentos = _redondear(total_descuentos)
    neto = _redondear(bruto - total_descuentos)

    return {
        'horas_normales': horas_normales,
        'horas_extras': horas_extras,
        'horas_extras_brutas': horas_extras_brutas_total,
        'horas_faltantes': horas_faltantes_total,
        'horas_compensadas': horas_compensadas,
        'horas_faltantes_sin_cubrir': horas_faltantes_sin_cubrir,
        'horas_efectivas': horas_efectivas_total,
        'horas_esperadas': horas_esperadas_total,
        'horas_nocturnas': horas_nocturnas_total,
        'horas_festivas': horas_festivas_total,
        'limite_diario': limite_diario,
        'tarifa_hora_base': tarifa_hora_base,
        'monto_descuento_faltantes': monto_descuento_faltantes,
        'dias_trabajados': dias_trabajados,
        'dias_descanso': dias_descanso,
        'bruto': bruto,
        'total_descuentos': total_descuentos,
        'neto': neto,
        'detalles': {
            'config': (
                {
                    'tipo_pago': config.tipo_pago,
                    'valor_dia': float(valor_dia),
                    'salario_mensual': float(salario_mensual),
                    'valor_hora_normal': float(valor_hora_normal),
                    'valor_hora_extra': float(valor_hora_extra),
                }
                if config
                else None
            ),
            'monto_base': float(monto_base),
            'monto_extras': float(monto_extras),
            'monto_recargo_nocturno': float(monto_recargo_nocturno),
            'monto_recargo_festivo': float(monto_recargo_festivo),
            'horas_esperadas': float(horas_esperadas_total),
            'horas_efectivas': float(horas_efectivas_total),
            'horas_extras_brutas': float(horas_extras_brutas_total),
            'horas_faltantes': float(horas_faltantes_total),
            'horas_compensadas': float(horas_compensadas),
            'horas_faltantes_sin_cubrir': float(horas_faltantes_sin_cubrir),
            'tarifa_hora_base': float(tarifa_hora_base),
            'monto_descuento_faltantes': float(monto_descuento_faltantes),
            'limite_diario': float(limite_diario),
            'dias': detalle_dias,
            'descuentos': detalles_descuentos,
        },
    }
