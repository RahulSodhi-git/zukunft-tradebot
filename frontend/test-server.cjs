// Local, read-only static preview for performance measurements. No exchange operations.
const http=require('node:http'),fs=require('node:fs'),path=require('node:path'),zlib=require('node:zlib');
const types={'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8','.json':'application/json','.svg':'image/svg+xml','.webp':'image/webp','.png':'image/png','.woff2':'font/woff2'};
http.createServer((req,res)=>{
  const url=new URL(req.url,'http://127.0.0.1');
  let name=decodeURIComponent(url.pathname).replace(/^\//,'')||'index.html';
  if(!path.extname(name))name+='.html';
  const file=path.resolve(__dirname,name),type=types[path.extname(name)];
  if(!file.startsWith(__dirname+path.sep)||!type||!fs.existsSync(file)){res.writeHead(404);res.end();return;}
  const body=fs.readFileSync(file),gzip=/gzip/.test(req.headers['accept-encoding']||'')&&/html|javascript|css|json/.test(type);
  res.writeHead(200,{'Content-Type':type,...(gzip?{'Content-Encoding':'gzip'}:{})});
  res.end(gzip?zlib.gzipSync(body):body);
}).listen(5092,'127.0.0.1',()=>console.log('Read-only preview at http://127.0.0.1:5092'));
