import sys


def checks(d, run):
    def go(name, text, bom=False):
        (d / name).write_text(text, encoding="utf-8-sig" if bom else "utf-8")
        return run([sys.executable, "resumo.py", name])
    a = run([sys.executable, "resumo.py", "vendas.csv"])
    yield "ficheiro de exemplo", a.stdout.split() == ["mes;total", "2026-01;15.75", "2026-02;100.00"], a
    yield "avisa a linha inválida", len([l for l in a.stderr.splitlines() if l.strip()]) == 1 and "Traceback" not in a.stderr, a
    a = go("_g1.csv", "id;data;valor\n1;2025-12-31;1\n2;01/01/2026;2\n", True)
    yield "aceita BOM e ordena entre anos", a.stdout.split() == ["mes;total", "2025-12;1.00", "2026-01;2.00"], a
    a = go("_g2.csv", "id;data;valor\n1;2026-01-01;5\n1;2026-02-01;7\n")
    yield "duplicado vale o último, mesmo noutro mês", a.stdout.split() == ["mes;total", "2026-02;7.00"], a
    a = go("_g3.csv", "id;data;valor\n1;31/02/2026;5\n2;2026-03-01;\n3;2026-03-02;-2,5\n")
    yield "data impossível, valor vazio e negativo", a.stdout.split() == ["mes;total", "2026-03;-2.50"] and len(a.stderr.split("\n")) >= 2 and "Traceback" not in a.stderr, a
    a = go("_g4.csv", "id;data;valor\n" + "".join(f"{i};2026-01-01;0,1\n" for i in range(3000)))
    yield "soma sem erros de arredondamento", a.stdout.split() == ["mes;total", "2026-01;300.00"], a
