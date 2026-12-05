/* One public market stream for all crypto contracts. No account keys or order endpoints. */
(function(){
  'use strict';
  function cryptoMarket(s){return s&&s.status==='TRADING'&&s.contractType==='PERPETUAL'&&s.quoteAsset==='USDT'&&['COIN','PREMARKET'].includes(s.underlyingType);}
  function validMarket(s){return s&&typeof s.symbol==='string'&&typeof s.base==='string'&&/^[\p{L}\p{N}\p{M}._-]{1,40}USDT$/u.test(s.symbol)&&/^[\p{L}\p{N}\p{M}._-]{1,40}$/u.test(s.base);}
  function quote(t){
    if(!t||Number(t.st)===2||typeof t.s!=='string'||!t.s.endsWith('USDT'))return null;
    var close=Number(t.c),open=Number(t.o);
    if(!Number.isFinite(close)||!Number.isFinite(open)||close<=0||open<=0)return null;
    var change=(close/open-1)*100;
    return Number.isFinite(change)?{symbol:t.s,price:close,change:change}:null;
  }
  function price(n){return n.toLocaleString('en-US',n<1?{maximumSignificantDigits:6}:{minimumFractionDigits:2,maximumFractionDigits:n<100?4:2});}
  if(typeof module!=='undefined'&&module.exports){module.exports={cryptoMarket,validMarket,quote,price};return;}
  var section=document.getElementById('markets');if(!section)return;
  var track=document.getElementById('marketTrack'),viewport=document.getElementById('marketViewport');
  var status=document.getElementById('marketStatus'),count=document.getElementById('marketCount');
  var pause=document.getElementById('marketPause'),retry=document.getElementById('marketRetry');
  var dialog=document.getElementById('marketDialog'),search=document.getElementById('marketSearch'),list=document.getElementById('marketList');
  var motion=matchMedia('(prefers-reduced-motion: reduce)'),markets=[],allow=new Set(),quotes=new Map(),nodes=[];
  var socket=null,reconnectTimer=0,watchdog=0,closeTimer=0,renderTimer=0,resizeTimer=0,metadataTimer=0,searchTimer=0;
  var frameId=0,lastFrame=0,lastPaint=0,offset=0,cursor=0,width=190,inView=false,userPaused=false,hover=false,attempts=0,lastMessage=0,connectedAt=0,loaded=false,loadPromise=null,metadataChecked=false;
  var major=['BTCUSDT','ETHUSDT','SOLUSDT','BNBUSDT','XRPUSDT','DOGEUSDT','ADAUSDT','LINKUSDT','AVAXUSDT','SUIUSDT'];
  function active(){return !document.hidden&&(inView||dialog.open);}
  function setStatus(label,state){status.textContent=label;section.dataset.feed=state||'waiting';}
  function text(el,value){if(el.textContent!==value)el.textContent=value;}
  function makeCard(){
    var el=document.createElement('div');el.className='market-coin';
    el.innerHTML='<span class="coin-monogram" aria-hidden="true"></span><span class="coin-pair"><b class="coin-name"></b><small>/ USDT</small></span><span class="coin-quote"><b class="coin-price">—</b><small class="coin-change">Waiting for price</small></span>';
    el.parts={badge:el.querySelector('.coin-monogram'),name:el.querySelector('.coin-name'),price:el.querySelector('.coin-price'),change:el.querySelector('.coin-change')};return el;
  }
  function updateCard(el,market){
    if(!market)return;el.symbol=market.symbol;text(el.parts.name,market.base);
    text(el.parts.badge,market.base.replace(/^\d+/,'').slice(0,2));
    var hue=market.symbol.split('').reduce(function(n,c){return n+c.charCodeAt(0)*17;},0)%360;
    el.parts.badge.style.setProperty('--coin-hue',hue);
    paintQuote(el);
  }
  function paintQuote(el){
    var q=quotes.get(el.symbol);
    text(el.parts.price,q?price(q.price):'—');text(el.parts.change,q?(q.change>=0?'+':'')+q.change.toFixed(2)+'%':'Awaiting quote');
    el.parts.change.className='coin-change'+(q?(q.change>=0?' up':' down'):'');
  }
  function paintQuotes(){renderTimer=0;if(!active())return;nodes.forEach(paintQuote);}
  function stopFrames(){if(frameId)cancelAnimationFrame(frameId);frameId=0;lastFrame=0;}
  function animate(){if(!frameId&&inView&&!document.hidden&&!motion.matches&&!userPaused&&!hover&&!dialog.open&&markets.length)frameId=requestAnimationFrame(frame);}
  function frame(t){
    frameId=0;if(!inView||document.hidden||motion.matches||userPaused||hover||dialog.open)return;
    if(lastPaint&&t-lastPaint<1000/30){animate();return;}
    var dt=Math.min(80,lastFrame?t-lastFrame:0);lastFrame=t;lastPaint=t;offset+=dt*.042;
    if(offset>=0){offset-=width;var item=track.lastElementChild;track.prepend(item);updateCard(item,markets[cursor++%markets.length]);}
    track.style.transform='translate3d('+offset.toFixed(2)+'px,0,0)';animate();
  }
  function buildTrack(){
    if(!markets.length)return;stopFrames();width=innerWidth<700?192:224;
    track.style.setProperty('--coin-width',width+'px');track.replaceChildren();nodes=[];
    var n=Math.ceil(viewport.clientWidth/width)+2;
    for(var i=0;i<n;i++){var el=makeCard();updateCard(el,markets[(i?i-1:markets.length-1)%markets.length]);track.appendChild(el);nodes.push(el);}
    offset=-width;cursor=n-1;track.style.transform='translate3d('+offset+'px,0,0)';animate();
  }
  function setMarkets(rows){
    var seen=new Set();markets=rows.filter(function(m){if(!validMarket(m)||seen.has(m.symbol))return false;seen.add(m.symbol);return true;}).slice(0,5000);
    markets.sort(function(a,b){var x=major.indexOf(a.symbol),y=major.indexOf(b.symbol);return (x<0?100:x)-(y<0?100:y)||a.base.localeCompare(b.base);});
    allow=new Set(markets.map(function(m){return m.symbol;}));text(count,markets.length+' markets');document.getElementById('marketAll').disabled=!markets.length;buildTrack();if(dialog.open)renderList();
  }
  function readCache(){try{var c=JSON.parse(localStorage.getItem('zt.public-markets.v1')||'null');return c&&Array.isArray(c.markets)&&Date.now()-c.checkedAt<21600000?c:null;}catch(error){return null;}}
  function loadMarkets(){
    if(loadPromise)return loadPromise;
    loadPromise=fetch('market-universe.json?v=20261205-motion',{cache:'default'}).then(function(r){if(!r.ok)throw Error('Markets unavailable');return r.json();}).then(function(data){
      var cache=readCache();setMarkets(cache?cache.markets:data.markets||[]);metadataChecked=!!cache;loaded=true;if(active())connect();
    }).catch(function(){setStatus('Market list unavailable','offline');retry.hidden=false;loadPromise=null;});return loadPromise;
  }
  function refreshMetadata(){
    metadataTimer=0;if(metadataChecked||!active())return;metadataChecked=true;
    var controller=new AbortController(),timeout=setTimeout(function(){controller.abort();},12000);
    // One cached metadata request, never one price request per coin.
    fetch('https://fapi.binance.com/fapi/v1/exchangeInfo',{signal:controller.signal}).then(function(r){if(!r.ok)throw Error('Metadata unavailable');return r.json();}).then(function(data){
      var rows=(data.symbols||[]).filter(cryptoMarket).map(function(s){return {symbol:s.symbol,base:s.baseAsset};}).filter(validMarket);
      if(rows.length){var current=markets.map(function(m){return m.symbol;}).sort().join(','),next=rows.map(function(m){return m.symbol;}).sort().join(',');if(current!==next)setMarkets(rows);try{localStorage.setItem('zt.public-markets.v1',JSON.stringify({checkedAt:Date.now(),markets:rows}));}catch(error){}}
    }).catch(function(){/* Keep the published symbol snapshot when metadata is unavailable. */}).finally(function(){clearTimeout(timeout);});
  }
  function scheduleReconnect(){
    if(!active()||reconnectTimer)return;
    setStatus('Reconnecting','waiting');
    if(attempts>=6){setStatus('Live feed unavailable','offline');retry.hidden=false;return;}
    var wait=Math.min(30000,1000*Math.pow(2,attempts++))+Math.random()*300;
    reconnectTimer=setTimeout(function(){reconnectTimer=0;connect();},wait);
  }
  function disconnect(){
    clearTimeout(reconnectTimer);reconnectTimer=0;clearInterval(watchdog);watchdog=0;
    if(socket){socket.onclose=socket.onerror=socket.onmessage=null;socket.close();socket=null;}
    lastMessage=0;setStatus('Feed paused','waiting');
  }
  function connect(){
    if(!active()||!loaded||socket||reconnectTimer)return;
    retry.hidden=true;setStatus('Connecting','waiting');connectedAt=Date.now();
    try{socket=new WebSocket('wss://fstream.binance.com/market/ws/!miniTicker@arr');}catch(error){socket=null;scheduleReconnect();return;}
    socket.onmessage=function(event){
      if(!active())return;var data;try{data=JSON.parse(event.data);data=Array.isArray(data)?data:data.data;}catch(error){return;}
      if(!Array.isArray(data))return;var received=false;
      for(var i=0;i<Math.min(data.length,4000);i++){var q=quote(data[i]);if(q&&allow.has(q.symbol)){quotes.set(q.symbol,q);received=true;}}
      if(!received)return;lastMessage=Date.now();attempts=0;setStatus('Live','live');retry.hidden=true;
      if(!renderTimer)renderTimer=setTimeout(paintQuotes,150);
      if(!metadataChecked&&!metadataTimer)metadataTimer=setTimeout(refreshMetadata,4000);
    };
    socket.onerror=function(){setStatus('Reconnecting','waiting');};
    socket.onclose=function(){socket=null;scheduleReconnect();};
    if(!watchdog)watchdog=setInterval(function(){if(active()&&Date.now()-(lastMessage||connectedAt)>15000){setStatus('Reconnecting','waiting');if(socket)socket.close();else scheduleReconnect();}},5000);
  }
  function sync(){
    clearTimeout(closeTimer);closeTimer=0;
    if(active()){if(!loaded)loadMarkets();else connect();animate();}
    else{stopFrames();if(document.hidden)disconnect();else closeTimer=setTimeout(disconnect,15000);}
  }
  function escape(s){return String(s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
  function renderList(){
    var q=search.value.trim().toUpperCase(),filtered=markets.filter(function(m){return m.base.includes(q)||m.symbol.includes(q);});
    list.innerHTML=filtered.map(function(m){return '<li><b>'+escape(m.base)+'</b><span> / USDT</span></li>';}).join('');
    document.getElementById('marketResults').textContent=filtered.length+' markets';
  }
  pause.addEventListener('click',function(){userPaused=!userPaused;pause.textContent=userPaused?'Resume':'Pause';pause.setAttribute('aria-label',userPaused?'Resume coin banner':'Pause coin banner');if(userPaused)stopFrames();else animate();});
  viewport.addEventListener('pointerenter',function(e){if(e.pointerType==='mouse'){hover=true;stopFrames();}});
  viewport.addEventListener('pointerleave',function(){hover=false;animate();});
  document.getElementById('marketAll').addEventListener('click',function(){renderList();dialog.showModal();stopFrames();search.focus();sync();});
  document.getElementById('marketClose').addEventListener('click',function(){dialog.close();});
  dialog.addEventListener('close',sync);
  search.addEventListener('input',function(){clearTimeout(searchTimer);searchTimer=setTimeout(renderList,100);});
  retry.addEventListener('click',function(){attempts=0;disconnect();if(loaded)connect();else loadMarkets();});
  document.addEventListener('visibilitychange',sync);
  window.addEventListener('online',function(){attempts=0;sync();});
  window.addEventListener('pagehide',function(){stopFrames();disconnect();clearTimeout(closeTimer);clearTimeout(metadataTimer);clearTimeout(renderTimer);});
  window.addEventListener('pageshow',sync);
  window.addEventListener('resize',function(){clearTimeout(resizeTimer);resizeTimer=setTimeout(buildTrack,140);},{passive:true});
  motion.addEventListener('change',function(){stopFrames();animate();});
  if('IntersectionObserver' in window)new IntersectionObserver(function(entries){inView=entries[0].intersectionRatio>0;sync();},{threshold:.01}).observe(section);
  else{inView=true;sync();}
})();
