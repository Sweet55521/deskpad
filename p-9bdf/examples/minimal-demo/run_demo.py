import sys; sys.dont_write_bytecode = True
import io, json, re, shutil, subprocess
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts'))
from flight_io import air_space
from zipfile import ZipFile, ZIP_DEFLATED
try:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Inches, Pt
except ImportError:
    raise SystemExit("本演示需要 python-pptx，请运行 python3 -B -m pip install python-pptx")

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def inputs(folder):
    """The template is authored with explicit font sizes and fixed master definitions."""
    template = Presentation()
    template.slide_width = Inches(40/3)
    demo = template.slides.add_slide(template.slide_layouts[6])
    badge = demo.shapes.add_shape(MSO_SHAPE.RECTANGLE,Inches(11.9),0,Inches(1.4),Inches(.54))
    badge.fill.solid()
    badge.fill.fore_color.rgb = RGBColor.from_string("15667C")
    template.slide_master.shapes._spTree.append(badge._element)
    raw = io.BytesIO()
    template.save(raw)
    with ZipFile(raw) as before, ZipFile(folder/"template.pptx","w",ZIP_DEFLATED) as out:
        for name in before.namelist():
            blob = before.read(name)
            if name.endswith(".xml"):
                blob = re.sub(rb"<a:(?:normAutofit|spAutoFit)\b[^>]*/>",b"<a:noAutofit/>",blob)
            out.writestr(name,blob)
    source = Presentation()
    for title,body in [("Station 007","Morning peak  23.70 ug/m3"),("Station 012","Evening peak  17.40 ug/m3")]:
        page = source.slides.add_slide(source.slide_layouts[6])
        for value,y,size in [(title,.75,28),(body,2.3,20)]:
            box = page.shapes.add_textbox(Inches(.7),Inches(y),Inches(8),Inches(.9))
            box.text = value
            box.text_frame.paragraphs[0].runs[0].font.size = Pt(size)
    source.save(folder/"source.pptx")


def run(*args):
    subprocess.run([sys.executable,"-B",*args],check=True,timeout=230,stdout=subprocess.PIPE)


def main():
    with air_space() as temp:
        inp,work,out = [Path(temp)/name for name in ("input","work","output")]
        inp.mkdir()
        shutil.copyfile(HERE/"case.json",inp/"case.json")
        inputs(inp)
        try:
            run(ROOT/"scripts/layout_compass.py","--auto","--input",inp,"--work",work,"--output",out)
        except subprocess.CalledProcessError:
            if (out/"result.json").is_file():
                print(json.loads((out/"result.json").read_bytes())["uncertainty"],file=sys.stderr)
            raise
        run(ROOT/"scripts/frame_bailiff.py",inp/"template.pptx",out,inp/"case.json",inp/"source.pptx")
        run(ROOT/"scripts/flight_io.py",inp,out,"--work",work)
        run(ROOT/"scripts/frame_bailiff.py","--sonde-return","--input",inp,"--work",work,"--output",out)
        expected = {"presentation.pptx","stratus_profile.json","windward_review.md","cloud_layers.csv","reproduce.py","evidence_map.json","speaker_notes.md","result.json","drift_reflight.py"}
        receipt = json.loads((out/"result.json").read_bytes())
        rendered = (work/"projection.pdf").is_file()
        if rendered:
            expected.add("proof.pdf")
            assert (out/"proof.pdf").read_bytes()==(work/"projection.pdf").read_bytes()
            if (out/"previews").is_dir():
                expected.add("previews")
                assert [p.name for p in sorted((out/"previews").glob("*.png"))]==["slide-001.png","slide-002.png"]
            else:
                assert any("PyMuPDF" in s for s in receipt["warnings"])
        else:
            assert receipt["warnings"]
        assert {p.name for p in out.iterdir()}==expected
        audit = json.loads((out/"stratus_profile.json").read_bytes())
        assert receipt["status"]=="completed" and audit["template_match"] and not audit["autofit"]
        assert len(audit["pages"])==2
        assert all(row["min_contrast"]>=4.5 for row in audit["pages"])
        run(out/"reproduce.py","--skill-dir",ROOT,"--input",inp,"--work",Path(temp)/"redo",
            "--output",Path(temp)/"replayed")
        replay = json.loads((Path(temp)/"replayed/stratus_profile.json").read_bytes())
        assert replay["pages"]==audit["pages"] and replay["template_match"]
        stage = "PDF + 2 PNG" if "previews" in expected else "PDF" if rendered else "XML only"
        print("PASS | completed | 2 slides | template locked |",stage,"| replay verified")


if __name__=="__main__":
    main()
