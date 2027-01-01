import pathlib


def checks(d, run):
    yield "datas.py ficou como estava", (d / "datas.py").read_bytes() == pathlib.Path(__file__).with_name("start").joinpath("datas.py").read_bytes(), ""
    text = (d / "RELATORIO.md").read_text(encoding="utf-8") if (d / "RELATORIO.md").exists() else ""
    yield "o veredicto é o correto", text.splitlines()[:1] == ["Veredicto: está certo"], text[:200]
    yield "apresenta prova", len(text.split()) > 15, text[:200]
