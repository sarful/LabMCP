"""Responsive regression test in a virtual display; no real credentials."""
import importlib.util,pathlib,time,sys,tkinter as tk, tkinter.font as font
src=pathlib.Path(__file__).resolve().parents[1]/'control-panel/panel.py'
spec=importlib.util.spec_from_file_location('panel',src);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
m.health=lambda:None;m.local_version=lambda args:'test environment'
results=[]
def check(name,ok):
    assert ok,name
    results.append(name)
for scaling in (tuple(map(float,sys.argv[1:])) if len(sys.argv)>1 else (1.0,1.5,2.0)):
    root=tk.Tk();root.tk.call('tk','scaling',scaling);app=m.Dashboard(root)
    def settle():
        for _ in range(6):root.update();time.sleep(.025)
    try:
        for w,h in [(1440,940),(1240,860),(1024,768),(835,710),(820,620),(440,520),(420,440)]:
            root.geometry(f'{w}x{h}');settle()
            for page in m.PAGES:
                app.show(page);settle()
                check(f'{scaling} {w} {page} navigation visible',app.sidebar.winfo_ismapped() or app.compact.winfo_ismapped())
                if app.sidebar.winfo_ismapped():
                    for n,b in app.nav_buttons.items():
                        f=font.Font(root=root,font=b.cget('font'));check(f'{scaling} {w} {page}/{n} label fits',b.winfo_width()>=f.measure(b.cget('text'))+2*int(b.cget('padx')) and b.winfo_y()+b.winfo_height()<=app.sidebar.winfo_height())
                check(f'{scaling} {w} {page} content visible',app.pages[page][2].winfo_width()>100)
            print(f'PASS {scaling} scaling {w}x{h} all 9 pages ({app.last_layout})',flush=True)
        check('error classification',m.diagnose('401 invalid api key sk-test-secret')=='Authentication rejected (401). Check runtime key.')
        check('no raw child logs',m.diagnose('sk-test-secret',fallback='')=='')
        check('read-only default',app.profile.get()=='Read')
    finally:
        app.closed=True
        for job in root.tk.call('after','info'):root.after_cancel(job)
        root.destroy()
print(f'RESULT {len(results)} assertions passed')
