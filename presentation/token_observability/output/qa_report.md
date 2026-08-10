# QA report — CodexScope Token observability deck

## Creation status

- PPTX created successfully: `final_presentation_cn.pptx`
- Slide count: 9
- Format: 16:9 (13.333 × 7.5 in)
- Speaker notes: 9/9 slides
- Embedded media: one user-provided university logo on the cover
- All technical diagrams are editable PowerPoint-native shapes

## Style adaptation

- Adapted from the user-provided science-camp deck: white canvas, cobalt
  `#0E3DBC`, OPPOSans typography, compact top navigation, thin gray rules,
  restrained light fields, and conclusion-style titles.
- No external scientific figures or fabricated benchmark values were added.

## Self-review defects and corrections

### High

- None.

### Medium

- Initial preview found a wrapped header label, an overly long process label,
  and an incomplete feedback arrow on slide 8. All three were corrected.
- The audit flags the cover logo as `small_evidence_image`. This is a decorative
  identity mark rather than evidence; it is legible in the rendered preview and
  intentionally does not compete with the title.

### Low

- The XML audit reports near-miss alignments caused primarily by intentional
  text insets and compact label placement inside larger shapes. The visual
  contact sheet shows no accidental drift or detached annotations.

## Text and layout checks

- Reopened successfully with `python-pptx`.
- No shape exceeds the slide canvas.
- No unresolved high-severity audit finding.
- No placeholder text or fabricated numeric result.
- Cached Input and Reasoning Output are presented as subsets, preventing double
  counting.
- Estimate and Official Usage are explicitly separated; the deck includes
  `estimate_not_billable = true`.

## Verification

- PPTX ZIP integrity: passed (`unzip -t`).
- Nature paper2ppt XML audit: high=0, medium=1, low=31.
- Lightweight rendered contact sheet inspected after revision.
- LibreOffice/PowerPoint rendering was unavailable in this environment; the
  preview is therefore a structural Python render rather than an Office-engine
  render. A final font-substitution check in the presentation machine is
  recommended because the reference deck uses OPPOSans without embedding it.
