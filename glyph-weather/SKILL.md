---
name: glyph-weather
description: Correct, translate, and typeset labels on meteorological and atmospheric science figures using full-canvas image editing, lossless SVG text patches, and blind character-level verification.
---
# Glyph-Weather · Synoptic and atmospheric figure lettering

Keep `/input` read-only. Store all drafts, plans, crops and audit traces in `/app/work`.
Budget at most 32 tool calls, 630 seconds and two targeted repair rounds.
Check the mounted tools for image editing (`EDIT`) and image reading (`VISION`) separately.

## 1. Chart intake and occurrence plan

```sh
export PYTHONDONTWRITEBYTECODE=1
S=/skills/glyph-weather
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/label_budget.py" inspect --input /input --work /app/work --output /app/output
```

Read `case.json`, the named task file or `task.md`, capability and font rules, and JSON, CSV or Markdown glossaries.
Check `inspect_report.json` for figure size, scenario, language, protected terms, resources and output contract.
Use `ink.starter.json` to prepare `/app/work/ink.json`. Preserve any hand edits and resolve `needs_manual_plan` before dispatch.

```json
{"image":"original.png","target_language":"keep","labels":[{"id":"upwind","panel_anchor":"A, above the wind arrow","box":[30,14,155,46],"source_text":"Aersol","target_text":"Aerosol","keep_others":true}]}
```

- Trace each flowchart branch and panel. Give every visible occurrence of a repeated glossary term its own `id` and `box`.
- Anchor a single correction to its panel and nearest feature. Set `keep_others: true` to freeze the other occurrences.
- Log protected English labels with `action: "retain"` for separate crops and verbatim checks. Leave them out of replacement actions.
- For a task-authorized exception, set `override_protected: true`, an explicit target and a `panel_anchor` or `region`. Check `scoped_overrides`.
- Log confirmed absences with `not_in_figure: true`. Exclude them from edit prompts and readback.
- Delete only on explicit authorization. Set `delete: true` and `target_text: ""`. Include orphan separators in the erasure.
- Lock `keep`, `en`, `zh` or `both` from the task. The language of the instructions alone grants no translation rights.
- For bilingual plates set `bilingual_order: "zh-en"` unless English first or source order is requested. Start each edition from the original.

### Solve crowding in four steps

1. Measure safe adjacent whitespace after subtracting panel borders, ticks, contours, arrows, leaders and rotated titles.
2. Wrap by meaning. Space values from units except `%`, `‰`, `°`. Never split a value and unit, formula or statistic such as `23 μg m⁻³`, `O₃` or `p < 0.05`. Keep closing punctuation off line starts.
3. Use ~1.2× line spacing. Reduce sibling labels together, keeping at least 8 pt. Center a bilingual pair as one block with the secondary line 1–2 pt smaller or 85% of the primary size.
4. If space still runs out, report the trade-off. Never drop qualifiers, stretch glyphs, cover plotted data or cross an arrow.

Check `atomic_wrapped_text` and `latex_to_unicode_hints` against the [symbol guide](references/typography_and_symbols.md).
Preserve station IDs, case, signs and every qualifier, including “only”, “not” and “upwind”.

```sh
python3 -B "$S/scripts/label_budget.py" compile --input /input --work /app/work --output /app/output --plan /app/work/ink.json
```

## 2. Editing routes

**Route #1 (`G`, Direct Full-Canvas Image Editing)**. Send the clean PNG or JPEG with `edit_request.txt` to the native editor in one pass. Save `/app/work/candidate.png`.

### Synoptic image-edit prompt

```text
Edit only the listed labels on this meteorological figure in one full-canvas pass.
For each [id], change only the occurrence at its panel, spatial anchor and box. Freeze all duplicates elsewhere.
Preserve projection, coastlines, isobars, shading, colorbars, ticks, wind barbs, arrows, leaders and legend swatches.
Keep canvas dimensions and framing. On wide banners freeze both end margins, including edge annotations.
Use <keep | en | zh | both with specified order>. Preserve <keep_as_english> except for <scoped_overrides>.
Copy each target verbatim, including units, station IDs, qualifiers, subscripts, superscripts and mathematical signs.
Match the original ink, weight and angle. Keep labels clear of plotted marks and remove superseded lettering.
For ERASE remove all ink and orphan punctuation. Restore crossing contours and arrows at their original width and color.
Add no watermarks, quotation marks, numbers, captions or other annotations.
[id] <panel and anchor, box> <source> → <target or ERASE>
```

- Compositing is **off by default**. Use `--composite` only for permitted local rescue. Respect `allow_composite: false` and `model_only: true`.
- **V · Editable SVG**. Omit `--candidate`. Patch UTF-8 text spans, check untouched bytes and XML readback, then export requested PNG or PDF from that SVG.
- **G+P · Clean plate**. For persistent tiny CJK or exponent errors, have the editor clean the target boxes. Replace `--candidate …` with `--clean /app/work/clean.png` for approved Pillow typesetting.
- **P · Uniform paper**. Without an editor, omit `--candidate` and supply boxes on plain backgrounds. Check original ink sampling and the contrast floor (default 4.5:1).

## 3. Blind readback and repair

Use identical route flags for preview and final delivery. The following commands cover G.

```sh
check_synoptic_labels() {
  python3 -B "$S/scripts/reading_gate.py" --input /input --work /app/work --output /app/output --plan /app/work/ink.json --candidate /app/work/candidate.png "$@"
}
check_synoptic_labels --preview-only
cp /app/work/readings.template.json /app/work/readings.json
```

Preview writes `zoom.json`, the blank template and 3× crops without publishing. Keep the digests, keys, actions and crop references intact.
Before consulting targets, read each delivered label from its 3× crop. Inspect the before/after/difference strips for collisions, ghosts and broken contours.
On banners at least 1.8 times as wide as high, check `crops/margin-left-3x.png` and `crops/margin-right-3x.png` for clipping or added marks.
Fill only `observed_text` or, after checking a deletion, `erased`. Never copy a target into an unread field.
Compare `0/O`, `l/1`, `α/a`, `μ/µ`, `×/x`, `−/-`, `≤/<`, `°C/℃`, `CO₂/CO2`, `10⁻³` and `mW/MW` character by character.
Run `check_synoptic_labels` without `--preview-only` for the final gate. After any repair discard stale reads, preview again and transcribe afresh.

| Finding | Response |
|---|---|
| No model | Use V for editable text or P where permitted and safe. Otherwise record `needs_review` on route D. |
| Blurry text | Recheck the 3× crop, repair only that label and reread it. Leave uncertain glyphs unverified. |
| Glossary and task conflict | Identify the competing terms and affected panels. Hold the change for clarification. |
| Defects after two repairs | Stop with `needs_review`. Name the labels and remaining defects in `uncertainty`. |

## 4. Audit and delivery

Aspect drift above 5% or `grid_corr < 0.65` blocks acceptance. Wide banners warn above 2% drift.
Check edited boxes, retained ink and crossing lines. With all targets boxed, G tolerates small registration shifts while composited, P and G+P output uses strict exterior checks.
Any `blocking_defects` require review. A high correlation alone cannot verify lettering.
For raster work, only independent pixel reads or complete matching OCR can establish `visual_verified`. Unread labels normally mean `needs_review`.
Use `--text-only` only without vision. Semantic and structural checks may support `completed` if the contract allows, with `visual_verified: false`.
Keep only allowed deliverables in `/app/output`. Defaults are `figure.png`, `labels_check.json` and `result.json`. A disallowed receipt stays in `/app/work`.
Check `contract_valid`, `all_present`, `all_verified`, counts and the verification basis. See [the contract](FORMAT.md) for field mapping and evidence rules.
