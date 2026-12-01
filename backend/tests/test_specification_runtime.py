"""The memory guard must count native subprocesses, not only their Python parent."""
import subprocess
import sys

from specifications.runtime import tree_rss


def test_non_procfs_inventory_counts_descendants_without_command_arguments(monkeypatch):
    from specifications import runtime
    monkeypatch.setattr(runtime.Path, 'exists', lambda self: False)
    def inventory(command, **kwargs):
        assert command == ['/bin/ps', '-axo', 'pid=,ppid=,rss=']
        assert kwargs == {'text': True, 'timeout': 1}
        return '10 1 1024\n11 10 2048\n12 11 4096\n99 1 99999\ninvalid\n'
    monkeypatch.setattr(runtime.subprocess, 'check_output', inventory)
    assert tree_rss(10) == 7*1024*1024


def test_non_procfs_inventory_failure_never_disables_memory_guard(monkeypatch):
    import pytest
    from specifications import runtime
    monkeypatch.setattr(runtime.Path, 'exists', lambda self: False)
    def failed(*args, **kwargs):
        raise subprocess.TimeoutExpired('ps', 1)
    monkeypatch.setattr(runtime.subprocess, 'check_output', failed)
    with pytest.raises(subprocess.TimeoutExpired):
        tree_rss(10)


def test_geometry_worker_keeps_public_reader_configuration_but_never_credentials(monkeypatch):
    from specifications.runtime import worker_environment
    monkeypatch.setenv('OTP_READING_CACHE_DIR','/tmp/fictional-reading-cache')
    monkeypatch.setenv('OTP_ROOMS_ENGINE','on')
    monkeypatch.setenv('ANTHROPIC_API_KEY','fictional-secret')
    environment=worker_environment()
    assert environment['OTP_READING_CACHE_DIR']=='/tmp/fictional-reading-cache'
    assert environment['OTP_ROOMS_ENGINE']=='on'
    assert 'ANTHROPIC_API_KEY' not in environment


def test_tree_memory_includes_child_created_by_non_main_thread():
    code='''import subprocess,threading,time,sys
def spawn():
 p=subprocess.Popen([sys.executable,'-c','import time; buf=bytearray(64*1024*1024); print("ready",flush=True); time.sleep(15)'],stdout=subprocess.PIPE,text=True)
 try:
  p.stdout.readline();print('ready',flush=True);p.wait()
 finally:p.terminate();p.wait()
t=threading.Thread(target=spawn);t.start();t.join()
'''
    parent=subprocess.Popen([sys.executable,'-u','-c',code],stdout=subprocess.PIPE,text=True,
                            start_new_session=True)
    try:
        assert parent.stdout.readline().strip()=='ready'
        assert tree_rss(parent.pid)>64*1024*1024
    finally:
        import os,signal
        os.killpg(parent.pid,signal.SIGKILL);parent.wait()
