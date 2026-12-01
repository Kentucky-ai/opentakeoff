"""Build a valid 12-page synthetic PDF (~24 MiB) for transport tests, not extraction accuracy."""
import sys
from pathlib import Path
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject
writer = PdfWriter()
source = PdfReader(Path(__file__).resolve().parents[1] / 'scripts/fixtures/room-plan-set.pdf')
for index in range(12):
    page = writer.add_page(source.pages[index % len(source.pages)])
    padding = DecodedStreamObject()
    contents = page.get_contents()
    original = contents.get_data() if contents is not None else b''
    padding.set_data(original + b'\n%' + b' fictional transport padding ' * 75000 + b'\n')
    page[NameObject('/Contents')] = writer._add_object(padding)
with open(sys.argv[1], 'wb') as output:
    writer.write(output)
check = PdfReader(sys.argv[1])
assert len(check.pages) == 12
for index, page in enumerate(check.pages):
    assert page.extract_text().strip() == source.pages[index % len(source.pages)].extract_text().strip()
print(Path(sys.argv[1]).stat().st_size)
