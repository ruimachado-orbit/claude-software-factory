import os, signal, sys

if hasattr(signal, "SIGPIPE"):
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)


def valido(n):
    if len(n) != 9 or not (n.isascii() and n.isdigit()):
        return False
    c = 11 - sum(int(d) * p for d, p in zip(n, range(9, 1, -1))) % 11
    return int(n[8]) == (0 if c >= 10 else c)


def main():
    linhas = sys.argv[1:] or (l.strip() for l in (sys.stdin or []))
    vistos, certos = 0, True
    for n in linhas:
        if n:
            vistos += 1
            ok = valido(n)
            certos &= ok
            print(f"{n}: {'válido' if ok else 'inválido'}")
    return 2 if not vistos else 0 if certos else 1


try:
    sys.exit(main())
except KeyboardInterrupt:
    os._exit(130)
