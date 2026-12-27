import sys; sys.dont_write_bytecode = True
import json, subprocess, unittest
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as X

S = Path(__file__).resolve().parents[1]/"scripts"
sys.path.insert(0,str(S))
from contextlib import ExitStack
from flight_io import air_space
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
        scratch = ExitStack()
        self.addCleanup(scratch.close)
        root = scratch.enter_context(air_space())
        self.args = SimpleNamespace(job=root/"plan.json", inbox=root/"raw", out=root/"pub")
        p = self.args
        p.inbox.mkdir()
        self.src, self.dst = p.inbox/"ozone.svg", p.out/"ozone.svg"
        self.src.write_bytes(SCENE.encode())
        (p.inbox/"case.json").write_text(json.dumps(dict(case_id="station-001",
             output_contract=dict(required_root_fields=[{"name":"set"}],required_files=["ozone.svg"])), allow_nan=False))
        (p.inbox/"terms.csv").write_bytes("from,to\nPM,Aerosol\nPM2.5,Fine\nFine,Coarse\n".encode())
        self.job = dict(panels=["ozone.svg"],bind={"set":"panels"},palette={"edge":"#1188FF"})
        p.job.write_text(json.dumps(self.job, allow_nan=False))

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
        (p.inbox/"case.json").write_bytes(json.dumps(case, allow_nan=False).encode("utf-16"))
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
        self.assertTrue(permitted({"output_contract":{"allowed_files":[]}},"result.json"))
        self.assertTrue(permitted({"output_contract":{}},"result.json"))
        for path in ("../leak.svg","/input/ozone.svg","file:leak.svg"):
            with self.assertRaises(ValueError):
                resolve_output_targets({"output_contract":{"allowed_files":[path]}},out,{"chart":"ozone.svg"})

    def test_restricted_legacy_recovery_and_unexpected_files(self):
        from flight_io import verify_delivery
        p = self.args
        case = dict(case_id="S001",output_contract={"allowed_files":["sky.svg"],"required_files":["sky.svg"]})
        (p.inbox/"case.json").write_bytes(json.dumps(case, allow_nan=False).encode())
        cmd = [sys.executable,"-B",S/"vector_dye.py",p.job,p.inbox,p.out]
        run = lambda: subprocess.run(cmd,capture_output=True)
        self.assertEqual(run().returncode,0)
        good = (p.out/"sky.svg").read_bytes()
        self.assertFalse((p.out/"result.json").exists())
        self.job["sizes"] = {"title":500}
        p.job.write_bytes(json.dumps(self.job, allow_nan=False).encode())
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
        self.args.job.write_text(json.dumps(self.job, allow_nan=False))
        result = self.launch(2)
        self.assertEqual(result["pending"], ["lidar.svg"])
        self.assertFalse((self.args.out/"lidar.svg").exists())
        self.launch(2,True)

    def test_missing_symbol(self):
        self.src.write_bytes(SCENE.replace("#sensor","#lost").encode())
        self.assertEqual(self.launch(2)["status"],"partial")

    def test_palette_and_paths(self):
        self.job["palette"]["edge"]="not-a-colour"
        self.args.job.write_text(json.dumps(self.job, allow_nan=False))
        self.assertIn("set", self.launch(2))
        self.job.update(panels=["../lidar.svg"], palette={})
        self.args.job.write_text(json.dumps(self.job, allow_nan=False))
        self.assertEqual(self.launch(2)["status"],"partial")

    def test_named_colors_alpha_and_width(self):
        self.assertEqual(len(NAMES),148)
        for word in NAMES:
            self.assertEqual(color(word.upper()),("#"+NAMES[word],Decimal(1)))
        self.assertEqual(color("rebeccapurple")[0],"#663399")
        self.assertEqual(color("lightgrey")[0],"#D3D3D3")
        self.job.update(stroke=2.75, palette=dict(node="rgba(80, 160, 200, .5)", edge="navy"))
        self.args.job.write_bytes(json.dumps(self.job, allow_nan=False).encode("utf-16"))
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
        self.args.job.write_text(json.dumps(self.job, allow_nan=False))
        self.assertTrue(self.launch(2)["delivery_audit"]["restored"])
        self.assertEqual(self.dst.read_bytes(),prior)
        self.src.write_bytes(b"<svg>")
        self.assertFalse(self.launch(2)["delivery_audit"]["restored"])

    def test_rgb_slash_and_class_alpha(self):
        self.job["palette"]["node"] = "rgb(80 160 200 / 50%)"
        self.args.job.write_bytes(json.dumps(self.job, allow_nan=False).encode())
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
                data.write_bytes(json.dumps(changed, allow_nan=False).encode())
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

    def test_inferred_hierarchy_nested_tspan_and_card_strokes(self):
        src = SCENE.replace('class="title"','').replace("font-size:9px","font-size:31px")
        src = src.replace('<g transform=', '<g stroke="steelblue" stroke-width="8" transform=')
        src = src.replace('<tspan>2.5</tspan>', '<tspan style="font:normal; font-family:serif;font-size:36px">2<tspan>.5</tspan></tspan>')
        self.src.write_bytes(src.encode())
        self.job.update(corner_radius=9,stroke=2.4)
        self.args.job.write_bytes(json.dumps(self.job, allow_nan=False).encode())
        data = self.launch()
        self.launch(gate=True)
        by_id = {n.get("id"):n for n in X.parse(self.dst).iter()}
        self.assertEqual(prop(by_id["name"],"font-size"),"22")
        for span in by_id["pm"].iter():
            self.assertEqual(prop(span,"font-size"),"14")
            self.assertEqual(prop(span,"font-family"),data["face"])
        for key in ("source","target"):
            self.assertEqual(prop(by_id[key],"stroke-width"),"2.4")
            self.assertEqual([by_id[key].get(k) for k in ("rx","ry")],["9","9"])

    def test_existing_background_is_shared_below_foreground(self):
        other = self.args.inbox/"second.svg"
        other.write_bytes(SCENE.replace('<text x="14"', '<rect width="100%" height="100%" fill="aliceblue"/><text x="14"').encode())
        self.job["panels"].append(other.name)
        self.args.job.write_bytes(json.dumps(self.job, allow_nan=False).encode())
        report = self.launch()
        self.launch(gate=True)
        for name,inserted in (("ozone.svg",True),("second.svg",False)):
            root = X.parse(self.args.out/name).getroot()
            self.assertEqual(root[1].tag.split("}")[-1],"rect")
            self.assertEqual(prop(root[1],"fill"),"#F0F8FF")
            self.assertEqual(prop(root[1],"width"),"460")
            self.assertEqual(len(root.findall("./{*}rect")),1)
            self.assertEqual(report["panels"][name]["background_inserted"],inserted)
        self.dst.write_bytes(self.dst.read_bytes().replace(b"#F0F8FF",b"#000000"))
        with self.assertRaises(ValueError):
            review(self.src,self.dst,*settings(self.args))

    def test_terms_across_multiple_spans_tails_and_chained_keys(self):
        self.src.write_bytes(SCENE.replace("PM<tspan>2.5</tspan> PM",
            "P<tspan>M<tspan>2</tspan>.</tspan>5 PM").encode())
        data = self.launch()
        self.launch(gate=True)
        node = X.parse(self.dst).find(".//{*}text[@id='pm']")
        self.assertEqual("".join(node.itertext()),"Fine Aerosol")
        self.assertEqual(len(list(node.iter())),3)
        self.assertEqual(data["panels"][self.dst.name]["terms"],{"PM2.5":1,"PM":1})

    def test_icon_placement_avoids_label_and_rejects_occlusion(self):
        from motif_guard import collision_issues
        self.job["icon_bindings"] = {"target":{"symbol":"sensor","size":18}}
        self.args.job.write_bytes(json.dumps(self.job, allow_nan=False).encode())
        result = self.launch()
        self.launch(gate=True)
        use = X.parse(self.dst).find(".//{*}use[@data-card='target']")
        self.assertEqual(use.get("href"),"#sensor")
        self.assertGreater(float(use.get("x")),305)
        self.assertEqual(result["panels"]["ozone.svg"]["icon_bindings"][0]["size"],18)
        self.assertTrue(collision_issues([("text",(0,0,90,24),"label"),("use",(30,4,50,22),"sensor")]))
        self.src.write_bytes(SCENE.replace('x="50" y="135" width="28" height="28"',
                                          'x="254" y="80" width="8" height="6"').encode())
        data = self.launch(2)
        self.assertIn("重叠",str(data["uncertainty"]))

    def test_no_space_for_icon_is_not_an_authorization_to_move_text(self):
        self.src.write_bytes(SCENE.replace('id="target"','id="target" data-icon="sensor"')
                             .replace('>S-001<','>Station 001AB<').encode())
        data = self.launch(2)
        self.assertIn("遮字",str(data["uncertainty"]))
        self.assertNotIn(b'data-card="target"',self.src.read_bytes())

    def test_default_evidence_and_preview_contract(self):
        data = self.launch()
        p = self.args
        self.assertEqual({f.name for f in p.out.iterdir()},
                         {"result.json","synoptic_brief.md","ozone.svg","isobar_watch.csv","rewind_isobars.py",
                          "style.json","assets_map.json","isobar_index.json","front_lexicon.csv"})
        report = (p.out/"synoptic_brief.md").read_text("utf-8")
        self.assertIn("|ozone.svg|2|",report)
        self.assertNotIn("{'",report)
        self.assertIn("PM2.5,terms,1",(p.out/"isobar_watch.csv").read_text("utf-8"))
        case = dict(case_id="explicit",output_contract={"required_files":["ozone.svg","preview.png"]})
        (p.inbox/"case.json").write_bytes(json.dumps(case, allow_nan=False).encode())
        has_renderer = data["panels"]["ozone.svg"]["render"]["engine"]!="geometry"
        rc = 0 if has_renderer else 2
        result = self.launch(rc)
        self.launch(rc,True)
        if has_renderer:
            self.assertEqual((p.out/"preview.png").read_bytes(),(p.job.parent/"vector-review"/"ozone.svg.png").read_bytes())
        else:
            self.assertIn("preview.png",result["pending"])

    def test_renderer_cascade_includes_last_resort(self):
        from unittest.mock import patch
        from pigment_math import preview
        def fake(engine,text):
            if engine!="rsvg-convert":
                raise ImportError(engine)
            return b"sample"
        with patch("pigment_math.render",side_effect=fake) as renderer, patch("pigment_math.pixel_record",return_value={"pixels":[1,1]}):
            self.assertEqual(preview(self.src)["engine"],"rsvg-convert")
            self.assertEqual([c.args[0] for c in renderer.call_args_list],["PyMuPDF","CairoSVG","resvg-py","rsvg-convert"])

    def test_css_variables_hsl_cascade_and_old_stylesheet_removed(self):
        sheet = """<style>:root { --ink:hsl(210, 50%, 40%); --shade:hsla(60, 100%, 50%, .6) }
         #source {fill:var(--shade);stroke:var(--ink);stroke-width:9}
         text {font-family:serif} .title { font-size:35px !important }
         #pm tspan {letter-spacing:1px; font-weight:bold}</style>"""
        self.src.write_bytes(SCENE.replace("<defs>",sheet+"<defs>").encode())
        self.assertEqual(color("hsl(120 100% 50% / 75%)"),("#00FF00",Decimal(".75")))
        self.launch()
        self.launch(gate=True)
        data = self.dst.read_text("utf-8")
        self.assertNotIn("<style",data)
        self.assertNotIn("var(",data)
        byid = {n.get("id"):n for n in X.parse(self.dst).iter()}
        self.assertEqual(prop(byid["source"],"stroke-width"),"2")
        self.assertEqual(Decimal(prop(byid["source"],"fill-opacity")),Decimal(".6"))
        self.assertEqual(prop(byid["pm"][0],"font-weight"),"bold")
        self.assertEqual(prop(byid["name"],"font-size"),"22")

    def test_unlabelled_group_beacon_and_map_forms(self):
        from motif_guard import infer_plan
        p = self.args
        raw = SCENE.replace('<rect id="target"','<g><rect').replace('id="site" ','').replace('S-001</text>','S-001</text></g>')
        self.src.write_bytes(raw.encode())
        resource = p.inbox/"hub.svg"
        resource.write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><circle cx="16" cy="16" r="8" fill="red"/></svg>')
        assets = p.inbox/"assets_map.json"
        for spec in ({"S-001":"hub.svg"},[{"label":"S-001","path":"hub.svg","count":1}],
                     {"assets":{"S-001":{"file":"hub.svg","count":1}}}):
            assets.write_bytes(json.dumps(spec, allow_nan=False).encode())
            self.assertEqual(infer_plan({},"",p.inbox)["panels"],["ozone.svg"])
            record = self.launch()
            self.launch(gate=True)
            self.assertEqual(record["beacon_totals"][0]["observed"],1)
            self.assertEqual(len(X.parse(self.dst).findall(".//{*}use[@data-card]")),1)
        assets.write_bytes(json.dumps([{"label":"S-001","path":"hub.svg","count":2}], allow_nan=False).encode())
        self.assertIn("实例数",str(self.launch(2)["uncertainty"]))

    def test_new_transect_three_layouts_and_dangling_link(self):
        spec = dict(stations={"a":"Hill","b":"Plain","c":"Coast","d":"Sea"},
                    wind_links=[["a","b"],["b","c"],["a","d"]])
        self.job["pressure_tracks"] = {"north.svg":spec}
        for orientation in ("zonal","sounding","synoptic_grid"):
            spec.update(airway=orientation)
            self.args.job.write_bytes(json.dumps(self.job, allow_nan=False).encode())
            record = self.launch()
            self.launch(gate=True)
            self.assertEqual(record["panels"]["north.svg"]["airway"],"pressure_transect")
            root = X.parse(self.args.out/"north.svg").getroot()
            self.assertEqual(len(root.findall("./{*}g")),4)
            self.assertEqual([e.get("data-to") for e in root.findall("./{*}path")],["b","c","d"])
            w,h = float(root.get("width")),float(root.get("height"))
            if orientation=="zonal":
                self.assertGreater(w,h)
            if orientation=="sounding":
                self.assertGreater(h,w)
        spec["wind_links"].append(["a","missing"])
        self.args.job.write_bytes(json.dumps(self.job, allow_nan=False).encode())
        self.assertIn("端点",str(self.launch(2)["uncertainty"]))

    def test_immutable_front_rejects_style_or_asset_drift(self):
        import hashlib
        p = self.args
        style = p.inbox/"style.json"
        assets = p.inbox/"assets_map.json"
        style.write_bytes(b'{"palette":{"edge":"#1188FF"}, "cloud_radius":7}\n')
        assets.write_bytes(b'[]\n')
        self.job["front_lock"] = {f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in (style,assets)}
        p.job.write_bytes(json.dumps(self.job, allow_nan=False).encode())
        self.launch()
        self.launch(gate=True)
        for path in (style,assets):
            self.assertEqual(path.read_bytes(),(p.out/path.name).read_bytes())
        self.job["palette"]["edge"] = "red"
        p.job.write_bytes(json.dumps(self.job, allow_nan=False).encode())
        self.assertIn("锁定样式",str(self.launch(2)["uncertainty"]))
        self.job.pop("palette")
        p.job.write_bytes(json.dumps(self.job, allow_nan=False).encode())
        assets.write_bytes(b'[ ]\n')
        self.assertIn("指纹",str(self.launch(2)["uncertainty"]))

    def test_missing_plate_requests_and_vector_echo(self):
        p = self.args
        (p.inbox/"case.json").write_bytes(json.dumps(dict(case_id="sky",output_contract={
            "required_files":["ozone.svg","south.svg"],"required_fields":["set"]}), allow_nan=False).encode())
        self.job["air_returns"] = {"south.svg":{"objects":["site"],"legends":["S-001"],"aspect":[23,12]}}
        p.job.write_bytes(json.dumps(self.job, allow_nan=False).encode())
        result = self.launch(2)
        self.assertEqual(result["pending"],["south.svg"])
        request = json.loads((p.job.parent/"squall_call.json").read_bytes())[0]
        self.assertEqual(request["palette"],result["palette"])
        self.assertEqual(request["legends"],["S-001"])
        self.assertFalse((p.out/"south.svg").exists())
        reply = p.job.parent/request["return_path"]
        reply.parent.mkdir()
        reply.write_bytes(SCENE.replace("S-001","NO").encode())
        self.assertIn("必需标签",str(self.launch(2)["uncertainty"]))
        reply.write_bytes(SCENE.replace("Ozone flux","Heat flow").encode())
        complete = self.launch()
        self.launch(gate=True)
        self.assertEqual(complete["panels"]["south.svg"]["airway"],"vector_echo")
        self.assertEqual(complete["squall_calls"],[])
        run = subprocess.run([sys.executable,"-B",p.out/"rewind_isobars.py","--skill-dir",S.parent,
                              "--input",p.inbox,"--work",p.job.parent/"redo","--output",p.job.parent/"result"],
                             capture_output=True)
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertEqual((p.job.parent/"result"/"south.svg").read_bytes(),(p.out/"south.svg").read_bytes())

    def test_raster_echo_is_embedded_and_disclosed(self):
        p = self.args
        self.job.update(wanted=["south.svg"])
        p.job.write_bytes(json.dumps(self.job, allow_nan=False).encode())
        folder = p.job.parent/"radar_returns"
        folder.mkdir()
        try:
            from PIL import Image
        except ImportError:
            (folder/"south.png").write_bytes(b"missing decoder")
            self.assertIn("Pillow",str(self.launch(2)["uncertainty"]))
            return
        img = Image.new("RGB",(220,120),"white")
        img.paste("navy",(10,20,150,90))
        img.save(folder/"south.png")
        record = self.launch()
        self.launch(gate=True)
        self.assertIn("不可单独编辑",str(record["panels"]["south.svg"]["limitations"]))
        self.assertIn("data:image/png;base64,",(p.out/"south.svg").read_text("utf-8"))

    def test_no_renderer_readback(self):
        p = self.args
        for command in ("vector_dye.py","motif_guard.py"):
            run = subprocess.run([sys.executable,"-B","-S",S/command,p.job,p.inbox,p.out],capture_output=True)
            self.assertEqual(run.returncode,0,run.stderr)
        data = json.loads((p.out/"result.json").read_bytes())
        self.assertEqual(data["panels"]["ozone.svg"]["render"]["engine"],"geometry")
        self.assertIn("XML",data["panels"]["ozone.svg"]["limitations"][0])
        self.assertEqual((data["status"],data["uncertainty"]),("completed",[]))
        self.assertIn("XML",str(data["warnings"]))

    def test_plan_wins_over_auto_flags_and_margin_is_soft(self):
        p = self.args
        (p.inbox/"stray.svg").write_bytes(SCENE.encode())
        self.src.write_bytes(SCENE.replace('x="14" y="30"','x="1" y="30"').encode())
        before = p.job.read_bytes()
        for script in ("vector_dye.py","motif_guard.py"):
            run = subprocess.run([sys.executable,"-B",S/script,"--spec",p.job,"--auto",
                                  "--input",p.inbox,"--output",p.out],capture_output=True)
            self.assertEqual(run.returncode,0,run.stderr)
        packet = json.loads((p.out/"result.json").read_bytes())
        self.assertEqual(p.job.read_bytes(),before)
        self.assertEqual(list(packet["panels"]),["ozone.svg"])
        self.assertEqual(packet["status"],"completed")
        self.assertIn("边距",str(packet["warnings"]))

    def test_term_prefix_role_outline_and_css_fallback(self):
        data = SCENE.replace("PM<tspan>2.5</tspan> PM","PM<tspan>2.5</tspan> PM10")
        data = data.replace('id="source"','id="source" stroke="#C6E2F2" fill="var(--sky,hsl(240, 90%, 50%))"')
        self.src.write_bytes(data.encode())
        self.launch()
        self.launch(gate=True)
        by_id = {n.get("id"):n for n in X.parse(self.dst).iter()}
        self.assertEqual("".join(by_id["pm"].itertext()),"Fine PM10")
        self.assertEqual(prop(by_id["source"],"stroke"),"#1188FF")
        self.assertNotEqual(prop(by_id["source"],"fill"),prop(by_id["source"],"stroke"))
        self.assertNotRegex(self.dst.read_text("utf-8"),r"var\(|hsl\(")


if __name__ == "__main__":
    unittest.main()
