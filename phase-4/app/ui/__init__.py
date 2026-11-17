from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, RedirectResponse

router = APIRouter(include_in_schema=False)
_PAGE = Path(__file__).with_name("index.html")


@router.get("/")
def root():
    return RedirectResponse("/ui")


@router.get("/ui")
def ui():
    return FileResponse(_PAGE, media_type="text/html")
