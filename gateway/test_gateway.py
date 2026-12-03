import json, os, pathlib, shutil, socket, subprocess, tempfile, time, urllib.request, urllib.error, sys
assert os.getuid()!=0, 'Run test as an ordinary user'
GATEWAY = pathlib.Path(sys.argv[1]).resolve()
results=[]
def check(name,condition):
 assert condition,name
 results.append(name);print('PASS',name,flush=True)
with tempfile.TemporaryDirectory(prefix='labmcp-test-') as tmp:
 base=pathlib.Path(tmp); home=base/'home';home.mkdir(); ws=home/'workspace';ws.mkdir(); outside=base/'outside.txt';outside.write_text('OUTSIDE');(ws/'hello.txt').write_text('alpha\nbeta\n');(ws/'.env').write_text('SECRET');(ws/'escape').symlink_to(outside);(ws/'nested').mkdir();(ws/'nested'/'child.txt').write_text('alpha');os.link(outside,ws/'hardlink');os.mkfifo(ws/'pipe');
 def run(profile):
  with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
  env=dict(os.environ,HOME=str(home));proc=subprocess.Popen(['node',str(GATEWAY),'--workspace',str(ws),'--profile',profile,'--port',str(port)],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
  url=f'http://127.0.0.1:{port}'
  def request(endpoint='/mcp',data=None,headers={}):
   req=urllib.request.Request(url+endpoint,data=None if data is None else json.dumps(data).encode(),headers={'Content-Type':'application/json','Accept':'application/json, text/event-stream',**headers})
   try:
    with urllib.request.urlopen(req,timeout=10) as r:
     body=r.read();return r.status,json.loads(body) if body else None
   except urllib.error.HTTPError as e:return e.code,json.loads(e.read())
  for _ in range(100):
   try:
    if request('/health')[0]==200:break
   except OSError:time.sleep(.05)
  else:raise RuntimeError('gateway startup failed: '+str(proc.poll()))
  return proc,request
 def rpc(req,method,params={}):
  status,obj=req(data={'jsonrpc':'2.0','id':1,'method':method,'params':params});assert status==200,(status,obj);return obj
 def call(req,name,**a):return rpc(req,'tools/call',{'name':name,'arguments':a})['result']
 def text(r):return r['content'][0]['text']
 def obs(r):return text(r).split('observation_id: ')[1].strip()
 def stop(p):
  p.terminate();p.wait(timeout=5);assert p.returncode==0,(p.returncode,p.stderr.read())
 def f(n):return str(ws/n)
 p,r=run('read-only')
 try:
  check('read-only startup',r('/health')[1]['profile']=='read-only')
  check('MCP initialize and brand',rpc(r,'initialize',{'protocolVersion':'2025-11-25'})['result']['serverInfo']['name']=='LabMCP')
  check('MCP initialized notification',r(data={'jsonrpc':'2.0','method':'notifications/initialized'})[0]==202)
  check('MCP tools/list 11 tools',len(rpc(r,'tools/list')['result']['tools'])==11)
  check('MCP ping',rpc(r,'ping')['result']=={})
  check('Host validation',r('/health',headers={'Host':'evil.example'})[0]==403)
  check('Origin validation',r('/health',headers={'Origin':'https://evil.example'})[0]==403)
  check('GET /mcp rejected',r()[0]==405)
  check('file read','alpha' in text(call(r,'desktop_read_file',path=f('hello.txt'))))
  import base64, struct, zlib
  def chunk(t,d):return struct.pack('!I',len(d))+t+d+struct.pack('!I',zlib.crc32(t+d)&0xffffffff)
  png=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!IIBBBBB',1,1,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(b'\x00\xff\x00\x00'))+chunk(b'IEND',b'')
  (ws/'screen.png').write_bytes(png)
  image=call(r,'desktop_read_image',path=f('screen.png'));check('PNG MCP image payload',image['content'][0]['mimeType']=='image/png' and base64.b64decode(image['content'][0]['data'])==png)
  check('image outside workspace denied',call(r,'desktop_read_image',path=str(outside))['isError'])
  check('image sensitive path denied',call(r,'desktop_read_image',path=f('.env'))['isError'])
  (ws/'bad.png').write_bytes(b'x'*40);check('invalid PNG denied',call(r,'desktop_read_image',path=f('bad.png'))['isError'])
  (ws/'large.png').write_bytes(png+b'x'*(2*1024*1024));check('oversize PNG denied',call(r,'desktop_read_image',path=f('large.png'))['isError'])
  (ws/'linked.png').symlink_to(ws/'screen.png');check('symlink PNG denied',call(r,'desktop_read_image',path=f('linked.png'))['isError'])
  check('metadata',json.loads(text(call(r,'desktop_get_file_info',path=f('hello.txt'))))['isFile'])
  check('outside workspace denied',call(r,'desktop_read_file',path=str(outside))['isError'])
  check('sensitive file denied',call(r,'desktop_read_file',path=f('.env'))['isError'])
  check('symlink escape denied',call(r,'desktop_read_file',path=f('escape'))['isError'])
  check('hardlink denied',call(r,'desktop_read_file',path=f('hardlink'))['isError'])
  check('FIFO denied',call(r,'desktop_read_file',path=f('pipe'))['isError'])
  listing=text(call(r,'desktop_list_directory',path=str(ws),include_hidden=True));check('listing filters secret links and special files',all(x not in listing for x in ['.env','escape','hardlink','pipe']) and 'hello.txt' in listing)
  check('content search',len(json.loads(text(call(r,'desktop_search',path=str(ws),pattern='alpha',search_type='content')))['entries'])==2)
  check('secret content search denied',len(json.loads(text(call(r,'desktop_search',path=str(ws),pattern='SECRET',search_type='content',include_hidden=True)))['entries'])==0)
  check('read-only write denied',call(r,'desktop_write_file',path=f('new.txt'),content='x',mode='rewrite')['isError'])
  check('read-only shell denied',call(r,'desktop_run_command',cwd=str(ws),command='pwd')['isError'])
  check('unknown argument rejected','error' in rpc(r,'tools/call',{'name':'desktop_policy_status','arguments':{'x':1}}))
 finally:stop(p)
 p,r=run('workspace-write')
 try:
  check('write profile startup',r('/health')[1]['profile']=='workspace-write')
  check('create directory',not call(r,'desktop_create_directory',path=f('newdir'))['isError'])
  check('create file',not call(r,'desktop_write_file',path=f('new.txt'),content='first',mode='rewrite')['isError'])
  check('overwrite requires observation',call(r,'desktop_write_file',path=f('new.txt'),content='bad',mode='rewrite')['isError'])
  o=obs(call(r,'desktop_read_file',path=f('new.txt')))
  check('edit with observation',not call(r,'desktop_edit_file',path=f('new.txt'),old_string='first',new_string='second',observation_id=o)['isError'] and (ws/'new.txt').read_text()=='second')
  check('observation reuse denied',call(r,'desktop_write_file',path=f('new.txt'),content='bad',mode='rewrite',observation_id=o)['isError'])
  o=obs(call(r,'desktop_read_file',path=f('new.txt')));(ws/'new.txt').write_text('changed')
  check('stale observation denied',call(r,'desktop_edit_file',path=f('new.txt'),old_string='changed',new_string='bad',observation_id=o)['isError'])
  o=obs(call(r,'desktop_read_file',path=f('new.txt')))
  check('append',not call(r,'desktop_write_file',path=f('new.txt'),content='!',mode='append',observation_id=o)['isError'] and (ws/'new.txt').read_text()=='changed!')
  o=obs(call(r,'desktop_read_file',path=f('new.txt')))
  check('move without overwrite',not call(r,'desktop_move_file',source=f('new.txt'),destination=f('newdir/moved.txt'),source_observation_id=o)['isError'] and not (ws/'new.txt').exists())
  o=obs(call(r,'desktop_read_file',path=f('newdir/moved.txt')))
  check('move to existing path denied',call(r,'desktop_move_file',source=f('newdir/moved.txt'),destination=f('hello.txt'),source_observation_id=o)['isError'])
  check('write outside denied',call(r,'desktop_write_file',path=str(outside),content='bad',mode='rewrite')['isError'])
  check('write sensitive denied',call(r,'desktop_write_file',path=f('.env'),content='bad',mode='rewrite')['isError'])
  check('write profile shell denied',call(r,'desktop_run_command',cwd=str(ws),command='pwd')['isError'])
 finally:stop(p)
 p,r=run('full-control')
 try:
  check('full-control startup',r('/health')[1]['profile']=='full-control')
  t=json.loads(text(call(r,'desktop_run_command',cwd=str(ws),command='pwd; printf labmcp')));check('Bash command cwd/output',t['exit_code']==0 and str(ws) in t['stdout'] and 'labmcp' in t['stdout'])
  t=json.loads(text(call(r,'desktop_run_command',cwd=str(ws),command='exit 7')));check('Bash nonzero exit',t['exit_code']==7)
  t=json.loads(text(call(r,'desktop_run_command',cwd=str(ws),command='sleep 15',timeout_ms=500)));check('Bash timeout',t['timed_out'])
  check('Bash outside cwd denied',call(r,'desktop_run_command',cwd=str(base),command='pwd')['isError'])
 finally:stop(p)
 audit=home/'.local/state/labmcp/audit.jsonl'; records=[json.loads(x) for x in audit.read_text().splitlines()];check('audit allow and deny records',{'allow','deny'}<=set(x.get('outcome') for x in records));check('audit excludes content/commands','SECRET' not in audit.read_text() and 'printf labmcp' not in audit.read_text());check('outside source unchanged',outside.read_text()=='OUTSIDE')
print(f'RESULT {len(results)} passed, 0 failed')
