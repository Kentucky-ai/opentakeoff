import queue
from assistant_events import events,SSE_HEADERS


def test_quiet_tool_emits_data_progress_without_finishing_or_repeating_work():
    channel=queue.Queue();channel.put(('tool',{'tool':'detect_rooms'}))
    times=iter([0,2,12])
    stream=events(channel,interval=.001,clock=lambda:next(times))
    assert next(stream)=={'kind':'tool','tool':'detect_rooms'}
    assert next(stream)=={'kind':'progress','tool':'detect_rooms','elapsed_s':10}
    channel.put(('done_tool',{'tool':'detect_rooms','ok':True}));channel.put(None)
    times=iter([14])
    assert list(stream)==[{'kind':'done_tool','tool':'detect_rooms','ok':True}]


def test_live_and_replayed_streams_disable_proxy_transformation():
    assert SSE_HEADERS=={'Cache-Control':'no-cache, no-transform',
                         'X-Accel-Buffering':'no','Content-Encoding':'identity'}
