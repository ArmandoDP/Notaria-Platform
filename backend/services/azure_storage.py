import os
import uuid
from datetime import datetime

async def upload_to_blob(
    contenido:    bytes,
    filename:     str,
    content_type: str,
    ticket_id:    str,
    doc_tipo_id:  str,
) -> str:
    from azure.storage.blob.aio import BlobServiceClient
    from azure.storage.blob import ContentSettings

    connection_string = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
    container_name    = os.getenv("AZURE_STORAGE_CONTAINER", "notaria-docs")

    timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    ext       = filename.rsplit(".", 1)[-1] if "." in filename else "bin"
    blob_name = f"{ticket_id}/{doc_tipo_id}/{timestamp}_{uuid.uuid4().hex[:8]}.{ext}"

    async with BlobServiceClient.from_connection_string(connection_string) as client:
        blob_client = client.get_blob_client(
            container=container_name,
            blob=blob_name
        )
        await blob_client.upload_blob(
            contenido,
            overwrite=True,
            content_settings=ContentSettings(content_type=content_type),
        )
        return blob_client.url

# OJO: Esta función ahora está afuera, al mismo nivel que la anterior
async def download_blob_bytes(blob_url: str) -> bytes:
    from azure.storage.blob.aio import BlobClient
    import os

    conn_str       = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
    container_name = os.getenv("AZURE_STORAGE_CONTAINER", "notaria-docs")

    # Extraer nombre del blob de la URL
    blob_name = blob_url.split(f"/{container_name}/")[-1].split("?")[0]

    async with BlobClient.from_connection_string(
        conn_str=conn_str,
        container_name=container_name,
        blob_name=blob_name,
    ) as client:
        stream = await client.download_blob()
        return await stream.readall()