// LabMCP Linux preview; see UPSTREAM.md for derived code attribution.
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { mkdir, realpath, stat, lstat, readdir, readFile, writeFile, link, unlink, open } from 'node:fs/promises';
import { constants as FS } from 'node:fs';
import { spawn } from 'node:child_process';
import { DesktopPolicy, PolicyDeniedError } from './core/desktop-policy.js';
import { ObservationStore } from './core/observation-store.js';
import { AuditLogger } from './core/audit.js';
import { readNativeTextFile, getNativeFileInfo, writeNativeFile, editNativeTextFile, createNativeDirectory } from './core/native-file-backend.js';
const VERSION='0.5.0';
const MAX_FILE=5*1024*1024, MAX_RESPONSE=256*1024;
const SUPPORTED=['2025-11-25','2025-06-18','2025-03-26'];
const fail=(message)=>{throw new PolicyDeniedError(message);};
const ok=(value)=>({text:typeof value==='string'?value:JSON.stringify(value,null,2),isError:false});
function args(argv) {
 const result={workspace:path.join(os.homedir(),'LabMCP-Workspace'),profile:'read-only',port:8765};
 for(let i=0;i<argv.length;i++){
  const k=argv[i]; if(k==='--help'){console.log('LabMCP Ubuntu Preview\nlabmcp start [--workspace /absolute/path] [--profile read-only|workspace-write|full-control] [--port 8765]\nFull-control permits arbitrary Bash commands as your Linux user; it is NOT a sandbox.');process.exit(0);}
  if(!['--workspace','--profile','--port'].includes(k)||i+1===argv.length)throw Error('Unknown or incomplete option: '+k);
  result[k.slice(2)]=argv[++i];
 }
 result.port=Number(result.port);
 if(!Number.isInteger(result.port)||result.port<1024||result.port>65535)throw Error('Port must be 1024–65535.');
 if(!['read-only','workspace-write','full-control'].includes(result.profile))throw Error('Invalid profile. Fully unlocked is not available.');
 if(!path.isAbsolute(result.workspace))throw Error('Workspace must be absolute.');
 return result;
}
if(process.platform!=='linux')throw Error('LabMCP Linux preview requires Linux.');
if(process.getuid?.()===0)throw Error('Do not run LabMCP as root.');
process.umask(0o077);
const opt=args(process.argv.slice(2));
const defaultWorkspace=path.join(os.homedir(),'LabMCP-Workspace');
if(opt.workspace===defaultWorkspace)await mkdir(defaultWorkspace,{recursive:true,mode:0o700});
const workspace=await realpath(opt.workspace);
const home=await realpath(os.homedir());
const state=path.join(home,'.local','state','labmcp');
const within=(root,child)=>{const r=path.relative(root,child);return r===''||(!r.startsWith('..'+path.sep)&&r!=='..'&&!path.isAbsolute(r));};
if(within(workspace,home)||within(workspace,state)||within(state,workspace))throw Error('Select a dedicated project directory, not the home, root or LabMCP state directory.');
await mkdir(state,{recursive:true,mode:0o700});
const stateStat=await lstat(state);
if(!stateStat.isDirectory()||stateStat.isSymbolicLink()||stateStat.uid!==process.getuid()||(stateStat.mode&0o077)!==0)throw Error('LabMCP state directory must be a private, user-owned directory (0700).');
const policy=await DesktopPolicy.create({profile:opt.profile,allowedRoots:[workspace],allowSensitivePaths:false});
const observations=new ObservationStore(MAX_FILE,1024,path.join(state,'file-locks'));
const audit=new AuditLogger(path.join(state,'audit.jsonl'));await audit.init();
const schema=(properties={},required=[])=>({type:'object',properties,required,additionalProperties:false});
const string=(maxLength=4096,minLength=1)=>({type:'string',minLength,maxLength});
const integer=(minimum,maximum)=>({type:'integer',minimum,maximum});
const enumOf=(...values)=>({type:'string',enum:values});
const bool={type:'boolean'}; const p=string(); const obs=string(64);
const tools=new Map();
function register(name,description,inputSchema,risk,fn){tools.set(name,{definition:{name,description,inputSchema,annotations:{readOnlyHint:risk==='read',destructiveHint:risk!=='read',openWorldHint:risk==='process'}},risk,fn});}
function validate(s,v){if(!v||typeof v!=='object'||Array.isArray(v))throw Error('Arguments must be an object.');for(const k of s.required)if(!Object.hasOwn(v,k))throw Error('Missing argument: '+k);for(const [k,x] of Object.entries(v)){const spec=s.properties[k];if(!Object.hasOwn(s.properties,k))throw Error('Unknown argument: '+k);if(spec.type==='string'&&(typeof x!=='string'||x.length<(spec.minLength??0)||x.length>(spec.maxLength??Infinity)||spec.enum&&!spec.enum.includes(x)))throw Error('Invalid argument: '+k);if(spec.type==='integer'&&(!Number.isInteger(x)||x<spec.minimum||x>spec.maximum))throw Error('Invalid argument: '+k);if(spec.type==='boolean'&&typeof x!=='boolean')throw Error('Invalid argument: '+k);}}
async function regular(file){const st=await lstat(file);if(!st.isFile()||st.isSymbolicLink()||st.nlink!==1||st.size>MAX_FILE)fail('Only regular, single-link files up to 5 MiB are supported.');return st;}
async function readPath(raw){const f=await policy.resolveReadPath(raw);if(within(state,f))fail('Private state denied.');return f;}
async function filePath(raw){const f=await readPath(raw);await regular(f);return f;}
async function writePath(raw){const f=await policy.resolveWritePath(raw);if(within(state,f))fail('Private state denied.');try{await regular(f);}catch(e){if(e.code!=='ENOENT')throw e;}return f;}
async function walk(raw,depth,includeHidden,visitor){const dir=await readPath(raw);if(!(await stat(dir)).isDirectory())fail('Expected a directory.');let count=0;const deadline=Date.now()+5000;let stopped=false;
 async function rec(base,level){if(stopped)return;const handle=await import('node:fs/promises').then(m=>m.opendir(base));for await(const ent of handle){if(++count>10000||Date.now()>deadline){stopped=true;break;}if(ent.isSymbolicLink()||(!includeHidden&&ent.name.startsWith('.')))continue;const f=path.join(base,ent.name);let safe;try{safe=await readPath(f);}catch(e){continue;}if(safe!==f)continue;let st;try{st=await lstat(safe);}catch{continue;}if(!st.isDirectory()&&(!st.isFile()||st.nlink!==1))continue;if(await visitor(safe,st,level)===false){stopped=true;break;}if(st.isDirectory()&&level<depth)await rec(safe,level+1);if(stopped)break;}}
 await rec(dir,1);return stopped;}
register('desktop_policy_status','Show LabMCP version, Linux profile, workspace and capabilities.',schema(),'read',async()=>ok({...policy.info(),computerUseEnabled:false,server:'LabMCP',version:VERSION,platform:process.platform,architecture:process.arch,terminalSandbox:false,toolCount:tools.size}));
register('desktop_read_file','Read UTF-8 text in the workspace. Returns a fresh observation_id required for edits.',schema({path:p,offset:integer(-100000,100000),length:integer(1,5000)},['path']),'read',async a=>{const f=await filePath(a.path);const before=await observations.capture(f);const result=await readNativeTextFile(f,a.offset??0,a.length??1000);if(!result)fail('Binary or document formats are unsupported in this preview.');if(Buffer.byteLength(result.text)>MAX_RESPONSE)fail('Response too large; request fewer lines.');const issued=await observations.recordIfUnchanged(f,before);return ok(result.text+'\n\nLabMCP observation_id: '+issued.observationId);});
// Bounded PNG transfer; preserve the existing policy and do not expose arbitrary binary files.
register('desktop_read_image','Read a PNG screenshot inside the authorized workspace (up to 2 MiB, 16 megapixels). Returns MCP image content. No external paths.',schema({path:p},['path']),'read',async a=>{
 const f=await filePath(a.path);
 if(path.resolve(a.path)!==f)fail('Symlink image paths are not supported.');
 if(path.extname(f).toLowerCase()!=='.png')fail('Only PNG images are supported.');
 const h=await open(f,FS.O_RDONLY|FS.O_NOFOLLOW|FS.O_NONBLOCK);
 try {
  const before=await h.stat();const limit=2*1024*1024;
  if(!before.isFile()||before.nlink!==1||before.size<33||before.size>limit)fail('PNG must be a regular single-link file, 33 bytes to 2 MiB.');
  // Check the actual opened file still matches the allowed path, including ancestor changes.
  const opened=await realpath(`/proc/self/fd/${h.fd}`);
  if(opened!==f||await readPath(a.path)!==f)fail('Image path changed; retry.');
  const bytes=Buffer.alloc(before.size);let pos=0;
  while(pos<bytes.length){const {bytesRead}=await h.read(bytes,pos,bytes.length-pos,pos);if(!bytesRead)fail('Image changed; retry.');pos+=bytesRead;}
  const after=await h.stat();if(after.size!==before.size||after.mtimeMs!==before.mtimeMs||after.ctimeMs!==before.ctimeMs)fail('Image changed; retry.');
  const sig=Buffer.from([137,80,78,71,13,10,26,10]);
  if(!bytes.subarray(0,8).equals(sig)||bytes.readUInt32BE(8)!==13||bytes.toString('ascii',12,16)!=='IHDR')fail('Invalid PNG header.');
  const width=bytes.readUInt32BE(16),height=bytes.readUInt32BE(20);
  if(!width||!height||width>8192||height>8192||width*height>16000000)fail('PNG dimensions exceed limit.');
  return {image:{type:'image',mimeType:'image/png',data:bytes.toString('base64')},isError:false};
 } finally {await h.close();}
});
register('desktop_list_directory','List permitted files and directories, excluding sensitive paths and symlinks.',schema({path:p,depth:integer(1,5),include_hidden:bool},['path']),'read',async a=>{const entries=[];const truncated=await walk(a.path,a.depth??2,a.include_hidden??false,(f,s)=>{entries.push({path:f,type:s.isDirectory()?'directory':'file'});return entries.length<500;});return ok({entries,truncated});});
register('desktop_get_file_info','Get metadata for a permitted regular file or directory.',schema({path:p},['path']),'read',async a=>{const f=await readPath(a.path),s=await lstat(f);if(!s.isDirectory())await regular(f);return getNativeFileInfo(f);});
register('desktop_search','Bounded literal filename or UTF-8 content search, excluding sensitive paths and symlinks.',schema({path:p,pattern:string(500),search_type:enumOf('files','content'),ignore_case:bool,include_hidden:bool,max_results:integer(1,100)},['path','pattern']),'read',async a=>{const norm=x=>a.ignore_case===false?x:x.toLowerCase();const needle=norm(a.pattern);const entries=[];const truncated=await walk(a.path,20,a.include_hidden??false,async(f,s)=>{if(!s.isFile())return;if((a.search_type??'files')==='files'){if(norm(path.basename(f)).includes(needle))entries.push({file:f});}else if(s.size<=256*1024){const bytes=await readFile(f);if(!bytes.includes(0)){const lines=bytes.toString('utf8').split(/\r?\n/);for(let i=0;i<lines.length;i++)if(norm(lines[i]).includes(needle)){entries.push({file:f,line:i+1,match:lines[i].slice(0,1000)});if(entries.length>=(a.max_results??50))break;}}}return entries.length<(a.max_results??50);});return ok({entries,truncated});});
register('desktop_create_directory','Create a directory inside the workspace (Write or Full profile). Parent must exist.',schema({path:p},['path']),'write',async a=>{const f=await policy.resolveWritePath(a.path);if(within(state,f))fail('Private state denied.');try{const s=await lstat(f);if(!s.isDirectory()||s.isSymbolicLink())fail('Destination is not a directory.');return ok('Directory exists: '+f);}catch(e){if(e.code!=='ENOENT')throw e;}return createNativeDirectory(f);});
register('desktop_write_file','Create or update UTF-8 text. Existing files require a fresh observation_id. New files never overwrite an existing path.',schema({path:p,content:string(1024*1024,0),mode:enumOf('rewrite','append'),observation_id:obs},['path','content','mode']),'write',async a=>{const f=await writePath(a.path);return observations.withWriteMutation(f,a.observation_id,async()=>{await writePath(a.path);if(!a.observation_id){await writeFile(f,a.content,{encoding:'utf8',flag:'wx',mode:0o600});return ok('Created '+f);}const s=await regular(f);if(a.mode==='append'&&s.size+Buffer.byteLength(a.content)>MAX_FILE)fail('File size limit exceeded.');return writeNativeFile(f,a.content,a.mode);});});
register('desktop_edit_file','Replace exact text in a UTF-8 file, using a fresh observation_id.',schema({path:p,old_string:string(128*1024),new_string:string(128*1024,0),expected_replacements:integer(1,100),observation_id:obs},['path','old_string','new_string','observation_id']),'write',async a=>{policy.assertCanWrite();const f=await filePath(a.path);return observations.withObservedMutation(f,a.observation_id,async()=>{await regular(f);const before=await readFile(f);if(before.includes(0))fail('Binary edit denied.');const estimated=before.length+(Buffer.byteLength(a.new_string)-Buffer.byteLength(a.old_string))*(a.expected_replacements??1);if(estimated>MAX_FILE)fail('File size limit exceeded.');return editNativeTextFile(f,a.old_string,a.new_string,a.expected_replacements??1);});});
register('desktop_move_file','Move an observed regular file to a new path on the same filesystem without overwriting.',schema({source:p,destination:p,source_observation_id:obs},['source','destination','source_observation_id']),'write',async a=>{policy.assertCanWrite();const src=await filePath(a.source);const dst=await policy.resolveNewWritePath(a.destination);if(within(state,dst))fail('Private state denied.');return observations.withMoveMutation(src,a.source_observation_id,dst,async()=>{await regular(src);await link(src,dst);try{await unlink(src);}catch(e){await unlink(dst).catch(()=>{});throw e;}return ok('Moved '+src+' -> '+dst);});});
let activeChild=null;
function stopGroup(child){if(child?.pid)try{process.kill(-child.pid,'SIGKILL');}catch(e){if(e.code!=='ESRCH')console.error('LabMCP process cleanup failed:',e.code);}}
register('desktop_run_command','Run one bounded Bash command in an allowed project directory. Full Control only; commands have normal Linux user permissions, NOT a sandbox. No persistent server sessions.',schema({command:string(32768),cwd:p,timeout_ms:integer(500,30000)},['command','cwd']),'process',async a=>{if(opt.profile!=='full-control')fail('Restart locally with --profile full-control to enable terminal commands.');const cwd=await readPath(a.cwd);if(!(await stat(cwd)).isDirectory())fail('cwd must be a directory.');if(activeChild)fail('Another command is running.');return new Promise((resolve,reject)=>{const env={PATH:process.env.PATH??'/usr/bin:/bin',HOME:home,LANG:process.env.LANG??'C.UTF-8',TERM:'dumb',CI:'true'};const child=spawn('/bin/bash',['--noprofile','--norc','-c',a.command],{cwd,env,detached:true,stdio:['ignore','pipe','pipe']});activeChild=child;let out='',err='',truncated=false,timedOut=false;const limit=128*1024;function capture(which,buf){let s=which==='stdout'?out:err;const next=s+buf.toString('utf8');if(next.length>limit)truncated=true;s=next.slice(0,limit);if(which==='stdout')out=s;else err=s;}child.stdout.on('data',b=>capture('stdout',b));child.stderr.on('data',b=>capture('stderr',b));let drainTimer;const timer=setTimeout(()=>{timedOut=true;stopGroup(child);drainTimer=setTimeout(()=>{child.stdout.destroy();child.stderr.destroy();},1000);},a.timeout_ms??10000);child.once('error',e=>{clearTimeout(timer);clearTimeout(drainTimer);activeChild=null;reject(e);});child.once('exit',()=>{stopGroup(child);});child.once('close',(code,signal)=>{clearTimeout(timer);clearTimeout(drainTimer);activeChild=null;resolve(ok({exit_code:code,signal,timed_out:timedOut,truncated,stdout:out,stderr:err}));});});});
async function invoke(name,a){const tool=tools.get(name);if(!tool)throw Error('Unknown tool: '+name);validate(tool.definition.inputSchema,a);const op=await audit.begin(name,tool.risk,opt.profile,undefined);try{const r=await tool.fn(a);await audit.finish(op,r.isError?'fail':'allow');return {content:[r.image??{type:'text',text:r.text}],isError:r.isError};}catch(e){await audit.finish(op,e instanceof PolicyDeniedError?'deny':'fail',e);return {content:[{type:'text',text:e.message}],isError:true};}}
function send(res,status,body){const data=body===undefined?'':JSON.stringify(body);res.writeHead(status,{'Content-Type':'application/json','Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Content-Length':Buffer.byteLength(data)});res.end(data);}
const error=(id,code,message)=>({jsonrpc:'2.0',id,error:{code,message}});
let inFlight=0;
const server=http.createServer(async(req,res)=>{const allowedHosts=new Set([`127.0.0.1:${opt.port}`,`localhost:${opt.port}`,'127.0.0.1','localhost']);if(!allowedHosts.has(req.headers.host)||req.headers.origin&&!([`http://127.0.0.1:${opt.port}`,`http://localhost:${opt.port}`].includes(req.headers.origin))){send(res,403,{error:'Host or Origin denied'});return;}if(req.url==='/health'&&req.method==='GET'){send(res,200,{name:'LabMCP',version:VERSION,profile:opt.profile,workspace,tools:tools.size,status:'ok'});return;}if(req.url!=='/mcp'){send(res,404,{error:'Not found'});return;}if(req.method!=='POST'){res.setHeader('Allow','POST');send(res,405,{error:'POST only; no SSE stream'});return;}if(!String(req.headers['content-type']??'').toLowerCase().startsWith('application/json')){send(res,415,{error:'Expected application/json'});return;}if(inFlight>=8){send(res,429,{error:'Busy'});return;}inFlight++;let id=null;try{const chunks=[];let size=0;for await(const c of req){size+=c.length;if(size>2*1024*1024){send(res,413,{error:'Request too large'});return;}chunks.push(c);}let q;try{q=JSON.parse(Buffer.concat(chunks).toString('utf8'));}catch{send(res,400,error(null,-32700,'Parse error'));return;}if(!q||Array.isArray(q)||q.jsonrpc!=='2.0'||typeof q.method!=='string'){send(res,400,error(null,-32600,'Invalid request'));return;}id=q.id??null;if(q.id===undefined){send(res,202);return;}if(typeof id!=='number'&&typeof id!=='string'&&id!==null){send(res,400,error(null,-32600,'Invalid id'));return;}const ver=req.headers['mcp-protocol-version'];if(ver&&!SUPPORTED.includes(ver)&&q.method!=='initialize'){send(res,400,error(id,-32022,'Unsupported protocol version; use 2025-11-25'));return;}let result;switch(q.method){case 'initialize':result={protocolVersion:SUPPORTED.includes(q.params?.protocolVersion)?q.params.protocolVersion:SUPPORTED[0],capabilities:{tools:{listChanged:false}},serverInfo:{name:'LabMCP',version:VERSION},instructions:'Use absolute workspace paths. Read-only by default. Existing file mutations require a fresh observation ID.'};break;case 'ping':result={};break;case 'tools/list':result={tools:[...tools.values()].map(t=>t.definition)};break;case 'tools/call':try{result=await invoke(q.params?.name,q.params?.arguments??{});}catch(e){send(res,200,error(id,-32602,e.message));return;}break;default:send(res,200,error(id,q.method==='server/discover'?-32022:-32601,'Method not supported'));return;}send(res,200,{jsonrpc:'2.0',id,result});}catch(e){if(!res.headersSent)send(res,500,error(id,-32603,'Internal server error'));}finally{inFlight--;}});
server.requestTimeout=15000;server.headersTimeout=10000;server.listen(opt.port,'127.0.0.1',()=>{console.log(`LabMCP ${VERSION} | ${opt.profile}\nWorkspace: ${workspace}\nMCP: http://127.0.0.1:${opt.port}/mcp\nAudit: ${state}/audit.jsonl`);if(opt.profile==='full-control')console.warn('WARNING: Bash commands are not sandboxed. Use only with a trusted MCP client.');});
server.on('error',e=>{console.error('LabMCP startup failed:',e.message);process.exitCode=1;});
for(const sig of ['SIGINT','SIGTERM'])process.once(sig,()=>{stopGroup(activeChild);server.close(()=>process.exit(0));setTimeout(()=>process.exit(1),3000).unref();});
