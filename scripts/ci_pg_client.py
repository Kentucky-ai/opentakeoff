#!/usr/bin/env python3
"""CI-only pg client bridge: use the disposable service's exact client via streaming stdin/stdout."""
import os
from pathlib import Path
import subprocess
import sys


def run(tool,args):
    service=os.environ.get('OTP_CI_POSTGRES_CONTAINER','')
    if not service or tool not in {'pg_dump','pg_restore'}:
        raise RuntimeError('CI PostgreSQL service and client name required')
    command=['docker','exec','-i']
    # Docker copies named environment variables. Credential values never appear in argv.
    for name in ['PGDATABASE','PGUSER','PGPASSWORD','PGOPTIONS','PGSSLMODE']:
        if name in os.environ:command+=['-e',name]
    command+=['-e','PGHOST=127.0.0.1','-e','PGPORT=5432',service,tool]
    source=destination=None
    forwarded=list(args)
    if tool=='pg_dump':
        if '--file' in forwarded:
            index=forwarded.index('--file');destination=Path(forwarded[index+1]);del forwarded[index:index+2]
    else:
        if forwarded and not forwarded[-1].startswith('-'):
            source=Path(forwarded.pop())
    command+=forwarded
    with (source.open('rb') if source else open(os.devnull,'rb')) as stdin:
        if destination:
            with destination.open('wb') as stdout:return subprocess.run(command,stdin=stdin,stdout=stdout).returncode
        return subprocess.run(command,stdin=stdin).returncode


if __name__=='__main__':
    executable=Path(sys.argv[0]).name
    try:raise SystemExit(run(executable,sys.argv[1:]))
    except Exception:
        print('CI PostgreSQL client bridge failed',file=sys.stderr);raise SystemExit(1)
