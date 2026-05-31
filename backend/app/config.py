import os
from pathlib import Path
from string import Template

import yaml
from dotenv import load_dotenv

_env_path = Path(__file__).parent.parent / ".env"
load_dotenv(_env_path)

CONFIG_PATH = Path(__file__).parent.parent / "config.yaml"


def _resolve_env_vars(value):
    if isinstance(value, str) and "${" in value:
        return Template(value).safe_substitute(os.environ)
    return value


def _resolve_dict(d: dict) -> dict:
    result = {}
    for k, v in d.items():
        if isinstance(v, dict):
            result[k] = _resolve_dict(v)
        elif isinstance(v, list):
            result[k] = [_resolve_env_vars(item) if isinstance(item, str) else item for item in v]
        else:
            result[k] = _resolve_env_vars(v)
    return result


def load_config() -> dict:
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    config = _resolve_dict(config)

    if os.getenv("POSTGRESQL_URL"):
        config.setdefault("postgresql", {})["url"] = os.getenv("POSTGRESQL_URL")
    if os.getenv("RABBITMQ_URL"):
        config.setdefault("rabbitmq", {})["url"] = os.getenv("RABBITMQ_URL")
    if os.getenv("MINIO_ENDPOINT"):
        config.setdefault("minio", {})["endpoint"] = os.getenv("MINIO_ENDPOINT")
    if os.getenv("MINIO_ACCESS_KEY"):
        config.setdefault("minio", {})["access_key"] = os.getenv("MINIO_ACCESS_KEY")
    if os.getenv("MINIO_SECRET_KEY"):
        config.setdefault("minio", {})["secret_key"] = os.getenv("MINIO_SECRET_KEY")

    _validate_config(config)
    return config


def _validate_config(config: dict):
    required = {
        "postgresql.url": config.get("postgresql", {}).get("url"),
        "minio.endpoint": config.get("minio", {}).get("endpoint"),
        "minio.access_key": config.get("minio", {}).get("access_key"),
        "minio.secret_key": config.get("minio", {}).get("secret_key"),
        "rabbitmq.url": config.get("rabbitmq", {}).get("url"),
    }
    missing = [k for k, v in required.items() if not v or "${" in str(v)]
    if missing:
        raise RuntimeError(
            f"Missing required config (check .env): {', '.join(missing)}"
        )


_config = load_config()


def get_config() -> dict:
    return _config


def reload_config():
    global _config
    _config = load_config()
