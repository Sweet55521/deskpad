import sys; sys.dont_write_bytecode = True
import json, os, shutil, subprocess
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts'))
from flight_io import air_space
try:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Inches
except ImportError:
    sys.exit("演示需要 python-pptx 及 Pillow，请运行 python3 -B -m pip install python-pptx Pillow")

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from part_witness import verify_untouched_slides_sha256


def make_source(path):
    deck = Presentation()
    first, dropped, retained = [deck.slides.add_slide(deck.slide_layouts[6]) for _ in range(3)]
    title = first.shapes.add_textbox(Inches(.6), Inches(.5), Inches(8.8), Inches(.7))
    line = title.text_frame.paragraphs[0]
    a = line.add_run()
    a.text, a.font.bold = "Ozone flux · West ", True
    line.add_run().text = "8"
    data = CategoryChartData()
    data.categories = ["East", "West"]
    data.add_series("Flux", (2, 8))
    first.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1.6), Inches(8), Inches(5), data)
    for slide, text in ((dropped, "Superseded"), (retained, "Station observations")):
        slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(1)).text = text
    dropped.notes_slide.notes_text_frame.text = "Retired note"
    deck.save(path)


def run(*args):
    cmd = [sys.executable, "-B", str(SCRIPTS/"slide_suture.py"), *map(str, args)]
    return subprocess.run(cmd, check=True, stdout=subprocess.PIPE, encoding="utf-8",
                          env=dict(os.environ, PYTHONUTF8="1"), timeout=240).stdout


def main():
    with air_space() as temp:
        inbox, work, out = [Path(temp)/n for n in ("input","work","output")]
        inbox.mkdir()
        for name in ("case.json", "revision_plan.json"):
            shutil.copyfile(HERE/name, inbox/name)
        src = inbox/"air.pptx"
        make_source(src)
        layout = json.loads(run("inspect", src).splitlines()[0])
        if not any("chart" in shape for shape in layout["shapes"]):
            raise ValueError("原生图表未被识别")
        try:
            run("edit", "--auto", "--input", inbox, "--work", work, "--output", out)
        except subprocess.CalledProcessError:
            audit = work/"result.json"
            if audit.exists():
                print(json.loads(audit.read_bytes())["uncertainty"], file=sys.stderr)
            raise
        signature = run("verify", work/"suture.json", inbox, out).strip()
        if {p.name for p in out.iterdir()} != {"presentation.pptx"}:
            raise ValueError("存在未许可的交付文件")
        target = out/"presentation.pptx"
        verify_untouched_slides_sha256(src, target, changed=[1], order=[3,1])
        slide = Presentation(target).slides[1]
        if slide.shapes[0].text != "Ozone flux · West 9" or slide.shapes[1].chart.series[0].values[1] != 9:
            raise ValueError("重开成稿后标题或图值错误")
        report = json.loads((work/"result.json").read_bytes())
        if report["status"] != "completed" or report["revision"] != signature:
            raise ValueError("独立验收未匹配成稿")
        print(json.dumps(dict(demo='PASS', status=report["status"], page_map=report["page_map"], revision=signature,
                              preview=report["preview"]["mode"]), ensure_ascii=False))


if __name__ == "__main__":
    main()
