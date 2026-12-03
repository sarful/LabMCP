// Optional regeneration with an externally installed TypeScript compiler.
const fs=require('node:fs'),path=require('node:path');
const ts=require('typescript');
const src=path.join(__dirname,'core'),dst=path.join(__dirname,'runtime','core');
fs.mkdirSync(dst,{recursive:true});
for(const f of fs.readdirSync(src).filter(f=>f.endsWith('.ts'))){
 const r=ts.transpileModule(fs.readFileSync(path.join(src,f),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ES2022},reportDiagnostics:true});
 if(r.diagnostics?.length)throw Error(JSON.stringify(r.diagnostics));
 fs.writeFileSync(path.join(dst,f.replace(/\.ts$/,'.js')),r.outputText);
}
fs.copyFileSync(path.join(__dirname,'gateway.mjs'),path.join(__dirname,'runtime','gateway.mjs'));
