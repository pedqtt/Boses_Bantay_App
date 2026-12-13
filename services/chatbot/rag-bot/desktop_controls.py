"""Native Windows desktop controls for the local Boses Bantay services."""
import base64
import threading
import tkinter as tk
from tkinter import messagebox, ttk
import webbrowser

from service_controller import ServiceController
import node_agent

BG='#f3f6fa'; WHITE='#ffffff'; TEXT='#263c54'; MUTED='#71849a'; BLUE='#214b9a'
GREEN='#2f7650'; AMBER='#9a6b1c'; RED='#9b5045'; LINE='#dce5ef'

class VerticalScrollFrame(ttk.Frame):
    def __init__(self,parent):
        super().__init__(parent)
        self.canvas=tk.Canvas(self,bg=BG,highlightthickness=0,borderwidth=0)
        self.scrollbar=ttk.Scrollbar(self,orient='vertical',command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.inner=ttk.Frame(self.canvas)
        self.window=self.canvas.create_window((0,0),window=self.inner,anchor='nw')
        self.inner.bind('<Configure>',self._update_region)
        self.canvas.bind('<Configure>',self._fit_width)
        self.canvas.bind('<Enter>',self._bind_wheel)
        self.canvas.bind('<Leave>',self._unbind_wheel)
        self.canvas.pack(side='left',fill='both',expand=True)
        self.scrollbar.pack(side='right',fill='y')

    def _update_region(self,_event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox('all'))

    def _fit_width(self,event):
        height=max(event.height,self.inner.winfo_reqheight())
        self.canvas.itemconfigure(self.window,width=event.width,height=height)
        self._update_region()

    def _bind_wheel(self,_event=None):
        self.canvas.bind_all('<MouseWheel>',self._on_wheel)

    def _unbind_wheel(self,_event=None):
        self.canvas.unbind_all('<MouseWheel>')

    def _on_wheel(self,event):
        if isinstance(event.widget,(tk.Text,ttk.Treeview)):
            return None
        self.canvas.yview_scroll(int(-event.delta/120),'units')
        return 'break'

class DesktopControls:
    def __init__(self):
        self.controller=ServiceController()
        self.root=tk.Tk()
        self.root.title('BosesBantay Services App')
        self.root.geometry('1120x760'); self.root.minsize(940,640); self.root.configure(bg=BG)
        self.busy=False; self.status_checking=False; self.status_refresh_job=None
        self.service_cards={}; self.current_states={}; self.current_expo_url=''; self.setup_rows=[]
        self._style(); self._build(); self.root.protocol('WM_DELETE_WINDOW',self.close)
        self.node_stop=None
        self.refresh_status(); self._schedule_status_refresh()
        self._start_node_agent()

    def _style(self):
        style=ttk.Style(self.root)
        try: style.theme_use('clam')
        except tk.TclError: pass
        style.configure('TFrame',background=BG)
        style.configure('Card.TFrame',background=WHITE)
        style.configure('TLabel',background=BG,foreground=TEXT,font=('Segoe UI',10))
        style.configure('Title.TLabel',background=WHITE,foreground=TEXT,font=('Segoe UI Semibold',20))
        style.configure('Sub.TLabel',background=WHITE,foreground=MUTED,font=('Segoe UI',9))
        style.configure('CardTitle.TLabel',background=WHITE,foreground=TEXT,font=('Segoe UI Semibold',11))
        style.configure('Muted.TLabel',background=WHITE,foreground=MUTED,font=('Segoe UI',9))
        style.configure('TButton',font=('Segoe UI Semibold',9),padding=(12,8))
        style.configure('Primary.TButton',background=BLUE,foreground=WHITE)
        style.map('Primary.TButton',background=[('active','#173b80'),('disabled','#a8b6c8')],foreground=[('disabled','#f1f4f8')])
        style.configure('TNotebook',background=BG,borderwidth=0)
        style.configure('TNotebook.Tab',padding=(17,10),font=('Segoe UI Semibold',9),background='#e8eef5',foreground='#536b84')
        style.map('TNotebook.Tab',background=[('selected',WHITE)],foreground=[('selected',BLUE)])
        style.configure('Treeview',background=WHITE,fieldbackground=WHITE,foreground=TEXT,rowheight=32,font=('Segoe UI',9),borderwidth=0)
        style.configure('Treeview.Heading',background='#edf2f8',foreground='#405a74',font=('Segoe UI Semibold',9),padding=8)

    def _build(self):
        header=tk.Frame(self.root,bg=WHITE,highlightbackground=LINE,highlightthickness=1)
        header.pack(fill='x')
        identity=tk.Frame(header,bg=WHITE); identity.pack(side='left',padx=24,pady=17)
        ttk.Label(identity,text='BosesBantay Services',style='Title.TLabel').pack(anchor='w')
        ttk.Label(identity,text='Start, stop, and monitor your local services.',style='Sub.TLabel').pack(anchor='w',pady=(3,0))
        self.head_status=tk.Label(header,text='Checking status…',bg='#f2f5f9',fg=MUTED,font=('Segoe UI Semibold',10),padx=12,pady=7)
        self.head_status.pack(side='right',padx=22)
        navigation=tk.Frame(self.root,bg=WHITE,highlightbackground=LINE,highlightthickness=1)
        navigation.pack(fill='x')
        self.nav_buttons={}
        for label in ('Services','Setup','Logs'):
            button=tk.Button(navigation,text=label,command=lambda page=label:self.show_page(page),
                relief='flat',borderwidth=0,bg=WHITE,fg=MUTED,activebackground='#eaf1fb',
                activeforeground=BLUE,font=('Segoe UI Semibold',10),padx=20,pady=11,cursor='hand2')
            button.pack(side='left',padx=(14 if not self.nav_buttons else 0,0),pady=4)
            self.nav_buttons[label]=button
        body=ttk.Frame(self.root,padding=(18,14,18,14)); body.pack(fill='both',expand=True)
        self.services_tab=VerticalScrollFrame(body); self.setup_tab=VerticalScrollFrame(body); self.logs_tab=VerticalScrollFrame(body)
        self.services_content=ttk.Frame(self.services_tab.inner,padding=14)
        self.setup_content=ttk.Frame(self.setup_tab.inner,padding=14)
        self.logs_content=ttk.Frame(self.logs_tab.inner,padding=14)
        self.services_content.pack(fill='both',expand=True); self.setup_content.pack(fill='both',expand=True); self.logs_content.pack(fill='both',expand=True)
        self.pages={'Services':self.services_tab,'Setup':self.setup_tab,'Logs':self.logs_tab}
        for page in self.pages.values(): page.place(relx=0,rely=0,relwidth=1,relheight=1)
        self._build_services(); self._build_setup(); self._build_logs()
        self.show_page('Services')

    def show_page(self,name):
        page=self.pages.get(name)
        if not page:return
        page.tkraise()
        for label,button in self.nav_buttons.items():
            active=label==name
            button.configure(bg='#eaf1fb' if active else WHITE,fg=BLUE if active else MUTED)

    def _build_services(self):
        toolbar=ttk.Frame(self.services_content); toolbar.pack(fill='x',pady=(0,12))
        self.online_label=ttk.Label(toolbar,text='Status updates automatically',style='Muted.TLabel'); self.online_label.pack(side='left')
        self.progress=ttk.Progressbar(toolbar,mode='indeterminate',length=95)
        actions=ttk.Frame(toolbar); actions.pack(side='right')
        self.start_all_button=ttk.Button(actions,text='Start all',style='Primary.TButton',command=lambda:self.run_action('Starting services · Expo LAN',self.controller.start_all)); self.start_all_button.pack(side='left',padx=(0,7))
        self.stop_all_button=ttk.Button(actions,text='Stop all',command=self.confirm_stop_all); self.stop_all_button.pack(side='left')
        split=ttk.Panedwindow(self.services_content,orient='horizontal'); split.pack(fill='both',expand=True)
        left=ttk.Frame(split); right=ttk.Frame(split,width=300); split.add(left,weight=3); split.add(right,weight=1)
        self.cards_frame=ttk.Frame(left); self.cards_frame.pack(fill='both',expand=True)
        for index,service in enumerate(self.controller.services()): self._add_service_card(service,index)
        self.connection_card=ttk.Frame(right,style='Card.TFrame',padding=14); self.connection_card.pack(fill='x',pady=(0,10))
        ttk.Label(self.connection_card,text='Remote status',style='CardTitle.TLabel').pack(anchor='w')
        ttk.Label(self.connection_card,text='Website status · Read only',style='Muted.TLabel').pack(anchor='w',pady=(4,8))
        self.endpoint_label=ttk.Label(self.connection_card,text='Public endpoint not connected',style='Muted.TLabel',wraplength=255,justify='left')
        self.endpoint_label.pack(anchor='w')
        self.copy_status_button=ttk.Button(self.connection_card,text='Copy status URL',command=self.copy_status_url)
        self.copy_status_button.pack(anchor='w',pady=(9,0))
        self.qr_card=ttk.Frame(right,style='Card.TFrame',padding=14); self.qr_card.pack(fill='both',expand=True)
        ttk.Label(self.qr_card,text='Expo app',style='CardTitle.TLabel').pack(anchor='w')
        self.qr_image_label=tk.Label(self.qr_card,text='Start Expo to show a QR code.',bg=WHITE,fg=MUTED,wraplength=250,justify='center')
        self.qr_image_label.pack(fill='both',expand=True,pady=8)
        self.qr_link=tk.StringVar(value='')
        self.qr_link_entry=ttk.Entry(self.qr_card,textvariable=self.qr_link,state='readonly')
        self.qr_link_entry.pack(fill='x')
        self.qr_copy=ttk.Button(self.qr_card,text='Copy Expo link',command=self.copy_expo,state='disabled'); self.qr_copy.pack(anchor='e',pady=(7,0))

    def _add_service_card(self,service,index):
        row=tk.Frame(self.cards_frame,bg=WHITE,highlightbackground=LINE,highlightthickness=1)
        row.pack(fill='x',pady=(0,8))
        info=tk.Frame(row,bg=WHITE); info.pack(side='left',fill='both',expand=True,padx=14,pady=10)
        ttk.Label(info,text=service.title,style='CardTitle.TLabel').pack(anchor='w')
        ttk.Label(info,text=service.description,style='Muted.TLabel',wraplength=430,justify='left').pack(anchor='w',pady=(3,4))
        ttk.Label(info,text=f'Port {service.port}',style='Muted.TLabel').pack(anchor='w')
        controls=tk.Frame(row,bg=WHITE); controls.pack(side='right',padx=12,pady=9)
        badge=tk.Label(controls,text='Checking',bg='#edf2f8',fg=MUTED,font=('Segoe UI Semibold',8),padx=8,pady=4)
        badge.pack(anchor='e',pady=(0,7))
        buttons=tk.Frame(controls,bg=WHITE); buttons.pack(anchor='e')
        start_tunnel=None
        if service.id=='expo':
            start=ttk.Button(buttons,text='Start LAN',style='Primary.TButton',width=10,command=lambda:self._start_expo('lan'))
            start_tunnel=ttk.Button(buttons,text='Start Tunnel',width=11,command=lambda:self._start_expo('tunnel'))
            start.pack(side='left',padx=(0,4)); start_tunnel.pack(side='left',padx=(0,4))
        else:
            start=ttk.Button(buttons,text='Start',style='Primary.TButton',width=7,command=lambda sid=service.id:self.run_action('Starting '+service.title,lambda:self.controller.start(sid)))
            start.pack(side='left',padx=(0,4))
        stop=ttk.Button(buttons,text='Stop',width=7,command=lambda s=service:self.confirm_stop(s))
        stop.pack(side='left',padx=(0,4))
        logs=ttk.Button(buttons,text='Logs',width=6,command=lambda sid=service.id:self.show_logs(sid)); logs.pack(side='left')
        self.service_cards[service.id]={'service':service,'badge':badge,'start':start,'start_tunnel':start_tunnel,'stop':stop}

    def _build_setup(self):
        top=ttk.Frame(self.setup_content); top.pack(fill='x',pady=(0,14))
        ttk.Label(top,text='Setup checks',font=('Segoe UI Semibold',15)).pack(side='left')
        ttk.Button(top,text='Run check',command=self.refresh_setup).pack(side='right')
        ttk.Label(self.setup_content,text='Run this only when a service will not start or connect.',foreground=MUTED).pack(anchor='w',pady=(0,10))
        checklist=ttk.Frame(self.setup_content); checklist.pack(fill='both',expand=True)
        self.check_tree=ttk.Treeview(checklist,columns=('state','detail'),show='headings',height=9)
        setup_scroll=ttk.Scrollbar(checklist,orient='vertical',command=self.check_tree.yview)
        self.check_tree.configure(yscrollcommand=setup_scroll.set)
        self.check_tree.heading('state',text='Requirement'); self.check_tree.heading('detail',text='Status / next step')
        self.check_tree.column('state',width=230,stretch=False); self.check_tree.column('detail',width=650)
        self.check_tree.pack(side='left',fill='both',expand=True); setup_scroll.pack(side='right',fill='y')
        self._build_computer_card()
        help_card=tk.Frame(self.setup_content,bg=WHITE,highlightbackground=LINE,highlightthickness=1)
        help_card.pack(fill='x',pady=(12,0))
        ttk.Label(help_card,text='Remote connection',style='CardTitle.TLabel').pack(anchor='w',padx=15,pady=(12,3))
        ttk.Label(help_card,text='Ngrok provides the public tunnel used by remote clients. Install it and sign in on this computer only.',style='Muted.TLabel',wraplength=850).pack(anchor='w',padx=15,pady=(0,10))
        ttk.Button(help_card,text='Install ngrok',command=lambda:webbrowser.open('https://ngrok.com/downloads/windows')).pack(anchor='e',padx=14,pady=(0,12))

    def _build_computer_card(self):
        # Phase 2: enroll this computer with a code from the Web Admin (Services > Computers).
        card=tk.Frame(self.setup_content,bg=WHITE,highlightbackground=LINE,highlightthickness=1)
        card.pack(fill='x',pady=(12,0))
        ttk.Label(card,text='This computer',style='CardTitle.TLabel').pack(anchor='w',padx=15,pady=(12,3))
        self.node_label=ttk.Label(card,text='Checking enrollment...',style='Muted.TLabel',wraplength=850)
        self.node_label.pack(anchor='w',padx=15,pady=(0,8))
        row=tk.Frame(card,bg=WHITE); row.pack(fill='x',padx=15,pady=(0,12))
        ttk.Label(row,text='Enrollment code',style='Muted.TLabel').pack(side='left')
        self.node_code=tk.StringVar(); self.node_name=tk.StringVar()
        ttk.Entry(row,textvariable=self.node_code,width=16).pack(side='left',padx=(6,12))
        ttk.Label(row,text='Name (optional)',style='Muted.TLabel').pack(side='left')
        ttk.Entry(row,textvariable=self.node_name,width=24).pack(side='left',padx=(6,12))
        self.node_enroll_button=ttk.Button(row,text='Enroll',style='Primary.TButton',command=self.enroll_computer)
        self.node_enroll_button.pack(side='left')
        self.node_forget_button=ttk.Button(row,text='Remove enrollment',command=self.forget_computer)
        self.node_forget_button.pack(side='right')

    def _set_node_text(self,text):
        try:self.node_label.configure(text=text)
        except (tk.TclError,AttributeError):pass

    def _start_node_agent(self):
        if self.node_stop is not None:self.node_stop.set();self.node_stop=None
        try:
            agent=node_agent.NodeAgent.from_config()
            identity=agent.identity()
        except node_agent.NodeError as error:
            self._set_node_text(str(error));return
        if not identity:
            self._set_node_text('Not enrolled. Ask a System Administrator for a code (Web Admin > Services > Computers), then enter it here.')
            return
        name=identity.get('node_name') or 'this computer'
        self._set_node_text(f'Enrolled as "{name}". Sending status to the Web Admin...')
        def health_source():
            # Phase 3: each check also joins or leaves the shared public address.
            health,models=node_agent.local_health()
            health['pool']=self.controller.pool_update(health)
            return health,models
        def on_status(state,detail):
            labels={'online':'Online - all services ready','degraded':'Online - some services are offline','error':'Could not reach Supabase; will retry','revoked':'Revoked by an administrator. Enroll again with a new code to serve residents.'}
            pools={'serving':'Serving residents on the shared address.','joined':'Just joined the shared address.','waiting':'Will join the shared address when the Chatbot API and Ollama are running.','left':'Left the shared address until the Chatbot API and Ollama recover.','paused':'Tunnel stopped by you; press Start on Ngrok tunnel to serve residents again.','error':'Could not join the shared address; will retry.'}
            pool=pools.get(detail.get('pool'),'') if isinstance(detail,dict) else ''
            text=(f'Enrolled as "{name}". {labels.get(state,state)}. {pool}'.strip()) if state!='revoked' else labels['revoked']
            try:self.root.after(0,lambda:self._set_node_text(text))
            except (tk.TclError,RuntimeError):pass
        _agent,self.node_stop=node_agent.start_background(on_status=on_status,health_source=health_source)

    def enroll_computer(self):
        code=self.node_code.get().strip(); name=self.node_name.get().strip() or None
        if not code:messagebox.showinfo('Enroll this computer','Enter the enrollment code from the Web Admin first.');return
        self.node_enroll_button.configure(state='disabled'); self._set_node_text('Enrolling...')
        def run():
            try:
                result=node_agent.NodeAgent.from_config().enroll(code,name);error=None
            except node_agent.NodeError as problem:
                result=None;error=str(problem)
            def finish():
                self.node_enroll_button.configure(state='normal')
                if error:self._set_node_text(error);return
                self.node_code.set('');self._start_node_agent()
                messagebox.showinfo('Enroll this computer',f'Enrolled as "{result["node_name"]}".')
            self.root.after(0,finish)
        threading.Thread(target=run,daemon=True).start()

    def forget_computer(self):
        if not messagebox.askyesno('Remove enrollment','Remove this computer\'s enrollment? It will stop appearing in the Web Admin until you enroll it again with a new code.'):return
        if self.node_stop is not None:self.node_stop.set();self.node_stop=None
        try:node_agent.NodeAgent.from_config().forget()
        except node_agent.NodeError as error:self._set_node_text(str(error));return
        self._start_node_agent()

    def _build_logs(self):
        toolbar=ttk.Frame(self.logs_content); toolbar.pack(fill='x',pady=(0,10))
        ttk.Label(toolbar,text='Service log',font=('Segoe UI Semibold',12)).pack(side='left',padx=(0,8))
        self.log_service=tk.StringVar(value='api')
        self.log_names={'expo':'Expo','api':'Chatbot API','ngrok':'Ngrok','whisper':'Whisper','ollama':'Ollama','panel':'Control panel'}
        self.log_combo=ttk.Combobox(toolbar,textvariable=self.log_service,state='readonly',values=list(self.log_names))
        self.log_combo.pack(side='left'); self.log_combo.bind('<<ComboboxSelected>>',lambda _event:self.show_logs(self.log_service.get()))
        ttk.Button(toolbar,text='Refresh logs',command=lambda:self.show_logs(self.log_service.get())).pack(side='left',padx=8)
        text_frame=ttk.Frame(self.logs_content); text_frame.pack(fill='both',expand=True)
        self.log_text=tk.Text(text_frame,wrap='word',font=('Consolas',9),bg='#f8fafc',fg='#344a63',relief='flat',padx=12,pady=12)
        scroll=ttk.Scrollbar(text_frame,command=self.log_text.yview); self.log_text.configure(yscrollcommand=scroll.set)
        self.log_text.pack(side='left',fill='both',expand=True); scroll.pack(side='right',fill='y')
        self.log_text.insert('1.0','Choose a service, then select Refresh logs. Sensitive keys are redacted.')
        self.log_text.configure(state='disabled')

    def _worker(self,task,callback):
        if self.busy:return
        self.busy=True; self.progress.pack(side='right',padx=(12,0)); self.progress.start(10)
        self._set_controls_enabled(False)
        def run():
            try: result=task(); error=None
            except Exception as exc: result=None; error=str(exc)
            self.root.after(0,lambda:self._finish_worker(callback,result,error))
        threading.Thread(target=run,daemon=True).start()

    def _finish_worker(self,callback,result,error):
        self.busy=False; self.progress.stop(); self.progress.pack_forget(); self._set_controls_enabled(True)
        callback(result,error)

    def _set_controls_enabled(self,enabled):
        self.start_all_button.configure(state='normal' if enabled else 'disabled')
        self.stop_all_button.configure(state='normal' if enabled else 'disabled')
        for card in self.service_cards.values():
            running=self.current_states.get(card['service'].id,{}).get('running')
            can_start=enabled and not running
            card['start'].configure(state='normal' if can_start else 'disabled')
            if card.get('start_tunnel'):
                card['start_tunnel'].configure(state='normal' if can_start else 'disabled')
            card['stop'].configure(state='normal' if enabled and running else 'disabled')

    def _collect_status(self):
        services=self.controller.services(); snapshot=self.controller.snapshot()
        states={s.id:self.controller.status(s,snapshot) for s in services}
        try: expo=self.controller.expo_info(snapshot)
        except Exception as exc: expo={'ready':False,'message':str(exc)}
        qr=None
        if expo.get('ready') and expo.get('url')!=self.current_expo_url:
            try: qr=self.controller.expo_qr(expo['url'])
            except Exception as exc: expo={'ready':False,'message':'Expo is running, but its QR could not be generated: '+str(exc)}
        tunnel=self.controller.ngrok_public_url()
        return services,states,expo,tunnel,qr

    def refresh_status(self,background=False):
        if background:
            if self.busy or self.status_checking:return
            self.status_checking=True
            def run_quietly():
                try: result=self._collect_status(); error=None
                except Exception as exc: result=None; error=str(exc)
                try:self.root.after(0,lambda:self._finish_background_status(result,error))
                except tk.TclError:pass
            threading.Thread(target=run_quietly,daemon=True).start()
            return
        self._worker(self._collect_status,self._show_status)

    def _schedule_status_refresh(self):
        self.status_refresh_job=self.root.after(5000,self._automatic_status_refresh)

    def _automatic_status_refresh(self):
        self.status_refresh_job=None
        self.refresh_status(background=True)
        if self.root.winfo_exists():self._schedule_status_refresh()

    def _finish_background_status(self,result,error):
        self.status_checking=False
        self._show_status(result,error,silent=True)

    def _show_status(self,result,error,silent=False):
        if error:
            self.head_status.configure(text='Status unavailable',bg='#fff1ef',fg=RED)
            self.online_label.configure(text='Status check failed · open Logs for details')
            if not silent:messagebox.showerror('Status check failed',error,parent=self.root)
            return
        services,states,expo,tunnel,qr=result; self.current_states=states
        running=sum(1 for value in states.values() if value['running'])
        self.online_label.configure(text='Status updates automatically · every 5 seconds')
        self.head_status.configure(text=f'{running} / {len(services)} online',bg='#edf6f0' if running==len(services) else '#fff7e9',fg=GREEN if running==len(services) else AMBER)
        for service in services:
            card=self.service_cards.get(service.id)
            if not card:continue
            state=states[service.id]; running_now=state['running']
            if state['label']=='Running': label,color,bg='Running',GREEN,'#edf6f0'
            elif running_now: label,color,bg='Starting',AMBER,'#fff7e9'
            elif state['label']=='Stopped': label,color,bg='Stopped',MUTED,'#f1f4f8'
            else: label,color,bg='Port in use',RED,'#fff1ef'
            card['badge'].configure(text=label,fg=color,bg=bg)
            can_start=state['label']=='Stopped'
            if service.id=='ngrok' and not self.controller.ngrok_binary(): can_start=False
            card['start'].configure(state='normal' if can_start and not self.busy else 'disabled')
            if card.get('start_tunnel'):
                card['start_tunnel'].configure(state='normal' if can_start and not self.busy else 'disabled')
            card['stop'].configure(state='normal' if running_now and not self.busy else 'disabled')
        configured=self.controller.settings().get('EXPO_PUBLIC_RAG_API_URL','').rstrip('/')
        current=tunnel or configured
        self.endpoint_label.configure(text=(current+'/status · '+('Online' if tunnel else 'Offline — start Ngrok to connect.')) if current else 'Start Ngrok to create the public status endpoint.')
        self.copy_status_button.configure(state='normal' if current else 'disabled')
        if expo.get('ready'):
            if qr:
                try:
                    image=tk.PhotoImage(data=base64.b64encode(qr).decode('ascii'))
                    self.qr_image_label.configure(image=image,text=''); self.qr_image_label.image=image
                    self.current_expo_url=expo['url']
                except Exception as exc:self.qr_image_label.configure(image='',text='QR unavailable: '+str(exc))
            self.qr_link.set(expo['url']); self.qr_copy.configure(state='normal')
        else:
            self.qr_image_label.configure(image='',text=expo.get('message','Start Expo to show its QR code.'))
            self.qr_link.set(''); self.qr_copy.configure(state='disabled')
        self._set_controls_enabled(not self.busy)

    def _start_expo(self,mode):
        label='LAN' if mode=='lan' else 'Tunnel'
        self.run_action(f'Starting Expo · {label}',lambda:self.controller.start('expo',expo_mode=mode))

    def run_action(self,label,task):
        self.head_status.configure(text=label+'…',bg='#edf3fa',fg=BLUE)
        def done(result,error):
            if error: messagebox.showerror('Service action failed',error,parent=self.root)
            else:
                self.head_status.configure(text='Updating status…',bg='#edf3fa',fg=BLUE)
            self.refresh_status()
        self._worker(task,done)

    def confirm_stop(self,service):
        if messagebox.askyesno('Stop '+service.title+'?','Stopping this service may interrupt active requests. The desktop controls app will remain open.',parent=self.root):
            self.run_action('Stopping '+service.title,lambda:self.controller.stop(service.id))

    def confirm_stop_all(self):
        if messagebox.askyesno('Stop all services?','This stops the managed services and the ngrok tunnel. This window remains open.',parent=self.root):
            self.run_action('Stopping all services',self.controller.stop_all)

    def refresh_setup(self):
        self.check_tree.delete(*self.check_tree.get_children())
        self.check_tree.insert('','end',values=('Checking setup…','Please wait'))
        def done(items,error):
            self.check_tree.delete(*self.check_tree.get_children())
            if error:
                self.check_tree.insert('','end',values=('Check failed',error)); return
            for item in items:self.check_tree.insert('','end',values=(item['name'],('Ready · ' if item['ready'] else 'Needs setup · ')+item['detail']))
        self._worker(self.controller.setup_checks,done)

    def copy_status_url(self):
        tunnel=self.controller.ngrok_public_url()
        endpoint=tunnel or self.controller.settings().get('EXPO_PUBLIC_RAG_API_URL','').rstrip('/')
        if endpoint:
            self.root.clipboard_clear();self.root.clipboard_append(endpoint+'/status');self.root.update()
            messagebox.showinfo('Copied','Public read-only status URL copied.',parent=self.root)

    def copy_expo(self):
        if self.qr_link.get():
            self.root.clipboard_clear();self.root.clipboard_append(self.qr_link.get());self.root.update()
            messagebox.showinfo('Copied','Expo link copied to clipboard.',parent=self.root)

    def show_logs(self,service):
        if self.busy:return
        self.show_page('Logs'); self.log_service.set(service)
        self.log_text.configure(state='normal');self.log_text.delete('1.0','end');self.log_text.insert('1.0','Loading logs…');self.log_text.configure(state='disabled')
        def done(data,error):
            self.log_text.configure(state='normal');self.log_text.delete('1.0','end')
            self.log_text.insert('1.0',error or data['text']);self.log_text.configure(state='disabled')
        self._worker(lambda:self.controller.logs(service,lines=250,level='all'),done)

    def close(self):
        if self.node_stop is not None:self.node_stop.set()
        if self.status_refresh_job is not None:
            try:self.root.after_cancel(self.status_refresh_job)
            except tk.TclError:pass
        self.root.destroy()

    def run(self):
        self.root.mainloop()

def run():DesktopControls().run()
