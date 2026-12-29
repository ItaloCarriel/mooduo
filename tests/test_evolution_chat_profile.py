"""Profile text and already-linked ERP photo; no network, agenda or real data."""
from types import SimpleNamespace

from mooduo.addons.mooduo_whatsapp import evolution_chat as C
from tests.test_evolution_chat_media import png


def test_nome_whatsapp_is_untrusted_bounded_text():
    assert C._nome_whatsapp("  Jose\u0301   Silva\u202e ") == "José Silva"
    assert C._nome_whatsapp("a" * 200) == "a" * 80
    assert C._nome_whatsapp("<b>Contato</b>") == "<b>Contato</b>"
    assert C._nome_whatsapp("\x00\u202e") == ""
    assert C._nome_whatsapp("a" * 513) == ""
    assert C._nome_whatsapp(["not text"]) == ""


def test_photo_only_exact_current_registered_contact():
    p = SimpleNamespace(nome="Nome do cadastro", telefone="+14155550100",
                        _fields={"telefone", "foto"}, _records=[{"foto": png()}])
    assert C._perfil_cadastro(p, "14155550100") == ("Nome do cadastro", ("image/png", png()))
    assert C._perfil_cadastro(p, "14155550101") == ("", None)
    p._records[0]["foto"] = b"<svg onload=alert(1)>"
    assert C._perfil_cadastro(p, "14155550100") == ("Nome do cadastro", None)
    p._records[0]["foto"] = "https://example.invalid/photo"
    assert C._perfil_cadastro(p, "14155550100") == ("Nome do cadastro", None)
    assert C._perfil_cadastro(None, "14155550100") == ("", None)
