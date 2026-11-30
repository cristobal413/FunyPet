from decimal import Decimal

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Medicamento, RegistroCliente


class MedicamentoAdminTests(TestCase):
    def test_admin_crea_medicamento_con_presentacion_concentracion_y_dosis(self):
        usuario = get_user_model().objects.create_superuser(
            username='admin',
            email='admin@example.com',
            password='clave-segura-123',
        )
        self.client.force_login(usuario)

        response = self.client.post(reverse('admin:Gestiones_medicamento_add'), {
            'nombre': 'Jarabe',
            'presentacion': 'liquido',
            'concentracion': '20.0000',
            'dosis_recomendada': '10',
            'volumen_ml': '100.00',
            'precio': '15000',
            '_save': 'Guardar',
        })

        self.assertEqual(response.status_code, 302)
        medicamento = Medicamento.objects.get(nombre='Jarabe')
        self.assertEqual(medicamento.presentacion, 'liquido')
        self.assertEqual(medicamento.concentracion, Decimal('20.0000'))
        self.assertEqual(medicamento.dosis_recomendada, 10)
        self.assertEqual(medicamento.volumen_ml, Decimal('100.00'))
        self.assertEqual(medicamento.precio, 15000)
        self.assertIsNone(medicamento.costo_por_mg)

    def test_admin_muestra_datos_necesarios_para_calcular_dosis(self):
        medicamento_admin = admin.site._registry[Medicamento]

        self.assertEqual(medicamento_admin.fields, (
            'nombre',
            'presentacion',
            'concentracion',
            'dosis_recomendada',
            'volumen_ml',
            'unidades_envase',
            'precio',
        ))


class CotizadorMedicamentosTests(TestCase):
    def test_calcula_dosis_liquida_y_costo_segun_el_peso(self):
        medicamento = Medicamento.objects.create(
            nombre='Jarabe',
            presentacion='liquido',
            concentracion=Decimal('20.0000'),
            dosis_recomendada=10,
            volumen_ml=Decimal('100.00'),
            precio=15000,
        )

        response = self.client.post(reverse('cotizador_medicamentos'), {
            'medicamento': medicamento.id,
            'peso_kg': '5',
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['resultado']['dosis_total_mg'], Decimal('50'))
        self.assertEqual(response.context['resultado']['cantidad'], Decimal('2.5'))
        self.assertEqual(response.context['resultado']['unidad'], 'ml')
        self.assertEqual(response.context['resultado']['costo_total'], Decimal('375.00'))

    def test_calcula_fraccion_de_comprimido_y_costo_por_unidad(self):
        medicamento = Medicamento.objects.create(
            nombre='Comprimido',
            presentacion='comprimido',
            concentracion=Decimal('50.0000'),
            dosis_recomendada=10,
            unidades_envase=24,
            precio=12000,
        )

        response = self.client.post(reverse('cotizador_medicamentos'), {
            'medicamento': medicamento.id,
            'peso_kg': '2.5',
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['resultado']['cantidad'], Decimal('0.5'))
        self.assertEqual(response.context['resultado']['unidad'], 'comprimidos')
        self.assertEqual(response.context['resultado']['costo_total'], Decimal('250.00'))

    def test_no_calcula_si_el_peso_no_es_positivo_y_finito(self):
        medicamento = Medicamento.objects.create(
            nombre='Jarabe',
            concentracion=Decimal('20.0000'),
            dosis_recomendada=10,
            volumen_ml=Decimal('100.00'),
            precio=15000,
        )

        response = self.client.post(reverse('cotizador_medicamentos'), {
            'medicamento': medicamento.id,
            'peso_kg': 'NaN',
        })

        self.assertIsNone(response.context['resultado'])
        self.assertFalse(RegistroCliente.objects.filter(categoria='medicamento').exists())

    def test_no_ofrece_medicamentos_sin_concentracion_o_dosis_configurada(self):
        Medicamento.objects.create(
            nombre='Sin indicación',
            volumen_ml=Decimal('100.00'),
            precio=15000,
        )

        response = self.client.get(reverse('cotizador_medicamentos'))

        self.assertContains(response, 'No hay medicamentos configurados')
