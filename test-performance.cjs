const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),zlib=require('node:zlib');
const home=fs.readFileSync('index.html','utf8');
assert.equal(home,fs.readFileSync('zukunft-trading.html','utf8'),'Homepage aliases must stay in sync');
let compressed=0;
for(const name of ['index.html','home.js','request.js','hero-static.svg'])compressed+=zlib.gzipSync(fs.readFileSync(name)).length;
compressed+=fs.statSync('zukunft-mascot-idle.webp').size;
assert.ok(compressed<100*1024,'Initial homepage asset budget exceeded: '+compressed);
assert.ok(!/https:\/\/unpkg|data-lucide=/.test(home),'Icons must not download the full icon library');
assert.ok(!/fonts.googleapis.com|@import/.test(fs.readFileSync('customer.css','utf8')),'Fonts must not chain through third-party CSS');
assert.ok(!fs.readFileSync('customer.css','utf8').includes('display=swap'),'No residue from external font imports');
for(const name of fs.readdirSync('.').filter(n=>n.endsWith('.webp')))assert.ok(fs.statSync(name).size<35*1024,name+' exceeds mascot budget');
assert.ok(!home.includes('<canvas'),'Marketing artwork must not require a continuously drawn canvas');
assert.ok(!fs.readFileSync('account.html','utf8').includes('requestAnimationFrame'),'Account form needs no continuous canvas work');
async function requestTests(){
  let fetches=0,aborted=false;const timers=new Map();let id=0;
  const context={AbortController,fetch:async()=>{fetches++;return {ok:true,json:async()=>({ok:true})};},setTimeout:fn=>{timers.set(++id,fn);return id;},clearTimeout:id=>timers.delete(id)};
  vm.createContext(context);vm.runInContext(fs.readFileSync('request.js','utf8'),context);
  assert.equal((await context.ZukunftRequest('/test')).ok,true);assert.equal(timers.size,0,'Completed requests must clear timers');
  context.fetch=async()=>{fetches++;return {ok:false,status:401,json:async()=>({error:'Expired'})};};
  await assert.rejects(context.ZukunftRequest('/test',{method:'POST'}),e=>e.status===401);assert.equal(fetches,2,'Failed POST must not retry automatically');
  context.fetch=async(url,options)=>new Promise((resolve,reject)=>options.signal.addEventListener('abort',()=>{aborted=true;reject(Object.assign(new Error(),{name:'AbortError'}));}));
  const hanging=context.ZukunftRequest('/test',{}, {timeout:20});[...timers.values()][0]();
  await assert.rejects(hanging,/too long/);assert.equal(aborted,true);assert.equal(timers.size,0);
  console.log('PASS: '+Math.round(compressed/1024)+' KiB homepage budget; static artwork, local fonts, request deadlines and no duplicate POST retries.');
}
requestTests().catch(error=>{console.error(error);process.exitCode=1;});
