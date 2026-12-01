"""Killable geometry work with resident-tree and wall-clock limits."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import platform_compat
import plan_reading
import time
from specifications.runtime import ROOT,worker_environment,tree_rss


# Manual tools (owner rule: "symbol sweep is a manual tool"): counting a symbol from the user's seed and tracing a line
# the user picked work for everyone, with no Plan Indexer and no account. Their child may read what the tool needs.
MANUAL_TOOLS = frozenset({'symbol_sweep', 'trace_line'})


def _environment(payload, module):
    env = worker_environment()
    if module == 'analysis_operations' and payload.get('tool') in MANUAL_TOOLS:
        return {**env, plan_reading.GRANT_ENV: '1'}
    return plan_reading.child_env(env)        # reading plans (rooms from their labels, ...): the Plan Indexer


def run(payload, *, timeout=45., memory_mb=1536, module='analysis_rooms'):
    started=time.monotonic();peak=0;reason=None
    with tempfile.TemporaryDirectory(prefix='otp-analysis-') as directory:
        partial=Path(directory)/'partial.json'
        with tempfile.TemporaryFile() as source,tempfile.TemporaryFile() as output,tempfile.TemporaryFile() as errors:
            source.write(json.dumps({**payload,'partial_path':str(partial)},allow_nan=False).encode());source.seek(0)
            command=[sys.executable,'-m','reading.sidecar.run','--memory-mb',str(memory_mb),
                     # V8 reserves pointer-compression/GC address ranges before
                     # using their pages. Match the native reader allowance;
                     # the resident process-tree cap below remains unchanged.
                     '--native-reserve-mb','24576','--module',module]
            process=subprocess.Popen(command,cwd=ROOT,stdin=source,stdout=output,stderr=errors,
                                     env=_environment(payload,module),**platform_compat.NEW_PROCESS_GROUP)
            platform_compat.adopt(process)
            try:
                while process.poll() is None:
                    peak=max(peak,tree_rss(process.pid))
                    if time.monotonic()-started>=timeout:reason='timeout'
                    elif peak>memory_mb*1024*1024:reason='memory_limit'
                    elif max(os.fstat(output.fileno()).st_size,os.fstat(errors.fileno()).st_size)>16*1024*1024:reason='output_limit'
                    if reason:break
                    time.sleep(.025)
                if reason is None:
                    if process.returncode:reason='process_failed'
                    else:
                        output.seek(0)
                        try:result=json.load(output)
                        except (ValueError,UnicodeError):reason='invalid_result'
            finally:
                platform_compat.kill_process_group(process)
                process.wait()
        if reason:
            try:result=json.loads(partial.read_text())
            except (OSError,ValueError):result={'coverage':{'analyzed_fraction':0}}
            tool=payload.get('tool','detect_rooms')
            defaults={
                'detect_rooms':{'rooms':[]},
                'trace_room':{'status':'partial','verts_norm':[]},
                'trace_line':{'status':'partial','points_norm':[]},
                'symbol_sweep':{'seed':{'thin':True,'segments':0,'length_px':0},'sheets':[],
                                'totals':{'matches':0,'dropped':0,'withheld':0}},
            }
            result={**defaults[tool],**result}
            if tool == 'symbol_sweep' and result.get('seed') == defaults[tool]['seed']:
                wire=payload.get('job',{}).get('wire',{})
                result['seed']={**result['seed'],'measurement_available':False,
                                'engine':wire.get('engine','v1'),
                                **({'affine':wire['affine']} if 'affine' in wire else {})}
            fallback={
                'detect_rooms':'Use detect_rooms with a smaller region; then trace_room at a room label; draw unresolved rooms manually.',
                'trace_room':'Choose another seed or draw this room manually.',
                'trace_line':'Trace shorter segments through the intended line, or draw unresolved segments manually.',
                'symbol_sweep':'Choose a complete legend symbol or user-picked example, then count unresolved instances manually.',
            }[tool]
            result.update(partial=True,reason=reason,
                          message='Analysis stopped at its budget. Keep any returned candidates; finish unresolved work manually.',
                          next=fallback+' Do not repeat identical input.')
            if tool == 'symbol_sweep' and result.get('seed',{}).get('measurement_available') is False:
                result['message']+=' Seed measurements are unavailable; zero placeholders do not establish a thin or invalid seed.'

        result['metrics']={'seconds':round(time.monotonic()-started,3),'peak_tree_rss_bytes':peak}
        return result
