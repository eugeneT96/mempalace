"""
palace.py — Shared palace operations.

Consolidates ChromaDB access patterns used by both miners and the MCP server.
"""

import base64
import os
from urllib.parse import urlparse

import chromadb

SKIP_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    "dist",
    "build",
    ".next",
    "coverage",
    ".mempalace",
    ".ruff_cache",
    ".mypy_cache",
    ".pytest_cache",
    ".cache",
    ".tox",
    ".nox",
    ".idea",
    ".vscode",
    ".ipynb_checkpoints",
    ".eggs",
    "htmlcov",
    "target",
    ".claude",
    "secrets",
}


def _parse_chroma_url(url: str):
    parsed = urlparse(url)
    ssl = parsed.scheme == "https"
    host = parsed.hostname
    port = parsed.port or (443 if ssl else 8000)
    return host, port, ssl


def get_client(config):
    """Return a ChromaDB client based on config.

    If config.chroma_credentials is set (remote palace), returns an HttpClient
    with auth headers. Otherwise returns a PersistentClient at config.palace_path.
    """
    creds = config.chroma_credentials
    if creds and creds.get("url"):
        host, port, ssl = _parse_chroma_url(creds["url"])
        headers = {}
        if creds.get("auth_type") == "basic":
            user = creds.get("username", "")
            pw = creds.get("password", "")
            token = base64.b64encode(f"{user}:{pw}".encode()).decode()
            headers["Authorization"] = f"Basic {token}"
        return chromadb.HttpClient(host=host, port=port, ssl=ssl, headers=headers)
    palace_path = config.palace_path
    os.makedirs(palace_path, exist_ok=True)
    try:
        os.chmod(palace_path, 0o700)
    except (OSError, NotImplementedError):
        pass
    return chromadb.PersistentClient(path=palace_path)


def get_client_for_path(palace_path: str):
    """Return a ChromaDB client.

    If remote credentials are configured (~/.mempalace/chroma_credentials.json),
    returns HttpClient and palace_path is ignored. Otherwise returns
    PersistentClient at palace_path. Use this from functions that historically
    took palace_path as a parameter — preserves the local-path API while
    transparently switching to remote when configured.
    """
    from .config import MempalaceConfig
    config = MempalaceConfig()
    if config.chroma_credentials:
        return get_client(config)
    os.makedirs(palace_path, exist_ok=True)
    try:
        os.chmod(palace_path, 0o700)
    except (OSError, NotImplementedError):
        pass
    return chromadb.PersistentClient(path=palace_path)


def get_collection(palace_path: str, collection_name: str = "mempalace_drawers"):
    """Get or create the palace ChromaDB collection.

    Uses remote HttpClient if chroma_credentials.json is configured; otherwise
    PersistentClient at palace_path.
    """
    client = get_client_for_path(palace_path)
    try:
        return client.get_collection(collection_name)
    except Exception:
        return client.create_collection(collection_name)


def file_already_mined(collection, source_file: str, check_mtime: bool = False) -> bool:
    """Check if a file has already been filed in the palace.

    When check_mtime=True (used by project miner), returns False if the file
    has been modified since it was last mined, so it gets re-mined.
    When check_mtime=False (used by convo miner), just checks existence.
    """
    try:
        results = collection.get(where={"source_file": source_file}, limit=1)
        if not results.get("ids"):
            return False
        if check_mtime:
            stored_meta = results.get("metadatas", [{}])[0]
            stored_mtime = stored_meta.get("source_mtime")
            if stored_mtime is None:
                return False
            current_mtime = os.path.getmtime(source_file)
            return float(stored_mtime) == current_mtime
        return True
    except Exception:
        return False
