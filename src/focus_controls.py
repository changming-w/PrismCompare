"""Focus-mode controls that overlay the images."""
import math
from PySide6.QtCore import QObject,QEvent,QSize,QTimer,Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QWidget,QHBoxLayout,QLabel,QPushButton,QSlider,QToolButton
from command_icons import command_icon

class EdgeNavigation(QObject):
    def __init__(self,root,navigate,top=0):
        super().__init__(root)
        self.root=root;self.top=top;self.buttons={};self.edges={}
        self.hide_timer=QTimer(self);self.hide_timer.setSingleShot(True);self.hide_timer.setInterval(180)
        self.hide_timer.timeout.connect(self.hide_inactive)
        for delta,icon,label in [(-1,'prev','上一组'),(1,'next','下一组')]:
            edge=QWidget(root)
            edge.setMouseTracking(True)
            edge.setStyleSheet('background: transparent;')
            button=QToolButton(root)
            button.setIcon(command_icon(icon,True))
            button.setIconSize(QSize(26,26))
            button.setFixedSize(44,60)
            button.setToolTip(label)
            button.setAccessibleName(label)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setStyleSheet('QToolButton { background: rgba(28,34,43,205); border: none; border-radius: 6px; } QToolButton:hover:enabled { background: #394452; }')
            button.clicked.connect(lambda checked=False,step=delta:navigate(step))
            self.edges[delta]=edge;self.buttons[delta]=button
            for widget in (edge,button):
                widget.installEventFilter(self)
                widget.hide()
        root.installEventFilter(self)

    def place(self):
        width,height=self.root.width(),self.root.height()
        for delta,edge in self.edges.items():
            button=self.buttons[delta]
            edge.setGeometry(0 if delta<0 else width-14,self.top,14,max(0,height-self.top))
            button.move(0 if delta<0 else width-button.width(),(height-button.height())//2)
            edge.raise_()
            if button.isVisible():button.raise_()

    def update(self,previous,next_group,active=True):
        available=active and (previous or next_group)
        for delta,enabled in [(-1,previous),(1,next_group)]:
            self.edges[delta].setVisible(available)
            self.buttons[delta].setEnabled(enabled)
            if not available:self.buttons[delta].hide()
        if available:self.place()

    def hide_inactive(self):
        point=QCursor.pos()
        for delta,button in self.buttons.items():
            edge=self.edges[delta]
            if not any(widget.isVisible() and widget.rect().contains(widget.mapFromGlobal(point))
                       for widget in (edge,button)):
                button.hide()

    def eventFilter(self,obj,event):
        kind=event.type()
        if obj is self.root and kind==QEvent.Type.Resize:
            self.place()
        else:
            for delta,edge in self.edges.items():
                button=self.buttons[delta]
                if obj is edge and kind in (QEvent.Type.Enter,QEvent.Type.MouseMove):
                    button.show();button.raise_();self.hide_timer.start()
                elif obj in (edge,button) and kind==QEvent.Type.Leave:
                    self.hide_timer.start()
        return super().eventFilter(obj,event)


class FocusControls(QObject):
    def __init__(self,window):
        super().__init__(window);self.window=window;self.root=window.centralWidget();self.active=False
        self.edge=QWidget(self.root);self.edge.setMouseTracking(True);self.edge.setStyleSheet('background: transparent;')
        self.bar=QWidget(self.root);self.bar.setObjectName('focusZoomBar')
        self.bar.setStyleSheet('QWidget#focusZoomBar { background: rgba(28,34,43,235); border-radius: 5px; } QLabel { background: transparent; color: white; } QPushButton { color: white; background: #394452; border: 1px solid #596576; padding: 3px 7px; }')
        row=QHBoxLayout(self.bar);row.setContentsMargins(10,6,10,6);row.setSpacing(7)
        self.label=QLabel('缩放 100%');self.label.setFixedWidth(90);row.addWidget(self.label)
        minus=QPushButton('−');minus.setFixedWidth(30);minus.setToolTip('缩小');minus.clicked.connect(lambda:self.step(.8));row.addWidget(minus)
        self.slider=QSlider(Qt.Orientation.Horizontal);self.slider.setRange(-200,300);self.slider.valueChanged.connect(lambda value:window.detail_zoom(100*10**(value/100)));row.addWidget(self.slider,1)
        plus=QPushButton('+');plus.setFixedWidth(30);plus.setToolTip('放大');plus.clicked.connect(lambda:self.step(1.25));row.addWidget(plus)
        self.fit=QPushButton('适应窗口');self.fit.clicked.connect(window.fit_all);row.addWidget(self.fit)
        self.swap=QPushButton('交换');self.swap.setToolTip('交换两张图片和来源位置');self.swap.clicked.connect(window.swap_sources);row.addWidget(self.swap)
        self.actual=QPushButton('100%');self.actual.clicked.connect(window.actual_all);row.addWidget(self.actual)
        self.navigation=EdgeNavigation(self.root,window.navigate_images,top=8)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(180);self.timer.timeout.connect(self.maybe_hide)
        for item in (self.edge,self.bar,self.root):item.installEventFilter(self)
        for pane in window.panes:pane.image.changed.connect(lambda _:self.update_zoom())
        self.edge.hide();self.bar.hide()
    def set_active(self,active):
        self.active=active;self.timer.stop();self.bar.hide();self.edge.setVisible(active);self.place()
        self.update_navigation()
    def place(self):
        if not self.active:return
        self.edge.setGeometry(0,0,self.root.width(),8);self.edge.raise_()
        width=min(600,self.root.width());self.bar.setGeometry((self.root.width()-width)//2,0,width,46)
        if self.bar.isVisible():self.bar.raise_()
    def update_navigation(self):
        self.navigation.update(self.window.image_group_row(-1) is not None,
                               self.window.image_group_row(1) is not None,self.active)
    def update_zoom(self):
        if not self.active:return
        percent=self.window.panes[self.window.baseline.currentIndex()].image.transform().m11()*100
        self.label.setText(f'缩放 {percent:.0f}%');self.slider.blockSignals(True);self.slider.setValue(round(100*math.log10(max(.01,percent/100))));self.slider.blockSignals(False)
    def step(self,factor):
        percent=self.window.panes[self.window.baseline.currentIndex()].image.transform().m11()*100
        self.window.detail_zoom(max(1,min(10000,percent*factor)));self.update_zoom()
    def reveal(self):
        if not self.active:return
        self.timer.stop();self.swap.setVisible(self.window.active_count()==2);self.update_zoom();self.bar.show();self.place()
    def maybe_hide(self):
        if not self.active:return
        point=QCursor.pos()
        if self.bar.rect().contains(self.bar.mapFromGlobal(point)) or self.edge.rect().contains(self.edge.mapFromGlobal(point)):return
        self.bar.hide()
    def eventFilter(self,obj,event):
        if obj is self.root and event.type()==QEvent.Type.Resize:self.place()
        elif obj is self.edge and event.type()==QEvent.Type.Enter:self.reveal()
        elif obj is self.bar and event.type()==QEvent.Type.Enter:self.timer.stop()
        elif obj in (self.edge,self.bar) and event.type()==QEvent.Type.Leave:self.timer.start()
        return super().eventFilter(obj,event)
