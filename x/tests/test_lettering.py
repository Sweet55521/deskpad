import sys; sys.dont_write_bytecode = True
import io, json, struct, subprocess, tempfile, unittest, zlib
from pathlib import Path

S = Path(__file__).resolve().parents[1]/"scripts"
sys.path.insert(0, str(S))
from label_budget import locked, signature, tongue, wrap_line, write, png_data
from reading_gate import match_rows


def png(width, height, color, grid):
    def chunk(k, b):
        return struct.pack(">I", len(b))+k+b+struct.pack(">I", zlib.crc32(k+b))
    header = struct.pack(">IIBBBBB", width, height, 8, color, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR", header)+chunk(b"IDAT", zlib.compress(grid))+chunk(b"IEND", b"")


def swatch(which, outside=255):
    grid = bytes([0,0,which,80,outside,0,which,90,20,255]) if which is not None else bytes(10)
    return png(4,2,0,grid)


def profile(edit=None):
    grid = bytearray()
    for y in range(128):
        grid.append(0)
        for x in range(128):
            pixel = (20,55,80) if y == 72 or y < 12 else (220,230,240)
            if 16 <= y < 32 and (16 <= x < 48 or 80 <= x < 112):
                pixel = (180,25,60) if edit else (30,40,50)
            elif edit == "noise":
                d = 3 if (x+y)%2 else -3
                pixel = tuple(v+d for v in pixel)
            elif edit == "repaint" and y > 64:
                pixel = (90,100,115)
            elif edit == "shift":
                pixel = (20,55,80) if x < 32 or 88 <= y < 108 else (220,230,240)
            elif edit == "replacement":
                pixel = (180,24,5) if (x//20+y//20)%2 else (9,18,32)
            grid.extend(pixel)
    return png(128,128,2,grid)


def lidar_panel(edited=False):
    """Transparent margins, a cloud layer and a slightly displaced return curve."""
    w,h = (192,193) if edited else (128,128)
    grid = bytearray()
    for j in range(h):
        grid.append(0)
        for i in range(w):
            x,y = i*128//w, j*128//h
            clear = x < 5 or y < 5 or x >= 123 or y >= 123
            rgb = (230,236,244)
            if y < 13 or 52 <= y < 66 or (27 <= x < 42 and 80 <= y < 110):
                rgb = (38,84,137)
            if abs(y-(81+abs(x-64)//3+int(edited))) <= 1:
                rgb = (12,40,60)
            if 16 <= y < 32 and (16 <= x < 48 or 80 <= x < 112):
                rgb = (180,25,60) if edited else (30,40,50)
            grid.extend(((255,255,255) if edited else (0,5,12)) if clear else rgb)
            if not edited:
                grid.append(0 if clear else 255)
    return png(w,h,2 if edited else 6,grid)


class Labels(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.inbox, self.out, self.work = [self.root/d for d in ("in","out","work")]
        self.inbox.mkdir()
        self.work.mkdir()
        self.job = self.work/"ink.json"
        self.marked = self.work/"candidate.png"
        self.src = "S-001 CO₂ O₃ Aersol μg/m³ at 298 K n = 8 −2 ℃"
        self.desired = self.src.replace("Aersol", "Aerosol")
        write(self.inbox/"case.json", dict(case_id="dust-001",output_contract={"required_fields":["figure","readings"]}))
        (self.inbox/"task.md").write_bytes("请修正英文拼写，保留站点与气温。擦除 Old fog threshold。".encode())
        (self.inbox/"air.png").write_bytes(swatch(12))
        self.label = dict(key="gas",text=self.src,swap=[["Aersol","Aerosol"]],width=29,retain=["S-001"],region=[0,1,2,2])
        write(self.job,dict(image="air.png",labels=[self.label,dict(key="fog",text="Old fog threshold",erase=True,region=[1,0,3,1])]))
        self.reads = [dict(key="gas",source="VLM:sample A",observed_text=self.desired.replace("μ","µ").replace("℃","°C").replace("−","-")),
                      dict(key="fog",source="人工:右上复核",erased=True)]

    def invoke(self, gate=False, code=0):
        command = S/("reading_gate.py" if gate else "label_budget.py")
        r = subprocess.run([sys.executable, "-B", command, self.job, self.inbox, self.out], capture_output=True)
        result = json.loads((self.out/"result.json").read_bytes())
        self.assertEqual(r.returncode, code, (result, r.stderr))
        return result

    def fill(self, candidate=None):
        self.invoke()
        self.marked.write_bytes(candidate or swatch(14))
        checkpoint = self.invoke(True,2)
        self.assertTrue((self.work/"zoom.json").is_file(),checkpoint["uncertainty"])
        windows = json.loads((self.work/"zoom.json").read_bytes())["windows"]
        for row in self.reads:
            row["zoom_sha256"] = windows[row["key"]]["zoom_sha256"]
        write(self.work/"readings.json", dict(digest=signature(self.marked), reads=self.reads))

    def auto(self, mode="publish", code=0, flags=()):
        command = [sys.executable,"-B",S/("label_budget.py" if mode=="inspect" else "reading_gate.py"),
                   "inspect" if mode=="inspect" else "--auto","--input",self.inbox,"--work",self.work,
                   "--output",self.out,*flags]
        r = subprocess.run(command,capture_output=True)
        filename = "inspect_report.json" if mode=="inspect" else "result.json"
        path = self.work/filename
        data = json.loads((path if path.is_file() else self.out/filename).read_bytes())
        self.assertEqual(r.returncode,code,(data,r.stderr))
        return data

    def vector_case(self,language="both"):
        self.job.unlink()
        (self.inbox/"air.png").unlink()
        self.svg = self.inbox/"source.svg"
        self.svg.write_bytes(('<s:svg xmlns:s="http://www.w3.org/2000/svg" viewBox="0 0 300 120">'
            '<s:defs><s:marker id="head"><s:path d="M0 0 L4 5"/></s:marker></s:defs>\r\n'
            '<s:path d="M1 4 L40 6" marker-end="url(#head)" stroke="#102030" />'
            '<s:text x="30" y="50" id="gas">O<s:tspan font-weight="bold">zone</s:tspan></s:text>'
            '<s:text id="other" x="90">CO₂ &amp; μg/m³</s:text></s:svg>').encode())
        case = dict(case_id="sky",target_language=language,
                    output_contract=dict(allowed_files=["edited.svg","labels.json"],required_files=["edited.svg"],
                                         required_fields=["figure","label_checks","target_language"],
                                         files={"labels.json":{"type":"object","fields":["target_language","label_checks"]}}))
        write(self.inbox/"case.json",case)
        (self.inbox/"terms.csv").write_bytes("source,target\nOzone,臭氧\n".encode())
        (self.inbox/"task.md").write_bytes(b"")
        return case

    def test_inspect_and_lossless_bilingual_svg(self):
        self.vector_case()
        raw = self.svg.read_bytes()
        report = self.auto("inspect")
        self.assertEqual(report["recommended_channel"],"V")
        self.assertEqual(report["target_language"],"both")
        self.assertEqual(report["label_tasks"][0]["atomic_wrapped_text"],"Ozone\n臭氧")
        self.assertEqual(report["label_tasks"][0]["width_ratio"],1)
        self.assertFalse(list(self.out.iterdir()))
        packet = self.auto()
        self.assertEqual(packet["status"],"completed")
        added = '<s:tspan x="30" dy="1.2em" font-size="85%">臭氧</s:tspan>'.encode()
        self.assertEqual((self.out/"edited.svg").read_bytes(),raw.replace(b"</s:text>",added+b"</s:text>",1))
        self.assertEqual(self.svg.read_bytes(),raw)
        self.assertEqual(set(p.name for p in self.out.iterdir()),{"edited.svg","labels.json"})
        check = json.loads((self.out/"labels.json").read_bytes())
        self.assertEqual(check["label_checks"],packet["label_checks"])
        self.assertEqual(packet["label_checks"][0]["observed_text"],"Ozone臭氧")
        self.assertEqual(len(packet["svg_audit"]["protected_sha256"]),64)

    def test_svg_xml_entities_and_scientific_subscript(self):
        self.vector_case("keep")
        raw = self.svg.read_bytes().replace(b">O<s:tspan",b">CO<s:tspan").replace(b">zone<",b">2 &amp; ice<")
        self.svg.write_bytes(raw)
        (self.inbox/"terms.csv").write_bytes("original,replacement\nCO2,CO₂\n".encode())
        self.assertEqual(self.auto()["channel"],"V")
        self.assertEqual((self.out/"edited.svg").read_bytes(),raw.replace(b">2 &amp;",">₂ &amp;".encode()))

    def test_markdown_discovery_and_conflicting_terms(self):
        self.vector_case("zh")
        (self.inbox/"terms.csv").unlink()
        (self.inbox/"task.md").write_bytes("| 原文 | 译文 |\n|---|---|\n|Ozone|臭氧|\n".encode())
        self.assertEqual(self.auto("inspect")["label_tasks"][0]["wanted"],"臭氧")
        write(self.inbox/"terms.json",{"Ozone":"新词"})
        receipt = self.auto(code=2)
        self.assertEqual(receipt["channel"],"D")
        self.assertIn("冲突",str(receipt["uncertainty"]))
        self.assertFalse((self.out/"edited.svg").exists())
        self.assertTrue((self.work/"label_checks.json").is_file())

    def test_corrupt_svg_records_degradation(self):
        self.vector_case()
        self.svg.write_bytes(b"<svg><text>invalid")
        report = self.auto("inspect",2)
        self.assertEqual(report["recommended_channel"],"D")
        self.assertTrue(report["uncertainty"])
        self.assertFalse(list(self.out.iterdir()))

    def test_text_only_soft_warning_still_checks_supplied_witness(self):
        self.prepare_rgb()
        labels = json.loads(self.job.read_bytes())["labels"]
        self.job.unlink()
        self.marked.write_bytes(profile("noise"))
        resources = self.inbox/"environment"
        resources.mkdir()
        (resources/"resources.yaml").write_bytes(b"vision: false\nimage_edit: true\n")
        write(self.inbox/"case.json",dict(case_id="text",labels=labels,output_contract={
            "required":["figure","readings","label_checks"],"allowed_files":["sky.png","checks.json"]}))
        data = self.auto()
        self.assertEqual(data["status"],"completed")
        self.assertFalse(data["visual_verified"])
        self.assertIn("UNVERIFIABLE_BITMAP_OCR",str(data["warnings"]))
        self.assertNotIn("observed_text",data["label_checks"][0])
        self.assertNotIn("erased",data["label_checks"][1])
        self.assertEqual(signature(self.marked),signature(self.out/"sky.png"))
        self.assertFalse((self.out/"result.json").exists())
        write(self.work/"readings.json",dict(digest=signature(self.marked),reads=self.reads))
        self.assertIn("3×",str(self.auto(code=2)["uncertainty"]))
        self.assertEqual(signature(self.marked),signature(self.out/"sky.png"))

    def test_bitmap_inspect_from_json_dictionary_without_boxes(self):
        self.job.unlink()
        write(self.inbox/"case.json",dict(case_id="one",target_language="zh",output_contract={"required":["label_checks"]}))
        write(self.inbox/"terms.json",{"Aerosol":"气溶胶"})
        report = self.auto("inspect")
        self.assertEqual(report["recommended_channel"],"G")
        self.assertEqual(report["label_tasks"][0]["atomic_wrapped_text"],"气溶胶")
        self.assertIn("气溶胶",(self.work/"edit_request.txt").read_text("utf-8"))

    def test_pillow_fallback_locality_and_busy_edge(self):
        from label_budget import Image
        self.job.unlink()
        (self.inbox/"air.png").write_bytes(profile())
        write(self.inbox/"case.json",dict(case_id="fallback",image_edit=False,
            labels=[dict(text="Aersol",target="Aerosol",region=[13,13,65,40])],output_contract={"required":["renderer"]}))
        if Image is None:
            self.assertEqual(self.auto(code=2)["channel"],"D")
            return
        packet = self.auto()
        self.assertEqual(packet["renderer"],"Pillow_fallback")
        self.assertFalse(packet["visual_verified"])
        with Image.open(self.out/"figure.png") as new,Image.open(self.inbox/"air.png") as old:
            self.assertEqual(old.crop((0,40,128,128)).tobytes(),new.crop((0,40,128,128)).tobytes())
        case = json.loads((self.inbox/"case.json").read_bytes())
        case["labels"][0]["region"] = [13,13,65,84]
        write(self.inbox/"case.json",case)
        self.assertIn("背景",str(self.auto(code=2)["uncertainty"]))

    def test_missing_fallback_boxes_keep_layout_audit(self):
        self.job.unlink()
        write(self.inbox/"case.json",dict(case_id="local",image_generation=False,target_language="zh"))
        write(self.inbox/"terms.json",{"Aerosol":"气溶胶"})
        report = self.auto("inspect",2)
        self.assertEqual(report["recommended_channel"],"D")
        self.assertEqual(report["label_tasks"][0]["atomic_wrapped_text"],"气溶胶")
        self.assertIn("width_ratio",report["label_tasks"][0])
        self.assertFalse((self.work/"fallback.png").is_file())

    def test_mandatory_visual_proof_is_not_fabricated(self):
        self.prepare_rgb()
        self.marked.write_bytes(profile("noise"))
        labels = json.loads(self.job.read_bytes())["labels"]
        write(self.inbox/"case.json",dict(case_id="explicit",labels=labels,text_only=True,
            output_contract={"require_visual_verification":True,"required_files":["sky.png"]}))
        packet = self.auto(code=2)
        self.assertIn("视觉实读",str(packet["uncertainty"]))
        self.assertFalse((self.out/"sky.png").exists())

    def test_svg_to_contract_formats_or_precise_missing_files(self):
        case = self.vector_case()
        for field in ("required_files","allowed_files"):
            case["output_contract"][field].extend(["panel.png","sheet.pdf"])
        write(self.inbox/"case.json",case)
        command = [sys.executable,"-B",S/"reading_gate.py","--auto","--input",self.inbox,"--work",self.work,"--output",self.out]
        run = subprocess.run(command,capture_output=True)
        result = json.loads((self.work/"result.json").read_bytes())
        self.assertTrue((self.out/"edited.svg").is_file())
        for name,magic in (("panel.png",b"\x89PNG"),("sheet.pdf",b"%PDF-")):
            if (self.out/name).exists():
                self.assertTrue((self.out/name).read_bytes().startswith(magic))
            else:
                self.assertIn(name,result["delivery_audit"]["missing_files"])
                self.assertIn("导出引擎",str(result["warnings"]))
        self.assertEqual(run.returncode,2 if result["delivery_audit"]["missing_files"] else 0)

    def test_no_renderer_retains_verified_svg(self):
        from unittest.mock import patch
        from argparse import Namespace
        from label_budget import draft,infer_plan
        from reading_gate import vector
        case = self.vector_case()
        job = infer_plan(case,"",self.inbox)
        p = Namespace(inbox=self.inbox,work=self.work)
        budget = draft(job,p,case)
        with patch("reading_gate.export_svg",side_effect=ValueError("missing renderer")):
            files,rows,facts = vector(p,job,budget,["out.svg","out.png"])
        self.assertTrue(files[".svg"].is_file())
        self.assertEqual(facts["warnings"],["missing renderer"])
        self.assertEqual(rows[0]["status"],"xml_verified")

    def test_audit_only_without_plan(self):
        self.prepare_rgb()
        self.marked.write_bytes(profile("noise"))
        self.job.unlink()
        cmd = [sys.executable,"-B",S/"reading_gate.py","--audit-only",self.inbox/"air.png",
               self.marked,"--work",self.work,"--region","16","16","48","32"]
        run = subprocess.run(cmd,capture_output=True)
        self.assertEqual(run.returncode,0,run.stderr)
        report = json.loads((self.work/"audit.json").read_bytes())
        self.assertGreaterEqual(report["grid_corr"],.88)
        self.assertGreaterEqual(report["color_cos"],.95)
        self.assertEqual(struct.unpack(">II",(self.work/"read-1-3x.png").read_bytes()[16:24]),(96,48))
        self.assertFalse(self.out.exists())
        self.assertFalse((self.work/"result.json").exists())
        self.marked.write_bytes(profile("replacement"))
        self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,2)

    def test_auto_contract_attachment_and_hidden_receipt(self):
        labels = json.loads(self.job.read_bytes())["labels"]
        self.job.unlink()
        self.marked.write_bytes(swatch(14))
        cmd = [sys.executable,"-B",S/"reading_gate.py","--auto","--input",self.inbox,
               "--work",self.work,"--output",self.out]
        for shape in ("object","array"):
            with self.subTest(shape=shape):
                rules = {"allowed_files":["final.png","proof.json"],"required_files":["final.png"],
                         "files":[{"path":"proof.json","schema":{"type":shape}}],
                         "required":["figure","evidence","all_present"]}
                write(self.inbox/"case.json",dict(case_id="ozone-a",labels=labels,output_contract=rules,
                                                 target_language="en"))
                (self.work/"readings.json").unlink(missing_ok=True)
                first = subprocess.run(cmd,capture_output=True)
                self.assertEqual(first.returncode,2,first.stderr)
                self.assertFalse((self.out/"result.json").exists())
                zoom = json.loads((self.work/"zoom.json").read_bytes())
                for row in self.reads:
                    row["zoom_sha256"] = zoom["windows"][row["key"]]["zoom_sha256"]
                write(self.work/"readings.json",dict(digest=zoom["digest"],regions=self.reads))
                run = subprocess.run(cmd,capture_output=True)
                packet = json.loads((self.work/"result.json").read_bytes())
                self.assertEqual(run.returncode,0,(packet,run.stderr))
                self.assertEqual(packet["status"],"completed")
                self.assertTrue(packet["warnings"] and packet["all_present"])
                self.assertEqual({p.name for p in self.out.iterdir()},{"final.png","proof.json"})
                proof = json.loads((self.out/"proof.json").read_bytes())
                self.assertEqual(proof,dict(language="en",regions=self.reads) if shape=="object" else self.reads)

    def test_evidence_contract_custom_fields(self):
        from reading_gate import evidence_payload
        case = {"output_contract":{"files":{"review.json":{"type":"object","fields":["lang","labels"]}}}}
        self.assertEqual(evidence_payload(case,"review.json","en",self.reads),{"lang":"en","labels":self.reads})

    def test_evidence_and_safe_fold(self):
        self.fill()
        data = self.invoke(True)
        self.assertEqual(data["status"], "completed")
        self.assertTrue(data["warnings"] and data["all_present"])
        self.assertEqual(data["outside_changed"],0)
        self.assertGreaterEqual(data["outside_audit"]["grid_corr"],.88)
        self.assertGreaterEqual(data["outside_audit"]["color_cos"],.95)
        self.assertEqual(data["case_id"], "dust-001")
        self.assertEqual({p.name for p in self.out.iterdir()}, {"figure.png","result.json"})

    def test_zoom_and_non_target_boundary(self):
        self.fill()
        samples = []
        self.assertEqual(png_data(self.work/"read-1-3x.png", samples)[0], [6,3])
        self.assertEqual(samples,[bytes([14]*3+[90]*3)]*3)
        self.marked.write_bytes(swatch(14,0))
        write(self.work/"readings.json",dict(digest=signature(self.marked),reads=self.reads))
        self.assertIn("非目标",str(self.invoke(True,2)["uncertainty"]))
        self.assertFalse((self.out/"figure.png").exists())

    def prepare_rgb(self):
        job = json.loads(self.job.read_bytes())
        job["labels"][0]["region"] = [16,16,48,32]
        job["labels"][1]["region"] = [80,16,112,32]
        write(self.job,job)
        (self.inbox/"air.png").write_bytes(profile())

    def test_native_rgb_reencoding_is_warning_only(self):
        self.prepare_rgb()
        self.fill(profile("noise"))
        data = self.invoke(True)
        self.assertEqual(data["status"],"completed")
        self.assertTrue(data["all_present"])
        self.assertEqual(data["uncertainty"],[])
        self.assertEqual(data["outside_audit"]["mae"],3)
        self.assertGreaterEqual(data["outside_audit"]["grid_corr"],.88)
        self.assertGreaterEqual(data["outside_audit"]["color_cos"],.95)
        self.assertIn("重编码",str(data["warnings"]))
        self.assertEqual((self.out/"figure.png").read_bytes(),self.marked.read_bytes())

    def test_rgba_to_rgb_scaled_curve_is_warning_only(self):
        self.prepare_rgb()
        (self.inbox/"air.png").write_bytes(lidar_panel())
        self.fill(lidar_panel(True))
        data = self.invoke(True)
        self.assertEqual(data["status"],"completed")
        self.assertTrue(data["all_present"])
        self.assertEqual(data["uncertainty"],[])
        for signal in ("尺寸","通道"):
            self.assertIn(signal,str(data["warnings"]))
        self.assertGreaterEqual(data["outside_audit"]["grid_corr"],.88)
        self.assertGreaterEqual(data["outside_audit"]["color_cos"],.95)
        self.assertEqual((self.out/"figure.png").read_bytes(),self.marked.read_bytes())
        zoom = json.loads((self.work/"zoom.json").read_bytes())["windows"]["gas"]
        self.assertEqual(zoom["region"],[24,24,72,49])
        self.assertEqual(png_data(self.work/zoom["file"])[0],[144,75])
        self.check_additional_formats()

    def test_unrelated_panel_is_blocked(self):
        self.prepare_rgb()
        self.fill(profile("noise"))
        self.marked.write_bytes(profile("replacement"))
        write(self.work/"readings.json",dict(digest=signature(self.marked),reads=self.reads))
        data = self.invoke(True,2)
        self.assertEqual(data["status"],"partial")
        self.assertIn("非目标区域结构变化",str(data["uncertainty"]))
        self.assertFalse((self.out/"figure.png").exists())

    def check_additional_formats(self):
        try:
            from PIL import Image
        except ImportError:
            return
        self.prepare_rgb()
        for form, filename in (("PNG","palette.png"),("JPEG","station.jpg")):
            with self.subTest(source=form):
                with Image.open(io.BytesIO(profile())) as original:
                    view = original.quantize(colors=8) if form=="PNG" else original.convert("RGB")
                    view.save(self.inbox/filename,format=form,quality=98)
                spec = json.loads(self.job.read_bytes())
                spec["image"] = filename
                write(self.job,spec)
                (self.work/"readings.json").unlink(missing_ok=True)
                candidate = io.BytesIO()
                with Image.open(io.BytesIO(profile("noise"))) as image:
                    image.save(candidate,format="JPEG",quality=98,subsampling=0)
                self.fill(candidate.getvalue())
                data = self.invoke(True)
                self.assertEqual(data["status"],"completed")
                self.assertGreaterEqual(data["outside_audit"]["grid_corr"],.88)
                self.assertGreaterEqual(data["outside_audit"]["color_cos"],.95)
                self.assertEqual(data["candidate_sha256"],signature(self.marked))
                self.assertEqual(data["digest"],signature(self.out/"figure.png"))
                with Image.open(self.marked) as src, Image.open(self.out/"figure.png") as out:
                    self.assertEqual(out.format,"PNG")
                    self.assertEqual(src.convert("RGB").tobytes(),out.tobytes())

    def test_repaint_or_displaced_curve_blocks_publication(self):
        self.prepare_rgb()
        self.fill(profile("noise"))
        for edit in ("repaint","shift"):
            with self.subTest(edit=edit):
                self.marked.write_bytes(profile(edit))
                write(self.work/"readings.json",dict(digest=signature(self.marked),reads=self.reads))
                result = self.invoke(True,2)
                self.assertEqual(result["status"],"partial")
                self.assertIn("非目标区域结构变化",str(result["uncertainty"]))
                self.assertFalse((self.out/"figure.png").exists())

    def test_contract_with_only_fields_still_checks_image(self):
        self.fill()
        report = self.invoke(True)
        figure = self.out/report["figure"]
        self.assertEqual(report["delivery_audit"]["artifacts"][figure.name],signature(figure))
        cmd = [sys.executable, "-B", "-S", S/"flight_io.py", self.inbox, self.out]
        self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,0)
        figure.write_bytes(swatch(25))
        self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,2)

    def test_utf16_missing_zoom_proof(self):
        for f in (self.job,self.inbox/"task.md",self.inbox/"case.json"):
            f.write_bytes(f.read_bytes().decode().encode("utf-16"))
        self.fill()
        self.reads[0].pop("zoom_sha256")
        write(self.work/"readings.json",dict(digest=signature(self.marked),reads=self.reads))
        self.assertIn("3×",str(self.invoke(True,2)["uncertainty"]))

    def test_forbid_whole_canvas_and_language_conflict(self):
        spec = json.loads(self.job.read_bytes())
        spec["labels"][0]["region"] = [0,0,4,2]
        write(self.job,spec)
        self.assertFalse(self.invoke(False,2)["all_present"])
        with self.assertRaises(ValueError):
            tongue("保持英文，修正气溶胶拼写", {"target_language":"zh"}, {})

    def test_no_model(self):
        self.assertEqual(self.invoke()["status"], "partial")
        self.assertTrue(self.invoke(True, 2)["uncertainty"])
        self.assertEqual(len(list(self.out.iterdir())), 1)

    def test_flat_or_identical_pixels(self):
        self.invoke()
        for pixel in (12, None):
            self.marked.write_bytes(swatch(pixel))
            write(self.work/"readings.json",dict(digest=signature(self.marked),reads=self.reads))
            self.assertEqual(self.invoke(True, 2)["status"],"partial")
            self.assertFalse((self.out/"figure.png").exists())

    def test_forbidden_substitutions(self):
        self.fill()
        plan = json.loads((self.work/"budget.json").read_bytes())
        for token, bad in [("O₃","O3"),("CO₂","CO2"),("S-001","S-1"),("298 K",""),("n = 8",""),("μg/m³","ug/m3")]:
            self.reads[0]["observed_text"] = self.desired.replace(token, bad)
            with self.assertRaises(ValueError):
                match_rows(plan, dict(digest=signature(self.marked),reads=self.reads), self.marked)

    def test_stale_or_blind(self):
        self.fill()
        self.marked.write_bytes(swatch(22))
        self.invoke(True, 2)
        for key, i in [("observed_text",0), ("erased",1), ("source",0)]:
            saved = self.reads[i].pop(key)
            write(self.work/"readings.json", dict(digest=signature(self.marked),reads=self.reads))
            self.invoke(True, 2)
            self.reads[i][key] = saved

    def test_language(self):
        self.assertEqual(tongue("不要翻译成中文，只修拼写", {}, {}), "keep")
        self.assertEqual(tongue("保留英文，不翻译成中文", {}, {}), "keep")
        self.assertEqual(tongue("不允许输出中文，修正英文原图", {}, {}), "keep")
        self.assertEqual(tongue("请翻译成中文", {}, {}), "zh")
        with self.assertRaises(ValueError):
            locked(dict(key="a",text="Ozone",swap=[["Ozone","臭氧"]],width=20), "keep", {"Ozone":"臭氧"}, "")
        out = locked(dict(key="a",text="Ozone",swap=[["Ozone","Ozone 臭氧"]],width=20), "both", {"Ozone":"Ozone 臭氧"}, "")
        self.assertEqual(out["wanted"], "Ozone 臭氧")

    def test_atomic_conditions_and_explicit_erasure(self):
        with self.assertRaises(ValueError):
            locked(dict(key="s",text="North Station 007 at 298 K",erase=True),"keep",{},"只改拼写，严禁删除")
        for a,b in [("Nonurban","urban"),("upwind","wind"),("O₃ < 7 ppb","O₃ 7 ppb")]:
            with self.assertRaises(ValueError):
                locked(dict(key="s",text=a,swap=[[a,b]],width=30),"keep",{} if "<" not in a else {a:b},"只改拼写")
        title = wrap_line("Ozone mean 298 ± 2 K record",17)
        self.assertTrue(any("298 ± 2 K" in s for s in title))
        self.assertTrue(any("23 μg m⁻³" in s for s in wrap_line("PM2.5 23 μg m⁻³ cloud",15)))
        self.fill()
        self.reads[0]["observed_text"] = self.desired.replace("298 K","298\nK")
        write(self.work/"readings.json",dict(digest=signature(self.marked),reads=self.reads))
        self.assertIn("断行",str(self.invoke(True,2)["uncertainty"]))

    def test_contract_file_forms(self):
        write(self.inbox/"case.json",dict(case_id="dust-001",output_contract={
            "required_keys":["all_present","figure"],"required_files":[{"path":"/app/output/figure.png"},"/app/output/result.json"]}))
        self.fill()
        self.assertTrue(self.invoke(True)["all_present"])

    def test_authorized_glyph_only(self):
        entry = dict(key="a", text="S-001 CO2", swap=[["CO2","CO₂"]], width=16)
        self.assertEqual(locked(entry, "keep", {}, "将 CO2 修正为 CO₂")["wanted"], "S-001 CO₂")
        entry["swap"] = [["S-001","T-001"]]
        with self.assertRaises(ValueError):
            locked(entry, "keep", {}, "S-001、T-001 站点名保持不变")
        with self.assertRaises(ValueError):
            locked(dict(key="a", text="North Station", swap=[["North Station","Station"]], width=20),
                   "keep", {}, "保留 North Station，修正拼写")

    def test_width_and_qualifiers(self):
        lines = wrap_line("Aerosol lidar signal at 298 K", 17)
        self.assertEqual(len(lines), 2)
        self.assertIn("298 K", lines[1])
        with self.assertRaises(ValueError):
            wrap_line("PM2.5", 3)
        with self.assertRaises(ValueError):
            locked(dict(key="a",text="Aerosol 298 K",swap=[["Aerosol 298 K","Aerosol"]],width=20),
                   "keep", {"Aerosol 298 K":"Aerosol"}, "")


if __name__ == "__main__":
    unittest.main()
