"""
Generador de PDFs CON REPORTLAB DIRECTO - Control 100% del layout
- Genera PDF completamente con ReportLab (sin DOCX)
- Logo, tablas, firmas, imágenes en el orden CORRECTO
- Funciona en Windows y Linux/Railway
"""

import os
import io
import logging
import requests
import tempfile
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from PIL import Image as PILImage, ImageOps
from pillow_heif import register_heif_opener

from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib import colors
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, 
    PageBreak, Image as PlatypusImage, KeepTogether
)

logger = logging.getLogger(__name__)
register_heif_opener()


def _limpiar_texto(texto):
    """
    Limpia caracteres especiales no deseados del texto
    - Elimina caracteres como ■ (cuadrados negros)
    - Preserva saltos de línea naturales
    """
    if not texto:
        return texto
    
    # Caracteres especiales a eliminar
    caracteres_especiales = ['■', '●', '◆', '▪', '✓', '✗']
    
    for char in caracteres_especiales:
        texto = texto.replace(char, '').replace(char.encode('utf-8').decode('utf-8'), '')
    
    # Limpiar espacios múltiples manteniendo saltos de línea
    lineas = texto.split('\n')
    lineas_limpias = [linea.strip() for linea in lineas if linea.strip()]
    
    return '\n'.join(lineas_limpias)


def _obtener_imagen_temporal(file_field_o_url):
    """
    Obtiene una copia JPEG normalizada en un archivo temporal desde FileField o URL.
    """
    if not file_field_o_url:
        return None, False

    image_data = None
    temporary_path = None
    try:
        if isinstance(file_field_o_url, str) and file_field_o_url.startswith('data:image'):
            encoded = file_field_o_url.split(',', 1)[1] if ',' in file_field_o_url else file_field_o_url
            image_data = base64.b64decode(encoded, validate=True)
        elif isinstance(file_field_o_url, str) and file_field_o_url.startswith(('http://', 'https://')):
            response = requests.get(file_field_o_url, timeout=15)
            response.raise_for_status()
            image_data = response.content
        elif isinstance(file_field_o_url, str):
            with open(file_field_o_url, 'rb') as image_file:
                image_data = image_file.read()
        elif hasattr(file_field_o_url, 'open'):
            with file_field_o_url.open('rb') as image_file:
                image_data = image_file.read()
        elif hasattr(file_field_o_url, 'read'):
            image_data = file_field_o_url.read()
        else:
            raise TypeError('Formato de imagen no compatible.')

        with PILImage.open(io.BytesIO(image_data)) as source_image:
            source_image.load()
            image = ImageOps.exif_transpose(source_image)
            has_alpha = 'A' in image.getbands() or 'transparency' in image.info
            if has_alpha:
                rgba_image = image.convert('RGBA')
                normalized_image = PILImage.new('RGB', rgba_image.size, 'white')
                normalized_image.paste(rgba_image, mask=rgba_image.getchannel('A'))
            else:
                normalized_image = image.convert('RGB')

            with tempfile.NamedTemporaryFile(delete=False, suffix='.jpg') as temporary_file:
                temporary_path = temporary_file.name
            normalized_image.save(
                temporary_path,
                format='JPEG',
                quality=90,
                optimize=True,
            )
        return temporary_path, True
    except Exception as e:
        if temporary_path and os.path.exists(temporary_path):
            os.remove(temporary_path)
        logger.warning(f"Error obteniendo imagen: {e}")
    return None, False


def _obtener_logo():
    """
    Obtiene la ruta del logo THERMOVOLT
    """
    rutas_posibles = [
        os.path.join(os.path.dirname(__file__), '../../static/images/Logoinforme.jpg'),
        os.path.join(os.path.dirname(__file__), '../static/images/Logoinforme.jpg'),
        os.path.abspath(os.path.join(os.path.dirname(__file__), '../../static/images/Logoinforme.jpg')),
    ]
    
    for ruta in rutas_posibles:
        if os.path.exists(ruta):
            logger.info(f"✅ Logo encontrado: {ruta}")
            return ruta
    
    logger.warning("⚠️ Logo no encontrado")
    return None


def generar_pdf_desde_plantilla(cierre_ot, plantilla_path=None):
    """
    Genera PDF COMPLETAMENTE con ReportLab
    Orden correcto: Logo, Servicio N°, Tablas, Descripción, Firmas, Imágenes
    """
    temp_files = []
    try:
        # Preparar datos
        try:
            solicitud = cierre_ot.orden_trabajo.solicitud
            numero_ot = str(solicitud.consecutivo) if solicitud else 'N/A'
            equipo_nombre = solicitud.equipo.nombre if solicitud.equipo else "N/A"
            cliente_nombre = solicitud.ubicacion_nombre or (solicitud.ubicacion.nombre if solicitud.ubicacion else "N/A")
            fecha_formato = cierre_ot.fecha_inicio_actividad.strftime('%d/%m/%Y') if cierre_ot.fecha_inicio_actividad else datetime.now().strftime('%d/%m/%Y')
        except Exception as e:
            logger.error(f"Error extrayendo datos: {e}")
            numero_ot = 'N/A'
            equipo_nombre = "N/A"
            cliente_nombre = "N/A"
            fecha_formato = datetime.now().strftime('%d/%m/%Y')
        
        # Crear PDF
        logger.info("📋 Generando PDF con ReportLab")
        pdf_buffer = io.BytesIO()
        pdf_doc = SimpleDocTemplate(
            pdf_buffer,
            pagesize=letter,
            rightMargin=0.5*inch,
            leftMargin=0.5*inch,
            topMargin=0.3*inch,
            bottomMargin=0.5*inch
        )
        
        story = []
        styles = getSampleStyleSheet()
        
        # Estilos personalizados
        title_style = ParagraphStyle(
            name='CustomTitle',
            parent=styles['Heading1'],
            fontSize=14,
            textColor=colors.HexColor('#1F2937'),
            spaceAfter=6,
            alignment=TA_CENTER,
            fontName='Helvetica-Bold'
        )
        
        heading_style = ParagraphStyle(
            name='CustomHeading',
            parent=styles['Heading2'],
            fontSize=10,
            textColor=colors.HexColor('#1F2937'),
            spaceAfter=4,
            spaceBefore=4,
            fontName='Helvetica-Bold'
        )
        
        body_style = ParagraphStyle(
            name='CustomBody',
            parent=styles['BodyText'],
            fontSize=9,
            leading=11,
            alignment=TA_LEFT,
            wordWrap='CJK'
        )
        
        # ==================== ENCABEZADO ====================
        
        # Logo + Servicio Nº en la misma línea (logo izq, servicio der)
        logo_cell = None
        logo_path = _obtener_logo()
        if logo_path:
            try:
                logo_cell = PlatypusImage(logo_path, width=2.2*inch, height=0.8*inch)
                logger.info("✅ Logo agregado al PDF")
            except Exception as e:
                logger.warning(f"Error agregando logo: {e}")
        
        servicio_style = ParagraphStyle(
            name='ServicioStyle',
            parent=styles['Heading1'],
            fontSize=14,
            textColor=colors.HexColor('#1F2937'),
            alignment=TA_RIGHT,
            fontName='Helvetica-Bold'
        )
        p_servicio = Paragraph(f"<b>Servicio Nº {numero_ot}</b>", servicio_style)
        
        encabezado_data = [[logo_cell or Paragraph('', body_style), p_servicio]]
        tabla_encabezado = Table(encabezado_data, colWidths=[3.5*inch, 3.5*inch])
        tabla_encabezado.setStyle(TableStyle([
            ('ALIGN', (0, 0), (0, 0), 'LEFT'),
            ('ALIGN', (1, 0), (1, 0), 'RIGHT'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('BORDERS', (0, 0), (-1, -1), 0, colors.white),
        ]))
        story.append(tabla_encabezado)
        story.append(Spacer(1, 0.2*inch))
        
        # ==================== TABLA 1: EQUIPO, CLIENTE, FECHA ====================
        
        tabla1_data = [
            ['Equipo', 'Cliente', 'FECHA'],
            [equipo_nombre, cliente_nombre, fecha_formato]
        ]
        
        tabla1 = Table(tabla1_data, colWidths=[2.5*inch, 2.5*inch, 2.5*inch])
        tabla1.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1F2937')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 9),
            ('FONTSIZE', (0, 1), (-1, -1), 9),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.black),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ]))
        story.append(tabla1)
        story.append(Spacer(1, 0.15*inch))
        
        # ==================== TABLA 2: TIPO DE MANTENIMIENTO ====================
        
        tabla2_data = [
            ['TIPO DE\nMANTENIMIENTO', 'TIPO DE\nINTERVENCIÓN', 'CAUSA DE\nLA FALLA', 'SE SOLUCIONO\nLA FALLA'],
            [
                cierre_ot.tipo_mantenimiento or 'N/A',
                cierre_ot.tipo_intervencion or 'N/A',
                cierre_ot.causa_falla or 'N/A',
                'Sí' if cierre_ot.se_soluciono else 'No'
            ]
        ]
        
        tabla2 = Table(tabla2_data, colWidths=[1.875*inch]*4)
        tabla2.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1F2937')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 8),
            ('FONTSIZE', (0, 1), (-1, -1), 8),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.black),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ]))
        story.append(tabla2)
        story.append(Spacer(1, 0.15*inch))
        
        # ==================== DESCRIPCIÓN ====================
        
        desc_texto = _limpiar_texto(cierre_ot.descripcion_falla) or 'N/A'
        desc_paragraph = Paragraph(desc_texto.replace('\n', '<br/>'), body_style)
        tabla_desc_data = [
            ['DESCRIPCIÓN DEL TRABAJO REALIZADO'],
            [desc_paragraph]
        ]
        tabla_desc = Table(tabla_desc_data, colWidths=[7.5*inch])
        tabla_desc.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1F2937')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
            ('ALIGN', (0, 1), (-1, -1), 'LEFT'),
            ('VALIGN', (0, 0), (0, 0), 'MIDDLE'),
            ('VALIGN', (0, 1), (-1, -1), 'TOP'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 9),
            ('FONTSIZE', (0, 1), (-1, -1), 9),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.black),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('ROWHEIGHTS', (0, 1), (-1, 1), None),
        ]))
        story.append(tabla_desc)
        story.append(Spacer(1, 0.1*inch))
        
        # ==================== OBSERVACIONES ====================
        
        obs_texto = _limpiar_texto(cierre_ot.observaciones) or 'N/A'
        obs_paragraph = Paragraph(obs_texto.replace('\n', '<br/>'), body_style)
        tabla_obs_data = [
            ['OBSERVACIONES'],
            [obs_paragraph]
        ]
        tabla_obs = Table(tabla_obs_data, colWidths=[7.5*inch])
        tabla_obs.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1F2937')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
            ('ALIGN', (0, 1), (-1, -1), 'LEFT'),
            ('VALIGN', (0, 0), (0, 0), 'MIDDLE'),
            ('VALIGN', (0, 1), (-1, -1), 'TOP'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 9),
            ('FONTSIZE', (0, 1), (-1, -1), 9),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.black),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('ROWHEIGHTS', (0, 1), (-1, 1), None),
        ]))
        story.append(tabla_obs)
        story.append(Spacer(1, 0.15*inch))
        
        # ==================== CONFIRMACIÓN DE TRABAJO ====================
        
        story.append(Paragraph("Confirmación de trabajo recibido:", heading_style))
        story.append(Spacer(1, 0.1*inch))
        
        # Tabla 1: Nombres y documentos
        firma_data = [
            ['Realizador por:', 'Recibido por:'],
            [cierre_ot.nombre_tecnico or 'N/A', cierre_ot.nombre_receptor or 'N/A'],
            [f"CC: {cierre_ot.documento_tecnico or 'N/A'}", f"CC: {cierre_ot.documento_receptor or 'N/A'}"]
        ]
        
        tabla_firmas = Table(firma_data, colWidths=[3.75*inch, 3.75*inch])
        tabla_firmas.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1F2937')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, 0), 'CENTER'),  # Encabezado centrado
            ('ALIGN', (0, 1), (-1, -1), 'LEFT'),   # Nombres y documentos a la izquierda
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 8),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.white),  # Líneas BLANCAS
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ]))
        story.append(tabla_firmas)
        
        # Tabla 2: Imágenes de firmas (separada)
        story.append(Spacer(1, 0.05*inch))
        
        firma_tech_img = None
        firma_recep_img = None
        
        # Obtener imágenes de firmas
        try:
            if cierre_ot.firma_digital:
                firma_tech_path, is_temp = _obtener_imagen_temporal(cierre_ot.firma_digital)
                if is_temp and firma_tech_path:
                    temp_files.append(firma_tech_path)
                if firma_tech_path and os.path.exists(firma_tech_path):
                    try:
                        firma_tech_img = PlatypusImage(firma_tech_path, width=3.2*inch, height=1.4*inch)
                        logger.info("✅ Firma técnico cargada (3.2\" x 1.4\")")
                    except Exception as e:
                        logger.error(f"❌ Error creando imagen firma técnico: {e}")
        except Exception as e:
            logger.error(f"❌ Error procesando firma técnico: {e}")
        
        try:
            if cierre_ot.firma_receptor:
                firma_recep_path, is_temp = _obtener_imagen_temporal(cierre_ot.firma_receptor)
                if is_temp and firma_recep_path:
                    temp_files.append(firma_recep_path)
                if firma_recep_path and os.path.exists(firma_recep_path):
                    try:
                        firma_recep_img = PlatypusImage(firma_recep_path, width=3.2*inch, height=1.4*inch)
                        logger.info("✅ Firma receptor cargada (3.2\" x 1.4\")")
                    except Exception as e:
                        logger.error(f"❌ Error creando imagen firma receptor: {e}")
        except Exception as e:
            logger.error(f"❌ Error procesando firma receptor: {e}")
        
        # Construir tabla de imágenes solo si hay al menos una
        if firma_tech_img or firma_recep_img:
            img_cells = [
                firma_tech_img if firma_tech_img else Paragraph('', body_style),
                firma_recep_img if firma_recep_img else Paragraph('', body_style)
            ]
            tabla_imgs = Table([img_cells], colWidths=[3.75*inch, 3.75*inch])
            tabla_imgs.setStyle(TableStyle([
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),  # Centrado horizontal
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),  # Centrado vertical
                ('GRID', (0, 0), (-1, -1), 0.5, colors.white),  # Líneas BLANCAS para efecto flotante
                ('TOPPADDING', (0, 0), (-1, -1), 3),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
                ('LEFTPADDING', (0, 0), (-1, -1), 0),
                ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                ('ROWHEIGHTS', (0, 0), (-1, 0), 1.5*inch),
            ]))
            story.append(tabla_imgs)
        
        # ==================== IMÁGENES ANTES/DESPUÉS ====================
        
        imagenes_antes = list(cierre_ot.imagenes.filter(tipo='antes').order_by('id'))
        imagenes_despues = list(cierre_ot.imagenes.filter(tipo='despues').order_by('id'))
        imagenes_por_tipo = {'antes': [], 'despues': []}
        imagenes_ordenadas = (
            [('antes', imagen) for imagen in imagenes_antes]
            + [('despues', imagen) for imagen in imagenes_despues]
        )

        def preparar_imagen(imagen_ordenada):
            return _obtener_imagen_temporal(imagen_ordenada[1].imagen)

        if imagenes_ordenadas:
            with ThreadPoolExecutor(max_workers=min(4, len(imagenes_ordenadas))) as executor:
                resultados = list(executor.map(preparar_imagen, imagenes_ordenadas))

            for (tipo, imagen), (img_path, is_temp) in zip(imagenes_ordenadas, resultados):
                if is_temp and img_path:
                    temp_files.append(img_path)
                imagenes_por_tipo[tipo].append((imagen, img_path))

        if imagenes_antes or imagenes_despues:
            story.append(PageBreak())
            
            heading_antes_style = ParagraphStyle(
                name='HeadingAntes',
                parent=styles['Heading2'],
                fontSize=12,
                textColor=colors.HexColor('#1F2937'),
                spaceAfter=6,
                spaceBefore=6,
                alignment=TA_CENTER,
                fontName='Helvetica-Bold'
            )

            max_fotos_por_tipo = None
            max_fotos_configurado = os.environ.get('INFORME_MAX_FOTOS_POR_TIPO', '').strip()
            if max_fotos_configurado:
                try:
                    max_fotos_configurado = int(max_fotos_configurado)
                    if max_fotos_configurado > 0:
                        max_fotos_por_tipo = max_fotos_configurado
                except ValueError:
                    logger.warning(
                        'INFORME_MAX_FOTOS_POR_TIPO inválido (%s); se incluirán todas las fotos.',
                        max_fotos_configurado,
                    )

            def agregar_seccion_fotos(tipo, titulo):
                imagenes = imagenes_por_tipo[tipo]
                if max_fotos_por_tipo is not None:
                    imagenes = imagenes[:max_fotos_por_tipo]
                if not imagenes:
                    return

                filas = []
                for start in range(0, len(imagenes), 2):
                    celdas = []
                    for imagen, img_path in imagenes[start:start + 2]:
                        if img_path and os.path.exists(img_path):
                            try:
                                with PILImage.open(img_path) as image_file:
                                    image_width, image_height = image_file.size
                                scale = min(
                                    (3.4 * inch) / image_width,
                                    (2.35 * inch) / image_height,
                                )
                                img_obj = PlatypusImage(
                                    img_path,
                                    width=image_width * scale,
                                    height=image_height * scale,
                                )
                                celdas.append(img_obj)
                                logger.info(
                                    'Imagen %s agregada id=%s',
                                    tipo.upper(),
                                    imagen.id,
                                )
                            except Exception as exc:
                                logger.warning(
                                    'Error imagen %s id=%s: %s',
                                    tipo.upper(),
                                    imagen.id,
                                    exc,
                                )
                                celdas.append(Paragraph('[Error imagen]', body_style))
                        else:
                            celdas.append(Paragraph('[Imagen no disponible]', body_style))

                    if len(celdas) == 1:
                        celdas.append(Paragraph('', body_style))
                    tabla_fila = Table([celdas], colWidths=[3.75 * inch, 3.75 * inch])
                    tabla_fila.setStyle(TableStyle([
                        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                        ('LEFTPADDING', (0, 0), (-1, -1), 3),
                        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
                        ('TOPPADDING', (0, 0), (-1, -1), 3),
                        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
                    ]))
                    filas.append(tabla_fila)

                encabezado = Paragraph(titulo, heading_antes_style)
                primer_bloque = [
                    encabezado,
                    Spacer(1, 0.15 * inch),
                    filas[0],
                ]
                story.append(KeepTogether(primer_bloque))
                for fila in filas[1:]:
                    story.append(fila)
                    story.append(Spacer(1, 0.12 * inch))

            agregar_seccion_fotos('antes', 'FOTOS ANTES DEL TRABAJO')
            agregar_seccion_fotos('despues', 'FOTOS DESPUÉS DEL TRABAJO')
        
        # Generar PDF
        pdf_doc.build(story)
        pdf_buffer.seek(0)
        
        logger.info("✅ PDF generado completamente con ReportLab")
        return pdf_buffer
    
    except Exception as e:
        logger.error(f"❌ Error generando PDF: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return None
    finally:
        for temp_file in temp_files:
            try:
                if os.path.exists(temp_file):
                    os.remove(temp_file)
            except OSError:
                logger.warning('No se pudo eliminar imagen temporal del PDF: %s', temp_file)


# Funciones legacy (mantenidas por compatibilidad)
def reemplazar_tags_en_docx(doc, reemplazos):
    """Legacy - no se usa"""
    pass


def _insertar_firma_en_docx(doc, cierre_ot):
    """Legacy - no se usa"""
    pass


def _agregar_imagenes_al_final(doc, cierre_ot):
    """Legacy - no se usa"""
    pass


def _insertar_logo_dinamico(doc):
    """Legacy - no se usa"""
    pass


def _convertir_docx_a_pdf(docx_buffer):
    """Legacy - no se usa"""
    pass


def _docx_a_pdf_reportlab(docx_buffer):
    """Legacy - no se usa"""
    pass


def _generar_pdf_simple_minimo():
    """Legacy - no se usa"""
    pass
