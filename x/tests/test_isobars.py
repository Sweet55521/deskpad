import sys; sys.dont_write_bytecode = True
import json, subprocess, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as X

S = Path(__file__).resolve().parents[1]/"scripts"
sys.path.insert(0,str(S))
from motif_guard import review, settings, prop
from pigment_math import NAMES, color
from decimal import Decimal

SCENE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 460 240">
<defs><symbol id="sensor"><rect fill="#fe2200" width="20" height="20"/>
<circle cx="12" cy="6" r="4" fill="#00abcd"/><text x="1" y="12">PM</text></symbol>
<marker id="tip"><path d="M0 0 L8 4 L0 8 Z" fill="#29251C"/></marker></defs>
<text x="14" y="30" class="title" id="name" style="font-size:9px;fill:red">Ozone flux</text>
<g transform="translate(10,10)">
<rect id="source" x="5" y="60" width="140" height="46"/>
<text x="18" y="88" id="pm">PM<tspan>2.5</tspan> PM</text>
<path id="wind" d="M145,83 h95" fill="none" style="stroke:red;marker-end:url(#tip)"/>
<rect id="target" x="240" y="60" width="120" height="46" data-role="accent"/>
<text id="site" x="252" y="88">S-001</text>
<use href="#sensor" x="50" y="135" width="28" height="28" id="icon"/>
</g></svg>"""


class Isobars(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        root = Path(d.name)
        self.args = SimpleNamespace(job=root/"plan.json", inbox=root/"raw", out=root/"pub")
        p = self.args
        p.inbox.mkdir()
        self.src, self.dst = p.inbox/"ozone.svg", p.out/"ozone.svg"
        self.src.write_bytes(SCENE.encode())
        (p.inbox/"case.json").write_text(json.dumps(dict(case_id="station-001",
             output_contract=dict(required_root_fields=[{"name":"set"}],required_files=["ozone.svg"]))))
        (p.inbox/"terms.csv").write_bytes("from,to\nPM,Aerosol\nPM2.5,Fine\nFine,Coarse\n".encode())
        self.job = dict(panels=["ozone.svg"],bind={"set":"panels"},palette={"edge":"#1188FF"})
        p.job.write_text(json.dumps(self.job))

    def launch(self, code=0, gate=False):
        p = self.args
        prog = "motif_guard.py" if gate else "vector_dye.py"
        run = subprocess.run([sys.executable,"-B",S/prog,p.job,p.inbox,p.out],capture_output=True)
        result = json.loads((p.out/"result.json").read_bytes())
        self.assertEqual(run.returncode, code, (result,run.stderr))
        return result

    def test_auto_contract_private_receipt_and_review(self):
        p = self.args
        work = p.job.parent/"work"
        case = {"case_id":"zone-8","rules":{"palette":{"edge":"navy"}},
                "output_contract":{"allowed_files":["panels/breeze.svg"],"required_files":["panels/breeze.svg"],
                                   "required_fields":["set","all_present"]}}
        (p.inbox/"case.json").write_bytes(json.dumps(case).encode("utf-16"))
        (p.inbox/"task.md").write_bytes("统一 SVG，保留气溶胶图标。".encode())
        (p.inbox/"library.svg").write_bytes(b'<svg><defs><symbol><path d="M0,0L4,4"/></symbol></defs></svg>')
        options = ["--auto","--input",p.inbox,"--work",work,"--output",p.out]
        def run(script):
            return subprocess.run([sys.executable,"-B",S/script,*options],capture_output=True)
        for script in ("vector_dye.py","motif_guard.py"):
            result = run(script)
            self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual([f.relative_to(p.out).as_posix() for f in p.out.rglob("*") if f.is_file()],
                         ["panels/breeze.svg"])
        report = json.loads((work/"result.json").read_bytes())
        self.assertEqual(report["status"],"completed")
        self.assertEqual(report["set"]["panels/breeze.svg"]["terms"],{"PM2.5":1,"PM":1})
        self.assertEqual(report["palette"]["edge"].lower(),"#000080")
        (p.out/"panels/breeze.svg").write_bytes(b"<svg/>")
        self.assertEqual(run("motif_guard.py").returncode,2)

    def test_import_palette_and_collision_tools(self):
        from vector_dye import normalize_palette, collision_issues
        self.assertEqual(normalize_palette({"edge":"navy"})["edge"][0].lower(),"#000080")
        self.assertEqual(collision_issues([("rect",(0,0,50,50),"box"),("text",(5,5,20,12),"pm")]),[])
        self.assertTrue(collision_issues([("text",(0,0,20,12),"wind"),("text",(10,0,21,15),"ozone")]))

    def test_contract_lists_fields_and_safe_aliases(self):
        from flight_io import contract,resolve_output_targets,receipt_path,permitted
        out,work = self.args.out,self.args.job.parent
        case = {"output_contract":{"required_fields":["n"],"allowed_files":["/app/output/clean.csv","summary.md"],
               "required_files":[{"name":"clean.csv"}],"files":{"report":{"path":"summary.md"}}}}
        self.assertEqual(contract(case),({"n"},["clean.csv","summary.md"]))
        self.assertEqual(resolve_output_targets(case,out,{"table":"cleaned.csv","report":"findings.md"}),
                         {"table":"clean.csv","report":"summary.md"})
        self.assertEqual(receipt_path(case,out,work).resolve(),(work/"result.json").resolve())
        self.assertFalse(permitted(case,"summary.md.bak"))
        case["output_contract"]["required_files"].append("result.json")
        self.assertEqual(receipt_path(case,out,work).resolve(),(out/"result.json").resolve())
        self.assertFalse(permitted({"output_contract":{"allowed_files":[]}},"result.json"))
        self.assertTrue(permitted({"output_contract":{}},"result.json"))
        for path in ("../leak.svg","/input/ozone.svg","file:leak.svg"):
            with self.assertRaises(ValueError):
                resolve_output_targets({"output_contract":{"allowed_files":[path]}},out,{"chart":"ozone.svg"})

    def test_restricted_legacy_recovery_and_unexpected_files(self):
        from flight_io import verify_delivery
        p = self.args
        case = dict(case_id="S001",output_contract={"allowed_files":["sky.svg"],"required_files":["sky.svg"]})
        (p.inbox/"case.json").write_bytes(json.dumps(case).encode())
        cmd = [sys.executable,"-B",S/"vector_dye.py",p.job,p.inbox,p.out]
        run = lambda: subprocess.run(cmd,capture_output=True)
        self.assertEqual(run().returncode,0)
        good = (p.out/"sky.svg").read_bytes()
        self.assertFalse((p.out/"result.json").exists())
        self.job["sizes"] = {"title":500}
        p.job.write_bytes(json.dumps(self.job).encode())
        self.assertEqual(run().returncode,2)
        record = verify_delivery(case,p.inbox,p.out,p.job.parent)
        self.assertTrue(record["delivery_audit"]["restored"])
        self.assertEqual((p.out/"sky.svg").read_bytes(),good)
        stray = p.out/"old.txt"
        stray.write_bytes(b"preserve")
        self.assertEqual(run().returncode,2)
        self.assertEqual(stray.read_bytes(),b"preserve")
        with self.assertRaises(ValueError):
            verify_delivery(case,p.inbox,p.out,p.job.parent)
        self.assertFalse(json.loads((p.job.parent/"result.json").read_bytes())["all_present"])

    def test_five_roles_and_symbol(self):
        result = self.launch()
        self.launch(gate=True)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["set"]["ozone.svg"]["terms"], {"PM2.5":1,"PM":1})
        tree = X.parse(self.dst).getroot()
        self.assertEqual(X.tostring(tree[0][0]), X.tostring(X.fromstring(SCENE)[0][0]))
        self.assertEqual(prop(tree[0][1][0],"fill"), "#1188FF")
        self.assertEqual(prop(tree[0][1][0],"d"), "M0 0 L8 4 L0 8 Z")
        self.assertTrue(result["all_present"])
        nodes = {n.get("id"):n for n in tree.iter()}
        self.assertEqual("".join(nodes["pm"].itertext()), "Fine Aerosol")
        for id_, key, expected in [("pm","font-size","14"), ("name","font-size","22"),
                                   ("source","fill","#C6E2F2"), ("target","fill","#D55E00"), ("wind","stroke","#1188FF")]:
            self.assertEqual(prop(nodes[id_],key), expected)
        self.assertEqual(prop(nodes["wind"], "marker-end"), "url(#tip)")
        self.assertEqual(self.src.read_bytes(), SCENE.encode())

    def test_reject_repaint_reverse_and_extra_node(self):
        self.launch()
        content = self.dst.read_bytes()
        for old, new in [(b"#fe2200",b"#222222"), (b"marker-end",b"marker-start"),
                         (b"M145,83 h95",b"M240,83 h-95"), (b"</svg>", b"<circle/></svg>"),
                         (b"#1188FF",b"#000000"),(b"Fine",b"Coarse")]:
            self.dst.write_bytes(content.replace(old,new))
            with self.assertRaises(ValueError, msg=old):
                review(self.src,self.dst,*settings(self.args))

    def test_clip_and_overlap(self):
        for tag, data in [("裁切",SCENE.replace('translate(10,10)','translate(210,10)')),
                          ("重叠",SCENE.replace('x="252"', 'x="30"'))]:
            self.src.write_bytes(data.encode())
            result = self.launch(2)
            self.assertTrue(any(tag in item for item in result["uncertainty"]))
            self.launch(2,True)

    def test_missing_new_panel(self):
        self.job.update(wanted=["ozone.svg","lidar.svg"])
        self.args.job.write_text(json.dumps(self.job))
        result = self.launch(2)
        self.assertEqual(result["pending"], ["lidar.svg"])
        self.assertFalse((self.args.out/"lidar.svg").exists())
        self.launch(2,True)

    def test_missing_symbol(self):
        self.src.write_bytes(SCENE.replace("#sensor","#lost").encode())
        self.assertEqual(self.launch(2)["status"],"partial")

    def test_palette_and_paths(self):
        self.job["palette"]["edge"]="not-a-colour"
        self.args.job.write_text(json.dumps(self.job))
        self.assertIn("set", self.launch(2))
        self.job.update(panels=["../lidar.svg"], palette={})
        self.args.job.write_text(json.dumps(self.job))
        self.assertEqual(self.launch(2)["status"],"partial")

    def test_named_colors_alpha_and_width(self):
        self.assertEqual(len(NAMES),148)
        for word in NAMES:
            self.assertEqual(color(word.upper()),("#"+NAMES[word],Decimal(1)))
        self.assertEqual(color("rebeccapurple")[0],"#663399")
        self.assertEqual(color("lightgrey")[0],"#D3D3D3")
        self.job.update(stroke=2.75, palette=dict(node="rgba(80, 160, 200, .5)", edge="navy"))
        self.args.job.write_bytes(json.dumps(self.job).encode("utf-16"))
        self.src.write_bytes(SCENE.replace('<g transform','<g opacity="50%" transform').replace(
            'id="source"', 'id="source" fill="rgba(0,0,0,0.8)" fill-opacity="0.5" opacity="0.25"').encode("utf-16"))
        (self.args.inbox/"terms.csv").write_bytes("原词,新词\nOzone,臭氧\n".encode("utf-16"))
        r = self.launch()
        self.assertEqual(Decimal(r["panels"]["ozone.svg"]["effective_opacity"]["source"]),Decimal(".025"))
        byid = {n.get("id"):n for n in X.parse(self.dst).iter()}
        self.assertEqual(prop(byid["wind"],"stroke-width"),"2.75")
        self.assertEqual(prop(byid["wind"],"stroke"),"#000080")
        self.assertIn("臭氧",byid["name"].text)
        self.launch(gate=True)

    def test_rollback_and_damaged_xml(self):
        self.launch()
        prior = self.dst.read_bytes()
        self.job["sizes"] = {"title":450}
        self.args.job.write_text(json.dumps(self.job))
        self.assertTrue(self.launch(2)["delivery_audit"]["restored"])
        self.assertEqual(self.dst.read_bytes(),prior)
        self.src.write_bytes(b"<svg>")
        self.assertFalse(self.launch(2)["delivery_audit"]["restored"])

    def test_rgb_slash_and_class_alpha(self):
        self.job["palette"]["node"] = "rgb(80 160 200 / 50%)"
        self.args.job.write_bytes(json.dumps(self.job).encode())
        base = SCENE.replace("<g transform", '<g opacity="0.5" transform')
        for attrs, sheet in [
            ('fill="rgb(0 0 0 / 80%)" fill-opacity="0.5"', ""),
            ('class="faint" fill="red"', '<style>.faint { fill:rgba(0,0,0,0.8); fill-opacity:0.5; }</style>'),
            ('class="faint" style="fill-opacity:.8"',
             '<style>.faint { fill:blue } svg g > rect.faint { fill:rgb(0 0 0 / 80%);fill-opacity:.5 !important }</style>')]:
            with self.subTest(attrs=attrs):
                source = base.replace("id=\"source\"", 'id="source" opacity=".25" '+attrs)
                self.src.write_bytes(source.replace("<defs>", sheet+"<defs>").encode())
                result = self.launch()
                report = result["panels"]["ozone.svg"]
                self.assertEqual(Decimal(report["effective_opacity"]["source"]), Decimal(".025"))
                self.launch(gate=True)

    def test_marker_inherited_outline(self):
        old = '<path d="M0 0 L8 4 L0 8 Z" fill="#29251C"/>'
        new = '<g fill="none" stroke="rgb(255 0 0 / 50%)" stroke-opacity="40%"><path d="M0 0 L8 4 L0 8"/></g>'
        self.src.write_bytes(SCENE.replace(old,new).encode())
        self.launch()
        self.launch(gate=True)
        tip = X.parse(self.dst).find(".//{*}marker/{*}g/{*}path")
        self.assertEqual(prop(tip,"stroke"), "#1188FF")
        self.assertEqual(Decimal(prop(tip,"stroke-opacity")), Decimal(".20"))
        self.assertNotIn("fill",tip.attrib)
        self.assertEqual(tip.get("d"), "M0 0 L8 4 L0 8")

    def test_metadata_and_decoded_preview(self):
        result = self.launch()
        data = self.args.out/"result.json"
        original = data.read_bytes()
        for key, value in [("effective_opacity",{"wind":"0.01"}),("markers",{}),("terms",{}),
                           ("render",{"engine":"fake"})]:
            with self.subTest(field=key):
                changed = json.loads(original)
                changed["panels"]["ozone.svg"][key] = value
                changed["set"] = changed["panels"]
                data.write_bytes(json.dumps(changed).encode())
                self.launch(2,True)
        data.write_bytes(original)
        image = self.args.job.parent/"vector-review"/"ozone.svg.png"
        meta = result["panels"]["ozone.svg"]["render"]
        if meta["engine"] == "geometry":
            self.assertIn("XML",meta["warning"])
            self.launch(gate=True)
            return
        self.assertTrue(image.is_file())
        self.assertEqual(len(meta["rgba_sha256"]),64)
        try:
            from PIL import Image
        except ImportError:
            image.write_bytes(b"bad png")
        else:
            with Image.open(image) as im:
                pixels = im.convert("RGBA")
            pixels.save(image,compress_level=0)
            self.launch(gate=True)
            pixels.putpixel((4,4),(220,120,20,255))
            pixels.save(image)
        self.launch(2,True)

    def test_no_renderer_readback(self):
        p = self.args
        for command in ("vector_dye.py","motif_guard.py"):
            run = subprocess.run([sys.executable,"-B","-S",S/command,p.job,p.inbox,p.out],capture_output=True)
            self.assertEqual(run.returncode,0,run.stderr)
        data = json.loads((p.out/"result.json").read_bytes())
        self.assertEqual(data["panels"]["ozone.svg"]["render"]["engine"],"geometry")
        self.assertIn("XML",data["panels"]["ozone.svg"]["limitations"][0])


if __name__ == "__main__":
    unittest.main()
