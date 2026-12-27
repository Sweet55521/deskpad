"""用彼此隔离的观测批次核验样式、素材交接和公开交付。"""
import hashlib
import json
import os
from decimal import Decimal
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from xml.etree import ElementTree as X

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
from flight_io import contract, evidence
from motif_guard import normalize_palette, prop, review, settings
from pigment_math import pixel_record

STYLE = {
    "palette": ["#0072B2", "#D55E00"], "font_family": "Arial", "font_sizes": {"label": 16},
    "text_color": "#172F40", "connector_color": "#35485A", "stroke_width": 1.5,
    "connector_width": 3, "corner_radius": 7,
}
GLASS = "M5 3 H19 V27 Q12 39 5 27 Z"
TUBE = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 36">
<path id="glass" d="{GLASS}" fill="#4BBFD9" stroke="#225577"/></svg>"""
WIND = "M230 70 H315"
FILES = ["figures/series_a.svg", "figures/series_b.svg", "result.json"]


def svg(contents, canvas='viewBox="0 0 520 220"'):
    return f'<svg xmlns="http://www.w3.org/2000/svg" {canvas}>{contents}</svg>'


def panel(rgb="255,70,0", reading=10):
    return svg(f"""
    <defs><marker id="tip" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
    <path d="M0 0 L7 4 L0 8 Z"/></marker></defs>
    <g id="tube">
      <rect x="20" y="34" width="48" height="72" fill="gray"/>
      <text id="caption" x="90" y="72">Sample <tspan>tube</tspan></text>
      <g transform="translate(0,0)"><text x="18" y="160">5 mW</text></g>
      <path id="wind" d="{WIND}" stroke="black" fill="none" stroke-dasharray="6 3" marker-end="url(#tip)"/>
    </g>
    <g opacity=".8">
      <rect id="n" data-slot="0" x="315" y="36" width="164" height="68"
            fill="rgba({rgb},0.5)" fill-opacity=".4" stroke="#364456" opacity=".75"/>
      <text id="reading" x="335" y="75">{reading} mg</text>
    </g>""")


def write(path, data):
    if not isinstance(data, str):
        data = json.dumps(data, ensure_ascii=False, allow_nan=False)
    path.write_bytes(data.encode("utf-8"))


def label(node):
    return "".join(node.itertext())


class HandoffAndStyles(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=ROOT, prefix="series_")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.batch("first")

    def batch(self, name, **case):
        base = self.root / name
        self.inbox, self.work, self.out = base / "input", base / "work", base / "output"
        self.inbox.mkdir(parents=True)
        write(self.inbox / "case.json", dict(case_id=name, **case))

    def series(self, counts=None):
        write(self.inbox / "case.json", {"case_id": "pair", "output_contract": {"required_files": FILES}})
        write(self.inbox / "series_a.svg", panel())
        write(self.inbox / "series_b.svg", panel("0,190,230", 11))
        write(self.inbox / "tube.svg", TUBE)
        write(self.inbox / "style.json", STYLE)
        write(self.inbox / "assets_map.json", {"assets": {"tube": {"file": "tube.svg"}},
              "required_counts": counts if counts is not None else {"tube": {"series_a": 1, "series_b": 1}}})
        write(self.inbox / "terms.csv", "\nvariant,preferred,note\n\nSample tube,Inlet tube,approved\n\n")

    def launch(self, ok=True):
        options = ["--auto", "--input", self.inbox, "--work", self.work, "--output", self.out]
        env = dict(os.environ, TMP=str(self.root), TEMP=str(self.root), TMPDIR=str(self.root))
        for script in ("vector_dye.py", "motif_guard.py") if ok else ("vector_dye.py",):
            run = subprocess.run([sys.executable, "-B", SCRIPTS / script, *options], env=env,
                                 cwd=ROOT, capture_output=True, timeout=60)
            receipt = self.out / "result.json"
            self.assertTrue(receipt.is_file(), run.stderr)
            result = json.loads(receipt.read_bytes())
            self.assertEqual(run.returncode, 0 if ok else 2, (script, result["uncertainty"], run.stderr))
            self.assertEqual(result["status"], "completed" if ok else "partial")
        return result

    def figure(self, name):
        root = X.parse(self.out / name).getroot()
        return root, {n.get("id"): n for n in root.iter() if n.get("id")}

    def assert_station(self, result, name, reading):
        root, ids = self.figure(name)
        report = result["panels"][name]
        self.assertEqual([b["observed"] for b in report["beacons"]], [1])
        self.assertEqual(report["terms"], {"Sample tube": 1})
        self.assertEqual(label(ids["caption"]), "Inlet tube")
        self.assertEqual(label(ids["reading"]), reading)
        self.assertEqual(prop(ids["caption"], "font-family"), "Arial")
        self.assertEqual(prop(ids["caption"], "font-size"), "16")
        self.assertEqual(prop(ids["caption"], "fill"), STYLE["text_color"])
        wind = ids["wind"]
        self.assertEqual([prop(wind, k) for k in ("d", "stroke-dasharray", "marker-end")],
                         [WIND, "6 3", "url(#tip)"])
        self.assertEqual(prop(wind, "stroke"), STYLE["connector_color"])
        self.assertEqual(float(prop(wind, "stroke-width")), 3)
        node = ids["n"]
        self.assertEqual(prop(node, "fill"), "#0072B2")
        self.assertNotEqual(prop(node, "stroke"), prop(node, "fill"))
        self.assertEqual(float(prop(node, "stroke-width")), 1.5)
        self.assertEqual(float(prop(node, "rx")), 7)
        self.assertEqual(Decimal(prop(node, "fill-opacity")), Decimal(".2"))
        self.assertEqual(Decimal(prop(node, "opacity")), Decimal(".75"))
        self.assertEqual(Decimal(report["effective_opacity"]["n"]), Decimal(".12"))
        uses = root.findall(".//{*}use")
        self.assertEqual(len(uses), 1)
        symbol = ids[uses[0].get("href").removeprefix("#")]
        self.assertTrue(symbol.tag.endswith("}symbol"))
        self.assertEqual(symbol.find("{*}path").get("d"), GLASS)

    def test_series_aliases_dashed_endpoints_and_both_count_orders(self):
        for i, counts in enumerate((None, {"figures/series_a.svg": {"tube": 1}, "series_b.svg": {"tube": 1}},
                                    {"tube": 2})):
            with self.subTest(counts=counts):
                self.batch(f"pair-{i}")
                self.series(counts)
                result = self.launch()
                self.assertEqual(set(result["panels"]), set(FILES[:2]))
                for name, reading in zip(FILES, ("10 mg", "11 mg")):
                    self.assertFalse((self.out / Path(name).name).exists())
                    self.assert_station(result, name, reading)

    def test_wrong_per_panel_counts_fail_even_if_series_total_matches(self):
        self.series({"tube": {"series_a": 2, "series_b": 0}})
        self.assertIn("实例数", str(self.launch(False)["uncertainty"]))

    def test_explicit_colors_win_and_unindexed_identity_survives_source_color_changes(self):
        write(self.inbox / "style.json", dict(STYLE, identity_colors={"locked": "rgba(18,52,86,.25)"},
              color_remapping={"#aBc": "#228844"}, color_map={"#123": "#F19100"},
              class_colors={"coast": "#845ECC"}, role_colors={"port": "#998811"}))
        for name, raw in (("a", "red"), ("b", "lime")):
            write(self.inbox / (name + ".svg"), svg(f"""
            <style>.old {{ fill:rgb(170,187,204) }}</style>
            <circle id="locked" cx="35" cy="40" r="16" fill="rgba(170,187,204,.5)" fill-opacity=".4" data-slot="1"/>
            <circle id="mapped" class="old" cx="90" cy="40" r="16" data-role="accent"/>
            <circle id="classed" class="coast" cx="145" cy="40" r="16" fill="#abc"/>
            <circle id="named" data-node="port" cx="200" cy="40" r="16" fill="#abc"/>
            <circle id="indexed" data-index="1" cx="255" cy="40" r="16"/>
            <circle id="stable" cx="310" cy="40" r="16" fill="{raw}"/>
            <circle id="alias" cx="365" cy="40" r="16" fill="#112233" data-slot="0"/>
            <circle data-node="ridge" cx="420" cy="40" r="16" fill="{raw}"/>
            <circle class="summit" cx="475" cy="40" r="16" fill="{raw}"/>
            <text x="12" y="115">Site {name}</text>"""))
        self.launch()
        stable = []
        for file in ("a.svg", "b.svg"):
            root, ids = self.figure(file)
            self.assertEqual([prop(ids[k], "fill") for k in ("locked", "mapped", "classed", "named", "indexed")],
                             ["#123456", "#228844", "#845ECC", "#998811", "#D55E00"])
            self.assertEqual(Decimal(prop(ids["locked"], "fill-opacity")), Decimal(".05"))
            self.assertEqual(prop(ids["alias"], "fill"), "#F19100")
            stable.append([prop(n, "fill") for n in (ids["stable"], root.find("{*}circle[@data-node='ridge']"),
                                                    root.find("{*}circle[@class='summit']"))])
        self.assertEqual(stable[0], stable[1])
        self.assertTrue(set(stable[0]).issubset(STYLE["palette"]))

    def test_custom_palette_and_validated_terms_with_reordered_headers(self):
        write(self.inbox / "site.svg", svg('<text x="20" y="45">Old</text>'))
        write(self.inbox / "style.json", {"palette": {"cloud": "#def"}, "font_size": 17})
        write(self.inbox / "terms.csv", "\nnote,STANDARD,Alias\n1,New,Old\n")
        self.launch()
        p = SimpleNamespace(job=self.work / "isobars.json", inbox=self.inbox, out=self.out)
        cfg, terms = settings(p)
        self.assertIn("cloud", cfg["extra_palette"])
        self.assertEqual(terms, {"Old": "New"})
        self.assertEqual(float(cfg["sizes"]["label"]), 17)
        self.assertEqual(normalize_palette(STYLE["palette"])["accent"][0], "#D55E00")
        with self.assertRaises(ValueError):
            normalize_palette({"cloud": "broken-ink"})
        for bad in ("Old,New\nOld,Other", "Old,", ",New"):
            write(self.inbox / "terms.csv", "raw,canonical\n" + bad + "\n")
            with self.assertRaises(ValueError):
                settings(p)

    def test_unicode_formula_boundaries_font_shorthand_attribute_css_and_curves(self):
        write(self.inbox / "terms.csv", "Before,After,note\nSample tube,Inlet tube,cross-span\nCO,Carbon,gas\nPM,Dust,particle\n")
        curve = "M250 110 A25 15 0 0 1 300 110 S340 140 355 110 T390 110 a15 8 0 0 0 30 0 s20 10 30 0 t20 0"
        write(self.inbox / "a.svg", svg(f"""
            <style>[data-role="node"] {{ fill: rgba(0,0,0,.5) }} rect[data-slot="0"] {{ fill-opacity:.4 }}</style>
            <text id="title" style="font:italic bold 24px/1.2 Arial" x="12pt" y="3pc">Sample <tspan>tube</tspan></text>
            <text id="sample" x="1cm" y="105">CO 10 mg</text>
            <rect data-role="node" data-slot="0" id="box" x="12px" y="140" width="20mm" height="28"/>
            <path id="curve" fill="none" stroke="navy" d="{curve}"/>""", 'width="6in" height="60mm"'))
        protected = ["CO2 10 mg", "CO₂ 10 mg", "CO²⁺ 5 mg", "CO<tspan baseline-shift=\"sub\">2</tspan> 5 mg",
                     "COD 9 mg", "PM2.5 PM10 αCO COβ"]
        write(self.inbox / "b.svg", svg("".join(f'<text x="20" y="{28+32*i}">{s}</text>' for i, s in enumerate(protected))))
        result = self.launch()
        self.assertTrue(any("曲线" in w or "弧线" in w for w in result["warnings"]))
        _, ids = self.figure("a.svg")
        self.assertEqual(label(ids["title"]), "Inlet tube")
        self.assertEqual(prop(ids["title"], "font-size"), "22")
        self.assertEqual(label(ids["sample"]), "Carbon 10 mg")
        self.assertEqual(Decimal(prop(ids["box"], "fill-opacity")), Decimal(".2"))
        self.assertEqual(ids["curve"].get("d"), curve)
        b, _ = self.figure("b.svg")
        self.assertEqual([label(n) for n in b.findall(".//{*}text")],
                         [label(X.fromstring(f"<text>{s}</text>")) for s in protected])
        self.assertEqual(b.find(".//{*}tspan").get("baseline-shift"), "sub")

    def test_group_id_collision_local_replacement_and_nested_annotation(self):
        self.series()
        result = self.launch()
        self.assert_station(result, FILES[0], "10 mg")
        root, ids = self.figure(FILES[0])
        self.assertEqual(len(ids), len([n for n in root.iter() if n.get("id")]))
        group = ids["tube"]
        self.assertIsNone(group.find("{*}rect"))
        use = group.find("{*}use[@data-asset='tube']")
        self.assertTrue(use.get("href").startswith("#beacon-"))
        self.assertEqual(tuple(float(use.get(k)) for k in ("x", "y", "width", "height")), (20, 34, 48, 72))
        self.assertEqual(group.find("{*}g[@transform='translate(0,0)']/{*}text").text, "5 mW")
        self.assertIsNotNone(ids["caption"].find("{*}tspan"))
        args = SimpleNamespace(job=self.work / "isobars.json", inbox=self.inbox, out=self.out)
        cfg, terms = settings(args)
        src, dst = self.inbox / "series_a.svg", self.out / FILES[0]
        self.assertEqual(review(src, dst, cfg, terms, result["panels"][FILES[0]]), [])
        use.set("width", "40")
        X.ElementTree(root).write(dst, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "几何"):
            review(src, dst, cfg, terms)

    def test_multi_shape_placeholder_uses_local_bounds_and_avoids_reserved_symbol_id(self):
        reserved = "beacon-" + hashlib.sha256(b"tube.svg").hexdigest()[:12]
        write(self.inbox / "assets_map.json", {"tube": "tube.svg", "required_counts": {"tube": 1}})
        write(self.inbox / "tube.svg", TUBE)
        write(self.inbox / "station.svg", svg(f"""
            <defs><symbol id="{reserved}" viewBox="0 0 2 2"><circle cx="1" cy="1" r="1"/></symbol></defs>
            <g data-asset="tube" transform="translate(40 30)">
              <circle cx="30" cy="25" r="10"/>
              <ellipse cx="30" cy="45" rx="8" ry="12"/>
              <polygon points="20,58 40,58 30,66"/>
              <path d="M20 68 H40 V75 H20 Z" fill="gray"/>
              <text x="60" y="45">Old sampler</text>
              <line id="flow" x1="170" y1="44" x2="280" y2="44" stroke="navy"/>
            </g>"""))
        self.launch()
        root, ids = self.figure("station.svg")
        self.assertIn(reserved, ids)
        group = root.find("{*}g[@data-asset='tube']")
        self.assertEqual(group.get("transform"), "translate(40 30)")
        self.assertEqual([n.tag.rsplit("}", 1)[-1] for n in group], ["use", "text", "line"])
        use = group[0]
        self.assertEqual(use.get("data-asset"), "tube")
        self.assertNotEqual(use.get("href"), "#" + reserved)
        self.assertEqual(tuple(float(use.get(k)) for k in ("x", "y", "width", "height")), (20, 15, 20, 60))
        self.assertEqual(ids[use.get("href")[1:]].find("{*}path").get("d"), GLASS)
        self.assertEqual(ids["flow"].get("x2"), "280")

    def test_required_but_unbound_asset_cannot_silently_disappear(self):
        write(self.inbox / "c.svg", svg('<text x="18" y="45">14 mg</text>'))
        write(self.inbox / "assets_map.json", {"assets": {"tube": {"file": "lost.svg"}},
                                               "required_counts": {"c": {"tube": 1}}})
        self.assertRegex(str(self.launch(False)["uncertainty"]), r"素材|实例数|lost\.svg")

    def test_clean_handoff_reuses_vectors_and_blocks_missing_or_damaged_sources(self):
        self.series()
        self.launch()
        previous = self.out
        exported = json.loads((previous / "assets_map.json").read_bytes())
        asset = exported["assets"]["tube"]
        self.assertEqual(asset["file"], "tube.svg")
        self.assertEqual(asset["viewBox"], "0 0 24 36")
        self.assertIn(GLASS, asset["inline_svg"])
        self.assertEqual(asset["sha256"], hashlib.sha256(TUBE.encode()).hexdigest())
        self.assertTrue(asset["symbol_id"].startswith("beacon-"))
        self.assertEqual(exported["required_counts"], {"tube": {"series_a": 1, "series_b": 1}})
        target = "figures/series_c.svg"
        for mode in ("inline", "file", "missing", "tampered", "local_first", "front_lock"):
            with self.subTest(mode=mode):
                flags = {"front_lock": True} if mode == "front_lock" else {"inherit": True}
                self.batch(mode, output_contract={"required_files": [target, "result.json"]}, **flags)
                for config in ("style.json", "assets_map.json", "terms.csv"):
                    shutil.copyfile(previous / config, self.inbox / config)
                write(self.inbox / "series_c.svg", panel("50,90,130", 14))
                if mode in ("file", "local_first"):
                    write(self.inbox / "tube.svg", TUBE)
                if mode in ("missing", "tampered", "local_first"):
                    path = self.inbox / "assets_map.json"
                    changed = json.loads(path.read_bytes())
                    row = changed["assets"]["tube"]
                    if mode == "missing":
                        del row["inline_svg"]
                    else:
                        row["inline_svg"] = row["inline_svg"].replace(GLASS, "M0 0 L1 1")
                    write(path, changed)
                if mode in ("missing", "tampered"):
                    self.assertRegex(str(self.launch(False)["uncertainty"]), r"素材|快照|指纹|sha256|tube\.svg")
                else:
                    self.assert_station(self.launch(), target, "14 mg")
                    if mode == "front_lock":
                        for name in ("style.json", "assets_map.json"):
                            self.assertEqual((self.out / name).read_bytes(), (previous / name).read_bytes())

    def test_only_affirmative_missing_figures_become_radar_requests(self):
        write(self.inbox / "a.svg", panel())
        write(self.inbox / "task.md", """请补绘 `c.svg`。请新增 `a.svg`。
不要新增 bad.svg。无需补绘 old.svg。禁止新增 x.svg。
Do not add no.svg. Never create never.svg.
""")
        result = self.launch(False)
        self.assertEqual(result["pending"], ["c.svg"])
        self.assertEqual([row["plate"] for row in result["squall_calls"]], ["c.svg"])
        self.assertEqual(json.loads((self.work / "isobars.json").read_bytes())["wanted"], ["c.svg"])

    def test_activation_and_inhibition_keep_separate_marker_inks(self):
        colors = {"activation": "#12745C", "inhibition": "#AA3840"}
        write(self.inbox / "style.json", dict(STYLE, effect_colors=colors))
        write(self.inbox / "wind.svg", svg("""
            <defs><marker id="promote"><path d="M0 0 L7 4 L0 8 Z" fill="red"/></marker>
            <marker id="block"><path d="M1 0 V8" fill="none" stroke="navy"/></marker></defs>
            <line id="up" x1="25" y1="50" x2="210" y2="50" data-effect="activation" marker-end="url(#promote)"/>
            <path id="down" d="M25 110 H210" fill="none" stroke="red" data-effect="inhibition" marker-end="url(#block)"/>
            <text x="25" y="165">Exchange</text>"""))
        self.launch()
        _, ids = self.figure("wind.svg")
        for edge, marker, channel, effect in (("up", "promote", "fill", "activation"),
                                             ("down", "block", "stroke", "inhibition")):
            self.assertEqual(prop(ids[edge], "stroke"), colors[effect])
            self.assertEqual(prop(ids[edge], "marker-end"), f"url(#{marker})")
            self.assertEqual(prop(ids[marker][0], channel), colors[effect])

    def test_card_requests_keep_empty_rectangles_and_do_not_borrow_neighbor_geometry(self):
        for mode in ("data-icon", "icon_bindings", "absent"):
            with self.subTest(mode=mode):
                self.batch(mode)
                write(self.inbox / "tube.svg", TUBE)
                write(self.inbox / "assets_map.json", {"tube": "tube.svg"})
                if mode=="absent":
                    chart = '<g id="tube"><text x="14" y="40">Station</text></g><g><circle cx="300" cy="120" r="22"/></g>'
                else:
                    attr = 'data-icon="tube"' if mode=="data-icon" else ""
                    if mode=="icon_bindings":
                        write(self.inbox / "style.json", {"icon_bindings": {"dock": {"symbol": "tube", "size": 16}}})
                    chart = f'<g><rect id="dock" {attr} x="40" y="40" width="80" height="64"/><text x="150" y="76">Dock</text></g>'
                write(self.inbox / "site.svg", svg(chart))
                if mode=="absent":
                    self.assertIn("占位", str(self.launch(False)["uncertainty"]))
                else:
                    self.launch()
                    root, ids = self.figure("site.svg")
                    self.assertTrue(ids["dock"].tag.endswith("}rect"))
                    self.assertIsNotNone(root.find(".//{*}use[@data-card='dock']"))

    def test_inheritance_in_explicit_plan_and_historical_lock_both_apply(self):
        self.series()
        self.launch()
        previous = self.out
        self.batch("supplement", required_files=["figures/series_c.svg", "result.json"])
        for config in ("style.json", "assets_map.json", "terms.csv"):
            shutil.copyfile(previous / config, self.inbox / config)
        write(self.inbox / "series_c.svg", panel(reading=14))
        self.work.mkdir()
        job = self.work / "plan.json"
        write(job, {"inherit": True})
        for script in ("vector_dye.py", "motif_guard.py"):
            result = subprocess.run([sys.executable, "-B", SCRIPTS / script, job, self.inbox, self.out],
                                    cwd=ROOT, capture_output=True, timeout=60,
                                    env=dict(os.environ, TMP=str(self.root), TEMP=str(self.root), TMPDIR=str(self.root)))
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_station(json.loads((self.out / "result.json").read_bytes()), "figures/series_c.svg", "14 mg")
        write(self.inbox / "case.json", {"case_id": "lock", "front_lock": True})
        write(job, {"panels": ["series_c.svg"], "front_lock": {"style.json": "0"*64}})
        with self.assertRaisesRegex(ValueError, "指纹"):
            settings(SimpleNamespace(job=job, inbox=self.inbox, out=self.out))

    def test_partial_line_renderer_uses_next_engine_or_warns(self):
        from unittest.mock import patch
        from pigment_math import preview
        source = self.inbox / "wind.svg"
        write(source, panel())
        for backup in (True, False):
            def render(engine, text):
                if engine=="PyMuPDF" or (backup and engine=="resvg-py"):
                    return b"decoded preview"
                raise ImportError(engine)
            with patch("pigment_math.render", side_effect=render) as spy, \
                 patch("pigment_math.line_features", return_value=(False, False)), \
                 patch("pigment_math.pixel_record", return_value={"pixels": [2, 2]}):
                row = preview(source)
            order = ["PyMuPDF", "CairoSVG", "resvg-py", "rsvg-convert"]
            self.assertEqual([c.args[0] for c in spy.call_args_list], order[:3] if backup else order)
            self.assertEqual(row["engine"], "resvg-py" if backup else "PyMuPDF")
            if not backup:
                self.assertIn("箭头", row["caution"])

    def test_nested_result_contract_and_private_contact_sheet(self):
        write(self.inbox / "series_a.svg", panel())
        write(self.inbox / "series_b.svg", panel("0,190,230", 11))
        public = [*FILES, "synoptic_brief.md"]
        case = {"case_id": "screen", "required_files": FILES, "output_contract": {
            "allowed_files": public, "result_json": {"required_fields": ["panels", "status", "case_id"],
            "properties": {"status": {"type": "string", "enum": ["completed", "partial"]}}}}}
        write(self.inbox / "case.json", case)
        keys, names = contract(case)
        self.assertEqual(keys, {"panels", "status", "case_id"})
        self.assertEqual(set(names), set(FILES))
        for key in ("required_figures", "required_outputs"):
            self.assertEqual(contract({key: FILES[:2]})[1], FILES[:2])
        report = self.launch()
        self.assertTrue(report["contract_valid"])
        valid, audit = evidence(case, self.out, dict(report, status=123))
        self.assertFalse(valid)
        self.assertIn("status", audit["invalid_fields"])
        self.assertEqual({p.relative_to(self.out).as_posix() for p in self.out.rglob("*") if p.is_file()}, set(public))
        sheet = "vector-review/contact_sheet.png"
        self.assertIn(sheet, (self.out / "synoptic_brief.md").read_text("utf-8"))
        width, height = pixel_record((self.work / sheet).read_bytes())["pixels"]
        self.assertGreater(width, 2 * height)


if __name__ == "__main__":
    unittest.main()
