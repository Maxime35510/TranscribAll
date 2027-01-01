const {chromium}=require('playwright-core'), fs=require('fs'), http=require('http'), path=require('path');
const dir=path.resolve('_site');
const server=http.createServer((req,res)=>{
 const file=req.url.split('?')[0].slice('/TranscribAll/'.length)||'index.html';
 const p=path.resolve(dir,file);
 if(!req.url.startsWith('/TranscribAll/')||!p.startsWith(path.resolve(dir)+path.sep)||!fs.existsSync(p)||!fs.statSync(p).isFile()){res.writeHead(404).end();return}
 res.setHeader('Content-Type',({html:'text/html; charset=utf-8',js:'application/javascript',css:'text/css',png:'image/png',svg:'image/svg+xml',mjs:'application/javascript',wasm:'application/wasm+xml',txt:'text/plain'})[file.split('.').pop()]||'application/octet-stream');
 if(file.endsWith('.wasm')) res.setHeader('Content-Type','application/wasm');
 fs.createReadStream(p).pipe(res)
});
module.exports=async run=>{
 const browser=await chromium.launch({channel:'msedge'});
 try{await new Promise(r=>server.listen(0,'127.0.0.1',r));await run(browser,'http://127.0.0.1:'+server.address().port+'/TranscribAll/')}
 finally{await browser.close();server.close()}
}
