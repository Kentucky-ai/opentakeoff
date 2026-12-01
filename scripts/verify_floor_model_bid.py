"""Replay the independent Office106/base + Office107/alternate export checks.

Usage: python scripts/verify_floor_model_bid.py EVIDENCE_DIRECTORY
Requires openpyxl and the backend's PDF reader (pdfdoc, PDFium); no network, credentials or paid inference.
"""
from pathlib import Path
from decimal import Decimal as D,ROUND_HALF_UP
import json,hashlib
import openpyxl
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'backend'))
import pdfdoc
folder=Path(sys.argv[1]);doc=json.loads((folder/'reviewed-flooring.json').read_text());cond=next(c for c in doc['conditions']if c['id']=='cnd-14bf12ab');shapes=[s for s in doc['shapes']if s['condition_id']==cond['id']];assert cond['work_package_id']=='flooring'and cond['flooring_type']=='lvt';assert len(shapes)==2 and all(s['origin']['reviewed'] for s in shapes);assert sorted(s['computed']['area_sf']for s in shapes)==[191.1,307.68];assert next(s for s in shapes if s['computed']['area_sf']>300)['alternate']=='alt-1';assert not next(s for s in shapes if s['computed']['area_sf']<200).get('alternate')
w=openpyxl.load_workbook(folder/'Takeoff-cost.xlsx',data_only=True);r=list(w['Takeoff'].values);rows=[dict(zip(r[0],v))for v in r[1:]];assert len(rows)==3 and all(r['work_package_id']=='flooring'and r['scope_item_ref']=='SI-b50fa437b8'for r in rows)
mat=next(r for r in rows if r['role']=='finish');lab=next(r for r in rows if r['role']=='labor');hold=next(r for r in rows if r['role']=='adhesive');assert mat['qty']==210.21 and mat['waste_pct']==.1 and mat['unit_price']==4 and mat['extended']==840.84;assert lab['qty']==191.1 and lab['unit_price']==2 and lab['extended']==382.2;assert hold['qty']is None and hold['extended']is None and hold['needs_qty']and hold['matched_by']=='stub'
def bid(material,labor):return (material*4*D('1.02')/D('.7')*D('1.06')+labor*2/D('.7')).quantize(D('.01'),rounding=ROUND_HALF_UP)
base=bid(D('210.21'),D('191.10'));with_alt=bid(D('548.66'),D('498.78'));delta=with_alt-base;assert (base,delta,with_alt)==(D('1844.74'),D('2970.12'),D('4814.86'))
pdf=next(folder.glob('*.pdf'));p=pdfdoc.open_pdf(pdf);text='\n'.join(page.get_text()for page in p);assert 'DRAFT' in text and '$1,844.74'in text and 'ADD $2,970.12'in text and 'Division 9 flooring'in text and 'OFFICE106 BASE / OFFICE107 ALTERNATE #1'in text and 'carry no measured quantity'in text
bs=openpyxl.load_workbook(next(folder.glob('*Bid Sheet.xlsx')),data_only=True);assert 'Alternates'in bs.sheetnames and 'Warnings'in bs.sheetnames;alt=list(bs['Alternates'].values);flat=str(alt);assert 'Alternate #1'in flat and '307.68'in flat and '338.45'in flat
out={'status':'passed','package':'flooring','source':'SET04 A102/A601','area_base_sf':191.1,'area_alternate_sf':307.68,'material_base_sf':210.21,'material_alternate_increment_sf':338.45,'base_known_priced_usd':str(base),'alternate_increment_usd':str(delta),'base_plus_alternate_usd':str(with_alt),'adhesive_hold':{'quantity':None,'extension':None,'needs_qty':True,'stub_rate_not_a_quote':True},'contractor_edit':json.loads((folder/'contractor-edit.json').read_text()),'validation':'Independent Decimal base/with-alternate bid difference, actual four UI-downloaded files, correct Flooring package and preserved unquantified hold','limitations':['Fictional4/2USD rates,10%trial waste','Full installed system remains unresolved; exported PDF marked DRAFT','Existing real model jobs migrated into production cache; no new vendor POST in this run'],'downloads':[{'name':p.name,'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}for p in folder.iterdir()]};print(json.dumps(out,indent=2))
