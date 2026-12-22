import os
import json
import tempfile
import requests
import threading
import time
from io import BytesIO
from typing import Optional, Iterator

try:
    import httplib2
    from google.auth.exceptions import TransportError
    from google.auth.transport.requests import Request as GoogleRequest
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaIoBaseUpload, MediaIoBaseDownload
    from googleapiclient.errors import HttpError
except ImportError:  # pragma: no cover - fallback seguro para entorno sin librerías de Drive
    GoogleRequest = None
    service_account = None
    build = None
    MediaIoBaseUpload = None
    MediaIoBaseDownload = None
    HttpError = None
    httplib2 = None
    TransportError = None


_drive_service_local = threading.local()
_DRIVE_UPLOAD_CHUNK_SIZE = 5 * 1024 * 1024
_DRIVE_MAX_RETRIES = 2


def _es_error_transitorio_drive(exc):
    if HttpError is not None and isinstance(exc, HttpError):
        return getattr(exc.resp, 'status', 0) in (429, 500, 502, 503, 504)

    transient_errors = (
        requests.exceptions.ConnectionError,
        requests.exceptions.Timeout,
        TimeoutError,
        OSError,
    )
    if TransportError is not None:
        transient_errors += (TransportError,)
    if httplib2 is not None:
        transient_errors += (httplib2.HttpLib2Error,)
    return isinstance(exc, transient_errors)


def _get_drive_credentials_info():
    service_account_json = os.environ.get('GOOGLE_SERVICE_ACCOUNT_JSON')
    service_account_json_path = os.environ.get('GOOGLE_SERVICE_ACCOUNT_JSON_PATH') or os.environ.get('GOOGLE_APPLICATION_CREDENTIALS')

    if service_account_json:
        try:
            return json.loads(service_account_json)
        except json.JSONDecodeError as exc:
            raise RuntimeError('GOOGLE_SERVICE_ACCOUNT_JSON no contiene JSON válido.') from exc

    if service_account_json_path:
        if not os.path.exists(service_account_json_path):
            raise RuntimeError(f'El archivo de credenciales de Drive no existe: {service_account_json_path}')
        try:
            with open(service_account_json_path, 'r', encoding='utf-8') as credentials_file:
                return json.load(credentials_file)
        except Exception as exc:
            raise RuntimeError('No se pudo leer el archivo de credenciales de Drive.') from exc

    raise RuntimeError('La variable de entorno GOOGLE_SERVICE_ACCOUNT_JSON o GOOGLE_SERVICE_ACCOUNT_JSON_PATH no está configurada.')


def _crear_drive_credentials():
    if service_account is None or build is None:
        raise RuntimeError('La librería de Google Drive no está instalada en este entorno. Instala google-api-python-client y google-auth para activar el flujo privado.')

    credentials_info = _get_drive_credentials_info()
    credentials = service_account.Credentials.from_service_account_info(
        credentials_info,
        scopes=['https://www.googleapis.com/auth/drive']
    )
    if GoogleRequest is not None and not credentials.token:
        credentials.refresh(GoogleRequest())
    return credentials


def crear_drive_service():
    service = getattr(_drive_service_local, 'service', None)
    if service is None:
        credentials = _crear_drive_credentials()
        service = build('drive', 'v3', credentials=credentials)
        _drive_service_local.service = service
    return service


def iterar_archivo_privado_drive(file_id: str, chunk_size: int = 1024 * 1024) -> Iterator[bytes]:
    """Genera una descarga por chunks desde Google Drive sin materializar el PDF completo en memoria."""
    credentials = _crear_drive_credentials()
    drive_service = build('drive', 'v3', credentials=credentials)
    drive_service.files().get(
        fileId=file_id,
        fields='id,name,mimeType,size',
        supportsAllDrives=True,
        supportsTeamDrives=True,
    ).execute()

    session = requests.Session()
    session.headers.update({
        'Authorization': f'Bearer {credentials.token}',
    })
    response = session.get(
        f'https://www.googleapis.com/drive/v3/files/{file_id}?alt=media',
        stream=True,
        timeout=(5, 120),
    )
    response.raise_for_status()

    for chunk in response.iter_content(chunk_size=chunk_size):
        if chunk:
            yield chunk


def subir_pdf_privado_a_drive(pdf_bytes: bytes, filename: str, folder_id: Optional[str] = None) -> dict:
    """Sube un PDF a Google Drive manteniendo el archivo privado y devuelve metadatos de almacenamiento."""
    if MediaIoBaseUpload is None or MediaIoBaseDownload is None:
        raise RuntimeError('La librería de Google Drive no está instalada en este entorno para subir o descargar archivos privados.')

    drive_service = crear_drive_service()
    folder_id = folder_id.strip() if folder_id else ''
    if not folder_id:
        raise RuntimeError('Para subir con cuenta de servicio se requiere GOOGLE_DRIVE_FOLDER_ID apuntando a una carpeta de Drive compartido (shared drive).')

    file_metadata = {'name': filename, 'parents': [folder_id]}
    file_stream = BytesIO(pdf_bytes)
    media = MediaIoBaseUpload(file_stream, mimetype='application/pdf', resumable=True)

    created_file = drive_service.files().create(
        body=file_metadata,
        media_body=media,
        fields='id,name,mimeType,size',
        supportsAllDrives=True,
        supportsTeamDrives=True,
    ).execute()

    file_id = created_file.get('id')
    if not file_id:
        raise RuntimeError('No se pudo obtener el ID del archivo subido a Drive.')

    return {
        'drive_file_id': file_id,
        'nombre_archivo': created_file.get('name') or filename,
        'mime_type': created_file.get('mimeType') or 'application/pdf',
        'file_size_bytes': int(created_file.get('size') or len(pdf_bytes)),
    }


def subir_archivo_privado_a_drive(file_obj, filename: str, mime_type: str, folder_id: Optional[str] = None) -> dict:
    """Sube un archivo a Drive sin hacerlo público y devuelve sus metadatos."""
    if MediaIoBaseUpload is None:
        raise RuntimeError('La librería de Google Drive no está instalada en este entorno para subir archivos.')

    folder_id = folder_id.strip() if folder_id else ''
    if not folder_id:
        raise RuntimeError('Para subir medios a Drive se requiere GOOGLE_DRIVE_MEDIA_FOLDER_ID o GOOGLE_DRIVE_FOLDER_ID.')

    drive_service = crear_drive_service()
    with tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024) as file_stream:
        for chunk in file_obj.chunks():
            file_stream.write(chunk)
        file_size = file_stream.tell()
        file_stream.seek(0)
        resumable = file_size > _DRIVE_UPLOAD_CHUNK_SIZE
        media = MediaIoBaseUpload(file_stream, mimetype=mime_type, resumable=resumable)
        upload_request = drive_service.files().create(
            body={'name': filename, 'parents': [folder_id]},
            media_body=media,
            fields='id,name,mimeType,size',
            supportsAllDrives=True,
        )
        if resumable:
            created_file = None
            while created_file is None:
                _, created_file = upload_request.next_chunk(num_retries=_DRIVE_MAX_RETRIES)
        else:
            created_file = upload_request.execute(num_retries=_DRIVE_MAX_RETRIES)

    file_id = created_file.get('id')
    if not file_id:
        raise RuntimeError('No se pudo obtener el ID del archivo subido a Drive.')

    return {
        'drive_file_id': file_id,
        'nombre_archivo': created_file.get('name') or filename,
        'mime_type': created_file.get('mimeType') or mime_type,
        'file_size_bytes': int(created_file.get('size') or 0),
    }


def descargar_archivo_privado_drive(file_id: str):
    """Descarga un archivo de Drive en streaming seguro hacia un archivo temporal local."""
    if MediaIoBaseUpload is None or MediaIoBaseDownload is None:
        raise RuntimeError('La librería de Google Drive no está instalada en este entorno para descargar archivos privados.')

    drive_service = crear_drive_service()
    for attempt in range(_DRIVE_MAX_RETRIES + 1):
        temp_file = tempfile.TemporaryFile()
        try:
            request = drive_service.files().get_media(fileId=file_id, supportsAllDrives=True)
            downloader = MediaIoBaseDownload(temp_file, request, chunksize=1024 * 1024)
            done = False
            while not done:
                _, done = downloader.next_chunk()
            temp_file.seek(0)
            return temp_file
        except Exception as exc:
            temp_file.close()
            if not _es_error_transitorio_drive(exc) or attempt >= _DRIVE_MAX_RETRIES:
                raise
            time.sleep(0.25 * (attempt + 1))


def subir_pdf_a_drive(pdf_bytes: bytes, filename: str, folder_id: Optional[str] = None) -> str:
    """Sube un PDF a Google Drive como público y devuelve un enlace de descarga directa."""
    if MediaIoBaseUpload is None or MediaIoBaseDownload is None:
        raise RuntimeError('La librería de Google Drive no está instalada en este entorno para subir el archivo.')

    drive_service = crear_drive_service()
    folder_id = folder_id.strip() if folder_id else ''
    file_metadata = {'name': filename}
    if folder_id:
        file_metadata['parents'] = [folder_id]

    file_stream = BytesIO(pdf_bytes)
    media = MediaIoBaseUpload(file_stream, mimetype='application/pdf', resumable=True)

    if not folder_id:
        raise RuntimeError('Para subir con cuenta de servicio se requiere GOOGLE_DRIVE_FOLDER_ID apuntando a una carpeta de Drive compartido (shared drive).')

    created_file = drive_service.files().create(
        body=file_metadata,
        media_body=media,
        fields='id,webViewLink,webContentLink',
        supportsAllDrives=True,
        supportsTeamDrives=True,
    ).execute()

    file_id = created_file.get('id')
    if not file_id:
        raise RuntimeError('No se pudo obtener el ID del archivo subido a Drive.')

    try:
        drive_service.permissions().create(
            fileId=file_id,
            body={
                'type': 'anyone',
                'role': 'reader',
                'allowFileDiscovery': False,
            },
            fields='id',
            supportsAllDrives=True,
            supportsTeamDrives=True,
        ).execute()
        logger = __import__('logging').getLogger(__name__)
        logger.info("Permiso 'anyone with link' aplicado a archivo Drive %s", file_id)
    except Exception as exc:
        logger = __import__('logging').getLogger(__name__)
        logger.warning("No se pudo hacer público el archivo de Drive %s: %s", file_id, exc)

    info = drive_service.files().get(
        fileId=file_id,
        fields='webViewLink,webContentLink',
        supportsAllDrives=True,
        supportsTeamDrives=True,
    ).execute()

    direct_download_url = info.get('webContentLink')
    if direct_download_url:
        return f"{direct_download_url}&confirm=t"

    view_url = info.get('webViewLink')
    if view_url:
        return f"{view_url}&confirm=t"

    return f'https://drive.google.com/uc?export=download&id={file_id}&confirm=t'
