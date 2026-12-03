"""User-local IPC for Explorer context-menu invocations (sources remain read-only)."""
import hashlib,json,os,stat,tempfile,time
from collections import deque
from pathlib import Path
from PySide6.QtCore import QLockFile,QTimer,QObject,QRunnable,QThreadPool,Signal,Qt
from PySide6.QtNetwork import QLocalServer,QLocalSocket

class ShellBridge(QObject):
    received=Signal(list)
    received_new=Signal(list)
    paths_checked=Signal(object,object)
    def __init__(self):
        super().__init__();self.connections=[]
        key=os.environ.get('PRISM_SHELL_ID',str(Path.home()))
        self.name='PrismCompare-v2-'+hashlib.sha256(key.encode()).hexdigest()[:20]
        self.server=QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self.accept)
    def start(self,paths,*,new_window=False):
        """Keep this process open unless the request was forwarded to a peer."""
        lock=QLockFile(str(Path(tempfile.gettempdir())/(self.name+'.lock')))
        if not lock.tryLock(5000):return True
        try:
            message={'new_window':True,'paths':paths} if new_window else paths
            payload=(json.dumps(message,ensure_ascii=False)+'\n').encode('utf-8')
            missing=(QLocalSocket.LocalSocketError.ServerNotFoundError,QLocalSocket.LocalSocketError.ConnectionRefusedError)
            for _ in range(2):
                socket=QLocalSocket();socket.connectToServer(self.name)
                if socket.waitForConnected(200):
                    if not paths:
                        socket.disconnectFromServer()
                        return False
                    if self._send(socket,payload):
                        # The peer confirms it parsed the request. A drained local
                        # buffer alone does not mean the receiving window got it.
                        received=self._wait_for_receipt(socket)
                        socket.abort()
                        return not received
                elif socket.error() in missing:
                    # The old window may have closed between connection and write.
                    QLocalServer.removeServer(self.name)
                    if self.server.listen(self.name):return True
                socket.abort()
            # An unavailable peer must not discard the user's selection.
            return True
        finally:lock.unlock()
    @staticmethod
    def _send(socket,payload):
        if socket.write(payload)!=len(payload):return False
        deadline=time.monotonic()+1.5
        while socket.bytesToWrite():
            remaining=int((deadline-time.monotonic())*1000)
            if remaining<=0 or not socket.waitForBytesWritten(remaining):
                break
        return socket.state()==QLocalSocket.LocalSocketState.ConnectedState and socket.bytesToWrite()==0
    @staticmethod
    def _wait_for_receipt(socket):
        deadline=time.monotonic()+2
        while not socket.canReadLine():
            remaining=int((deadline-time.monotonic())*1000)
            if remaining<=0 or not socket.waitForReadyRead(remaining):
                if not socket.canReadLine():return False
                break
        return bytes(socket.readLine())==b'ok\n'
    def accept(self):
        while self.server.hasPendingConnections():
            socket=self.server.nextPendingConnection();self.connections.append(socket)
            socket.readyRead.connect(lambda s=socket:self.read(s))
            socket.disconnected.connect(lambda s=socket:self.dispose(s))
            self.read(socket)
    def read(self,socket):
        while socket.canReadLine():
            try:
                message=json.loads(bytes(socket.readLine()).decode('utf-8'))
                new_window=isinstance(message,dict) and message.get('new_window') is True
                paths=message.get('paths') if new_window else message
                if isinstance(paths,list) and len(paths)<=64 and all(isinstance(p,str) for p in paths):
                    (self.received_new if new_window else self.received).emit(paths)
                    if socket.state()==QLocalSocket.LocalSocketState.ConnectedState:
                        socket.write(b'ok\n')
            except (ValueError,UnicodeError):pass
    def dispose(self,socket):
        self.read(socket)
        if socket in self.connections:self.connections.remove(socket)
        socket.deleteLater()
    def stop(self):
        # Release the IPC endpoint immediately, even while workers finish closing.
        self.server.close()
        for socket in list(self.connections):socket.abort()

class CheckPaths(QRunnable):
    def __init__(self,bridge,target,paths):
        super().__init__();self.bridge=bridge;self.target=target;self.paths=paths
    def run(self):
        try:
            kinds={stat.S_ISDIR(Path(path).stat().st_mode) for path in self.paths}
            result=kinds.pop() if len(kinds)==1 else '请全部选择文件，或全部选择文件夹。'
        except (OSError,ValueError):
            result='所选文件或文件夹无法访问。'
        self.bridge.paths_checked.emit(self.target,result)

def attach_shell(window,bridge,paths,*,new_window=False):
    from PySide6.QtWidgets import QApplication
    pending={False:[],True:[]}
    timers={intent:QTimer(bridge) for intent in pending}
    windows=[]
    queued_groups=deque()
    path_checks={}
    reuse_startup_window=new_window
    reset_next=False
    warning=False

    def register(target):
        windows.append(target)
        target.shell_register=register
        target.shell_bridge=bridge
        target.shell_timer=timers[False]
        target.shell_shutdown=lambda:unregister(target)

    def unregister(target):
        if target in windows:windows.remove(target)
        path_checks.pop(target,None)
        if windows:return
        for intent,timer in timers.items():
            timer.stop()
            pending[intent].clear()
        queued_groups.clear()
        bridge.stop()

    def apply_checked(target,folders):
        from PySide6.QtWidgets import QMessageBox
        requests=path_checks.get(target)
        if not requests:return
        incoming,intent=requests[0]
        try:
            if isinstance(folders,str):
                target.statusBar().showMessage(folders)
                QMessageBox.warning(target,'无法打开所选路径',folders)
                return
            apply_paths(target,incoming,intent,folders)
        finally:
            requests.popleft()
            if path_checks.get(target) is requests:
                if requests:start_check(target)
                else:path_checks.pop(target)

    def apply_paths(target,incoming,intent,folders):
        from PySide6.QtWidgets import QMessageBox
        nonlocal reset_next,warning
        current=[]
        if not intent and not reset_next and target.mode.currentIndex()==(0 if folders else 1):
            current=[e.text().strip() for e in target.path_edits[:target.active_count()] if e.text().strip()]
        if not intent:reset_next=False
        combined=list(dict.fromkeys(current+incoming))
        if len(combined)>4:
            if not intent:reset_next=True
            warning=True
            try:QMessageBox.warning(target,'数量限制','最多比较 4 个文件或文件夹。请重新选择，或使用“在新窗口中比对”另开一组。')
            finally:warning=False
            return
        target.set_paths(combined,folders)

    def start_check(target):
        paths,_=path_checks[target][0]
        QThreadPool.globalInstance().start(CheckPaths(bridge,target,paths))

    def dispatch(incoming,intent):
        nonlocal reuse_startup_window
        if not incoming or not windows:return
        target=windows[-1]
        if intent:
            target=window if reuse_startup_window and window in windows else target.new_comparison_window()
            reuse_startup_window=False
        if target.isMinimized():target.showNormal()
        target.raise_();target.activateWindow()
        target.statusBar().showMessage('正在检查所选路径…')
        requests=path_checks.setdefault(target,deque())
        requests.append((incoming,intent))
        if len(requests)==1:start_check(target)

    def apply(intent):
        if warning:
            timers[intent].start(150)
            return
        incoming=list(dict.fromkeys(pending[intent]));pending[intent].clear()
        if intent:
            while queued_groups:dispatch(queued_groups.popleft(),True)
        dispatch(incoming,intent)

    def queue(paths,intent=False):
        if not windows or not paths:return
        if intent and (len(paths)>1 or any(path in pending[intent] for path in paths)):
            if pending[intent]:
                queued_groups.append(pending[intent][:])
                pending[intent].clear()
            if len(paths)>1:
                queued_groups.append(list(dict.fromkeys(paths)))
                timers[intent].start(0)
                return
        pending[intent].extend(paths)
        timers[intent].start(350)

    bridge.setParent(QApplication.instance())
    register(window)
    for intent,timer in timers.items():
        timer.setSingleShot(True);timer.setInterval(350)
        timer.timeout.connect(lambda key=intent:apply(key))
    bridge.received.connect(queue)
    bridge.received_new.connect(lambda paths:queue(paths,True))
    bridge.paths_checked.connect(apply_checked,Qt.ConnectionType.QueuedConnection)
    queue(paths,new_window)
