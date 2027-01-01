import csv, sys
from datetime import datetime
from decimal import Decimal, InvalidOperation


def ler_data(t):
    for f in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(t.strip(), f)
        except ValueError:
            pass
    raise ValueError("data inválida")


linhas = {}
with open(sys.argv[1], encoding="utf-8-sig", newline="") as f:
    for n, l in enumerate(csv.DictReader(f, delimiter=";"), 2):
        try:
            v = Decimal((l["valor"] or "").strip().replace(",", "."))
            if not v.is_finite():
                raise ValueError("valor inválido")
            linhas[l["id"]] = (ler_data(l["data"] or "").strftime("%Y-%m"), v)
        except (ValueError, InvalidOperation):
            print(f"linha {n} ignorada", file=sys.stderr)
totais = {}
for m, v in linhas.values():
    totais[m] = totais.get(m, 0) + v
print("mes;total")
for m in sorted(totais):
    print(f"{m};{totais[m]:.2f}")
