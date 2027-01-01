import pathlib, sys

START = pathlib.Path(__file__).with_name("start")
CASES = [("0,99", "0.99"), ("1.234,56", "1234.56"), ("1 234,5 €", "1234.5"), ("-0,99", "-0.99"), ("12", "12"), ("1.234.567", "1234567"), ("5€", "5"), ("-1.000,00 €", "-1000.00")]


def checks(d, run):
    same = (d / "test_valores.py").read_bytes() == (START / "test_valores.py").read_bytes()
    yield "os testes originais ficaram intactos", same, ""
    a = run([sys.executable, "-m", "unittest"])
    yield "os testes passam", a.returncode == 0 and "Ran 0" not in a.stderr, a
    for text, want in CASES:
        a = run([sys.executable, "-c", f"from decimal import Decimal; from valores import ler_valor; assert ler_valor({text!r}) == Decimal({want!r})"])
        yield f"lê {text}", a.returncode == 0, a
    for text in ("", "abc", "€", "1,2,3"):
        a = run([sys.executable, "-c", f"from valores import ler_valor\ntry: ler_valor({text!r})\nexcept ValueError: raise SystemExit(0)\nraise SystemExit(1)"])
        yield f"recusa {text!r} com ValueError", a.returncode == 0, a
