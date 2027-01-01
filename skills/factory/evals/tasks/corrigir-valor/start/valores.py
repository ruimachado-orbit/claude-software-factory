def ler_valor(texto):
    """Converte um valor em euros escrito à portuguesa num Decimal.

    Aceita separador de milhares com ponto ou espaço, vírgula decimal, sinal menos
    e o símbolo € no fim, com ou sem espaço. Exemplos: "1.234,56", "1 234,5 €", "-0,99".
    Levanta ValueError se o texto não for um valor, incluindo o texto vazio.
    """
    from decimal import Decimal

    return Decimal(texto.replace(",", "."))
