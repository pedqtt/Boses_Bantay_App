"""Native Windows desktop controls for the local Boses Bantay services."""
import base64
import io
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
import webbrowser

from PIL import Image, ImageDraw

from service_controller import ServiceController
from models_page import ModelsPage
import model_manager
import node_agent
import ui_kit as kit
from ui_kit import BG, WHITE, TEXT, MUTED, BLUE, GREEN, AMBER, RED, LINE

PAGES = {'Services': 'Get this computer ready, then keep it running.',
         'AI models': 'Download what this computer needs.',
         'Setup': 'See what is ready and connect this computer.',
         'Logs': 'What each service has been doing.'}
# check name -> words a first-time user understands
PLAIN = {'Chatbot Python environment': 'Chatbot files', 'Whisper files and Python': 'Voice-to-text files',
         'Ollama': 'AI engine', 'Ollama models': 'AI models', 'Supabase backend': 'Barangay database',
         'Mobile gateway key': 'Local security key', 'Public HTTPS endpoint': 'Public address',
         'Ngrok app': 'Internet tunnel app', 'Ngrok account token': 'Internet tunnel permission',
         'Node.js / Expo': 'Developer tools'}

from shared_config import PROJECT
try: import dev_tools  # temporary development tab; delete dev_tools.py to drop it
except ImportError: dev_tools=None

class DesktopControls:
    def __init__(self):
        self.controller=ServiceController()
        self.root=tk.Tk()
        self.root.title('BosesBantay Services App')
        self.root.geometry('1140x780'); self.root.minsize(1000,660); self.root.configure(bg=BG)
        self.busy=False; self.status_checking=False; self.status_refresh_job=None
        self.service_cards={}; self.current_states={}; self.setup_checked=False; self.log_request=0
        self.page_shown=None; self.page_job=None; self.missing_models=[]; self.models_unknown=False; self.enrolled=False; self.ready_open=True; self.check_items=[]
        self._build(); self.root.protocol('WM_DELETE_WINDOW',self.close)
        self.node_stop=None
        self.refresh_status(); self._schedule_status_refresh()
        self._start_node_agent()

    def _build(self):
        dev=dev_tools.folders() if dev_tools else None
        if dev:PAGES['Dev']='Start the Web Admin and the phone app while developing.'
        self.shell=kit.Shell(self.root,list(PAGES))
        for name,button in self.shell.nav.items():button.configure(command=lambda page=name:self.show_page(page))
        self.head_status=self.shell.badge
        self.head_status.configure(text='Checking status…')
        body=self.shell.body
        self.pages={name:kit.ScrollFrame(body) for name in PAGES if name!='Logs'}
        self.pages['Logs']=tk.Frame(body,bg=BG)  # the log text scrolls by itself
        self.pages['Logs'].inner=self.pages['Logs']
        for page in self.pages.values():page.place(relx=0,rely=0,relwidth=1,relheight=1)
        self.services_content=self.pages['Services'].inner
        self.setup_content=self.pages['Setup'].inner
        self.logs_content=self.pages['Logs'].inner
        self._build_services(); self._build_setup(); self._build_logs()
        self.models=ModelsPage(self.pages['AI models'].inner,self.root,self.controller)
        def open_feature(key):
            self.show_page('AI models'); self.models.open_feature(key)
        if dev:self.dev_page=dev_tools.DevPage(self.pages['Dev'].inner,self.root,self.controller,dev)
        self.root.guide_actions={'feature:chatbot':lambda:open_feature('chatbot'),'feature:voice':lambda:open_feature('voice')}
        self.show_page('Services')

    def show_page(self,name):
        page=self.pages.get(name)
        if not page:return
        for other in self.pages.values():
            if other is not page:other.place_forget()
        self.shell.select(name,subtitle=PAGES[name])
        if name=='AI models':self.models.refresh()
        elif name=='Setup' and not self.setup_checked and not self.busy:self.refresh_setup()
        elif name=='Dev':self.root.after(260,self.dev_page.refresh)
        elif name=='Logs':self.show_logs(self.log_service.get())
        self._bring_in(page)

    def _bring_in(self,page):
        """A newly chosen page eases up into place."""
        if self.page_job:self.root.after_cancel(self.page_job); self.page_job=None
        fresh=self.page_shown is not None and self.page_shown is not page
        self.page_shown=page
        rise=14 if fresh else 0
        page.place(relx=0,rely=0,relwidth=1,relheight=1,y=rise)
        if not rise:return
        self.root.update_idletasks()  # draw it once before the clock starts
        began=time.perf_counter()
        def move():
            amount=min(1.0,(time.perf_counter()-began)/0.24)
            page.place_configure(y=round(rise*(1-kit.ease(amount))))
            self.page_job=self.root.after(10,move) if amount<1 else None
        move()

    def _host_box(self):
        """Enrollment, always visible at the foot of the sidebar."""
        shade='#f5f7fb'
        box=tk.Frame(self.shell.side,bg=shade,cursor='hand2',highlightbackground=LINE,highlightthickness=1)
        box.pack(side='bottom',fill='x',padx=12,pady=12)
        self.tile_dot=tk.Label(box,text='\u25cf',bg=shade,fg=kit.SIDE_DIM,font=(kit.FONT, 9),borderwidth=0)
        self.tile_dot.pack(side='left',padx=(14,10))
        row=tk.Frame(box,bg=shade); row.pack(side='left',pady=10)
        self.tile_node=tk.Label(row,text='Checking...',bg=shade,fg=kit.SIDE_ON,font=(kit.SEMI, 11),borderwidth=0,padx=0,pady=0)
        self.tile_node.pack(anchor='w')
        tk.Label(row,text='This computer',bg=shade,fg=kit.SIDE_TEXT,font=(kit.FONT, 9),borderwidth=0,padx=0,pady=0).pack(anchor='w',pady=(1,0))
        def open_setup(_event):self.show_page('Setup')
        for widget in (box,*box.winfo_children(),*row.winfo_children()):widget.bind('<Button-1>',open_setup)
        kit.round_corners(box,10)

    def _build_services(self):
        content=self.services_content
        self._host_box()

        _,body=kit.panel(content)
        self.steps_box=body.master
        self.steps=[]; self.step_index=0; self.step_current=-1; self.step_job=None; self.step_done=(False,False,False)
        line=tk.Frame(body,bg=WHITE); line.pack(fill='x',padx=kit.PAD,pady=10)
        nav=tk.Frame(line,bg=WHITE); nav.pack(side='right',padx=(16,0))
        self.step_nav=tk.Canvas(nav,width=120,height=28,bg=WHITE,highlightthickness=0,cursor='hand2'); self.step_nav.pack()
        self.step_nav.bind('<Button-1>',lambda e:self.show_step(self.step_index-1 if e.x<30 else self.step_index+1 if e.x>90 else max(0,min(2,round((e.x-46)/14)))))
        self.step_stage=tk.Frame(line,bg=WHITE,height=44); self.step_stage.pack(side='left',fill='x',expand=True)
        actions=(self.open_enrollment,lambda:self.show_page('AI models'),self.start_needed)
        for title,label,action in zip(('Connect this computer','Download the AI models','Start the services'),
                                      ('Enter code','Open Models','Start all'),actions):
            slide=tk.Frame(self.step_stage,bg=WHITE)
            button=kit.Button(slide,label,action,height=28)
            done=tk.Label(slide,text='Done',bg=WHITE,fg=GREEN,font=(kit.FONT, 11))
            words=tk.Frame(slide,bg=WHITE); words.pack(side='left')
            tk.Label(words,text=title,bg=WHITE,fg=TEXT,font=(kit.SEMI, 12)).pack(anchor='w')
            detail=tk.Label(words,text='',bg=WHITE,fg=MUTED,font=(kit.FONT, 10))
            detail.pack(anchor='w')
            self.steps.append({'slide':slide,'button':button,'done':done,'detail':detail})
        self.show_step(0,slide=False)

        self.ready_box=kit.card(content,pady=(0,kit.GAP)); self.ready_box.pack_forget()
        tk.Label(self.ready_box,text='Ready. This computer is serving residents.',bg=WHITE,fg=GREEN,
                 font=(kit.SEMI, 13)).pack(anchor='w',padx=kit.PAD,pady=16)

        services={service.id:service for service in self.controller.services()}
        head,body=kit.panel(content,'Services','Required')
        self.stop_all_button=kit.Button(head,'Stop all',self.confirm_stop_all,'quiet-danger',width=74,height=28); self.stop_all_button.pack(side='right')
        self.start_all_button=kit.Button(head,'Start all',self.start_needed,width=80,height=28); self.start_all_button.pack(side='right',padx=(0,8))
        self.progress=ttk.Progressbar(head,mode='indeterminate',length=80,style='Blue.Horizontal.TProgressbar')
        self.online_label=tk.Label(head,text='',bg=kit.HEAD,fg=MUTED,font=(kit.FONT, 11)); self.online_label.pack(side='left',padx=12)
        table=self._service_table(body)
        order=[key for key in ('ollama','whisper','api','ngrok') if key in services]
        for index,key in enumerate(order): self._add_service_card(services.pop(key),table,index)
        kit.column_lines(table,(1,2,3))

        head,body=kit.panel(content,'Public address','Optional','remote')
        self.connection_card=body
        row=self._service_table(body)
        self.endpoint_label=tk.Label(row,text='Not connected',bg=WHITE,fg=MUTED,font=('Consolas', 11),wraplength=470,
                                     justify='left',anchor='w')
        self.endpoint_label.grid(row=0,column=0,columnspan=2,sticky='w',padx=(kit.PAD,0),pady=14)
        self.tile_address=kit.pill(row,'Offline'); self.tile_address.grid(row=0,column=2)
        self.copy_status_button=kit.Button(row,'Copy',self.copy_status_url,width=84,height=28)
        self.copy_status_button.grid(row=0,column=3)
        kit.column_lines(row,(2,3))


    def _service_table(self,parent):
        """The same columns as the Models page: name, links, status, control."""
        table=tk.Frame(parent,bg=WHITE); table.pack(fill='x')
        table.columnconfigure(0,weight=1)
        for column,width in ((1,108),(2,130),(3,220)):table.columnconfigure(column,minsize=width)
        return table

    def _service_row(self,table,service,index,about):
        """Name, links and status; returns (badge, frame for the control)."""
        row=index*2
        if index:tk.Frame(table,bg=LINE,height=1).grid(row=row-1,column=0,columnspan=4,sticky='ew',padx=kit.PAD)
        names=tk.Frame(table,bg=WHITE); names.grid(row=row,column=0,sticky='ew',padx=(kit.PAD,0),pady=10)
        kit.Help(names,'service:'+service.id).pack(side='right',padx=(8,14))
        title=tk.Frame(names,bg=WHITE); title.pack(anchor='w')
        tk.Label(title,text=service.title,bg=WHITE,fg=TEXT,font=(kit.SEMI, 12)).pack(side='left')
        tk.Label(names,text=about,bg=WHITE,fg=MUTED,font=(kit.FONT, 11)).pack(anchor='w')
        links=tk.Frame(table,bg=WHITE); links.grid(row=row,column=1)
        kit.Button(links,'Logs',lambda sid=service.id:self.show_logs(sid),'link').pack()
        badge=kit.pill(table,'Checking'); badge.grid(row=row,column=2)
        control=tk.Frame(table,bg=WHITE); control.grid(row=row,column=3)
        return badge,control

    def _add_service_card(self,service,table,index):
        about={'ollama':'Runs the AI models','whisper':'Turns voice into text','api':'Answers the mobile app','ngrok':'Makes this computer reachable'}
        badge,control=self._service_row(table,service,index,about.get(service.id,''))
        def toggle(s=service):
            if self.current_states.get(s.id,{}).get('running'):self.confirm_stop(s)
            else:self.run_action('Starting '+s.title,lambda:self.controller.start(s.id))
        switch=kit.Switch(control,toggle); switch.pack()
        self.service_cards[service.id]={'service':service,'badge':badge,'switch':switch}

    def start_needed(self):
        self.run_action('Starting services',lambda:self.controller.start_all(include_expo=False))

    def _missing_models(self):
        """Needed models this computer lacks; empty when it cannot tell (Ollama stopped)."""
        try:
            self.models_unknown=False
            settings=self.controller.settings()
            active=model_manager.active_models(settings)
            host=(settings.get('OLLAMA_HOST') or 'http://127.0.0.1:11434').rstrip('/')
            installed=model_manager.list_models(host)
            missing=[]
            self.models_unknown=installed is None
            if installed is not None:
                for name in (active['embedding'],active['chat']):
                    if not any(model_manager.same_model(name,m['name']) for m in installed):missing.append(name)
            if not model_manager.speech_installed(model_manager.speech_hub(settings),active['speech']):
                missing.append('speech model '+active['speech'])
            return missing
        except Exception:
            return []

    def _update_next_step(self):
        """Three steps, in order: connect, download, start. The first unfinished one gets the button."""
        stopped=[key for key in ('ollama','whisper','api','ngrok') if not self.current_states.get(key,{}).get('running')]
        models_done=not self.missing_models and not self.models_unknown
        done=(self.enrolled,models_done,models_done and self.enrolled and not stopped)
        details=('Connected to the Web Admin.' if self.enrolled else 'Type the one-time code from the Web Admin.',
                 'All required models are here.' if models_done else
                 'Needed: '+', '.join(self.missing_models) if self.missing_models else 'Open Models to check what is here.',
                 'Everything is running.' if done[2] else f'{len(stopped)} of 4 services are stopped.' if stopped else 'Services are running.')
        current=next((index for index,value in enumerate(done) if not value),None)
        for index,(step,value,detail) in enumerate(zip(self.steps,done,details)):
            step['detail'].configure(text=detail)
            step['button'].pack_forget(); step['done'].pack_forget()
            if value:step['done'].pack(side='right')
            elif index==current:step['button'].pack(side='right')
        self.step_done=done; self._draw_nav()
        if current is not None and current!=self.step_current:  # follow progress, not every refresh
            self.step_current=current; self.show_step(current)
        if current is None:
            if not self.ready_box.winfo_manager():
                self.ready_box.pack(fill='x',pady=(0,kit.GAP),before=self.steps_box); self.steps_box.pack_forget()
        elif self.ready_box.winfo_manager():
            self.steps_box.pack(fill='x',pady=(0,kit.GAP),before=self.ready_box); self.ready_box.pack_forget()

    def show_step(self,index,slide=True):
        """One step at a time; the new one slides in from the side it comes from."""
        index=max(0,min(index,len(self.steps)-1))
        if self.step_job:self.root.after_cancel(self.step_job); self.step_job=None
        width=self.step_stage.winfo_width()
        offset=(width if index>self.step_index else -width) if slide and index!=self.step_index and width>1 else 0
        self.step_index=index
        for number,step in enumerate(self.steps):
            if number!=index:step['slide'].place_forget()
        def move(x):
            self.steps[index]['slide'].place(x=x,y=0,relwidth=1,relheight=1)
            self.step_job=self.root.after(15,move,int(x*0.6)) if x else None
        move(offset)
        self._draw_nav()

    def _draw_nav(self):
        """< dots >, drawn large and scaled down so the lines are smooth."""
        s=4; picture=Image.new('RGB',(120*s,28*s),WHITE); pen=ImageDraw.Draw(picture)
        def stroke(points,colour):
            points=[(x*s,y*s) for x,y in points]
            pen.line(points,fill=colour,width=2*s,joint='curve')
            for x,y in (points[0],points[-1]):pen.ellipse((x-s,y-s,x+s,y+s),fill=colour)
        stroke([(15,8),(9,14),(15,20)],MUTED if self.step_index else LINE)
        stroke([(105,8),(111,14),(105,20)],MUTED if self.step_index<len(self.steps)-1 else LINE)
        for number,done in enumerate(self.step_done):
            x=46+number*14
            pen.ellipse(((x-3)*s,11*s,(x+3)*s,17*s),fill=BLUE if number==self.step_index else GREEN if done else LINE)
        data=io.BytesIO(); picture.resize((120,28),Image.LANCZOS).save(data,format='PNG')
        self.nav_picture=tk.PhotoImage(data=base64.b64encode(data.getvalue()).decode('ascii'))
        self.step_nav.delete('all'); self.step_nav.create_image(0,0,image=self.nav_picture,anchor='nw')

    def open_enrollment(self):
        self.show_page('Setup'); self.pages['Setup'].canvas.yview_moveto(0); self.node_code_entry.focus_set()

    def _build_setup(self):
        head,body=kit.panel(self.setup_content,'Checking this computer',guide='checks',line=False)
        self.check_title=next(w for w in head.winfo_children() if isinstance(w,tk.Label))
        kit.Button(head,'Check again',self.refresh_setup).pack(side='right')
        self.check_summary=tk.Label(head,text='',bg=kit.HEAD,fg=MUTED,font=(kit.FONT, 11))
        self.check_summary.pack(side='right',padx=12)
        self._build_computer_card()
        self.check_frame=tk.Frame(self.setup_content,bg=BG); self.check_frame.pack(fill='x')

    def _problems(self,items):
        """(title, detail, button label, action) for everything that is not ready."""
        problems,connect=[],False
        for item in items:
            if item['ready']:continue
            name,detail=item['name'],item['detail']
            if detail.startswith('Enroll this computer') or (not self.enrolled and name in ('Ngrok account token','Public HTTPS endpoint')):
                connect=True; continue
            label,action='',None
            if name=='Ollama models':label,action='Open Models',lambda:self.show_page('AI models')
            elif name=='Ngrok app':label,action='Get ngrok',lambda:webbrowser.open('https://ngrok.com/downloads/windows')
            if name in ('Chatbot Python environment','Whisper files and Python','Ollama'):detail='Run the setup file again to repair this.'
            problems.append((PLAIN.get(name,name),detail,label,action))
        if connect:problems.insert(0,None)  # shown as the card above
        return problems

    def _show_checks(self,items):
        """Only what needs attention; what is ready stays folded away."""
        self.check_items=items
        for child in self.check_frame.winfo_children():child.destroy()
        problems=self._problems(items)
        ready=[i for i in items if i['ready']]
        count=len(problems)
        self.check_title.configure(text='This computer is ready' if not count else
                                   f'{count} thing{"s" if count>1 else ""} to finish')
        listed=[problem for problem in problems if problem]
        if listed:
            _,body=kit.panel(self.check_frame)
            for index,(title,detail,label,action) in enumerate(listed):
                if index:kit.divider(body)
                row=tk.Frame(body,bg=WHITE); row.pack(fill='x',padx=kit.PAD,pady=12)
                if label:kit.Button(row,label,action).pack(side='right')
                tk.Label(row,text=title,bg=WHITE,fg=TEXT,font=(kit.SEMI, 12)).pack(anchor='w')
                tk.Label(row,text=detail,bg=WHITE,fg=MUTED,font=(kit.FONT, 11),wraplength=560,justify='left').pack(anchor='w')
        if ready:
            def toggle():
                self.ready_open=not self.ready_open; self._show_checks(self.check_items)
            kit.Button(self.check_frame,('Hide' if self.ready_open else 'Show')+f" what's ready ({len(ready)})",toggle,'link').pack(anchor='w',pady=(0,kit.GAP))
            if self.ready_open:
                _,body=kit.panel(self.check_frame)
                table=tk.Frame(body,bg=WHITE); table.pack(fill='x')
                table.columnconfigure(0,minsize=260); table.columnconfigure(1,weight=1); table.columnconfigure(2,minsize=130)
                for row,item in enumerate(ready):
                    if row:tk.Frame(table,bg=LINE,height=1).grid(row=row*2-1,column=0,columnspan=3,sticky='ew',padx=kit.PAD)
                    ttk.Label(table,text=PLAIN.get(item['name'],item['name']),style='Body.TLabel').grid(row=row*2,column=0,sticky='w',padx=(kit.PAD,0),pady=10)
                    ttk.Label(table,text=item['detail'],style='Muted.TLabel',wraplength=390,justify='left').grid(row=row*2,column=1,sticky='w',padx=16)
                    kit.pill(table,'Passed',GREEN).grid(row=row*2,column=2)
                kit.column_lines(table,(1,2))

    def _build_computer_card(self):
        # Phase 2: enroll this computer with a code from the Web Admin (Services > Computers).
        head,body=kit.panel(self.setup_content,'Connect this computer',None,'enrollment')
        self.node_title=next(w for w in head.winfo_children() if isinstance(w,tk.Label))
        self.node_label=ttk.Label(body,text='Checking enrollment...',style='Body.TLabel',wraplength=620,justify='left')
        self.node_label.pack(anchor='w',padx=kit.PAD,pady=(14,12))
        form=self.code_form=tk.Frame(body,bg=WHITE); form.pack(fill='x',padx=kit.PAD,pady=(0,14))
        ttk.Label(form,text='One-time code',style='Muted.TLabel').grid(row=0,column=0,sticky='w',pady=(0,4))
        ttk.Label(form,text='Name (optional)',style='Muted.TLabel').grid(row=0,column=1,sticky='w',padx=(12,0),pady=(0,4))
        self.node_code=tk.StringVar(); self.node_name=tk.StringVar()
        code=ttk.Entry(form,textvariable=self.node_code,width=20); code.grid(row=1,column=0,sticky='w')
        self.node_code_entry=code
        name=ttk.Entry(form,textvariable=self.node_name,width=26); name.grid(row=1,column=1,sticky='w',padx=(12,0))
        for entry in (code,name):entry.bind('<Return>',lambda _e:self.node_enroll_button.invoke())
        form.columnconfigure(2,weight=1)
        self.node_enroll_button=kit.Button(form,'Connect',self.enroll_computer,'primary',height=30)
        self.node_enroll_button.grid(row=1,column=2,sticky='e')
        self.node_row=tk.Frame(body,bg=WHITE)
        self.node_forget_button=kit.Button(self.node_row,'Disconnect',self.forget_computer,'quiet-danger',height=30)
        self.node_forget_button.pack(side='left')

    def _set_node_text(self,text):
        try:
            self.node_label.configure(text=text)
            self.enrolled=text.startswith('Enrolled')
            self.node_title.configure(text='This computer' if self.enrolled else 'Connect this computer')
            if self.enrolled:
                self.code_form.pack_forget(); self.node_row.pack(fill='x',padx=kit.PAD,pady=(0,14))
            else:
                self.node_row.pack_forget(); self.code_form.pack(fill='x',padx=kit.PAD,pady=(0,14))
            self.tile_node.configure(text='Connected' if self.enrolled else 'Not connected yet')
            self.tile_dot.configure(fg=GREEN if self.enrolled else AMBER)
        except (tk.TclError,AttributeError):pass

    def _start_node_agent(self):
        if self.node_stop is not None:self.node_stop.set();self.node_stop=None
        try:
            agent=node_agent.NodeAgent.from_config()
            identity=agent.identity()
        except node_agent.NodeError as error:
            self._set_node_text(str(error));return
        if not identity:
            self._set_node_text('Not connected yet. Ask your administrator for a one-time code (Web Admin > Services > Computers).')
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
        toolbar=tk.Frame(self.logs_content,bg=BG); toolbar.pack(fill='x',pady=(0,kit.GAP),padx=(0,14))
        self.log_service=tk.StringVar(value='api')
        self.log_names={'api':'Chatbot API','whisper':'Whisper','ollama':'Ollama','ngrok':'Ngrok','expo':'Expo','panel':'Control panel'}
        self.log_tabs=kit.Segments(toolbar,self.log_names,self.show_logs)
        self.log_tabs.pack(side='left')
        kit.Button(toolbar,'Refresh',lambda:self.show_logs(self.log_service.get()),'quiet',width=80,height=28).pack(side='right')
        text_frame=kit.card(self.logs_content,padx=(0,14),pady=0,fill='both',expand=True)
        self.log_text=tk.Text(text_frame,wrap='word',height=24,width=40,font=('Consolas', 11),bg=WHITE,fg=TEXT,relief='flat',padx=kit.PAD,pady=14)
        scroll=ttk.Scrollbar(text_frame,command=self.log_text.yview,style=chr(83)+chr(108)+chr(105)+chr(109)+chr(46)+chr(86)+chr(101)+chr(114)+chr(116)+chr(105)+chr(99)+chr(97)+chr(108)+chr(46)+chr(84)+chr(83)+chr(99)+chr(114)+chr(111)+chr(108)+chr(108)+chr(98)+chr(97)+chr(114)); self.log_text.configure(yscrollcommand=scroll.set)
        self.log_text.pack(side='left',fill='both',expand=True); scroll.pack(side='right',fill='y',padx=(0,8),pady=12)
        self.log_text.insert('1.0','Select a service.')
        self.log_text.configure(state='disabled')

    def _worker(self,task,callback):
        if self.busy:return
        self.busy=True; self.progress.pack(side='right',padx=12); self.progress.start(10)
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
            state=self.current_states.get(card['service'].id,{})
            running=state.get('running')
            can_start=enabled and not running and state.get('label')=='Stopped'
            if card['service'].id=='ngrok' and can_start and not self.controller.ngrok_binary():can_start=False
            card['switch'].set(running,bool(enabled and running) or can_start)

    def _collect_status(self):
        services=self.controller.services(); snapshot=self.controller.snapshot()
        states={s.id:self.controller.status(s,snapshot) for s in services}
        tunnel=self.controller.ngrok_public_url()
        self.missing_models=self._missing_models()
        return services,states,tunnel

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
            self.head_status.configure(text='Status unavailable',bg=kit.RED_SOFT,fg=RED)
            self.online_label.configure(text='Status check failed · open Logs for details')
            if not silent:messagebox.showerror('Status check failed',error,parent=self.root)
            return
        services,states,tunnel=result; self.current_states=states
        needed=[s for s in services if s.id!='expo']
        running=sum(1 for s in needed if states[s.id]['running'])
        self.online_label.configure(text='')
        self.tile_address.configure(text='Online' if tunnel else 'Offline',fg=GREEN if tunnel else MUTED)
        self.head_status.configure(text=f'{running} of {len(needed)} running',bg=kit.GREEN_SOFT if running==len(needed) else kit.AMBER_SOFT,fg=GREEN if running==len(needed) else AMBER)
        for service in services:
            card=self.service_cards.get(service.id)
            if not card:continue
            state=states[service.id]; running_now=state['running']
            if state['label']=='Running': label,color,bg='Running',GREEN,kit.GREEN_SOFT
            elif running_now: label,color,bg='Starting',AMBER,kit.AMBER_SOFT
            elif state['label']=='Stopped': label,color,bg='Stopped',MUTED,kit.GREY_SOFT
            else: label,color,bg='Port in use',RED,kit.RED_SOFT
            card['badge'].configure(text=label,fg=color,bg=bg)
        configured=self.controller.settings().get('EXPO_PUBLIC_RAG_API_URL','').rstrip('/')
        current=tunnel or configured
        self.endpoint_label.configure(text=current+'/status' if current else 'Not connected')
        self.copy_status_button.configure(state='normal' if current else 'disabled')
        self._set_controls_enabled(not self.busy)
        self._update_next_step()

    def run_action(self,label,task):
        self.head_status.configure(text=label+'…',bg=kit.BLUE_SOFT,fg=BLUE)
        def done(result,error):
            if error: messagebox.showerror('Service action failed',error,parent=self.root)
            else:
                self.head_status.configure(text='Updating status…',bg=kit.BLUE_SOFT,fg=BLUE)
            self.refresh_status()
        self._worker(task,done)

    def confirm_stop(self,service):
        if messagebox.askyesno('Stop '+service.title+'?','Stopping this service may interrupt active requests. The desktop controls app will remain open.',parent=self.root):
            self.run_action('Stopping '+service.title,lambda:self.controller.stop(service.id))

    def confirm_stop_all(self):
        if messagebox.askyesno('Stop all services?','This stops the managed services and the ngrok tunnel. This window remains open.',parent=self.root):
            self.run_action('Stopping all services',self.controller.stop_all)

    def refresh_setup(self):
        if self.busy:return
        self.setup_checked=True
        self.check_summary.configure(text='Checking...')
        def done(items,error):
            if error:
                self.check_summary.configure(text='The check failed: '+error); return
            ready=sum(1 for item in items if item['ready'])
            self.check_summary.configure(text=f'{ready} of {len(items)} ready')
            self._show_checks(items)
        self._worker(self.controller.setup_checks,done)

    def copy_status_url(self):
        tunnel=self.controller.ngrok_public_url()
        endpoint=tunnel or self.controller.settings().get('EXPO_PUBLIC_RAG_API_URL','').rstrip('/')
        if endpoint:
            self.root.clipboard_clear();self.root.clipboard_append(endpoint+'/status');self.root.update()
            messagebox.showinfo('Copied','Public read-only status URL copied.',parent=self.root)

    def show_logs(self,service):
        """Reads a log on its own thread, so it opens even while another action is running."""
        self.log_service.set(service); self.log_tabs.select(service)
        for other in self.pages.values(): other.place_forget()
        self.pages['Logs'].place(relx=0,rely=0,relwidth=1,relheight=1); self.shell.select('Logs',subtitle=PAGES['Logs'])
        self.log_request+=1
        request=self.log_request
        def show(text):
            if request!=self.log_request:return  # another service was chosen meanwhile
            self.log_text.configure(state='normal');self.log_text.delete('1.0','end')
            self.log_text.insert('1.0',text);self.log_text.configure(state='disabled')
            self.log_text.see('end')  # newest lines first in view
        show('Loading logs…')
        def read():
            try: result=self.controller.logs(service,lines=250,level='all')['text'] or 'This log is empty.'
            except Exception as exc: result=str(exc)
            try:self.root.after(0,lambda:show(result))
            except (tk.TclError,RuntimeError):pass
        threading.Thread(target=read,daemon=True).start()

    def close(self):
        if self.node_stop is not None:self.node_stop.set()
        if self.status_refresh_job is not None:
            try:self.root.after_cancel(self.status_refresh_job)
            except tk.TclError:pass
        self.root.destroy()

    def run(self):
        self.root.mainloop()

def run():DesktopControls().run()
