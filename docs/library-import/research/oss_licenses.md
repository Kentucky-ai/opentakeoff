# Open-source license research for price/bid/quote import (checked 2026-12-10)

Method: PyPI JSON (`pypi.org/pypi/<pkg>/json`), GitHub raw LICENSE/README, HF Hub API (`huggingface.co/api/models/<id>`), npm registry. "Verified" = read from those sources today. "NOT VERIFIED" = could not confirm; treat as unknown. This is not legal advice; CSI/OmniClass/Uniclass items need counsel.
Legend: Closed = OK in closed commercial product; OSS = OK in the open-source core (permissive-licensed core can bundle MIT/BSD/Apache/MPL deps).

## 0. Already installed (verified from local pip metadata, PyPI)
| Pkg | Version | License | Notes |
|---|---|---|---|
| openpyxl | 3.1.5 | MIT | xlsx/xlsm read/write; pure Python; slow on very large sheets (use read_only) |
| pdfplumber | 0.11.10 | MIT (classifier) | on pdfminer.six |
| pdfminer.six | 20260107 | MIT | pure Python, slow, no OCR |
| pypdf | 6.17.0 | BSD-3-Clause | pure Python |
| pypdfium2 | 5.14.0 | BSD-3-Clause, Apache-2.0 (PDFium) + "dependency licenses" | wheel bundles PDFium; keep the third-party notices file shipped in the wheel |
| python-docx | 1.2.0 | MIT | |
| pandas | 3.0.5 | BSD-3-Clause | |
| numpy | 2.5.3 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | |
| onnxruntime | 1.29.0 | MIT | CPU wheel; onnxruntime-web (npm) is MIT too (1.31.1) |
All fine for closed and OSS.

## 1. Spreadsheets
- **openpyxl** MIT, see above. Primary xlsx reader.
- **python-calamine 0.10.0** - MIT (PyPI license_expression MIT; GitHub dimastbk/python-calamine LICENSE = MIT). Rust wheel; 10-50x faster than openpyxl for reading xlsx/xls/ods/xlsb; read-only, no styles/merged-cell detail beyond values. Pandas `engine="calamine"`. Closed OK, OSS OK. Underlying Rust crate calamine is MIT (not separately read).
- **xlrd 2.0.2** - BSD (PyPI "BSD"; GitHub LICENSE has two parts: Stephen John Machin/Lingfo BSD-style + Roman Kiselev BSD). Reads legacy .xls only (2.x dropped xlsx). Closed OK, OSS OK (retain both notices).
- **pyexcel 0.7.6 / pyexcel-io 0.6.8** - BSD-3 ("New BSD"). Wrapper layer; not needed given pandas+calamine. Optional.
- **odfpy 1.4.1** - README: "GPL v2 or later OR Apache v2" (dual). PyPI classifiers list Apache, GPL, LGPL. Elect Apache-2.0 -> OK. (calamine also reads .ods, so odfpy is unnecessary.)
- **Header-row detection**: no mature permissive library recommended. messytables 0.15.2 is MIT on PyPI (GitHub LICENSE.txt path 404; unmaintained since ~2016) - use only as idea source. Microsoft TableSense: paper only; I found no public code/license (GitHub repo search returned nothing) -> NOT USABLE. Recommended: write own heuristic (first row where >=60% cells are non-numeric strings matching synonym lexicon: item/desc/qty/unit/price/uom/total, followed by rows with numeric columns), scored with rapidfuzz against a header-synonym list. Zero model calls.
- **unstructured 0.27.39** - Apache-2.0 (PyPI + GitHub LICENSE.md). Heavy (118 requirements), many optional extras; hi-res pipeline pulls torch/detectron-style models. Not needed; REJECT as unnecessary weight, not for license.
- JS side (browser): SheetJS `xlsx` npm 0.18.5 is Apache-2.0; exceljs 4.4.0 MIT; read-excel-file 9.x MIT. Note the npm `xlsx` package is frozen at 0.18.5 with known CVEs (vendor distributes newer from its own CDN under a different license - NOT VERIFIED); prefer exceljs/read-excel-file or server-side parsing.

## 2. PDF text/table extraction
| Candidate | License (verified at) | Verdict |
|---|---|---|
| pdfplumber, pdfminer.six, pypdf, pypdfium2 | MIT, MIT, BSD-3, BSD-3+Apache (PyPI) | USE. pdfplumber gives words+lines for table finding; pypdfium2 gives fast text and page rendering for OCR |
| camelot-py 2.2.0 | MIT (PyPI + GitHub README "MIT License"). v2 default backend is **pdfium** (no system deps). Deps: opencv-python-headless (Apache-2.0), pypdfium2, playa-pdf (MIT), pandas, openpyxl, tabulate (MIT). Extras: `ghostscript` (python `ghostscript` wrapper is GPL-3.0-or-later; Ghostscript itself AGPL) and `ml` (torch/transformers/timm) | USE only without the ghostscript extra. Lattice/stream tables from vector PDFs. Needs opencv (~50 MB wheel; headless; wheel bundles FFmpeg LGPL libs in some builds - NOT VERIFIED for 5.x) |
| tabula-py 2.11.0 / tabula-java | MIT (PyPI; tabula-java LICENSE = MIT) | License fine, but requires a Java runtime (adds JRE; OpenJDK is GPLv2+Classpath Exception, redistributable but heavy). Prefer camelot/pdfplumber. Optional |
| img2table 2.0.0 | MIT (PyPI). Deps: numpy, pypdfium2, opencv-contrib-python (Apache-2.0), beautifulsoup4, xlsxwriter (BSD-2). OCR backends are optional extras (tesseract, paddle, easyocr, surya, doctr, rapidocr) - the **surya extra drags in restricted weights** | USE for bordered/borderless table detection in images incl. scans; pair with RapidOCR/Tesseract only |
| PyMuPDF 2.2 | **AGPL-3.0 or Artifex commercial** (PyPI license text "Dual Licensed - GNU AFFERO GPL 3.0 or Artifex Commercial"; COPYING = AGPL-3.0) | REJECT (unless paid Artifex license) |
| pdftotext (PyPI 4.0.0) / poppler | wrapper says MIT but it links **poppler (GPL-2/3)** | REJECT as library link; shelling out to poppler CLI as a separate user-installed tool is a gray area - avoid |
| Ghostscript / `ghostscript` PyPI | AGPL / GPL-3.0-or-later | REJECT |
| ocrmypdf 17.15.1 | MPL-2.0 (PyPI), but needs Ghostscript (AGPL) for some paths and pikepdf (MPL-2.0) | REJECT as dependency (Ghostscript). pikepdf MPL-2.0 alone is OK |
| docling 2.157.0 | **code MIT** (GitHub LICENSE, README "codebase under MIT"). Deps docling-core MIT, docling-parse MIT, docling-ibm-models MIT. Models: HF `docling-project/docling-models` = **cdla-permissive-2.0 + apache-2.0** (tags verified); `docling-layout-heron` Apache-2.0; `docling-layout-old` Apache-2.0. README: "for individual model usage refer to model licenses" (e.g. EasyOCR/other optional models carry their own). Requires torch (Apache/BSD license set, ~GBs) | LICENSE OK for closed and OSS. Operationally heavy (torch, 100s MB models, slow CPU). Candidate for an optional "deep" path, not default |
| Table Transformer (microsoft/table-transformer) | repo LICENSE = MIT; HF `table-transformer-detection/-structure-recognition` = MIT; training set PubTables-1M = cdla-permissive-2.0 (HF tag) | OK license-wise; needs torch (or ONNX export), accuracy is trained on scientific papers - weak on construction scans |
| marker-pdf 2.2.1 | **code Apache-2.0** (GitHub LICENSE = Apache-2.0; PyPI says Apache-2.0). **Model weights: modified AI Pubs Open RAIL-M**, free only for research/personal/startups under $5M funding/revenue (README "Commercial usage"; MODEL_LICENSE read) and the license reaches derivatives/distillation and hosted service | REJECT (weights restrictive). Note: older marker versions were GPL-3.0 code; current is Apache - but the weights still block us |
| surya-ocr 0.24.1 | Same as marker: code Apache-2.0, weights modified OpenRAIL-M with $5M cap (README) | REJECT |
| LayoutParser 0.3.4 | Apache-2.0 | code OK but unmaintained; models mostly Detectron2/PubLayNet (CDLA-Permissive) - skip |

## 3. OCR for scans
- **Tesseract 5** - Apache-2.0 (GitHub tesseract-ocr/tesseract LICENSE). `tessdata_fast` / `tessdata_best` - Apache-2.0 (tessdata_fast LICENSE read). Train data from public text; no NC clauses known. Closed OK, OSS OK. Needs the binary installed (Windows/mac bundling is on us; leptonica is BSD-2 style).
- **pytesseract 0.3.13** - Apache-2.0. **tesserocr 2.13.0** MIT. Thin wrappers.
- **tesseract.js (browser)** - npm tesseract.js 7.0.0 = Apache-2.0; tesseract.js-core 6.1.2 = Apache-2.0 (npm registry). Language data downloads from CDN (tessdata) - self-host to avoid CDN dependency. Closed OK, OSS OK. WASM, slower than native.
- **RapidOCR (rapidocr 3.10.1, rapidocr-onnxruntime 1.4.4)** - Apache-2.0 code; models: RapidAI `python/MODEL_LICENSES.md` states **all models in default_models.yaml are Apache-2.0**, derived from official PaddleOCR (Baidu) models; dictionaries/fonts are explicitly NOT covered by that statement ("subject to their own terms") - check the dict files before shipping. HF `SWHL/RapidOCR` = apache-2.0. Deps: opencv-python-headless (Apache), pyclipper (MIT), Shapely (BSD-3), Pillow (MIT-CMU/HPND), PyYAML, omegaconf, onnxruntime (MIT). Fast on CPU (PP-OCR mobile ~15 MB det + ~10 MB rec). **Best default OCR.** Closed OK, OSS OK.
- **PaddleOCR 3.8.0 / PP-OCRv5 weights** - code Apache-2.0 (GitHub LICENSE); HF `PaddlePaddle/PP-OCRv5_mobile_det`, `PP-OCRv5_server_det`, `en_PP-OCRv5_mobile_rec` all apache-2.0 (verified). Framework paddlepaddle 3.3.1 Apache-2.0 but heavy; use via ONNX/RapidOCR instead. Training-data terms: NOT VERIFIED (Baidu does not publish; Apache license on weights is what we can rely on).
- **EasyOCR 1.7.2** - code Apache-2.0 (GitHub LICENSE). Model weights are hosted by Jaided AI; **no separate weight license found** (modelhub page returned no license text) -> NOT VERIFIED; torch required. Avoid; RapidOCR is lighter and has an explicit model license.
- **docTR (python-doctr 1.2.0)** - Apache-2.0 code (README). Weights are downloaded from `doctr-static.mindee.com`; **I could not verify a weight license** (HF mindee model pages returned no data to the API). Pretrained weights were trained on public + synthetic data; treat as NOT VERIFIED until Mindee confirms. Requires torch (deps list includes torch>=2.11, h5py, scipy...). **OnnxTR 0.10.0** - Apache-2.0; HF `Felix92/onnxtr-db-mobilenet-v3-large` and `onnxtr-crnn-vgg16-bn` = apache-2.0 (verified), ONNX-only (no torch). Viable second OCR option; accuracy vs RapidOCR not measured here.
- **TrOCR (microsoft/trocr-base-printed)** HF license tag absent; underlying repo unilm is MIT but the model card has no license tag -> NOT VERIFIED; and single-line only. Skip.
- Image libs: opencv-python(-headless) Apache-2.0 (PyPI); Pillow MIT-CMU (HPND, permissive).

## 4. Word documents
- **python-docx 1.2.0** MIT (tables, paragraphs; .docx only).
- **mammoth 1.13.1** - BSD-2-Clause (PyPI). docx -> clean HTML/text; good for prose proposals; tables become HTML tables (parse with lxml, BSD-3 / beautifulsoup4 MIT).
- **docx2python 3.7.2** - MIT (PyPI). Extracts nested tables, headers/footers, footnotes - good for proposals with exclusions/clauses.
- Legacy .doc: no permissive pure-Python reader found; antiword (GPL) / LibreOffice (MPL-2.0 + others, run as external converter) - LibreOffice headless conversion is license-OK if user-installed. NOT researched further.
All OK closed + OSS.

## 5. Fuzzy matching
- **rapidfuzz 3.14.7** MIT (PyPI). C++ core, very fast, process.extract/cdist. USE.
- **thefuzz 0.22.1** - MIT on PyPI (latest). Its predecessor `fuzzywuzzy` was GPL-2.0 - do not use fuzzywuzzy/older python-Levenshtein (GPL). thefuzz 0.22 depends on rapidfuzz anyway; no need for it.
- **jellyfish 1.3.0** MIT (classifier) - Soundex/Metaphone/Jaro. Optional.
- **textdistance 4.6.3** MIT. Optional, pure Python slow.
- **python-Levenshtein / Levenshtein** (rapidfuzz org) - MIT in recent versions; not re-verified.

## 6. Small local embedding models (CPU, ONNX)
License verified from HF API tags; training data from card tags.
| Model | License | Size (approx., from memory - NOT verified today) | Caveat |
|---|---|---|---|
| minishlab/potion-base-8M (model2vec) | MIT; trained via tokenlearn on C4 (dataset tag `minishlab/tokenlearn-c4-en-bge-base-v1.5`), distilled from bge-base-en-v1.5 (MIT) | ~30 MB (8M params fp32), no transformer, numpy-only inference | Fastest; lowest quality; dataset C4 is ODC-BY. potion-base-32M also MIT; potion-retrieval-32M MIT but its card lists GooAQ/MS MARCO/SQuAD/S2ORC/PAQ training data (data-license caveat, MS MARCO) |
| BAAI/bge-small-en-v1.5 | MIT (tag). No datasets listed on card | ~130 MB fp32 / ~33 MB int8 ONNX | Good default; BGE docs say commercial use allowed. Training data (public pair datasets, may include MS MARCO) not itemised |
| intfloat/e5-small-v2 | MIT | ~130 MB | needs "query: "/"passage: " prefixes; trained on CCPairs + fine-tuned on MS MARCO/NQ/NLI per paper |
| thenlper/gte-small | MIT | ~130 MB | trained on web-pair mixture; not itemised |
| sentence-transformers/all-MiniLM-L6-v2 | Apache-2.0 (tag). Card datasets include **ms_marco, s2orc, stackexchange, gooaq, yahoo_answers, code_search_net** among 1B pairs | ~90 MB / ~23 MB int8 | Weights are Apache-2.0; MS MARCO's own terms are research/non-commercial for the *dataset*. Whether that taints a model is legally unsettled; widely used commercially, but it is a residual risk. Same for all-MiniLM-L12-v2 and paraphrase-MiniLM-L3-v2 |
| Snowflake/snowflake-arctic-embed-xs / -s | Apache-2.0 (README: "can be used for commercial purposes free of charge"; HF tag present on -s, missing on -xs API) | xs ~90 MB (22M) | Trained on public + web data plus MS MARCO/NQ fine-tuning (per paper); same MS MARCO caveat |
| nomic-ai/nomic-embed-text-v1.5 | Apache-2.0 (tag) | ~550 MB (137M) | Open data/code; too large for "small" |
| thenlper/gte-small, mixedbread-ai/mxbai-embed-xsmall-v1 | MIT / Apache-2.0 | 130 MB / ~90 MB | mxbai xsmall Apache-2.0 verified (tag) |
| jinaai/jina-embeddings-v2-small-en | Apache-2.0 (tag) | ~130 MB | OK |
| ibm-granite/granite-embedding-30m-english | Apache-2.0 (tag) | ~120 MB | IBM states enterprise-friendly training data; card not read |
| **fastembed 0.9.1** | **Apache-2.0** (PyPI). Deps: onnxruntime, tokenizers (Apache), huggingface-hub (Apache), numpy, requests, tqdm, loguru (MIT), mmh3 (MIT), py-rust-stemmers (license not shown in PyPI metadata - NOT VERIFIED), pillow | library tiny | Downloads models from HF/GCS at first run - pre-bundle them for offline |
| **model2vec 0.12.1** | MIT (PyPI) | library tiny | numpy-only |
Recommendation: potion-base-8M or bge-small-en-v1.5 (int8 ONNX) as default - MIT with no listed non-commercial dataset on the card. Evaluate with a labelled sample of item names before choosing.

## 7. Units
- **pint 0.26.2** BSD-3-Clause (PyPI). Handles LF/SF/CY/EA? - ft/in/yd/gal yes; trade abbreviations (SF, LF, CY, MBF, CSF, MSF, EA, LS) must be added in a custom definitions file. No construction-specific permissive library found. USE + own alias table.
- `unit-parse`, `quantulum3` (Apache-2.0, large) - not verified.

## 8. Invoice / quote parsing
- **invoice2data 1.2.1** - MIT (PyPI classifier + license field). Template-driven (YAML/regex per vendor), uses pdftotext/pdfminer/tesseract/etc. as input backends - **configure it with pdfminer/pdfplumber/tesseract, NOT the pdftotext (poppler) backend**. Bundled templates: their licensing was not separately verified (GitHub LICENSE path 404 on my fetch; PyPI says MIT). Good for vendor-template idea; we should write our own generic line-item parser.
- **LayoutLMv3** (microsoft/layoutlmv3-base, -chinese) - HF tag **cc-by-nc-sa-4.0** (verified) -> REJECT (confirmed).
- **LiLT** (SCUT-DLVCLab/lilt-roberta-en-base) - MIT (tag). Needs fine-tuning labelled data; stays possible but requires torch + a training set; no ready-made invoice model with a clean license verified.
- **Donut** (naver-clova-ix/donut-base, donut-base-finetuned-cord-v2) - MIT (tags). CORD v2 dataset license is not verified here (CORD is CC BY 4.0 per my recollection - NOT VERIFIED); generative, slow on CPU, hallucination risk; counts as a model call anyway. Skip for the zero-AI path.
- **DiT (microsoft/dit-base-finetuned-rvlcdip)** MIT tag but RVL-CDIP is derived from IIT-CDIP (tobacco litigation docs) - data license questionable; skip.
- Open datasets: SROIE, CORD, FUNSD licenses NOT VERIFIED today; do not ship. Use synthetic fixtures (repo AGENTS.md already requires fictional fixtures).

## 9. Taxonomies and datasets (high legal risk - NOT legal advice)
- **CSI MasterFormat**: copyrighted by CSI/CSC. CSI's single-user license (csiresources.org/mf-eula, quoted via search result) bars incorporating any portion into "commercial construction software or other information products that you intend to provide, license or sell to third parties". CSI says commercial use of MasterFormat, UniFormat and OmniClass requires a current license; trade press (Building Enclosure / Walls&Ceilings, "Construction industry revolts over new CSI licensing plan") reports CSI lawsuits against software vendors in US and Canada over MasterFormat classification use (outcomes not found). The terms-of-use page itself (csiresources.org/standards/masterformat/terms-of-use) only says contact masterformat@csinet.org. Whether bare division/section numbers and short titles are copyrightable is disputed; no court ruling found. **Recommendation: do not ship the MasterFormat title list in either closed product or OSS core without a CSI license. Let users type/import their own cost-code lists; ship only generic trade divisions of our own naming (our own "Concrete", "Masonry" list), and accept user-supplied CSI codes as opaque strings.** Note: the repo AGENTS.md already says spec 08 71 00 appears in docs - a section number appearing in text as a literal is a user-data question; talk to counsel.
- **UniFormat**: CSI UniFormat EULA (csiresources.org/uf-eula) has the same "no incorporation in commercial construction software" clause; ASTM E1557 (UniFormat II) is a separately copyrighted ASTM standard. Same recommendation: do not ship.
- **OmniClass**: your belief ("free with attribution") is **NOT confirmed**. Evidence found: NBIMS-US docs point to `omniclass.org/license` for terms (page not retrievable by me); CSI's Crosswalk licensing page says commercial use of MasterFormat/UniFormat/OmniClass requires a current license; CSI offers enterprise licences by email (omniclass@csinet.org); NIBS holds only a limited royalty-free grant for NBIMS-US publications; industry blog (NIMA) says CSI moved OmniClass to paid licensing. Treat as licensed/proprietary; do not ship.
- **Uniclass 2015 (NBS/Hubexo)**: NBS says all tables are "free to download and use completely free of charge" (uniclass.thenbs.com FAQ, verified). A secondary source (NIMA blog) says it is CC BY-ND 4.0; I could not confirm on an NBS page. NBS Uniclass API terms (thenbs.com/legal/uniclass-api-terms-and-conditions, verified) are restrictive: permitted purpose only to let end users access Uniclass, no derivative works/commercial distribution of API data, no passing to third parties. Bulk **download** of the spreadsheets is the safer route; if CC BY-ND holds, verbatim redistribution with attribution is OK but you may not modify/translate/remap the tables inside a shipped dataset (ND). UK-centric, little use for US estimating. Low priority; get written confirmation first.
- **RSMeans** - proprietary (Gordian) -> REJECT.
- **DDC CWICR** (datadrivenconstruction/OpenConstructionEstimate-DDC-CWICR) - README: data "CC BY-NC 4.0 ... plus a separate DDC commercial licence"; code Apache-2.0; related OpenConstructionERP README points to AGPL-3.0. -> REJECT data (confirmed non-commercial).
- **Davis-Bacon wage determinations (SAM.gov/DOL)**: official federal publication, free (DOL/SAM pages verified); US federal government works are not copyrightable (17 U.S.C. 105 - background knowledge, not from a fetched page). OK to ship/ingest labor-rate data with source attribution; verify per-file. Values go stale - fetch at runtime/ship dated snapshot.
- **State DOT bid tabs / average unit prices**: not researched beyond a failed search; state works are NOT automatically public domain (state copyright law varies), and many DOT pay-item lists are agency-specific. Verify each state's terms before shipping; use as import fixtures/user-supplied only.
- GSA/other federal price lists: not researched; federal works generally public domain except contractor-supplied third-party content.
- No permissive open "construction item name/synonym" dataset verified. Build our own synonym lexicon from user data and public-domain glossaries.

## 10. Date / money
- **dateparser 1.5.1** BSD-3-Clause; slowish and heavy regexes (use only on date-looking cells; try `datetime`/openpyxl native dates first).
- **price-parser 0.5.1** BSD-3-Clause; extracts amount+currency from strings ("$1,234.50", "1.234,50 EUR").
- **babel 2.19.0** BSD-3-Clause; locale number parsing. 
All OK closed + OSS.

## Dependency license watchlist
- pillow = MIT-CMU (HPND) permissive. opencv wheels Apache-2.0 (bundled FFmpeg LGPL in some manylinux builds - NOT VERIFIED; LGPL dynamic linking is OK-with-conditions).
- torch (Apache/BSD set) - only if docling / table-transformer / docTR / marker path is enabled; large.
- py-rust-stemmers license unknown from PyPI metadata (fastembed dep) - verify before shipping fastembed.
- Ghostscript (AGPL), poppler (GPL), PyMuPDF (AGPL), antiword (GPL) - keep out of install tree.

## Recommended stack
| Component | License | Ship in closed? | Ship in OSS core? |
|---|---|---|---|
| openpyxl | MIT | yes | yes |
| python-calamine | MIT | yes | yes |
| xlrd (.xls only) | BSD | yes | yes |
| odfpy (elect Apache-2.0) / calamine for .ods | Apache-2.0 | yes | yes |
| pandas, numpy | BSD-3 | yes | yes |
| pdfplumber / pdfminer.six | MIT | yes | yes |
| pypdf | BSD-3 | yes | yes |
| pypdfium2 (PDFium) | BSD-3 + Apache-2.0 | yes | yes |
| camelot-py 2.x (pdfium backend, no ghostscript extra) | MIT | yes | yes |
| img2table (no surya extra) | MIT | yes | yes |
| opencv-python-headless | Apache-2.0 | yes | yes |
| RapidOCR + PP-OCR ONNX models | Apache-2.0 (code and models, per MODEL_LICENSES.md) | yes | yes |
| Tesseract + tessdata_fast / pytesseract | Apache-2.0 | yes | yes |
| tesseract.js (browser) | Apache-2.0 | yes | yes |
| OnnxTR + Felix92 onnx weights (optional) | Apache-2.0 | yes | yes |
| python-docx / mammoth / docx2python | MIT / BSD-2 / MIT | yes | yes |
| rapidfuzz | MIT | yes | yes |
| jellyfish, textdistance (optional) | MIT | yes | yes |
| model2vec + potion-base-8M, or bge-small-en-v1.5 via fastembed/onnxruntime | MIT / Apache-2.0 (fastembed) | yes | yes |
| pint | BSD-3 | yes | yes |
| dateparser / price-parser / babel | BSD-3 | yes | yes |
| invoice2data (pdfminer/tesseract backends only; or just borrow template idea) | MIT | yes | yes |
| docling (optional heavy path; code MIT, models CDLA-Permissive-2.0/Apache-2.0) | MIT | yes | yes |
| Davis-Bacon wage determinations (data) | US federal public information | yes, with source/date | yes |

## REJECT list
- PyMuPDF/MuPDF - AGPL-3.0 (or paid Artifex).
- poppler / pdftotext (PyPI) - GPL.
- Ghostscript and PyPI `ghostscript` - AGPL / GPL-3.0; so also camelot `ghostscript` extra and OCRmyPDF's Ghostscript path.
- marker-pdf and surya-ocr (and img2table's surya extra) - weights under modified OpenRAIL-M, $5M funding/revenue cap, derivative/distillation reach; code is Apache-2.0 but unusable without weights.
- LayoutLMv3 - CC BY-NC-SA 4.0 (confirmed).
- DDC CWICR data - CC BY-NC 4.0 (confirmed); OpenConstructionERP - AGPL-3.0 pointer.
- RSMeans - proprietary.
- fuzzywuzzy / old python-Levenshtein - GPL (use rapidfuzz).
- CSI MasterFormat, UniFormat (and ASTM E1557), OmniClass title/code lists - CSI license prohibits embedding in commercial construction software; commercial license required; CSI is litigating. Do not ship the lists.
- Uniclass 2015 data via NBS API - API terms forbid derivative/commercial exploitation; bulk download licence unconfirmed (CC BY-ND unverified).
- Microsoft TableSense - no public code/license found.
- Avoid until verified: EasyOCR weights (no weight license found), docTR/Mindee weights (not verified), Donut/CORD and SROIE/FUNSD datasets, TrOCR, npm `xlsx` newer builds, MS-MARCO-trained embedding models if zero residual risk is required (all-MiniLM, arctic-embed, e5 fine-tunes).
