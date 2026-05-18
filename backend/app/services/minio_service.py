import json
from datetime import timedelta
from pathlib import Path
from io import BytesIO

from minio import Minio
from app.config import get_config

_client = None


def get_minio_client() -> Minio:
    global _client
    if _client is None:
        cfg = get_config()["minio"]
        _client = Minio(
            cfg["endpoint"],
            access_key=cfg["access_key"],
            secret_key=cfg["secret_key"],
            secure=cfg.get("secure", False),
        )
    return _client


def upload_file(bucket: str, object_name: str, file_path: Path) -> str:
    client = get_minio_client()
    client.fput_object(bucket, object_name, str(file_path))
    return object_name


def upload_bytes(bucket: str, object_name: str, data: bytes, content_type: str = "application/octet-stream") -> str:
    client = get_minio_client()
    client.put_object(bucket, object_name, BytesIO(data), len(data), content_type=content_type)
    return object_name


def upload_text(bucket: str, object_name: str, text: str, content_type: str = "text/plain; charset=utf-8") -> str:
    data = text.encode("utf-8")
    return upload_bytes(bucket, object_name, data, content_type)


def get_signed_url(bucket: str, object_name: str) -> str:
    cfg = get_config()["minio"]
    client = get_minio_client()
    expiry = timedelta(days=cfg.get("sign_expiry_days", 7))
    return client.presigned_get_object(bucket, object_name, expires=expiry)


def get_public_url(object_name: str) -> str:
    cfg = get_config()["minio"]
    return f"http://{cfg['endpoint']}/{cfg['images_bucket']}/{object_name}"


def upload_file_to_public(object_name: str, file_path: Path) -> str:
    cfg = get_config()["minio"]
    return upload_file(cfg["images_bucket"], object_name, file_path)


def delete_object(bucket: str, object_name: str):
    client = get_minio_client()
    client.remove_object(bucket, object_name)


def delete_objects(bucket: str, object_names: list[str]):
    from minio.deleteobjects import DeleteObject
    client = get_minio_client()
    errors = client.remove_objects(bucket, [DeleteObject(name) for name in object_names])
    for err in errors:
        raise Exception(f"Failed to delete {err.name}: {err.message}")


def test_connection() -> tuple[bool, str]:
    try:
        client = get_minio_client()
        client.list_buckets()
        return True, "Connected"
    except Exception as e:
        return False, str(e)
