"""Small, in-memory regressions for provenance and local claim attribution."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import science_guard as guard
from talk_lens import citation_match


class ClaimEvidence(unittest.TestCase):
    def validate(self, quote, **changes):
        pages = changes.pop("pages", [quote])
        row = dict(point="Results across conditions", role="result", quote=quote,
                   leaf=1, speech="Explain the scope before interpreting the results.")
        row.update(changes)
        kpi = row.get("kpi", [])
        warnings = []
        evidence = guard.check_science(row, pages, citation_match, [kpi] if isinstance(kpi, str) else kpi, warnings)
        return warnings, evidence

    def test_measurement_dictionary_and_aliases(self):
        units = ("% ‰ 个百分点 百分点 fold 倍 °C ℃ °F K ms s min h d µL mL L g/L mg/L µg/L ng/mL "
                 "g/m³ µg/m³ mg/m³ mol/L mM µM mol/m²/s t/ha kg/ha kg g mg µg ng nm µm mm cm m km "
                 "m/s m³/s V mV mA/cm² mA/cm2 A mA µA W J eV Pa kPa hPa MPa Hz rpm ppm ppb SPAD NTU S/cm nmol/m2/s")
        for unit in units.split() + ["percentage points"]:
            with self.subTest(unit=unit):
                self.assertEqual(guard.QUANTITY.findall("45 " + unit), [("45", unit)])
        self.validate("Measured 45 μg/m³.", facts=["45 µg/m3"])
        for initial, changed in (("min", "h"), ("°C", "K"), ("t/ha", "kg/ha"), ("ppb", "ppm"), ("mA/cm²", "mA")):
            with self.subTest(initial=initial), self.assertRaisesRegex(ValueError, "数值或单位"):
                self.validate("实验组 45 " + initial, air_limit="实验组 45 " + changed)

    def test_only_explicit_speaker_timing_is_exempt(self):
        quote = "Recovery took 15 s."
        self.assertEqual(guard.measurements("Panel 1 A and Group 2 C measured 1.4 mA."), ["1.4 mA"])
        self.validate(quote, speech="Fig. 1 Table 2 Slide 3 Group 2 C Group 2 A Panel 1 A 2024 3 groups. Spend 30 s. Allow 45 s. 讲解 30 秒。")
        with self.assertRaisesRegex(ValueError, "数值或单位"):
            self.validate(quote, speech="Recovery instead took 30 s.")
        with self.assertRaisesRegex(ValueError, "数值或单位"):
            self.validate(quote, speech="The change was −15.")

    def test_prior_attribution_and_comparison(self):
        refs = "(Smith et al., 2021; Li et al., 2022)"
        self.validate("Our method reached 91.4% against a baseline of 72.0% " + refs, facts=["91.4%"])
        self.validate("与前人基线（72.0%）相比，本方法达到 91.4%。", point="本方法达到 91.4%")
        self.validate(refs, role="prior", credit=["Smith et al. (2021)", "Li et al. (2022)"])
        with self.assertRaisesRegex(ValueError, "基线"):
            self.validate("Smith et al. reported 72.0%.")
        for old in ("A previous study reported a baseline of 72.0%.",
                    "In an earlier study the response was 72.0%.", "表1前人研究报告了 72.0%。"):
            with self.subTest(quote=old), self.assertRaisesRegex(ValueError, "基线"):
                self.validate(old)
        with self.assertRaisesRegex(ValueError, "归属"):
            self.validate(refs, role="prior", credit="Jones et al. (2021)")

    def test_local_group_assignment_all_text_fields(self):
        for a, b in [("新方法", "传统热解"), ("Solvent-assisted", "Conventional pyrolysis"),
                     ("East", "West"), ("Irrigated", "Rainfed"), ("F07", "PV-007"), ("Station A", "Station B"), ("α", "β"), ("F07", "PV‑007")]:
            quote = a + " 91.4%, " + b + " 72.0%."
            self.validate(quote, facts=[a + " 91.4%", b + " 72.0%"])
            for field in ("point", "facts", "kpi", "speech"):
                swapped = a + " 72.0%"
                with self.subTest(subject=a, field=field), self.assertRaisesRegex(ValueError, "互换"):
                    self.validate(quote, **{field: [swapped] if field == "facts" else swapped})
        quote = "Rainfall was 21 mm at Station A and 15 mm at Station B."
        self.validate(quote, point="Station A recorded 21 mm", facts=["Rainfall at Station B was 15 mm"])
        for mismatch in ("Station A recorded 15 mm", "Rainfall at Station B was 21 mm"):
            with self.subTest(mismatch=mismatch), self.assertRaisesRegex(ValueError, "互换"):
                self.validate(quote, point=mismatch)
        self.validate("New method 91.4%, baseline 72.0%.", point="New method improved from 72.0% to 91.4%")
        with self.assertRaisesRegex(ValueError, "互换"):
            self.validate("East and West reached 91.4% and 72.0%, respectively.", facts=["West 91.4%"])

    def test_grid_codes_units_and_translated_row_order(self):
        quote = "PV-007 produced 5.2 t/ha, followed by F07 at 3.1 t/ha."
        for patch in (dict(grid=[["站点","浓度"],["Station A","1 ppb"]]),
                      dict(bars=dict(levels=["Station A"],values=[1],unit="ppb"))):
            with self.subTest(subset=patch), self.assertRaises(ValueError):
                self.validate("Station A had 7 ppb; Station B had 1 ppb.", **patch)
        header = ["试验编号", "产量 (t/ha)"]
        warnings, _ = self.validate(quote, grid=[header, ["PV-007", "5.20"], ["F07", "3.1"]])
        self.assertTrue(any("跨语言" in message for message in warnings))
        for changed in (["PV-008", "5.2"], ["PV-007", "3.1"], ["PV-007", "5.2 kg/ha"]):
            with self.subTest(row=changed), self.assertRaises(ValueError):
                self.validate(quote, grid=[header, changed, ["F07", "3.1"]])
        quote = "Irrigated yield was 5.2 t/ha and Rainfed yield was 3.1 t/ha."
        columns = ["指标", "Irrigated", "Rainfed"]
        self.validate(quote, grid=[columns, ["产量", "5.2 t/ha", "3.1 t/ha"]])
        with self.assertRaises(ValueError):
            self.validate(quote, grid=[columns, ["产量", "3.1 t/ha", "5.2 t/ha"]])
        self.validate(quote, grid=[header, ["灌溉", "5.2"], ["雨养", "3.1"]])
        with self.assertRaises(ValueError):
            self.validate(quote, grid=[header, ["灌溉", "3.1"], ["雨养", "5.2"]])

    def test_two_axis_chart_bindings_and_precision(self):
        quote = "Day: East 7.0 ppb, West 8 ppb. Night: East 5 ppb, West -9 ppb."
        chart = dict(levels=["East", "West"], unit="ppb",
                     series=[dict(name="Day", values=["7.0", "8"]), dict(name="Night", values=[5, -9])])
        self.validate(quote, bars=chart)
        for values in ([5, 8], [8, "7.0"], ["7.0", 9]):
            chart["series"][0]["values"] = values
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, "分组与柱值"):
                self.validate(quote, bars=chart)

    def test_local_polarity_uses_shared_subjects(self):
        for quote, wrong, right in [
            ("Yield significantly increased, but scale-up above 50 mL remains to be tested.",
             "Scale-up above 50 mL was verified.", "Yield significantly increased."),
            ("The perimeter was not evaluated.", "The perimeter was confirmed.", "The throughput was confirmed."),
            ("No significant difference in yield was found.", "Yield significantly improved.", "Yield was not significant."),
            ("A single device achieved 91.4%.", "Mean device efficiency reached 91.4%.", "A single device reached 91.4%."),
            ("产率显著提高，超过 50 mL 放大尚未测试。", "超过 50 mL 放大已完成验证", "产率显著提高"),
            ("单站点浓度为 45 ppb。", "站点平均浓度为 45 ppb", "单站点测得 45 ppb"),
            ("单器件效率达到 21%。", "器件平均效率达到 21%", "单器件效率达到 21%"),
        ]:
            with self.subTest(source=quote):
                self.validate(quote, speech=right)
                with self.assertRaisesRegex(ValueError, "限定条件"):
                    self.validate(quote, speech=wrong)

    def test_cross_page_rounding_and_audit(self):
        main, other = "Current efficiency reached 91.4%.", "Control efficiency was 72.0%."
        operands = {"a": "91.40", "b": dict(value="72.00", unit="%", leaf=2, quote=other, aggregation="mean")}
        delta = dict(rule="abs(-a + b)", readings=operands, answer="19.40", unit="percentage points")
        relative = dict(rule="round((a/b - 1) * 100, 2)", readings=operands, answer="26.94", unit="%")
        _, trail = self.validate(main, pages=[main, other], drift_math=[delta, relative], facts=["19.4 个百分点", "26.94%"])
        self.assertEqual(trail[1]["recomputed"], "26.94")
        self.assertEqual(trail[0]["operands"]["b"]["leaf"], 2)
        self.assertEqual(trail[0]["operands"]["b"]["value"], "72.00")
        with self.assertRaisesRegex(ValueError, "引文"):
            self.validate(main, pages=[main, "Unrelated text"], drift_math=[delta])

    def test_formula_disallows_spoofing_and_unsafe_nodes(self):
        quote = "Active 91.4%, control 72.0%."
        item = dict(rule="a-b", readings=dict(a="91.4", b="72.0"), answer="19.4", unit="个百分点")
        for patch in (dict(rule="__import__('os')"), dict(rule="a**b"), dict(rule="a-b+2"), dict(answer="18.3"),
                      dict(readings=dict(a=91.4, b=71), answer=20.4),
                      dict(readings=dict(a=91.4, b=dict(value=72, unit="ppm"))),
                      dict(readings=dict(a=dict(value=91.4, aggregation="single"), b=dict(value=72, aggregation="mean")))):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.validate(quote, drift_math=[dict(item, **patch)])
        with self.assertRaisesRegex(ValueError, "单位"):
            self.validate("Active 91.4 min, control 72.0 h.", drift_math=[item])
        with self.assertRaises(ValueError):
            self.validate("Fig. 1. Results: Active 91.4%.", drift_math=[dict(item, readings=dict(a=91.4, b=1), answer=90.4)])

    def test_doubling_threshold_with_and_without_formula(self):
        for value in ("19.4", "19.5"):
            quote = "Active " + value + " mg/L, control 10 mg/L."
            item = dict(rule="a/b", readings=dict(a=value, b=10), answer=str(float(value)/10), unit="fold")
            for rules in ([], [item]):
                with self.subTest(value=value, rules=rules):
                    if value == "19.4":
                        with self.assertRaisesRegex(ValueError, "翻倍"):
                            self.validate(quote, point="The concentration doubled", drift_math=rules)
                    else:
                        self.validate(quote, point="浓度翻倍", drift_math=rules)
