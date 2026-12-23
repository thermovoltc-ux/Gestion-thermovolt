from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse, FileResponse, Http404, StreamingHttpResponse, HttpResponseBadRequest
from django.views.decorators.http import require_GET, require_POST
from django.core.exceptions import ImproperlyConfigured, PermissionDenied, ValidationError
import json
import hashlib
import mimetypes
from decimal import Decimal, ROUND_HALF_UP
from django.db import models, transaction, IntegrityError
from django.db.models import Q
from django.utils import timezone
from datetime import timedelta
import datetime
from dateutil.parser import isoparse
import re
import requests
from urllib.parse import urljoin, quote, urlparse
import os
from django.contrib import messages
from concurrent.futures import ThreadPoolExecutor
import os
import smtplib
from .models import OrdenTrabajo, Estado, CierreOt, ImagenCierreOt, PlanMantenimiento, ActividadMantenimiento, TareaMantenimiento, CierreOtActividad, InformeDriveArchivo, ProcesoInforme, Material, MaterialOT, ServicioOT
from .forms import (
    OrdenTrabajoForm,
    CierreOtForm,
    CierreOtFacturacionForm,
    MaterialOTAdminForm,
    ImagenAntesForm,
    ImagenDespuesForm,
    CierreOtActividadFormSet,
    MaterialForm,
    MaterialOTForm,
    CompraRapidaCampoOTForm,
    ServicioOTForm,
)
from gestion_mantenimiento.solicitudes.models import Solicitud
from gestion_mantenimiento.solicitudes.utils import enviar_correo_solicitud
from gestion_mantenimiento.notificaciones.utils import (
    notificar_administradores,
    notificar_mantenimiento_preventivo,
    notificar_usuarios,
    usuarios_cliente_de_ubicacion,
)
from gestion_mantenimiento.notificaciones.models import Notificacion
from gestion_mantenimiento.users.access import (
    obtener_alcance,
    obtener_codigo_co_actual,
    obtener_scope_ots,
    obtener_scope_solicitudes,
    obtener_scope_tareas,
    obtener_scope_ubicacion_ids,
)
import logging
import hashlib
from concurrent.futures import ThreadPoolExecutor
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.core.serializers.json import DjangoJSONEncoder
from django.utils.dateparse import parse_date
from docx import Document
try:
    from docx2pdf import convert
except ImportError:
    convert = None
from docx.shared import Inches, Pt
from docx.enum.text import WD_PARAGRAPH_ALIGNMENT
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image, Table, TableStyle
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors
from django.conf import settings
from io import BytesIO
import tempfile
from django.forms import modelformset_factory
import os
import base64
import shutil
import subprocess
import uuid
from PIL import Image as PILImage, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener
import threading
from django.core.files.storage import default_storage
from django.core.files.base import ContentFile
from .drive_utils import subir_pdf_a_drive, subir_pdf_privado_a_drive, descargar_archivo_privado_drive, iterar_archivo_privado_drive
from .storage import GoogleDriveMediaStorage
from gestion_mantenimiento.almacen.models import (
    Bodega,
    CategoriaProducto,
    MovimientoInventario,
    Producto,
    Proveedor,
)
from gestion_mantenimiento.almacen.services import (
    asegurar_producto_desde_material,
    registrar_compra_rapida_campo_ot,
    sincronizar_material_desde_producto,
)
from .pricing import precio_venta_desde_costo as _precio_venta_desde_costo
from googleapiclient.errors import HttpError
from google.auth.exceptions import GoogleAuthError

register_heif_opener()


def _ordenes_filtradas_por_co(request, queryset=None):
    queryset = queryset if queryset is not None else OrdenTrabajo.objects.all()
    alcance = obtener_alcance(request)
    if alcance.ubicacion_ids is None:
        return queryset
    return queryset.filter(pk__in=obtener_scope_ots(request).values('pk'))


def _solicitudes_filtradas_por_co(request, queryset=None):
    queryset = queryset if queryset is not None else Solicitud.objects.all()
    alcance = obtener_alcance(request)
    if alcance.ubicacion_ids is None:
        return queryset
    return queryset.filter(
        pk__in=obtener_scope_solicitudes(request).values('pk'),
    )


def _tareas_filtradas_por_co(request, queryset=None):
    queryset = queryset if queryset is not None else TareaMantenimiento.objects.all()
    alcance = obtener_alcance(request)
    if alcance.ubicacion_ids is None:
        return queryset
    return queryset.filter(pk__in=obtener_scope_tareas(request).values('pk'))

try:
    import pythoncom
except ImportError:
    pythoncom = None


def _solicitud_permitida_en_sesion(request, solicitud):
    if not request.user.is_authenticated:
        return False
    return _solicitudes_filtradas_por_co(request).filter(pk=solicitud.pk).exists()


def convertir_docx_a_pdf(docx_path, pdf_path):
    """Convierte un archivo DOCX a PDF.
    Usa docx2pdf en Windows o LibreOffice/soffice en Linux.
    """
    logger.info(f"=== INICIANDO CONVERSIÓN DOCX A PDF ===")
    logger.info(f"DOCX origen: {docx_path}, existe: {os.path.exists(docx_path)}")
    if os.path.exists(docx_path):
        docx_size = os.path.getsize(docx_path)
        logger.info(f"Tamaño DOCX: {docx_size} bytes")
    logger.info(f"PDF destino: {pdf_path}")
    
    if os.name == 'nt':
        if pythoncom is None:
            raise RuntimeError('pythoncom no disponible en Windows')
        pythoncom.CoInitialize()
        try:
            convert(docx_path, pdf_path)
        finally:
            pythoncom.CoUninitialize()
        logger.info("Conversión Windows completada")
        return

    # En Linux/Unix no usamos docx2pdf porque requiere Microsoft Word.
    # Intentamos directamente usar LibreOffice/soffice.
    libreoffice = shutil.which('soffice') or shutil.which('libreoffice')
    if not libreoffice:
        raise RuntimeError('No se encontró LibreOffice/soffice para convertir DOCX a PDF')

    logger.info(f"Ejecutable LibreOffice encontrado en: {libreoffice}")
    output_dir = os.path.dirname(pdf_path)
    logger.info(f"Directorio de salida: {output_dir}")
    
    # Intentar con diferentes flags para evitar problemas con Java en headless mode
    comandos = [
        # Primera opción: con flags para evitar issues de Java
        [libreoffice, '--headless', '--norestore', '--nofirststartwizard', '--convert-to', 'pdf', '--outdir', output_dir, docx_path],
        # Segunda opción: con invisible en lugar de headless
        [libreoffice, '--invisible', '--norestore', '--convert-to', 'pdf', '--outdir', output_dir, docx_path],
        # Tercera opción: minimal (si soffice)
        [libreoffice, '--headless', '--convert-to', 'pdf', '--outdir', output_dir, docx_path],
    ]
    
    resultado_exitoso = False
    ultimo_error = None
    
    for i, cmd in enumerate(comandos, 1):
        try:
            logger.info(f'Intento {i} de {len(comandos)}: {" ".join(cmd)}')
            result = subprocess.run(cmd, check=True, timeout=120, capture_output=True, text=True)
            logger.info(f'Intento {i} exitoso - LibreOffice stdout: %s', result.stdout)
            if result.stderr and 'failed to launch javaldx' not in result.stderr:
                logger.info(f'Intento {i} - LibreOffice stderr (no crítico): %s', result.stderr)
            resultado_exitoso = True
            break
        except subprocess.CalledProcessError as e:
            ultimo_error = f"Código {e.returncode}: {e.stderr}"
            logger.warning(f'Intento {i} falló - {ultimo_error}')
            continue
        except subprocess.TimeoutExpired:
            ultimo_error = "Timeout de 120 segundos"
            logger.warning(f'Intento {i} falló - {ultimo_error}')
            continue
    
    if not resultado_exitoso:
        logger.error(f"Todos los intentos de conversión con LibreOffice fallaron. Último error: {ultimo_error}")
        raise RuntimeError(f'LibreOffice no pudo convertir el documento: {ultimo_error}')

    # Verificar dónde se generó el PDF
    alt_pdf = os.path.join(output_dir, os.path.splitext(os.path.basename(docx_path))[0] + '.pdf')
    logger.info(f"Verificando ubicaciones esperadas:")
    logger.info(f"  PDF primario ({pdf_path}): existe={os.path.exists(pdf_path)}")
    if os.path.exists(pdf_path):
        size = os.path.getsize(pdf_path)
        logger.info(f"  Tamaño PDF primario: {size} bytes")
        if size == 0:
            logger.error("PDF existe pero está VACÍO (0 bytes)")
        
    logger.info(f"  PDF alternativo ({alt_pdf}): existe={os.path.exists(alt_pdf)}")
    if os.path.exists(alt_pdf):
        size = os.path.getsize(alt_pdf)
        logger.info(f"  Tamaño PDF alternativo: {size} bytes")
        if size == 0:
            logger.error("PDF alternativo existe pero está VACÍO (0 bytes)")
        
    if os.path.exists(pdf_path):
        size = os.path.getsize(pdf_path)
        if size > 0:
            logger.info(f"✓ PDF generado exitosamente ({size} bytes)")
            return
        else:
            logger.error("✗ PDF existe pero está vacío - buscando archivos generados en el directorio...")
            # Listar archivos generados para debugging
            try:
                files = os.listdir(output_dir)
                logger.info(f"Archivos en {output_dir}: {files}")
                for f in files:
                    if f.endswith('.pdf'):
                        full_path = os.path.join(output_dir, f)
                        size = os.path.getsize(full_path)
                        logger.info(f"  Archivo PDF encontrado: {f} ({size} bytes)")
            except Exception as e:
                logger.warning(f"No se pudo listar archivos: {e}")
                
    if os.path.exists(alt_pdf):
        size = os.path.getsize(alt_pdf)
        if size > 0:
            logger.info(f"Moviendo PDF de {alt_pdf} a {pdf_path}")
            os.replace(alt_pdf, pdf_path)
            logger.info(f"✓ PDF movido exitosamente ({size} bytes)")
            return
        else:
            logger.error("PDF alternativo existe pero está vacío")

    logger.error("✗ LibreOffice no produjo el PDF esperado")
    raise RuntimeError('LibreOffice no produjo el PDF esperado')


def obtener_imagen_temporal_para_pdf(file_field):
    """Devuelve una ruta local temporal para usar en PDF.
    Intenta primero descargar desde URL remota (Cloudinary).
    Como fallback, usa path local si existe.
    """
    if not file_field or isinstance(file_field, str):
        return None, False

    try:
        file_name = getattr(file_field, 'name', None)

        if hasattr(file_field, 'url'):
            url = file_field.url
            if url and isinstance(url, str) and re.match(r'^https?://', url):
                try:
                    response = requests.get(url, timeout=10)
                    response.raise_for_status()
                    suffix = os.path.splitext(file_name or 'image')[1] or '.jpg'
                    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
                        temp_file.write(response.content)
                        return temp_file.name, True
                except Exception as e:
                    logger.warning('No se pudo descargar imagen remota para PDF: %s', e)

        try:
            local_path = file_field.path
            if local_path and os.path.exists(local_path):
                return local_path, False
        except (AttributeError, ValueError, NotImplementedError) as e:
            logger.warning('No se pudo obtener path local de file_field: %s', e)

        try:
            suffix = os.path.splitext(file_name or 'image')[1] or '.jpg'
            with file_field.open('rb') as image_file:
                with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
                    for chunk in image_file.chunks():
                        temp_file.write(chunk)
                    return temp_file.name, True
        except (AttributeError, OSError, ValueError) as e:
            logger.warning('No se pudo copiar imagen desde su storage para PDF: %s', e)

    except Exception as e:
        logger.warning('Error al obtener imagen temporal para PDF: %s', e)

    return None, False


def _sha256_file(file_obj):
    digest = hashlib.sha256()
    file_obj.seek(0)
    try:
        while True:
            chunk = file_obj.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    finally:
        file_obj.seek(0)
    return digest.hexdigest()


def _sha256_imagen_guardada(imagen):
    if imagen.sha256:
        return imagen.sha256
    with imagen.imagen.open('rb') as image_file:
        digest = _sha256_file(image_file)
    imagen.sha256 = digest
    imagen.save(update_fields=['sha256'])
    return digest


def _imagen_duplicada(cierre_ot, file_obj, tipo, file_hash=None, existing_hashes=None):
    file_hash = file_hash or _sha256_file(file_obj)
    if existing_hashes is not None:
        return file_hash in existing_hashes

    for imagen in cierre_ot.imagenes.filter(tipo=tipo).order_by('id'):
        if _sha256_imagen_guardada(imagen) == file_hash:
            return True
    return False


def _normalizar_imagen_para_subida(file_obj, force_normalize=False):
    original_hash = _sha256_file(file_obj)
    file_size = getattr(file_obj, 'size', 0) or 0
    try:
        file_obj.seek(0)
        with PILImage.open(file_obj) as source_image:
            source_image.load()
            image_format = (source_image.format or '').upper()
            original_mode = source_image.mode
            has_alpha = 'A' in source_image.getbands() or 'transparency' in source_image.info
            orientation = source_image.getexif().get(274)
            image = ImageOps.exif_transpose(source_image)
            needs_normalization = (
                force_normalize
                or file_size > 600 * 1024
                or max(image.size) > 1600
                or image_format != 'JPEG'
                or original_mode != 'RGB'
                or has_alpha
                or orientation not in (None, 1)
            )
            if not needs_normalization:
                file_obj.seek(0)
                return file_obj, original_hash

            if has_alpha:
                rgba_image = image.convert('RGBA')
                rgb_image = PILImage.new('RGB', rgba_image.size, 'white')
                rgb_image.paste(rgba_image, mask=rgba_image.getchannel('A'))
            else:
                rgb_image = image.convert('RGB')

            if max(rgb_image.size) > 1600:
                scale = 1600 / max(rgb_image.size)
                resized = (
                    max(1, round(rgb_image.width * scale)),
                    max(1, round(rgb_image.height * scale)),
                )
                rgb_image = rgb_image.resize(resized, PILImage.Resampling.LANCZOS)

            output = BytesIO()
            rgb_image.save(output, format='JPEG', quality=78, optimize=True)
    except (OSError, ValueError, UnidentifiedImageError) as exc:
        file_obj.seek(0)
        raise ValidationError(
            f'No se pudo leer "{getattr(file_obj, "name", "imagen")}" como imagen válida.'
        ) from exc
    finally:
        file_obj.seek(0)

    filename = os.path.splitext(getattr(file_obj, 'name', 'foto'))[0] or 'foto'
    normalized_file = ContentFile(output.getvalue(), name=f'{filename}.jpg')
    normalized_file.content_type = 'image/jpeg'
    return normalized_file, original_hash


def _normalizacion_originales(request, field_name, file_count):
    metadata = request.POST.get(f'{field_name}_originales', '')
    try:
        flags = json.loads(metadata)
        if (
            not isinstance(flags, list)
            or len(flags) != file_count
            or any(not isinstance(flag, bool) for flag in flags)
        ):
            raise ValueError('Metadatos de normalización con formato inválido.')
        return flags
    except (TypeError, ValueError, json.JSONDecodeError):
        logger.warning(
            '[INFORME] metadatos de normalización inválidos para %s; '
            'se normalizarán los originales recibidos',
            field_name,
        )
        return [True] * file_count


def _validar_firma_base64(value):
    if not value or not isinstance(value, str):
        return False
    raw_value = value.strip()
    if not raw_value:
        return False
    if raw_value.startswith('data:image'):
        if ',' not in raw_value:
            return False
        _, encoded = raw_value.split(',', 1)
    else:
        encoded = raw_value
    if len(encoded) < 100:
        return False
    try:
        base64.b64decode(encoded, validate=True)
        return True
    except Exception:
        return False


def _validar_firmas(cierre_ot):
    firmas_requeridas = ['firma_digital', 'firma_receptor']
    faltantes = []
    for firma_field in firmas_requeridas:
        valor = getattr(cierre_ot, firma_field, None)
        if not _validar_firma_base64(valor):
            faltantes.append(firma_field)
    if faltantes:
        mensaje = f"Firmas inválidas o incompletas: {', '.join(faltantes)}"
        return False, mensaje
    return True, 'Firmas validadas'


def _validar_imagenes(cierre_ot, min_expected=0):
    imagenes = list(cierre_ot.imagenes.all())
    expected_images = max(len(imagenes), min_expected or 0)
    confirmed_images = 0
    errores = []
    temp_files = []

    try:
        for imagen in imagenes:
            path, is_temp = obtener_imagen_temporal_para_pdf(imagen.imagen)
            if not path:
                errores.append(f"Imagen no disponible: id={imagen.id} tipo={imagen.tipo}")
                continue
            try:
                with open(path, 'rb') as f:
                    data = f.read(16)
                    if not data:
                        raise ValueError('Archivo vacío')
                confirmed_images += 1
            except Exception as e:
                errores.append(f"No se puede leer imagen id={imagen.id}: {e}")
            finally:
                if is_temp:
                    temp_files.append(path)
    finally:
        for temp_file in temp_files:
            try:
                if os.path.exists(temp_file):
                    os.remove(temp_file)
            except Exception:
                pass

    valido = len(imagenes) >= expected_images and confirmed_images >= expected_images
    if not valido:
        mensaje = f"Imágenes inválidas o incompletas ({confirmed_images}/{expected_images})"
        if errores:
            mensaje = mensaje + ". " + "; ".join(errores[:3])
        return False, expected_images, confirmed_images, mensaje
    return True, expected_images, confirmed_images, 'Imágenes validadas'


def _validar_pdf(pdf_buffer):
    if not pdf_buffer:
        return False
    try:
        pdf_bytes = pdf_buffer.getvalue() if hasattr(pdf_buffer, 'getvalue') else bytes(pdf_buffer)
    except Exception:
        return False
    if not pdf_bytes or len(pdf_bytes) < 1024:
        return False
    if not pdf_bytes.startswith(b'%PDF'):
        return False
    if b'%EOF' not in pdf_bytes[-1024:]:
        return False
    return True


def _normalize_pdf_result(result):
    if isinstance(result, tuple) and len(result) >= 1:
        return result[0]
    return result


def _get_active_proceso_para_cierre(cierre_ot):
    return ProcesoInforme.objects.filter(cierre_ot=cierre_ot, estado__in=list(ProcesoInforme.ACTIVE_STATES)).order_by('-updated_at').first()


def _get_latest_proceso_para_cierre(cierre_ot):
    return ProcesoInforme.objects.filter(cierre_ot=cierre_ot).order_by('-updated_at').first()


def _crear_o_actualizar_proceso(cierre_ot, operation_id, expected_images=0, required_signatures=None):
    if required_signatures is None:
        required_signatures = ['firma_digital', 'firma_receptor']

    proceso = ProcesoInforme.objects.filter(operation_id=operation_id).first()
    if proceso and proceso.cierre_ot_id != cierre_ot.id:
        raise ValueError('operation_id inválido para esta OT')

    if proceso is None:
        try:
            proceso = ProcesoInforme.objects.create(
                operation_id=operation_id,
                cierre_ot=cierre_ot,
                estado=ProcesoInforme.GUARDANDO,
                mensaje='Guardando datos',
                expected_images=expected_images,
                confirmed_images=0,
                required_signatures=required_signatures,
            )
            created = True
        except IntegrityError:
            proceso = _get_active_proceso_para_cierre(cierre_ot)
            if not proceso:
                raise
            created = False
    else:
        created = False
        if proceso.estado == ProcesoInforme.PENDIENTE:
            proceso.set_state(ProcesoInforme.GUARDANDO, 'Guardando datos')
        elif proceso.estado == ProcesoInforme.ERROR and not proceso.email_enviado:
            proceso.set_state(ProcesoInforme.GUARDANDO, 'Reintentando proceso')

    if proceso.expected_images == 0 and expected_images > 0:
        proceso.expected_images = expected_images
        proceso.save(update_fields=['expected_images'])

    return proceso, created


def _guardar_imagenes_del_post(cierre_ot, request, proceso):
    field_names = {
        'antes': 'imagenes_antes',
        'despues': 'imagenes_despues',
    }
    files_by_type = {
        tipo: request.FILES.getlist(field_name)
        for tipo, field_name in field_names.items()
    }
    logger.info(
        '[INFORME] operation=%s fotos recibidas antes=%s despues=%s',
        proceso.operation_id,
        len(files_by_type['antes']),
        len(files_by_type['despues']),
    )

    uploads = []
    stored_names = []
    image_field = ImagenCierreOt._meta.get_field('imagen')
    storage = image_field.storage
    try:
        incoming_images = sum(
            1
            for files in files_by_type.values()
            for file_obj in files
            if getattr(file_obj, 'size', 0) > 0
        )
        with transaction.atomic():
            proceso = ProcesoInforme.objects.select_for_update().get(pk=proceso.pk)
            if proceso.email_enviado or proceso.estado == ProcesoInforme.ENVIADO:
                return cierre_ot.imagenes.count()

            existing_image_count = cierre_ot.imagenes.count()
            proceso.estado = ProcesoInforme.GUARDANDO
            proceso.mensaje = 'Subiendo imágenes del cierre'
            proceso.expected_images = existing_image_count + incoming_images
            proceso.confirmed_images = existing_image_count
            proceso.started_at = timezone.now()
            proceso.last_error = ''
            proceso.save(update_fields=[
                'estado',
                'mensaje',
                'expected_images',
                'confirmed_images',
                'started_at',
                'last_error',
                'updated_at',
            ])

        existing_hashes = {'antes': set(), 'despues': set()}
        for imagen in cierre_ot.imagenes.all().order_by('id'):
            existing_hashes[imagen.tipo].add(_sha256_imagen_guardada(imagen))

        for tipo, field_name in field_names.items():
            files = files_by_type[tipo]
            normalize_flags = _normalizacion_originales(request, field_name, len(files))
            for file_obj, force_normalize in zip(files, normalize_flags):
                if not file_obj:
                    continue
                if file_obj.size <= 0 or file_obj.size > 15 * 1024 * 1024:
                    raise ValidationError(
                        f'"{file_obj.name}" debe tener contenido y no superar 15 MB.'
                    )

                file_hash = _sha256_file(file_obj)
                if _imagen_duplicada(
                    cierre_ot,
                    file_obj,
                    tipo,
                    file_hash=file_hash,
                    existing_hashes=existing_hashes[tipo],
                ):
                    logger.info(
                        '[INFORME] operation=%s imagen duplicada por SHA-256 ignorada: %s %s',
                        proceso.operation_id,
                        tipo,
                        file_obj.name,
                    )
                    continue

                prepared_file, file_hash = _normalizar_imagen_para_subida(
                    file_obj,
                    force_normalize=force_normalize,
                )
                uploads.append({
                    'tipo': tipo,
                    'file': prepared_file,
                    'sha256': file_hash,
                })
                existing_hashes[tipo].add(file_hash)

        def upload_file(upload):
            instance = ImagenCierreOt(cierre_ot=cierre_ot, tipo=upload['tipo'])
            name = image_field.generate_filename(instance, upload['file'].name)
            return storage.save(name, upload['file'], max_length=image_field.max_length)

        stored_names = [None] * len(uploads)
        upload_errors = []
        if uploads:
            with ThreadPoolExecutor(max_workers=min(4, len(uploads))) as executor:
                futures = [
                    (index, executor.submit(upload_file, upload))
                    for index, upload in enumerate(uploads)
                ]
                for index, future in futures:
                    try:
                        stored_names[index] = future.result()
                    except Exception as exc:
                        upload_errors.append(exc)

        if upload_errors:
            raise upload_errors[0]

        saved_counts = {'antes': 0, 'despues': 0}
        with transaction.atomic():
            proceso = ProcesoInforme.objects.select_for_update().get(pk=proceso.pk)
            for upload, stored_name in zip(uploads, stored_names):
                ImagenCierreOt.objects.create(
                    cierre_ot=cierre_ot,
                    imagen=stored_name,
                    tipo=upload['tipo'],
                    sha256=upload['sha256'],
                )
                saved_counts[upload['tipo']] += 1

            total_imagenes = cierre_ot.imagenes.count()
            proceso.estado = ProcesoInforme.VALIDANDO_ARCHIVOS
            proceso.mensaje = 'Imágenes guardadas; informe en validación'
            proceso.expected_images = total_imagenes
            proceso.confirmed_images = total_imagenes
            proceso.started_at = timezone.now()
            proceso.last_error = ''
            proceso.save(update_fields=[
                'estado',
                'mensaje',
                'expected_images',
                'confirmed_images',
                'started_at',
                'last_error',
                'updated_at',
            ])
            _programar_proceso_informe(proceso.operation_id)
    except Exception as exc:
        for stored_name in stored_names:
            if stored_name:
                try:
                    storage.delete(stored_name)
                except Exception:
                    logger.exception(
                        '[INFORME] no se pudo limpiar archivo tras rollback %s',
                        stored_name,
                    )
        _marcar_proceso_informe_error(
            proceso.operation_id,
            'Fallo al guardar las imágenes del cierre',
            exc,
        )
        raise

    logger.info(
        '[INFORME] operation=%s fotos guardadas en esta solicitud antes=%s despues=%s '
        'total_cierre=%s',
        proceso.operation_id,
        saved_counts['antes'],
        saved_counts['despues'],
        total_imagenes,
    )
    return total_imagenes


MAX_INTENTOS_PROCESO_INFORME = 4
PROCESO_GUARDANDO_TIMEOUT_MINUTES = 10


def _marcar_proceso_informe_error(operation_id, mensaje, error):
    try:
        with transaction.atomic():
            proceso = ProcesoInforme.objects.select_for_update().filter(
                operation_id=operation_id,
            ).first()
            if proceso and proceso.estado != ProcesoInforme.ENVIADO:
                proceso.set_state(
                    ProcesoInforme.ERROR,
                    mensaje,
                    last_error=str(error),
                )
    except Exception:
        logger.exception(
            '[INFORME] operation=%s no se pudo marcar ERROR',
            operation_id,
        )


def _iniciar_proceso_informe(operation_id):
    try:
        thread = threading.Thread(
            target=_procesar_proceso_informe,
            args=(operation_id,),
            daemon=True,
        )
        thread.start()
    except Exception as exc:
        logger.exception(
            '[INFORME] operation=%s no se pudo iniciar procesamiento en segundo plano',
            operation_id,
        )
        _marcar_proceso_informe_error(
            operation_id,
            'No se pudo iniciar el procesamiento del informe',
            exc,
        )


def _programar_proceso_informe(operation_id):
    transaction.on_commit(
        lambda: _iniciar_proceso_informe(operation_id)
    )


def _procesar_proceso_informe(operation_id):
    def marcar_error(proceso, mensaje, last_error):
        proceso.set_state(ProcesoInforme.ERROR, mensaje, last_error=last_error)
        if proceso.intentos >= MAX_INTENTOS_PROCESO_INFORME:
            cierre = proceso.cierre_ot
            ot = cierre.orden_trabajo
            solicitud = ot.solicitud
            titulo = 'Informe de OT bloqueado'
            mensaje_notificacion = (
                f'El informe de la OT #{solicitud.consecutivo} falló tras '
                f'{MAX_INTENTOS_PROCESO_INFORME} intentos. Revisa los logs. '
                f'Referencia: {proceso.operation_id}.'
            )
            if not Notificacion.objects.filter(
                tipo=Notificacion.ERROR_INFORME,
                titulo=titulo,
                mensaje=mensaje_notificacion,
            ).exists():
                notificar_administradores(
                    Notificacion.ERROR_INFORME,
                    titulo,
                    mensaje_notificacion,
                    reverse('gestionar_ot_admin', args=[ot.pk]),
                )

    try:
        with transaction.atomic():
            proceso = ProcesoInforme.objects.select_related(
                'cierre_ot__orden_trabajo__solicitud'
            ).select_for_update().get(operation_id=operation_id)
            if proceso.email_enviado or proceso.estado == ProcesoInforme.ENVIADO:
                logger.info('[INFORME] operation=%s ya enviado, no se procesará de nuevo', operation_id)
                return
            if proceso.estado == ProcesoInforme.GUARDANDO:
                guardando_cutoff = timezone.now() - timedelta(
                    minutes=PROCESO_GUARDANDO_TIMEOUT_MINUTES,
                )
                if proceso.updated_at >= guardando_cutoff:
                    logger.info(
                        '[INFORME] operation=%s sigue GUARDANDO; se omite hasta que termine la subida',
                        operation_id,
                    )
                    return

                imagenes_count = proceso.cierre_ot.imagenes.count()
                if imagenes_count < proceso.expected_images:
                    mensaje = 'Subida de imágenes interrumpida antes de completarse'
                    proceso.set_state(
                        ProcesoInforme.ERROR,
                        mensaje,
                        last_error=mensaje,
                    )
                    logger.error(
                        '[INFORME] operation=%s GUARDANDO huérfano: imágenes %s/%s',
                        operation_id,
                        imagenes_count,
                        proceso.expected_images,
                    )
                    return

                proceso.set_state(
                    ProcesoInforme.VALIDANDO_ARCHIVOS,
                    'Subida de imágenes recuperada; validando archivos',
                )
            if proceso.intentos >= MAX_INTENTOS_PROCESO_INFORME:
                marcar_error(
                    proceso,
                    'Se alcanzó el máximo de intentos de procesamiento',
                    'Se alcanzó el máximo de intentos de procesamiento',
                )
                logger.warning('[INFORME] operation=%s alcanzó el límite de intentos', operation_id)
                return
            proceso.intentos += 1
            proceso.save(update_fields=['intentos'])
    except ProcesoInforme.DoesNotExist:
        logger.error('[INFORME] operation=%s no encontrado en background', operation_id)
        return

    cierre_ot = proceso.cierre_ot

    try:
        with transaction.atomic():
            proceso = ProcesoInforme.objects.select_for_update().get(operation_id=operation_id)
            if proceso.estado == ProcesoInforme.ENVIADO:
                logger.info('[INFORME] operation=%s ya en estado ENVIADO', operation_id)
                return
            if proceso.estado == ProcesoInforme.PDF_LISTO:
                proceso.set_state(ProcesoInforme.ENVIANDO, 'Reintentando envío')
                enviar_email = True
            elif proceso.estado == ProcesoInforme.ENVIANDO:
                proceso.set_state(ProcesoInforme.ENVIANDO, 'Continuando envío')
                enviar_email = True
            else:
                proceso.set_state(ProcesoInforme.VALIDANDO_ARCHIVOS, 'Validando archivos')
                validar_firmas_ok, mensaje_firmas = _validar_firmas(cierre_ot)
                if not validar_firmas_ok:
                    marcar_error(proceso, mensaje_firmas, mensaje_firmas)
                    return

                valid_imgs, expected_images, confirmed_images, mensaje_imgs = _validar_imagenes(
                    cierre_ot,
                    min_expected=proceso.expected_images,
                )
                proceso.expected_images = expected_images
                proceso.confirmed_images = confirmed_images
                proceso.save(update_fields=['expected_images', 'confirmed_images'])
                if not valid_imgs:
                    marcar_error(proceso, mensaje_imgs, mensaje_imgs)
                    return

                proceso.set_state(ProcesoInforme.GENERANDO_PDF, 'Generando PDF')
                enviar_email = True

        pdf_buffer = None
        if proceso.estado in [ProcesoInforme.GENERANDO_PDF, ProcesoInforme.PDF_LISTO, ProcesoInforme.ENVIANDO]:
            result = generar_pdf_informe(cierre_ot)
            pdf_buffer = _normalize_pdf_result(result)
            if not _validar_pdf(pdf_buffer):
                marcar_error(
                    proceso,
                    'PDF inválido después de generar',
                    'La salida no parece un PDF válido.',
                )
                return
            drive_link, stored_path = guardar_pdf_en_media(pdf_buffer, cierre_ot)
            proceso.pdf_path = drive_link or stored_path or ''
            proceso.pdf_size_bytes = len(pdf_buffer.getvalue())
            proceso.save(update_fields=['pdf_path', 'pdf_size_bytes'])
            proceso.set_state(ProcesoInforme.PDF_LISTO, 'PDF listo')

        if enviar_email:
            proceso.refresh_from_db()
            if proceso.email_enviado or proceso.estado == ProcesoInforme.ENVIADO:
                logger.info('[INFORME] operation=%s ya fue enviado antes de intentar enviar otro correo', operation_id)
                return
            proceso.set_state(ProcesoInforme.ENVIANDO, 'Enviando correo')
            try:
                enviado = enviar_pdf_por_email(pdf_buffer, cierre_ot, drive_link)
            except Exception as exc:
                proceso.set_state(ProcesoInforme.PDF_LISTO, f'Error enviando email: {exc}', last_error=str(exc))
                logger.error('[INFORME] operation=%s fallo envío: %s', operation_id, exc)
                return

            if enviado:
                proceso.set_state(ProcesoInforme.ENVIADO, 'Enviado')
                logger.info('[INFORME] operation=%s estado=ENVIADO', operation_id)
                # Marcar OT/CierreOt/Solicitud como 'en revision' de forma atómica
                try:
                    estado_en_revision, _ = Estado.objects.get_or_create(nombre='en revision')
                    with transaction.atomic():
                        proc = ProcesoInforme.objects.select_related('cierre_ot__orden_trabajo__solicitud').select_for_update().get(operation_id=operation_id)
                        cierre = proc.cierre_ot
                        ot_obj = cierre.orden_trabajo
                        solicitud_obj = ot_obj.solicitud

                        # Sólo actualizar si aún no están en 'en revision'
                        if not ot_obj.estado or ot_obj.estado.nombre != 'en revision':
                            ot_obj.estado = estado_en_revision
                            ot_obj.save(update_fields=['estado'])
                        if not cierre.estado or cierre.estado.nombre != 'en revision':
                            cierre.estado = estado_en_revision
                            cierre.save(update_fields=['estado'])
                        if not solicitud_obj.estado or solicitud_obj.estado.nombre != 'en revision':
                            solicitud_obj.estado = estado_en_revision
                            solicitud_obj.save(update_fields=['estado'])
                except Exception as exc:
                    # No marcar el proceso como ERROR porque el email ya fue enviado.
                    # Registrar el fallo para reintento manual/alerta.
                    logger.exception('[INFORME] operation=%s fallo al actualizar estados OT tras ENVIADO: %s', operation_id, exc)
            else:
                proceso.set_state(ProcesoInforme.PDF_LISTO, 'Error enviando email', last_error='La función enviar_pdf_por_email devolvió False')
                logger.warning('[INFORME] operation=%s email no enviado', operation_id)
    except Exception as exc:
        logger.error('[INFORME] operation=%s fallo inesperado: %s', operation_id, exc, exc_info=True)
        try:
            proceso = ProcesoInforme.objects.filter(operation_id=operation_id).first()
            if proceso:
                marcar_error(
                    proceso,
                    'Fallo inesperado durante el procesamiento',
                    str(exc),
                )
        except Exception:
            logger.exception(
                '[INFORME] operation=%s no se pudo guardar el error final ni '
                'programar su notificación.',
                operation_id,
            )


@login_required
def estado_proceso_informe(request, ot_id, operation_id):
    ot = get_object_or_404(_ordenes_filtradas_por_co(request), id=ot_id)
    cierre_ot = get_object_or_404(CierreOt, orden_trabajo=ot)
    proceso = get_object_or_404(ProcesoInforme, operation_id=operation_id, cierre_ot=cierre_ot)
    puede_reintentar = _usuario_puede_reintentar_informe(request.user)
    puede_ver_error = puede_reintentar
    permite_reintentar = (
        puede_reintentar
        and proceso.estado == ProcesoInforme.ERROR
        and not proceso.email_enviado
    )
    return JsonResponse({
        'operation_id': proceso.operation_id,
        'estado': proceso.estado,
        'mensaje': proceso.mensaje,
        'last_error': proceso.last_error if puede_ver_error else None,
        'puede_reintentar': permite_reintentar,
        'url_reintentar': (
            reverse('reintentar_proceso_informe', args=[ot_id, operation_id])
            if permite_reintentar else None
        ),
        'expected_images': proceso.expected_images,
        'confirmed_images': proceso.confirmed_images,
        'required_signatures': proceso.required_signatures,
        'email_enviado': proceso.email_enviado,
        'created_at': proceso.created_at.isoformat(),
        'updated_at': proceso.updated_at.isoformat(),
    })


def _usuario_puede_reintentar_informe(user):
    grupos = set(user.groups.values_list('name', flat=True))
    return 'Cliente' not in grupos and (user.is_superuser or 'Admin' in grupos)


@login_required
@require_POST
def reintentar_proceso_informe(request, ot_id, operation_id):
    if not _usuario_puede_reintentar_informe(request.user):
        raise PermissionDenied

    ot = get_object_or_404(_ordenes_filtradas_por_co(request), id=ot_id)
    cierre_ot = get_object_or_404(CierreOt, orden_trabajo=ot)

    with transaction.atomic():
        proceso = get_object_or_404(
            ProcesoInforme.objects.select_for_update(),
            operation_id=operation_id,
            cierre_ot=cierre_ot,
        )
        if proceso.email_enviado or proceso.estado == ProcesoInforme.ENVIADO:
            return JsonResponse(
                {'error': 'El informe ya fue enviado y no puede reintentarse.'},
                status=409,
            )
        if proceso.estado != ProcesoInforme.ERROR:
            return JsonResponse(
                {'error': 'Solo se pueden reintentar procesos que terminaron con error.'},
                status=409,
            )

        proceso.intentos = 0
        proceso.estado = ProcesoInforme.PENDIENTE
        proceso.mensaje = 'Reintento manual en cola'
        proceso.last_error = ''
        proceso.started_at = timezone.now()
        proceso.finished_at = None
        proceso.save(update_fields=[
            'intentos',
            'estado',
            'mensaje',
            'last_error',
            'started_at',
            'finished_at',
            'updated_at',
        ])

    try:
        thread = threading.Thread(
            target=_procesar_proceso_informe,
            args=(proceso.operation_id,),
            daemon=True,
        )
        thread.start()
    except Exception as exc:
        logger.exception(
            '[INFORME] operation=%s no se pudo iniciar el reintento manual',
            proceso.operation_id,
        )
        proceso.set_state(
            ProcesoInforme.ERROR,
            'No se pudo iniciar el reintento',
            last_error=str(exc),
        )
        return JsonResponse(
            {'error': 'No se pudo iniciar el reintento del informe.'},
            status=500,
        )

    return JsonResponse({
        'operation_id': proceso.operation_id,
        'estado': ProcesoInforme.PENDIENTE,
        'mensaje': 'Reintento manual en cola',
    }, status=202)


class CustomDjangoJSONEncoder(DjangoJSONEncoder):
    def default(self, obj):
        if isinstance(obj, models.FileField):
            return obj.url if obj else None
        return super().default(obj)


def obtener_actividades_cierre(cierre_ot):
    actividades = []
    for item in cierre_ot.actividades_cierre.select_related('actividad'):
        if item.actividad is None:
            continue
        descripcion = item.actividad.descripcion or ''
        texto = item.actividad.nombre
        if descripcion:
            texto += f": {descripcion}"
        texto += ' - Realizada' if item.realizada else ' - Pendiente'
        if item.comentario:
            texto += f" ({item.comentario})"
        actividades.append(texto)
    return actividades


# Configurar el logger
logger = logging.getLogger(__name__)
@login_required
# Vista para gestionar órdenes de trabajo
def gestion_ot(request):
    scope_ids = obtener_scope_ubicacion_ids(request)
    ordenes_trabajo = _ordenes_filtradas_por_co(
        request,
        OrdenTrabajo.objects.all(),
    ).select_related(
        'solicitud__equipo', 'solicitud__ubicacion', 'estado'
    ).order_by('-fecha_actividad', '-id')
    solicitudes_pendientes = _solicitudes_filtradas_por_co(request)
    tareas_mantenimiento = _tareas_filtradas_por_co(request).filter(
        estado__in=['pendiente', 'en_progreso']
    ).select_related('plan', 'actividad', 'tecnico').order_by('fecha_programada')
    solicitudes_pendientes = solicitudes_pendientes.filter(
        estado__nombre='solicitado',
    ).filter(
        Q(orden_trabajo__isnull=True)
        | Q(
            orden_trabajo__estado__nombre='solicitado',
            orden_trabajo__tecnico_asignado='',
        )
    )
    tecnicos = User.objects.filter(groups__name='Tecnico')

    # Filtros
    filtro_fecha_inicio = request.GET.get('fecha_inicio')
    filtro_fecha_fin = request.GET.get('fecha_fin')
    filtro_ubicacion_id = request.GET.get('ubicacion_id') or request.GET.get('ubicacion')
    filtro_estado = request.GET.get('estado')
    filtro_atrasadas = request.GET.get('atrasadas')

    from gestion_mantenimiento.Activos.models import Ubicacion

    def get_descendant_ids(ubicacion):
        ids = [ubicacion.id]
        for child in ubicacion.children.all():
            ids.extend(get_descendant_ids(child))
        return ids

    ubicaciones_queryset = Ubicacion.objects.all()
    if scope_ids is not None:
        ubicaciones_queryset = ubicaciones_queryset.filter(id__in=scope_ids)
    ubicaciones = list(
        ubicaciones_queryset.order_by('nombre').values_list('id', 'nombre', 'codigo')
    )
    filtro_ubicacion_ids = None
    filtro_ubicacion_nombre = ''
    try:
        if filtro_ubicacion_id:
            filtro_ubicacion_id = int(filtro_ubicacion_id)
            ubicaciones_disponibles = Ubicacion.objects.all()
            if scope_ids is not None:
                ubicaciones_disponibles = ubicaciones_disponibles.filter(
                    id__in=scope_ids,
                )
            ubicacion = ubicaciones_disponibles.filter(
                id=filtro_ubicacion_id,
            ).first()
            if ubicacion:
                filtro_ubicacion_ids = get_descendant_ids(ubicacion)
                filtro_ubicacion_nombre = f'{ubicacion.nombre} ({ubicacion.codigo})'
    except (TypeError, ValueError):
        filtro_ubicacion_id = None

    default_month_filter = False
    if not filtro_fecha_inicio and not filtro_fecha_fin:
        default_month_filter = True
        now = timezone.now()
        first_day_of_month = now.replace(day=1)
        last_day_of_month = (first_day_of_month + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        filtro_fecha_inicio = first_day_of_month.date()
        filtro_fecha_fin = last_day_of_month.date()

    if filtro_fecha_inicio and filtro_fecha_fin:
        if isinstance(filtro_fecha_inicio, str):
            filtro_fecha_inicio = datetime.datetime.strptime(filtro_fecha_inicio, '%Y-%m-%d')
        if isinstance(filtro_fecha_fin, str):
            filtro_fecha_fin = datetime.datetime.strptime(filtro_fecha_fin, '%Y-%m-%d')

        if isinstance(filtro_fecha_inicio, datetime.date) and not isinstance(filtro_fecha_inicio, datetime.datetime):
            filtro_fecha_inicio = datetime.datetime.combine(filtro_fecha_inicio, datetime.time.min)
        if isinstance(filtro_fecha_fin, datetime.date) and not isinstance(filtro_fecha_fin, datetime.datetime):
            filtro_fecha_fin = datetime.datetime.combine(filtro_fecha_fin, datetime.time.max)

        if filtro_fecha_inicio and timezone.is_naive(filtro_fecha_inicio):
            filtro_fecha_inicio = timezone.make_aware(filtro_fecha_inicio, timezone.get_current_timezone())
        if filtro_fecha_fin and timezone.is_naive(filtro_fecha_fin):
            filtro_fecha_fin = timezone.make_aware(filtro_fecha_fin, timezone.get_current_timezone())

        if default_month_filter:
            solicitudes_pendientes = solicitudes_pendientes.filter(
                models.Q(fecha_creacion__range=[filtro_fecha_inicio, filtro_fecha_fin]) |
                (models.Q(fecha_creacion__lt=filtro_fecha_inicio) & ~models.Q(estado__nombre='finalizada')) |
                models.Q(fecha_creacion__isnull=True)
            )
            ordenes_trabajo = ordenes_trabajo.filter(
                models.Q(solicitud__fecha_creacion__range=[filtro_fecha_inicio, filtro_fecha_fin]) |
                (models.Q(solicitud__fecha_creacion__lt=filtro_fecha_inicio) & ~models.Q(estado__nombre='finalizada')) |
                models.Q(solicitud__fecha_creacion__isnull=True)
            )
            tareas_mantenimiento = tareas_mantenimiento.filter(
                models.Q(fecha_programada__range=[filtro_fecha_inicio, filtro_fecha_fin]) |
                models.Q(fecha_programada__lt=filtro_fecha_inicio)
            )
        else:
            solicitudes_pendientes = solicitudes_pendientes.filter(
                models.Q(fecha_creacion__range=[filtro_fecha_inicio, filtro_fecha_fin]) |
                models.Q(fecha_creacion__isnull=True)
            )
            ordenes_trabajo = ordenes_trabajo.filter(
                models.Q(solicitud__fecha_creacion__range=[filtro_fecha_inicio, filtro_fecha_fin]) |
                models.Q(solicitud__fecha_creacion__isnull=True)
            )
            tareas_mantenimiento = tareas_mantenimiento.filter(fecha_programada__range=[filtro_fecha_inicio, filtro_fecha_fin])
    if filtro_ubicacion_ids:
        ordenes_trabajo = ordenes_trabajo.filter(
            models.Q(solicitud__ubicacion_id__in=filtro_ubicacion_ids) |
            models.Q(solicitud__equipo__ubicacion_id__in=filtro_ubicacion_ids)
        )
        solicitudes_pendientes = solicitudes_pendientes.filter(
            models.Q(ubicacion_id__in=filtro_ubicacion_ids) |
            models.Q(equipo__ubicacion_id__in=filtro_ubicacion_ids)
        )
        tareas_mantenimiento = tareas_mantenimiento.filter(
            plan__equipo__ubicacion_id__in=filtro_ubicacion_ids
        )

    filter_label = None
    labels = []

    if filtro_estado:
        solicitudes_pendientes = solicitudes_pendientes.filter(estado__nombre=filtro_estado)
        tarea_estado = filtro_estado
        if filtro_estado == 'en proceso':
            tarea_estado = 'en_progreso'
        tareas_mantenimiento = tareas_mantenimiento.filter(estado=tarea_estado)
        if filtro_estado in dict(Estado.ESTADO_CHOICES):
            ordenes_trabajo = ordenes_trabajo.filter(estado__nombre=filtro_estado)
        labels.append(f'Estado: {filtro_estado}')

    if filtro_atrasadas:
        tareas_mantenimiento = tareas_mantenimiento.filter(fecha_programada__lt=timezone.localdate())
        ordenes_trabajo = ordenes_trabajo.filter(
            fecha_actividad__date__lt=timezone.localdate()
        ).exclude(estado__nombre='finalizada')
        labels.append('Tareas y OTs con atraso')

    if labels:
        filter_label = ' | '.join(labels)

    form = OrdenTrabajoForm()
    return render(request, 'Gestion_ot/gestion_ot.html', {
        'form': form,
        'ordenes_trabajo': ordenes_trabajo,
        'solicitudes': solicitudes_pendientes,
        'tareas_mantenimiento': tareas_mantenimiento,
        'ubicaciones': ubicaciones,
        'filtro_fecha_inicio': filtro_fecha_inicio,
        'filtro_fecha_fin': filtro_fecha_fin,
        'filtro_ubicacion_id': filtro_ubicacion_id,
        'filtro_ubicacion_nombre': filtro_ubicacion_nombre,
        'filtro_estado': filtro_estado,
        'filtro_atrasadas': filtro_atrasadas,
        'filter_label': filter_label,
        'tecnicos': tecnicos,
    })


TRANSICIONES_VALIDAS = {
    'solicitado': {'en proceso'},
    'en proceso': set(),
    'en revision': {'finalizada'},
    'finalizada': set(),
}


# Vista para actualizar el estado de una solicitud
@require_POST
@login_required
def actualizar_estado_solicitud(request):
    try:
        data = json.loads(request.body)
        logger.debug(f"Datos recibidos: {data}")
        
        numero_solicitud = data.get('numero')
        nuevo_estado_nombre = data.get('estado')
        tecnico = data.get('tecnico') or data.get('tecnico_asignado')
        fecha = data.get('fecha') or data.get('fecha_creacion') or data.get('fecha_actividad')

        logger.debug(f"Numero de Solicitud: {numero_solicitud}")
        logger.debug(f"Nuevo Estado: {nuevo_estado_nombre}")
        logger.debug(f"Tecnico: {tecnico}")
        logger.debug(f"Fecha: {fecha}")

        if not numero_solicitud or not nuevo_estado_nombre:
            logger.error("Número y estado son requeridos.")
            return JsonResponse({'status': 'error', 'message': 'Número y estado son requeridos.'}, status=400)

        # Fecha es requerida solo si el estado no es "finalizada"
        if not fecha and nuevo_estado_nombre != "finalizada":
            logger.error("Fecha de actividad es requerida.")
            return JsonResponse({'status': 'error', 'message': 'Fecha de actividad es requerida.'}, status=400)

        solicitud = _solicitudes_filtradas_por_co(request).get(
            consecutivo=numero_solicitud,
        )
        logger.debug(f"Solicitud encontrada: {solicitud}")

        orden_trabajo = OrdenTrabajo.objects.select_related('estado').filter(
            solicitud=solicitud,
        ).first()
        estado_solicitud_anterior = solicitud.estado.nombre if solicitud.estado else None
        estado_actual = (
            orden_trabajo.estado.nombre
            if orden_trabajo and orden_trabajo.estado
            else estado_solicitud_anterior
        )
        if nuevo_estado_nombre not in TRANSICIONES_VALIDAS:
            return JsonResponse({
                'status': 'error',
                'message': 'Movimiento no permitido. El flujo es solo hacia adelante.',
            }, status=400)
        if (
            estado_actual != nuevo_estado_nombre
            and nuevo_estado_nombre not in TRANSICIONES_VALIDAS.get(estado_actual, set())
        ):
            return JsonResponse({
                'status': 'error',
                'message': 'Movimiento no permitido. El flujo es solo hacia adelante.',
            }, status=400)
        if nuevo_estado_nombre == 'finalizada' and not (
            request.user.is_staff
            or request.user.is_superuser
            or request.user.groups.filter(name__in=['Admin', 'Supervisor']).exists()
        ):
            return JsonResponse({
                'status': 'error',
                'message': 'Solo un administrador puede aprobar y finalizar una OT.',
            }, status=403)

        estado_solicitud_anterior = estado_actual
        nuevo_estado, _ = Estado.objects.get_or_create(nombre=nuevo_estado_nombre)
        solicitud.estado = nuevo_estado
        
        if fecha:
            try:
                try:
                    fecha_dt = isoparse(fecha)
                except ValueError:
                    fecha_dt = datetime.datetime.strptime(fecha, '%d/%m/%Y')
                if timezone.is_naive(fecha_dt):
                    fecha_dt = timezone.make_aware(fecha_dt, timezone.get_current_timezone())
                if hasattr(solicitud, 'fecha_actividad'):
                    solicitud.fecha_actividad = fecha_dt
            except ValueError as parse_error:
                logger.error(f"No se pudo parsear la fecha: {fecha}")
                return JsonResponse({'status': 'error', 'message': f'Fecha inválida: {fecha}'}, status=400)

        solicitud.save()
        logger.debug(f"Solicitud actualizada: {solicitud}")

        fecha_dt = None
        if fecha:
            try:
                try:
                    fecha_dt = isoparse(fecha)
                except ValueError:
                    fecha_dt = datetime.datetime.strptime(fecha, '%d/%m/%Y')
                if timezone.is_naive(fecha_dt):
                    fecha_dt = timezone.make_aware(fecha_dt, timezone.get_current_timezone())
            except ValueError as parse_error:
                logger.error(f"No se pudo parsear la fecha para orden de trabajo: {fecha}")
                return JsonResponse({'status': 'error', 'message': f'Fecha inválida: {fecha}'}, status=400)

        tecnico_anterior = orden_trabajo.tecnico_asignado if orden_trabajo else ''
        if orden_trabajo:
            if tecnico:
                orden_trabajo.tecnico_asignado = tecnico
            if fecha_dt is not None:
                orden_trabajo.fecha_actividad = fecha_dt
            orden_trabajo.estado = nuevo_estado
            orden_trabajo.save()
            created = False
        else:
            orden_trabajo = OrdenTrabajo.objects.create(
                solicitud=solicitud,
                tecnico_asignado=tecnico or '',
                estado=nuevo_estado,
                fecha_actividad=fecha_dt
            )
            created = True

        logger.debug(f"Orden de Trabajo {'creada' if created else 'actualizada'}: {orden_trabajo}")

        email_warning = None
        tecnico_nuevo = orden_trabajo.tecnico_asignado or ''
        asignacion_cambio = tecnico_nuevo.casefold() != (tecnico_anterior or '').casefold()
        asignacion_nueva = bool(tecnico_nuevo and asignacion_cambio)
        finalizacion_nueva = (
            nuevo_estado_nombre == 'finalizada'
            and estado_solicitud_anterior != 'finalizada'
        )
        equipo_nombre = solicitud.equipo.nombre
        ubicacion_nombre = solicitud.ubicacion_nombre or 'ubicación no especificada'
        ot_admin_url = reverse('gestionar_ot_admin', args=[orden_trabajo.pk])
        ot_tecnico_url = reverse('cierre_ot', args=[orden_trabajo.pk])
        solicitud_url = reverse('lista_solicitudes')

        if asignacion_cambio:
            mensaje_reasignacion = (
                f'La OT #{solicitud.consecutivo} del equipo {equipo_nombre} '
                f'en {ubicacion_nombre} fue reasignada.'
            )
            if tecnico_anterior:
                anterior = User.objects.filter(
                    username__iexact=tecnico_anterior,
                    is_active=True,
                ).first()
                if anterior:
                    notificar_usuarios(
                        User.objects.filter(pk=anterior.pk),
                        Notificacion.OT_REASIGNADA,
                        'OT reasignada',
                        mensaje_reasignacion,
                        ot_tecnico_url,
                    )
                else:
                    logger.warning(
                        '[PUSH] No se encontró una cuenta activa para el técnico '
                        'anterior %s de la OT #%s.',
                        tecnico_anterior,
                        solicitud.consecutivo,
                    )
            if tecnico_nuevo:
                nuevo = User.objects.filter(
                    username__iexact=tecnico_nuevo,
                    is_active=True,
                ).first()
                if nuevo:
                    tipo_asignacion = (
                        Notificacion.OT_REASIGNADA
                        if tecnico_anterior
                        else Notificacion.OT_ASIGNADA
                    )
                    notificar_usuarios(
                        User.objects.filter(pk=nuevo.pk),
                        tipo_asignacion,
                        'Nueva OT asignada' if not tecnico_anterior else 'OT reasignada',
                        (
                            f'Se te ha asignado la OT #{solicitud.consecutivo} '
                            f'para el equipo {equipo_nombre} en {ubicacion_nombre}.'
                        ),
                        ot_tecnico_url,
                    )
                else:
                    logger.warning(
                        '[PUSH] No se encontró una cuenta activa para el técnico '
                        '%s de la OT #%s.',
                        tecnico_nuevo,
                        solicitud.consecutivo,
                    )

        if created and not tecnico_nuevo:
            notificar_administradores(
                Notificacion.OT_SIN_ASIGNAR,
                'Nueva OT sin asignar',
                (
                    f'La OT #{solicitud.consecutivo} del equipo {equipo_nombre} '
                    f'en {ubicacion_nombre} no tiene técnico asignado.'
                ),
                ot_admin_url,
            )

        clientes = usuarios_cliente_de_ubicacion(solicitud.ubicacion)
        if (
            nuevo_estado_nombre == 'en proceso'
            and estado_solicitud_anterior != 'en proceso'
        ):
            notificar_usuarios(
                clientes,
                Notificacion.SOLICITUD_ACEPTADA,
                'Solicitud aceptada',
                (
                    f'Tu solicitud #{solicitud.consecutivo} para el equipo '
                    f'{equipo_nombre} fue aceptada y su OT está en proceso.'
                ),
                solicitud_url,
            )
            notificar_usuarios(
                clientes,
                Notificacion.TECNICO_EN_CAMINO,
                'OT en proceso',
                (
                    f'La OT #{solicitud.consecutivo} para el equipo '
                    f'{equipo_nombre} está en proceso.'
                ),
                solicitud_url,
            )

        if finalizacion_nueva:
            tecnico = User.objects.filter(
                username__iexact=tecnico_nuevo,
                is_active=True,
            ).first() if tecnico_nuevo else None
            nombre_completo = tecnico.get_full_name().strip() if tecnico else ''
            tecnico_nombre = nombre_completo or tecnico_nuevo or 'no especificado'
            notificar_administradores(
                Notificacion.OT_FINALIZADA,
                'OT finalizada',
                (
                    f'La OT #{solicitud.consecutivo} del equipo {equipo_nombre} '
                    f'ha sido finalizada por el técnico {tecnico_nombre}. '
                    'Lista para revisión.'
                ),
                ot_admin_url,
            )
            notificar_usuarios(
                clientes,
                Notificacion.OT_FINALIZADA,
                'OT finalizada',
                (
                    f'El trabajo de la OT #{solicitud.consecutivo} para el '
                    f'equipo {equipo_nombre} ha finalizado.'
                ),
                solicitud_url,
            )

        if solicitud.enviar_email and solicitud.email_solicitante and (asignacion_nueva or finalizacion_nueva):
            if asignacion_nueva:
                try:
                    fecha_actividad = (
                        timezone.localtime(orden_trabajo.fecha_actividad).strftime('%d/%m/%Y %H:%M')
                        if orden_trabajo.fecha_actividad
                        else 'Por definir'
                    )
                    enviar_correo_solicitud(
                        solicitud,
                        'asignacion',
                        cuerpo_extra=(
                            f'Técnico asignado: {tecnico}\n'
                            f'Fecha programada: {fecha_actividad}'
                        ),
                    )
                except Exception:
                    logger.exception(
                        'Solicitud %s actualizada, pero falló el correo de asignación.',
                        solicitud.consecutivo,
                    )
                    email_warning = 'La OT se actualizó, pero no se pudo enviar el correo de asignación.'

            if finalizacion_nueva:
                try:
                    enviar_correo_solicitud(
                        solicitud,
                        'finalizacion',
                        cuerpo_extra=f'La orden de trabajo OT-{solicitud.consecutivo} ha sido finalizada.',
                    )
                except Exception:
                    logger.exception(
                        'Solicitud %s finalizada, pero falló el correo de finalización.',
                        solicitud.consecutivo,
                    )
                    email_warning = 'La OT se finalizó, pero no se pudo enviar el correo de finalización.'

        return JsonResponse({
            'status': 'ok',
            'message': 'Solicitud y Orden de Trabajo actualizadas correctamente',
            'email_warning': email_warning,
        })

    except Solicitud.DoesNotExist:
        logger.error("Solicitud no encontrada.")
        return JsonResponse({'status': 'error', 'message': 'Solicitud no encontrada'}, status=404)
    except Exception as e:
        logger.exception("Error al actualizar la solicitud.")
        return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    return JsonResponse({'status': 'error', 'message': 'Método no permitido'}, status=405)

# Vista para asignar un técnico a un preventivo y crear una solicitud/OT vinculada
@require_POST
@login_required
def asignar_tarea_preventiva(request, tarea_id):
    try:
        data = json.loads(request.body)
        tecnico = data.get('tecnico')
        fecha = data.get('fecha')
        estado = data.get('estado', 'en_progreso')

        if estado != 'en_progreso':
            return JsonResponse({
                'status': 'error',
                'message': 'Un preventivo solo puede convertirse en una OT en proceso.',
            }, status=400)
        if not tecnico or not fecha:
            return JsonResponse({'status': 'error', 'message': 'Técnico y fecha son requeridos.'}, status=400)

        tarea = _tareas_filtradas_por_co(request).select_related(
            'plan__equipo',
            'actividad',
        ).get(id=tarea_id)
        if tarea.estado != 'pendiente':
            return JsonResponse({
                'status': 'error',
                'message': 'Este preventivo ya fue iniciado o convertido.',
            }, status=400)
        equipo = tarea.plan.equipo
        if not equipo:
            return JsonResponse({'status': 'error', 'message': 'La tarea no tiene equipo asociado.'}, status=400)

        descripcion = f"Preventivo: {tarea.plan.nombre}"
        if tarea.actividad:
            descripcion += f" - {tarea.actividad.nombre}"

        ubicacion = equipo.ubicacion
        co_solicitud = obtener_codigo_co_actual(request, ubicacion)
        estado_nombre = 'en proceso' if estado == 'en_progreso' else estado
        estado_obj, _ = Estado.objects.get_or_create(nombre=estado_nombre)

        fecha_dt = datetime.datetime.strptime(fecha, '%Y-%m-%d')
        fecha_dt = timezone.make_aware(fecha_dt, timezone.get_current_timezone())

        with transaction.atomic():
            solicitud = Solicitud.objects.create(
                creado_por=request.user.username,
                descripcion_problema=descripcion,
                equipo=equipo,
                fecha_creacion=timezone.now(),
                estado=estado_obj,
                solicitado_por=request.user.username,
                prioridad='media',
                ubicacion=ubicacion,
                co=co_solicitud,
            )

            orden_trabajo = OrdenTrabajo.objects.create(
                solicitud=solicitud,
                tecnico_asignado=tecnico,
                fecha_actividad=fecha_dt,
                estado=estado_obj,
            )

            tarea.tecnico = User.objects.filter(username=tecnico).first()
            tarea.estado = 'convertido'
            tarea.observaciones = f"Convertido en solicitud {solicitud.consecutivo}"
            tarea.save()

            if tarea.tecnico:
                notificar_usuarios(
                    User.objects.filter(pk=tarea.tecnico.pk),
                    Notificacion.OT_ASIGNADA,
                    'Nueva OT asignada',
                    (
                        f'Se te ha asignado la OT #{solicitud.consecutivo} '
                        f'para el equipo {equipo.nombre} en '
                        f'{solicitud.ubicacion_nombre or "ubicación no especificada"}.'
                    ),
                    reverse('cierre_ot', args=[orden_trabajo.pk]),
                )
            else:
                logger.warning(
                    '[PUSH] No se encontró una cuenta activa para el técnico %s '
                    'de la OT #%s.',
                    tecnico,
                    solicitud.consecutivo,
                )

            notificar_mantenimiento_preventivo(
                solicitud,
                tarea.plan,
                fecha_dt.date(),
            )

        return JsonResponse({'status': 'ok', 'message': 'Preventivo convertido en solicitud correctamente.', 'consecutivo': solicitud.consecutivo})

    except TareaMantenimiento.DoesNotExist:
        return JsonResponse({'status': 'error', 'message': 'Tarea no encontrada.'}, status=404)
    except Exception as e:
        logger.exception('Error al asignar preventivo.')
        return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

# Vista para listar todas las órdenes de trabajo
@login_required
def listar_ot(request):
    equipo_id = request.GET.get('equipo_id')
    ubicacion_id = request.GET.get('ubicacion_id') or request.GET.get('ubicacion')
    tecnico_filtro = request.GET.get('tecnico', '').strip()

    alcance = obtener_alcance(request)
    scope_ids = alcance.ubicacion_ids
    puede_gestionar = alcance.rol in ('jefe_de_area', 'tecnico')
    if alcance.rol == 'tecnico':
        ots = OrdenTrabajo.objects.filter(tecnico_asignado=request.user.username)
    else:
        ots = _ordenes_filtradas_por_co(request)

    if tecnico_filtro:
        ots = ots.filter(tecnico_asignado__iexact=tecnico_filtro)

    # Ordenar de mayor a menor consecutivo de la solicitud
    ots = ots.order_by('-solicitud__consecutivo')

    filter_label = None
    estado = request.GET.get('estado')

    if estado:
        estado_nombre = 'en proceso' if estado == 'en_proceso' else estado
        ots = ots.filter(estado__nombre=estado_nombre)
        filter_label = f'Filtrado por estado: {estado_nombre}'

    if equipo_id:
        ots = ots.filter(solicitud__equipo_id=equipo_id)
        filter_label = f'Historial de OT para Equipo ID {equipo_id}'
    elif ubicacion_id:
        from gestion_mantenimiento.Activos.models import Ubicacion

        def get_descendant_ids(ubicacion):
            ids = [ubicacion.id]
            for child in ubicacion.children.all():
                ids.extend(get_descendant_ids(child))
            return ids

        ubicaciones_disponibles = Ubicacion.objects.all()
        if scope_ids is not None:
            ubicaciones_disponibles = ubicaciones_disponibles.filter(id__in=scope_ids)
        ubicacion = ubicaciones_disponibles.filter(id=ubicacion_id).first()
        if ubicacion:
            ubicacion_ids = get_descendant_ids(ubicacion)
            ots = ots.filter(
                Q(solicitud__ubicacion_id__in=ubicacion_ids) |
                Q(solicitud__equipo__ubicacion_id__in=ubicacion_ids)
            )
            filter_label = f'Historial de OT para Ubicación {ubicacion.nombre} (ID {ubicacion.id})'
        else:
            filter_label = f'Historial de OT para Ubicación ID {ubicacion_id}'

    es_tecnico = alcance.rol == 'tecnico'
    ots = ots.annotate(materiales_count=models.Count('materiales'))

    def get_ot_event_color(estado_nombre):
        if estado_nombre == 'solicitado':
            return '#6c757d'
        if estado_nombre == 'en proceso':
            return '#fd7e14'
        if estado_nombre == 'en revision':
            return '#0d6efd'
        if estado_nombre == 'finalizada':
            return '#198754'
        return '#212529'

    calendar_events = []
    for ot in ots:
        if ot.fecha_actividad:
            estado_nombre = ot.estado.nombre if ot.estado else ''
            event_color = get_ot_event_color(estado_nombre)
            calendar_events.append({
                'title': f"OT-{ot.solicitud.consecutivo} - {ot.tecnico_asignado}",
                'start': ot.fecha_actividad.date().isoformat(),
                'url': (
                    reverse('cierre_ot', args=[ot.id])
                    if puede_gestionar else ''
                ),
                'backgroundColor': event_color,
                'borderColor': event_color,
                'textColor': '#ffffff',
            })

    vista_calendario = request.GET.get('vista') == 'calendario'
    productos_almacen = (
        Producto.objects.filter(
            tipo_producto=Producto.REPUESTO,
            activo=True,
        ).select_related('material_asociado').order_by('nombre', 'codigo')
        if es_tecnico
        else Producto.objects.none()
    )
    bodegas_materiales = (
        list(_bodegas_disponibles_para_tecnico(request.user))
        if es_tecnico
        else []
    )
    stock_productos_por_bodega = _stock_productos_por_bodega(
        productos_almacen,
        bodegas_materiales,
    )

    return render(request, 'Gestion_ot/listar_ot.html', {
        'ots': ots,
        'filter_label': filter_label,
        'calendar_events_json': json.dumps(calendar_events),
        'vista_calendario': vista_calendario,
        'puede_gestionar': puede_gestionar,
        'puede_cargar_materiales': es_tecnico,
        'compra_rapida_form': (
            CompraRapidaCampoOTForm() if es_tecnico else None
        ),
        'materiales_catalogo': (
            Material.objects.filter(categoria='repuestos').order_by('nombre')
            if es_tecnico else Material.objects.none()
        ),
        'productos_almacen': productos_almacen,
        'bodegas_materiales': bodegas_materiales,
        'stock_productos_por_bodega': stock_productos_por_bodega,
    })


def _tarifa_hora_rentabilidad(configuracion):
    if configuracion.tipo_pago == 'por_dia':
        if configuracion.valor_dia is None:
            return None
        return Decimal(configuracion.valor_dia) / Decimal('7')
    if configuracion.tipo_pago == 'salario_fijo':
        if configuracion.salario_mensual is None:
            return None
        return Decimal(configuracion.salario_mensual) / Decimal('210')
    if configuracion.valor_hora_normal is None:
        return None
    return Decimal(configuracion.valor_hora_normal)


def _es_admin_rentabilidad(request):
    alcance = obtener_alcance(request)
    if alcance.rol in ('administrador', 'tecnico'):
        return False

    user = request.user
    return (
        user.is_staff
        or user.is_superuser
        or user.groups.filter(name__in=['Admin', 'Supervisor']).exists()
    )


def _calcular_costos_ot(ot, cierre):
    from gestion_mantenimiento.users.models import ConfiguracionPago

    materiales = list(ot.materiales.all())
    ingreso_materiales = sum(
        (
            material_ot.precio_venta_aplicado * material_ot.cantidad
            for material_ot in materiales
        ),
        Decimal('0.00'),
    ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    costo_materiales = sum(
        (
            material_ot.costo_real * material_ot.cantidad
            for material_ot in materiales
        ),
        Decimal('0.00'),
    ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    valor_mano_obra = cierre.valor_mano_obra or Decimal('0.00')
    ingreso_total = ingreso_materiales + valor_mano_obra

    horas = None
    costo_nomina = None
    if cierre.hora_inicio and cierre.hora_fin and cierre.fecha_inicio_actividad:
        fecha_cierre = timezone.localtime(cierre.fecha_inicio_actividad).date()
        inicio = datetime.datetime.combine(fecha_cierre, cierre.hora_inicio)
        fin = datetime.datetime.combine(fecha_cierre, cierre.hora_fin)
        if fin < inicio:
            fin += datetime.timedelta(days=1)
        horas = Decimal(str((fin - inicio).total_seconds())) / Decimal('3600')
        if horas <= 0:
            horas = None
        else:
            configuracion = ConfiguracionPago.objects.filter(
                usuario__username=ot.tecnico_asignado,
            ).first()
            if configuracion:
                tarifa_hora = _tarifa_hora_rentabilidad(configuracion)
                if tarifa_hora is not None:
                    costo_nomina = (tarifa_hora * horas).quantize(
                        Decimal('0.01'),
                        rounding=ROUND_HALF_UP,
                    )

    ganancia = None
    margen = None
    if costo_nomina is not None:
        ganancia = ingreso_total - costo_materiales - costo_nomina
        if ingreso_total:
            margen = (ganancia * Decimal('100') / ingreso_total).quantize(
                Decimal('0.01'),
                rounding=ROUND_HALF_UP,
            )

    return {
        'ingreso_materiales': ingreso_materiales,
        'costo_materiales': costo_materiales,
        'valor_mano_obra': valor_mano_obra,
        'ingreso_total': ingreso_total,
        'horas': horas,
        'costo_nomina': costo_nomina,
        'ganancia': ganancia,
        'margen': margen,
    }


@login_required
def facturacion_admin(request):
    if not _es_admin_rentabilidad(request):
        messages.error(request, 'No tenés permiso para acceder a Facturación.')
        return redirect('dashboard')

    ots = _ordenes_filtradas_por_co(request, OrdenTrabajo.objects.filter(
        estado__nombre__in=['en revision', 'finalizada'],
        cierreot__estado_facturacion__in=['pendiente', 'sin_prefactura'],
    )).select_related(
        'estado',
        'solicitud__equipo',
        'solicitud__ubicacion',
        'cierreot',
    )

    tecnico = request.GET.get('tecnico', '').strip()
    cliente = request.GET.get('cliente', '').strip()
    fecha_inicio = request.GET.get('fecha_inicio', '').strip()
    fecha_fin = request.GET.get('fecha_fin', '').strip()
    orden_solicitado = request.GET.get('orden', 'ot').strip()
    direccion_solicitada = request.GET.get('direccion', 'desc').strip()
    campos_orden = {
        'ot': 'pk',
        'tecnico': 'tecnico_asignado',
        'cliente': 'solicitud__ubicacion__nombre',
        'fecha': 'cierreot__fecha_inicio_actividad',
    }
    orden_actual = orden_solicitado if orden_solicitado in campos_orden else 'ot'
    direccion_actual = direccion_solicitada if direccion_solicitada in {'asc', 'desc'} else 'desc'

    tecnicos = ots.order_by().values_list('tecnico_asignado', flat=True).distinct()
    if tecnico:
        ots = ots.filter(tecnico_asignado__iexact=tecnico)
    if cliente:
        ots = ots.filter(
            Q(solicitud__ubicacion__nombre__icontains=cliente)
            | Q(solicitud__PDV__icontains=cliente)
        )

    fecha_inicio_parseada = parse_date(fecha_inicio) if fecha_inicio else None
    fecha_fin_parseada = parse_date(fecha_fin) if fecha_fin else None
    fechas_invalidas = (
        (fecha_inicio and fecha_inicio_parseada is None)
        or (fecha_fin and fecha_fin_parseada is None)
    )
    if fechas_invalidas:
        messages.error(request, 'Ingresá las fechas con un formato válido.')
        ots = ots.none()
    elif fecha_inicio_parseada and fecha_fin_parseada and fecha_inicio_parseada > fecha_fin_parseada:
        messages.error(request, 'La fecha inicial no puede ser posterior a la fecha final.')
        ots = ots.none()
    else:
        if fecha_inicio_parseada:
            ots = ots.filter(
                cierreot__fecha_inicio_actividad__date__gte=fecha_inicio_parseada,
            )
        if fecha_fin_parseada:
            ots = ots.filter(
                cierreot__fecha_inicio_actividad__date__lte=fecha_fin_parseada,
            )

    if orden_actual == 'cliente':
        ots = ots.annotate(
            _cliente_orden=models.Case(
                models.When(
                    solicitud__ubicacion__nombre__gt='',
                    then=models.F('solicitud__ubicacion__nombre'),
                ),
                default=models.F('solicitud__PDV'),
                output_field=models.CharField(),
            )
        )
        campo_orden = '_cliente_orden'
    else:
        campo_orden = campos_orden[orden_actual]
    prefijo_orden = '-' if direccion_actual == 'desc' else ''
    ots = ots.order_by(f'{prefijo_orden}{campo_orden}', '-pk')

    query_params = request.GET.copy()
    query_params.pop('orden', None)
    query_params.pop('direccion', None)
    ordenamientos = {}
    for clave in campos_orden:
        siguiente_direccion = (
            'desc'
            if orden_actual == clave and direccion_actual == 'asc'
            else 'asc'
        )
        query_ordenado = query_params.copy()
        query_ordenado['orden'] = clave
        query_ordenado['direccion'] = siguiente_direccion
        ordenamientos[clave] = {
            'url': f'?{query_ordenado.urlencode()}',
            'direccion': direccion_actual if orden_actual == clave else '',
        }

    eventos_calendario = []
    for ot in ots:
        fecha_cierre = ot.cierreot.fecha_inicio_actividad
        if fecha_cierre:
            fecha_local = (
                timezone.localtime(fecha_cierre).date()
                if timezone.is_aware(fecha_cierre)
                else fecha_cierre.date()
            )
            eventos_calendario.append({
                'title': (
                    f"OT-{ot.solicitud.consecutivo} - "
                    f"{ot.solicitud.ubicacion_nombre or 'Sin cliente'} - "
                    f"{ot.tecnico_display or ot.tecnico_asignado}"
                ),
                'start': fecha_local.isoformat(),
                'url': reverse('gestionar_ot_admin', args=[ot.pk]),
                'backgroundColor': '#f59e0b',
                'borderColor': '#d97706',
                'textColor': '#ffffff',
            })

    return render(
        request,
        'Gestion_ot/facturacion_admin.html',
        {
            'ots': ots,
            'tecnicos': tecnicos,
            'filtro_tecnico': tecnico,
            'filtro_cliente': cliente,
            'filtro_fecha_inicio': fecha_inicio,
            'filtro_fecha_fin': fecha_fin,
            'orden_actual': orden_actual,
            'direccion_actual': direccion_actual,
            'ordenamientos': ordenamientos,
            'eventos_calendario': eventos_calendario,
        },
    )


@login_required
def gestionar_ot_admin(request, ot_id):
    if not _es_admin_rentabilidad(request):
        messages.error(request, 'No tenés permiso para gestionar esta OT.')
        return redirect('dashboard')

    ot = get_object_or_404(
        _ordenes_filtradas_por_co(
            request,
            OrdenTrabajo.objects.select_related(
                'solicitud__equipo',
                'solicitud__ubicacion',
                'estado',
            ).prefetch_related('materiales__material'),
        ),
        pk=ot_id,
    )
    cierre, _ = CierreOt.objects.get_or_create(orden_trabajo=ot)

    if request.method == 'POST':
        post_data = request.POST.copy()
        post_data.setdefault('valor_mano_obra', str(cierre.valor_mano_obra or Decimal('0.00')))
        form = CierreOtFacturacionForm(post_data, instance=cierre)
        if form.is_valid():
            cierre = form.save(commit=False)
            if cierre.estado_facturacion == 'sin_prefactura':
                cierre.estado_facturacion = 'pendiente'
            cierre.save()
            messages.success(request, 'Se generó la prefactura de la OT.')
            return redirect('facturacion_admin')
    else:
        form = CierreOtFacturacionForm(instance=cierre)

    filas_materiales = [
        {
            'material_ot': material_ot,
            'form': MaterialOTAdminForm(instance=material_ot),
            'subtotal': (
                material_ot.precio_venta_aplicado * material_ot.cantidad
            ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
        }
        for material_ot in ot.materiales.all()
    ]
    resumen = _calcular_costos_ot(ot, cierre)
    productos_almacen = Producto.objects.filter(
        tipo_producto=Producto.REPUESTO,
        activo=True,
    ).order_by('nombre', 'codigo')
    productos_almacen = list(productos_almacen)
    costos_promedio_productos = {
        str(producto.pk): str(producto.costo_promedio_actual)
        for producto in productos_almacen
    }
    bodegas_materiales = list(_bodegas_disponibles_para_ot(ot))
    stock_productos_por_bodega = _stock_productos_por_bodega(
        productos_almacen,
        bodegas_materiales,
    )
    return render(
        request,
        'Gestion_ot/gestionar_ot_admin.html',
        {
            'ot': ot,
            'cierre': cierre,
            'form': form,
            'material_admin_form': MaterialOTForm(
                bodegas_queryset=Bodega.objects.filter(
                    pk__in=[bodega.pk for bodega in bodegas_materiales],
                    activa=True,
                ),
            ),
            'compra_rapida_form': CompraRapidaCampoOTForm(
                permitir_margen=True,
            ),
            'productos_almacen': productos_almacen,
            'costos_promedio_productos': costos_promedio_productos,
            'bodegas_materiales': bodegas_materiales,
            'stock_productos_por_bodega': stock_productos_por_bodega,
            'material_catalogo_form': MaterialForm(),
            'categorias_material': [
                ('repuestos', 'Repuestos'),
                ('maquinaria', 'Maquinaria'),
                ('frio', 'Frío / Refrigeración'),
                ('locativos', 'Locativos'),
                ('servicios', 'Servicios'),
            ],
            'materiales_catalogo': Material.objects.order_by('nombre'),
            'servicios_catalogo': Material.objects.order_by('nombre'),
            'servicios_ot': ot.servicios_facturados.all(),
            'filas_materiales': filas_materiales,
            'resumen': resumen,
            'material_total_inicial': sum(
                (
                    material_ot.precio_venta_aplicado * material_ot.cantidad
                    for material_ot in ot.materiales.all()
                ),
                Decimal('0.00'),
            ),
            'actualizar_mano_obra_url': reverse('actualizar_mano_obra', args=[ot.pk]),
        },
    )


@login_required
@require_POST
def regenerar_informe_ot_admin(request, ot_id):
    if not _es_admin_rentabilidad(request):
        messages.error(request, 'No tenés permiso para regenerar el informe de esta OT.')
        return redirect('dashboard')

    ot = get_object_or_404(_ordenes_filtradas_por_co(request), pk=ot_id)
    cierre = get_object_or_404(CierreOt, orden_trabajo=ot)

    with transaction.atomic():
        cierre = CierreOt.objects.select_for_update().get(pk=cierre.pk)
        proceso = ProcesoInforme.objects.select_for_update().filter(
            cierre_ot=cierre,
        ).order_by('-updated_at').first()
        if proceso is None:
            proceso = ProcesoInforme(
                cierre_ot=cierre,
                operation_id=uuid.uuid4().hex,
            )

        foto_count = cierre.imagenes.count()
        proceso.estado = ProcesoInforme.VALIDANDO_ARCHIVOS
        proceso.mensaje = 'Regeneración manual del informe en cola'
        proceso.email_enviado = False
        proceso.email_sent_at = None
        proceso.intentos = 0
        proceso.last_error = ''
        proceso.expected_images = foto_count
        proceso.confirmed_images = foto_count
        proceso.started_at = timezone.now()
        proceso.finished_at = None
        proceso.pdf_path = ''
        proceso.pdf_size_bytes = None
        proceso.save()
        _programar_proceso_informe(proceso.operation_id)

    messages.success(
        request,
        f'Se encoló la regeneración del informe PDF; se incluirán {foto_count} fotos registradas.',
    )
    return redirect('gestionar_ot_admin', ot_id=ot.pk)


@login_required
@require_POST
def agregar_material_ot_admin(request, ot_id):
    if not _es_admin_rentabilidad(request):
        messages.error(request, 'No tenés permiso para agregar materiales a esta OT.')
        return redirect('dashboard')

    ot = get_object_or_404(_ordenes_filtradas_por_co(request), pk=ot_id)
    post_data = request.POST.copy()
    aplicar_margen = post_data.get('aplicar_margen', '1')
    if aplicar_margen not in {'0', '1'}:
        messages.error(request, 'La opción de margen seleccionada no es válida.')
        return redirect('gestionar_ot_admin', ot_id=ot.pk)

    material_name = post_data.get('material_name', '').strip()
    if post_data.get('producto_almacen') and not post_data.get('material'):
        messages.error(
            request,
            'Para descontar un producto de almacén, selecciona un material existente del catálogo.',
        )
        return redirect('gestionar_ot_admin', ot_id=ot.pk)
    bodegas_ot = _bodegas_disponibles_para_ot(ot)

    category_by_prefix = {
        prefix: category
        for category, prefix in Material.CATEGORIA_PREFIJOS.items()
        if category != 'servicios'
    }
    category_prefix = post_data.get('categoria', 'R')
    category = category_by_prefix.get(category_prefix)
    if category is None:
        messages.error(request, 'La categoría seleccionada para el material no es válida.')
        return redirect('gestionar_ot_admin', ot_id=ot.pk)

    form = MaterialOTForm(
        post_data,
        request.FILES,
        bodegas_queryset=bodegas_ot,
    )
    if not form.is_valid() and not post_data.get('material') and material_name:
        validation_errors = set(form.errors) - {'material'}
        if not validation_errors and len(material_name) <= 150:
            with transaction.atomic():
                material = Material.objects.select_for_update().filter(
                    categoria=category,
                    nombre__iexact=material_name,
                ).order_by('pk').first()
                if material is None:
                    costo_real = form.cleaned_data.get('costo_real')
                    if costo_real is not None:
                        material = Material(
                            categoria=category,
                            nombre=material_name,
                            costo_base=costo_real,
                            precio_venta_sugerido=_precio_venta_desde_costo(
                                costo_real,
                                category,
                            ),
                        )
                        material.save()
                if material:
                    asegurar_producto_desde_material(material)
                    post_data['material'] = str(material.pk)
            if post_data.get('material'):
                form = MaterialOTForm(
                    post_data,
                    request.FILES,
                    bodegas_queryset=bodegas_ot,
                )
    if not form.is_valid():
        messages.error(
            request,
            f'No se pudo agregar el material: {form.errors.as_text()}',
        )
        return redirect('gestionar_ot_admin', ot_id=ot.pk)

    material_ot = form.save(commit=False)
    material_ot.precio_venta_aplicado = (
        _precio_venta_desde_costo(
            material_ot.costo_real,
            material_ot.material.categoria,
        )
        if aplicar_margen == '1'
        else material_ot.costo_real
    )
    try:
        _, creado = _guardar_material_ot_sin_reintento(
            ot,
            material_ot,
            request.user,
            aplicar_margen=aplicar_margen == '1',
        )
    except ValidationError as exc:
        messages.error(
            request,
            f'No se pudo agregar el material: {" ".join(exc.messages)}',
        )
        return redirect('gestionar_ot_admin', ot_id=ot.pk)
    if creado:
        messages.success(
            request,
            'Se agregó el material a la OT; el resumen financiero fue actualizado.',
        )
    else:
        messages.info(request, 'Ese material ya estaba agregado; no se creó otra línea.')
    return redirect('gestionar_ot_admin', ot_id=ot.pk)


@login_required
@require_POST
def agregar_servicio_ot_admin(request, ot_id):
    es_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest'
    if not _es_admin_rentabilidad(request):
        if es_ajax:
            return JsonResponse(
                {'ok': False, 'error': 'No tenés permiso para agregar servicios a esta OT.'},
                status=403,
            )
        messages.error(request, 'No tenés permiso para agregar servicios a esta OT.')
        return redirect('dashboard')

    ot = get_object_or_404(_ordenes_filtradas_por_co(request), pk=ot_id)
    form = ServicioOTForm(request.POST)
    if not form.is_valid():
        if es_ajax:
            return JsonResponse(
                {'ok': False, 'error': form.errors.as_text()},
                status=400,
            )
        messages.error(
            request,
            f'No se pudo agregar el servicio: {form.errors.as_text()}',
        )
        return redirect('gestionar_ot_admin', ot_id=ot.pk)

    nombre = form.cleaned_data['nombre'].strip()
    categoria = form.cleaned_data['categoria'] or 'todos'
    cantidad = form.cleaned_data['cantidad']
    precio_unitario = form.cleaned_data['precio_unitario']
    total_servicio = (cantidad * precio_unitario).quantize(Decimal('0.01'))
    with transaction.atomic():
        categorias_busqueda = (
            [categoria] if categoria != 'todos' else [
                value for value, _ in Material.CATEGORIA_CHOICES
            ]
        )
        servicio_catalogo = Material.objects.filter(
            categoria__in=categorias_busqueda,
            nombre__iexact=nombre,
        ).order_by('pk').first()
        if servicio_catalogo is None:
            categoria_nueva = 'servicios' if categoria == 'todos' else categoria
            servicio_catalogo = Material(
                categoria=categoria_nueva,
                nombre=nombre,
                costo_base=Decimal('0.00'),
                precio_venta_sugerido=precio_unitario,
            )
            servicio_catalogo.save()

        servicio = ServicioOT.objects.create(
            orden_trabajo=ot,
            nombre=nombre,
            cantidad=cantidad,
            precio_unitario=precio_unitario,
        )
        cierre, _ = CierreOt.objects.get_or_create(orden_trabajo=ot)
        cierre.valor_mano_obra = (
            (cierre.valor_mano_obra or Decimal('0.00'))
            + total_servicio
        )
        cierre.save(update_fields=['valor_mano_obra'])
        resumen = _calcular_costos_ot(ot, cierre)

    if es_ajax:
        return JsonResponse({
            'ok': True,
            'id': servicio.pk,
            'nombre': servicio.nombre,
            'cantidad': str(servicio.cantidad),
            'precio_unitario': str(servicio.precio_unitario),
            'total': str(servicio.total),
            'delete_url': reverse(
                'eliminar_servicio_ot_admin',
                args=[ot.pk, servicio.pk],
            ),
            'mano_obra': str(resumen['valor_mano_obra']),
            'total_materiales': str(resumen['ingreso_materiales']),
            'costo_materiales': str(resumen['costo_materiales']),
            'total_facturado': str(resumen['ingreso_total']),
            'costo_nomina': (
                str(resumen['costo_nomina'])
                if resumen['costo_nomina'] is not None
                else None
            ),
            'ganancia': (
                str(resumen['ganancia'])
                if resumen['ganancia'] is not None
                else None
            ),
            'margen': (
                str(resumen['margen'])
                if resumen['margen'] is not None
                else None
            ),
        })

    messages.success(request, 'Se agregó el servicio y se actualizó el valor de mano de obra.')
    return redirect('gestionar_ot_admin', ot_id=ot.pk)


@login_required
@require_POST
def eliminar_servicio_ot_admin(request, ot_id, servicio_id):
    if not _es_admin_rentabilidad(request):
        return JsonResponse(
            {'ok': False, 'error': 'No tenés permiso para eliminar servicios de esta OT.'},
            status=403,
        )

    with transaction.atomic():
        ot = get_object_or_404(
            _ordenes_filtradas_por_co(
                request,
                OrdenTrabajo.objects.select_for_update(),
            ),
            pk=ot_id,
        )
        servicio = get_object_or_404(
            ServicioOT.objects.select_for_update(),
            pk=servicio_id,
            orden_trabajo=ot,
        )
        cierre = CierreOt.objects.select_for_update().filter(
            orden_trabajo=ot,
        ).first()
        if cierre is None:
            return JsonResponse(
                {'ok': False, 'error': 'No se encontró el cierre asociado a la OT.'},
                status=409,
            )

        valor_mano_obra = cierre.valor_mano_obra or Decimal('0.00')
        if servicio.total > valor_mano_obra:
            return JsonResponse(
                {
                    'ok': False,
                    'error': 'El total de mano de obra no coincide con el servicio; no se eliminó.',
                },
                status=409,
            )

        servicio.delete()
        cierre.valor_mano_obra = (valor_mano_obra - servicio.total).quantize(
            Decimal('0.01'),
            rounding=ROUND_HALF_UP,
        )
        cierre.save(update_fields=['valor_mano_obra'])
        resumen = _calcular_costos_ot(ot, cierre)

    return JsonResponse({
        'ok': True,
        'servicio_id': servicio_id,
        'mano_obra': str(resumen['valor_mano_obra']),
        'total_facturado': str(resumen['ingreso_total']),
    })


@login_required
@require_POST
def actualizar_mano_obra(request, ot_id):
    if not _es_admin_rentabilidad(request):
        return JsonResponse({'ok': False, 'error': 'No tenés permiso para modificar la facturación.'}, status=403)

    ot = get_object_or_404(
        _ordenes_filtradas_por_co(
            request,
            OrdenTrabajo.objects.select_related('cierreot').prefetch_related('materiales'),
        ),
        pk=ot_id,
    )
    post_data = request.POST.copy()
    post_data.setdefault(
        'valor_mano_obra',
        str(ot.cierreot.valor_mano_obra or Decimal('0.00')),
    )
    form = CierreOtFacturacionForm(post_data, instance=ot.cierreot)
    if not form.is_valid():
        return JsonResponse(
            {'ok': False, 'errors': form.errors.get_json_data()},
            status=400,
        )

    cierre = form.save(commit=False)
    if cierre.estado_facturacion == 'sin_prefactura':
        cierre.estado_facturacion = 'pendiente'
    cierre.save()
    resumen = _calcular_costos_ot(ot, cierre)
    return JsonResponse({
        'ok': True,
        'total_materiales': resumen['ingreso_materiales'],
        'mano_obra': resumen['valor_mano_obra'],
        'total_facturado': resumen['ingreso_total'],
        'costo_nomina': resumen['costo_nomina'],
        'ganancia': resumen['ganancia'],
        'margen': resumen['margen'],
        'estado_facturacion': cierre.estado_facturacion,
        'redirect_url': reverse('facturacion_admin'),
    })


@login_required
@require_POST
def actualizar_material_ot_admin(request, ot_id, material_ot_id):
    if not _es_admin_rentabilidad(request):
        return redirect('dashboard')

    try:
        with transaction.atomic():
            material_ot = get_object_or_404(
                MaterialOT.objects.select_for_update(of=('self',)).select_related(
                    'orden_trabajo',
                    'producto_almacen',
                    'bodega_origen',
                ).filter(
                    orden_trabajo__in=_ordenes_filtradas_por_co(request),
                ),
                pk=material_ot_id,
                orden_trabajo_id=ot_id,
            )
            cantidad_anterior = material_ot.cantidad
            costo_anterior = material_ot.costo_real
            form = MaterialOTAdminForm(request.POST, instance=material_ot)
            if not form.is_valid():
                messages.error(
                    request,
                    f'No se pudo actualizar el material: {form.errors.as_text()}',
                )
                return redirect('gestionar_ot_admin', ot_id=ot_id)

            actualizado = form.save(commit=False)
            producto_id = material_ot.producto_almacen_id
            if producto_id and actualizado.cantidad != cantidad_anterior:
                producto = Producto.objects.select_for_update().get(pk=producto_id)
                bodega = (
                    material_ot.bodega_origen
                    if material_ot.bodega_origen_id
                    else Bodega.obtener_principal()
                )
                diferencia = actualizado.cantidad - cantidad_anterior
                if diferencia > 0:
                    disponible = producto.stock_en_bodega(bodega)
                    if disponible < diferencia:
                        messages.error(
                            request,
                            f'No se pudo aumentar la cantidad: stock insuficiente en {bodega}. '
                            f'Disponible: {disponible} {producto.unidad_medida}.',
                        )
                        return redirect('gestionar_ot_admin', ot_id=ot_id)
                    MovimientoInventario.objects.create(
                        producto=producto,
                        bodega=bodega,
                        tipo=MovimientoInventario.SALIDA,
                        origen_operacion=MovimientoInventario.CONSUMO_OT,
                        cantidad=diferencia,
                        costo_unitario=producto.costo_promedio_actual,
                        usuario=request.user,
                        orden_trabajo=material_ot.orden_trabajo,
                        documento_referencia=f'OT-{ot_id}',
                        observaciones=f'Ajuste de cantidad de MaterialOT #{material_ot.pk}.',
                    )
                else:
                    MovimientoInventario.objects.create(
                        producto=producto,
                        bodega=bodega,
                        tipo=MovimientoInventario.ENTRADA,
                        origen_operacion=MovimientoInventario.REINTEGRO_OT,
                        cantidad=-diferencia,
                        costo_unitario=costo_anterior,
                        usuario=request.user,
                        orden_trabajo=material_ot.orden_trabajo,
                        documento_referencia=f'OT-{ot_id}',
                        observaciones=f'Reintegro por ajuste de MaterialOT #{material_ot.pk}.',
                    )
                actualizado.bodega_origen = bodega

            actualizado.save()
            messages.success(
                request,
                'Se actualizaron cantidad, costo y precio de venta del material.',
            )
    except ValidationError as exc:
        messages.error(
            request,
            f'No se pudo actualizar el material: {" ".join(exc.messages)}',
        )
    except IntegrityError:
        logger.exception(
            'Error de integridad al actualizar MaterialOT %s de OT %s',
            material_ot_id,
            ot_id,
        )
        messages.error(
            request,
            'No se pudo actualizar el material por un conflicto de datos. Inténtalo de nuevo.',
        )
    return redirect('gestionar_ot_admin', ot_id=ot_id)


@login_required
@require_POST
def eliminar_material_ot_admin(request, ot_id, material_ot_id):
    if not _es_admin_rentabilidad(request):
        return redirect('dashboard')

    try:
        with transaction.atomic():
            material_ot = get_object_or_404(
                MaterialOT.objects.select_for_update(of=('self',)).select_related(
                    'orden_trabajo',
                    'producto_almacen',
                    'bodega_origen',
                ).filter(
                    orden_trabajo__in=_ordenes_filtradas_por_co(request),
                ),
                pk=material_ot_id,
                orden_trabajo_id=ot_id,
            )
            if material_ot.producto_almacen_id:
                producto = Producto.objects.select_for_update().get(
                    pk=material_ot.producto_almacen_id,
                )
                bodega = (
                    material_ot.bodega_origen
                    if material_ot.bodega_origen_id
                    else Bodega.obtener_principal()
                )
                MovimientoInventario.objects.create(
                    producto=producto,
                    bodega=bodega,
                    tipo=MovimientoInventario.ENTRADA,
                    origen_operacion=MovimientoInventario.REINTEGRO_OT,
                    cantidad=material_ot.cantidad,
                    costo_unitario=material_ot.costo_real,
                    usuario=request.user,
                    orden_trabajo=material_ot.orden_trabajo,
                    documento_referencia=f'OT-{ot_id}',
                    observaciones=(
                        f'Reintegro por eliminación de MaterialOT #{material_ot.pk}.'
                    ),
                )
            material_ot.delete()
    except ValidationError as exc:
        messages.error(
            request,
            f'No se pudo eliminar el material: {" ".join(exc.messages)}',
        )
    except IntegrityError:
        logger.exception(
            'Error de integridad al eliminar MaterialOT %s de OT %s',
            material_ot_id,
            ot_id,
        )
        messages.error(
            request,
            'No se pudo eliminar el material por un conflicto de datos. Inténtalo de nuevo.',
        )
    else:
        messages.success(request, 'Se eliminó el material de esta OT.')
    return redirect('gestionar_ot_admin', ot_id=ot_id)


@login_required
def rentabilidad_admin(request):
    if not _es_admin_rentabilidad(request):
        messages.error(request, 'No tenés permiso para acceder a esta sección.')
        return redirect('dashboard')

    hoy = timezone.localdate()
    try:
        fecha_inicio = datetime.date.fromisoformat(
            request.GET.get('desde') or hoy.replace(day=1).isoformat()
        )
        fecha_fin = datetime.date.fromisoformat(
            request.GET.get('hasta') or hoy.isoformat()
        )
    except ValueError:
        return HttpResponseBadRequest('Las fechas deben tener formato AAAA-MM-DD.')
    if fecha_inicio > fecha_fin:
        return HttpResponseBadRequest('La fecha inicial no puede ser posterior a la fecha final.')

    tecnicos = User.objects.filter(groups__name='Tecnico').order_by('username').distinct()
    tecnico_id = request.GET.get('tecnico', '').strip()
    ots = _ordenes_filtradas_por_co(request, OrdenTrabajo.objects.filter(
        cierreot__fecha_inicio_actividad__date__range=(fecha_inicio, fecha_fin),
        cierreot__estado_facturacion__in=('pendiente', 'facturada'),
    ))
    if tecnico_id:
        try:
            tecnico = tecnicos.get(pk=int(tecnico_id))
        except (ValueError, User.DoesNotExist):
            return HttpResponseBadRequest('El técnico seleccionado no es válido.')
        ots = ots.filter(tecnico_asignado=tecnico.username)

    ots = ots.select_related(
        'solicitud__equipo',
        'solicitud__ubicacion',
        'cierreot',
    ).prefetch_related('materiales').order_by(
        '-cierreot__fecha_inicio_actividad',
        '-solicitud__consecutivo',
    )
    usernames = {ot.tecnico_asignado for ot in ots}
    from gestion_mantenimiento.users.models import ConfiguracionPago

    configuraciones = {
        config.usuario.username: config
        for config in ConfiguracionPago.objects.select_related('usuario').filter(
            usuario__username__in=usernames,
        )
    }

    filas = []
    for ot in ots:
        cierre = ot.cierreot
        ingreso_materiales = sum(
            (
                material_ot.precio_venta_aplicado * material_ot.cantidad
                for material_ot in ot.materiales.all()
            ),
            Decimal('0.00'),
        ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        costo_materiales = sum(
            (
                material_ot.costo_real * material_ot.cantidad
                for material_ot in ot.materiales.all()
            ),
            Decimal('0.00'),
        ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        valor_mano_obra = cierre.valor_mano_obra or Decimal('0.00')
        ingreso_total = ingreso_materiales + valor_mano_obra

        configuracion = configuraciones.get(ot.tecnico_asignado)
        horas = None
        costo_nomina = None
        motivo_sin_calculo = ''
        if not cierre.hora_inicio or not cierre.hora_fin:
            motivo_sin_calculo = 'Faltan las horas de inicio o fin del cierre.'
        elif not configuracion:
            motivo_sin_calculo = 'El técnico no tiene configuración de pago.'
        else:
            fecha_cierre = timezone.localtime(cierre.fecha_inicio_actividad).date()
            inicio = datetime.datetime.combine(fecha_cierre, cierre.hora_inicio)
            fin = datetime.datetime.combine(fecha_cierre, cierre.hora_fin)
            if fin < inicio:
                fin += datetime.timedelta(days=1)
            horas = Decimal(str((fin - inicio).total_seconds())) / Decimal('3600')
            if horas <= 0:
                horas = None
                motivo_sin_calculo = 'La duración registrada no es válida.'
            else:
                tarifa_hora = _tarifa_hora_rentabilidad(configuracion)
                if tarifa_hora is None:
                    horas = None
                    motivo_sin_calculo = 'Falta el valor de pago necesario en la configuración del técnico.'
                else:
                    costo_nomina = (tarifa_hora * horas).quantize(
                        Decimal('0.01'),
                        rounding=ROUND_HALF_UP,
                    )

        ganancia = None
        margen = None
        costos_totales = None
        if costo_nomina is not None:
            costos_totales = costo_materiales + costo_nomina
            ganancia = ingreso_total - costo_materiales - costo_nomina
            if ingreso_total:
                margen = (ganancia * Decimal('100') / ingreso_total).quantize(
                    Decimal('0.01'),
                    rounding=ROUND_HALF_UP,
                )

        filas.append({
            'ot': ot,
            'fecha': cierre.fecha_inicio_actividad,
            'estado_facturacion': cierre.estado_facturacion,
            'factura_dian_subida': bool(cierre.factura_dian_drive_id),
            'ingreso_materiales': ingreso_materiales,
            'valor_mano_obra': valor_mano_obra,
            'ingreso_total': ingreso_total,
            'costo_materiales': costo_materiales,
            'costos_totales': costos_totales,
            'horas': horas,
            'costo_nomina': costo_nomina,
            'ganancia': ganancia,
            'margen': margen,
            'motivo_sin_calculo': motivo_sin_calculo,
        })

    filas_calculables = [fila for fila in filas if fila['ganancia'] is not None]
    totales = {
        'ingresos': sum(
            (fila['ingreso_total'] for fila in filas_calculables),
            Decimal('0.00'),
        ),
        'ingreso_materiales': sum(
            (fila['ingreso_materiales'] for fila in filas_calculables),
            Decimal('0.00'),
        ),
        'valor_mano_obra': sum(
            (fila['valor_mano_obra'] for fila in filas_calculables),
            Decimal('0.00'),
        ),
        'costo_materiales': sum(
            (fila['costo_materiales'] for fila in filas_calculables),
            Decimal('0.00'),
        ),
        'costo_nomina': sum(
            (fila['costo_nomina'] for fila in filas_calculables),
            Decimal('0.00'),
        ),
        'ganancia': sum(
            (fila['ganancia'] for fila in filas_calculables),
            Decimal('0.00'),
        ),
    }

    ubicaciones_raiz_cache = {}

    def obtener_ubicacion_raiz(ubicacion):
        if ubicacion is None:
            return None

        camino = []
        actual = ubicacion
        while actual is not None and actual.pk not in ubicaciones_raiz_cache:
            camino.append(actual)
            actual = actual.parent

        raiz = ubicaciones_raiz_cache.get(actual.pk) if actual is not None else None
        for nodo in reversed(camino):
            if nodo.parent_id is None:
                raiz = nodo
            if raiz is not None:
                ubicaciones_raiz_cache[nodo.pk] = raiz
        return raiz

    def agrupar_filas(clave_y_nombre_por_fila):
        grupos = {}
        for fila in filas_calculables:
            clave, nombre = clave_y_nombre_por_fila(fila)
            if not nombre:
                clave, nombre = None, 'Sin asignar'
            grupo = grupos.setdefault(clave, {
                'nombre': nombre,
                'cantidad_ots': 0,
                'ingresos': Decimal('0.00'),
                'ingreso_materiales': Decimal('0.00'),
                'valor_mano_obra': Decimal('0.00'),
                'costo_materiales': Decimal('0.00'),
                'costo_nomina': Decimal('0.00'),
                'ganancia': Decimal('0.00'),
            })
            grupo['cantidad_ots'] += 1
            grupo['ingresos'] += fila['ingreso_total']
            grupo['ingreso_materiales'] += fila['ingreso_materiales']
            grupo['valor_mano_obra'] += fila['valor_mano_obra']
            grupo['costo_materiales'] += fila['costo_materiales']
            grupo['costo_nomina'] += fila['costo_nomina']
            grupo['ganancia'] += fila['ganancia']

        return sorted(
            grupos.values(),
            key=lambda grupo: (-grupo['ganancia'], grupo['nombre']),
        )

    por_tecnico = agrupar_filas(
        lambda fila: (
            fila['ot'].tecnico_display or fila['ot'].tecnico_asignado,
            fila['ot'].tecnico_display or fila['ot'].tecnico_asignado,
        )
    )

    def clave_cliente(fila):
        raiz = obtener_ubicacion_raiz(fila['ot'].solicitud.ubicacion)
        if raiz is None:
            return None, 'Sin asignar'
        return raiz.pk, raiz.nombre

    por_cliente = agrupar_filas(clave_cliente)
    costos_totales = totales['costo_materiales'] + totales['costo_nomina']
    margen_total = None
    if totales['ingresos']:
        margen_total = (
            totales['ganancia'] * Decimal('100') / totales['ingresos']
        ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

    datos_graficos = {
        'tecnicos': [
            {
                'nombre': resumen['nombre'],
                'ingresos': resumen['ingresos'],
                'costos': resumen['costo_materiales'] + resumen['costo_nomina'],
            }
            for resumen in por_tecnico
        ],
        'clientes': [
            {
                'nombre': resumen['nombre'],
                'ingresos': resumen['ingresos'],
            }
            for resumen in por_cliente
        ],
    }
    return render(
        request,
        'Gestion_ot/rentabilidad.html',
        {
            'filas': filas,
            'fecha_inicio': fecha_inicio,
            'fecha_fin': fecha_fin,
            'tecnicos': tecnicos,
            'tecnico_seleccionado': tecnico_id,
            'totales': totales,
            'costos_totales': costos_totales,
            'margen_total': margen_total,
            'datos_graficos': datos_graficos,
            'por_tecnico': por_tecnico,
            'por_cliente': por_cliente,
            'cantidad_calculable': len(filas_calculables),
            'cantidad_pendiente': len(filas) - len(filas_calculables),
        },
    )


@login_required
@require_GET
def detalle_factura_ot(request, ot_id):
    if not _es_admin_rentabilidad(request):
        return JsonResponse(
            {'ok': False, 'error': 'No tenés permiso para consultar esta factura.'},
            status=403,
        )

    ot = get_object_or_404(
        _ordenes_filtradas_por_co(
            request,
            OrdenTrabajo.objects.select_related(
                'solicitud__equipo',
                'solicitud__ubicacion',
                'cierreot',
            ).prefetch_related(
                'materiales__material',
                'servicios_facturados',
            ),
        ),
        pk=ot_id,
    )
    cierre = ot.cierreot
    materiales = []
    for material_ot in ot.materiales.all():
        total = (material_ot.cantidad * material_ot.precio_venta_aplicado).quantize(
            Decimal('0.01'),
            rounding=ROUND_HALF_UP,
        )
        materiales.append({
            'codigo': material_ot.codigo_historico,
            'descripcion': material_ot.nombre_historico,
            'cantidad': str(material_ot.cantidad),
            'precio_unitario': str(material_ot.precio_venta_aplicado),
            'total': str(total),
        })

    servicios = list(ot.servicios_facturados.all())
    catalogo_servicios = {
        (material.categoria, material.nombre.casefold()): material.codigo
        for material in Material.objects.filter(
            nombre__in=[servicio.nombre for servicio in servicios],
            categoria__in=['servicios', 'maquinaria', 'frio', 'locativos'],
        ).order_by('pk')
    }
    lineas_servicio = []
    total_lineas_servicio = Decimal('0.00')
    for servicio in servicios:
        total = servicio.total
        total_lineas_servicio += total
        codigo = next(
            (
                catalogo_servicios[(categoria, servicio.nombre.casefold())]
                for categoria in ('servicios', 'maquinaria', 'frio', 'locativos')
                if (categoria, servicio.nombre.casefold()) in catalogo_servicios
            ),
            '',
        )
        lineas_servicio.append({
            'codigo': codigo,
            'descripcion': servicio.nombre,
            'cantidad': str(servicio.cantidad),
            'precio_unitario': str(servicio.precio_unitario),
            'total': str(total),
        })

    valor_mano_obra = cierre.valor_mano_obra or Decimal('0.00')
    ajuste_mano_obra = valor_mano_obra - total_lineas_servicio
    if ajuste_mano_obra:
        lineas_servicio.append({
            'codigo': '',
            'descripcion': 'Mano de obra / ajuste registrado',
            'cantidad': '1.00',
            'precio_unitario': str(ajuste_mano_obra),
            'total': str(ajuste_mano_obra),
        })

    ingreso_materiales = sum(
        (Decimal(linea['total']) for linea in materiales),
        Decimal('0.00'),
    )
    subtotal = ingreso_materiales + valor_mano_obra
    return JsonResponse({
        'ok': True,
        'factura': {
            'ot': f"OT-{ot.solicitud.consecutivo}",
            'cliente': ot.solicitud.ubicacion_nombre or '—',
            'equipo': ot.solicitud.equipo.nombre if ot.solicitud.equipo else '—',
            'tecnico': ot.tecnico_display or ot.tecnico_asignado or '—',
            'fecha': (
                timezone.localtime(cierre.fecha_inicio_actividad).strftime('%d/%m/%Y')
                if cierre.fecha_inicio_actividad else '—'
            ),
            'descripcion': (
                cierre.descripcion_falla
                or ot.solicitud.descripcion_problema
                or '—'
            ),
            'materiales': materiales,
            'servicios': lineas_servicio,
            'total_materiales': str(ingreso_materiales),
            'mano_obra': str(valor_mano_obra),
            'subtotal': str(subtotal),
            'impuestos': '0.00',
            'total': str(subtotal),
        },
    })


@login_required
@require_POST
def subir_factura_dian(request, ot_id):
    if not _es_admin_rentabilidad(request):
        return JsonResponse(
            {'success': False, 'error': 'No tenés permiso para cargar facturas DIAN.'},
            status=403,
        )

    cierre = get_object_or_404(
        CierreOt.objects.select_related('orden_trabajo').filter(
            orden_trabajo__in=_ordenes_filtradas_por_co(request),
        ),
        orden_trabajo_id=ot_id,
    )
    ot = cierre.orden_trabajo
    if cierre.factura_dian_drive_id:
        return JsonResponse(
            {'success': False, 'error': 'Esta OT ya tiene una factura DIAN cargada.'},
            status=409,
        )

    uploaded_file = request.FILES.get('factura_dian')
    if uploaded_file is None:
        return JsonResponse(
            {'success': False, 'error': 'Seleccioná el PDF de la factura DIAN.'},
            status=400,
        )

    max_size_bytes = 20 * 1024 * 1024
    if uploaded_file.size > max_size_bytes:
        return JsonResponse(
            {'success': False, 'error': 'El PDF no puede superar los 20 MB.'},
            status=400,
        )

    pdf_bytes = uploaded_file.read(max_size_bytes + 1)
    if len(pdf_bytes) > max_size_bytes:
        return JsonResponse(
            {'success': False, 'error': 'El PDF no puede superar los 20 MB.'},
            status=400,
        )
    if not pdf_bytes.startswith(b'%PDF-'):
        return JsonResponse(
            {'success': False, 'error': 'El archivo seleccionado no parece ser un PDF válido.'},
            status=400,
        )

    drive_folder_id = os.environ.get('GOOGLE_DRIVE_FOLDER_ID', '').strip()
    if not drive_folder_id:
        return JsonResponse(
            {'success': False, 'error': 'El almacenamiento de facturas no está configurado.'},
            status=503,
        )

    filename = f'factura-dian-ot-{ot.pk}.pdf'
    try:
        metadata = subir_pdf_privado_a_drive(
            pdf_bytes,
            filename,
            folder_id=drive_folder_id,
        )
    except (HttpError, OSError, RuntimeError) as exc:
        logger.exception('No se pudo subir la factura DIAN de la OT %s a Drive.', ot.pk)
        return JsonResponse(
            {'success': False, 'error': 'No se pudo guardar el PDF en Google Drive. Inténtalo nuevamente.'},
            status=502,
        )

    drive_file_id = metadata.get('drive_file_id')
    if not drive_file_id:
        logger.error('Google Drive no devolvió un ID para la factura DIAN de la OT %s.', ot.pk)
        return JsonResponse(
            {'success': False, 'error': 'Google Drive no confirmó el almacenamiento del PDF.'},
            status=502,
        )

    cierre.factura_dian_drive_id = drive_file_id
    cierre.estado_facturacion = 'facturada'
    try:
        cierre.full_clean()
        cierre.save(update_fields=['factura_dian_drive_id', 'estado_facturacion'])
    except ValidationError as exc:
        logger.exception('No se pudo guardar el estado de factura DIAN para la OT %s.', ot.pk)
        return JsonResponse(
            {'success': False, 'error': 'El PDF se subió, pero no se pudo actualizar el estado de facturación.'},
            status=500,
        )

    return JsonResponse({'success': True})


@login_required
@require_GET
def descargar_factura_dian(request, ot_id):
    if not _es_admin_rentabilidad(request):
        raise Http404('No tenés permiso para descargar esta factura.')

    cierre = get_object_or_404(
        CierreOt.objects.select_related('orden_trabajo').filter(
            orden_trabajo__in=_ordenes_filtradas_por_co(request),
        ),
        orden_trabajo_id=ot_id,
    )
    if not cierre.factura_dian_drive_id:
        raise Http404('Esta OT no tiene una factura DIAN cargada.')

    response = StreamingHttpResponse(
        iterar_archivo_privado_drive(cierre.factura_dian_drive_id),
        content_type='application/pdf',
    )
    response['Content-Disposition'] = f'attachment; filename="factura-dian-ot-{ot_id}.pdf"'
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    response['X-Accel-Buffering'] = 'no'
    return response


# Vista para cerrar una OT
def _ordenes_visibles_para_usuario(request):
    if obtener_alcance(request).rol == 'tecnico':
        return OrdenTrabajo.objects.filter(tecnico_asignado=request.user.username)
    return _ordenes_filtradas_por_co(request)


def _ot_es_solo_lectura(ot):
    return bool(ot.estado and ot.estado.nombre in ['en revision', 'finalizada'])


def _errores_formulario_json(form):
    return {
        field: [str(error) for error in errors]
        for field, errors in form.errors.items()
    }


def _ot_tecnico_en_proceso(request, ot_id):
    if obtener_alcance(request).rol != 'tecnico':
        return get_object_or_404(OrdenTrabajo.objects.none(), pk=ot_id)

    return get_object_or_404(
        OrdenTrabajo.objects.filter(
            tecnico_asignado=request.user.username,
            estado__nombre='en proceso',
        ),
        pk=ot_id,
    )


def _bodegas_disponibles_para_tecnico(tecnico):
    bodega_principal = Bodega.obtener_principal()
    bodegas = Bodega.objects.filter(pk=bodega_principal.pk, activa=True)
    if tecnico:
        maletin = Bodega.objects.filter(
            tipo=Bodega.MALETIN_TECNICO,
            responsable=tecnico,
            activa=True,
        ).first()
        if maletin:
            bodegas = Bodega.objects.filter(
                pk__in=[bodega_principal.pk, maletin.pk],
                activa=True,
            )
    return bodegas.order_by('tipo', 'nombre', 'codigo')


def _bodegas_disponibles_para_ot(ot):
    tecnico = User.objects.filter(
        username=ot.tecnico_asignado,
        is_active=True,
    ).first()
    return _bodegas_disponibles_para_tecnico(tecnico)


def _stock_productos_por_bodega(productos, bodegas):
    producto_ids = [producto.pk for producto in productos]
    bodega_ids = [bodega.pk for bodega in bodegas]
    if not producto_ids or not bodega_ids:
        return {}
    filas = MovimientoInventario.objects.filter(
        producto_id__in=producto_ids,
        bodega_id__in=bodega_ids,
    ).values(
        'producto_id',
        'bodega_id',
    ).annotate(
        stock=models.Sum(
            models.Case(
                models.When(
                    tipo=MovimientoInventario.SALIDA,
                    then=models.F('cantidad') * Decimal('-1'),
                ),
                default=models.F('cantidad'),
                output_field=models.DecimalField(
                    max_digits=14,
                    decimal_places=3,
                ),
            ),
        ),
    )
    existencias = {}
    for fila in filas:
        existencias.setdefault(str(fila['producto_id']), {})[
            str(fila['bodega_id'])
        ] = str(fila['stock'] or Decimal('0'))
    return existencias


@login_required
def drive_media(request, file_id):
    from gestion_mantenimiento.Activos.models import Equipo, Ubicacion

    stored_prefix = f'drive/{file_id}/'
    visible_ots = _ordenes_visibles_para_usuario(request)
    material_name = MaterialOT.objects.filter(
        foto_factura__startswith=stored_prefix,
        orden_trabajo__in=visible_ots,
    ).values_list('foto_factura', flat=True).first()
    if material_name and obtener_alcance(request).rol == 'administrador':
        raise Http404('Imagen no encontrada.')
    image_name = ImagenCierreOt.objects.filter(
        imagen__startswith=stored_prefix,
        cierre_ot__orden_trabajo__in=visible_ots,
    ).values_list('imagen', flat=True).first()
    stored_name = material_name or image_name

    if not stored_name:
        scope_ids = obtener_scope_ubicacion_ids(request)
        if scope_ids is not None and not scope_ids:
            raise Http404('Imagen no encontrada.')

        location_images = Ubicacion.objects.filter(imagen__startswith=stored_prefix)
        if scope_ids is not None:
            location_images = location_images.filter(pk__in=scope_ids)
        stored_name = location_images.values_list('imagen', flat=True).first()

        if not stored_name:
            equipment_images = Equipo.objects.filter(
                imagen__startswith=stored_prefix,
            ).select_related('parent')
            for equipo in equipment_images:
                if scope_ids is None:
                    stored_name = equipo.imagen.name
                    break

                if equipo.ubicacion_id:
                    if equipo.ubicacion_id in scope_ids:
                        stored_name = equipo.imagen.name
                        break
                    continue

                parent = equipo.parent
                while parent:
                    if parent.ubicacion_id:
                        if parent.ubicacion_id in scope_ids:
                            stored_name = equipo.imagen.name
                        break
                    parent = parent.parent
                if stored_name:
                    break

    if not stored_name:
        raise Http404('Imagen no encontrada.')

    try:
        image_file = GoogleDriveMediaStorage().open(stored_name, 'rb')
    except HttpError as exc:
        if exc.resp.status == 404:
            raise Http404('Imagen no encontrada en Google Drive.') from exc
        raise

    content_type = mimetypes.guess_type(stored_name)[0] or 'application/octet-stream'
    response = FileResponse(image_file, content_type=content_type)
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


def _crear_material_catalogo(request):
    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse(
            {'ok': False, 'error': 'El contenido enviado no es JSON válido.'},
            status=400,
        )
    if not isinstance(data, dict):
        return JsonResponse(
            {'ok': False, 'error': 'Se esperaba un objeto JSON.'},
            status=400,
        )

    form = MaterialForm(data)
    if not form.is_valid():
        return JsonResponse(
            {'ok': False, 'errors': _errores_formulario_json(form)},
            status=400,
        )

    nombre = form.cleaned_data['nombre'].strip()
    try:
        with transaction.atomic():
            material = Material.objects.select_for_update().filter(
                categoria=form.cleaned_data['categoria'],
                nombre__iexact=nombre,
            ).order_by('pk').first()
            creado = material is None
            if creado:
                material = form.save(commit=False)
                material.nombre = nombre
                material.precio_venta_sugerido = _precio_venta_desde_costo(
                    material.costo_base,
                    material.categoria,
                )
                material.save()
            producto = asegurar_producto_desde_material(material)
    except IntegrityError:
        logger.exception('Conflicto al crear o sincronizar material %s', nombre)
        return JsonResponse(
            {'ok': False, 'error': 'Ya existe un material con ese código.'},
            status=409,
        )

    return JsonResponse({
        'ok': True,
        'id': material.pk,
        'codigo': material.codigo,
        'nombre': material.nombre,
        'costo_base': str(material.costo_base),
        'producto_almacen_id': producto.pk if producto else None,
        'producto_almacen_codigo': producto.codigo if producto else '',
    }, status=201 if creado else 200)


def _guardar_material_ot_sin_reintento(
    ot,
    material_ot,
    usuario,
    aplicar_margen=True,
):
    observaciones_vacias = not (material_ot.observaciones or '').strip()
    sin_foto = not material_ot.foto_factura

    with transaction.atomic():
        ot_bloqueada = OrdenTrabajo.objects.select_for_update().get(pk=ot.pk)
        material_ot.orden_trabajo = ot_bloqueada

        producto = None
        if material_ot.producto_almacen_id:
            producto = Producto.objects.select_for_update().get(
                pk=material_ot.producto_almacen_id,
            )
            if observaciones_vacias and sin_foto:
                existentes = MaterialOT.objects.filter(
                    orden_trabajo=ot_bloqueada,
                    material=material_ot.material,
                    producto_almacen=producto,
                    cantidad=material_ot.cantidad,
                ).filter(
                    (Q(foto_factura='') | Q(foto_factura__isnull=True))
                    & (Q(observaciones='') | Q(observaciones__isnull=True))
                )
                if material_ot.bodega_origen_id:
                    existentes = existentes.filter(
                        bodega_origen_id=material_ot.bodega_origen_id,
                    )
                existente = existentes.order_by('pk').first()
                if existente:
                    return existente, False

            if material_ot.bodega_origen_id:
                bodega = Bodega.objects.select_for_update().get(
                    pk=material_ot.bodega_origen_id,
                    activa=True,
                )
            else:
                tecnico = User.objects.filter(
                    username=ot_bloqueada.tecnico_asignado,
                    is_active=True,
                ).first()
                maletin = (
                    Bodega.objects.select_for_update().filter(
                        tipo=Bodega.MALETIN_TECNICO,
                        responsable=tecnico,
                        activa=True,
                    ).first()
                    if tecnico
                    else None
                )
                bodega = (
                    maletin
                    if maletin
                    and producto.stock_en_bodega(maletin) >= material_ot.cantidad
                    else Bodega.obtener_principal()
                )
                bodega = Bodega.objects.select_for_update().get(pk=bodega.pk)

            if observaciones_vacias and sin_foto and not material_ot.bodega_origen_id:
                existente = MaterialOT.objects.filter(
                    orden_trabajo=ot_bloqueada,
                    material=material_ot.material,
                    producto_almacen=producto,
                    cantidad=material_ot.cantidad,
                    bodega_origen=bodega,
                ).filter(
                    (Q(foto_factura='') | Q(foto_factura__isnull=True))
                    & (Q(observaciones='') | Q(observaciones__isnull=True))
                ).order_by('pk').first()
                if existente:
                    return existente, False

            stock_actual = producto.stock_en_bodega(bodega)
            if stock_actual < material_ot.cantidad:
                raise ValidationError(
                    f'Stock insuficiente para {producto} en {bodega}. Disponible: '
                    f'{stock_actual} {producto.unidad_medida}.',
                )
            material_ot.bodega_origen = bodega
            material_ot.costo_real = producto.costo_promedio_actual
        if aplicar_margen:
            material_ot.precio_venta_aplicado = _precio_venta_desde_costo(
                material_ot.costo_real,
                material_ot.material.categoria,
            )
        else:
            material_ot.precio_venta_aplicado = material_ot.costo_real

        if producto is None and observaciones_vacias and sin_foto:
            existente = MaterialOT.objects.filter(
                orden_trabajo=ot_bloqueada,
                material=material_ot.material,
                cantidad=material_ot.cantidad,
                costo_real=material_ot.costo_real,
                precio_venta_aplicado=material_ot.precio_venta_aplicado,
            ).filter(
                (Q(foto_factura='') | Q(foto_factura__isnull=True))
                & (Q(observaciones='') | Q(observaciones__isnull=True))
            ).order_by('pk').first()
            if existente:
                return existente, False

        material_ot.save()
        if producto:
            MovimientoInventario.objects.create(
                producto=producto,
                bodega=material_ot.bodega_origen,
                tipo=MovimientoInventario.SALIDA,
                origen_operacion=MovimientoInventario.CONSUMO_OT,
                cantidad=material_ot.cantidad,
                costo_unitario=material_ot.costo_real,
                usuario=usuario,
                orden_trabajo=ot_bloqueada,
                documento_referencia=f'OT-{ot_bloqueada.pk}',
                observaciones=f'Consumo de MaterialOT #{material_ot.pk}.',
            )
        return material_ot, True


def _respuesta_material_ot(material_ot, duplicado=False):
    return {
        'ok': True,
        'id': material_ot.pk,
        'material': material_ot.nombre_historico,
        'codigo': material_ot.codigo_historico,
        'producto_almacen': (
            str(material_ot.producto_almacen)
            if material_ot.producto_almacen_id
            else ''
        ),
        'cantidad': str(material_ot.cantidad),
        'costo_real': str(material_ot.costo_real),
        'foto_url': material_ot.foto_factura.url if material_ot.foto_factura else '',
        'fecha_registro': material_ot.fecha_registro.isoformat(),
        'observaciones': material_ot.observaciones or '',
        'duplicate': duplicado,
        'message': (
            'Este material ya estaba agregado; se conserva la línea existente.'
            if duplicado
            else ''
        ),
    }


@login_required
@require_POST
def crear_material_ajax(request, ot_id):
    if _es_admin_rentabilidad(request):
        get_object_or_404(_ordenes_filtradas_por_co(request), pk=ot_id)
    else:
        ot = get_object_or_404(_ordenes_visibles_para_usuario(request), pk=ot_id)
        if _ot_es_solo_lectura(ot):
            return JsonResponse(
                {'ok': False, 'error': 'Esta OT está en modo solo lectura.'},
                status=400,
            )

    return _crear_material_catalogo(request)


@login_required
@require_POST
def crear_material_rapido_ajax(request, ot_id):
    _ot_tecnico_en_proceso(request, ot_id)
    return _crear_material_catalogo(request)


@login_required
@require_POST
def agregar_material_ot(request, ot_id):
    ot = get_object_or_404(_ordenes_visibles_para_usuario(request), pk=ot_id)
    if _ot_es_solo_lectura(ot):
        return JsonResponse(
            {'ok': False, 'error': 'Esta OT está en modo solo lectura.'},
            status=400,
        )

    form = MaterialOTForm(
        request.POST,
        request.FILES,
        bodegas_queryset=_bodegas_disponibles_para_ot(ot),
    )
    if not form.is_valid():
        return JsonResponse(
            {'ok': False, 'errors': _errores_formulario_json(form)},
            status=400,
        )

    material_ot = form.save(commit=False)
    try:
        material_ot, creado = _guardar_material_ot_sin_reintento(
            ot,
            material_ot,
            request.user,
        )
    except ValidationError as exc:
        return JsonResponse(
            {'ok': False, 'error': ' '.join(exc.messages)},
            status=400,
        )

    return JsonResponse(
        _respuesta_material_ot(material_ot, duplicado=not creado),
        status=201 if creado else 200,
    )


@login_required
@require_POST
def agregar_material_rapido_ot(request, ot_id):
    ot = _ot_tecnico_en_proceso(request, ot_id)
    form = MaterialOTForm(
        request.POST,
        request.FILES,
        bodegas_queryset=_bodegas_disponibles_para_ot(ot),
    )
    if not form.is_valid():
        return JsonResponse(
            {'ok': False, 'errors': _errores_formulario_json(form)},
            status=400,
        )

    material_ot = form.save(commit=False)
    try:
        material_ot, creado = _guardar_material_ot_sin_reintento(
            ot,
            material_ot,
            request.user,
        )
    except ValidationError as exc:
        return JsonResponse(
            {'ok': False, 'error': ' '.join(exc.messages)},
            status=400,
        )

    return JsonResponse(
        _respuesta_material_ot(material_ot, duplicado=not creado),
        status=201 if creado else 200,
    )


def _redirect_compra_rapida_campo(request, ot, es_admin):
    target = request.POST.get('next') or request.headers.get('Referer', '')
    target_path = ''
    if target and url_has_allowed_host_and_scheme(
        target,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        target_path = urlparse(target).path

    listar_path = reverse('listar_ot')
    cierre_path = reverse('cierre_ot', args=[ot.pk])
    admin_path = reverse('gestionar_ot_admin', args=[ot.pk])
    if target_path == listar_path:
        return redirect(target)
    if target_path == cierre_path:
        return redirect(target)
    if es_admin and (
        target_path == admin_path
        or CierreOt.objects.filter(orden_trabajo=ot).exists()
    ):
        return redirect('gestionar_ot_admin', ot_id=ot.pk)
    if es_admin:
        return redirect('listar_ot')
    return redirect('cierre_ot', ot_id=ot.pk)


@login_required
@require_POST
def compra_rapida_campo_ot(request, ot_id):
    is_ajax = (
        request.headers.get('x-requested-with') == 'XMLHttpRequest'
        or 'application/json' in request.headers.get('Accept', '').lower()
    )
    es_admin = _es_admin_rentabilidad(request)
    if es_admin:
        ot = get_object_or_404(
            _ordenes_filtradas_por_co(request),
            pk=ot_id,
        )
    else:
        ot = get_object_or_404(
            _ordenes_visibles_para_usuario(request),
            pk=ot_id,
        )
        if _ot_es_solo_lectura(ot):
            error = 'Esta OT está en modo solo lectura.'
            if is_ajax:
                return JsonResponse(
                    {'ok': False, 'error': error, 'errors': {}},
                    status=400,
                )
            messages.error(request, error)
            return _redirect_compra_rapida_campo(request, ot, es_admin)

    form = CompraRapidaCampoOTForm(
        request.POST,
        request.FILES,
        permitir_margen=es_admin,
    )
    if not form.is_valid():
        error = 'No se pudo registrar la compra rápida.'
        if is_ajax:
            return JsonResponse(
                {
                    'ok': False,
                    'error': error,
                    'errors': form.errors.get_json_data(),
                },
                status=400,
            )
        messages.error(
            request,
            f'{error} {form.errors.as_text()}',
        )
        return _redirect_compra_rapida_campo(request, ot, es_admin)

    try:
        with transaction.atomic():
            producto = form.cleaned_data.get('producto')
            if producto is None:
                nombre = form.cleaned_data['nombre_producto'].strip()
                producto = Producto.objects.filter(
                    tipo_producto=Producto.REPUESTO,
                    nombre__iexact=nombre,
                ).order_by('pk').first()
                if producto is None:
                    categoria, _ = CategoriaProducto.objects.get_or_create(
                        nombre='Repuestos',
                    )
                    producto = Producto.objects.create(
                        nombre=nombre,
                        tipo_producto=Producto.REPUESTO,
                        categoria=categoria,
                        unidad_medida='Unidad',
                    )

            material_ot, _ = registrar_compra_rapida_campo_ot(
                orden_trabajo=ot,
                producto=producto,
                cantidad=form.cleaned_data['cantidad'],
                costo_unitario=form.cleaned_data['costo_unitario'],
                usuario=request.user,
                proveedor=form.cleaned_data.get('proveedor'),
                numero_factura=form.cleaned_data.get('numero_factura', ''),
                archivo_soporte=form.cleaned_data.get('archivo_soporte'),
                observaciones=form.cleaned_data.get('observaciones', ''),
                aplicar_margen=form.cleaned_data.get('aplicar_margen', True),
            )
    except (IntegrityError, ValidationError) as exc:
        detalle = (
            '; '.join(exc.messages)
            if isinstance(exc, ValidationError)
            else 'No se pudo guardar el producto o la compra.'
        )
        if is_ajax:
            errors = (
                exc.message_dict
                if isinstance(exc, ValidationError) and hasattr(exc, 'message_dict')
                else {}
            )
            return JsonResponse(
                {'ok': False, 'error': detalle, 'errors': errors},
                status=400,
            )
        messages.error(request, f'No se pudo registrar la compra rápida: {detalle}')
        return _redirect_compra_rapida_campo(request, ot, es_admin)
    except (
        GoogleAuthError,
        HttpError,
        ImproperlyConfigured,
        OSError,
        RuntimeError,
    ):
        logger.exception(
            'Fallo de almacenamiento al registrar compra rápida para OT %s',
            ot.pk,
        )
        error = 'No se pudo guardar el soporte de la compra. Intenta nuevamente.'
        if is_ajax:
            return JsonResponse(
                {
                    'ok': False,
                    'error': error,
                    'errors': {'archivo_soporte': [error]},
                },
                status=502,
            )
        messages.error(request, error)
        return _redirect_compra_rapida_campo(request, ot, es_admin)

    if is_ajax:
        return JsonResponse(
            _respuesta_material_ot(material_ot, duplicado=False),
            status=201,
        )
    messages.success(
        request,
        'Compra de campo registrada y vinculada a la orden de trabajo.',
    )
    return _redirect_compra_rapida_campo(request, ot, es_admin)


@login_required
def cierre_ot(request, ot_id):
    logger.info("cierre_ot called ot_id=%s method=%s", ot_id, request.method)
    alcance = obtener_alcance(request)
    if alcance.rol not in ('jefe_de_area', 'tecnico'):
        raise Http404('OT no encontrada.')

    ot = get_object_or_404(_ordenes_visibles_para_usuario(request), id=ot_id)
    cierre_ot, created = CierreOt.objects.get_or_create(orden_trabajo=ot)
    read_only = _ot_es_solo_lectura(ot)
    materiales_catalogo = Material.objects.filter(
        Q(categoria='repuestos') | Q(producto_almacen__isnull=False),
    ).order_by('nombre')
    productos_almacen = Producto.objects.filter(
        tipo_producto=Producto.REPUESTO,
        activo=True,
    ).select_related('material_asociado').order_by('nombre', 'codigo')
    bodegas_materiales = list(_bodegas_disponibles_para_ot(ot))
    stock_productos_por_bodega = _stock_productos_por_bodega(
        productos_almacen,
        bodegas_materiales,
    )
    compra_rapida_form = CompraRapidaCampoOTForm()
    material_catalogo_form = MaterialForm()
    existing_proceso = _get_active_proceso_para_cierre(cierre_ot)
    operation_id = existing_proceso.operation_id if existing_proceso else ''
    if not operation_id:
        latest_proceso = _get_latest_proceso_para_cierre(cierre_ot)
        if latest_proceso and latest_proceso.estado == ProcesoInforme.ERROR and not latest_proceso.email_enviado:
            operation_id = latest_proceso.operation_id
    form_antes = ImagenAntesForm()
    form_despues = ImagenDespuesForm()

    if request.method == 'POST':
        if read_only:
            messages.warning(request, 'Esta OT ya fue enviada a revisión y no puede modificarse.')
            form = CierreOtForm(instance=cierre_ot)
            actividad_formset = CierreOtActividadFormSet(instance=cierre_ot)
            form_antes = ImagenAntesForm()
            form_despues = ImagenDespuesForm()

            for field in form.fields.values():
                field.disabled = True
            for subform in actividad_formset.forms:
                for field in subform.fields.values():
                    field.disabled = True
            form_antes.fields['imagenes_antes'].disabled = True
            form_despues.fields['imagenes_despues'].disabled = True

            return render(request, 'Gestion_ot/cierre_ot.html', {
                'form': form,
                'actividad_formset': actividad_formset,
                'form_antes': form_antes,
                'form_despues': form_despues,
                'ot': ot,
                'materiales_catalogo': materiales_catalogo,
                'productos_almacen': productos_almacen,
                'bodegas_materiales': bodegas_materiales,
                'stock_productos_por_bodega': stock_productos_por_bodega,
                'compra_rapida_form': compra_rapida_form,
                'material_catalogo_form': material_catalogo_form,
                'read_only': read_only,
                'operation_id': operation_id
            })

        logger.debug("cierre_ot POST data keys=%s files keys=%s", list(request.POST.keys()), list(request.FILES.keys()))

        form = CierreOtForm(request.POST, request.FILES, instance=cierre_ot)
        actividad_formset = CierreOtActividadFormSet(request.POST, instance=cierre_ot)
        form_antes = ImagenAntesForm(request.POST, request.FILES)
        form_despues = ImagenDespuesForm(request.POST, request.FILES)

        is_valid_form = form.is_valid()
        is_valid_formset = actividad_formset.is_valid()
        logger.debug("cierre_ot form valid=%s formset valid=%s", is_valid_form, is_valid_formset)
        if not is_valid_form or not is_valid_formset:
            if not is_valid_form:
                logger.error("cierre_ot form errors=%s", form.errors)
            if not is_valid_formset:
                logger.error("cierre_ot formset errors=%s", actividad_formset.errors)
            messages.error(request, f"Errores en el formulario: {form.errors} {actividad_formset.errors}")
            return render(request, 'Gestion_ot/cierre_ot.html', {
                'form': form,
                'actividad_formset': actividad_formset,
                'form_antes': form_antes,
                'form_despues': form_despues,
                'ot': ot,
                'materiales_catalogo': materiales_catalogo,
                'productos_almacen': productos_almacen,
                'bodegas_materiales': bodegas_materiales,
                'stock_productos_por_bodega': stock_productos_por_bodega,
                'compra_rapida_form': compra_rapida_form,
                'material_catalogo_form': material_catalogo_form,
                'operation_id': operation_id
            })

        operation_id = request.POST.get('operation_id', '').strip()
        if not operation_id or not re.match(r'^[0-9a-fA-F\-]{32,64}$', operation_id):
            operation_id = uuid.uuid4().hex
        logger.debug('Operation ID para informe: %s', operation_id)

        # Guardar las firmas desde los textareas ocultos
        firma_tecnico = request.POST.get('firma_digital', '')
        firma_receptor = request.POST.get('firma_receptor', '')

        logger.debug("firma_tecnico recibida length=%s firma_receptor length=%s", len(firma_tecnico), len(firma_receptor))

        cierre_ot.firma_digital = firma_tecnico
        cierre_ot.firma_receptor = firma_receptor

        # Guardar el formulario y las actividades del cierre
        cierre_ot = form.save()
        actividad_formset.instance = cierre_ot
        actividad_formset.save()
        logger.info("Cierre OT guardado con ID: %s", cierre_ot.id)

        existing_active = _get_active_proceso_para_cierre(cierre_ot)
        if existing_active and existing_active.operation_id != operation_id:
            logger.info('[INFORME] Se detecta proceso activo previo para cierre_ot=%s operation=%s existente=%s', cierre_ot.id, operation_id, existing_active.operation_id)
            operation_id = existing_active.operation_id
            proceso = existing_active
        else:
            proceso, _ = _crear_o_actualizar_proceso(cierre_ot, operation_id)

        latest_proceso = _get_latest_proceso_para_cierre(cierre_ot)
        if not existing_active and latest_proceso and latest_proceso.operation_id != operation_id and (latest_proceso.estado == ProcesoInforme.ENVIADO or latest_proceso.email_enviado):
            logger.info('[INFORME] Se reutiliza informe ya enviado para cierre_ot=%s operation=%s', cierre_ot.id, latest_proceso.operation_id)
            operation_id = latest_proceso.operation_id
            proceso = latest_proceso

        # Guardar todas las imágenes antes de permitir que el worker procese el informe.
        try:
            total_images = _guardar_imagenes_del_post(cierre_ot, request, proceso)
        except ValidationError as exc:
            _marcar_proceso_informe_error(
                proceso.operation_id,
                'Fallo al guardar las imágenes del cierre',
                exc,
            )
            messages.error(request, ' '.join(exc.messages))
            return render(request, 'Gestion_ot/cierre_ot.html', {
                'form': form,
                'actividad_formset': actividad_formset,
                'form_antes': form_antes,
                'form_despues': form_despues,
                'ot': ot,
                'materiales_catalogo': materiales_catalogo,
                'productos_almacen': productos_almacen,
                'bodegas_materiales': bodegas_materiales,
                'stock_productos_por_bodega': stock_productos_por_bodega,
                'compra_rapida_form': compra_rapida_form,
                'material_catalogo_form': material_catalogo_form,
                'read_only': read_only,
                'operation_id': operation_id,
            })
        except Exception as exc:
            _marcar_proceso_informe_error(
                proceso.operation_id,
                'Fallo al guardar las imágenes del cierre',
                exc,
            )
            logger.exception(
                '[INFORME] operation=%s fallo durante el cierre de OT',
                proceso.operation_id,
            )
            raise
        logger.info("Imágenes guardadas para operación %s: %s", proceso.operation_id, total_images)

        # Nota: no cambiar el estado de la OT aquí. El proceso de informe se
        # realizará de forma persistente por un worker/management command.
        # Dejar la OT sin marcar como "en revision" hasta que el informe
        # haya finalizado correctamente y la tarea marque el proceso como ENVIADO.

        if proceso.email_enviado or proceso.estado == ProcesoInforme.ENVIADO:
            logger.info('[INFORME] operation=%s ya enviado, no se iniciará un nuevo proceso', proceso.operation_id)
            messages.info(
                request,
                'El informe ya fue enviado. No se generará un segundo correo.',
                extra_tags='cierre_ot_guardado',
            )
            return redirect('listar_ot')

        messages.success(
            request,
            'OT cerrada exitosamente. El informe se ha encolado para procesamiento en background.',
            extra_tags='cierre_ot_guardado',
        )
        return redirect('listar_ot')

    else:
        form = CierreOtForm(instance=cierre_ot)
        form_antes = ImagenAntesForm()
        form_despues = ImagenDespuesForm()
        if not cierre_ot.actividades_cierre.exists():
            plan = PlanMantenimiento.objects.filter(equipo=ot.solicitud.equipo, activo=True).first()
            if plan:
                for actividad in plan.actividades.all():
                    CierreOtActividad.objects.get_or_create(cierre_ot=cierre_ot, actividad=actividad)
        actividad_formset = CierreOtActividadFormSet(instance=cierre_ot)

    if read_only:
        for field in form.fields.values():
            field.disabled = True
        for subform in actividad_formset.forms:
            for field in subform.fields.values():
                field.disabled = True
        form_antes.fields['imagenes_antes'].disabled = True
        form_despues.fields['imagenes_despues'].disabled = True

    return render(request, 'Gestion_ot/cierre_ot.html', {
        'form': form,
        'actividad_formset': actividad_formset,
        'form_antes': form_antes,
        'form_despues': form_despues,
        'ot': ot,
        'materiales_catalogo': materiales_catalogo,
        'productos_almacen': productos_almacen,
        'bodegas_materiales': bodegas_materiales,
        'stock_productos_por_bodega': stock_productos_por_bodega,
        'compra_rapida_form': compra_rapida_form,
        'material_catalogo_form': material_catalogo_form,
        'read_only': read_only,
        'operation_id': operation_id
    })


# Detalles de la solicitud
@login_required
def detalles_solicitud(request, consecutivo):
    solicitud = get_object_or_404(
        _solicitudes_filtradas_por_co(
            request,
            Solicitud.objects.select_related('equipo__ubicacion'),
        ),
        consecutivo=consecutivo,
    )
    orden_trabajo = None
    try:
        orden_trabajo = solicitud.orden_trabajo
    except OrdenTrabajo.DoesNotExist:
        orden_trabajo = None

    logger.info(f"[DETALLES_SOLICITUD] consecutivo={solicitud.consecutivo} equipo_obj={solicitud.equipo} equipo_id={getattr(solicitud.equipo, 'id', None)} display_label={getattr(solicitud.equipo, 'display_label', None)}")
    # Construir label del equipo: intentar display_label, sino construir manualmente
    equipo_label = 'Sin equipo asignado'
    if solicitud.equipo:
        # Intentar usar display_label primero
        try:
            equipo_label = getattr(solicitud.equipo, 'display_label', None)
            if not equipo_label or equipo_label.strip() == '':
                # Fallback: construir manualmente
                parts = []
                if hasattr(solicitud.equipo, 'codigo') and solicitud.equipo.codigo:
                    parts.append(str(solicitud.equipo.codigo).strip())
                if hasattr(solicitud.equipo, 'ubicacion') and solicitud.equipo.ubicacion and hasattr(solicitud.equipo.ubicacion, 'nombre') and solicitud.equipo.ubicacion.nombre:
                    parts.append(str(solicitud.equipo.ubicacion.nombre).strip())
                if hasattr(solicitud.equipo, 'nombre') and solicitud.equipo.nombre:
                    parts.append(str(solicitud.equipo.nombre).strip())
                
                equipo_label = ' / '.join([p for p in parts if p]) if parts else 'Equipo sin nombre'
        except Exception as e:
            logger.error(f"Error al construir equipo_label para solicitud {solicitud.consecutivo}: {e}")
            equipo_label = 'Error al cargar equipo'
    
    data = {
        'consecutivo': solicitud.consecutivo,
        'pdv': solicitud.ubicacion_nombre,
        'descripcion': solicitud.descripcion_problema,
        'fecha_creacion': solicitud.fecha_creacion,
        'estado': solicitud.estado.nombre,
        'equipo': equipo_label,
        'ordenes_trabajo': []
    }
    if orden_trabajo:
        try:
            cierre_ot = CierreOt.objects.get(orden_trabajo=orden_trabajo)
            data['ordenes_trabajo'].append({
                'tecnico_asignado': orden_trabajo.tecnico_asignado,
                'estado__nombre': orden_trabajo.estado.nombre,
                'fecha_actividad': orden_trabajo.fecha_actividad,
                'causa_falla': cierre_ot.causa_falla,
                'correo_tecnico': cierre_ot.correo_tecnico,
                'descripcion_falla': cierre_ot.descripcion_falla,
                'documento_tecnico': cierre_ot.documento_tecnico or None,
                'fecha_inicio_actividad': cierre_ot.fecha_inicio_actividad,
                'hora_fin': cierre_ot.hora_fin,
                'hora_inicio': cierre_ot.hora_inicio,
                'materiales_utilizados': cierre_ot.materiales_utilizados,
                'nombre_tecnico': cierre_ot.nombre_tecnico,
                'observaciones': cierre_ot.observaciones,
                'tipo_intervencion': cierre_ot.tipo_intervencion,
                'tipo_mantenimiento': cierre_ot.tipo_mantenimiento,
            })
        except CierreOt.DoesNotExist:
            data['ordenes_trabajo'].append({
                'tecnico_asignado': orden_trabajo.tecnico_asignado,
                'estado__nombre': orden_trabajo.estado.nombre,
                'fecha_actividad': orden_trabajo.fecha_actividad,
            })
    
    return JsonResponse(data, encoder=CustomDjangoJSONEncoder)


def generar_pdf_informe(cierre_ot, request=None):
    """Genera un PDF desde plantilla DOCX si existe, sino usa ReportLab como fallback"""
    from .plantilla_utils import generar_pdf_desde_plantilla as generar_desde_plantilla
    
    logger.info(f"📝 Generando PDF para OT {cierre_ot.orden_trabajo.solicitud.consecutivo}")
    
    # Intentar con plantilla primero
    try:
        pdf_buffer = generar_desde_plantilla(cierre_ot)
        if pdf_buffer:
            logger.info("✅ PDF generado EXITOSAMENTE desde plantilla DOCX")
            return pdf_buffer
    except Exception as e:
        logger.warning(f"⚠️  Error generando desde plantilla: {e}")
    
    # Fallback a ReportLab
    logger.info("📋 Usando ReportLab como fallback")
    return generar_pdf_reportlab(cierre_ot)


def generar_pdf_reportlab(cierre_ot):
    """Genera un PDF de informe similar al de Google Docs"""
    logger.info("=== GENERANDO PDF CON REPORTLAB (FALLBACK) ===")
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image, Table, TableStyle
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib import colors

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter)
    styles = getSampleStyleSheet()
    story = []
    temp_files = []  # Rastrear archivos para limpiar después
    
    # Título
    title = Paragraph("INFORME DE MANTENIMIENTO", styles['Title'])
    story.append(title)
    story.append(Spacer(1, 12))
    
    # Datos del informe
    ot = cierre_ot.orden_trabajo
    solicitud = ot.solicitud
    
    # Crear estructura de datos más simple sin firmas (las agregaremos después)
    data = {
        'OT': str(solicitud.consecutivo),
        'Equipo': getattr(solicitud.equipo, 'nombre', '') if hasattr(solicitud, 'equipo') else '',
        'Cliente': solicitud.ubicacion_nombre,
        'Fecha': cierre_ot.fecha_inicio_actividad.strftime('%d/%m/%Y') if cierre_ot.fecha_inicio_actividad else '',
        'Tipo de Mantenimiento': cierre_ot.tipo_mantenimiento or '',
        'Tipo de Intervención': cierre_ot.tipo_intervencion or '',
        'Causa de la Falla': cierre_ot.causa_falla or '',
        '¿Se solucionó la falla?': 'Sí' if cierre_ot.se_soluciono else 'No',
        'Descripción': cierre_ot.descripcion_falla or '',
        'Observaciones': cierre_ot.observaciones or '',
    }
    
    # Agregar párrafos con los datos principales
    for key, value in data.items():
        p = Paragraph(f"<b>{key}:</b> {value}", styles['Normal'])
        story.append(p)
        story.append(Spacer(1, 6))

    actividades_info = obtener_actividades_cierre(cierre_ot)
    if actividades_info:
        story.append(Spacer(1, 12))
        story.append(Paragraph("<b>Actividades del Plan:</b>", styles['Heading2']))
        story.append(Spacer(1, 6))
        for texto in actividades_info:
            story.append(Paragraph(f"- {texto}", styles['Normal']))
            story.append(Spacer(1, 4))

    # Sección de receptor con firma debajo
    story.append(Spacer(1, 12))
    story.append(Paragraph("<b>RECEPCIÓN DEL TRABAJO</b>", styles['Heading2']))
    story.append(Spacer(1, 6))
    
    p_recibido = Paragraph(f"<b>Recibido por:</b> {cierre_ot.nombre_tecnico or ''}", styles['Normal'])
    story.append(p_recibido)
    story.append(Spacer(1, 4))
    
    p_doc_receptor = Paragraph(f"<b>Documento de Identidad:</b> {cierre_ot.documento_tecnico or ''}", styles['Normal'])
    story.append(p_doc_receptor)
    story.append(Spacer(1, 6))
    
    # Agregar firma del receptor AQUÍ si existe
    try:
        logger.info(f"Verificando firma receptor - Valor: {repr(cierre_ot.firma_receptor)}, Tipo: {type(cierre_ot.firma_receptor)}")
        if cierre_ot.firma_receptor and str(cierre_ot.firma_receptor).strip():
            logger.info("Procesando firma del receptor en ReportLab")
            story.append(Paragraph("<b>Firma:</b>", styles['Normal']))
            story.append(Spacer(1, 4))
            
            try:
                header, encoded = cierre_ot.firma_receptor.split(",", 1)
                logger.info("Firma receptor decodificada correctamente")
            except ValueError:
                encoded = cierre_ot.firma_receptor
                logger.info("Firma receptor sin header, usando directamente")
            image_data = base64.b64decode(encoded)
            img_buffer = BytesIO(image_data)
            img = PILImage.open(img_buffer)
            logger.info(f"Imagen firma receptor cargada: {img.size}, mode: {img.mode}")
            
            if img.mode != 'RGB':
                img = img.convert('RGB')
                logger.info("Imagen firma receptor convertida a RGB")
            
            temp_img_path = f"/tmp/firma_rec_{cierre_ot.id}.png"
            img.save(temp_img_path)
            temp_files.append(temp_img_path)
            logger.info(f"Imagen firma receptor guardada en: {temp_img_path}")
            
            firma_rec_img = Image(temp_img_path, width=200, height=100)
            story.append(firma_rec_img)
            logger.info("Firma receptor agregada al PDF")
        else:
            logger.warning(f"Firma receptor no disponible o vacía")
    except Exception as e:
        logger.error("Error agregando firma del receptor: %s", e)
        raise RuntimeError(f"Error al procesar firma receptor: {e}") from e

    story.append(Spacer(1, 12))
    story.append(Paragraph("<b>REALIZADO POR</b>", styles['Heading2']))
    story.append(Spacer(1, 6))
    
    p_tecnico = Paragraph(f"<b>Realizado por:</b> {cierre_ot.nombre_tecnico or ''}", styles['Normal'])
    story.append(p_tecnico)
    story.append(Spacer(1, 4))
    
    p_doc_tecnico = Paragraph(f"<b>Documento de Identidad:</b> {cierre_ot.documento_tecnico or ''}", styles['Normal'])
    story.append(p_doc_tecnico)
    story.append(Spacer(1, 6))
    
    # Agregar firma del técnico AQUÍ si existe
    try:
        logger.info(f"Verificando firma técnica - Valor: {repr(cierre_ot.firma_digital)}, Tipo: {type(cierre_ot.firma_digital)}")
        if cierre_ot.firma_digital and str(cierre_ot.firma_digital).strip():
            logger.info("Procesando firma técnica en ReportLab")
            story.append(Paragraph("<b>Firma:</b>", styles['Normal']))
            story.append(Spacer(1, 4))
            
            try:
                header, encoded = cierre_ot.firma_digital.split(",", 1)
                logger.info("Firma técnica decodificada correctamente")
            except ValueError:
                encoded = cierre_ot.firma_digital
                logger.info("Firma técnica sin header, usando directamente")
            image_data = base64.b64decode(encoded)
            img_buffer = BytesIO(image_data)
            img = PILImage.open(img_buffer)
            logger.info(f"Imagen firma técnica cargada: {img.size}, mode: {img.mode}")
            
            if img.mode != 'RGB':
                img = img.convert('RGB')
                logger.info("Imagen convertida a RGB")
            
            temp_img_path = f"/tmp/firma_{cierre_ot.id}.png"
            img.save(temp_img_path)
            temp_files.append(temp_img_path)  # Rastrear para limpiar después
            logger.info(f"Imagen firma técnica guardada en: {temp_img_path}")
            
            # Agregar al PDF
            firma_img = Image(temp_img_path, width=200, height=100)
            story.append(firma_img)
            logger.info("Firma técnica agregada al PDF")
        else:
            logger.warning(f"Firma técnica no disponible o vacía")
    except Exception as e:
        logger.error("Error agregando firma técnica: %s", e)
        raise RuntimeError(f"Error al procesar firma técnica: {e}") from e
    
    # Agregar imágenes antes si existen
    imagenes_antes = cierre_ot.imagenes.filter(tipo='antes')
    if imagenes_antes.exists():
        story.append(Spacer(1, 12))
        antes_title = Paragraph("<b>━━━ EVIDENCIA - ANTES ━━━</b>", styles['Normal'])
        story.append(antes_title)
        story.append(Spacer(1, 6))
        
        # Crear tabla de imágenes (2 por fila)
        data = []
        row = []
        for i, img in enumerate(imagenes_antes):
            img_path, is_temp = obtener_imagen_temporal_para_pdf(img.imagen)
            if not img_path:
                raise RuntimeError(f"No se pudo obtener imagen antes id={img.id} tipo={img.tipo}")
            try:
                if is_temp:
                    temp_files.append(img_path)  # Rastrear para limpiar después
                img_reportlab = Image(img_path, width=150, height=100)
                row.append(img_reportlab)
                if len(row) == 2 or i == len(imagenes_antes) - 1:
                    data.append(row)
                    row = []
            except Exception as e:
                raise RuntimeError(f"Error generando imagen antes id={img.id}: {e}") from e
        
        if data:
            table = Table(data)
            table.setStyle(TableStyle([
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ]))
            story.append(table)
            story.append(Spacer(1, 12))
    
    # Agregar imágenes después si existen
    imagenes_despues = cierre_ot.imagenes.filter(tipo='despues')
    if imagenes_despues.exists():
        story.append(Spacer(1, 12))
        despues_title = Paragraph("<b>━━━ EVIDENCIA - DESPUÉS ━━━</b>", styles['Normal'])
        story.append(despues_title)
        story.append(Spacer(1, 6))
        
        # Crear tabla de imágenes (2 por fila)
        data = []
        row = []
        for i, img in enumerate(imagenes_despues):
            img_path, is_temp = obtener_imagen_temporal_para_pdf(img.imagen)
            if not img_path:
                raise RuntimeError(f"No se pudo obtener imagen despues id={img.id} tipo={img.tipo}")
            try:
                if is_temp:
                    temp_files.append(img_path)  # Rastrear para limpiar después
                img_reportlab = Image(img_path, width=150, height=100)
                row.append(img_reportlab)
                if len(row) == 2 or i == len(imagenes_despues) - 1:
                    data.append(row)
                    row = []
            except Exception as e:
                raise RuntimeError(f"Error generando imagen despues id={img.id}: {e}") from e
        
        if data:
            table = Table(data)
            table.setStyle(TableStyle([
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ]))
            story.append(table)
            story.append(Spacer(1, 12))
    
    try:
        doc.build(story)
    finally:
        # Limpiar archivos temporales DESPUÉS de que se construya el PDF
        for temp_file in temp_files:
            try:
                if os.path.exists(temp_file):
                    os.remove(temp_file)
            except Exception as e:
                pass  # Silently continue cleanup
    
    buffer.seek(0)
    logger.info("=== PDF REPORTLAB COMPLETADO ===")
    return buffer, False, False


def guardar_copia_pdf_envio(pdf_buffer, cierre_ot):
    """Guarda una copia local del PDF enviado para auditoría y revisión."""
    try:
        output_dir = os.path.join(settings.MEDIA_ROOT, 'email_copies', 'informes')
        os.makedirs(output_dir, exist_ok=True)
        timestamp = timezone.now().strftime('%Y%m%d_%H%M%S')
        filename = f"informe_ot_{cierre_ot.orden_trabajo.solicitud.consecutivo}_{timestamp}.pdf"
        path = os.path.join(output_dir, filename)
        with open(path, 'wb') as output_file:
            output_file.write(pdf_buffer.getvalue())
        logger.info("Guardada copia local del PDF enviado: %s", path)
        return path
    except Exception as exc:
        logger.warning("No se pudo guardar la copia local del PDF: %s", exc)
        return None


def _is_local_host(hostname):
    """Devuelve True si el hostname es localhost/127.0.0.1."""
    if not hostname:
        return False
    normalized = hostname.lower().strip()
    return normalized in ('127.0.0.1', 'localhost')


def _build_download_url(filename):
    """Genera una URL pública para descargar un informe guardado localmente."""
    if not filename:
        return None
    safe_filename = quote(filename)
    public_host = os.environ.get('PUBLIC_HOST')
    if public_host:
        host = public_host.strip()
        if host.startswith('http://') or host.startswith('https://'):
            host = urlparse(host).netloc or host
        if _is_local_host(host):
            logger.warning("PUBLIC_HOST configurado como localhost/127.0.0.1; no se generará enlace de descarga público.")
            return None
    else:
        allowed_hosts = [h for h in settings.ALLOWED_HOSTS if not _is_local_host(h)]
        if not allowed_hosts:
            logger.warning("No hay PUBLIC_HOST ni ALLOWED_HOSTS públicos válidos; no se generará enlace de descarga público.")
            return None
        host = allowed_hosts[0].strip()

    scheme = 'https' if not settings.DEBUG else 'http'
    url = f"{scheme}://{host.rstrip('/')}{reverse('descargar_informe_pdf', args=[safe_filename])}"
    logger.info("URL de descarga generada: %s (host=%s scheme=%s)", url, host, scheme)
    return url


def _build_media_url(relative_url):
    """Devuelve una URL absoluta válida para un recurso dentro de MEDIA_URL."""
    if not relative_url:
        return None

    relative_url = relative_url.replace('\\', '/')
    if relative_url.startswith('http://') or relative_url.startswith('https://'):
        return relative_url

    media_url = settings.MEDIA_URL or '/media/'
    if media_url.startswith('http://') or media_url.startswith('https://'):
        return urljoin(media_url, relative_url.lstrip('/'))

    host = os.environ.get('PUBLIC_HOST') or (settings.ALLOWED_HOSTS[0] if settings.ALLOWED_HOSTS else 'localhost:8000')
    scheme = 'https' if not settings.DEBUG else 'http'
    if media_url.startswith('/'):
        return f"{scheme}://{host.rstrip('/')}{media_url.rstrip('/')}/{relative_url.lstrip('/')}"
    return f"{scheme}://{host.rstrip('/')}/{media_url.rstrip('/')}/{relative_url.lstrip('/')}"


def _build_private_download_url(token):
    """Construye la URL interna de Django para un PDF privado asociado a un token."""
    if not token:
        return None
    public_host = os.environ.get('PUBLIC_HOST')
    if public_host:
        host = public_host.strip()
        if host.startswith('http://') or host.startswith('https://'):
            host = urlparse(host).netloc or host
        if _is_local_host(host):
            logger.warning('PUBLIC_HOST configurado como localhost/127.0.0.1; no se generará enlace privado de descarga.')
            return None
    else:
        allowed_hosts = [h for h in settings.ALLOWED_HOSTS if not _is_local_host(h)]
        if not allowed_hosts:
            logger.warning('No hay PUBLIC_HOST ni ALLOWED_HOSTS públicos válidos; no se generará enlace privado de descarga.')
            return None
        host = allowed_hosts[0].strip()

    scheme = 'https' if not settings.DEBUG else 'http'
    return f"{scheme}://{host.rstrip('/')}{reverse('descargar_informe_token', args=[token])}"


def _crear_o_actualizar_informe_drive_archivo(cierre_ot, pdf_bytes, filename, pdf_mime_type='application/pdf'):
    """Crea o actualiza el registro privado de un PDF en Drive asociado al cierre de OT."""
    drive_folder_id = os.environ.get('GOOGLE_DRIVE_FOLDER_ID', '').strip()
    if not drive_folder_id:
        raise RuntimeError('GOOGLE_DRIVE_FOLDER_ID no está configurado.')

    metadata = subir_pdf_privado_a_drive(pdf_bytes, filename, folder_id=drive_folder_id)
    record, created = InformeDriveArchivo.objects.update_or_create(
        cierre_ot=cierre_ot,
        defaults={
            'drive_file_id': metadata['drive_file_id'],
            'nombre_archivo': metadata['nombre_archivo'],
            'mime_type': metadata.get('mime_type') or pdf_mime_type,
            'file_size_bytes': metadata.get('file_size_bytes') or len(pdf_bytes),
            'download_enabled': True,
        },
    )
    if created or not record.download_token:
        record.download_token = uuid.uuid4().hex
        record.save(update_fields=['download_token'])
    return record


def guardar_pdf_en_media(pdf_buffer, cierre_ot):
    """Guarda el PDF en Drive cuando esté configurado y usa fallback local si falla.

    La intención es que el flujo no dependa del tamaño del archivo ni de una
    rama condicional especial; siempre se intenta subir a Drive y, si falla,
    se conserva una copia local para poder continuar con el envío.
    """
    timestamp = timezone.now().strftime('%Y%m%d_%H%M%S')
    filename = f"informe_ot_{cierre_ot.orden_trabajo.solicitud.consecutivo}_{timestamp}.pdf"
    relative_path = os.path.join('email_copies', 'informes', filename)

    pdf_bytes = pdf_buffer.getvalue() if hasattr(pdf_buffer, 'getvalue') else bytes(pdf_buffer)

    drive_folder_id = os.environ.get('GOOGLE_DRIVE_FOLDER_ID', '').strip()
    drive_credentials = os.environ.get('GOOGLE_SERVICE_ACCOUNT_JSON') or os.environ.get('GOOGLE_SERVICE_ACCOUNT_JSON_PATH') or os.environ.get('GOOGLE_APPLICATION_CREDENTIALS')

    if drive_folder_id and drive_credentials:
        try:
            public_url = subir_pdf_a_drive(pdf_bytes, filename, folder_id=drive_folder_id)
            logger.info("PDF guardado en Google Drive: %s", public_url)
            return public_url, public_url
        except Exception as drive_exc:
            logger.warning("No se pudo guardar el PDF en Google Drive: %s", drive_exc)
    else:
        logger.warning(
            "No hay GOOGLE_DRIVE_FOLDER_ID/credenciales configuradas para Drive; se usará fallback local."
        )

    try:
        content = ContentFile(pdf_bytes)
        saved_name = default_storage.save(relative_path, content)
        url = default_storage.url(saved_name)
        public_url = _build_media_url(url)
        logger.info("PDF guardado en storage: %s -> URL: %s", saved_name, public_url)
        return public_url, saved_name
    except Exception as exc:
        logger.warning("No se pudo guardar el PDF en storage: %s", exc)

    try:
        local_dir = os.path.join(settings.MEDIA_ROOT, 'email_copies', 'informes')
        os.makedirs(local_dir, exist_ok=True)
        local_path = os.path.join(local_dir, filename)
        with open(local_path, 'wb') as local_file:
            local_file.write(pdf_bytes)

        public_url = _build_download_url(filename)
        logger.info("PDF guardado localmente en MEDIA_ROOT: %s -> URL de descarga: %s", local_path, public_url)
        return public_url, local_path
    except Exception as exc2:
        logger.warning("No se pudo guardar el PDF localmente en MEDIA_ROOT: %s", exc2)

    logger.error("No fue posible generar una URL pública para el PDF.")
    return None, None


def descargar_informe_token(request, token):
    """Descarga el PDF privado asociado a un token de Django sin exponer Google Drive al cliente."""
    record = get_object_or_404(InformeDriveArchivo, download_token=token)
    if not record.download_enabled:
        raise Http404('Este enlace de descarga no está habilitado.')
    if not _solicitud_permitida_en_sesion(
        request,
        record.cierre_ot.orden_trabajo.solicitud,
    ):
        raise Http404('Informe no encontrado.')

    try:
        response = StreamingHttpResponse(
            iterar_archivo_privado_drive(record.drive_file_id),
            content_type=record.mime_type or 'application/pdf',
        )
        response['Content-Type'] = record.mime_type or 'application/pdf'
        response['Content-Disposition'] = f'attachment; filename="{record.nombre_archivo}"'
        response['X-Accel-Buffering'] = 'no'
        if record.file_size_bytes:
            response['Content-Length'] = str(record.file_size_bytes)
        return response
    except Exception as exc:
        logger.error('Error devolviendo PDF privado desde Drive por streaming: %s', exc)
        raise Http404('No se pudo descargar el informe solicitado.')


def descargar_informe_pdf(request, filename):
    """Sirve un informe PDF guardado localmente en MEDIA_ROOT/email_copies/informes."""
    if not request.user.is_authenticated:
        raise Http404('Informe no encontrado.')
    if not filename or '..' in filename or filename.startswith('/'):
        raise Http404("Nombre de archivo inválido")

    filename_match = re.match(r'^informe_ot_(\d+)_', filename)
    if not filename_match:
        raise Http404('Informe no encontrado.')
    solicitud = _solicitudes_filtradas_por_co(request).filter(
        consecutivo=filename_match.group(1),
    ).first()
    if not solicitud:
        raise Http404('Informe no encontrado.')

    allowed_dir = os.path.normpath(os.path.join(settings.MEDIA_ROOT, 'email_copies', 'informes'))
    file_path = os.path.normpath(os.path.join(allowed_dir, filename))
    if not file_path.startswith(allowed_dir):
        raise Http404("Ruta de archivo inválida")
    if not os.path.exists(file_path):
        raise Http404("Archivo no encontrado")
    try:
        return FileResponse(open(file_path, 'rb'), content_type='application/pdf', filename=filename)
    except Exception as exc:
        logger.error("Error abriendo el archivo PDF para descarga: %s", exc)
        raise Http404("No se pudo abrir el archivo")


def enviar_pdf_por_email(pdf_buffer, cierre_ot, drive_link):
    """Envía el enlace al informe manteniendo el asunto común de la solicitud."""
    solicitud = cierre_ot.orden_trabajo.solicitud
    consecutivo = solicitud.consecutivo
    equipo_nombre = solicitud.equipo.nombre if solicitud.equipo else "N/A"
    cliente_nombre = solicitud.ubicacion_nombre or "N/A"
    fecha_str = cierre_ot.fecha_inicio_actividad.strftime('%d/%m/%Y') if cierre_ot.fecha_inicio_actividad else datetime.datetime.now().strftime('%d/%m/%Y')

    recipient_list = []
    if cierre_ot.correo_tecnico:
        recipient_list.append(cierre_ot.correo_tecnico)

    pdv_name = None
    try:
        pdv_name = solicitud.ubicacion_nombre or (solicitud.equipo.ubicacion.nombre if solicitud.equipo and solicitud.equipo.ubicacion else None)
    except Exception:
        pdv_name = None

    client_emails = []
    client_map = getattr(settings, 'CLIENT_EMAIL_MAP', {})
    if isinstance(client_map, str):
        try:
            client_map = json.loads(client_map)
        except Exception:
            client_map = {}

    if pdv_name and client_map:
        key = pdv_name.strip().lower()
        email_val = client_map.get(key)
        if email_val:
            if isinstance(email_val, str):
                client_emails = [e.strip() for e in email_val.split(',') if e.strip()]
            else:
                client_emails = list(email_val)
        else:
            for k, v in client_map.items():
                try:
                    if k and k.lower() in key:
                        if isinstance(v, str):
                            client_emails = [e.strip() for e in v.split(',') if e.strip()]
                        else:
                            client_emails = list(v)
                        break
                except Exception:
                    continue

    for e in client_emails:
        if e and e not in recipient_list:
            recipient_list.append(e)

    if solicitud.email_solicitante and solicitud.email_solicitante not in recipient_list:
        recipient_list.append(solicitud.email_solicitante)
    
    if not recipient_list:
        logger.warning("No hay destinatarios principales para enviar el email")
        return False

    guardar_copia_pdf_envio(pdf_buffer, cierre_ot)

    try:
        estado_en_revision, _ = Estado.objects.get_or_create(nombre='en revision')
        if not solicitud.estado or solicitud.estado.nombre != 'en revision':
            solicitud.estado = estado_en_revision
            solicitud.save(update_fields=['estado'])

        if drive_link:
            mensaje_informe = 'El informe de la OT está disponible.'
        else:
            mensaje_informe = 'El informe no está disponible por el momento. Por favor contacte al administrador.'

        enviado = enviar_correo_solicitud(
            solicitud,
            'informe',
            cuerpo_extra=(
                f'{mensaje_informe}\n'
                f'OT-{consecutivo} | Equipo: {equipo_nombre} | '
                f'Cliente: {cliente_nombre} | Fecha: {fecha_str}'
            ),
            destinatarios=recipient_list,
            enlace_descarga=drive_link,
        )
        if enviado:
            logger.info('Informe de solicitud %s enviado a %s', consecutivo, recipient_list)
        else:
            logger.warning('No se envió el informe de solicitud %s: sin destinatarios', consecutivo)
        return enviado

    except Exception as e:
        logger.error("❌ Error enviando email: %s", str(e))
        logger.error("   - Tipo: %s", type(e).__name__)
        return False
