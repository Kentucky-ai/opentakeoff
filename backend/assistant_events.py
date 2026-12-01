"""Live progress frames keep quiet tool calls visible through HTTP proxies."""
import queue
import time

SSE_HEADERS = {'Cache-Control': 'no-cache, no-transform',
               'X-Accel-Buffering': 'no', 'Content-Encoding': 'identity'}


def events(channel, *, interval=8, clock=time.monotonic):
    started=clock();tool=None;tool_started=started
    while True:
        try:item=channel.get(timeout=interval)
        except queue.Empty:
            yield {'kind':'progress','tool':tool,'elapsed_s':int(clock()-tool_started)}
            continue
        if item is None:return
        kind,data=item
        if kind=='tool':tool=data.get('tool');tool_started=clock()
        elif kind=='done_tool':tool=None;tool_started=clock()
        yield {'kind':kind,**data}
