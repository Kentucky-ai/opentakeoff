"""Bounded local parser execution with a credential-free worker environment."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import platform_compat

ROOT=Path(__file__).resolve().parents[2]
ENV_KEYS={"PATH","HOME","LANG","LC_ALL","TZ","TMPDIR","HTTP_PROXY","HTTPS_PROXY","NO_PROXY",
          "http_proxy","https_proxy","no_proxy","SSL_CERT_FILE","SSL_CERT_DIR","REQUESTS_CA_BUNDLE"}
ENV_KEYS.update({
    'OTP_READING_PYTHON','OTP_TEST_INDEXER_STANDIN','OTP_STANDIN_MODE','OTP_READING_CACHE_DIR','OTP_READ_ODL','OTP_VECTORGRID_WORKERS',
    'OTP_READING_MEMORY_MB','OTP_READING_TIMEOUT_GRID_S','OTP_READING_TIMEOUT_OCR_S',
    'OTP_READING_TIMEOUT_VISIBLE_S','OTP_READING_TIMEOUT_CAD_S','OTP_DWG2DXF','OTP_INK_TEMPLATES',
    'OTP_READ_VECTORGRID','OTP_READ_OCR','OTP_READ_INK','OTP_READ_VISIBLE','OTP_READ_DWG',
    'OTP_ROOMS_ENGINE','OTP_LINEAR_ENGINE','OTP_SYMBOL_LEGEND',
})


class ParserFailure(RuntimeError):
    def __init__(self, engine, reason, detail=None):
        self.engine,self.reason=engine,reason
        self.detail=(detail or '')[:500]
        self.metrics={}
        super().__init__(f"{engine} specification reader: {reason}"+(f": {self.detail}" if self.detail else ''))


def worker_environment():
    env={key:val for key,val in os.environ.items() if key in ENV_KEYS}
    env.update(PYTHONPATH=str(ROOT/"backend"),PYTHONUNBUFFERED="1",HF_HUB_OFFLINE="1",
               TRANSFORMERS_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1",OMP_NUM_THREADS="2",
               OPENBLAS_NUM_THREADS="2",MKL_NUM_THREADS="2",TOKENIZERS_PARALLELISM="false",
               JAVA_TOOL_OPTIONS="-Xmx2048m -XX:ActiveProcessorCount=2")
    return env


def tree_rss(pid):
    """Resident bytes for the worker and descendants, never command arguments."""
    # Some container kernels do not expose task/*/children. Build ancestry from
    # stat's PPid instead; include children started by any task in the process.
    processes={};children={}
    proc_root=Path('/proc')
    if not proc_root.exists():
        # Windows has neither procfs nor ps: psutil reads numeric counters only.
        if platform_compat.IS_WINDOWS:
            measured=platform_compat.process_tree_rss(pid)
            if measured is not None:return measured
        # macOS development hosts have no procfs. Request numeric fields only:
        # process arguments/environment can contain credentials. Do not silently
        # disable the memory guard if the process inventory cannot be read.
        output=subprocess.check_output(['/bin/ps','-axo','pid=,ppid=,rss='],
                                       text=True,timeout=1)
        for line in output.splitlines():
            try:process,parent,rss=map(int,line.split())
            except ValueError:continue
            processes[process]=max(0,rss)*1024
            children.setdefault(parent,[]).append(process)
    for entry in proc_root.iterdir() if proc_root.exists() else ():
        if not entry.name.isdigit():continue
        try:
            fields=(entry/'stat').read_text().rsplit(')',1)[1].split()
            process=int(entry.name);parent=int(fields[1])
            processes[process]=max(0,int(fields[21]))*os.sysconf('SC_PAGE_SIZE')
            children.setdefault(parent,[]).append(process)
        except (OSError,ValueError,IndexError):pass
    total=0; pending=[pid];seen=set()
    while pending:
        child=pending.pop()
        if child in seen:continue
        seen.add(child)
        total+=processes.get(child,0)
        pending.extend(children.get(child,()))
    return total


