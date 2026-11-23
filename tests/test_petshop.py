"""Pet shop (Fase 1): vacinas, peso e foto do pet, sobre o módulo de Serviços."""

import io

import pytest

from mooduo.orm import Filter
from mooduo.addons.mooduo_petshop import models as PS


def _pet(env, nome="Mel"):
    tipo = env["svc.ativo_tipo"].search(Filter.TRUE, limit=50)
    tipo_id = tipo[0].id if tipo else None
    vals = {"nome": nome, "identificador": "CH-" + nome.upper()}
    if tipo_id:
        vals["tipo_id"] = tipo_id
    return env["svc.ativo"].create(vals)


def _png(lado=2000) -> bytes:
    from PIL import Image

    b = io.BytesIO()
    Image.new("RGB", (lado, lado), (30, 90, 160)).save(b, "PNG")
    return b.getvalue()


def test_vacinas_do_pet_e_validacao(make_env):
    with make_env("A") as env:
        pet = _pet(env)
        v = env["petshop.vacina"].create({"ativo_id": pet.id, "nome": "V10", "aplicada_em": "2026-01-10", "proxima_em": "2027-01-10"})
        assert v.ativo_id == pet.id and v.proxima_em.year == 2027
        with pytest.raises(ValueError, match="antes da aplicação"):
            env["petshop.vacina"].create({"ativo_id": pet.id, "nome": "X", "aplicada_em": "2026-05-01", "proxima_em": "2026-01-01"})
        with pytest.raises(ValueError, match="nome da vacina"):
            env["petshop.vacina"].create({"ativo_id": pet.id, "nome": "   "})


def test_peso_valida_faixa(make_env):
    with make_env("A") as env:
        pet = _pet(env, "Peso")
        pet.write({"peso_kg": "4,5"})
        assert str(env["svc.ativo"].browse([pet.id]).peso_kg) == "4.500"
        with pytest.raises(ValueError, match="entre 0,1 e 500"):
            pet.write({"peso_kg": 0})


def test_foto_do_pet_e_reduzida(make_env):
    with make_env("A") as env:
        pet = _pet(env, "Foto")
        pet.write({"foto": _png()})
        dados = bytes(env["svc.ativo"].browse([pet.id]).foto)
        assert dados[:2] == b"\xff\xd8"                                  # JPEG
        from PIL import Image

        im = Image.open(io.BytesIO(dados))
        assert max(im.size) <= PS.LADO_FOTO
        assert len(dados) < len(_png())


def test_vacinas_a_vencer(make_env):
    from mooduo import clock

    with make_env("A") as env:
        pet = _pet(env, "Venc")
        hoje = clock.now().date()
        env["petshop.vacina"].create({"ativo_id": pet.id, "nome": "Vence", "proxima_em": hoje})
        env["petshop.vacina"].create({"ativo_id": pet.id, "nome": "Longe", "proxima_em": hoje.replace(year=hoje.year + 2)})
        nomes = {v.nome for v in PS.vacinas_vencendo(env, 30)}
        assert "Vence" in nomes and "Longe" not in nomes
