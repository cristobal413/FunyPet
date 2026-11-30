import logging
import math
import secrets
import uuid
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from django.contrib.auth import login as auth_login
from django.contrib.auth import views as auth_views
from django.db.models import Q, Sum
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST
from requests.exceptions import RequestException
from transbank.common.integration_api_keys import IntegrationApiKeys
from transbank.common.integration_commerce_codes import IntegrationCommerceCodes
from transbank.error.transbank_error import TransbankError
from transbank.webpay.webpay_plus.transaction import Transaction
from .forms import CitaPeluqueriaForm, RegistroClienteForm
from .models import CitaPeluqueria, Medicamento, Producto, RegistroCliente, ServicioPeluqueria, TipoMascota


logger = logging.getLogger(__name__)
COSTO_DESPACHO_DOMICILIO = 3500
PORCENTAJE_DESCUENTO_USUARIO = 35


def registros_del_cliente(request):
    registros = RegistroCliente.objects.all()
    filtros = []
    if request.user.is_authenticated:
        filtros.append(Q(usuario=request.user))
    if request.session.session_key:
        filtros.append(Q(session_key=request.session.session_key))
    if not filtros:
        return registros.none()

    filtro = filtros[0]
    for siguiente_filtro in filtros[1:]:
        filtro |= siguiente_filtro
    return registros.filter(filtro)


def asociar_registros_de_sesion(request, usuario):
    session_key = request.session.session_key
    if session_key:
        RegistroCliente.objects.filter(
            session_key=session_key,
            usuario__isnull=True,
        ).update(usuario=usuario)


def registrar_actividad(request, categoria, detalle, total=None, nombre_cliente=None):
    session_key = request.session.session_key
    if not session_key:
        request.session.create()
        session_key = request.session.session_key

    return RegistroCliente.objects.create(
        usuario=request.user if request.user.is_authenticated else None,
        session_key=session_key,
        nombre_cliente=nombre_cliente or (
            request.user.username if request.user.is_authenticated else 'Cliente invitado'
        ),
        categoria=categoria,
        detalle=detalle,
        total=total,
    )


def index(request):
    """Vista principal con acceso a los módulos del proyecto."""
    return render(request, 'Gestiones/index.html')


def registro_cliente(request):
    if request.user.is_authenticated:
        return redirect('inventario_carrito')

    form = RegistroClienteForm(data=request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        usuario = form.save()
        asociar_registros_de_sesion(request, usuario)
        auth_login(request, usuario)
        return redirect('inventario_carrito')

    return render(request, 'registration/registro.html', {'form': form})


class InicioSesionView(auth_views.LoginView):
    template_name = 'registration/login.html'

    def form_valid(self, form):
        asociar_registros_de_sesion(self.request, form.get_user())
        return super().form_valid(form)


def modulo_inventario_carrito(request):
    """
    Módulo 1: Multiplicación de matrices y vectores (C = V * M)
    Calcula el costo del carrito de compras aplicando las cantidades seleccionadas (Vector V)
    sobre la matriz de productos e inventario (Matriz M).
    """
    tipos_mascota = TipoMascota.objects.order_by('nombre')
    mascota_id = request.POST.get('mascota', '') if request.method == 'POST' else request.GET.get('mascota', '')
    mascota_seleccionada = None
    productos = Producto.objects.all()
    total_carrito = 0
    subtotal_carrito = 0
    descuento_carrito = 0
    costo_despacho = 0
    detalle_compra = []
    registro_pago = None
    error = None
    tipo_despacho = request.POST.get('tipo_despacho', '') if request.method == 'POST' else ''
    direccion_despacho = request.POST.get('direccion_despacho', '').strip() if request.method == 'POST' else ''

    if mascota_id:
        try:
            mascota_seleccionada = TipoMascota.objects.get(pk=mascota_id)
        except (TypeError, ValueError, TipoMascota.DoesNotExist):
            error = 'El tipo de mascota seleccionado no existe.'
            productos = Producto.objects.none()
        else:
            productos = productos.filter(
                Q(mascotas__isnull=True) | Q(mascotas=mascota_seleccionada)
            ).distinct()

    if request.method == 'POST':
        vector_cantidades = []
        if tipo_despacho not in ('retiro', 'domicilio'):
            error = 'Selecciona un tipo de despacho válido.'
        elif tipo_despacho == 'domicilio' and not direccion_despacho:
            error = 'Ingresa la dirección para el despacho a domicilio.'

        if error is None:
            for p in productos:
                cantidad_str = request.POST.get(f'producto_{p.id}', '0')
                try:
                    cantidad = int(cantidad_str)
                except (TypeError, ValueError):
                    error = 'Ingresa cantidades enteras iguales o mayores que cero.'
                    break

                if cantidad < 0:
                    error = 'Ingresa cantidades enteras iguales o mayores que cero.'
                    break

                if cantidad > p.stock:
                    error = f'No hay stock suficiente de {p.nombre}.'
                    break

                vector_cantidades.append(cantidad)

        if error is None:
            # Aplicando la lógica matricial C = V * M
            for i, p in enumerate(productos):
                cant = vector_cantidades[i]
                if cant > 0:
                    subtotal = cant * p.precio_unitario
                    total_carrito += subtotal
                    detalle_compra.append({
                        'nombre': p.nombre,
                        'categoria': p.categoria,
                        'precio': p.precio_unitario,
                        'cantidad': cant,
                        'subtotal': subtotal
                    })
            subtotal_carrito = total_carrito
            if request.user.is_authenticated and detalle_compra:
                descuento_carrito = (subtotal_carrito * PORCENTAJE_DESCUENTO_USUARIO + 50) // 100
                total_carrito -= descuento_carrito
            if detalle_compra and tipo_despacho == 'domicilio':
                costo_despacho = COSTO_DESPACHO_DOMICILIO
                total_carrito += costo_despacho
            if detalle_compra:
                registro_pago = registrar_actividad(
                    request,
                    'insumo',
                    {
                        'productos': detalle_compra,
                        'tipo_despacho': tipo_despacho,
                    },
                    total=total_carrito,
                )

    context = {
        'productos': productos,
        'tipos_mascota': tipos_mascota,
        'mascota_seleccionada': mascota_seleccionada,
        'detalle_compra': detalle_compra,
        'tipo_despacho': tipo_despacho,
        'direccion_despacho': direccion_despacho,
        'subtotal_carrito': subtotal_carrito,
        'descuento_carrito': descuento_carrito,
        'porcentaje_descuento': PORCENTAJE_DESCUENTO_USUARIO,
        'costo_despacho': costo_despacho,
        'total_carrito': total_carrito,
        'error': error,
        'registro_pago': registro_pago,
    }
    return render(request, 'Gestiones/inventario_carrito.html', context)


def modulo_cotizador_medicamentos(request):
    """Calcula una cantidad según el peso y la dosis prescrita para el medicamento."""
    medicamentos = Medicamento.objects.filter(
        dosis_recomendada__gt=0,
        concentracion__gt=0,
        precio__gt=0,
    ).filter(
        Q(presentacion='liquido', volumen_ml__gt=0)
        | Q(presentacion='comprimido', unidades_envase__gt=0)
    ).order_by('nombre')
    resultado_cotizacion = None
    registro_pago = None
    error = None

    if request.method == 'POST':
        med_id = request.POST.get('medicamento')
        try:
            med_id = int(med_id)
            peso_kg = Decimal(request.POST.get('peso_kg', ''))
        except (TypeError, ValueError, InvalidOperation):
            error = 'Selecciona un medicamento e ingresa un peso válido.'
        else:
            if not peso_kg.is_finite() or peso_kg <= 0:
                error = 'El peso debe ser un número mayor que cero.'
            else:
                medicamento_seleccionado = medicamentos.filter(id=med_id).first()
                if medicamento_seleccionado is None:
                    error = 'El medicamento no existe o no tiene una dosis y concentración configuradas.'
                else:
                    dosis_mg_kg = Decimal(str(medicamento_seleccionado.dosis_recomendada))
                    dosis_total_mg = peso_kg * dosis_mg_kg
                    cantidad = dosis_total_mg / medicamento_seleccionado.concentracion
                    if medicamento_seleccionado.presentacion == 'liquido':
                        unidad = 'ml'
                        concentracion_unidad = 'mg/ml'
                        costo_por_unidad = (
                            Decimal(medicamento_seleccionado.precio)
                            / medicamento_seleccionado.volumen_ml
                        )
                    else:
                        unidad = 'comprimidos'
                        concentracion_unidad = 'mg/comprimido'
                        costo_por_unidad = (
                            Decimal(medicamento_seleccionado.precio)
                            / medicamento_seleccionado.unidades_envase
                        )
                    costo_total = (cantidad * costo_por_unidad).quantize(
                        Decimal('0.01'), rounding=ROUND_HALF_UP
                    )
                    resultado_cotizacion = {
                        'nombre': medicamento_seleccionado.nombre,
                        'peso_kg': peso_kg,
                        'dosis_mg_kg': dosis_mg_kg,
                        'dosis_total_mg': dosis_total_mg,
                        'cantidad': cantidad,
                        'unidad': unidad,
                        'concentracion': medicamento_seleccionado.concentracion,
                        'concentracion_unidad': concentracion_unidad,
                        'volumen_ml': medicamento_seleccionado.volumen_ml,
                        'unidades_envase': medicamento_seleccionado.unidades_envase,
                        'precio_envase': medicamento_seleccionado.precio,
                        'costo_total': costo_total,
                    }
                    registro_pago = registrar_actividad(
                        request,
                        'medicamento',
                        {
                            'medicamento': medicamento_seleccionado.nombre,
                            'peso_kg': str(peso_kg),
                            'dosis_mg_kg': str(dosis_mg_kg),
                            'dosis_total_mg': str(dosis_total_mg),
                            'cantidad': str(cantidad),
                            'unidad': unidad,
                            'concentracion': str(medicamento_seleccionado.concentracion),
                            'concentracion_unidad': concentracion_unidad,
                            'precio_envase': medicamento_seleccionado.precio,
                        },
                        total=costo_total,
                    )

    context = {
        'medicamentos': medicamentos,
        'resultado': resultado_cotizacion,
        'error': error,
        'registro_pago': registro_pago,
    }
    return render(request, 'Gestiones/cotizador_medicamentos.html', context)


def modulo_peluqueria(request):
    """
    Módulo 3: Estimación conjunta de tiempo y costo de peluquería según servicios y peso.
    """
    servicios = ServicioPeluqueria.objects.all()
    estimacion = None
    error = None
    selected_servicio_ids = []
    form_cita = CitaPeluqueriaForm()
    cita_guardada = False
    registro_pago = None

    if request.method == 'POST':
        selected_servicio_ids = request.POST.getlist('servicios')
        peso_str = request.POST.get('peso_peluqueria', '')

        if not selected_servicio_ids:
            error = 'Selecciona al menos un servicio.'
        else:
            try:
                selected_servicio_ids = [int(servicio_id) for servicio_id in selected_servicio_ids]
                peso = float(peso_str)
            except (TypeError, ValueError):
                error = 'Selecciona servicios válidos e ingresa un peso válido.'

            if error is None and (not math.isfinite(peso) or peso <= 0):
                error = 'El peso debe ser un número mayor que cero.'

            if error is None:
                servicios_seleccionados = list(servicios.filter(id__in=selected_servicio_ids))
                if len(servicios_seleccionados) != len(set(selected_servicio_ids)):
                    error = 'Uno o más servicios seleccionados no existen.'
                else:
                    # Factor de ajuste según el peso de la mascota
                    factor_peso = 1.0 if peso <= 10 else (1.3 if peso <= 25 else 1.6)
                    detalle_servicios = []
                    for servicio in servicios_seleccionados:
                        detalle_servicios.append({
                            'nombre': servicio.nombre,
                            'descripcion': servicio.descripcion,
                            'precio_final': int(servicio.precio_base * factor_peso),
                            'tiempo_final': int(servicio.tiempo_base_minutos * factor_peso),
                        })

                    estimacion = {
                        'servicios': detalle_servicios,
                        'peso': peso,
                        'precio_final': sum(servicio['precio_final'] for servicio in detalle_servicios),
                        'tiempo_final': sum(servicio['tiempo_final'] for servicio in detalle_servicios),
                    }

        if request.POST.get('accion') == 'guardar_cita':
            form_cita = CitaPeluqueriaForm(request.POST)
            if estimacion is not None and error is None and form_cita.is_valid():
                cita = form_cita.save(commit=False)
                cita.peso_mascota = peso
                cita.precio_estimado = estimacion['precio_final']
                cita.tiempo_estimado_minutos = estimacion['tiempo_final']
                cita.save()
                cita.servicios.set(servicios_seleccionados)
                registro_pago = registrar_actividad(
                    request,
                    'peluqueria',
                    {
                        'mascota': cita.nombre_mascota,
                        'servicios': [servicio.nombre for servicio in servicios_seleccionados],
                        'peso_kg': peso,
                        'fecha': cita.fecha.isoformat(),
                        'hora': cita.hora.strftime('%H:%M'),
                    },
                    total=cita.precio_estimado,
                    nombre_cliente=cita.nombre_dueno,
                )
                cita_guardada = True

    context = {
        'servicios': servicios,
        'estimacion': estimacion,
        'error': error,
        'selected_servicio_ids': selected_servicio_ids,
        'form_cita': form_cita,
        'cita_guardada': cita_guardada,
        'registro_pago': registro_pago,
    }
    return render(request, 'Gestiones/peluqueria.html', context)


def historial_cliente(request):
    registros = registros_del_cliente(request)
    total_historial = registros.aggregate(total=Sum('total'))['total'] or Decimal('0.00')
    return render(request, 'Gestiones/historial_cliente.html', {
        'registros': registros,
        'total_historial': total_historial,
    })


def resultado_webpay(request, estado, mensaje, registro=None, status=200):
    return render(request, 'Gestiones/webpay_resultado.html', {
        'estado': estado,
        'mensaje': mensaje,
        'registro': registro,
    }, status=status)


@require_POST
def iniciar_webpay(request):
    try:
        registro_id = int(request.POST.get('registro_id', ''))
    except (TypeError, ValueError):
        return HttpResponseBadRequest('Registro de pago inválido.')

    registro = get_object_or_404(registros_del_cliente(request), pk=registro_id)
    if registro.estado_pago == 'pagado':
        return resultado_webpay(
            request,
            'pagado',
            'Este registro ya fue aprobado en el ambiente de pruebas.',
            registro,
            status=409,
        )
    if registro.estado_pago == 'pendiente' or (
        registro.estado_pago == 'error' and registro.token_webpay
    ):
        return resultado_webpay(
            request,
            registro.estado_pago,
            'Ya existe una transacción de Webpay pendiente o que requiere revisión.',
            registro,
            status=409,
        )
    if registro.total is None or registro.total <= 0:
        return resultado_webpay(
            request,
            'error',
            'El total debe ser mayor que cero para iniciar el pago.',
            registro,
            status=400,
        )

    orden_compra = secrets.token_hex(13)
    session_id = uuid.uuid4().hex
    return_url = request.build_absolute_uri(reverse('webpay_retorno'))
    transaction = Transaction.build_for_integration(
        IntegrationCommerceCodes.WEBPAY_PLUS,
        IntegrationApiKeys.WEBPAY,
    )

    try:
        respuesta = transaction.create(
            orden_compra,
            session_id,
            float(registro.total),
            return_url,
        )
    except (TransbankError, RequestException):
        logger.exception('No se pudo iniciar Webpay para el registro %s', registro.pk)
        registro.estado_pago = 'error'
        registro.orden_webpay = ''
        registro.token_webpay = ''
        registro.sesion_webpay = ''
        registro.save(update_fields=(
            'estado_pago',
            'orden_webpay',
            'token_webpay',
            'sesion_webpay',
        ))
        return resultado_webpay(
            request,
            'error',
            'No se pudo iniciar la transacción de prueba con Webpay. Intenta nuevamente.',
            registro,
            status=502,
        )

    token = respuesta.get('token')
    webpay_url = respuesta.get('url')
    if not token or not webpay_url:
        logger.error('Webpay devolvió una respuesta incompleta para el registro %s', registro.pk)
        registro.estado_pago = 'error'
        registro.orden_webpay = ''
        registro.token_webpay = ''
        registro.sesion_webpay = ''
        registro.save(update_fields=(
            'estado_pago',
            'orden_webpay',
            'token_webpay',
            'sesion_webpay',
        ))
        return resultado_webpay(
            request,
            'error',
            'Webpay no devolvió los datos necesarios para continuar.',
            registro,
            status=502,
        )

    registro.estado_pago = 'pendiente'
    registro.orden_webpay = orden_compra
    registro.token_webpay = token
    registro.sesion_webpay = session_id
    registro.save(update_fields=(
        'estado_pago',
        'orden_webpay',
        'token_webpay',
        'sesion_webpay',
    ))
    return render(request, 'Gestiones/webpay_redireccion.html', {
        'webpay_url': webpay_url,
        'token': token,
    })


@csrf_exempt
@require_http_methods(['GET', 'POST'])
def webpay_retorno(request):
    parametros = request.POST if request.method == 'POST' else request.GET
    token = parametros.get('token_ws')
    token_anulacion = parametros.get('TBK_TOKEN')
    orden_compra = parametros.get('TBK_ORDEN_COMPRA')
    if token:
        registro = RegistroCliente.objects.filter(token_webpay=token).first()
        if registro is None:
            return resultado_webpay(
                request,
                'error',
                'No se pudo validar el retorno de Webpay.',
                status=400,
            )
        orden_compra = registro.orden_webpay
    elif orden_compra:
        registro = RegistroCliente.objects.filter(
            orden_webpay=orden_compra,
            estado_pago='pendiente',
        ).first()
        if registro is None:
            return resultado_webpay(
                request,
                'error',
                'No se encontró el registro pendiente de pago.',
                status=404,
            )
        if token_anulacion and registro.token_webpay != token_anulacion:
            return resultado_webpay(
                request,
                'error',
                'El token de anulación no corresponde a esta transacción.',
                registro,
                status=400,
            )
        session_id = parametros.get('TBK_ID_SESION')
        if session_id and registro.sesion_webpay != session_id:
            return resultado_webpay(
                request,
                'error',
                'La sesión de retorno no corresponde a esta transacción.',
                registro,
                status=400,
            )
        registro.estado_pago = 'cancelado'
        registro.token_webpay = ''
        registro.sesion_webpay = ''
        registro.save(update_fields=('estado_pago', 'token_webpay', 'sesion_webpay'))
        return resultado_webpay(
            request,
            'cancelado',
            'El pago no se completó. No se realizó ningún cobro.',
            registro,
        )
    else:
        return resultado_webpay(
            request,
            'error',
            'Webpay no entregó información para identificar la transacción.',
            status=400,
        )

    if registro.estado_pago == 'pagado':
        return resultado_webpay(
            request,
            'pagado',
            'Este pago ya fue aprobado en Webpay de pruebas.',
            registro,
        )
    if registro.estado_pago != 'pendiente':
        return resultado_webpay(
            request,
            'error',
            'Esta transacción ya no está pendiente de confirmación.',
            registro,
            status=409,
        )

    transaction = Transaction.build_for_integration(
        IntegrationCommerceCodes.WEBPAY_PLUS,
        IntegrationApiKeys.WEBPAY,
    )
    try:
        respuesta = transaction.commit(token)
    except (TransbankError, RequestException):
        logger.exception('No se pudo confirmar Webpay para el registro %s', registro.pk)
        registro.estado_pago = 'error'
        registro.save(update_fields=('estado_pago',))
        return resultado_webpay(
            request,
            'error',
            'No se pudo confirmar la transacción con Webpay. Revisa el historial antes de reintentar.',
            registro,
            status=502,
        )

    try:
        monto_confirmado = Decimal(str(respuesta.get('amount')))
        monto_esperado = Decimal(str(float(registro.total)))
    except (InvalidOperation, TypeError, ValueError):
        monto_confirmado = None
        monto_esperado = None

    if (
        respuesta.get('buy_order') != orden_compra
        or respuesta.get('session_id') != registro.sesion_webpay
        or monto_confirmado is None
        or monto_confirmado != monto_esperado
    ):
        logger.error('Webpay devolvió datos que no coinciden para el registro %s', registro.pk)
        registro.estado_pago = 'error'
        registro.save(update_fields=('estado_pago',))
        estado = 'error'
        mensaje = 'La respuesta de Webpay no coincide con el monto u orden de compra.'
    elif respuesta.get('status') == 'AUTHORIZED' and respuesta.get('response_code') in (0, '0'):
        registro.estado_pago = 'pagado'
        registro.token_webpay = ''
        registro.sesion_webpay = ''
        estado = 'pagado'
        mensaje = 'El pago fue aprobado en Webpay de pruebas. No se realizó ningún cobro real.'
    else:
        registro.estado_pago = 'rechazado'
        registro.token_webpay = ''
        registro.sesion_webpay = ''
        estado = 'rechazado'
        mensaje = 'Webpay no aprobó el pago. No se realizó ningún cobro.'

    registro.save(update_fields=('estado_pago', 'token_webpay', 'sesion_webpay'))
    return resultado_webpay(request, estado, mensaje, registro)