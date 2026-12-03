"""Exercise real cross-process Explorer handoff and accumulation."""
import os,sys,tempfile,time,subprocess,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
os.environ['QT_QPA_PLATFORM']='offscreen'
with tempfile.TemporaryDirectory(prefix='prism-shell-') as tmp:
    os.environ['PRISM_SHELL_ID']=tmp;os.environ['PRISM_CONFIG_DIR']=tmp
    from PySide6.QtWidgets import QApplication
    from app import Window,setup_fonts
    from shell_bridge import ShellBridge,attach_shell
    from demo import create_demo
    app=QApplication([]);setup_fonts(app);window=Window();window.show()
    bridge=ShellBridge();assert bridge.start([]);attach_shell(window,bridge,[])
    demo=Path(tmp)/'demo';create_demo(demo)
    exe=Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'dist/PrismCompare/PrismCompare.exe'
    def pump(predicate,timeout=20):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            app.processEvents();time.sleep(.01)
            if predicate():return
        raise AssertionError('IPC/UI timeout')
    def send(paths,command='--shell'):
        children=[subprocess.Popen([str(exe),command,str(p)],creationflags=subprocess.CREATE_NO_WINDOW) for p in paths]
        pump(lambda:all(p.poll() is not None for p in children))
        assert all(p.returncode==0 for p in children)
    send([demo/'A/01_color_study.png'])
    pump(lambda:window.bundle and window.preview_id is None)
    assert window.active_count()==1 and window.panes[0].image.isVisible() and not window.details.isVisible()
    assert window.display_paths==[str(demo/'A/01_color_study.png')]
    send([demo/f'{letter}/01_color_study.png' for letter in 'BCD'])
    pump(lambda:window.bundle is not None and window.active_count()==4 and window.preview_id is None)
    assert len(window.bundle['images'])==4
    send([demo/'A',demo/'B'])
    pump(lambda:window.mode.currentIndex()==0 and window.active_count()==2 and len(window.rows)==5 and window.bundle is not None and window.preview_id is None)
    window.grab().save(str(ROOT/'validation/shell_window.png'))
    original=list(window.display_paths)
    send([demo/'A/01_color_study.png'],'--shell-new')
    pump(lambda:bool(getattr(app,'comparison_windows',())))
    fresh,=app.comparison_windows
    pump(lambda:fresh.bundle is not None and fresh.preview_id is None)
    assert window.display_paths==original and fresh.active_count()==1 and fresh.panes[0].image.isVisible()
    send([demo/'B/01_color_study.png'])
    pump(lambda:fresh.active_count()==2 and fresh.bundle and len(fresh.bundle['images'])==2 and fresh.preview_id is None)
    assert window.display_paths==original
    third_paths=[demo/'C/01_color_study.png',demo/'D/01_color_study.png']
    send(third_paths,'--shell-new')
    pump(lambda:len(app.comparison_windows)==2)
    third,=app.comparison_windows-{fresh}
    pump(lambda:third.bundle is not None and third.preview_id is None)
    assert set(third.display_paths)=={str(path) for path in third_paths}
    assert window.display_paths==original and fresh.active_count()==2 and third.isVisible()
    window.close();pump(lambda:not window.isVisible())
    assert bridge.server.isListening()
    third.close();pump(lambda:not third.isVisible())
    fresh.close();pump(lambda:not fresh.isVisible())
    assert not bridge.server.isListening()
    result={'ok':True,'checks':['single file opens as a preview','four image comparison','two folder comparison','single image previews in an independent window','next plain selection compares in the new window','third independent window preserves both existing groups','IPC remains available after first window closes']}
    (ROOT/'validation/shell_results.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result));window.close();pump(lambda:not window.isVisible())
