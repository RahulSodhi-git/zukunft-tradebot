const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const market=require('./markets.js');
const snapshot=JSON.parse(fs.readFileSync('market-universe.json'));
assert.ok(snapshot.markets.length>100,'The full market universe must not be reduced to a short demo list');
assert.ok(snapshot.markets.every(market.validMarket));
assert.equal(new Set(snapshot.markets.map(m=>m.symbol)).size,snapshot.markets.length);
const valid={status:'TRADING',contractType:'PERPETUAL',quoteAsset:'USDT',underlyingType:'COIN'};
assert.equal(market.cryptoMarket(valid),true);
for(const change of [{status:'SETTLING'},{contractType:'CURRENT_QUARTER'},{quoteAsset:'USDC'},{underlyingType:'EQUITY'},{underlyingType:'COMMODITY'}])assert.equal(market.cryptoMarket({...valid,...change}),false);
for(const t of [{s:'BTCUSDT',c:'0',o:'1'},{s:'BTCUSDT',c:'Infinity',o:'1'},{s:{},c:'1',o:'2'},{s:'BTCUSD',c:'1',o:'2'},{s:'BTCUSDT',c:'2',o:'1',st:2}])assert.equal(market.quote(t),null);
assert.equal(market.quote({s:'BTCUSDT',c:'110',o:'100',st:1}).change.toFixed(2),'10.00');
assert.notEqual(market.price(.00000000001),'0');
for(let i=1;i<=10000;i++){const q=market.quote({s:'BTCUSDT',c:String(i),o:'100'});assert.ok(Number.isFinite(q.change));}
function hero(reduced=false){
  const frames=new Map(),events={},observers=[];let id=0,draws=0;
  const gradient={addColorStop(){}};
  const context=new Proxy({}, {get(target,key){if(key==='clearRect')return ()=>draws++;if(key.startsWith('create'))return ()=>gradient;return target[key]||(()=>{});},set(target,key,value){target[key]=value;return true;}});
  const cv={clientWidth:1365,clientHeight:720,dataset:{},getContext:()=>context};
  const document={hidden:false,documentElement:{classList:{add(){}}},getElementById:id=>id==='stage'?cv:{},createElement:()=>({getContext:()=>context}),addEventListener:(type,fn)=>events[type]=fn};
  const motion={matches:reduced,addEventListener:(type,fn)=>events.motion=fn};
  const window={addEventListener:(type,fn)=>events[type]=fn,IntersectionObserver:true};
  vm.runInNewContext(fs.readFileSync('hero.js','utf8'),{document,window,navigator:{},innerWidth:1365,innerHeight:720,matchMedia:()=>motion,IntersectionObserver:class{constructor(fn){observers.push(fn);}observe(){}},requestAnimationFrame:fn=>{frames.set(++id,fn);return id;},cancelAnimationFrame:id=>frames.delete(id),setTimeout,clearTimeout});
  return {frames,events,observers,document,cv,tick(t){const current=[...frames.values()];frames.clear();current.forEach(fn=>fn(t));},get draws(){return draws;}};
}
const moving=hero();for(let t=0;t<1000;t+=10)moving.tick(t);
assert.ok(moving.draws>=20&&moving.draws<=31,'The restored hero must move while respecting the frame budget');
assert.equal(moving.cv.dataset.motion,'playing');
moving.observers[0]([{isIntersecting:true,intersectionRatio:0}]);assert.equal(moving.frames.size,0,'Animation stops even when the hero only touches the viewport edge');
moving.observers[0]([{isIntersecting:true,intersectionRatio:1}]);assert.equal(moving.frames.size,1);
moving.document.hidden=true;moving.events.visibilitychange();assert.equal(moving.frames.size,0,'Hidden tab animation stops');
moving.document.hidden=false;moving.events.visibilitychange();moving.events.visibilitychange();assert.equal(moving.frames.size,1,'Resume cannot multiply frame loops');
const reduced=hero(true);reduced.tick(10);assert.equal(reduced.frames.size,0,'Reduced motion draws only once');
assert.equal(reduced.cv.dataset.motion,'reduced');
console.log('PASS: moving hero, frame cap, offscreen/hidden pause, reduced motion; '+snapshot.markets.length+' market names, contract filtering and 10,000 quote updates.');
