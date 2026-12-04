"""
Extension download route.

GET /extension/download
  → streams the pre-built extension zip for the user to install in Chrome.

The zip is built from extension/dist/ and mounted into the container at
/app/static/extension.zip via docker-compose. To update it:
  cd extension && npm run build && zip -r job-applier-extension.zip dist/ -x "*.map"
"""
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse

router = APIRouter()

_ZIP_PATH = Path("/app/static/extension.zip")


@router.get("/download")
def download_extension():
    if not _ZIP_PATH.exists():
        return JSONResponse(
            status_code=503,
            content={"detail": "Extension not built yet. Run: cd extension && npm run build && zip -r job-applier-extension.zip dist/ -x '*.map'"},
        )
    return FileResponse(
        path=str(_ZIP_PATH),
        media_type="application/zip",
        filename="job-applier-extension.zip",
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/info")
def extension_info():
    """Returns metadata about the available extension build."""
    if not _ZIP_PATH.exists():
        return {"available": False}
    stat = _ZIP_PATH.stat()
    return {
        "available": True,
        "size_bytes": stat.st_size,
        "built_at": stat.st_mtime,
    }
