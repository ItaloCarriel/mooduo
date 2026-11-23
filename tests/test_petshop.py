"""Pet shop (Fase 1): vacinas, peso e foto do pet, sobre o módulo de Serviços."""

import io

import pytest

from mooduo.orm import Filter
from mooduo.addons.mooduo_petshop import models as PS


def _pet(env, nome="Mel"):
    from mooduo.addons.mooduo_service import servico as SV

    SV._criar_preset(env, "petshop") if hasattr(SV, "_criar_preset") else None
    tipo = env["svc.ativo_tipo"].search(Filter.eq("nome", "Pet"), limit=1)
    tipo_id = tipo.id if tipo else None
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


def test_observacoes_do_pet_aparecem_na_os(make_env):
    with make_env("A") as env:
        pet = _pet(env, "Obs")
        pet.write({"observacao": "Mordedor", "atributos": {"especie": "Cão", "alergias": "Shampoo com aveia"}})
        from mooduo.addons.mooduo_service import servico as SV

        SV._criar_preset(env, "petshop") if hasattr(SV, "_criar_preset") else None
        tipo = env["svc.tipo"].search(Filter.eq("codigo", "petshop"), limit=1)
        cli = env["core.parceiro"].search(Filter.TRUE, limit=1)
        ordem = None
        if cli and tipo:
            ordem = env["svc.ordem"].create({"parceiro_id": cli.id, "ativo_id": pet.id, "tipo": "servico", "atende": "ativo",
                                             "tipo_id": tipo.id, "defeito": "Banho e tosa"})
        if ordem is None:
            pytest.skip("sem cliente cadastrado neste ambiente de teste")
        texto = env["svc.ordem"].browse([ordem.id]).observacoes_pet
        assert "Shampoo com aveia" in texto and "Mordedor" in texto
