from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Medicamento, Producto, RegistroCliente, ServicioPeluqueria


class HistorialClienteTests(TestCase):
    def test_registra_calculo_de_insumos_y_lo_muestra_en_historial(self):
        producto = Producto.objects.create(
            nombre='Alimento premium',
            categoria='Alimento',
            precio_unitario=10000,
            stock=3,
        )

        response = self.client.post(reverse('inventario_carrito'), {
            'tipo_despacho': 'retiro',
            f'producto_{producto.id}': '2',
        })

        registro = RegistroCliente.objects.get(categoria='insumo')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(registro.detalle['productos'][0]['cantidad'], 2)
        self.assertEqual(registro.total, Decimal('20000'))
        self.assertTrue(registro.session_key)
        self.assertContains(response, 'Continuar a Webpay')
        historial = self.client.get(reverse('historial_cliente'))
        self.assertContains(historial, 'Alimento premium')

    def test_registra_cotizacion_exitosa_de_medicamento(self):
        medicamento = Medicamento.objects.create(
            nombre='Jarabe veterinario',
            presentacion='liquido',
            concentracion=Decimal('50.0000'),
            dosis_recomendada=10,
            volumen_ml=Decimal('100.00'),
            precio=15000,
        )

        response = self.client.post(reverse('cotizador_medicamentos'), {
            'medicamento': medicamento.id,
            'peso_kg': '12.5',
        })

        registro = RegistroCliente.objects.get(categoria='medicamento')
        self.assertEqual(registro.detalle['medicamento'], 'Jarabe veterinario')
        self.assertEqual(registro.detalle['cantidad'], '2.5')
        self.assertEqual(registro.detalle['unidad'], 'ml')
        self.assertEqual(registro.total, Decimal('375.00'))
        self.assertContains(response, 'Continuar a Webpay')
        self.assertContains(self.client.get(reverse('historial_cliente')), 'Jarabe veterinario')

    def test_registra_cita_de_peluqueria_con_el_nombre_del_cliente(self):
        servicio = ServicioPeluqueria.objects.create(
            nombre='Baño',
            precio_base=12000,
            tiempo_base_minutos=45,
        )

        response = self.client.post(reverse('peluqueria'), {
            'accion': 'guardar_cita',
            'servicios': [servicio.id],
            'peso_peluqueria': '8',
            'nombre_dueno': 'Ana Pérez',
            'nombre_mascota': 'Luna',
            'telefono': '912345678',
            'correo_electronico': 'ana@example.com',
            'fecha': (timezone.localdate() + timedelta(days=1)).isoformat(),
            'hora': '10:30',
        })

        registro = RegistroCliente.objects.get(categoria='peluqueria')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(registro.nombre_cliente, 'Ana Pérez')
        self.assertEqual(registro.detalle['mascota'], 'Luna')
        self.assertEqual(registro.detalle['servicios'], ['Baño'])
        self.assertEqual(registro.total, Decimal('12000'))
        self.assertContains(response, 'Continuar a Webpay')
        self.assertContains(self.client.get(reverse('historial_cliente')), 'Luna')

    def test_historial_de_cuenta_incluye_sus_registros(self):
        usuario = get_user_model().objects.create_user(username='cliente', password='clave-segura-123')
        self.client.force_login(usuario)
        producto = Producto.objects.create(
            nombre='Juguete',
            categoria='Juguete',
            precio_unitario=2000,
            stock=1,
        )

        self.client.post(reverse('inventario_carrito'), {
            'tipo_despacho': 'retiro',
            f'producto_{producto.id}': '1',
        })

        registro = RegistroCliente.objects.get(categoria='insumo')
        self.assertEqual(registro.usuario, usuario)
        self.assertContains(self.client.get(reverse('historial_cliente')), 'Juguete')

    def test_historial_suma_solo_los_montos_visibles_para_el_cliente(self):
        session = self.client.session
        session['iniciar_historial'] = True
        session.save()
        RegistroCliente.objects.create(
            nombre_cliente='Cliente invitado',
            categoria='insumo',
            detalle=[],
            total=Decimal('12000.00'),
            session_key=session.session_key,
        )
        RegistroCliente.objects.create(
            nombre_cliente='Cliente invitado',
            categoria='medicamento',
            detalle=[],
            total=Decimal('375.00'),
            session_key=session.session_key,
        )
        RegistroCliente.objects.create(
            nombre_cliente='Otra persona',
            categoria='insumo',
            detalle=[],
            total=Decimal('8000.00'),
            session_key='otra-sesion',
        )

        response = self.client.get(reverse('historial_cliente'))

        self.assertEqual(response.context['total_historial'], Decimal('12375.00'))
        self.assertContains(response, '$12375')
        self.assertNotContains(response, '$20375')

    def test_historial_vacio_muestra_total_cero(self):
        response = self.client.get(reverse('historial_cliente'))

        self.assertEqual(response.context['total_historial'], Decimal('0.00'))
        self.assertContains(response, '$0.00')

    def test_no_registra_medicamento_si_la_cotizacion_es_invalida(self):
        self.client.post(reverse('cotizador_medicamentos'), {
            'medicamento': '',
            'dosis_ml': '0',
        })

        self.assertFalse(RegistroCliente.objects.exists())

    def test_historial_anonimo_se_conserva_al_crear_una_cuenta(self):
        producto = Producto.objects.create(
            nombre='Correa',
            categoria='Accesorio',
            precio_unitario=5000,
            stock=1,
        )
        self.client.post(reverse('inventario_carrito'), {
            'tipo_despacho': 'retiro',
            f'producto_{producto.id}': '1',
        })

        self.client.post(reverse('registro_cliente'), {
            'username': 'cliente',
            'password1': 'clave-segura-123',
            'password2': 'clave-segura-123',
        })

        registro = RegistroCliente.objects.get(categoria='insumo')
        self.assertEqual(registro.usuario.username, 'cliente')
        self.assertContains(self.client.get(reverse('historial_cliente')), 'Correa')
