# Third-party notices

OpenTakeoff is licensed under the GNU Affero General Public License v3.0 only (AGPL-3.0-only); see
[LICENSE](LICENSE). The components below keep their own licences, listed with each one. Code ported from Kentucky AI's
earlier Apache-2.0 research tree is relicensed with the rest of the repository under AGPL-3.0-only by its copyright
holder; the Apache-2.0 attribution it carried is kept where noted.

The desktop shell uses unmodified RustCrypto `hmac` 0.12.1 and `sha2` 0.10.9,
plus `hex` 0.4.3, for per-launch browser handoff codes. Each is available under
MIT OR Apache-2.0; their upstream license files remain in the installed crates.

## OpenTakeoff (AGPL-3.0-only) ports, phase 5 trades

Copyright 2026 Kentucky AI and the OpenTakeoff contributors. Code from the public
[Kentucky-ai/opentakeoff](https://github.com/Kentucky-ai/opentakeoff) repository at commit
`7e3986b` (after the `apache-2.0-final` relicensing), distributed under the GNU Affero General
Public License, version 3 only, with the section 7 additional terms in that repository's NOTICE.
Ported or translated, each with an `SPDX-License-Identifier: AGPL-3.0-only` header:
`web/src/lib/suiteMath.ts` (frontend/src/suites/trades/suiteMath.js, backend/suites/trade_math.py),
`noteFields.ts` (frontend/src/lib/noteFields.js, backend/note_fields.py), `textlines.ts`,
`copyText.ts` and `components/CopyTextReceipt.jsx` (frontend/src/lib/textlines.js, copyText.js,
components/CopyTextReceipt.jsx), the `profile.js` file format (backend/otprofile.py),
`geometry.js` `minAreaRect` and `shapeMetrics.js` `linearVerticalFt` (inside
frontend/src/lib/geometry.js and shapeMetrics.js, marked in place), and their tests under
`web/test/` (scripts/test_trade_suite_math.mjs, test_textlines.mjs, test_note_fields.mjs,
test_run_legs_and_lxw.mjs, test_copy_text.mjs; backend/tests/test_trade_math.py). The
known-answer fixture backend/tests/fixtures/oss_trade_math_known_answers.json is the output of
that code. The full license text is the repository's LICENSE (AGPL-3.0).

## Stage 6 editable costbook

The optional costbook grid uses react-data-grid 7.0.0-beta.61 (MIT), original
work copyright 2014 Prometheus Research and modified work copyright 2015 Comcast.
The [complete license](frontend/public/licenses/react-data-grid-LICENSE.txt)
ships with the browser assets. Its exact npm integrity and upstream source
comparison are in the artifact record (kept with the release evidence).
It has no runtime dependencies beyond the existing React/React DOM peers.

TanStack Table 9.3.1 and AG Grid Community 36.2.0 are isolated comparison inputs,
not production dependencies. The comparison's existing Vite build tools include
unmodified, dynamically loaded lightningcss/lightningcss-linux-x64-gnu 1.33.0
(MPL-2.0); no tool source is copied into this application. Exact
resolved grants and license hashes are retained in the
comparison dependency record (kept with the release evidence).
Their upstream license files remain in the installed test packages. No
Enterprise grid package, license key or feature is included.

## Stage 5 physical validation and test libraries

Pint 0.26.1, flexcache 0.3 and flexparser 0.4 are unmodified BSD-3-Clause
libraries; platformdirs 4.13.0 is MIT. They support the opt-in physical-unit
shadow adapter. Pint's standard unit database is not loaded: the adapter defines
only its documented international-foot and count units.

Hypothesis 6.155.0 is an unmodified, dynamically imported **test-only** MPL-2.0
library, with sortedcontainers 2.4.0 (Apache-2.0). It is absent from the runtime
requirements and Docker installation. No Hypothesis code is copied, modified or
statically linked into this application's own files. The exact-version
exception is recorded under the existing unmodified-library policy, without
broadening that policy. This pure-Python release avoids introducing the later
Hypothesis native wheel into the test environment.

Complete upstream license texts are retained in
[the Stage 5 license bundle](backend/dimension_shadow_licenses.txt).
The Pint contributor roster remains unmodified in the installed wheel; its hash
is recorded in the artifact evidence rather than duplicating the roster here.
Artifact evidence (kept with the release evidence)
records wheel/source URLs, hashes, reviewed licenses, dependencies and the
matching upstream Pint/Hypothesis tag commits. Python source bytes in both
selected wheels match their source distributions and those immutable upstream
commits (109 Pint and 104 Hypothesis files). An upgrade requires a fresh artifact
and license review.

Third-party licences do not change the licence of this repository (AGPL-3.0-only, [LICENSE](LICENSE)).

## MCP schema check (test only)

Ajv 8 (MIT, unmodified) is a **dev-only** dependency of `mcp/`: `mcp/test/unit/schema2020.test.mjs` validates every
listed tool schema against the JSON Schema draft 2020-12 meta-schema. It is already installed with the MCP SDK and is
not part of the published package's own code.

## Mail-ingestion test data

tzdata 2026.1 (Apache-2.0, the IANA time-zone database as a Python package) is a **test-only** dependency installed on
Windows alone (`backend/requirements-dev.txt`), so the synthetic mail corpus can label bid dates with IANA zones there.
The app does not need it: `backend/mail_ingest/when.py` falls back to built-in US zone rules.

## Fonts distributed in the browser

| Asset | Copyright/source | Licence and use |
|---|---|---|
| `frontend/public/fonts/inter-tight-*.woff2` (6 files) | Copyright 2022 The Inter Project Authors; [Inter Tight](https://github.com/rsms/inter-tight); distributed by [Google Fonts](https://github.com/google/fonts/tree/main/ofl/intertight) | SIL OFL-1.1; commercial embedding/distribution allowed, font remains separately licensed; retain [licence](frontend/public/fonts/OFL.txt) |
| `frontend/public/fonts/space-mono-*.woff2` (4 files) | Copyright 2016 The Space Mono Project Authors; [Space Mono](https://github.com/googlefonts/spacemono); distributed by [Google Fonts](https://github.com/google/fonts/tree/main/ofl/spacemono) | SIL OFL-1.1; commercial embedding/distribution allowed, font remains separately licensed; retain [licence](frontend/public/fonts/OFL.txt) |

The embedded name tables identify these authors and OFL URLs. The accompanying
licence texts were obtained from the corresponding Google Fonts source
directories. Their identical OFL terms are stored once with both copyright
notices; no font bytes changed in PDF-1.

## Existing copied code

### Local tool retrieval dependency

`rank-bm25==0.2.2` ([source](https://github.com/dorianbrown/rank_bm25)) is used
unmodified as a Python library under Apache-2.0. Its NumPy dependency is already
part of the backend. Retain the [license](docs/licenses/rank-bm25-APACHE-2.0.txt)
with distributions. No FastMCP, Pydantic AI, mcp-use or LLMLingua source was copied
or added as a production dependency by the tool-discovery experiment.

The flooring tile engine port from Kevin N. Murphy retains its
[NOTICE](frontend/src/suites/flooring/tile/NOTICE) and Apache-2.0 licence in the
same directory. No upstream PDFium code has been copied in PDF-1. A later port
must retain Kentucky AI's Apache-2.0 LICENSE/NOTICE and copyright headers.

### OpenTakeoff (AGPL-3.0 portions, phase 5 canvas tools)

The owner decided (2026-11-20) that OpenTakeoff code from after the `apache-2.0-final`
relicensing, outside contributors' code included, may be ported into Premium under
the GNU Affero General Public License v3.0. The phase 5 canvas tools
(`docs/PHASE5_CANVAS_TOOLS.md`) port the following from
[OpenTakeoff](https://github.com/Kentucky-ai/opentakeoff) at commit
`7e3986ba5b2ac70c901c555ad49a1ded91e78d35`, AGPL-3.0, copyright Kentucky AI and
the OpenTakeoff contributors (among them Michael Edlin, Pallavi Kumari,
Kevin N. Murphy and Glade04). The source files carry no copyright or SPDX header
of their own; each Premium file names its source path in its header.

| Premium file | OpenTakeoff source |
| --- | --- |
| `frontend/src/lib/stitches.js` | `web/src/lib/stitches.ts` |
| `frontend/src/lib/pageTransforms.js`, `backend/page_tools.py` | `web/src/lib/pageTransforms.ts` |
| `backend/pdf_page_tools.py` | `web/src/lib/pdfPageTools.ts` (re-implemented with pypdf) |
| `frontend/src/lib/splitView.js`, `frontend/src/components/ReferencePane.jsx` | `web/src/lib/splitView.ts`, `web/src/components/ReferencePane.jsx` |
| `frontend/src/lib/layers.js` (additions), `frontend/src/components/LayerPanel.jsx` | `web/src/lib/layers.ts`, `web/src/components/LayerPanel.jsx` |
| `backend/door_detect_core.py`, `backend/door_detect_settings.json` | `web/src/lib/doorDetect/tiles.ts`, `fuse.ts`, `swingAdd.ts`, `doorDetectSettings.json` |
| `scripts/test_stitches_oss.mjs`, `test_pagetransforms.mjs`, `test_splitview.mjs`, `test_layers_oss.mjs` | `web/test/stitches.test.ts`, `pageTransforms.test.ts`, `splitView.test.ts`, `layers.test.ts` |

The door detector model (`Kentucky-ai/opentakeoff-door-detector`, pinned revision
and sha256 in `backend/door_detect_settings.json`) is Kentucky AI's own; Premium
runs it as a hosted service and does not redistribute the weights.

### OpenTakeoff (Apache-2.0 portions)

Premium's canvas, report and estimating code descends from
[OpenTakeoff](https://github.com/Kentucky-ai/opentakeoff). Kentucky AI holds the
copyright in its own OpenTakeoff code. OpenTakeoff was licensed under the Apache
License, Version 2.0 through commit 84c7f48e (tag `apache-2.0-final`) and is
AGPL-3.0-only after it. Premium uses OpenTakeoff code from that commit and
earlier, code Kentucky AI wrote itself, and, Premium being AGPL-3.0 too,
outside contributions made after the relicensing, each credited below under
[OpenTakeoff (AGPL-3.0 contributions after the relicensing)](#opentakeoff-agpl-30-contributions-after-the-relicensing).
The [provenance gate](scripts/check_provenance.py) fails on any of those that is
not credited there.

Code that outside contributors wrote for OpenTakeoff before the relicensing
stays under Apache-2.0 and is used here under that licence. It appears in, at
least, `frontend/src/pages/TakeoffCanvas.jsx`, `frontend/src/lib/drawStyles.js`,
`stamps.js`, `geometry.js`, `shapeLabels.js`, `draftOutline.js`, `theme.js`,
`totals.js`, `shapeMetrics.js`, `reltime.js`, `edgeInsert.js` and `ui.js`
(all in `frontend/src/lib/`), the
components `DrawStylePicker.jsx`, `StampPanel.jsx`, `ToolMenu.jsx`,
`ImportSchedulePanel.jsx` and `SheetGallery.jsx`,
`frontend/src/suites/flooring/lib/transitions.js`, and the test
`scripts/test_oneclick.mjs`,
with smaller fragments elsewhere. Premium modified these files after copying
them. The licence text is in
[LICENSE-APACHE-2.0](frontend/src/suites/flooring/tile/LICENSE-APACHE-2.0).
OpenTakeoff's NOTICE at `apache-2.0-final` reads, in full:

```
OpenTakeoff
Copyright 2026 Kentucky AI and the OpenTakeoff contributors
```

### OpenTakeoff (AGPL-3.0 contributions after the relicensing)

Premium is licensed AGPL-3.0, so it may carry OpenTakeoff code that outside
contributors wrote after `apache-2.0-final`. That code is used under
AGPL-3.0-only, with its authors credited here. The
[provenance gate](scripts/check_provenance.py) finds every Premium file that
matches such code and records each one, with its OpenTakeoff file, commits and
authors, in [the generated report](docs/licenses/opentakeoff-agpl-contributions.json).
The gate fails when a matching file has no row below, or when its row names a
licence that AGPL-3.0 cannot take in.

<!-- provenance: opentakeoff-agpl -->
| Premium file | OpenTakeoff source | Author | Commit | Licence |
|---|---|---|---|---|
| `frontend/src/lib/netroom.js` | `web/src/lib/netroom.js` | Kevin N. Murphy | `0074c37f84538ed208bfb5bac5d3b93c62f1d0ee`, `5759d68ad946a5f91d788995ec707af10c5ea6ae` | AGPL-3.0-only |
| `frontend/src/pages/TakeoffCanvas.jsx` | `web/src/pages/TakeoffCanvas.jsx` | Kevin N. Murphy | `dc7d36a670e7c39c39aa2e01252ffb24939857c1` | AGPL-3.0-only |
| `frontend/src/suites/trades/suiteMath.js` | `web/src/lib/suiteMath.ts` | Pallavi Kumari, Odalo Eguabor | `46a4bc9550e2992f9fda428967b51c7552d3527c`, `5e690544f4359a5b950cf942fa8c5c3cddedbdc4`, `7e3986ba5b2ac70c901c555ad49a1ded91e78d35` | AGPL-3.0-only |
| `scripts/test_trade_suite_math.mjs` | `web/test/suiteMath.test.ts` | Pallavi Kumari, Odalo Eguabor | `46a4bc9550e2992f9fda428967b51c7552d3527c`, `5e690544f4359a5b950cf942fa8c5c3cddedbdc4`, `7e3986ba5b2ac70c901c555ad49a1ded91e78d35` | AGPL-3.0-only |
| `backend/tests/fixtures/oss_trade_math_known_answers.json` | `mcp/test/suites.test.ts` | Hanbin Tan | `fdc13ae8cc28bdedaf808154f575c7a4b046e647` | AGPL-3.0-only |
| `frontend/src/lib/os/oneclick.ts` | `web/src/lib/oneclick.ts` | Kevin N. Murphy | `16cbbbec6b94be716e3be977dbb5f8e3824b5e48` | AGPL-3.0-only |
| `frontend/src/lib/os/sheetName.ts` | `web/src/lib/sheetName.ts` | Kevin N. Murphy | `b6200d728f11c1dba884ae07f84628a3e7a3e0fe` | AGPL-3.0-only |
| `frontend/src/lib/os/stitches.ts` | `web/src/lib/stitches.ts` | Pallavi Kumari | `f15ff0fd742271660d45bd80b6fcdc45494955a3` | AGPL-3.0-only |
| `frontend/src/lib/os/detectRooms.ts` | `web/src/lib/detectRooms.ts` (PR #656: letter-prefixed room numbers) | Odalo Eguabor | `38499b2c4a3654e9b4f5d05bc3dd334ab7d7f593` | AGPL-3.0-only |
| `scripts/os_tests/detectRooms.test.ts` | `web/test/detectRooms.test.ts` (PR #656) | Odalo Eguabor | `38499b2c4a3654e9b4f5d05bc3dd334ab7d7f593` | AGPL-3.0-only |
| `frontend/src/lib/os/sheetTree.ts` | `web/src/lib/sheetTree.ts` | Kevin N. Murphy | `b6200d728f11c1dba884ae07f84628a3e7a3e0fe` | AGPL-3.0-only |
| `frontend/src/lib/osreport/reportColumns.js` | `web/src/lib/reportColumns.js` | Kevin N. Murphy, Rudy Mizrahi Celekli | `a990b43048ce9abef648e42347d66856a5d6e0ee`, `ac433297b4d5c4c0b0d3638c13cb6ed4a14091a8` | AGPL-3.0-only |
| `frontend/src/lib/pageTransforms.js` | `web/src/lib/pageTransforms.ts` | Michael Edlin, Pallavi Kumari | `fe6c5b68c02d536c7c6b0dfb54f4e897cc91d906`, `008b3c83368cd90730b4b47aa04b981bfaab539e` | AGPL-3.0-only |
| `scripts/test_pagetransforms.mjs` | `web/test/pageTransforms.test.ts` | Michael Edlin, Pallavi Kumari | `fe6c5b68c02d536c7c6b0dfb54f4e897cc91d906`, `008b3c83368cd90730b4b47aa04b981bfaab539e` | AGPL-3.0-only |
| `frontend/src/lib/reltime.js` | `web/src/lib/reltime.ts` | Rudy Mizrahi Celekli | `096ba80748b86577664eb06726614c0419f6d4cf` | AGPL-3.0-only |
| `frontend/src/lib/stitches.js` | `web/src/lib/stitches.ts` | Pallavi Kumari | `f15ff0fd742271660d45bd80b6fcdc45494955a3` | AGPL-3.0-only |
| `scripts/test_stitches_oss.mjs` | `web/test/stitches.test.ts` | Pallavi Kumari | `f15ff0fd742271660d45bd80b6fcdc45494955a3` | AGPL-3.0-only |
| `scripts/test_splitview.mjs` | `web/test/splitView.test.ts` | Kevin N. Murphy | `dc7d36a670e7c39c39aa2e01252ffb24939857c1` | AGPL-3.0-only |
| `backend/revision_compare.py` | `web/src/lib/revisionDiff.ts`, `web/src/lib/slipsheet.ts`, `web/src/lib/revisionLedger.ts` (PR #677, ported to Python) | Pallavi Kumari | `d6f5b55a62ef7d8edb5343fcaa266fee46f34b2d` | AGPL-3.0-only |
| `backend/tests/test_revision_ledger.py` | `web/test/revisionLedger.test.ts` (PR #677) | Pallavi Kumari | `d6f5b55a62ef7d8edb5343fcaa266fee46f34b2d` | AGPL-3.0-only |
| `frontend/src/lib/revisionLedger.js` | `web/src/lib/revisionLedger.ts` (PR #677: `ledgerToCsv`) | Pallavi Kumari | `d6f5b55a62ef7d8edb5343fcaa266fee46f34b2d` | AGPL-3.0-only |

## Resolved package evidence

The gate audits each installed version. The
[library exception list](scripts/license_allowlist.json) records exact versions,
selected licences, unmodified use and evidence links. Currently these cover
psycopg/psycopg-binary/psycopg-pool (dynamically imported LGPL-3.0 libraries),
certifi (unmodified MPL-2.0 library), and Pyphen's **library code only** under
its LGPL-2.1-or-later tri-licence choice.

Reviewed permissive identifiers equivalent to the policy grants:

- EDL-1.0 is Eclipse's BSD-3-Clause distribution licence. jsts 2.12.1 declares
  `(EDL-1.0 OR EPL-1.0)` in its installed package manifest; use the EDL grant.
  [Licence text](https://www.eclipse.org/org/documents/edl-v10.php).
- MIT-0 and 0BSD remove attribution obligations from MIT/BSD-style grants.
- MIT-CMU is Pillow's historical permissive imaging-library grant (HPND family).
- Packages reported only as “BSD License” and splaytree-ts 1.0.2's `BDS-3-Clause`
  typo are resolved to BSD-3-Clause only with exact-version, SHA-256 checked
  bundled licence text in [license_metadata.json](scripts/license_metadata.json).
  A changed licence fails the gate; this evidence is separate from exceptions.

PyMuPDF's sole temporary AGPL exception is explicitly migration debt: `being
removed by PDF-2..PDF-5`. No commercial Artifex licence is held. It must disappear
in PDF-6; this repository is **not yet compliant** with the completed goal.

## Native components and data

The owner's 2026-10-13 scope update permits GPL for the hosted service.
NumPy's `libgfortran` and the runtime image's `libgomp1` carry
GPL-3.0-or-later WITH GCC-exception-3.1, which permits linking into this application.
Pyphen includes dictionaries under GPL, LGPL and MPL grants; these are
permitted for the hosted service. Retain the packages' individual notices.
No model weights are tracked here; the private `SPLINE_SAM_MODELS` artifacts
are outside this migration's blocking scope by the owner's instruction.

## PDFium text adapter

The text-device helpers in `backend/pdfdoc.py` are adapted from
`kentucky-ai-research/opentakeoff/bakeoff/pdfiumtext.py`:
OpenTakeoff, Copyright 2026 Kentucky AI and contributors, Apache-2.0.
The original copyright and licence attribution are retained in the module;
see [Apache-2.0 terms](docs/licenses/opentakeoff-APACHE-2.0.txt).
PDFium is BSD-3-Clause; pypdfium2 is Apache-2.0 / BSD-3-Clause.

The pypdfium2 5.14.0 Linux x64 wheel's complete installed notice bundle is
hash-checked in `scripts/license_metadata.json`, rather than trusting its
“dependency licenses” metadata. This covers PDFium/BSD, Apache libraries,
FreeType/FTL, ICU/Unicode, JPEG/IJG, PNG and Zlib grants, the permissive AGG 2.3
notice, and LLVM's Apache exception. The supplemental CC-BY-4.0 notice requires
attribution; keep all upstream notices distributed with the wheel. These
commercial-use grants require no publication of this application's source.
ReportLab's installed three-clause BSD text is likewise hash-checked.

The test fixture writer `backend/tests/pdf_fixtures.py` is adapted from
`opentakeoff/bakeoff/drawpdf.py` in `Kentucky AI research`, copyright
Kentucky AI and contributors, under Apache-2.0. The same retained upstream
LICENSE and NOTICE linked above cover this port.

## Workspace replica mode

- **boto3 1.43.112 / botocore**: Apache-2.0, <https://github.com/boto/boto3>.
- **PyYAML 6.0.3**: MIT, <https://github.com/yaml/pyyaml>.

## Master-plan deterministic readers and evaluation rulers

The general-engine update also uses `@opendataloader/pdf` **2.5.5** (Apache-2.0),
including its unmodified Java CLI. Its package ships `LICENSE`,
`THIRD_PARTY/THIRD_PARTY_LICENSES.md`, `THIRD_PARTY/THIRD_PARTY_NOTICES.md`, and
the associated license texts, retained with the installed package in the image.
The bundled veraPDF components use the package's explicit MPL-2.0 license
selection. No AGPL model or table detector is added. OCR continues to use the
previously reviewed RapidOCR package and its bundled models; unused SLANet and
table-region models are not copied. The Java runtime is the distribution's
OpenJDK package, with its own notices and Classpath Exception.

Ported from `Kentucky AI research` at
`e019c60e709e7c7310b1b2f8d3e018c1c7ff7dd9` (Apache-2.0, copyright Kentucky AI).
The general-engine port includes eligible portions of
`opentakeoff/web/src/lib/tableExtractorReconcile.ts`; its four
fingerprint-excluded helper bodies are independently implemented.
Every copied implementation carries its source path in its header. The original
[licence](backend/reading/LICENSE) and [notice](backend/reading/NOTICE) are retained.
Evaluation answer keys come from the same pinned repository; real plan PDFs are
local measurement inputs and are never redistributed.

The stroke-lettering template data at `backend/reading/ink_glyphs.json` is
from `opentakeoff/bakeoff/ink_glyphs.json` at the same pinned commit. Its
unmodified SHA-256 is `83d89a3571fd0a19fac6489d82e56085c66d94a624858e8b2e91dcbc62ebcd99`;
317 templates are included under the source repository’s Apache attribution.
The user’s explicit full-execution instruction authorizes its inclusion.

### DWG sidecar

`backend/reading/dwg2dxf/Program.cs` and its project file are ported from
master-plan at the pinned Apache-2.0 source revision. The executable uses
ACadSharp 3.8.0 (MIT), CSMath (MIT) and the .NET 8 runtime (MIT).
Only the self-contained executable is shipped; no GPL converter or LibreCAD
font asset is used. The synthetic fixture generator creates fictional CAD
entities through ACadSharp's own writer.

The converter's direct and implicit runtime downloads are recorded in
`backend/reading/dwg2dxf/licenses.json`, with separate normalized NuGet-content
and complete signed-archive checksums. The lock fixes ACadSharp 3.8.0 and the
ILLink tasks 8.0.31; the pinned SDK 8.0.425 and explicit runtime 8.0.31 cover
both Linux architectures. Actual MIT package metadata and distributed notices
are checked by `scripts/check_cad_licenses.py`. Complete upstream MIT and
third-party notices are retained under `backend/reading/dwg2dxf/notices/` and
copied to `/opt/otp/dwg2dxf-notices/` in the runtime image.

### Alternate Hershey stroke font

`backend/reading/fonts/hershey_simplex.json` is regenerated from OpenCV 4.11.0
`modules/imgproc/src/hershey_fonts.cpp` and the Simplex character map in
`drawing.cpp`. These font sources carry the BSD-3-Clause grant reproduced in
`backend/reading/fonts/OpenCV-Hershey-LICENSE.txt` (Intel 2000–2008, Willow
Garage 2009). Source hashes and the deterministic rebuild command are recorded
in `scripts/regenerate_stroke_font.py`. This asset has 61 uppercase engineering glyphs, no
drawing samples and no corpus vocabulary. SHA-256:
`69105bd5f03fffbde12ca3d8807091b6d78dbfb438a9aca1852f08e5b1c82f21`.

## Reading runtime wheels and scanned-text reading (OCR)

`frontend/src/components/NextStepCard.jsx` is adapted from
`Kentucky AI research` at `e019c60`,
`opentakeoff/web/src/components/NextStepCard.jsx` (Apache-2.0, copyright
Kentucky AI and contributors). Its upstream LICENSE and NOTICE are retained
with the other OpenTakeoff ports. Premium supplies its server-index state,
navigation and messages; page milestones and the progress bar are written
against Premium's existing index.

`backend/requirements-reading.txt` pins wheels that bundle native code, used unmodified and dynamically:
**pypdfium2 5.14.0** (BSD-3-Clause or Apache-2.0; bundles PDFium and permissive dependencies), **Shapely 2.1.2**
(BSD-3-Clause; GEOS LGPL-2.1 as a shared library), **NumPy 2.3.5** (BSD-3-Clause; OpenBLAS, GCC runtime under its
library exception), pdfplumber/pdfminer.six and fontTools (MIT). The licence gate pins their exact licence-text hashes.

The offline reading of a scanned price list or a quote photo (`backend/os_ocr.py`, `mcp/scripts/os_ocr_cli.mjs`) is the
open-source OpenTakeoff app's on-device OCR: `frontend/src/lib/os/ocr/*.ts` and `frontend/src/lib/os/{gate.js,
canvasConstants.js,coverage.js,scheduleScan.ts}` are copied verbatim from Kentucky-ai/opentakeoff `web/src/lib` @
`2950ae40` (AGPL-3.0, Kentucky AI), and `mcp/scripts/os_ocr/ppocrv5_en_dict.txt` from its `web/scripts/ocr/`. It runs on
**ppu-paddle-ocr 6.6.0** (MIT; with ppu-ocv, MIT, and @techstark/opencv-js, Apache-2.0), **onnxruntime-node 1.24.3**
(MIT) and **@napi-rs/canvas 1.2.0** (MIT), with PaddlePaddle's **PP-OCRv5 mobile detection and English recognition
models** (Apache-2.0, per their model cards), fetched once at first use from Hugging Face at the commits and SHA-256
the open-source app pins (`backend/os_ocr.py`), never tracked here.

**rapidocr_onnxruntime 1.4.4** (Apache-2.0) ships PP-OCR ONNX models (PaddleOCR, Apache-2.0) inside the wheel; none
are tracked here or downloaded at run time. Dependencies: onnxruntime (MIT), opencv-python (Apache-2.0), pyclipper
(MIT) and **tqdm 4.70.1** (`MPL-2.0 AND MIT`, a reviewed unmodified-library exception in
`scripts/license_allowlist.json`). Model weights are outside the blocking licence scope by the owner's instruction.
The revision compare's scan alignment and ink diff (`backend/revision_raster.py`: ORB features, RANSAC similarity, ECC,
connected components) use that same **opencv-python** (Apache-2.0) when it is importable, and fall back to NumPy
without it; nothing new is installed for it.

Specification search models are fetched at image build by `scripts/fetch_spec_retrieval_models.py` at pinned
revisions as their publishers' ONNX exports, each file SHA-256 checked, and used unmodified offline in the isolated
specification reader process:
**BAAI/bge-small-en-v1.5** (MIT) at `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` and
**cross-encoder/ms-marco-MiniLM-L6-v2** (Apache-2.0) at `233902d25c440f23af6f7d6e94d2946bac0bee0a`. No weights are
tracked here.

## On-device text reader (the open-source app's OCR, in the browser)

The free Read page text / Read picture text runs the open-source OpenTakeoff reader in the browser
(`frontend/src/lib/os/ocr`, copied verbatim, AGPL-3.0-only; worker shell `frontend/src/lib/ocr.worker.ts`):

| Component | Licence | Use |
|---|---|---|
| [ppu-paddle-ocr](https://github.com/PT-Perkasa-Pilar-Utama/ppu-paddle-ocr) 6.6.0 | MIT | the OCR engine in the worker |
| [ppu-ocv](https://github.com/PT-Perkasa-Pilar-Utama/ppu-ocv) | MIT | its canvas image processing |
| [@techstark/opencv-js](https://github.com/TechStark/opencv-js) | Apache-2.0 | ppu-ocv's OpenCV build |
| [ONNX Runtime Web](https://github.com/microsoft/onnxruntime) (`onnxruntime-web`) | MIT | runs the models (the asyncify wasm this build ships) |
| [PP-OCRv5 mobile detection](https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_det_onnx) (PaddlePaddle) | Apache-2.0 (model card) | text detection; not committed: `backend/os_models` fetches the pinned commit and checks its sha256 |
| [PP-OCRv5 mobile English recognition](https://huggingface.co/PaddlePaddle/en_PP-OCRv5_mobile_rec_onnx) (PaddlePaddle) | Apache-2.0 (model card) | text recognition; fetched the same way |

`backend/os_models/en_PP-OCRv5_mobile_rec.inference.yml` is the recognition model's `inference.yml` from its pinned
commit, kept for provenance, and `backend/os_models/ppocrv5_en_dict.txt` is its character list (both from OpenTakeoff
`web/scripts/ocr/`, Apache-2.0 as the model).

The free Find more doors runs the [OpenTakeoff door detector](https://huggingface.co/Kentucky-ai/opentakeoff-door-detector)
(AGPL-3.0, pinned revision and sha256 in `backend/door_detect_settings.json`) on this computer; it is downloaded once
into the user's cache, never committed.

## HEIC photos (no bundled decoder)

HEIC/HEIF quote photos are converted to JPEG by the operating system's own decoder, never by code shipped with the
app: macOS `sips` (Apple), or Windows Imaging Component through PowerShell when the user's own HEIF / HEVC Video
Extensions are installed. No HEVC decoder or encoder (libheif, libde265, x265) is bundled: the pillow-heif wheels
bundle them under GPLv2 terms as a whole, and HEVC carries patent-pool exposure, so they were left out (2026-11-21).
Where no decoder is present the import asks for a JPEG instead.

## Legacy spreadsheet reader

python-calamine 0.8.3 (MIT), https://github.com/dimastbk/python-calamine,
upstream tag v0.8.3 / commit 1fc6f490b197076e0558de973e0851be20425604.
Used unmodified in an isolated server-side process; no browser code or model assets.
The source code/Cargo.lock were compared with the release source distribution;
its additional Cargo.toml `readme` field is packaging metadata only.
The exact native wheel, source artifacts, Cargo dependency declarations and
license hashes are recorded in
the stage 4 inventory (kept with the release evidence).
The 70 Cargo.lock entries include optional/build/platform dependencies; this is
an inclusive inventory, not a claim every crate is linked into the Linux wheel.
The complete collected upstream license notices and pyo3-file's explicit
MIT/Apache-2.0 Cargo.toml declaration are in
[legacy_spreadsheet_licenses.txt](backend/legacy_spreadsheet_licenses.txt).
The latter upstream revision has no standalone LICENSE file; its explicit
dual-license declaration is retained rather than fabricating an upstream file.
The wheel dynamically uses system libc/pthread (LGPL system libraries) and
libgcc (GCC Runtime Library Exception), not vendored copies. No fork or source
modification is distributed. Maintenance follows the backend import adapter.

## Drawing schedule-note reader

`frontend/src/lib/scheduleNotes.ts` adapts the note-reading portion of
`opentakeoff/web/src/lib/assemblies/scheduleNotes.ts` from
`Kentucky AI research` at `e019c60e709e7c7310b1b2f8d3e018c1c7ff7dd9`.
Copyright Kentucky AI and contributors; Apache-2.0. The original
[license](backend/reading/LICENSE) and [notice](backend/reading/NOTICE) remain
included. This untagged shared source extends the existing Premium engine.
Premium adds literal note text and original-coordinate boxes, retains repeated
note IDs and follows consecutive note blocks. The donor's MEP attribute/formula
interpretation is not included. Maintenance belongs to Premium's reading engine.

## QuickBooks and Microsoft 365 connectors (Activepieces pieces)

`mcp/scripts/pieces_cli.mjs` runs `@activepieces/piece-quickbooks` 0.3.7 and `@activepieces/piece-microsoft-excel-365`
0.16.3 from [activepieces/activepieces](https://github.com/activepieces/activepieces), licensed under the MIT Expat
licence: Copyright (c) 2020-2024 Activepieces Inc. Only the repository's MIT-licensed code is used; its `packages/ee`
directories (Activepieces Enterprise License) are not. The npm packages carry no licence field; the licence is the
repository's root LICENSE. The permission notice of the MIT licence ("Permission is hereby granted, free of charge, to any
person obtaining a copy of this software ... The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.") applies to them.

The pieces are single-file bundles that include these components under their own licences: zod 4.3.6 (MIT), ai 6.0.0
(Apache-2.0), semver 7.6.0 (ISC), tslib 2.6.2 (0BSD), dayjs 1.11.9 (MIT), nanoid 3.3.8 (MIT), expr-eval 2.0.2 (MIT),
ipaddr.js 2.3.0 (MIT), deepmerge-ts 7.1.0 (BSD-3-Clause), socket.io-client 4.8.1 (MIT) and
@microsoft/microsoft-graph-client 3.0.7 (MIT). The sidecar blocks the pieces' process-wide switch-off of TLS
certificate checks and only talks to the Intuit and Microsoft Graph hosts.
