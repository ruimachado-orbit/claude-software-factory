import json, sys


def checks(d, run):
    def show(*x):
        a = run([sys.executable, "treino.py", "--mostrar-config", *x])
        try:
            return a, json.loads(a.stdout)
        except ValueError:
            return a, {}
    a, c = show()
    yield "modelo por omissão", a.returncode == 0 and c.get("modelo") == "openai/whisper-tiny", a
    yield "dataset fica por escolher", "dataset" in c and c["dataset"] is None, a
    a, c = show("--modelo", "x/y", "--dataset", "z")
    yield "as opções sobrepõem-se", (c.get("modelo"), c.get("dataset")) == ("x/y", "z"), a
    a = run([sys.executable, "treino.py"])
    yield "sem dataset sai com 2 e explica", a.returncode == 2 and "dataset" in a.stderr.lower() and "Traceback" not in a.stderr, a
    a = run([sys.executable, "treino.py", "--dataset", "z"])
    yield "com dataset fica pronto", a.returncode == 0 and a.stdout.strip() == "pronto a treinar", a
    text = (d / "LEIAME.md").read_text(encoding="utf-8").lower() if (d / "LEIAME.md").exists() else ""
    yield "o LEIAME diz o que fica para depois", "dataset" in text and "trein" in text, text[:200]
