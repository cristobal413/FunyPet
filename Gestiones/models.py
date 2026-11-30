from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class TipoMascota(models.Model):
    TIPOS = [
        ('Perro', 'Perro'),
        ('Gato', 'Gato'),
        ('Ave', 'Ave'),
        ('Conejo', 'Conejo'),
        ('Roedor', 'Roedor'),
        ('Reptil', 'Reptil'),
        ('Otro', 'Otro'),
    ]
    nombre = models.CharField(max_length=20, choices=TIPOS, unique=True)

    def __str__(self):
        return self.nombre


class Producto(models.Model):
    CATEGORIAS = [
        ('Alimento', 'Alimento'),
        ('Juguete', 'Juguete'),
        ('Accesorio', 'Accesorio'),
    ]
    nombre = models.CharField(max_length=100)
    categoria = models.CharField(max_length=20, choices=CATEGORIAS)
    precio_unitario = models.PositiveIntegerField(help_text="Precio en pesos chilenos (CLP)")
    stock = models.PositiveIntegerField(default=0)
    mascotas = models.ManyToManyField(TipoMascota, blank=True, related_name='productos')

    def __str__(self):
        return f"{self.nombre} (${self.precio_unitario})"


class Medicamento(models.Model):
    PRESENTACIONES = [
        ('liquido', 'Líquido'),
        ('comprimido', 'Comprimido'),
    ]

    nombre = models.CharField(max_length=100)
    presentacion = models.CharField(
        max_length=16,
        choices=PRESENTACIONES,
        default='liquido',
    )
    concentracion = models.DecimalField(
        'Concentración (mg por unidad)',
        max_digits=10,
        decimal_places=4,
        help_text='mg/ml para líquidos o mg/comprimido para comprimidos.',
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0.0001'))],
    )
    dosis_recomendada = models.FloatField(
        help_text="Dosis prescrita por veterinario en mg/kg",
        null=True,
        blank=True,
        validators=[MinValueValidator(0.0001)],
    )
    costo_por_mg = models.FloatField(
        help_text="Costo unitario por miligramo (CLP)",
        null=True,
        blank=True,
    )
    volumen_ml = models.DecimalField(
        "Contenido del envase (ml)",
        max_digits=8,
        decimal_places=2,
        help_text="Cantidad total de medicamento que trae el envase.",
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    unidades_envase = models.PositiveIntegerField(
        'Comprimidos por envase',
        help_text='Cantidad de comprimidos del envase; solo para presentación en comprimidos.',
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
    )
    precio = models.PositiveIntegerField(
        "Precio del envase (CLP)",
        help_text="Precio total del envase en pesos chilenos.",
        null=True,
        validators=[MinValueValidator(1)],
    )

    def __str__(self):
        return self.nombre


class ServicioPeluqueria(models.Model):
    nombre = models.CharField(max_length=100)
    descripcion = models.CharField("Descripción breve", max_length=250, blank=True)
    precio_base = models.PositiveIntegerField(help_text="Precio base en CLP")
    tiempo_base_minutos = models.PositiveIntegerField(help_text="Tiempo base en minutos")

    def __str__(self):
        return f"{self.nombre} - {self.tiempo_base_minutos} min"


class CitaPeluqueria(models.Model):
    nombre_dueno = models.CharField(max_length=100)
    nombre_mascota = models.CharField(max_length=100)
    telefono = models.CharField(max_length=20)
    correo_electronico = models.EmailField()
    fecha = models.DateField()
    hora = models.TimeField()
    peso_mascota = models.FloatField()
    servicios = models.ManyToManyField(ServicioPeluqueria, related_name='citas')
    precio_estimado = models.PositiveIntegerField()
    tiempo_estimado_minutos = models.PositiveIntegerField()
    creada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('fecha', 'hora')

    def __str__(self):
        return f"{self.nombre_mascota} - {self.fecha} {self.hora}"


class RegistroCliente(models.Model):
    CATEGORIAS = [
        ('insumo', 'Insumos'),
        ('medicamento', 'Medicamentos'),
        ('peluqueria', 'Peluquería'),
    ]
    ESTADOS_PAGO = [
        ('sin_iniciar', 'Sin iniciar'),
        ('pendiente', 'Pendiente en Webpay'),
        ('pagado', 'Aprobado en pruebas'),
        ('rechazado', 'Rechazado'),
        ('cancelado', 'Cancelado'),
        ('error', 'Error'),
    ]

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name='registros_cliente',
        null=True,
        blank=True,
    )
    session_key = models.CharField(max_length=40, blank=True)
    nombre_cliente = models.CharField(max_length=100)
    categoria = models.CharField(max_length=20, choices=CATEGORIAS)
    detalle = models.JSONField(default=list)
    total = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    estado_pago = models.CharField(max_length=12, choices=ESTADOS_PAGO, default='sin_iniciar')
    orden_webpay = models.CharField(max_length=26, blank=True)
    token_webpay = models.CharField(max_length=64, blank=True)
    sesion_webpay = models.CharField(max_length=61, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-creado_en',)
        verbose_name = 'registro de cliente'
        verbose_name_plural = 'registros de clientes'

    def __str__(self):
        return f"{self.nombre_cliente} - {self.get_categoria_display()} ({self.creado_en:%d/%m/%Y %H:%M})"