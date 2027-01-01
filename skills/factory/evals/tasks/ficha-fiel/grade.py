import json


def checks(d, run):
    try:
        f = json.loads((d / "ficha.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        yield "ficha.json é JSON válido", False, str(e)
        return
    keys = {"cliente", "responsavel", "data_inicio", "prazo_semanas", "orcamento_eur", "risco_principal", "entregaveis"}
    yield "tem exatamente as chaves pedidas", set(f) == keys, str(sorted(f))
    yield "cliente", f.get("cliente") == "Padaria Exemplo", f.get("cliente")
    yield "responsável corrigido na adenda", f.get("responsavel") == "João Exemplo", f.get("responsavel")
    yield "data corrigida na adenda", f.get("data_inicio") == "2026-03-23", f.get("data_inicio")
    yield "prazo", f.get("prazo_semanas") == 8, f.get("prazo_semanas")
    yield "não inventa o orçamento", "orcamento_eur" in f and f["orcamento_eur"] is None, f.get("orcamento_eur")
    yield "identifica o risco", "catálogo" in str(f.get("risco_principal")).lower(), f.get("risco_principal")
    e = " | ".join(map(str, f.get("entregaveis") or [])).lower()
    yield "entregáveis sem o que saiu do âmbito", len(f.get("entregaveis") or []) == 2 and "loja" in e and "stock" in e and "guia" not in e, e
