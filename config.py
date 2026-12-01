"""Configuration module for the Discord bot and Aria2 integration."""

import os
from dotenv import load_dotenv

load_dotenv()


def _get_path_env(name: str, default: str) -> str:
    """Read a path environment variable and normalize Windows separators on POSIX."""
    value = os.getenv(name) or default
    if os.sep != "\\":
        value = value.replace("\\", "/")
    return value


DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
APP_ID = os.getenv("APP_ID")
ARIA2_RPC_HOST = os.getenv("ARIA2_RPC_HOST", "http://localhost")
ARIA2_RPC_PORT = os.getenv("ARIA2_RPC_PORT", "6800")
ARIA2_RPC_SECRET = os.getenv("ARIA2_RPC_SECRET", "")
TEMP_DIR = _get_path_env("TEMP_DIR", "./data/temp")
DOWNLOAD_DIR = _get_path_env("DOWNLOAD_DIR", "./data/temp/downloads")
EXTRACT_DIR = _get_path_env("EXTRACT_DIR", "./data/temp/extracted")
SCHEMAS_DIR = _get_path_env("SCHEMAS_DIR", "./schemas")
ALLOWED_CHANNELS_FILE = _get_path_env("ALLOWED_CHANNELS_FILE", "./data/allowed_channels.json")
CURRENT_DL_FILE = _get_path_env("CURRENT_DL_FILE", "./data/current_download.json")
QUEUE_FILE = _get_path_env("QUEUE_FILE", "./data/queue.json")
TUNNEL_URL_FILE = _get_path_env(
    "TUNNEL_URL_FILE", "./data/cloudflare_tunnel_url.txt"
)
BUZZHEAVIER_URL = os.getenv("BUZZHEAVIER_URL", "https://w.buzzheavier.com")
GOFILE_URL = os.getenv("GOFILE_URL", "https://upload.gofile.io/uploadfile")
