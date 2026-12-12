"""Native entry point for the existing official WhatsApp integration."""
from fastapi import APIRouter, HTTPException, Request

router = APIRouter()


@router.get("/whatsapp-meta")
def whatsapp_meta(request: Request):
    from .app import load_context, render

    ctx = load_context(request)
    if not ctx["user"]["is_admin"]:
        raise HTTPException(403)
    return render(request, "whatsapp_meta.html", ctx)
