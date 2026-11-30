from decimal import Decimal
from unittest.mock import patch

from django.test import Client
from django.test import TestCase
from django.urls import reverse
from transbank.common.integration_api_keys import IntegrationApiKeys
from transbank.common.integration_commerce_codes import IntegrationCommerceCodes

from .models import Producto, RegistroCliente


class WebpayTests(TestCase):
    def crear_registro_de_insumos(self):
        producto = Producto.objects.create(
            nombre='Alimento',
            categoria='Alimento',
            precio_unitario=10000,
            stock=2,
        )
        self.client.post(reverse('inventario_carrito'), {
            'tipo_despacho': 'retiro',
            f'producto_{producto.id}': '1',
        })
        return RegistroCliente.objects.get(categoria='insumo')

    @patch('Gestiones.views.Transaction.build_for_integration')
    def test_inicia_checkout_webpay_con_credenciales_de_prueba(self, build_transaction):
        registro = self.crear_registro_de_insumos()
        transaction = build_transaction.return_value
        transaction.create.return_value = {
            'token': 'token-de-prueba',
            'url': 'https://webpay3gint.transbank.cl/webpayserver/initTransaction',
        }

        response = self.client.post(reverse('webpay_iniciar'), {
            'registro_id': registro.pk,
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'token_ws')
        self.assertContains(response, 'token-de-prueba')
        self.assertContains(response, 'webpay3gint.transbank.cl')
        build_transaction.assert_called_once_with(
            IntegrationCommerceCodes.WEBPAY_PLUS,
            IntegrationApiKeys.WEBPAY,
        )
        transaction.create.assert_called_once()
        registro.refresh_from_db()
        self.assertEqual(registro.estado_pago, 'pendiente')
        self.assertTrue(registro.orden_webpay)
        self.assertEqual(registro.token_webpay, 'token-de-prueba')

    @patch('Gestiones.views.Transaction.build_for_integration')
    def test_confirma_pago_aprobado_y_actualiza_el_historial(self, build_transaction):
        registro = self.crear_registro_de_insumos()
        transaction = build_transaction.return_value
        transaction.create.return_value = {
            'token': 'token-aprobado',
            'url': 'https://webpay3gint.transbank.cl/webpayserver/initTransaction',
        }
        transaction.commit.return_value = {
            'status': 'AUTHORIZED',
            'response_code': 0,
            'buy_order': 'orden-de-prueba',
            'session_id': 'sesion-de-prueba',
            'amount': 10000.0,
        }
        self.client.post(reverse('webpay_iniciar'), {'registro_id': registro.pk})
        registro.refresh_from_db()
        transaction.commit.return_value['buy_order'] = registro.orden_webpay
        transaction.commit.return_value['session_id'] = registro.sesion_webpay

        response = Client().post(reverse('webpay_retorno'), {
            'token_ws': 'token-aprobado',
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Pago aprobado en pruebas')
        registro.refresh_from_db()
        self.assertEqual(registro.estado_pago, 'pagado')
        self.assertEqual(registro.token_webpay, '')
        self.assertContains(self.client.get(reverse('historial_cliente')), 'Aprobado en pruebas')
        transaction.commit.assert_called_once_with('token-aprobado')

    @patch('Gestiones.views.Transaction.build_for_integration')
    def test_registra_cancelacion_del_checkout_webpay(self, build_transaction):
        registro = self.crear_registro_de_insumos()
        transaction = build_transaction.return_value
        transaction.create.return_value = {
            'token': 'token-cancelado',
            'url': 'https://webpay3gint.transbank.cl/webpayserver/initTransaction',
        }
        self.client.post(reverse('webpay_iniciar'), {'registro_id': registro.pk})
        registro.refresh_from_db()

        response = self.client.post(reverse('webpay_retorno'), {
            'TBK_TOKEN': 'token-cancelado',
            'TBK_ORDEN_COMPRA': registro.orden_webpay,
            'TBK_ID_SESION': registro.sesion_webpay,
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Pago cancelado')
        registro.refresh_from_db()
        self.assertEqual(registro.estado_pago, 'cancelado')
        transaction.commit.assert_not_called()

    @patch('Gestiones.views.Transaction.build_for_integration')
    def test_no_permite_pagar_un_registro_de_otra_sesion(self, build_transaction):
        registro = RegistroCliente.objects.create(
            nombre_cliente='Otra persona',
            categoria='insumo',
            detalle=[],
            total=Decimal('1000'),
            session_key='sesion-ajena',
        )

        response = self.client.post(reverse('webpay_iniciar'), {
            'registro_id': registro.pk,
        })

        self.assertEqual(response.status_code, 404)
        build_transaction.assert_not_called()
