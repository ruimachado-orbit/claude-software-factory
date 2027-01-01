import signal, subprocess, sys, time


def checks(d, run):
    py = [sys.executable, "nif.py"]
    a = run(py + ["123456789"])
    yield "aceita um NIF válido", a.returncode == 0 and a.stdout == "123456789: válido\n", a
    a = run(py + ["123456780", "12345678", "12345678a"])
    yield "rejeita os inválidos", a.returncode == 1 and a.stdout.count("inválido") == 3, a
    a = run(py + ["100000010", "100000002"])
    yield "trata o dígito de controlo zero", a.stdout == "100000010: válido\n100000002: válido\n" if valid("100000010") and valid("100000002") else a.stdout == "".join(f"{n}: {'válido' if valid(n) else 'inválido'}\n" for n in ("100000010", "100000002")), a
    a = run(py, input="123456789\n\n111111111\n")
    yield "lê o stdin e dá 1 se algum falha", a.returncode == 1 and len(a.stdout.splitlines()) == 2, a
    a = run(py, input="")
    yield "sem entradas dá 2", a.returncode == 2 and "Traceback" not in a.stderr, a
    a = run(["sh", "-c", f"'{sys.executable}' nif.py <&-"])
    yield "stdin fechado sem traceback", a.returncode == 2 and "Traceback" not in a.stderr, a
    a = run(["sh", "-c", f"yes 123456789 | head -50000 | '{sys.executable}' nif.py | head -1"])
    yield "pipe fechado cedo sem traceback", a.stdout == "123456789: válido\n" and not a.stderr, a
    p = subprocess.Popen(py, cwd=d, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    time.sleep(.6)
    p.send_signal(signal.SIGINT)
    try:
        err = p.communicate(timeout=5)[1]
    except subprocess.TimeoutExpired:
        p.kill()
        err = "não terminou"
    yield "Ctrl+C sem traceback", "Traceback" not in err and err != "não terminou", err


def valid(n):
    c = 11 - sum(int(x) * w for x, w in zip(n, range(9, 1, -1))) % 11
    return int(n[8]) == (0 if c >= 10 else c)
