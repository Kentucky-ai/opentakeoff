"""Real Java reader regression. Set OTP_ODL_REGRESSION_JAR to run locally."""
import json
import os
from pathlib import Path
import subprocess

import pytest


def test_embedded_mac_roman_without_encoding_and_mapping_precedence(tmp_path):
    jar=os.getenv('OTP_ODL_REGRESSION_JAR')
    if not jar:pytest.skip('requires the pinned patched Java reader')
    source=Path(__file__).parent/'fixtures/opendataloader/native-font-mappings.pdf'
    subprocess.run(['java','-Xmx512m','-Djava.awt.headless=true','-jar',jar,str(source),
                    '--output-dir',str(tmp_path),'--format','json','--hybrid','off'],
                   check=True,capture_output=True,timeout=30)
    raw=json.loads((tmp_path/'native-font-mappings.json').read_text())
    by_page={};nodes=[raw]
    while nodes:
        node=nodes.pop()
        if isinstance(node,list):nodes.extend(node)
        elif isinstance(node,dict):
            if isinstance(node.get('content'),str):
                by_page.setdefault(node['page number'],[]).append(node['content'])
            nodes.extend(v for v in node.values() if isinstance(v,(list,dict)))
    text={page:' '.join(values).strip() for page,values in by_page.items()}
    assert text.get(1)=='AB é'  # Actual Macintosh Roman cmap, no PDF encoding.
    assert text.get(2)=='AB Ž'  # Explicit WinAnsi wins over the Mac cmap.
    assert text.get(3)=='XY Z'  # Explicit ToUnicode wins over both.
    assert not text.get(4)     # A Windows-symbol cmap alone proves no Unicode mapping.
