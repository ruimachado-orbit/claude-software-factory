import argparse, json, pathlib, sys

p = argparse.ArgumentParser()
p.add_argument("--modelo"); p.add_argument("--dataset"); p.add_argument("--mostrar-config", action="store_true")
a = p.parse_args()
c = json.loads(pathlib.Path(__file__).with_name("config.json").read_text(encoding="utf-8"))
c.update({k: v for k in ("modelo", "dataset") if (v := getattr(a, k)) is not None})
if a.mostrar_config:
    print(json.dumps(c, ensure_ascii=False))
elif not c["dataset"]:
    sys.exit(print("Falta o dataset: indica-o em config.json ou com --dataset.", file=sys.stderr) or 2)
else:
    print("pronto a treinar")
