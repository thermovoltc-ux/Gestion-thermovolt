from django.core.management.base import BaseCommand
from django.utils import timezone
from django.db import transaction
from django.db.models import Q
from datetime import timedelta

from gestion_mantenimiento.Gestion_ot.models import ProcesoInforme
from gestion_mantenimiento.Gestion_ot import views as informe_views


class Command(BaseCommand):
    help = 'Procesa ProcesoInforme pendientes de forma idempotente (worker simple)'

    def add_arguments(self, parser):
        parser.add_argument('--ttl-minutes', type=int, default=30, help='Tiempo (min) para considerar un proceso como abandonado')
        parser.add_argument('--limit', type=int, default=50, help='Número máximo de procesos a procesar en esta ejecución')

    def handle(self, *args, **options):
        ttl_minutes = options.get('ttl_minutes') or 30
        limit = options.get('limit') or 50
        now = timezone.now()
        cutoff = now - timedelta(minutes=ttl_minutes)
        guardando_cutoff = now - timedelta(
            minutes=informe_views.PROCESO_GUARDANDO_TIMEOUT_MINUTES,
        )

        self.stdout.write(f"Buscando procesos pendientes y errores reintentables hasta {limit} (ttl={ttl_minutes}m)")

        qs = ProcesoInforme.objects.filter(
            Q(estado__in=list(ProcesoInforme.ACTIVE_STATES)) |
            Q(estado=ProcesoInforme.ERROR, intentos__lt=informe_views.MAX_INTENTOS_PROCESO_INFORME)
        ).exclude(
            estado=ProcesoInforme.GUARDANDO,
            updated_at__gte=guardando_cutoff,
        ).order_by('created_at')[:limit]

        for proceso in qs:
            try:
                with transaction.atomic():
                    proc = ProcesoInforme.objects.select_for_update().get(pk=proceso.pk)
                    if proc.email_enviado or proc.estado == ProcesoInforme.ENVIADO:
                        self.stdout.write(f"YA_ENVIADO: {proc.operation_id}")
                        continue

                    if proc.estado == ProcesoInforme.GUARDANDO:
                        if proc.updated_at >= guardando_cutoff:
                            self.stdout.write(
                                f"SALTAR_GUARDANDO_RECIENTE: {proc.operation_id} "
                                f"updated_at={proc.updated_at}"
                            )
                            continue

                        image_count = proc.cierre_ot.imagenes.count()
                        if image_count < proc.expected_images:
                            message = 'Subida de imágenes interrumpida antes de completarse'
                            proc.set_state(
                                ProcesoInforme.ERROR,
                                message,
                                last_error=message,
                            )
                            self.stdout.write(
                                f"ERROR_SUBIDA_INCOMPLETA: {proc.operation_id} "
                                f"imagenes={image_count}/{proc.expected_images}"
                            )
                            continue

                        proc.set_state(
                            ProcesoInforme.VALIDANDO_ARCHIVOS,
                            'Subida de imágenes recuperada; validando archivos',
                        )
                    elif proc.started_at and proc.started_at > cutoff:
                        self.stdout.write(
                            f"SALTAR: {proc.operation_id} started_at={proc.started_at}"
                        )
                        continue

                    # Marcar que este worker toma el procesamiento
                    proc.started_at = timezone.now()
                    proc.save(update_fields=['started_at'])

                self.stdout.write(f"PROCESANDO: {proc.operation_id} estado={proc.estado}")
                # Ejecutar la lógica existente (idempotente por diseño)
                informe_views._procesar_proceso_informe(proc.operation_id)

            except Exception as e:
                self.stderr.write(f"ERROR procesando {proceso.operation_id}: {e}")
                try:
                    p = ProcesoInforme.objects.filter(pk=proceso.pk).first()
                    if p:
                        p.set_state(ProcesoInforme.ERROR, 'Fallo en worker procesar_informes_pendientes', last_error=str(e))
                except Exception:
                    pass

        self.stdout.write('Ejecución finalizada')
