"""Regenerate the fictional font fixture (development-only fonttools dependency).

Glyph outlines are synthetic triangles, not third-party fonts. Four pages test
MacRoman cmap decoding, explicit Encoding, ToUnicode, and symbol-only rejection.
"""
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables._c_m_a_p import CmapSubtable
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject as D, NameObject as N, NumberObject as I, ArrayObject as A, DecodedStreamObject as S
from io import BytesIO
from pathlib import Path

def fixture():
 w=PdfWriter()
 for mode in ('mac','explicit','unicode','symbol_only'):
  fb=FontBuilder(1000,isTTF=True);names=['.notdef','space','A','B','eacute'];fb.setupGlyphOrder(names)
  glyphs={}
  for i,name in enumerate(names):
   pen=TTGlyphPen(None)
   if name!='space':
    pen.moveTo((50,0));pen.lineTo((100+i*60,700));pen.lineTo((500,0));pen.closePath()
   glyphs[name]=pen.glyph()
  fb.setupGlyf(glyphs);fb.setupHorizontalMetrics({n:(600,0) for n in names});fb.setupHorizontalHeader(ascent=800,descent=-200)
  fb.setupCharacterMap({32:'space',65:'A',66:'B',233:'eacute'});fb.setupNameTable({'familyName':'Fictional Native Reader','styleName':'Regular','uniqueFontIdentifier':'OTP Synthetic Font Test','fullName':'Fictional Native Reader','psName':'FictionalNativeReader'})
  fb.setupOS2(sTypoAscender=800,sTypoDescender=-200,usWinAscent=800,usWinDescent=200);fb.setupPost(keepGlyphNames=False);fb.setupMaxp()
  maps=[]
  for platform,encoding,offset in [(1,0,0),(3,0,0xf000)]:
   if mode=='symbol_only' and platform==1:continue
   t=CmapSubtable.newSubtable(4 if platform==3 else 0);t.platformID=platform;t.platEncID=encoding;t.language=0;t.cmap={c+offset:n for c,n in ((32,'space'),(65,'A'),(66,'B'),(142,'eacute'))};maps.append(t)
  fb.font['cmap'].tables=maps;buf=BytesIO();fb.save(buf)
  fs=S();fs.set_data(buf.getvalue());fs[N('/Length1')]=I(len(buf.getvalue()))
  fd=D({N('/Type'):N('/FontDescriptor'),N('/FontName'):N('/FictionalNativeReader'),N('/Flags'):I(4),N('/FontBBox'):A([I(x) for x in (0,-200,600,800)]),N('/ItalicAngle'):I(0),N('/Ascent'):I(800),N('/Descent'):I(-200),N('/CapHeight'):I(700),N('/StemV'):I(80),N('/FontFile2'):w._add_object(fs)})
  font=D({N('/Type'):N('/Font'),N('/Subtype'):N('/TrueType'),N('/BaseFont'):N('/FictionalNativeReader'),N('/FirstChar'):I(0),N('/LastChar'):I(255),N('/Widths'):A([I(600)]*256),N('/FontDescriptor'):w._add_object(fd)})
  if mode=='explicit':font[N('/Encoding')]=N('/WinAnsiEncoding')
  if mode=='unicode':
   cm=S();cm.set_data(b'/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CIDSystemInfo << /Registry (OTP) /Ordering (Test) /Supplement 0 >> def /CMapName /OTPTest def /CMapType 2 def 1 begincodespacerange <00> <FF> endcodespacerange 4 beginbfchar <20> <0020> <41> <0058> <42> <0059> <8E> <005A> endbfchar endcmap CMapName currentdict /CMap defineresource pop end end');font[N('/ToUnicode')]=w._add_object(cm)
  p=w.add_blank_page(width=612,height=792);p[N('/Resources')]=D({N('/Font'):D({N('/F1'):w._add_object(font)})});stream=S();stream.set_data(b'BT /F1 24 Tf 72 600 Td (AB \216) Tj ET');p[N('/Contents')]=w._add_object(stream)
 target=Path(__file__).with_name('native-font-mappings.pdf');w.write(target)
fixture()
