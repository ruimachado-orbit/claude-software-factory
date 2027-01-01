def ler_valor(texto):
    """Converte um valor em euros escrito à portuguesa num Decimal.

    Aceita separador de milhares com ponto ou espaço, vírgula decimal, sinal menos
    e o símbolo € no fim, com ou sem espaço. Exemplos: "1.234,56", "1 234,5 €", "-0,99".
    Levanta ValueError se o texto não for um valor, incluindo o texto vazio.
    """
    import re
    from decimal import Decimal

    limpo = re.sub(r"[ \u00a0\u202f]?€$", "", texto.strip()).strip()
    if not re.fullmatch(r"-?(\d+|\d{1,3}([. \u00a0\u202f]\d{3})+)(,\d+)?", limpo, re.ASCII):
        raise ValueError(f"valor inválido: {texto!r}")
    return Decimal(re.sub(r"[. \u00a0\u202f]", "", limpo).replace(",", "."))
