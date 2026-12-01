"""A temporary, additive personal token for a disposable local browser tenant."""
import json
import os
from pathlib import Path
import secrets
import sys
from datetime import datetime, timezone
from urllib.parse import urlparse

if not os.environ.get('SPLINE_WORKSPACE') or urlparse(os.environ.get('DATABASE_URL','')).hostname not in ('127.0.0.1','localhost'):
    raise SystemExit('Use a disposable local tenant.')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import agent_tokens
from collab import identity

operation,identifier=sys.argv[1:3]
rows=agent_tokens._load()
if operation=='create':
    person=identity.by_id(sys.argv[3])
    if not person:raise SystemExit('Synthetic seat not found')
    token=agent_tokens.TOKEN_PREFIX+secrets.token_urlsafe(32)
    rows.append({'name':person['name'],'user_id':person['user_id'],'sha256':agent_tokens._digest(token),
        'created':datetime.now(timezone.utc).isoformat(),'test_id':identifier})
    agent_tokens._save(rows)
    print(token)  # Captured by the browser fixture; never written to its log.
elif operation=='remove':agent_tokens._save([row for row in rows if row.get('test_id')!=identifier])
else:raise SystemExit('Unknown fixture operation')
