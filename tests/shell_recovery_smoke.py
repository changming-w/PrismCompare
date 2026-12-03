"""Oversized Explorer batches must not poison the next selection or reopening."""
import os,sys,time,tempfile,json,threading
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from PySide6.QtWidgets import QApplication
from PySide6.QtNetwork import QLocalSocket
from app import Window,setup_fonts
from shell_bridge import ShellBridge,attach_shell
from demo import create_demo
app=QApplication([]);setup_fonts(app)
def wait(fn):
    end=time.monotonic()+30
    while not fn():
        app.processEvents();time.sleep(.01)
        assert time.monotonic()<end,'timeout'
with tempfile.TemporaryDirectory() as temp:
    os.environ['PRISM_CONFIG_DIR']=temp;os.environ['PRISM_SHELL_ID']=temp
    root=create_demo(Path(temp)/'demo');w=Window();w.show();bridge=ShellBridge();assert bridge.start([]);attach_shell(w,bridge,[])
    paths=[str(root/x/'01_color_study.png') for x in 'ABCD']+[str(root/x/'02_identical.png') for x in 'AB']
    with patch('PySide6.QtWidgets.QMessageBox.warning') as warning:
        bridge.received.emit(paths);wait(lambda:warning.call_count==1)
        bridge.received.emit(paths[:1]);bridge.received.emit(paths[1:2])
        wait(lambda:w.bundle and w.preview_id is None)
        assert w.active_count()==2 and warning.call_count==1
        # Overflow an already populated four-source group, then replace cleanly.
        bridge.received.emit(paths[2:4]);wait(lambda:w.active_count()==4 and w.preview_id is None)
        bridge.received.emit(paths[4:]);wait(lambda:warning.call_count==2)
        bridge.received.emit(paths[:2]);wait(lambda:w.active_count()==2 and w.preview_id is None)
    # Closing must immediately release IPC even when a worker has not returned.
    with patch.object(w.pool,'activeThreadCount',return_value=1):w.close()
    assert w.closing and not bridge.server.isListening() and not w.shell_timer.isActive()
    reopened=ShellBridge();assert reopened.start([]),'Closing process retained IPC endpoint'
    bridge.received.emit(paths);assert not w.shell_timer.isActive()
    other=Window();other.show();attach_shell(other,reopened,paths[:2]);wait(lambda:other.bundle and other.preview_id is None)
    assert other.active_count()==2
    other.close();w.close();wait(lambda:not w.pool.activeThreadCount() and not other.pool.activeThreadCount() and not w.thumb_pool.activeThreadCount() and not other.thumb_pool.activeThreadCount())

    old=ShellBridge();assert old.start([])
    class CloseDuringConnection(QLocalSocket):
        def waitForConnected(self,timeout):
            connected=super().waitForConnected(timeout)
            if connected and old.server.isListening():old.stop()
            return connected

    replacement=ShellBridge()
    with patch('shell_bridge.QLocalSocket',CloseDuringConnection):
        assert replacement.start(paths[:2],new_window=True)
    assert replacement.server.isListening() and not old.server.isListening()
    recovered=Window();recovered.show();attach_shell(recovered,replacement,paths[:2],new_window=True)
    wait(lambda:recovered.bundle and recovered.preview_id is None)
    assert recovered.display_paths==paths[:2]

    class RejectWrites(QLocalSocket):
        def write(self,payload):return -1

    fallback=ShellBridge()
    with patch('shell_bridge.QLocalSocket',RejectWrites):
        assert fallback.start(paths[2:3])
    assert replacement.server.isListening() and not fallback.server.isListening()
    standalone=Window();standalone.show();attach_shell(standalone,fallback,paths[2:3])
    wait(lambda:standalone.bundle and standalone.preview_id is None)
    assert standalone.display_paths==paths[2:3] and recovered.display_paths==paths[:2]
    checking=threading.Event()
    release=threading.Event()
    real_stat=Path.stat
    def slow_stat(path,*args,**kwargs):
        if str(path)==paths[2] and not release.is_set():
            checking.set()
            assert release.wait(10),'slow source was not released'
        return real_stat(path,*args,**kwargs)
    try:
        with patch.object(Path,'stat',slow_stat):
            replacement.received_new.emit(paths[2:4])
            replacement.received_new.emit(paths[4:6])
            wait(lambda:checking.is_set() and len(app.comparison_windows)==2)
            wait(lambda:any(item.bundle and item.display_paths==paths[4:6] for item in app.comparison_windows))
            release.set()
            wait(lambda:any(item.bundle and item.display_paths==paths[2:4] for item in app.comparison_windows))
    finally:release.set()
    independent=list(app.comparison_windows)
    for item in independent:item.close()
    wait(lambda:not app.comparison_windows)
    standalone.close();recovered.close()
    wait(lambda:not standalone.isVisible() and not recovered.isVisible())
    result={'ok':True,'checks':['six rejected then two accepted','overflow of existing four then new pair','IPC released before worker shutdown','old window cannot receive or reopen','new window opens two sources','closing during pipe handoff recovers and opens both selected files','failed writes open locally without replacing the live listener','separate new-window requests work while another is waiting on a path']}
    Path('validation/shell_recovery_results.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result),flush=True)
