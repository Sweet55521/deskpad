import sys; sys.dont_write_bytecode = True
import io, json, struct, subprocess, unittest, zlib
from pathlib import Path
from contextlib import ExitStack

S = Path(__file__).resolve().parents[1]/"scripts"
sys.path.insert(0, str(S))
from label_budget import locked, signature, tongue, wrap_line, write, png_data
from reading_gate import match_rows
from flight_io import air_space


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
            if 16 <= y < 32 and 16 <= x < 48:
                pixel = (180,25,60) if edit else (30,40,50)
            elif 19 <= y < 29 and 83 <= x < 109:
                pixel = (220,230,240) if edit and edit!="west" else (30,40,50)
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
            if 16 <= y < 32 and 16 <= x < 48:
                rgb = (180,25,60) if edited else (30,40,50)
            if not edited and 19 <= y < 29 and 83 <= x < 109:
                rgb = (30,40,50)
            grid.extend(((255,255,255) if edited else (0,5,12)) if clear else rgb)
            if not edited:
                grid.append(0 if clear else 255)
    return png(w,h,2 if edited else 6,grid)


class Labels(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = stack.enter_context(air_space())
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
        self.reads = [dict(key="gas",source="VLM:sample A",observed_text=self.desired),
                      dict(key="fog",source="人工:右上复核",erased=True)]

    def invoke(self, gate=False, code=0):
        command = S/("reading_gate.py" if gate else "label_budget.py")
        r = subprocess.run([sys.executable, "-B", command, self.job, self.inbox, self.out], capture_output=True)
        result = json.loads((self.out/"result.json").read_bytes())
        self.assertEqual(r.returncode, code, (result, r.stderr))
        return result

    def fill(self, candidate=None):
        self.invoke()
        self.marked.write_bytes(candidate or swatch(36))
        from reading_gate import microscope
        from label_budget import read_image
        source = self.inbox/json.loads(self.job.read_bytes())["image"]
        microscope(read_image(source),self.marked,json.loads((self.work/"budget.json").read_bytes()),self.work)
        self.assertTrue((self.work/"zoom.json").is_file())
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
        self.assertFalse(self.out.exists() and list(self.out.iterdir()))
        packet = self.auto()
        self.assertEqual(packet["status"],"completed")
        added = '<s:tspan x="30" dy="1.2em" font-size="85%">臭氧</s:tspan>'.encode()
        self.assertEqual((self.out/"edited.svg").read_bytes(),raw.replace(b"</s:text>",added+b"</s:text>",1))
        self.assertEqual(self.svg.read_bytes(),raw)
        self.assertEqual(set(p.name for p in self.out.iterdir()),{"edited.svg","labels.json"})
        check = json.loads((self.out/"labels.json").read_bytes())
        self.assertEqual(check["label_checks"],packet["label_checks"])
        self.assertEqual(packet["label_checks"][0]["observed_text"],"Ozone臭氧")
        self.assertEqual(packet["label_checks"][0]["status"],"passed")
        self.assertEqual(packet["label_checks"][0]["verification_basis"],"svg_xml")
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
        self.assertEqual(receipt["status"],"needs_review")
        self.assertIn("冲突",str(receipt["uncertainty"]))
        self.assertFalse((self.out/"edited.svg").exists())
        self.assertTrue((self.work/"label_checks.json").is_file())

    def test_corrupt_svg_records_degradation(self):
        self.vector_case()
        self.svg.write_bytes(b"<svg><text>invalid")
        report = self.auto("inspect")
        self.assertEqual(report["recommended_channel"],"D")
        self.assertTrue(report["uncertainty"])
        self.assertFalse(self.out.exists() and list(self.out.iterdir()))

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
        self.assertNotIn("UNVERIFIABLE_BITMAP_OCR",str(data))
        self.assertIn("[WARN] UNVERIFIABLE_BITMAP_OCR",(self.work/"audit_report.json").read_text("utf-8"))
        self.assertNotIn("observed_text",data["label_checks"][0])
        self.assertNotIn("erased",data["label_checks"][1])
        self.assertEqual(data["digest"],signature(self.out/"sky.png"))
        self.assertEqual(data["candidate_sha256"],signature(self.marked))
        self.assertFalse((self.out/"result.json").exists())
        write(self.work/"readings.json",dict(digest=signature(self.marked),reads=self.reads))
        self.assertIn("3×",str(self.auto(code=2)["uncertainty"]))
        self.assertEqual(data["digest"],signature(self.out/"sky.png"))
        self.assertEqual(data["candidate_sha256"],signature(self.marked))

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
        write(self.inbox/"case.json",dict(case_id="fallback",image_edit=False,text_only=True,
            labels=[dict(text="Aersol",target="Aerosol",region=[13,13,65,40])],output_contract={"required":["renderer"]}))
        if Image is None:
            self.assertEqual(self.auto(code=2)["channel"],"D")
            return
        packet = self.auto()
        self.assertEqual(packet["renderer"],"Pillow_fallback")
        self.assertEqual(packet["status"],"completed")
        self.assertTrue(packet["all_verified"])
        self.assertEqual(packet["verified_count"],packet["total_labels"])
        self.assertEqual(self.auto()["channel"],"P")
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
        report = self.auto("inspect")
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
        self.marked.write_bytes(swatch(36))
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
                first = subprocess.run(cmd+["--text-only"],capture_output=True)
                self.assertEqual(first.returncode,0,first.stderr)
                early = json.loads((self.work/"result.json").read_bytes())
                self.assertEqual(early["status"],"completed")
                self.assertFalse(early["visual_verified"])
                self.assertNotIn("UNVERIFIABLE_BITMAP_OCR",str(early))
                self.assertIn("[WARN] UNVERIFIABLE_BITMAP_OCR",(self.work/"audit_report.json").read_text("utf-8"))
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
        self.assertEqual({p.name for p in self.out.iterdir()}, {"figure.png","labels_check.json","result.json"})
        proof = json.loads((self.out/"labels_check.json").read_bytes())
        self.assertTrue(proof["all_verified"] and proof["visual_verified"])
        self.assertEqual(proof["verified_count"],2)
        for row,read in zip(proof["labels"],self.reads):
            self.assertEqual({key:row[key] for key in read},read)
            self.assertEqual(row["status"],"passed")
            self.assertEqual(row["verification_basis"],"pixel_reading")
        self.assertEqual(proof["pixel_audit"],data["outside_audit"])

    def test_zoom_and_non_target_boundary(self):
        self.fill()
        samples = []
        self.assertEqual(png_data(self.work/"read-1-3x.png", samples)[0], [6,3])
        self.assertEqual(samples,[bytes([36]*3+[90]*3)]*3)
        self.marked.write_bytes(swatch(36,0))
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
        spec = json.loads(self.job.read_bytes())
        spec["composite"] = True
        write(self.job,spec)
        self.fill(profile("noise"))
        data = self.invoke(True)
        self.assertEqual(data["status"],"completed")
        self.assertTrue(data["all_present"])
        self.assertEqual(data["uncertainty"],[])
        self.assertEqual(data["outside_audit"]["mae"],3)
        self.assertGreaterEqual(data["outside_audit"]["grid_corr"],.88)
        self.assertGreaterEqual(data["outside_audit"]["color_cos"],.95)
        self.assertIn("重编码",str(data["warnings"]))
        from label_budget import read_image
        final,src,new = [read_image(p)[0] for p in (self.out/"figure.png",self.inbox/"air.png",self.marked)]
        self.assertEqual(final.crop([0,64,128,128]).tobytes(),src.crop([0,64,128,128]).tobytes())
        self.assertEqual(data["pixel_audit"]["patches"],[[6,6,58,42],[73,9,119,39]])
        for rect in ([16,16,48,32],[83,19,109,29]):
            self.assertEqual(final.crop(rect).tobytes(),new.crop(rect).tobytes())

    def test_rgba_to_rgb_scaled_curve_is_warning_only(self):
        self.prepare_rgb()
        spec = json.loads(self.job.read_bytes())
        spec["composite"] = True
        write(self.job,spec)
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
        self.assertEqual(png_data(self.out/"figure.png")[0],[128,128])
        self.assertEqual(json.loads((self.work/"zoom.json").read_bytes())["delivery_sha256"],data["digest"])
        self.assertTrue(data["pixel_audit"]["composited"])
        zoom = json.loads((self.work/"zoom.json").read_bytes())["windows"]["gas"]
        self.assertEqual(zoom["region"],[16,16,48,32])
        self.assertEqual(png_data(self.work/zoom["file"])[0],[96,48])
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
                spec["composite"] = True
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
                    core = (19,19,44,28)
                    self.assertEqual(src.convert("RGB").crop(core).tobytes(),out.crop(core).tobytes())
                    with Image.open(self.inbox/filename) as base:
                        self.assertEqual(base.convert("RGB").crop((0,85,128,128)).tobytes(),out.crop((0,85,128,128)).tobytes())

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

    def test_delivery_digest_and_verbatim_evidence(self):
        self.prepare_rgb()
        spec = json.loads(self.job.read_bytes())
        write(self.job,dict(spec,composite=True))
        self.fill(profile("noise"))
        plan = json.loads((self.work/"budget.json").read_bytes())
        final = self.work/"delivery.png"
        links = json.loads((self.work/"zoom.json").read_bytes())["windows"]
        stale = dict(digest=signature(self.marked),reads=self.reads)
        self.assertNotEqual(stale["digest"],signature(final))
        with self.assertRaisesRegex(ValueError,"交付图"):
            match_rows(plan,stale,self.marked,final)
        for proof in (dict(stale,delivery_sha256=signature(final)),dict(stale,digest=signature(final))):
            self.assertEqual(match_rows(plan,proof,self.marked,final,links),self.reads)
        self.assertEqual(match_rows(plan,stale,self.marked,final,links),self.reads)
        for bad in (dict(erased=False),dict(erased=True,observed_text="Old fog threshold")):
            reads = [self.reads[0],dict(self.reads[1],**bad)]
            with self.assertRaisesRegex(ValueError,"擦净 fog"):
                match_rows(plan,dict(stale,reads=reads),self.marked,final,links)
        plan["checks"][0].update(retain_only=True,prior=self.desired)
        self.reads[0]["observed_text"] = self.desired.replace("298 K","298K")
        with self.assertRaisesRegex(ValueError,"码位不符 gas"):
            match_rows(plan,stale,self.marked,final,links)

    def test_stale_or_blind(self):
        self.fill()
        self.marked.write_bytes(swatch(22))
        self.invoke(True, 2)
        for key, i in [("observed_text",0), ("erased",1), ("source",0)]:
            saved = self.reads[i].pop(key)
            write(self.work/"readings.json", dict(digest=signature(self.marked),reads=self.reads))
            self.invoke(True, 2)
            self.reads[i][key] = saved

    def test_scenario_thresholds_only_warn_above_hard_floor(self):
        from label_budget import read_image
        from reading_gate import background
        def stripe(n,channel):
            lines = []
            for y in range(10):
                row = bytearray([0])
                for x in range(20):
                    v = 220 if (x%2) ^ (20*y+x<n) else 20
                    row.extend([v if i==channel else 10 for i in range(3)])
                lines.append(row)
            return png(20,10,2,b"".join(lines))
        src = self.inbox/"air.png"
        src.write_bytes(stripe(0,0))
        self.marked.write_bytes(stripe(18,0))
        old,new = (read_image(p)[0] for p in (src,self.marked))
        for scenario,limits in (("glossary_translate",(.78,.85)),("long_title_remove",(.84,.90)),
                                ("formula",(.88,.92)),("correction",(.88,.92))):
            audit = background(old,new,[],scenario)
            self.assertAlmostEqual(audit["grid_corr"],.82)
            self.assertEqual((audit["grid_corr_min"],audit["color_cos_min"]),limits)
            self.assertEqual(audit["within_target"],scenario=="glossary_translate")
        self.marked.write_bytes(stripe(0,1))
        write(self.inbox/"case.json",dict(case_id="chroma",terms={"Aersol":"Aerosol"},scenario="correction"))
        data = self.auto(code=2)
        self.assertLess(data["pixel_audit"]["color_cos"],.85)
        self.assertIn("低于建议值",str(data["warnings"]))
        self.assertIn("边缘",str(data["warnings"]))
        self.assertEqual(data["status"],"needs_review")
        self.assertFalse(data["visual_verified"])
        self.assertFalse(data["pixel_audit"]["composited"])
        self.assertEqual(data["digest"],signature(self.marked))

    def test_exterior_cluster_thresholds_and_banner_grid(self):
        from reading_gate import Image, _drift, background, audit_only
        if Image is None:
            self.skipTest("Pillow pixel controls")
        old = Image.new("RGB",(400,100),"white")
        old.paste((29,74,109),(0,70,400,90))
        self.assertEqual(background(old,old,[])["grid"],[96,24])
        old.save(self.inbox/"air.png")
        old.resize((412,100)).save(self.marked)
        audit = audit_only(self.inbox/"air.png",self.marked,self.work)
        self.assertIn("2%",str(audit["warnings"]))
        for strict,minimum,delta in ((True,16,13),(False,24,46)):
            changed = old.copy()
            for i in range(minimum):
                x = 20+i if strict else 20+2*i
                changed.putpixel((x,20+i),(255-delta,255,255))
                if i==minimum-2:
                    self.assertIsNone(_drift(old,changed,[],strict))
            self.assertEqual(_drift(old,changed,[],strict)["pixels"],minimum)
            self.assertIsNone(_drift(old,changed,[(22,22,80,60)],strict))

    def test_exact_patch_cutoff_and_feather(self):
        from label_budget import read_image
        from reading_gate import compose
        src = self.inbox/"air.png"
        def field(n):
            # The +3 background drift should vanish. Leave a small residual
            # at x=53 to exercise the half-weight pixel of the feather.
            row = b"\0"+bytes([170])*n+bytes([103])*(53-n)+bytes([111])+bytes([103])*46
            return png(100,30,0,row*30)
        src.write_bytes(png(100,30,0,(b"\0"+bytes([100])*99+b"\x65")*30))
        old = read_image(src)[0]
        for n in (45,46):
            self.marked.write_bytes(field(n))
            audit = {"scenario":"formula"}
            result = compose(old,read_image(self.marked)[0],dict(channel="G",checks=[]),audit,[])
            self.assertEqual(audit["changed_fraction"],n/100)
            self.assertEqual(audit["composited"],n==45)
            if n==45:
                self.assertEqual(audit["patches"],[[0,0,55,30]])
                self.assertEqual(result.crop([20,10,21,11]).tobytes(),bytes([167])*3)
                self.assertEqual(result.crop([53,10,54,11]).tobytes()[0],104)
                self.assertEqual(result.crop([54,10,55,11]).tobytes()[0],100)
                self.assertEqual(result.crop([55,10,56,11]).tobytes()[0],100)
                self.assertEqual(audit["outside_changed_pixels"],0)
                self.assertEqual(result.crop([80,10,81,11]).tobytes(),bytes([100])*3)
            else:
                self.assertIsNone(result)

    def test_shifted_local_restore_matches_each_patch_tone(self):
        from unittest.mock import patch
        from label_budget import Image, RGBRows
        from reading_gate import compose
        w,h = 180,96
        checks = [dict(region=[x-12,26,x+28,68]) for x in (36,126)]

        def frame(edited,dx=0,dy=0):
            rows = []
            for j in range(h):
                y = min(h-1,max(0,j-dy))
                row = bytearray()
                for i in range(w):
                    x = min(w-1,max(0,i-dx))
                    rgb = (62,92,123) if x%37<3 or y%29<2 else (210,218,231)
                    if 40<=y<54 and (36<=x<52 or 126<=x<142):
                        rgb = (145,42,66) if edited else (18,27,35)
                    if dx or dy:
                        drift = (6,-4,3) if x<w//2 else (-5,7,-2)
                        rgb = tuple(v+d for v,d in zip(rgb,drift))
                    row.extend(rgb)
                rows.append(bytes(row))
            return rows

        original,expected = frame(False),b"".join(frame(True))
        for backend,dx,dy in ((Image,3,-2),(None,-4,4)):
            with self.subTest(dx=dx,dy=dy),patch("reading_gate.Image",backend):
                def image(rows):
                    return backend.frombytes("RGB",(w,h),b"".join(rows)) if backend else RGBRows(rows)
                audit = dict(scenario="correction")
                result = compose(image(original),image(frame(True,dx,dy)),
                                 dict(channel="G",checks=checks),audit,[])
                self.assertTrue(audit["composited"])
                self.assertEqual(audit["outside_changed_pixels"],0)
                # Both labels and every pixel of the intervening grid must agree.
                self.assertEqual(result.tobytes(),expected)

    def test_inspect_redacted_tools_and_atomic_science_budget(self):
        rules = {"family":"Noto Sans","min_pt":12}
        contract = {"required_fields":["figure"],"allowed_files":["figure.png","result.json"]}
        labels = [dict(label_id="co2",source_text="Aersol CO_2 298 K p<0.05",
                       target_text="Aerosol CO_2 298 K p<0.05",width=15,leader=True),
                  dict(label_id="unit",source_text=r"\mu g cm^{-2}",target_text="µ g cm⁻²")]
        (self.inbox/"resources.yaml").write_bytes(b"tools: [image_gen]\nvision: false\napi_key: private-key\n")
        write(self.inbox/"case.json",dict(case_id="sky",image_edit=False,font_rules=rules,labels=labels,
                                          target_language="en",output_contract=contract))
        report = self.auto("inspect")
        self.assertEqual(report["output_contract"],contract)
        self.assertEqual(report["recommended_channel"],"G")
        self.assertTrue(report["agent_tool_override_hint"] and report["resources"]["EDIT"])
        self.assertFalse(report["resources"]["VISION"])
        self.assertNotIn("private-key",str(report))
        self.assertEqual(report["font_rules"],rules)
        a,b = report["pre_budget"]
        self.assertEqual(a["layout_tier"],"wrap")
        self.assertEqual(a["latex_to_unicode_hints"],{"CO_2":"CO₂"})
        self.assertEqual(b["latex_to_unicode_hints"],{r"\mu":"µ","cm^{-2}":"cm⁻²"})
        for token in ("298 K","p<0.05","CO_2"):
            self.assertIn(token,a["atomic_wrapped_text"])
        batch = json.loads((self.work/"edit_request.txt").read_bytes())
        self.assertEqual(batch["labels"][0]["atomic_wrapped_text"],a["atomic_wrapped_text"])
        self.assertEqual(batch["labels"][1]["target_text"],"µ g cm⁻²")
        self.assertEqual(batch["font_rules"],rules)
        self.assertFalse(self.out.exists() and list(self.out.iterdir()))

    def test_native_output_direct_path_semantic_count_and_idempotence(self):
        self.prepare_rgb()
        labels = json.loads(self.job.read_bytes())["labels"]
        spec = {"figure":dict(type="path",required=True,value="plots/sky.png"),
                "labels_check":dict(type="path",required=True,value="check.json")}
        write(self.inbox/"case.json",dict(case_id="emission",labels=labels,output_contract=spec))
        self.auto("inspect")
        path = self.out/"plots/sky.png"
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(profile("noise"))
        original = signature(path)
        for _ in range(2):
            packet = self.auto(code=2)
            self.assertEqual((packet["channel"],packet["status"]),("G","needs_review"))
            self.assertEqual(packet["candidate_sha256"],original)
            self.assertEqual(packet["digest"],signature(path))
            proof = json.loads((self.out/"check.json").read_bytes())
            self.assertFalse(proof["all_verified"] or proof["visual_verified"])
            self.assertEqual(proof["verified_count"],0)
            for row,wanted in zip(proof["labels"],(self.desired,"")):
                self.assertEqual(row["status"],"unverified")
                self.assertIsNone(row["actual_text"])
                self.assertEqual(row["sent_text"],wanted)
                self.assertEqual(row["verification_basis"],"edit_request")
                self.assertNotIn("observed_text",row)

    def test_agent_supplied_actual_text_is_checked_before_writing(self):
        self.prepare_rgb()
        labels = json.loads(self.job.read_bytes())["labels"]
        write(self.inbox/"case.json",dict(case_id="ozone",labels=labels))
        self.auto("inspect")
        self.marked.write_bytes(profile("noise"))
        path = self.out/"labels_check.json"
        self.out.mkdir(exist_ok=True)
        gas = dict(label_id="gas",source_text=self.src,expected_text=self.desired,actual_text="Aerosol")
        fog = dict(label_id="fog",source_text="Old fog threshold",expected_text="",actual_text="")
        doc = dict(case_id="ozone",target_language="keep",labels=[gas,fog])
        write(path,doc)
        self.assertIn("actual_text",str(self.auto(code=2)["uncertainty"]))
        self.assertEqual(json.loads(path.read_bytes()),doc)
        gas["actual_text"] = self.desired.replace("μ","µ")
        write(path,doc)
        self.assertIn("actual_text",str(self.auto(code=2)["uncertainty"]))
        gas["actual_text"] = self.desired.replace("298 K","298\nK")
        write(path,doc)
        self.assertEqual(self.auto(code=2)["status"],"needs_review")
        check = json.loads(path.read_bytes())["labels"][0]
        self.assertIsNone(check["actual_text"])
        self.assertEqual(check["sent_text"],self.desired)
        self.assertNotIn("observed_text",check)
        fog["actual_text"] = "Old fog threshold"
        write(path,doc)
        self.assertIn("fog",str(self.auto(code=2)["uncertainty"]))

    def test_changed_prompt_cannot_sign_for_original_terms(self):
        self.prepare_rgb()
        write(self.inbox/"case.json",dict(case_id="ozone",labels=json.loads(self.job.read_bytes())["labels"]))
        self.auto("inspect")
        batch = self.work/"edit_request.txt"
        bad = json.loads(batch.read_bytes())
        bad["labels"][0]["target_text"] = "Aerosol"
        write(batch,bad)
        self.marked.write_bytes(profile("noise"))
        for _ in range(2):
            packet = self.auto(code=2)
            self.assertEqual(packet["status"],"needs_review")
            self.assertIn("清单",str(packet["uncertainty"]))
            self.assertIn("[ERROR]",(self.work/"audit_report.json").read_text("utf-8"))
            self.assertFalse((self.out/"labels_check.json").exists())

    def test_scientific_fold_respects_case_exponents_and_qualifiers(self):
        from label_budget import equivalence
        self.assertEqual(equivalence("速率：（CO₂，3 µg/m³）\r\n23 ℃"),equivalence("速率：（CO₂，3\tµg/m³）23℃"))
        for a,b in [("1 mW","1 MW"),("CO₂","CO2"),("cm⁻²","cm-2"),("µ","μ"),("−","-"),
                    ("′","'"),("×","x"),("℃","°C"),("：",":"),("，",","),("（）","()"),("a\u200bb","ab")]:
            self.assertNotEqual(equivalence(a),equivalence(b))
        for a,b in [("Upwind ozone only","Ozone"),("Aersol 1 mW","Aerosol 1 MW")]:
            with self.assertRaises(ValueError):
                locked(dict(key="a",text=a,swap=[[a,b]],width=40),"en",{a:b},"")

    def test_resources_edit_and_vision_are_separate(self):
        from label_budget import context,scenario_for
        path = self.inbox/"environment/resources.yaml"
        path.parent.mkdir()
        for payload,text,no_model in ((b"tools: [EDIT]\n",True,False),
                (b"tools:\n  - EDIT\n  - VISION\n",False,False),
                (b"EDIT:\n  enabled: true\nVISION:\n  enabled: false\n",True,False),
                (b"EDIT: false\nVISION: true\n",False,True)):
            path.write_bytes(payload)
            self.assertEqual(context(self.inbox,{})[1:],(text,no_model))
        self.assertEqual(scenario_for({},{},"按词表翻译整图"),"glossary_translate")
        self.assertEqual(scenario_for({},{},"长标题换行并删除阈值"),"long_title_remove")
        self.assertEqual(scenario_for({},{},"仅修复公式上下标"),"formula")

    def test_nested_paths_atomic_mapping_and_reverification(self):
        self.prepare_rgb()
        self.marked.write_bytes(profile("noise"))
        labels = json.loads(self.job.read_bytes())["labels"]
        paths = {"figure":"plots/ozone.png","labels_check":"trace/check.json"}
        spec = {k:dict(type="path",required=True,value="/app/output/"+v) for k,v in paths.items()}
        values = dict(summary="复核",level=0,tags=["CO₂"],counts={"n":2},manual=False)
        spec.update(required=list(values),properties={"level":{"type":"integer"},"optional":{"type":"string"}})
        write(self.inbox/"case.json",dict(case_id="ozone",labels=labels,output_contract=spec))
        preview = subprocess.run([sys.executable,"-B",S/"reading_gate.py","--auto","--preview-only",
                                  "--input",self.inbox,"--work",self.work,"--output",self.out],capture_output=True)
        self.assertEqual(preview.returncode,0,preview.stderr)
        manifest = json.loads((self.work/"readings.template.json").read_bytes())
        for row,read in zip(manifest["reads"],self.reads):
            row.update(read)
        write(self.work/"readings.json",manifest)
        partial = self.auto(code=2)
        self.assertEqual(set(partial["output_contract_check"]["needs_agent_mapping"]),set(values))
        self.assertEqual(partial["sources"]["air.png"],signature(self.inbox/"air.png"))
        f = self.work/"values.json"
        cmd = [sys.executable,"-B",S/"reading_gate.py","--input",self.inbox,"--work",self.work,
               "--output",self.out,"--finalize-values",f]
        receipt = self.out/"result.json"
        before = receipt.read_bytes()
        for invalid in ({"visual_verified":True},{"level":False}):
            write(f,invalid)
            self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,2)
            self.assertEqual(receipt.read_bytes(),before)
        write(f,values)
        for _ in range(2):
            run = subprocess.run(cmd,capture_output=True)
            self.assertEqual(run.returncode,0,run.stderr)
            packet = json.loads(receipt.read_bytes())
            self.assertEqual(packet["status"],"completed")
            self.assertTrue(packet["contract_valid"])
            self.assertEqual(packet["output_contract_check"]["needs_agent_mapping"],[])
            self.assertEqual({k:packet[k] for k in values},values)
            self.assertEqual(set(packet["artifacts"]),set(paths.values()))
            self.assertEqual(packet["uncertainty"],[])
            self.assertTrue(packet["visual_verified"])
        check = json.loads((self.out/paths["labels_check"]).read_bytes())
        self.assertEqual(set(check),{"case_id","scenario","target_language","all_verified","visual_verified",
                                     "total_labels","verified_count","pixel_audit","blocking_defects","labels"})
        self.assertEqual(check["verified_count"],len(check["labels"]))
        self.assertTrue(check["all_verified"])
        self.assertTrue(check["visual_verified"])
        self.assertEqual(check["labels"][1]["actual_text"],"")
        self.assertEqual({p.relative_to(self.out).as_posix() for p in self.out.rglob("*") if p.is_file()},
                         {*paths.values(),"result.json"})

    def test_stdlib_local_patch_without_pillow(self):
        self.prepare_rgb()
        self.marked.write_bytes(profile("noise"))
        labels = json.loads(self.job.read_bytes())["labels"]
        write(self.inbox/"case.json",dict(case_id="offline",labels=labels))
        run = subprocess.run([sys.executable,"-B","-S",S/"reading_gate.py","--auto","--composite","--text-only","--input",
                              self.inbox,"--work",self.work,"--output",self.out],capture_output=True)
        self.assertEqual(run.returncode,0,run.stderr)
        samples,old,new = [],[],[]
        png_data(self.out/"figure.png",samples)
        png_data(self.inbox/"air.png",old)
        png_data(self.marked,new)
        self.assertEqual(samples[64:],old[64:])
        self.assertEqual(samples[20][48:144],new[20][48:144])

    def compile_plan(self,doc):
        write(self.job,doc)
        run = subprocess.run([sys.executable,"-B",S/"label_budget.py","compile","--plan",self.job,
                              "--input",self.inbox,"--work",self.work,"--output",self.out],capture_output=True)
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertTrue((self.work/"budget.json").is_file())
        return json.loads((self.work/"edit_request.txt").read_bytes())

    def test_exact_science_codepoints_and_preview_before_signing(self):
        (self.inbox/"air.png").write_bytes(profile())
        self.marked.write_bytes(profile("west"))
        target = "Aerosol −2 ℃ 3 µg/m³ 30′ × 4"
        batch = self.compile_plan(dict(image="air.png",labels=[
            dict(id="gas",source_text=target.replace("Aerosol","Aersol"),target_text=target,box=[16,16,48,32])]))
        self.assertEqual(batch["labels"][0]["target_text"],target)
        self.assertEqual(batch["labels"][0]["atomic_wrapped_text"],target)
        args = [sys.executable,"-B",S/"reading_gate.py","--input",self.inbox,"--work",self.work,
                "--output",self.out,"--plan",self.job,"--candidate",self.marked]
        write(self.work/"readings.json",{"digest":"obsolete"})
        preview = subprocess.run(args+["--preview-only"],capture_output=True)
        self.assertEqual(preview.returncode,0,preview.stderr)
        self.assertFalse(self.out.exists())
        zoom = json.loads((self.work/"zoom.json").read_bytes())
        window = zoom["windows"]["gas"]
        self.assertTrue((self.work/window["strip"]).is_file())
        self.assertEqual(window["zoom_sha256"],signature(self.work/window["file"]))
        row = dict(key="gas",source="VLM:测试切片",zoom_sha256=window["zoom_sha256"])
        witness = dict(digest=zoom["digest"],reads=[row])
        budget = json.loads((self.work/"budget.json").read_bytes())
        for original,wrong in [("µ","μ"),("−","-"),("′","'"),("×","x"),("℃","°C")]:
            row["observed_text"] = target.replace(original,wrong)
            with self.subTest(original=original),self.assertRaisesRegex(ValueError,"码位"):
                match_rows(budget,witness,self.marked,self.marked,zoom["windows"])
        row["observed_text"] = target.replace("3 µ","3\nµ")
        write(self.work/"readings.json",witness)
        final = subprocess.run(args,capture_output=True)
        self.assertEqual(final.returncode,0,final.stderr)
        receipt = json.loads((self.out/"result.json").read_bytes())
        self.assertTrue(receipt["visual_verified"])
        self.assertEqual(receipt["digest"],zoom["delivery_sha256"])
        self.assertEqual(receipt["label_checks"][0]["actual_text"],row["observed_text"])

    def test_task_only_met_01_inspect_compile_candidate_and_auto(self):
        self.job.unlink()
        (self.inbox/"air.png").unlink()
        (self.inbox/"original.png").write_bytes(profile())
        write(self.inbox/"case.json",dict(case_id="MET-01",output_contract={"required_files":["figure.png","labels_check.json"]}))
        (self.inbox/"task.md").write_bytes("保留英文。左面板 A 的 Aersol 改为 Aerosol，同词其他箭头保持原样。".encode())
        self.assertEqual(len(list(self.inbox.iterdir())),3)
        report = self.auto("inspect")
        self.assertEqual(report["case_id"],"MET-01")
        self.assertEqual(report["figure_size"],[128,128])
        self.assertFalse(report["wide_banner"])
        self.assertTrue(report["needs_manual_plan"])
        self.assertIn("Aersol",report["task_excerpt"])
        self.assertFalse(self.out.exists())
        plan = json.loads((self.work/"ink.starter.json").read_bytes())
        item = plan["labels"][0]
        self.assertTrue({"id","panel_anchor","source_text","target_text","delete","box","not_in_figure"}<=item.keys())
        item.update(id="left",source_text="Aersol",target_text="Aerosol",box=[16,16,48,32],panel_anchor="A 左图箭头")
        plan["composite"] = True
        batch = self.compile_plan(plan)
        self.assertFalse(self.out.exists())
        self.assertEqual(batch["labels"][0]["panel_anchor"],"A 左图箭头")
        self.assertTrue(batch["labels"][0]["keep_others"])
        saved = self.job.read_bytes()
        self.marked.write_bytes(profile("noise"))
        call = [sys.executable,"-B",S/"reading_gate.py","--input",self.inbox,"--work",self.work,"--output",
                self.out,"--plan",self.job,"--candidate",self.marked]
        self.out.mkdir()
        (self.out/"draft_zh.png").write_bytes(profile("noise"))
        result = subprocess.run(call,capture_output=True)
        self.assertEqual(result.returncode,2,result.stderr)
        self.assertEqual({p.name for p in self.out.iterdir()},{"figure.png","labels_check.json","result.json"})
        self.assertEqual(next(self.work.glob("drafts_*/draft_zh.png")).read_bytes(),self.marked.read_bytes())
        for packet in (json.loads((self.out/"result.json").read_bytes()),self.auto(code=2)):
            self.assertEqual(packet["status"],"needs_review")
            self.assertEqual(packet["outside_changed_pixels"],0)
            self.assertEqual(packet["verified_count"],0)
            self.assertFalse(packet["all_verified"] or packet["visual_verified"])
            self.assertNotIn("UNVERIFIABLE_BITMAP_OCR",str(packet))
        self.assertEqual(self.job.read_bytes(),saved)
        proof = json.loads((self.out/"labels_check.json").read_bytes())
        self.assertEqual(proof["labels"][0]["sent_text"],"Aerosol")
        self.assertIsNone(proof["labels"][0]["actual_text"])
        self.assertNotIn("UNVERIFIABLE_BITMAP_OCR",str(proof))
        self.assertEqual(png_data(next((self.work/"crops").glob("*.png")))[0],[288,48])
        from label_budget import read_image
        orig,done = [read_image(p)[0] for p in (self.inbox/"original.png",self.out/"figure.png")]
        self.assertEqual(done.crop([80,16,112,32]).tobytes(),orig.crop([80,16,112,32]).tobytes())

    def test_met_02_capability_glossary_and_protected_english(self):
        self.job.unlink()
        write(self.inbox/"case.json",dict(case_id="MET-02"))
        (self.inbox/"task.md").write_bytes("按清单处理，保留英文缩写。".encode())
        write(self.inbox/"capability_scope.json",{"requested_language_mode":"zh"})
        write(self.inbox/"terms.json",{
            "confirmed_translations":{"Cloud":"云","Rain":"降雨"},
            "keep_as_english":["ERA5","WMO"],
            "translations":[{"mapping":{"Fog":"雾"}},{"glossary_map":[["Ocean","海洋"]]}],
            "glossary":{"entries":[{"source":"Wind","target":"风"}],"preserve_english":["WMO","NOAA"]},
            "terms":{"labels":[{"en":"Land","zh":"陆地"}],"do_not_translate":[{"term":"NASA"}]},
            "protected_terms":{"terms":["UTC"]}
        })
        report = self.auto("inspect")
        self.assertFalse(report["needs_manual_plan"],report["uncertainty"])
        starter = json.loads((self.work/"ink.starter.json").read_bytes())
        batch = json.loads((self.work/"edit_request.txt").read_bytes())
        expected = {"Cloud":"云","Rain":"降雨","Fog":"雾","Ocean":"海洋","Wind":"风","Land":"陆地"}
        for doc in (report,starter,batch,self.compile_plan(starter)):
            self.assertEqual(doc["target_language"],"zh")
            self.assertEqual(doc["scenario"],"glossary_translate")
            self.assertEqual(doc["keep_as_english"],["ERA5","WMO","NOAA","NASA","UTC"])
            if "labels" in doc:
                self.assertEqual({r["source_text"]:r["target_text"] for r in doc["labels"]},expected)
            else:
                self.assertEqual({r["prior"]:r["wanted"] for r in doc["label_tasks"]},expected)
        self.assertIn("keep_as_english",batch["instruction"])

    def test_capability_language_aliases_and_conflicts(self):
        from label_budget import language_lock
        for name in ("requested_language_mode","language_mode","output_language","target_language","edition"):
            with self.subTest(field=name):
                self.assertEqual(language_lock("",{name:"zh"},{},{}),("zh",None))
                self.assertEqual(language_lock("",{name:"bilingual"},{},{}),("both",None))
                self.assertEqual(language_lock("",{name:"en-zh"},{},{}),("both","en-zh"))
                with self.assertRaisesRegex(ValueError,"冲突"):
                    language_lock("",{name:"keep"},{},{"target_language":"zh"})
        with self.assertRaisesRegex(ValueError,"冲突"):
            language_lock("",{"requested_language_mode":"zh","output_language":"en"},{},{})

    def test_confirmed_translation_threshold_and_scoped_bilingual_glossary(self):
        (self.inbox/"task.md").write_bytes(b"Use the supplied labels.")
        for n in (7,8):
            write(self.inbox/"terms.json",{"confirmed_translations":[
                {"source":f"Label {i}","target":f"Heading {i}"} for i in range(n)]})
            report = self.auto("inspect")
            self.assertEqual(report["scenario"],"correction" if n==7 else "glossary_translate")
        write(self.inbox/"capability_scope.json",{"requested_language_mode":"bilingual"})
        write(self.inbox/"terms.json",{"translations":[
            dict(source="Dust",target="沙尘",panel_anchor="left"),
            dict(source="Haze",target="霾",panel_anchor="right")]})
        report = self.auto("inspect")
        self.assertEqual(report["target_language"],"both")
        self.assertEqual(report["scenario"],"glossary_translate")
        self.assertEqual([row["lines"] for row in report["label_tasks"]],[["Dust","沙尘"],["Haze","霾"]])

    def test_protected_english_is_not_an_edit_and_cannot_be_removed(self):
        write(self.inbox/"capability_scope.json",{"requested_language_mode":"zh"})
        write(self.inbox/"terms.json",{"keep_as_english":["NOAA"]})
        report = self.auto("inspect")
        self.assertEqual(report["keep_as_english"],["NOAA"])
        self.assertEqual(report["label_tasks"],[])
        for file in ("ink.starter.json","edit_request.txt"):
            doc = json.loads((self.work/file).read_bytes())
            self.assertEqual(doc["keep_as_english"],["NOAA"])
            self.assertEqual(doc["labels"],[])
        write(self.inbox/"terms.json",{"keep_as_english":["NOAA"],"mapping":{"NOAA Cloud":"云"}})
        self.assertIn("NOAA",str(self.auto("inspect")["uncertainty"]))

    def test_met_02_redacted_resource_digest_keeps_pointers(self):
        env = self.inbox/"environment"
        env.mkdir()
        (env/"resources.yaml").write_bytes(
            b"tools:\n  - name: image_edit\n    endpoint: https://example.org/edit?token=private-query\n"
            b"    api_key_env: PLATFORM_API_KEY\n    token_var: localTokenVar\n"
            b"    credential_name: localName\n    token: ${PLATFORM_TOKEN}\n"
            b"    api_key: private-key\n    password: 12345678\n    secret: abc1234\n"
            b"    authorization: AUTH_HEADER\n    client_secret_env: mixedCaseKey\n"
            b"    auth: {type: bearer, value: private-credential}\n"
            b"    tokens: [literal-secret, ${ALT_TOKEN}, SECONDARY_KEY]\n")
        report = self.auto("inspect")
        digest = report["resources"]["digest"]
        for text in ("image_edit","https://example.org/edit","api_key_env","PLATFORM_API_KEY","localTokenVar",
                     "localName","${PLATFORM_TOKEN}","AUTH_HEADER","mixedCaseKey","abc1234",
                     "${ALT_TOKEN}","SECONDARY_KEY"):
            self.assertIn(text,digest)
        for secret in ("private-query","private-key","12345678","private-credential","literal-secret"):
            self.assertNotIn(secret,str(report))

    def test_empty_inspect_is_read_only_and_actionable(self):
        for f in self.inbox.iterdir():
            f.unlink()
        saved = self.job.read_bytes()
        report = self.auto("inspect")
        self.assertTrue(report["needs_manual_plan"])
        self.assertTrue(report["uncertainty"])
        self.assertIsNone(report["figure_size"])
        self.assertFalse(self.out.exists())
        self.assertEqual(self.job.read_bytes(),saved)
        self.assertEqual(json.loads((self.work/"ink.starter.json").read_bytes())["labels"][0]["source_text"],"")

    def test_unused_glossary_entry_is_not_an_edit(self):
        self.job.unlink()
        (self.inbox/"air.png").write_bytes(profile())
        self.marked.write_bytes(profile("noise"))
        write(self.inbox/"case.json",dict(case_id="glossary",target_language="zh",text_only=True))
        (self.inbox/"task.md").write_bytes("按词表翻译全图。".encode())
        write(self.inbox/"terms.json",{"terms":[dict(id="air",source="Ozone",target="臭氧"),
                                               dict(id="skip",source="Unused label",target="缺席词",not_in_figure=True)]})
        report = self.auto("inspect")
        self.assertFalse(report["needs_manual_plan"])
        draft = json.loads((self.work/"ink.starter.json").read_bytes())
        self.assertTrue(draft["labels"][1]["not_in_figure"])
        prompt = self.compile_plan(draft)
        self.assertNotIn("Unused label",str(prompt))
        self.assertIn("禁止新增",prompt["instruction"])
        packet = self.auto()
        self.assertEqual(packet["status"],"completed")
        self.assertEqual(packet["verified_count"],2)
        proof = json.loads((self.out/"labels_check.json").read_bytes())
        self.assertTrue(proof["all_verified"])
        item = proof["labels"][1]
        self.assertTrue(item["not_in_figure"])
        self.assertEqual((item["label_id"],item["status"],item["actual_text"]),("skip","passed",""))
        self.assertEqual(packet["digest"],signature(self.marked))

    def test_clean_plate_formula_with_approved_font(self):
        from label_budget import Image
        if Image is None:
            with self.assertRaises(ValueError):
                __import__("label_routes").pillow_edit(None,{},self.work/"out.png")
            return
        try:
            from PIL import ImageDraw
        except ImportError:
            return self.assertIsNone(Image)
        src = Image.new("RGB",(720,160),"white")
        draw = ImageDraw.Draw(src)
        draw.rectangle((0,110,719,139),fill="navy")
        draw.rectangle((36,29,208,56),fill="black")
        src.save(self.inbox/"air.png")
        plate = self.work/"clean.png"
        Image.new("RGB",src.size,"white").save(plate)
        desired = "CO₂ 10 µM cm⁻² (n = 6) p < 0.05"
        before = desired.replace("CO₂","CO2")
        (self.inbox/"task.md").write_bytes(("保持英文，修正公式 "+before+" → "+desired).encode())
        write(self.inbox/"font_rules.json",dict(approved_fonts=["Cambria","DejaVuSans.ttf"],max_px=28,min_px=12))
        plan = dict(image="air.png",labels=[dict(id="chem",source_text=before,target_text=desired,
                                                 box=[20,16,690,85],width=19)])
        batch = self.compile_plan(plan)
        lines = batch["labels"][0]["atomic_wrapped_text"]
        for token in ("CO₂","10 µM","cm⁻²","(n = 6)","p < 0.05"):
            self.assertIn(token,lines)
        packet = self.auto(flags=("--plan",self.job,"--clean",plate,"--text-only"))
        self.assertEqual((packet["channel"],packet["status"]),("G+P","completed"))
        self.assertTrue(packet["all_verified"])
        self.assertEqual(packet["verified_count"],packet["total_labels"])
        self.assertEqual(packet["outside_changed_pixels"],0)
        info = packet["typeset_audit"]["labels"][0]
        self.assertGreaterEqual(info["contrast"],4.5)
        self.assertGreater(info["ink_pixels"],0)
        self.assertLessEqual(info["size_px"],28)
        self.assertEqual(packet["label_checks"][0]["status"],"passed")
        with Image.open(self.out/"figure.png") as done:
            self.assertEqual(done.getpixel((30,120)),(0,0,128))
            self.assertNotEqual(done.crop((20,16,690,85)).getextrema()[0],(255,255))

    def test_anchor_and_explicit_bilingual_order(self):
        self.vector_case()
        self.svg.write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 60"><g id="west"><text x="5">Ozone</text></g><g id="east"><text x="120">Ozone</text></g></svg>')
        plan = dict(target_language="both",bilingual_order="zh-en",labels=[
            dict(id="changed",source_text="Ozone",target_text="臭氧",panel_anchor="east",keep_others=True)])
        write(self.job,plan)
        report = self.auto("inspect",flags=("--plan",self.job))
        self.assertEqual(report["label_tasks"][0]["lines"],["臭氧","Ozone"])
        packet = self.auto()
        self.assertEqual(packet["label_checks"][0]["actual_text"],"臭氧Ozone")
        self.assertIn(b'<g id="west"><text x="5">Ozone</text></g>',(self.out/"edited.svg").read_bytes())
        plan["bilingual_order"] = "en-zh"
        write(self.job,plan)
        self.assertEqual(self.auto("inspect",flags=("--plan",self.job))["label_tasks"][0]["lines"],["Ozone","臭氧"])

    def test_pale_cluster_minimum_and_delete_rim(self):
        from label_budget import RGBRows
        from reading_gate import clusters,compose,difference_mask
        w,h = 96,36
        def board(edit):
            image = []
            for y in range(h):
                row = bytearray([240]*(3*w))
                for x in range(w):
                    if 12<=y<15 and 8<=x<10:
                        v = 227 if edit else 240
                    elif 12<=y<15 and 34<=x<36:
                        v = 228 if edit else 240
                    elif y==14 and 62<=x<67:
                        v = 170 if edit else 240
                    else:
                        continue
                    row[3*x:3*x+3] = bytes([v])*3
                image.append(bytes(row))
            return RGBRows(image)
        from unittest.mock import patch
        with patch("reading_gate.Image",None):
            a,b = board(False),board(True)
            mask = difference_mask(a,b)
            self.assertEqual(clusters(mask,w,h,[]),[[0,2,20,25]])
            audit = dict(scenario="correction")
            restored = compose(a,b,dict(channel="G",checks=[]),audit,[])
            self.assertEqual(restored.crop([62,14,67,15]).tobytes(),bytes([240])*15)
            self.assertEqual(audit["outside_changed_pixels"],0)
        self.job.unlink()
        write(self.inbox/"case.json",dict(case_id="fog",labels=[dict(id="fog",source_text="Old fog threshold",
                                                              delete=True,box=[14,14,51,36])]))
        (self.inbox/"air.png").write_bytes(profile())
        def scan(y):
            return b"\x00"+b"".join(bytes([20,55,80]) if y<12 or y==72 else
                bytes([204,214,224]) if (16<=x<48 and y in (16,31)) else
                bytes([30,40,50]) if (83<=x<109 and 19<=y<29) else bytes([220,230,240]) for x in range(128))
        self.marked.write_bytes(png(128,128,2,b"".join(scan(y) for y in range(128))))
        packet = self.auto(flags=("--composite","--text-only"))
        self.assertEqual(packet["status"],"completed")
        self.assertEqual(packet["label_checks"][0]["actual_text"],"")
        self.assertEqual(packet["outside_changed_pixels"],0)
        from label_budget import read_image
        final = read_image(self.out/"figure.png")[0]
        self.assertEqual(final.crop((14,14,51,36)).tobytes(),bytes([220,230,240])*37*22)

    def test_glyph_font_whitelist_rejects_missing_font(self):
        from label_routes import glyph_runs
        with self.assertRaisesRegex(ValueError,"批准字体|需要 Pillow"):
            glyph_runs(["CO₂"],100,40,{"approved_fonts":["definitely-not-an-air-font.ttf"]})

    def test_noto_sans_cjk_face_follows_text_and_explicit_index(self):
        from unittest.mock import patch
        from label_routes import glyph_runs
        try:
            from PIL import ImageFont
        except ImportError:
            with self.assertRaisesRegex(ValueError,"需要 Pillow"):
                glyph_runs(["云"],100,40,{})
            return
        name = "/fonts/NotoSansCJK-Regular.ttc"
        for text,path,rules,expected in [
                ("云量 CO₂",name,{},2),("cloud",name,{},0),("云","Other.ttc",{},0),
                ("云",name,{"font_index":0},0),("云","NotoSansCJK-Bold.ttc",{},2),
                ("云",dict(path=name,font_index=3),{"font_index":1},3)]:
            with self.subTest(text=text,path=path,rules=rules),patch.object(ImageFont,"truetype") as load:
                face = load.return_value
                face.getmask.side_effect = lambda c: b"\0" if c=="\U0010ffff" else b"\1"
                face.font_variant.return_value = face
                face.getbbox.return_value = (0,-12,60,2)
                face.getlength.return_value = 60
                glyph_runs([text],100,40,dict(approved_fonts=[path],**rules))
                self.assertEqual(load.call_args.kwargs["index"],expected)

    def test_ocr_only_counts_a_confirmed_reading(self):
        from unittest.mock import patch
        from reading_gate import ocr_rows
        info = dict(language="en",checks=[dict(key="x",region=[0,0,20,10],wanted="CO₂ 10 µM")])
        links = {"x":dict(file="read.png",zoom_sha256="sha")}
        with patch("reading_gate.shutil.which",return_value="tesseract"),patch("reading_gate.subprocess.run") as run:
            run.return_value.stdout = "CO₂ 10 µM\n".encode()
            self.assertEqual(ocr_rows(info,links,self.work)[0]["source"],"OCR:tesseract")
            run.return_value.stdout = "CO₂ 10 μM\n".encode()
            self.assertEqual(ocr_rows(info,links,self.work),[])
            run.return_value.stdout = b"CO2"
            self.assertEqual(ocr_rows(info,links,self.work),[])
            run.side_effect = subprocess.TimeoutExpired("tesseract",8)
            self.assertEqual(ocr_rows(info,links,self.work),[])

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
        self.assertEqual(self.invoke(True)["status"],"completed")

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

    def test_direct_edit_preserves_three_files_pending_readback(self):
        self.job.unlink()
        (self.inbox/"air.png").unlink()
        (self.inbox/"task.md").unlink()
        (self.inbox/"synoptic.png").write_bytes(profile())
        (self.inbox/"brief.md").write_bytes("Correct Aersol to Aerosol only. Keep all contours and units.".encode())
        write(self.inbox/"case.json",dict(
            case_id="synoptic-direct",image="synoptic.png",task_file="brief.md",target_language="keep",
            labels=[dict(id="aerosol",source_text="Aersol CO₂ 298 K",target_text="Aerosol CO₂ 298 K")]))
        self.auto("inspect")
        self.marked.write_bytes(profile("edit"))
        packet = self.auto(code=2)
        self.assertEqual({p.name for p in self.out.iterdir()},{"figure.png","labels_check.json","result.json"})
        self.assertEqual(packet["status"],"needs_review")
        self.assertTrue(packet["contract_valid"] and packet["all_present"])
        self.assertFalse(packet["all_verified"] or packet["visual_verified"])
        self.assertEqual(packet["verified_count"],0)
        self.assertIn("aerosol",str(packet["uncertainty"]))
        self.assertFalse(packet["pixel_audit"]["composited"])
        self.assertEqual(packet["pixel_audit"]["composite_bypass"],"opt_in_required")
        self.assertEqual(packet["digest"],signature(self.marked))
        self.assertEqual((self.out/"figure.png").read_bytes(),self.marked.read_bytes())
        proof = json.loads((self.out/"labels_check.json").read_bytes())
        self.assertFalse(proof["all_verified"] or proof["visual_verified"])
        row = proof["labels"][0]
        self.assertFalse(row["visual_verified"])
        self.assertIsNone(row["actual_text"])
        self.assertEqual(row["sent_text"],"Aerosol CO₂ 298 K")
        self.assertNotIn("observed_text",row)
        audit = json.loads((self.work/"audit_report.json").read_bytes())
        self.assertTrue(audit["errors"] and audit["warnings"])
        self.assertFalse(audit["visual_verified"])

    def test_compositing_is_opt_in_only_and_respects_capability_scope(self):
        self.prepare_rgb()
        labels = json.loads(self.job.read_bytes())["labels"]
        self.job.unlink()
        write(self.inbox/"case.json",dict(case_id="optin",labels=labels))
        self.marked.write_bytes(profile("noise"))
        direct = self.auto(code=2)
        self.assertEqual(direct["status"],"needs_review")
        self.assertFalse(direct["pixel_audit"]["composited"])
        self.assertEqual(direct["pixel_audit"]["composite_bypass"],"opt_in_required")
        self.assertEqual((self.out/"figure.png").read_bytes(),self.marked.read_bytes())
        self.assertFalse(direct["visual_verified"] or direct["all_verified"])
        opted = self.auto(flags=("--composite",),code=2)
        self.assertEqual(opted["status"],"needs_review")
        self.assertTrue(opted["pixel_audit"]["composited"])
        self.assertEqual(opted["outside_changed_pixels"],0)
        from label_budget import read_image
        final,orig = [read_image(p)[0] for p in (self.out/"figure.png",self.inbox/"air.png")]
        self.assertEqual(final.crop([0,64,128,128]).tobytes(),orig.crop([0,64,128,128]).tobytes())
        for scope in ({"allow_composite":False},{"model_only":True}):
            with self.subTest(scope=scope):
                write(self.inbox/"capability_scope.json",scope)
                blocked = self.auto(flags=("--composite",),code=2)
                self.assertEqual(blocked["status"],"needs_review")
                self.assertFalse(blocked["pixel_audit"]["composited"])
                self.assertEqual(blocked["pixel_audit"]["composite_bypass"],"scope_forbids_composite")
                self.assertEqual((self.out/"figure.png").read_bytes(),self.marked.read_bytes())


if __name__ == "__main__":
    unittest.main()
