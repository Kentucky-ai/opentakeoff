"""Seed only a fresh disposable e2e/bootstrap.py tenant, using the real importer."""
import argparse
import json
import os
from pathlib import Path
import sys

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('root', type=Path)
parser.add_argument('--rows', type=int, default=2000)
args = parser.parse_args()
root = args.root.resolve()
if not (root / 'seats.json').is_file() or not 1 <= args.rows <= 10000:
    parser.error('use a fresh bootstrap fixture root and 1..10000 rows')
os.environ['SPLINE_WORKSPACE'] = str(root / 'workspace')
os.environ['OTP_MULTI_REPLICA'] = '0'
os.environ['OTP_COLLAB_STORE'] = 'files'
os.environ.pop('DATABASE_URL', None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'backend'))
import costbook
if costbook.load()['items']:
    parser.error('fixture must have an empty costbook; existing data will not be replaced')
rows = [{'id': f'item{i:04d}', 'name': f'Fictional item {i:04d}', 'unit': 'sf', 'unit_cost': 5} for i in range(args.rows)]
preview = costbook.preview('items', json.dumps(rows).encode(), 'Fictional browser seed.json')
assert not preview['row_errors']
costbook.commit(preview['preview_id'])
print(f'Seeded {args.rows} original fictional rows through the existing importer')
