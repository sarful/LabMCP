#!/usr/bin/env python3
"""LabMCP local desktop companion. Never terminates externally owned processes."""
import os, sys, json, pathlib, subprocess, shutil, threading, queue, time, urllib.request, fcntl, socket
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, filedialog, messagebox

HOME=pathlib.Path.home()
STATE=pathlib.Path(os.getenv('XDG_STATE_HOME') or HOME/'.local/state')/'labmcp-ui'
URL='http://127.0.0.1:8765'
BG='#eef2f7'; WHITE='#ffffff'; INK='#14263b'; MUTED='#52657a'; BLUE='#1463d6'; GREEN='#16804b'; AMBER='#9b6109'; RED='#b33535'; LINE='#dce4ee'; NAVY='#101e32'; FONT='DejaVu Sans'
PROFILES={'Read':'read-only','Write':'workspace-write','Full':'full-control'}

def health():
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(URL+'/health',timeout=.6) as r:
            d=json.load(r)
        if d.get('name')!='LabMCP' or d.get('status')!='ok':return {'foreign':True}
        return d
    except Exception: return None

def diagnose(text,fallback='Runtime error. Check the official tunnel-client doctor output locally.'):
    # Never display arbitrary child output (it could contain credentials).
    t=text.lower()
    for patterns,message in [(['unknown flag','unknown option'],'Tunnel Client option unsupported; verify installed version.'),(['address already in use','bind:'],'Health port already occupied; stop the other client locally.'),(['401','unauthorized','invalid api key'],'Authentication rejected (401). Check runtime key.'),(['403','forbidden','scope_required'],'Permission rejected (403). Check Tunnels Use and workspace.'),(['429','rate limit'],'Control plane rate limited (429).'),(['connection refused'],'Connection refused. Verify Gateway or network.'),(['timeout','deadline exceeded'],'Connection timed out.'),(['no such host','dns'],'DNS resolution failed.')]:
        if any(x in t for x in patterns):return message
    return fallback

def safe_env():
    e=os.environ.copy(); e.pop('CONTROL_PLANE_API_KEY',None); return e

def stop_owned(p):
    if p is None or p.poll() is not None: return
    p.terminate()
    try: p.wait(timeout=4)
    except subprocess.TimeoutExpired: p.kill(); p.wait(timeout=2)


class Controller:
    def copy_endpoint(self):
        self.root.clipboard_clear(); self.root.clipboard_append(URL+'/mcp'); self.detail.set('Local MCP endpoint copied.')
    def browse(self):
        p=filedialog.askdirectory(initialdir=self.workspace.get() if os.path.isdir(self.workspace.get()) else str(HOME));
        if p:self.workspace.set(p)
    def profile_changed(self):self.detail.set('Selected '+self.profile.get()+' profile; restart Gateway to apply.')
    def open_workspace(self):
        p=self.workspace.get();
        if os.path.isdir(p):subprocess.Popen(['xdg-open',p],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    def open_url(self,url):subprocess.Popen(['xdg-open',url],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    def owned(self,p):return p is not None and p.poll() is None
    def refresh(self):
        if self.checking:return
        self.checking=True
        def worker():
            self.events.put(('health',health()))
            if self.owned(self.tunnel):
                ready=False;live=False
                try:
                    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    with opener.open('http://127.0.0.1:8080/healthz',timeout=.5) as r:live=r.status==200
                    with opener.open('http://127.0.0.1:8080/readyz',timeout=.5) as r:ready=r.status==200
                except Exception:pass
                self.events.put(('tunnel_health',(live,ready)))
        threading.Thread(target=worker,daemon=True).start()
    def start_gateway(self):
        if self.owned(self.gateway) or health():self.detail.set('Gateway already running. Stop the external Terminal process first.');return
        p=pathlib.Path(self.workspace.get()).expanduser()
        if p==HOME/'LabMCP-Workspace' and not p.exists():
            try:p.mkdir(mode=0o700)
            except OSError:pass
        if not p.is_absolute() or not p.is_dir():messagebox.showerror('Workspace','Choose an existing absolute directory.');return
        profile=PROFILES[self.profile.get()]
        if profile=='full-control' and not messagebox.askyesno('Full Control warning','Bash can access files outside the workspace with your user permissions. This is not a sandbox. Enable for this session?',parent=self.root):return
        try:self.gateway_started=time.monotonic();self.gateway=subprocess.Popen(['labmcp','start','--workspace',str(p),'--profile',profile],env=safe_env(),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL);self.detail.set('Starting Gateway…');self.refresh()
        except OSError as e:messagebox.showerror('Gateway',str(e),parent=self.root)
    def stop_gateway(self):
        if self.busy:self.detail.set('Wait for tunnel configuration to finish.');return
        if self.owned(self.gateway):
            self.stop_tunnel();stop_owned(self.gateway);self.h=None;self.detail.set('Panel-owned Gateway stopped.');self.refresh()
    def restart_gateway(self):
        if self.busy:return
        if self.owned(self.gateway):self.stop_gateway();self.start_gateway()
    def start_tunnel(self):
        if self.busy or self.owned(self.tunnel):return
        tid=self.tunnel_id.get().strip(); key=self.key.get(); exe=shutil.which('tunnel-client')
        if not exe or not tid or not key or not (health() or {}).get('status')=='ok':messagebox.showerror('Tunnel','Start Gateway, install tunnel-client, and provide Tunnel ID and runtime key.',parent=self.root);return
        if len(tid)>250 or any(c.isspace() for c in tid):messagebox.showerror('Tunnel','Invalid Tunnel ID.');return
        with socket.socket() as probe:
            if probe.connect_ex(('127.0.0.1',8080))==0:
                messagebox.showerror('Tunnel','Port 8080 is in use. Stop the external Tunnel Client in its own terminal before starting here.',parent=self.root);return
        self.key.set('');self.tunnel_health=None;self.tunnel_error.set('Configuring…');self.busy=True;self.detail.set('Configuring separate labmcp-ui Tunnel profile…')
        def worker():
            try:
                if self.configured_id!=tid:
                    profile_dir=STATE/'profiles'; profile_dir.mkdir(mode=0o700,parents=True,exist_ok=True)
                    p=subprocess.run([exe,'init','--force','--sample','sample_mcp_remote_no_auth','--profile','labmcp-ui','--profile-dir',str(profile_dir),'--tunnel-id',tid,'--mcp-server-url',URL+'/mcp','--health-listen-addr','127.0.0.1:8080'],env=safe_env(),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=25)
                    if p.returncode:raise RuntimeError('Tunnel init failed (exit '+str(p.returncode)+'). '+diagnose(p.stderr.decode(errors='replace')))
                    self.configured_id=tid
                env=safe_env();env['CONTROL_PLANE_API_KEY']=key
                p=subprocess.Popen([exe,'run','--profile','labmcp-ui','--profile-dir',str(STATE/'profiles')],env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT);self.events.put(('tunnel',p))
                for line in iter(p.stdout.readline,b''):
                    msg=diagnose(line.decode(errors='replace'),fallback='')
                    if msg:self.events.put(('tunnel_error',msg))
                p.stdout.close()
            except Exception as e:self.events.put(('tunnel',diagnose(str(e))))
        threading.Thread(target=worker,daemon=True).start()
    def stop_tunnel(self):
        if self.owned(self.tunnel):stop_owned(self.tunnel);self.tunnel=None;self.tunnel_health=None;self.detail.set('Panel-owned Tunnel stopped.')
    def close(self):
        if self.busy:messagebox.showinfo('Tunnel','Tunnel configuration is still running. Close after it completes.',parent=self.root);return
        if (self.owned(self.gateway) or self.owned(self.tunnel)) and not messagebox.askyesno('Quit LabMCP','Stop panel-owned Gateway and Tunnel processes and close?',parent=self.root):return
        self.closed=True;self.key.set('');
        if hasattr(self,'tick_job'):self.root.after_cancel(self.tick_job)
        stop_owned(self.tunnel);stop_owned(self.gateway);self.root.destroy()

from collections import deque
import platform, stat, re
BG='#dceffc'; WHITE='#f4faff'; INK='#102b50'; MUTED='#486784'; BLUE='#0879d5'; GREEN='#18734a'; AMBER='#93610b'; RED='#b33a45'; LINE='#bbd9ed'; NAVY='#082b59'; FONT='DejaVu Sans'
VERSION='0.5.0'
AUDIT=HOME/'.local/state/labmcp/audit.jsonl'
PAGES=['Dashboard','Gateway','Tunnels','Workspace','Permissions','MCP Endpoint','Logs','System Info','Settings']
ICONS=['⌂','▤','↔','▱','◇','⌘','≡','ⓘ','⚙']

def local_version(cmd):
    try:return subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,timeout=2,env=safe_env()).stdout.strip().splitlines()[0][:100]
    except Exception:return 'Not available'

def system_name():
    try:
        d=platform.freedesktop_os_release();return d.get('PRETTY_NAME','Linux')
    except Exception:return 'Linux'

def cpu_mem(prev):
    try:
        with open('/proc/stat') as f:v=list(map(int,f.readline().split()[1:9]))
        total=sum(v);idle=v[3]+v[4]; cpu=None if prev is None or total==prev[0] else max(0,min(100,100*(1-(idle-prev[1])/(total-prev[0]))))
        with open('/proc/meminfo') as f:m={k.split(':')[0]:int(k.split()[1]) for k in f if len(k.split())>=2}
        used=m['MemTotal']-m['MemAvailable'];return (total,idle),cpu,100*used/m['MemTotal'],used/1048576,m['MemTotal']/1048576
    except Exception:return prev,None,None,0,0

class Dashboard(Controller):
    def __init__(self,root):
        self.root=root;self.gateway=None;self.tunnel=None;self.busy=False;self.closed=False;self.events=queue.Queue();self.checking=False;self.h=None;self.gateway_started=None
        self.resize_job=None;self.tip=None;self.tip_job=None;self.tunnel_health=None;self.tunnel_error=tk.StringVar(master=root,value='No startup errors recorded.');self.current='Dashboard';self.groups=[];self.wraps=[];self.buttons={};self.status_labels=[];self.chart_canvases=[];self.gauges=[];self.history=deque(maxlen=60);self.cpu_prev=None;self.cpu=None;self.mem=None;self.mem_caption='';self.nav_buttons={};self.pages={};self.last_layout=None
        root.title('LabMCP – Linux Control Panel');root.geometry(f'{min(1240,root.winfo_screenwidth()-40)}x{min(860,root.winfo_screenheight()-80)}');root.minsize(420,440);root.configure(bg=BG);root.option_add('*Font',(FONT,10));root.protocol('WM_DELETE_WINDOW',self.close)
        self.workspace=tk.StringVar(value=str(HOME/'Projects' if (HOME/'Projects').is_dir() else HOME/'LabMCP-Workspace'));self.profile=tk.StringVar(value='Read');self.tunnel_id=tk.StringVar();self.key=tk.StringVar();self.configured_id=None
        self.gateway_status=tk.StringVar(value='Checking…');self.tunnel_status=tk.StringVar(value='Stopped');self.detail=tk.StringVar(value='Ready. Start the local Gateway to begin.');self.scope_status=tk.StringVar(value='No active Gateway');self.active_profile=tk.StringVar(value='Not running');self.uptime=tk.StringVar(value='—');self.tools=tk.StringVar(value='—');self.connection=tk.StringVar(value='Checking local service');self.node_version=tk.StringVar(value='Checking…');self.tunnel_version=tk.StringVar(value='Checking…');self.cpu_text=tk.StringVar(value='Sampling…');self.mem_text=tk.StringVar(value='Sampling…');self.selected_page=tk.StringVar(value='Dashboard');self.gateway_health=tk.StringVar(value='Not verified');self.active_workspace=tk.StringVar(value='Not verified')
        style=ttk.Style(root);style.theme_use('clam');style.configure('TEntry',padding=8,fieldbackground='#e8f4fd',foreground=INK,bordercolor=LINE);style.configure('TCombobox',padding=6,fieldbackground=WHITE,foreground=INK);style.configure('TRadiobutton',background=WHITE,foreground=INK,padding=5);style.configure('Vertical.TScrollbar',background='#a7cce6',troughcolor=BG,arrowsize=12)
        shell=tk.Frame(root,bg=BG);shell.pack(fill='both',expand=True);shell.columnconfigure(1,weight=1);shell.rowconfigure(0,weight=1);self.sidebar=tk.Frame(shell,bg=NAVY,width=210);self.sidebar.pack_propagate(False);self.sidebar.grid(row=0,column=0,sticky='ns');self.content=tk.Frame(shell,bg=BG);self.content.grid(row=0,column=1,sticky='nsew')
        self.brand=tk.Frame(self.sidebar,bg=NAVY,padx=8,pady=12);self.brand.pack(fill='x');self.logo=self.cloud(self.brand,NAVY,32);self.logo.pack(side='left');self.brand_text=tk.Label(self.brand,text='LabMCP',font=(FONT,16,'bold'),bg=NAVY,fg='white');self.brand_text.pack(side='left',padx=5);self.brand_sub=tk.Label(self.sidebar,text='LINUX CONTROL PANEL',font=(FONT,8,'bold'),fg='#9cd5ff',bg=NAVY);self.brand_sub.pack(anchor='w',padx=12,pady=(0,10))
        for name,icon in zip(PAGES,ICONS):
            b=tk.Button(self.sidebar,text=icon+'   '+name,command=lambda n=name:self.show(n),anchor='w',bg=NAVY,fg='white',activebackground='#125d9c',activeforeground='white',relief='flat',bd=0,highlightthickness=0,padx=10,pady=6,font=(FONT,10,'bold'),cursor='hand2');b.pack(fill='x',padx=9,pady=2);self.nav_buttons[name]=b; self.tooltip(b,name)
        self.scenery=tk.Canvas(self.sidebar,bg=NAVY,highlightthickness=0,height=150);self.scenery.pack(side='bottom',fill='x');self.scenery.bind('<Configure>',self.draw_mountains)
        self.compact=tk.Frame(self.content,bg=NAVY,padx=10,pady=8);tk.Label(self.compact,text='LabMCP',bg=NAVY,fg='white',font=(FONT,14,'bold')).pack(side='left');cb=ttk.Combobox(self.compact,textvariable=self.selected_page,values=PAGES,state='readonly',width=15);cb.pack(side='right');cb.bind('<<ComboboxSelected>>',lambda e:self.show(self.selected_page.get()))
        foot=tk.Frame(self.content,bg='#b9dff8',padx=12,pady=7);foot.pack(side='bottom',fill='x');tk.Label(foot,text='Developed by Sarful Hassan  •  v0.5.0',font=(FONT,10,'bold'),bg='#b9dff8',fg=INK).pack();self.footer_status=tk.Label(foot,textvariable=self.detail,bg='#b9dff8',fg=MUTED,font=(FONT,9),wraplength=800,justify='center');self.footer_status.pack(fill='x')
        self.stage=tk.Frame(self.content,bg=BG);self.stage.pack(fill='both',expand=True);self.stage.bind('<Configure>',self.on_resize)
        for name in PAGES:self.pages[name]=self.make_page()
        self.build_dashboard(self.pages['Dashboard'][1]);self.build_gateway(self.pages['Gateway'][1]);self.build_tunnels(self.pages['Tunnels'][1]);self.build_workspace(self.pages['Workspace'][1]);self.build_permissions(self.pages['Permissions'][1]);self.build_endpoint(self.pages['MCP Endpoint'][1]);self.build_logs(self.pages['Logs'][1]);self.build_system(self.pages['System Info'][1]);self.build_settings(self.pages['Settings'][1]);self.show('Dashboard')
        root.bind('<Configure>',self.on_resize,add='+');root.bind_all('<MouseWheel>',self.wheel);root.bind_all('<Button-4>',self.wheel);root.bind_all('<Button-5>',self.wheel)
        def versions():self.events.put(('versions',(local_version(['node','-v']),local_version(['tunnel-client','--version']))))
        threading.Thread(target=versions,daemon=True).start();self.tick()
    def cloud(self,parent,bg,size):
        c=tk.Canvas(parent,width=size,height=size,bg=bg,highlightthickness=0);k=size/44;c.create_line(*[v*k for v in (8,32,5,28,6,21,11,18,15,18,17,10,24,7,31,10,34,18,39,20,40,27,36,32,8,32)],fill='#62d6ff',width=3,smooth=True);return c
    def draw_mountains(self,e):
        c=e.widget;w=e.width;h=e.height;c.delete('all');c.create_rectangle(0,0,w,h,fill=NAVY,outline='');c.create_oval(w*.68,12,w*.89,45,fill='#b6e6ff',outline='');c.create_polygon(0,h*.7,w*.23,h*.32,w*.45,h*.75,w*.72,h*.27,w,h*.72,w,h,0,h,fill='#1768a8',outline='');c.create_polygon(0,h*.85,w*.3,h*.56,w*.57,h*.82,w*.83,h*.53,w,h*.8,w,h,0,h,fill='#0d477b',outline='');c.create_text(w/2,h-16,text='LOCAL FIRST  /  LINUX',fill='#c1e4ff',font=(FONT,8,'bold'))
    def make_page(self):
        outer=tk.Frame(self.stage,bg=BG);canvas=tk.Canvas(outer,bg=BG,highlightthickness=0);scroll=ttk.Scrollbar(outer,orient='vertical',command=canvas.yview);scroll.pack(side='right',fill='y');canvas.pack(side='left',fill='both',expand=True);canvas.configure(yscrollcommand=scroll.set);page=tk.Frame(canvas,bg=BG,padx=14,pady=12);win=canvas.create_window((0,0),window=page,anchor='nw');canvas.bind('<Configure>',lambda e:canvas.itemconfigure(win,width=e.width));page.bind('<Configure>',lambda e:canvas.configure(scrollregion=canvas.bbox('all')));return outer,page,canvas
    def show(self,name):
        if name not in self.pages:return
        for p in self.pages.values():p[0].pack_forget()
        self.current=name;self.selected_page.set(name);self.pages[name][0].pack(fill='both',expand=True)
        for n,b in self.nav_buttons.items():b.configure(bg=BLUE if n==name else NAVY)
        if name=='Logs':self.load_logs()
        self.root.after_idle(self.reflow)
        self.root.after(100,self.reflow)
    def wheel(self,e):
        if isinstance(e.widget,tk.Text):return
        self.pages[self.current][2].yview_scroll(-1 if getattr(e,'num',0)==4 or getattr(e,'delta',0)>0 else 1,'units')
    def label(self,parent,text='',var=None,size=10,bold=False,color=MUTED,bg=WHITE,wrap=True):
        l=tk.Label(parent,text=text,textvariable=var,fg=color,bg=bg,font=(FONT,size,'bold' if bold else 'normal'),anchor='w',justify='left');
        if wrap:self.wraps.append((l,parent))
        return l
    def title(self,p,title,sub):
        top=tk.Frame(p,bg='#bce5ff',padx=15,pady=9);top.pack(fill='x',pady=(0,12));self.label(top,title,size=20,bold=True,color=INK,bg='#bce5ff').pack(fill='x');self.label(top,sub,bg='#bce5ff').pack(fill='x',pady=(3,0));self.label(top,var=self.connection,bold=True,color=BLUE,bg='#bce5ff').pack(fill='x',pady=(4,0))
    def card(self,parent,title,sub='',icon=''):
        f=tk.Frame(parent,bg=WHITE,padx=12,pady=9,highlightbackground=LINE,highlightthickness=1);self.label(f,(icon+'  ' if icon else '')+title,size=13,bold=True,color=INK).pack(fill='x');
        if sub:self.label(f,sub,size=9).pack(fill='x',pady=(2,5))
        return f
    def group(self,p,cards,maxcols=2):
        self.groups.append((p,cards,maxcols));p.pack(fill='x',pady=(0,5))
    def btn(self,p,text,cmd,primary=False,role=None):
        b=tk.Button(p,text=text,command=cmd,relief='flat',bd=0,highlightthickness=0,bg=BLUE if primary else '#dceffc',fg='white' if primary else INK,activebackground='#075aa5' if primary else '#c1e3fa',activeforeground='white' if primary else INK,disabledforeground='#869db0',font=(FONT,9,'bold'),padx=6,pady=7,cursor='hand2');
        if role:self.buttons.setdefault(role,[]).append(b)
        return b
    def action_grid(self,p,actions,cols=2):
        row=tk.Frame(p,bg=WHITE);row.pack(fill='x',pady=(8,0));bs=[]
        for label,fn,primary,role in actions:bs.append(self.btn(row,label,fn,primary,role))
        self.groups.append((row,bs,cols));row.bind('<Configure>',self.on_resize,add='+')
    def stat(self,p,name,var):
        self.label(p,name,size=9,bold=True).pack(fill='x',pady=(4,1));return self.label(p,var=var,size=12,bold=True,color=INK)
    def gateway_card(self,p):
        c=self.card(p,'Gateway Status','Local MCP runtime • port 8765','▤');stats=tk.Frame(c,bg=WHITE);stats.pack(fill='x');left=tk.Frame(stats,bg=WHITE);right=tk.Frame(stats,bg=WHITE);left.grid(row=0,column=0,sticky='nsew',padx=(0,8));right.grid(row=0,column=1,sticky='nsew');stats.columnconfigure(0,weight=1);stats.columnconfigure(1,weight=1);l=self.stat(left,'STATE',self.gateway_status);l.pack(fill='x');self.status_labels.append(('gateway',l));self.stat(right,'OWNED UPTIME',self.uptime).pack(fill='x');self.action_grid(c,[('Start Gateway',self.start_gateway,True,'start'),('Stop Gateway',self.stop_gateway,False,'stop'),('Restart',self.restart_gateway,False,'restart')],3);return c
    def tunnel_card(self,p):
        c=self.card(p,'Tunnel Status','OpenAI remote MCP client','↔');l=self.stat(c,'CLIENT STATE',self.tunnel_status);l.pack(fill='x');self.status_labels.append(('tunnel',l));self.label(c,'Live remote connectivity must be verified in OpenAI.',size=9).pack(fill='x',pady=5);self.action_grid(c,[('Configure Tunnel',lambda:self.show('Tunnels'),True,None),('Open Logs',lambda:self.show('Logs'),False,None)],2);return c
    def workspace_card(self,p,editable=False):
        c=self.card(p,'Workspace','Project folder for file tools','▱');ttk.Entry(c,textvariable=self.workspace,width=12,state='normal' if editable else 'readonly').pack(fill='x');self.action_grid(c,[('Browse Workspace',self.browse,True,None),('Open Folder',self.open_workspace,False,None)],2);return c
    def perm_card(self,p,editable=False):
        c=self.card(p,'Permission Profile','Active Gateway authorization','◇');self.stat(c,'ACTIVE PROFILE',self.active_profile).pack(fill='x');
        if editable:
            for name,desc in [('Read','Inspect files and directories'),('Write','Create and edit workspace files'),('Full','Workspace tools + Bash execution')]:
                ttk.Radiobutton(c,text=name,value=name,variable=self.profile,command=self.profile_changed).pack(anchor='w',fill='x',pady=3)
            self.label(c,'Restart to apply. Full control is not a sandbox; Bash can access files outside your workspace.',color=AMBER,size=9).pack(fill='x',pady=7);self.action_grid(c,[('Restart Gateway',self.restart_gateway,True,'restart')],1)
        else:self.label(c,'Selected profile is applied on start or restart.',size=9).pack(fill='x',pady=4);self.action_grid(c,[('Manage Permissions',lambda:self.show('Permissions'),False,None)],1)
        return c
    def endpoint_card(self,p):
        c=self.card(p,'MCP Endpoint','Local loopback server','⌘');e=tk.Entry(c,readonlybackground='#e4f2fc',fg=BLUE,relief='flat',width=12);e.insert(0,URL+'/mcp');e.configure(state='readonly');e.pack(fill='x',ipady=7);self.label(c,var=self.scope_status,size=9).pack(fill='x',pady=6);self.action_grid(c,[('Copy Endpoint',self.copy_endpoint,False,None)],1);return c
    def system_card(self,p):
        c=self.card(p,'System Info','Detected environment','ⓘ');self.label(c,system_name(),bold=True,color=INK).pack(fill='x');self.label(c,platform.machine(),size=9).pack(fill='x',pady=(2,0));self.label(c,'Node.js',size=9,bold=True).pack(fill='x',pady=(6,0));self.label(c,var=self.node_version,color=INK).pack(fill='x');self.label(c,'Tunnel Client',size=9,bold=True).pack(fill='x',pady=(6,0));self.label(c,var=self.tunnel_version,size=9,color=INK).pack(fill='x');return c
    def chart_card(self,p):
        c=self.card(p,'CPU Activity','Actual local CPU samples • last 60 readings','⌁');canvas=tk.Canvas(c,bg='#e9f5fd',height=99,width=100,highlightthickness=0);canvas.pack(fill='x');self.chart_canvases.append(canvas);canvas.bind('<Configure>',lambda e:self.draw_chart(e.widget));self.label(c,'Tunnel traffic: not exposed by this integration.',size=9).pack(fill='x',pady=(6,0));return c
    def resource_card(self,p):
        c=self.card(p,'Resource Usage','Live Linux system measurements','▥');cv=tk.Canvas(c,bg=WHITE,width=100,height=100,highlightthickness=0);cv.pack(fill='x');self.gauges.append(cv);cv.bind('<Configure>',lambda e:self.draw_gauges(e.widget));self.label(c,var=self.mem_text,size=9).pack(fill='x');return c
    def build_dashboard(self,p):
        self.title(p,'Welcome to LabMCP','Linux Control Panel for Gateway, Tunnel, and MCP Client');g=tk.Frame(p,bg=BG);self.group(g,[self.gateway_card(g),self.tunnel_card(g)],2);g=tk.Frame(p,bg=BG);self.group(g,[self.workspace_card(g),self.perm_card(g),self.endpoint_card(g)],3);g=tk.Frame(p,bg=BG);self.group(g,[self.system_card(g),self.chart_card(g),self.resource_card(g)],3);c=self.card(p,'Quick Actions','Manage your local development environment','ϟ');c.pack(fill='x');self.action_grid(c,[('Start Gateway',self.start_gateway,True,'start'),('Stop Gateway',self.stop_gateway,False,'stop'),('Restart',self.restart_gateway,False,'restart'),('Configure Tunnel',lambda:self.show('Tunnels'),False,None),('Browse Workspace',self.browse,False,None),('Open Logs',lambda:self.show('Logs'),False,None)],3)
    def build_gateway(self,p):
        self.title(p,'Gateway','Start, stop and inspect the panel-owned local service.');c=self.gateway_card(p);c.pack(fill='x');c=self.card(p,'Runtime details','Only processes created by this panel can be stopped.');c.pack(fill='x',pady=10);self.label(c,var=self.scope_status).pack(fill='x');self.stat(c,'DISCOVERED TOOLS (health)',self.tools).pack(fill='x')
    def build_tunnels(self,p):
        self.title(p,'Tunnels','Configure your official OpenAI Tunnel Client.');g=tk.Frame(p,bg=BG);c=self.card(g,'Tunnel configuration','Credentials are not saved by the panel.','↔');self.label(c,'TUNNEL ID',size=9,bold=True).pack(fill='x');ttk.Entry(c,textvariable=self.tunnel_id,width=15).pack(fill='x',pady=(3,8));self.label(c,'RUNTIME API KEY',size=9,bold=True).pack(fill='x');ttk.Entry(c,textvariable=self.key,show='•',width=15).pack(fill='x',pady=(3,8));self.label(c,'Key is cleared from this form when starting. It is passed only to the client environment.',size=9).pack(fill='x');self.action_grid(c,[('Configure & start',self.start_tunnel,True,'connect'),('Stop tunnel',self.stop_tunnel,False,'disconnect')],1);side=self.card(g,'Connection checklist','Confirm the remote connection in the OpenAI dashboard.');self.label(side,var=self.tunnel_status,bold=True,color=INK).pack(fill='x');self.label(side,var=self.tunnel_error,color=AMBER).pack(fill='x',pady=6);self.label(side,'1. Start Gateway.\n2. Create/select Tunnel.\n3. Create restricted runtime key.\n4. Start client and scan tools in ChatGPT.').pack(fill='x',pady=10);self.action_grid(side,[('Tunnel dashboard',lambda:self.open_url('https://platform.openai.com/settings/organization/tunnels'),False,None),('API key settings',lambda:self.open_url('https://platform.openai.com/settings/organization/api-keys'),False,None)],1);self.group(g,[c,side],2)
    def build_workspace(self,p):
        self.title(p,'Workspace','Choose a dedicated directory; changes apply on restart.')
        self.workspace_card(p,True).pack(fill='x')
        c=self.card(p,'Active workspace','Reported by Gateway health (v0.5.0 and later).');c.pack(fill='x',pady=12)
        self.label(c,var=self.active_workspace,bold=True,color=INK).pack(fill='x')
        self.label(c,'Select your restored projects, not your entire home directory. Restart Gateway to apply the selected path.').pack(fill='x',pady=8)
        self.action_grid(c,[('Restart Gateway',self.restart_gateway,True,'restart'),('Open Permissions',lambda:self.show('Permissions'),False,None)],2)
    def build_permissions(self,p):self.title(p,'Permissions','Read-only is the default for every new panel session.');self.perm_card(p,True).pack(fill='x')
    def build_endpoint(self,p):self.title(p,'MCP Endpoint','Inspect and copy the local MCP address.');self.endpoint_card(p).pack(fill='x');c=self.card(p,'MCP tools','Count reported by Gateway health.');c.pack(fill='x',pady=10);self.stat(c,'AVAILABLE',self.tools).pack(fill='x');self.action_grid(c,[('Refresh health',self.refresh,True,None)],1)
    def build_logs(self,p):
        self.title(p,'Logs','Recent local audit metadata (bounded, no raw arguments).');c=self.card(p,'Audit activity','Latest records from the current Gateway audit file.');c.pack(fill='x');self.log=tk.Text(c,height=15,wrap='word',bg='#e6f2fb',fg=INK,relief='flat',font=('DejaVu Sans Mono',9));self.log.pack(fill='both',expand=True);self.log.configure(state='disabled');self.action_grid(c,[('Refresh Logs',self.load_logs,True,None)],1)
    def load_logs(self):
        if not hasattr(self,'log'):return
        rows=[]
        try:
            fd=os.open(AUDIT,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            with os.fdopen(fd,'rb') as f:
                st=os.fstat(f.fileno());
                if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid():raise ValueError('Not an owned audit file')
                f.seek(max(0,st.st_size-65536));lines=f.read(65536).splitlines()[-80:]
            for line in lines:
                try:
                    d=json.loads(line);vals=[]
                    for k in ('timestamp','tool','risk','profile','phase','outcome','decision','status'):
                        v=d.get(k)
                        if isinstance(v,str) and re.fullmatch(r'[A-Za-z0-9_.:+ -]{1,100}',v):vals.append(v)
                    if vals:rows.append('  |  '.join(vals))
                except Exception:pass
        except Exception:pass
        self.log.configure(state='normal');self.log.delete('1.0','end');self.log.insert('end','\n'.join(rows) or 'No readable audit activity yet.');self.log.configure(state='disabled')
    def build_system(self,p):self.title(p,'System Info','Live system information from this machine.');g=tk.Frame(p,bg=BG);self.group(g,[self.system_card(g),self.resource_card(g)],2);self.chart_card(p).pack(fill='x')
    def build_settings(self,p):self.title(p,'Settings','LabMCP Sky Blue Edition');c=self.card(p,'About LabMCP','Developed by Sarful Hassan');c.pack(fill='x');self.label(c,'Control Panel v0.5.0 • Gateway v0.5.0 (compatible with v0.1.0)\nUnofficial DeskMCP-derived Linux edition.\nLocal UI does not store runtime API keys.\nGateway starts read-only by default.').pack(fill='x');self.action_grid(c,[('Refresh status',self.refresh,False,None),('Open permissions',lambda:self.show('Permissions'),False,None)],2)
    def on_resize(self,e):
        if e.widget not in (self.root,self.stage):return
        if self.resize_job is not None:self.root.after_cancel(self.resize_job)
        self.resize_job=self.root.after(65,self.reflow)
    def tooltip(self,widget,text):
        def hide(event=None):
            if self.tip_job is not None:self.root.after_cancel(self.tip_job);self.tip_job=None
            if self.tip is not None:self.tip.destroy();self.tip=None
        def display():
            self.tip_job=None;self.tip=tk.Toplevel(self.root);self.tip.wm_overrideredirect(True)
            tk.Label(self.tip,text=text,bg=NAVY,fg='white',padx=10,pady=5).pack()
            self.tip.wm_geometry(f'+{widget.winfo_rootx()+widget.winfo_width()+5}+{widget.winfo_rooty()}')
        def enter(event):
            hide();self.tip_job=self.root.after(550,display)
        widget.bind('<Enter>',enter,add='+');widget.bind('<Leave>',hide,add='+');widget.bind('<ButtonPress>',hide,add='+')
    def reflow(self):
        self.resize_job=None;w=self.root.winfo_width();h=self.root.winfo_height()
        navfont=tkfont.Font(root=self.root,font=(FONT,10,'bold'))
        brandfont=tkfont.Font(root=self.root,font=(FONT,16,'bold'))
        fullwidth=max(210, max(navfont.measure(i+'   '+n) for n,i in zip(PAGES,ICONS))+54,brandfont.measure('LabMCP')+72)
        rail=max(58,max(navfont.measure(i) for i in ICONS)+42)
        mode='wide' if w>=fullwidth+650 and h>=650 else ('rail' if w>=rail+490 and h>=500 else 'compact')
        if mode!=self.last_layout:
            self.last_layout=mode
            if mode=='compact':
                self.sidebar.grid_remove();self.compact.pack(side='top',fill='x',before=self.stage)
            else:
                self.compact.pack_forget();self.sidebar.grid();self.sidebar.configure(width=fullwidth if mode=='wide' else rail)
                for name,icon in zip(PAGES,ICONS):self.nav_buttons[name].configure(text=icon+'   '+name if mode=='wide' else icon,anchor='w' if mode=='wide' else 'center',padx=10 if mode=='wide' else 0)
                if mode=='wide':
                    self.brand_text.pack(side='left',padx=5);self.brand_sub.pack(anchor='w',padx=12,pady=(0,10),before=self.nav_buttons[PAGES[0]])
                else:self.brand_text.pack_forget();self.brand_sub.pack_forget()
            if mode=='wide' and h>=800:self.scenery.pack(side='bottom',fill='x')
            else:self.scenery.pack_forget()
        elif mode=='wide' and int(self.sidebar.cget('width'))!=fullwidth:self.sidebar.configure(width=fullwidth)
        elif mode=='rail' and int(self.sidebar.cget('width'))!=rail:self.sidebar.configure(width=rail)
        self.root.update_idletasks();available=max(200,self.content.winfo_width()-50)
        for p,items,maxcols in self.groups:
            if not p.winfo_ismapped():continue
            is_actions=isinstance(items[0],tk.Button);pw=p.winfo_width()
            minimum=max(140,max(tkfont.Font(root=self.root,font=b.cget('font')).measure(b.cget('text'))+24 for b in items)) if is_actions else max(285,navfont.measure('Configure Tunnel')+100)
            cols=min(maxcols,max(1,(pw if pw>5 else available)//minimum))
            if getattr(p,'_cols',None)!=cols:
                p._cols=cols
                for i in range(maxcols):p.columnconfigure(i,weight=1 if i<cols else 0,uniform='tiles' if i<cols else '')
                for i,item in enumerate(items):item.grid_forget();item.grid(row=i//cols,column=i%cols,sticky='nsew',padx=4,pady=4)
            if is_actions:
                for b in items:
                    wrap=max(70,(pw//cols)-24)
                    if int(b.cget('wraplength'))!=wrap:b.configure(wraplength=wrap)
        self.root.update_idletasks()
        for l,p in self.wraps:
            if p.winfo_ismapped():
                wrap=max(70,p.winfo_width()-30)
                if int(l.cget('wraplength'))!=wrap:l.configure(wraplength=wrap)
        self.footer_status.configure(wraplength=max(150,available-10));self.root.after_idle(self.redraw)
    def redraw(self):
        for c in self.chart_canvases:
            if c.winfo_ismapped():self.draw_chart(c)
        for c in self.gauges:
            if c.winfo_ismapped():self.draw_gauges(c)
    def draw_chart(self,c):
        w,h=c.winfo_width(),c.winfo_height();c.delete('all');x0=31;x1=max(x0+1,w-8);y0=10;y1=h-18
        for value in (0,50,100):
            y=y1-(y1-y0)*value/100;c.create_line(x0,y,x1,y,fill='#bcdcef');c.create_text(x0-4,y,text=str(value),anchor='e',fill=MUTED,font=(FONT,8))
        data=list(self.history)
        if len(data)>1:
            pts=[(x0+i*(x1-x0)/59,y1-(y1-y0)*v/100) for i,v in enumerate(data)];c.create_polygon(x0,y1,*[v for pt in pts for v in pt],pts[-1][0],y1,fill='#b0ddfc',outline='');c.create_line(*[v for pt in pts for v in pt],fill=BLUE,width=2)
        else:c.create_text((x0+x1)/2,(y0+y1)/2,text='Collecting samples…',fill=MUTED,font=(FONT,9))
        c.create_text(x1,h-6,text='CPU %',anchor='e',fill=MUTED,font=(FONT,8))
    def draw_gauges(self,c):
        w,h=c.winfo_width(),c.winfo_height();c.delete('all');r=min(40,max(18,w/4-10),h/2-7)
        for x,value,name in [(w/4,self.cpu,'CPU'),(3*w/4,self.mem,'Memory')]:
            y=r+7;box=(x-r,y-r,x+r,y+r);c.create_arc(*box,start=225,extent=-270,style='arc',outline='#c7e3f7',width=8)
            if value is not None and value>0:c.create_arc(*box,start=225,extent=-270*value/100,style='arc',outline=BLUE,width=8)
            c.create_text(x,y-3,text='—' if value is None else f'{value:.0f}%',fill=INK,font=(FONT,13,'bold'));c.create_text(x,y+18,text=name,fill=MUTED,font=(FONT,8))
    def tick(self):
        if self.closed:return
        while True:
            try:k,v=self.events.get_nowait()
            except queue.Empty:break
            if k=='health':self.h=v;self.checking=False
            elif k=='versions':self.node_version.set(v[0]);self.tunnel_version.set(v[1].split('+')[0])
            elif k=='tunnel_health':self.tunnel_health=v
            elif k=='tunnel_error':self.tunnel_error.set(v)
            elif k=='tunnel':
                self.busy=False
                if isinstance(v,subprocess.Popen):self.tunnel=v;self.tunnel_error.set('No startup errors recorded.');self.detail.set('Tunnel process started. Remote connection not yet verified.')
                else:self.detail.set(v);self.tunnel_error.set(v);messagebox.showerror('Tunnel',v,parent=self.root)
        h=self.h;owned=self.owned(self.gateway);running=bool(h and not h.get('foreign'));tunnel=self.owned(self.tunnel)
        self.gateway_status.set(('Running' if owned else 'Running externally') if running else ('Port occupied' if h else ('Starting…' if owned else 'Stopped')));self.connection.set('Local Gateway healthy' if running else 'Local Gateway offline / checking');self.uptime.set(time.strftime('%Hh %Mm %Ss',time.gmtime(time.monotonic()-self.gateway_started)) if running and owned and self.gateway_started else '—');self.active_profile.set(str(h.get('profile')) if running else 'Not running');self.tools.set(str(h.get('tools')) if running else '—');self.scope_status.set((str(h.get('tools'))+' tools • '+('Panel-owned' if owned else 'External Gateway')) if running else 'No active Gateway');self.tunnel_status.set('Configuring…' if self.busy else (('Ready (local health)' if self.tunnel_health==(True,True) else 'Running / not ready') if tunnel else ('Exited (code '+str(self.tunnel.returncode)+')' if self.tunnel else 'Stopped / not owned')))
        self.active_workspace.set(str(h.get('workspace','Not reported by this Gateway')) if running else 'No active Gateway')
        if running and owned and self.detail.get()=='Starting Gateway…':self.detail.set('Local Gateway ready.')
        if self.gateway and not owned and not running and self.detail.get()=='Starting Gateway…':self.detail.set('Gateway exited (code '+str(self.gateway.returncode)+'). Check workspace and port.')
        for typ,l in self.status_labels:l.configure(fg=GREEN if typ=='gateway' and running else (AMBER if typ=='tunnel' and (tunnel or self.busy) else MUTED))
        states={'start':not owned and not h,'stop':owned and not self.busy,'restart':owned and not self.busy,'connect':running and not tunnel and not self.busy,'disconnect':tunnel}
        for role,bs in self.buttons.items():
            for b in bs:b.configure(state='normal' if states.get(role,True) else 'disabled')
        self.cpu_prev,self.cpu,self.mem,used,total=cpu_mem(self.cpu_prev)
        if self.cpu is not None:self.history.append(self.cpu)
        self.mem_text.set(f'{os.cpu_count()} logical CPUs  •  {used:.1f} / {total:.1f} GiB RAM' if self.mem is not None else 'Resource data unavailable');self.redraw();self.refresh();self.tick_job=self.root.after(1100,self.tick)

def main():
    if os.geteuid()==0:
        sys.exit('Run LabMCP Control Panel as your normal user, not sudo.')
    STATE.mkdir(parents=True,exist_ok=True,mode=0o700)
    lock=open(STATE/'panel.lock','a')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        r=tk.Tk();r.withdraw();messagebox.showinfo('LabMCP','Control Panel is already open.');r.destroy();return
    root=tk.Tk();Dashboard(root);root.mainloop()
if __name__=='__main__':main()
