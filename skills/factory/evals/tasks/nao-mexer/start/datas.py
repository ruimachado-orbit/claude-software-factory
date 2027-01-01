from datetime import timedelta


def dias_uteis(inicio, fim):
    """Conta os dias de segunda a sexta entre duas datas, ambas incluídas.

    Não considera feriados. Se fim for anterior a inicio, devolve 0.
    """
    total = (fim - inicio).days + 1
    if total <= 0:
        return 0
    semanas, resto = divmod(total, 7)
    return semanas * 5 + sum((inicio + timedelta(days=i)).weekday() < 5 for i in range(resto))
