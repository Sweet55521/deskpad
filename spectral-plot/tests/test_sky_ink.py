import sys; sys.dont_write_bytecode = True
import io
import json
import re
import secrets
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import closing, redirect_stderr
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import trace_palette as ink
from print_probe import overlap_fraction, scrutinize


class StationChart(unittest.TestCase):
    def setUp(self):
        base = Path(tempfile.gettempdir()) / f"sky_ink_{secrets.token_hex(6)}"
        base.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, base, True)
        base = base.resolve()
        self.src, self.dst, self.plan = base / "input", base / "output", base / "ink.json"
        self.src.mkdir()
        self.case = {"case_id": "air-winter", "output_contract": {"required": ["figure_file", "N"]}}
        self.cfg = dict(dataset="pm.csv", abscissa="site", ordinate="PM2.5", xunit="ID", yunit="ug/m3",
                        view="compare", whisker="SEM", bind={"figure_file": "svg"})
        (self.src / "pm.csv").write_bytes(b"site,PM2.5,hour\n001,10,1\n001,14,2\n003,20,1\n003,24,2\n003,,3\n")

    def produce(self, expected=0):
        self.plan.write_bytes(json.dumps(self.cfg, allow_nan=False).encode())
        (self.src / "case.json").write_bytes(json.dumps(self.case, allow_nan=False).encode())
        with redirect_stderr(io.StringIO()):
            rc = ink.publish(self.plan, self.src, self.dst)
        data = ink.read_json(self.dst / "result.json")
        self.assertEqual(rc, expected, data)
        return data

    def test_layout_xml_root_and_same_source_exports(self):
        layout = {"viewBox":[0,0,800,500],"plot_area":{"left":95,"top":80,"right":755,"bottom":390},
                  "x_positions":{"001":220,"003":550},"y_domain":[-5,30],"baseline_y":390-310/7,
                  "required_ids":["obs-001","obs-003","se-001","se-003","baseline","legend-001","legend-003"]}
        (self.src/"layout.json").write_bytes(json.dumps(layout, allow_nan=False).encode("utf-16"))
        with patch.object(ink,"paint",side_effect=AssertionError("禁止调用 Matplotlib")):
            info = self.produce()
        self.assertEqual(info["render_mode"],"root_xml")
        svg = self.dst/info["svg"]
        text = svg.read_text(encoding="utf-8")
        root = ET.fromstring(text)
        self.assertEqual(root.get("viewBox"),"0 0 800 500")
        elements = {e.get("id"):e for e in root.iter() if e.get("id")}
        self.assertTrue(set(layout["required_ids"])<=elements.keys())
        self.assertNotRegex(text,r"clip-path|transform|mask|url\s*\(")
        self.assertEqual(elements["se-001"].get("x1"),"220")
        self.assertAlmostEqual(float(elements["baseline"].get("y1")),390-310/7)
        self.assertAlmostEqual(float(elements["se-003"].get("y2")),390-(24+5)*310/35)
        self.assertEqual((self.dst/info["png"]).read_bytes()[:8],b"\x89PNG\r\n\x1a\n")
        self.assertTrue((self.dst/info["pdf"]).read_bytes().startswith(b"%PDF-"))
        with patch.object(ink,"root_svg",side_effect=AssertionError("核查不得重画 SVG")), \
             patch.object(ink,"render_root_svg",side_effect=AssertionError("核查不得重新生成 PDF")):
            scrutinize(self.plan,self.src,self.dst)
        for f in ("png","pdf"):
            other = self.dst/info[f]
            saved = other.read_bytes()
            foreign = text.replace("#0072B2","#A80000").encode()
            ink.render_root_svg(foreign,self.dst/"alt.png",self.dst/"alt.pdf")
            other.write_bytes((self.dst/("alt."+f)).read_bytes())
            info["print_sha"][other.name] = ink.digest(other)
            ink.persist(self.dst,info)
            with self.assertRaisesRegex(ValueError,"渲染不一致"):
                scrutinize(self.plan,self.src,self.dst)
            other.write_bytes(saved)
            info["print_sha"][other.name] = ink.digest(other)
        svg.write_bytes(text.replace('id="se-001"','id="se-001" transform="translate(1 0)"').encode())
        info["print_sha"][svg.name] = ink.digest(svg)
        ink.persist(self.dst,info)
        with self.assertRaisesRegex(ValueError,"禁用"):
            scrutinize(self.plan,self.src,self.dst)

    def test_contract_only_ids_and_geometry_route(self):
        self.case["output_contract"] = {"required_files":["chart.svg","chart.png","chart.pdf"],
             "svg":{"viewBox":"10 20 840 540","required_ids":["baseline","obs-north","obs-south",
             "legend-*","se-*"],"forbidden_attributes":["clip-path","mask","transform","url(...)"]}}
        self.cfg.pop("bind")
        result = self.produce()
        root = ET.parse(self.dst/"chart.svg").getroot()
        self.assertEqual(root.get("viewBox"),"10 20 840 540")
        self.assertTrue({"obs-north","obs-south"}<={e.get("id") for e in root})
        self.assertEqual(result["render_mode"],"root_xml")
        for rule in ({"coordinate_system":"root coordinates"},{"forbidden":["mask"]},
                     {"node_ids":["obs-*"]},{"viewBox":[0,0,650,430]}):
            self.assertIsNotNone(ink.svg_layout(self.src,{"output_contract":rule}))
        self.assertIsNone(ink.svg_layout(self.src,{"output_contract":{"required_files":["chart.svg"]}}))

    def test_auto_root_ids_with_private_receipt(self):
        rules = {"allowed_files":["final.svg","final.png","final.pdf"],
                 "required_files":["final.svg","final.png","final.pdf"],
                 "coordinate_system":"root","forbidden":["url(...)","transform"],
                 "ids":{"obs":"obs-{group}","se":"se-*","legend":{"001":"legend-a","003":"legend-b"}}}
        self.case.update(output_contract=rules,plot=self.cfg)
        (self.src/"task.md").write_bytes("按站号比较细颗粒物均值，标示标准误。".encode())
        self.case["plot"].pop("bind")
        (self.src/"case.json").write_bytes(json.dumps(self.case, allow_nan=False).encode())
        work = self.plan.parent/"work"
        run = subprocess.run([sys.executable,"-B",SCRIPTS/"trace_palette.py","--auto","--input",self.src,
                              "--work",work,"--output",self.dst],capture_output=True)
        packet = ink.read_json(work/"result.json")
        self.assertEqual(run.returncode,0,(run.stderr,packet["uncertainty"]))
        self.assertEqual(packet["render_mode"],"root_xml")
        self.assertEqual({p.name for p in self.dst.iterdir()},set(rules["allowed_files"]))
        nodes = {e.get("id") for e in ET.parse(self.dst/"final.svg").getroot()}
        self.assertTrue({"obs-001","se-003","legend-a","legend-b","baseline"} <= nodes)
        scrutinize(work/"ink.json",self.src,self.dst)

    def test_clean_svg_nonbar_and_default_routes(self):
        self.assertEqual(self.produce()["render_mode"],"matplotlib")
        (self.src/"layout.json").write_bytes(b"{}")
        self.cfg.update(whisker="none",view="spread")
        self.assertEqual(self.produce()["render_mode"],"root_xml")
        self.cfg.update(abscissa="hour",xunit="h",layer="site")
        for view in ("trend","relation"):
            self.cfg["view"] = view
            data = self.produce()
            root = ET.parse(self.dst/data["svg"]).getroot()
            points = [v for v in root if v.get("id","").startswith("obs-")]
            self.assertEqual(len(points),data["N"])
            self.assertTrue(all("cx" in v.attrib and "cy" in v.attrib for v in points))

    def test_pm_label_boxes_from_pdf_coordinates(self):
        axis = (10, 30, 60, 40)
        self.assertEqual(overlap_fraction(axis, (60, 30, 90, 40)), 0)
        self.assertEqual(overlap_fraction(axis, (70, 50, 80, 60)), 0)
        self.assertAlmostEqual(overlap_fraction(axis, (56, 30, 76, 40)), .2)
        self.assertEqual(overlap_fraction((15, 32, 18, 38), axis), 1)
        with self.assertRaises(ValueError):
            overlap_fraction(axis, (12, 37, 12, 42))

    def test_column_and_print_independence(self):
        result = self.produce()
        self.assertEqual(result["N"], 4)
        self.assertEqual(result["sample_bands"]["001"]["radius"], 2)
        self.assertEqual(result["omitted_rows"], [5])
        self.assertEqual(result["figure_file"], "profile.svg")
        path = self.dst / result["svg"]
        svg = path.read_text(encoding="utf-8")
        svg, hits = re.subn(r'(<g id="mark0">\s*<path d="M \S+ )\S+', r'\g<1>1000', svg)
        self.assertEqual(hits, 1)
        path.write_bytes(svg.encode())
        result["print_sha"][path.name] = ink.digest(path)
        ink.persist(self.dst, result)
        with self.assertRaisesRegex(ValueError, "柱图"):
            scrutinize(self.plan, self.src, self.dst)

    def test_negative_ozone_sqlite(self):
        db = self.src / "flux.sqlite"
        with closing(sqlite3.connect(db)) as con:
            con.execute("create table plume(site text, ozone real)")
            con.executemany("insert into plume values(?,?)", [("A", -5), ("A", -3), ("B", 2), ("B", 2)])
            con.commit()
        orig = ink.digest(db)
        self.cfg.update(dataset=db.name, db_table="plume", ordinate="ozone", yunit="nmol/m2/s", whisker="SD")
        data = self.produce()
        self.assertEqual(data["ink_sha"], orig)
        self.assertEqual(ink.digest(db), orig)
        self.assertEqual(data["sample_bands"]["A"]["mean"], -4)
        (self.dst / data["caption"]).write_bytes(b"Wrong N=40")
        with self.assertRaises(ValueError):
            scrutinize(self.plan, self.src, self.dst)

    def test_matching_views(self):
        self.cfg.update(whisker="none", view="spread")
        self.assertEqual(self.produce()["chart"], "box")
        self.cfg.update(abscissa="hour", xunit="h", layer="site")
        for view in ("trend", "relation"):
            self.cfg["view"] = view
            data = self.produce()
            self.assertEqual(data["status"], "completed")
        data["N"] += 1
        ink.persist(self.dst, data)
        with self.assertRaisesRegex(ValueError, "总样本"):
            scrutinize(self.plan, self.src, self.dst)

    def test_auto_chart_allowed_files_and_direct_review(self):
        only = {"output_contract":{"allowed_files":["sky_proof.md"]}}
        self.assertEqual(ink.figure_names(only,self.cfg,self.dst)[2],"legend.txt")
        self.case["output_contract"] = dict(required_fields=["case_id","all_present","N"],
            required_files=["chart.svg","chart.png","caption.md"],
            allowed_files=["chart.svg","chart.png","caption.md","result.json"])
        (self.src/"case.json").write_bytes(json.dumps(self.case, allow_nan=False).encode())
        task = "由 pm.csv 按 site 分组绘制 PM2.5 (ug/m3) 均值柱图，使用 SEM。"
        (self.src/"task.md").write_bytes(task.encode("utf-16"))
        cfg = ink.infer_plan(self.case,task,self.src)
        self.assertEqual((cfg["abscissa"],cfg["ordinate"],cfg["whisker"]),("site","PM2.5","SEM"))
        work = self.plan.parent/"work"
        run = subprocess.run([sys.executable,"-B",SCRIPTS/"trace_palette.py","--auto","--input",self.src,
                              "--work",work,"--output",self.dst],capture_output=True)
        self.assertEqual(run.returncode,0,(run.stderr,ink.read_json(self.dst/"result.json")))
        self.assertEqual({f.name for f in self.dst.iterdir()},{"chart.svg","chart.png","caption.md","result.json"})
        self.assertEqual(ink.read_json(self.dst/"result.json")["N"],4)
        scrutinize(work/"ink.json",self.src,self.dst)

    def test_auto_sqlite_real_columns_and_custom_chart_name(self):
        db = self.src/"monitors.sqlite"
        with closing(sqlite3.connect(db)) as con:
            con.execute("create table plume (zone text, ozone real)")
            con.executemany("insert into plume values(?,?)",[("A",8),("A",9),("B",3),("B",5)])
            con.commit()
        self.case["output_contract"] = dict(required=["N"],required_files=["wind.svg","ozone.pdf","ozone.png","caption.txt"])
        self.cfg = ink.infer_plan(self.case,"monitors.sqlite 中按 zone 比较 ozone (ppb)，误差棒用 SD。",self.src)
        self.assertEqual(self.cfg["db_table"],"plume")
        record = self.produce()
        self.assertEqual(record["svg"],"wind.svg")
        self.assertEqual(record["sample_bands"]["B"]["mean"],4)

    def test_real_sentinel_and_padded_codes(self):
        db = self.src / "particles.db"
        with closing(sqlite3.connect(db)) as c:
            c.execute("create table monitors(site text, pm real)")
            c.executemany("insert into monitors values(?,?)", [("001", 10), ("001", 12), ("001", -999)])
            c.commit()
        self.cfg.update(dataset=db.name, db_table="monitors", ordinate="pm", missing_codes=["-999", 1])
        info = self.produce()
        self.assertEqual(info["N"], 2)
        self.assertEqual(info["sample_bands"]["001"]["mean"], 11)
        self.assertEqual(info["omitted_rows"], [3])

    def test_exact_caption_counts_even_with_fresh_digest(self):
        info = self.produce()
        caption = self.dst / info["caption"]
        original = caption.read_bytes()
        for old, new in [(b"001 N=2", b"001 N=20"), (b"Missing: 1", b"Missing: 12"),
                         (b"N=4 total", b"N=14 total")]:
            with self.subTest(field=old):
                self.assertIn(old, original)
                caption.write_bytes(original.replace(old, new))
                info["print_sha"][caption.name] = ink.digest(caption)
                ink.persist(self.dst, info)
                with self.assertRaisesRegex(ValueError, "图注"):
                    scrutinize(self.plan, self.src, self.dst)

    def test_no_pie_no_implicit_aggregation(self):
        self.cfg.update(chart="pie")
        self.assertEqual(self.produce(2)["status"], "partial")
        self.cfg.pop("chart")
        self.cfg.update(view="trend", abscissa="hour", whisker="none")
        self.assertIn("趋势", self.produce(2)["uncertainty"][0])

    def test_scatter_coordinates_even_with_updated_signature(self):
        self.cfg.update(view="relation", abscissa="hour", xunit="h", layer="site", whisker="none")
        data = self.produce()
        path = self.dst / data["svg"]
        svg = path.read_text(encoding="utf-8")
        svg, hits = re.subn(r'(<g id="mark0">.*?<use [^>]*? x=")[^"]+', r'\g<1>0', svg, count=1, flags=re.S)
        self.assertEqual(hits, 1)
        path.write_bytes(svg.encode())
        data["print_sha"][path.name] = ink.digest(path)
        ink.persist(self.dst, data)
        with self.assertRaisesRegex(ValueError, "坐标"):
            scrutinize(self.plan, self.src, self.dst)

    def test_partial_before_compute(self):
        self.case["output_contract"]["required_fields"] = ["site_note"]
        with patch.object(ink, "paint", side_effect=RuntimeError("font")):
            data = self.produce(2)
        self.assertEqual(data["case_id"], self.case["case_id"])
        self.assertIn("site_note", data)
        self.assertEqual(data["status"], "partial")

    def test_help_without_science_stack(self):
        for cmd in SCRIPTS.glob("*.py"):
            result = subprocess.run([sys.executable, "-B", "-S", str(cmd), "--help"], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_utf16_vector_and_bilingual_caption(self):
        self.cfg.update(abscissa="站点 编号", ordinate="气溶胶·浓度")
        (self.src/"pm.csv").write_bytes("站点 编号,气溶胶·浓度\n001,0\n001,0\n002,8\n002,12\n".encode("utf-16"))
        self.case["output_contract"].update(required_files=["profile.svg", {"path": "/app/output/profile.pdf"},
                                                            "profile.png", "legend.txt"], required_root_keys=["all_present"])
        data = self.produce()
        self.assertTrue(data["all_present"])
        self.assertEqual(data["sample_bands"]["001"]["radius"], 0)
        self.assertTrue((self.dst/data["pdf"]).read_bytes().startswith(b"%PDF-"))
        note = (self.dst/data["caption"]).read_text(encoding="utf-8")
        self.assertIn("均值标准误", note)
        self.assertIn("standard error of the mean", note)
        self.assertIn("001 N=2", note)

    def test_stdlib_only_caption_and_wal(self):
        self.plan.write_bytes(json.dumps(self.cfg, allow_nan=False).encode("utf-16"))
        (self.src/"case.json").write_bytes(json.dumps(self.case, allow_nan=False).encode("utf-16"))
        run = subprocess.run([sys.executable, "-B", "-S", SCRIPTS/"trace_palette.py", self.plan, self.src, self.dst],
                             capture_output=True)
        self.assertEqual(run.returncode, 2)
        data = ink.read_json(self.dst/"result.json")
        self.assertEqual(data["N"], 4)
        self.assertIn("共 4 条", (self.dst/data["caption"]).read_text(encoding="utf-8"))
        self.assertFalse((self.dst/"profile.pdf").exists())
        self.cfg.update(dataset="plume.db", db_table="raw")
        with closing(sqlite3.connect(self.src/"plume.db")) as db:
            db.execute("create table raw(site text, pm real)")
        (self.src/"plume.db-wal").write_bytes(b"not merged")
        self.assertIn("WAL", self.produce(2)["uncertainty"][0])

    def test_adviser_follows_dictionary_and_rejects_alternatives(self):
        (self.src/"dictionary.json").write_text(json.dumps({"site":"ordinal","hour":"time","PM2.5":"continuous"}, allow_nan=False))
        (self.src/"case.json").write_text(json.dumps(self.case, allow_nan=False))
        cmd = [sys.executable,"-B",SCRIPTS/"trace_palette.py","wind-rose","--input",self.src,"--work",self.plan.parent/"profile"]
        run = subprocess.run(cmd,capture_output=True)
        self.assertEqual(run.returncode,0,run.stderr)
        rose = ink.read_json(self.plan.parent/"profile"/"wind_rose.json")
        self.assertEqual(rose["columns"]["site"]["role"],"ordinal")
        self.assertEqual(rose["recommendation"],"trend")
        self.assertIn("时序",rose["rejected"]["compare"])
        self.assertIn("pie",rose["rejected"])

    def test_tested_bracket_and_ci_tamper(self):
        (self.src/"pm.csv").write_bytes(b"site,PM2.5\nA,1\nA,2\nA,3\nA,4\nB,9\nB,10\nB,11\nB,12\n")
        self.cfg.update(front_test="welch",whisker="CI95",column_inches=3.4)
        result = self.produce()
        test = result["soundings"][0]["front"]
        self.assertEqual(test["method"],"Welch t")
        self.assertLess(test["p"],.01)
        self.assertIn("95%",(self.dst/result["caption"]).read_text("utf-8"))
        svg = self.dst/result["svg"]
        self.assertIn(b'id="front0"',svg.read_bytes())
        svg.write_bytes(svg.read_bytes().replace(b'id="star0"',b'id="other"'))
        result["print_sha"][svg.name] = ink.digest(svg)
        ink.persist(self.dst,result)
        with self.assertRaisesRegex(ValueError,"括号"):
            scrutinize(self.plan,self.src,self.dst)

    def test_small_groups_have_no_test(self):
        self.cfg["front_test"] = "auto"
        result = self.produce()
        self.assertIsNone(result["soundings"][0]["front"]["p"])
        self.assertNotIn(b'id="front0"',(self.dst/result["svg"]).read_bytes())
        self.assertIn("未运行检验",(self.dst/result["caption"]).read_text("utf-8"))

    def test_multigroup_diagnostics_and_posthoc(self):
        data = {str(i):[(0,z+i*7) for z in [1,2,3,4,6]] for i in range(3)}
        for method in ("tukey","dunn"):
            test = ink.sky.comparisons(data,dict(view="compare",front_test=method))
            self.assertEqual(len(test["pairs"]),3)
            self.assertTrue(all(0<=r["p"]<=1 for r in test["pairs"]))
            self.assertEqual(len(test["shapiro"]),3)
        for method in ("mann","student","auto"):
            result = ink.sky.comparisons(dict(list(data.items())[:2]),dict(view="compare",front_test=method))
            self.assertEqual(result["n"],[5,5])
            self.assertIsNotNone(result["p"])

    def test_density_histogram_and_multiframe_fault(self):
        self.cfg.update(view="shear",whisker="none",air_panels=[dict(view="bins")])
        result = self.produce()
        path = self.dst/result["svg"]
        self.assertIn(b'B-letter',path.read_bytes())
        self.assertIn(b'data:font/ttf',path.read_bytes())
        result["soundings"][1]["bands"]["PM2.5"]["n"]+=1
        ink.persist(self.dst,result)
        with self.assertRaisesRegex(ValueError,"分图"):
            scrutinize(self.plan,self.src,self.dst)
        self.cfg["air_panels"] = [dict(view="trend",abscissa="site")]
        self.assertEqual(self.produce(2)["status"],"partial")

    def test_stacked_heat_and_regression(self):
        (self.src/"pm.csv").write_bytes(b"site,PM2.5,hour\nA,1,1\nA,2,2\nA,3,3\nB,3,1\nB,4,2\nB,6,3\n")
        self.cfg.update(abscissa="hour",xunit="h",layer="site",view="strata",whisker="none",
                        air_panels=[dict(view="isotherm",layer="site"),dict(view="relation",layer="site")])
        result = self.produce()
        svg = (self.dst/result["svg"]).read_bytes()
        self.assertTrue(all(k in svg for k in (b'A-mark0',b'B-temperature',b'C-mark0band')))
        self.assertIn("95%",(self.dst/result["caption"]).read_text("utf-8"))

    def test_calendar_order_and_many_classes(self):
        rows = [f"g{i},{i+j},2025-01-{i*2+j+1:02}" for i in range(9) for j in range(2)]
        (self.src/"pm.csv").write_bytes(("site,PM2.5,date\n"+"\n".join(reversed(rows))).encode())
        res = self.produce()
        self.assertEqual(len(res["sample_bands"]),9)
        self.assertTrue(res["gray_audit"]["close_pairs"])
        self.cfg.update(abscissa="date",view="trend",whisker="none",xunit="UTC")
        self.assertEqual(self.produce()["chart"],"line")

    def test_edge_ink_and_restore(self):
        try:
            from PIL import Image
        except ImportError:
            self.fail("边墨实测需要 Pillow")
        data = self.produce()
        path = self.dst/data["png"]
        orig = path.read_bytes()
        with patch.object(ink, "paint", side_effect=RuntimeError("font")):
            after = self.produce(2)
        self.assertTrue(after["delivery_audit"]["restored"])
        self.assertEqual(path.read_bytes(), orig)
        with Image.open(path) as image:
            image.putpixel((0, 20), (0, 0, 0, 255))
            image.save(path, dpi=(320, 320))
        data["print_sha"][path.name] = ink.digest(path)
        ink.persist(self.dst, data)
        with self.assertRaisesRegex(ValueError, "边墨"):
            scrutinize(self.plan, self.src, self.dst)


if __name__ == "__main__":
    unittest.main()
