"""Single-fault controls for a two-panel cloud–aerosol chart."""
import sys; sys.dont_write_bytecode = True
import random, subprocess, unittest
from pathlib import Path
from unittest.mock import patch

S = Path(__file__).resolve().parents[1]/"scripts"
sys.path.insert(0,str(S))
from flight_io import air_space, load_json
from label_budget import Image, infer_plan, signature, write
from label_routes import pillow_edit
if Image:
    from PIL import ImageDraw, ImageFont

BOX = dict(west=(20,10,170,48),east=(350,10,500,48),model=(210,10,290,48),
           ozone=(22,60,84,102),scale=(92,60,169,102),node=(208,60,292,102),
           threshold=(35,170,224,224))
INK = (15,61,111)
PAPER = (255,255,255)


def chart(fault=""):
    """Use the embedded face and draw 云 and script positions without a font file."""
    image = Image.new("RGB",(520,250),PAPER)
    draw = ImageDraw.Draw(image)
    def ink(x,y,text,size=22,color=INK):
        draw.text((x,y),text,color,font=ImageFont.load_default(size=size))
    def cloud(x,y):
        for stroke in ((3,1,18,1),(0,8,21,8),(9,8,2,19,18,17),(14,12,21,21)):
            draw.line([(x+i,y+j) for i,j in zip(stroke[::2],stroke[1::2])],INK,2)
    original = fault=="original"
    for x,correct in [(26,not original and fault!="wrong"),(356,fault=="wrong")]:
        cloud(x,18)
        ink(x+23,13,"-Aerosol" if correct else "-Aersol")
    ink(217,13,"ERA6" if fault=="model" else "ERA5")
    if fault in ("limit","below"):
        # 0.5% of the 80 × 38 model box is 15 changed pixels.
        draw.line((216,13,230-(fault=="below"),13),fill=(242,255,255))
    ink(30,66,"O")
    plain = original or fault=="O3"
    ink(48,66 if plain else 81,"3",22 if plain else 14)
    ink(99,66,"10")
    plain = original or fault=="10-3"
    ink(126,66 if plain else 61,"3" if fault=="10³" else "-3",22 if plain else 14)
    draw.rectangle((203,55,297,107),outline=INK,width=2)
    if original or fault=="node":
        ink(220,66,"Cloud")
    else:
        cloud(239,70)
    if fault=="absent":
        ink(360,66,"Fog")
    draw.rectangle((0,119,519,155),fill=(68,135,172))
    draw.rectangle((0,119,259,155),fill=(29,74,109))
    draw.line((12,193,271,193),INK,3)
    if fault=="cut":
        image.paste(PAPER,BOX["threshold"])
    if original or fault=="ghost":
        ink(46,175,"Threshold < 12",color=INK if original else (205,205,205))
    y = 194+(6 if fault=="wind" else 0)
    draw.line((347,y,465,y),INK,3)
    draw.polygon([(465,y),(450,y-7),(450,y+7)],fill=INK)
    if fault in ("jitter","jitter2"):
        shifted = Image.new("RGB",image.size,PAPER)
        shifted.paste(image,(1,1) if fault=="jitter" else (-2,-2))
        rand = random.Random(601)
        data = bytes(max(0,min(255,v+rand.randint(-16,16))) for v in shifted.tobytes())
        image = Image.frombytes("RGB",image.size,data)
        for key in ("west","ozone","scale","node","threshold"):
            image.paste(shifted.crop(BOX[key]),BOX[key])
    return image


@unittest.skipUnless(Image,"Pillow pixel controls")
class WeatherFaults(unittest.TestCase):
    def setUp(self):
        temp = air_space()
        root = temp.__enter__()
        self.addCleanup(temp.__exit__,None,None,None)
        self.inbox,self.work,self.out = (root/p for p in ("in","work","out"))
        self.inbox.mkdir()
        self.work.mkdir()
        chart("original").save(self.inbox/"sky.png")
        self.marked = self.work/"candidate.png"
        self.case = dict(case_id="cloud-wind",image="sky.png",target_language="zh",
            task="Remove Threshold < 12.",terms={"keep_as_english":["ERA5"]},
            output_contract={"required_files":["figure.png","labels_check.json"]},
            labels=[dict(id=key,source_text=before,target_text=after,box=BOX[key]) for key,before,after in
                    [("west","云-Aersol","云-Aerosol"),("node","Cloud","云"),
                     ("ozone","O3","O₃"),("scale","10-3","10⁻³")]]+[
                dict(id="model",source_text="ERA5",action="retain",box=BOX["model"]),
                dict(id="threshold",source_text="Threshold < 12",delete=True,box=BOX["threshold"]),
                dict(id="fog",source_text="Fog",target_text="雾",not_in_figure=True)])
        self.case["labels"][0]["panel_anchor"] = "western panel"
        write(self.inbox/"case.json",self.case)

    def gate(self,*flags,code=0):
        call = [sys.executable,"-B",S/"reading_gate.py","--auto","--input",self.inbox,
                "--work",self.work,"--output",self.out,"--candidate",self.marked,*flags]
        result = subprocess.run(call,capture_output=True)
        self.assertEqual(result.returncode,code,result.stderr.decode(errors="replace"))
        if "--preview-only" not in flags:
            return load_json(self.out/"result.json")

    def read(self,fault=""):
        chart(fault).save(self.marked)
        self.gate("--preview-only")
        witness = load_json(self.work/"readings.template.json")
        zoom = load_json(self.work/"zoom.json")
        self.assertEqual(witness["digest"],signature(self.marked))
        self.assertEqual(witness["delivery_sha256"],zoom["delivery_sha256"])
        seen = dict(west="云-Aerosol",node="云",ozone="O₃",scale="10⁻³",model="ERA5",threshold=True)
        if fault in ("10³","10-3","O3"):
            seen["ozone" if fault=="O3" else "scale"] = fault
        if fault=="erasure_read":
            seen["threshold"] = False
        self.assertCountEqual([r["key"] for r in witness["reads"]],seen)
        for row in witness["reads"]:
            k = row["key"]
            field = "erased" if k=="threshold" else "observed_text"
            self.assertEqual(row,dict(key=k,source="VLM:crop",zoom_sha256=zoom["windows"][k]["zoom_sha256"],
                action={"threshold":"erase","model":"retain"}.get(k,"replace"),**{field:None}))
            row[field] = seen[k]
        write(self.work/"readings.json",witness)

    def blocked(self,fault,*codes,key=None,read=False):
        if read:
            self.read(fault)
            result = self.gate(code=2)
        else:
            chart(fault).save(self.marked)
            result = self.gate("--text-only",code=2)
        self.assertEqual(result["status"],"needs_review")
        self.assertFalse(result["all_verified"] or result["visual_verified"])
        self.assertTrue(result["all_present"])
        defects = result["pixel_audit"]["blocking_defects"]
        self.assertTrue(set(codes)<={d["code"] for d in defects},defects)
        if key:
            self.assertEqual(next(r["status"] for r in result["label_checks"] if r["key"]==key),"failed")
        return result["pixel_audit"]

    def test_wrong_occurrence(self):
        self.blocked("wrong","target_unchanged","outside_drift_detected",key="west")

    def test_flowchart_and_protected_ink(self):
        self.blocked("node","target_unchanged",key="node")
        self.blocked("model","retain_box_mutated",key="model")
        self.blocked("absent","outside_drift_detected",read=True)

    def test_retained_pixel_limit(self):
        self.blocked("limit","retain_box_mutated",key="model")
        chart("below").save(self.marked)
        self.assertEqual(self.gate("--text-only")["status"],"completed")

    def test_formula_readback_and_missing_evidence(self):
        for fault in ("10³","10-3","O3"):
            with self.subTest(fault=fault):
                self.read(fault)
                result = self.gate(code=2)
                self.assertEqual(result["status"],"needs_review")
                self.assertIn("ozone" if fault=="O3" else "scale",str(result["uncertainty"]))
                (self.work/"readings.json").unlink()
                result = self.gate(code=2)
                self.assertEqual(result["status"],"needs_review")
                self.assertFalse(result["visual_verified"] or result["all_verified"])
                for row in result["label_checks"]:
                    if row["action"]!="absent_skip":
                        unchanged = {"10-3":"scale","O3":"ozone"}.get(fault)
                        self.assertEqual(row["status"],"failed" if row["key"]==unchanged else "unverified")
                        self.assertIsNone(row["actual_text"])
                        self.assertNotIn("observed_text",row)
                        self.assertIn("sent_text",row)

    def test_contour_and_erasure(self):
        self.blocked("ghost","residual_delete_ink",key="threshold")
        self.blocked("cut","delete_cut_crossing_line",key="threshold")
        self.read("erasure_read")
        result = self.gate(code=2)
        self.assertEqual(result["status"],"needs_review")
        self.assertIn("未确认擦净 threshold",str(result["uncertainty"]))

    def test_wind_vector(self):
        audit = self.blocked("wind","outside_drift_detected",read=True)
        self.assertGreater(audit["grid_corr"],.99)

    def test_blind_controls_and_margin_strips(self):
        for fault in ("","jitter","jitter2"):
            with self.subTest(fault=fault):
                self.read(fault)
                result = self.gate()
                self.assertEqual(result["status"],"completed")
                self.assertTrue(result["all_verified"] and result["visual_verified"])
                self.assertEqual(result["pixel_audit"]["blocking_defects"],[])
                self.assertTrue(load_json(self.work/"inspect_report.json")["wide_banner"])
                for edge in ("left","right"):
                    with Image.open(self.work/"crops"/f"margin-{edge}-3x.png") as strip:
                        self.assertEqual(strip.size,(52*9,250*3))

    def test_scoped_override(self):
        west = dict(id="west",source_text="Aersol",target_text="Aerosol",panel_anchor="western panel",
                    override_protected=True,box=BOX["west"])
        east = dict(id="east",source_text="Aersol",retain_only=True,box=BOX["east"])
        self.case.update(target_language="en",terms={"keep_as_english":["Aersol"]},labels=[west,east],
                         task="Correct only the western spelling.")
        write(self.inbox/"case.json",self.case)
        image = chart("original")
        image.paste(chart().crop(BOX["west"]),BOX["west"])
        image.save(self.marked)
        self.assertEqual(self.gate("--text-only")["status"],"completed")
        request = load_json(self.work/"edit_request.txt")
        budget = load_json(self.work/"budget.json")
        self.assertEqual([r["label_id"] for r in request["labels"]],["west"])
        self.assertEqual([r["label_id"] for r in budget["scoped_overrides"]],["west"])
        self.assertTrue(budget["checks"][1]["retain_only"])
        self.assertEqual(request["keep_as_english"],["Aersol (except explicitly targeted [west] at western panel)"])
        for missing in (("panel_anchor","box"),("target_text",),("override_protected",)):
            self.case["labels"][0] = {k:v for k,v in west.items() if k not in missing}
            with self.subTest(missing=missing),self.assertRaises(ValueError):
                infer_plan(self.case,self.case["task"],self.inbox,has_candidate=True)

    def test_sampled_ink(self):
        image = chart("original")
        row = dict(key="west",region=BOX["west"],lines=["Aerosol"])
        font = ImageFont.load_default(size=22)
        layout = [(95,22,[(0,20,font,"Aerosol")])]
        with patch("label_routes.glyph_runs",return_value=(layout,22,22,["Embedded"])):
            proof = pillow_edit(image,dict(checks=[row],fonts={}),self.marked)
        self.assertGreaterEqual(proof["labels"][0]["contrast"],4.5)
        with Image.open(self.marked) as rendered:
            self.assertIn(INK,{color for count,color in rendered.crop(BOX["west"]).getcolors() if count>=8})


if __name__=="__main__":
    unittest.main()
