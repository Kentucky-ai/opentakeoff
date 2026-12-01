# OpenDataLoader native TrueType decoding patch

This modifies veraPDF Parser 1.31.66's `TrueTypeFontProgram`, bundled in
OpenDataLoader PDF 2.5.13. Source: veraPDF/veraPDF-parser commit
`50836fa1c173597b100fde2500fef3a56e9206c1`. The modified source retains its
copyright and is distributed under MPL-2.0 (see LICENSE.MPL).

Without an explicit PDF Encoding, the original `getGlyphName` returns a blank
sentinel even when the embedded font declares a Macintosh Roman cmap (platform
1, encoding 0). Consequently the reader replaces characters and can publish an
empty successful result. The patch uses the existing Mac Roman glyph-name table
only for character codes actually present with a nonzero glyph in that cmap.
Existing explicit encodings and ToUnicode mappings keep precedence. Fonts without
that cmap remain unresolved and need OCR; Windows-symbol mappings alone do not
establish Unicode character identity.

This is a local extraction-reader patch, not a PDF/A conformance validator.
It changes neither source PDFs nor geometry, rendering, page ordering, layout
algorithms, table detection, or OCR routing. No fallback reader or AI is involved.

`build.py` requires the exact released JAR SHA-256 and compiles only this class
with Java 11 bytecode. A JDK is used at image build time; runtime still needs only
a JRE. Unknown reader upgrades fail closed. It writes a hash receipt alongside
the JAR; the specification probe records that receipt in its cache identity.
Rebase and rerun the regression checks when upgrading OpenDataLoader; remove this
patch when the upstream reader supplies an equivalent fix.
