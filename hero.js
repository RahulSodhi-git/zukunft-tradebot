/* Original moving hero, with cached artwork and one bounded animation loop. */
(function(){
  'use strict';
  var cv=document.getElementById('stage'),hero=document.getElementById('about');
  if(!cv||!hero)return;
  var ctx;
  try{ctx=cv.getContext('2d',{alpha:true});}catch(error){return;}
  if(!ctx)return;
  var motion=matchMedia('(prefers-reduced-motion: reduce)'),reduce=motion.matches;
  var W=0,H=0,scale=1,mobile=false,mx=0,my=0,tmx=0,tmy=0;
  var frameId=0,lastPaint=0,lastTime=0,elapsed=0,visible=!document.hidden,inHero=true,baseLayer,resizeTimer;
  var panels=[
    {pair:'BTC',label:'AI Signal',x:.55,y:.25,w:.28,h:.16,phase:.2,data:[]},
    {pair:'ETH',label:'Risk Check',x:.62,y:.52,w:.30,h:.16,phase:1.6,data:[]},
    {pair:'SOL',label:'Auto Trade',x:.46,y:.63,w:.28,h:.15,phase:2.7,data:[]}
  ];
  panels.forEach(function(p){var v=.5;for(var i=0;i<28;i++){v=Math.max(.14,Math.min(.86,v+(Math.random()-.48)*.08));p.data.push({c:v,o:v+(Math.random()-.5)*.05,seed:Math.random()*6.28});}});
  function layer(w,h){var c=document.createElement('canvas');c.width=Math.max(1,Math.ceil(w*scale));c.height=Math.max(1,Math.ceil(h*scale));var g=c.getContext('2d');g.setTransform(scale,0,0,scale,0,0);return {canvas:c,ctx:g};}
  function rounded(x,y,w,h,r){ctx.beginPath();ctx.moveTo(x+r,y);ctx.arcTo(x+w,y,x+w,y+h,r);ctx.arcTo(x+w,y+h,x,y+h,r);ctx.arcTo(x,y+h,x,y,r);ctx.arcTo(x,y,x+w,y,r);ctx.closePath();}

  function drawBot(W,H,t,mobile){
    var cx=(mobile?.58:.67)*W+mx*12,cy=(mobile?.5:.46)*H+my*10;
    var s=Math.min(W,H)*(mobile?.18:.17);
    var pulse=(Math.sin(t*.004)+1)/2;
    ctx.save();
    ctx.translate(cx,cy);
    ctx.strokeStyle='rgba(34,211,238,.2)';ctx.lineWidth=1;
    for(var i=0;i<3;i++){ctx.beginPath();ctx.ellipse(0,0,s*(2+i*.62),s*(.58+i*.16),(-18+i*14)*Math.PI/180,0,Math.PI*2);ctx.stroke();}
    ctx.shadowColor='rgba(34,211,238,.28)';ctx.shadowBlur=20;
    ctx.fillStyle='rgba(4,10,22,.9)';ctx.strokeStyle='rgba(34,211,238,.7)';ctx.lineWidth=1.6;
    rounded(-s*.58,-s*.55,s*1.16,s*.92,18);ctx.fill();ctx.stroke();
    rounded(-s*.42,-s*.38,s*.84,s*.42,12);ctx.fillStyle='rgba(8,18,34,.96)';ctx.fill();ctx.strokeStyle='rgba(221,251,255,.32)';ctx.stroke();ctx.shadowBlur=0;
    ctx.fillStyle='rgba(125,248,255,.95)';ctx.beginPath();ctx.arc(-s*.2,-s*.18,s*.055+pulse*s*.015,0,Math.PI*2);ctx.arc(s*.2,-s*.18,s*.055+pulse*s*.015,0,Math.PI*2);ctx.fill();
    ctx.strokeStyle='rgba(34,211,238,.95)';ctx.lineWidth=2.4;ctx.beginPath();ctx.arc(0,-s*.09,s*.17,0,Math.PI);ctx.stroke();
    ctx.strokeStyle='rgba(34,211,238,.5)';ctx.lineWidth=1.4;ctx.beginPath();ctx.moveTo(0,-s*.55);ctx.lineTo(0,-s*.74);ctx.stroke();ctx.fillStyle='rgba(34,208,138,.95)';ctx.beginPath();ctx.arc(0,-s*.78,4+pulse*2,0,Math.PI*2);ctx.fill();
    rounded(-s*.34,s*.48,s*.68,s*.3,12);ctx.fillStyle='rgba(34,211,238,.18)';ctx.fill();ctx.strokeStyle='rgba(34,211,238,.52)';ctx.stroke();
    ctx.fillStyle='rgba(221,251,255,.9)';ctx.font='800 '+Math.max(10,s*.1)+'px ui-monospace,monospace';ctx.textAlign='center';ctx.fillText('AI BOT',0,s*.67);
    ctx.fillStyle='rgba(34,208,138,.95)';ctx.font='800 '+Math.max(9,s*.075)+'px ui-monospace,monospace';ctx.fillText('LIVE TRADING',0,s*.95);
    ctx.restore();
  }

  function prepare(){
    W=Math.max(1,cv.clientWidth);H=Math.max(1,cv.clientHeight);mobile=W<700;
    scale=Math.min(1,Math.sqrt(1600000/(W*H)));
    cv.width=Math.round(W*scale);cv.height=Math.round(H*scale);ctx.setTransform(scale,0,0,scale,0,0);
    var main=ctx,base=layer(W,H);ctx=base.ctx;
    var glow=ctx.createRadialGradient(W*.68,H*.44,0,W*.68,H*.44,Math.min(W,H)*.54);
    glow.addColorStop(0,'rgba(34,211,238,.09)');glow.addColorStop(.52,'rgba(59,130,246,.03)');glow.addColorStop(1,'transparent');ctx.fillStyle=glow;ctx.fillRect(0,0,W,H);
    var oldX=mx,oldY=my;mx=my=0;drawBot(W,H,0,mobile);mx=oldX;my=oldY;baseLayer=base.canvas;
    panels.forEach(function(p){
      p.width=(mobile?.68:p.w)*W;p.height=(mobile?.12:p.h)*H;
      var art=layer(p.width,p.height);ctx=art.ctx;
      rounded(0,0,p.width,p.height,16);ctx.fillStyle='rgba(6,14,29,.72)';ctx.fill();ctx.strokeStyle='rgba(34,211,238,.26)';ctx.lineWidth=1;ctx.stroke();
      ctx.fillStyle='rgba(221,251,255,.78)';ctx.font='11px ui-monospace,monospace';ctx.fillText(p.pair+'/USDT',16,23);
      ctx.fillStyle='rgba(34,208,138,.9)';ctx.font='800 11px system-ui,sans-serif';ctx.fillText(p.label,p.width-86,23);
      ctx.strokeStyle='rgba(140,175,235,.12)';for(var g=1;g<4;g++){ctx.beginPath();ctx.moveTo(14,g*p.height/4+14);ctx.lineTo(p.width-14,g*p.height/4+14);ctx.stroke();}
      p.art=art.canvas;
      var beam=layer(48,p.height);ctx=beam.ctx;var gradient=ctx.createLinearGradient(0,0,48,0);gradient.addColorStop(0,'transparent');gradient.addColorStop(.5,'rgba(221,251,255,.28)');gradient.addColorStop(1,'transparent');ctx.fillStyle=gradient;ctx.fillRect(0,30,48,Math.max(1,p.height-38));p.beam=beam.canvas;
    });
    ctx=main;lastPaint=0;schedule();
  }
  function drawPanel(p,t,dt){
    var w=p.width,h=p.height,x=mobile?.16*W:p.x*W+mx*10+Math.sin(t*.001+p.phase)*6,y=mobile?(.3+p.phase*.06)*H:p.y*H+my*8;
    var drift=Math.sin(t*.0012+p.phase)*.0009,step=(w-30)/27,hh=h-48;
    var factor=reduce?0:Math.min(3,dt/16.667),ease=1-Math.pow(.94,factor);
    for(var i=0;i<28;i++){var d=p.data[i];d.c=Math.max(.08,Math.min(.92,d.c+(drift+Math.sin(t*.0017+i*.55+p.phase+d.seed)*.0018)*factor));d.o+=(d.c-d.o)*ease;}
    ctx.save();ctx.translate(x+w/2,y+h/2);ctx.rotate(-7*Math.PI/180);ctx.translate(-w/2,-h/2);ctx.drawImage(p.art,0,0,w,h);
    ctx.strokeStyle='rgba(34,211,238,.94)';ctx.lineWidth=2;ctx.beginPath();for(var i=0;i<28;i++){var px=15+i*step,py=34+(1-p.data[i].c)*hh;if(i)ctx.lineTo(px,py);else ctx.moveTo(px,py);}ctx.stroke();
    for(var i=18;i<28;i++){var d=p.data[i],cx=15+i*step,o=34+(1-d.o)*hh,c=34+(1-d.c)*hh;ctx.strokeStyle=d.c>=d.o?'rgba(34,208,138,.9)':'rgba(255,91,122,.8)';ctx.beginPath();ctx.moveTo(cx,Math.min(o,c)-8);ctx.lineTo(cx,Math.max(o,c)+8);ctx.stroke();ctx.fillStyle=ctx.strokeStyle;ctx.fillRect(cx-2,Math.min(o,c),4,Math.max(3,Math.abs(o-c)));}
    var scan=((t*.05+p.phase*60)%Math.max(1,w-40))+20;ctx.drawImage(p.beam,scan-24,0,48,h);ctx.restore();
  }
  function stop(){if(frameId)cancelAnimationFrame(frameId);frameId=0;lastTime=0;}
  function schedule(){if(!frameId&&visible&&inHero)frameId=requestAnimationFrame(frame);}
  function frame(t){
    frameId=0;if(!visible||!inHero)return;
    var interval=1000/(navigator.connection&&navigator.connection.saveData?20:30);
    if(!reduce&&lastPaint&&t-lastPaint<interval){schedule();return;}
    var dt=Math.min(80,Math.max(0,lastTime?t-lastTime:33));lastTime=t;lastPaint=t;if(!reduce)elapsed+=dt;
    var ease=1-Math.pow(.001,dt/1000);mx+=(tmx-mx)*ease;my+=(tmy-my)*ease;
    ctx.clearRect(0,0,W,H);ctx.drawImage(baseLayer,mx*12,my*10+(reduce?0:Math.sin(elapsed*.0016)*3),W,H);
    for(var i=0;i<(mobile?2:3);i++)drawPanel(panels[i],elapsed,dt);
    ctx.strokeStyle='rgba(34,211,238,.12)';ctx.lineWidth=1;for(var k=0;k<3;k++){var y=H*(.35+k*.12)+Math.sin(elapsed*.001+k)*7;ctx.beginPath();ctx.moveTo(W*.48,y);ctx.bezierCurveTo(W*.58,y-30,W*.76,y+34,W*.91,y-8);ctx.stroke();}
    document.documentElement.classList.add('hero-art-ready');cv.dataset.motion=reduce?'reduced':'playing';
    if(!reduce)schedule();
  }
  document.addEventListener('visibilitychange',function(){visible=!document.hidden;if(visible)schedule();else{stop();cv.dataset.motion='paused';}});
  window.addEventListener('pagehide',stop);
  window.addEventListener('pageshow',function(){visible=!document.hidden;if(visible)schedule();});
  window.addEventListener('resize',function(){clearTimeout(resizeTimer);resizeTimer=setTimeout(prepare,140);},{passive:true});
  window.addEventListener('pointermove',function(e){if(!inHero||reduce)return;tmx=(e.clientX/Math.max(1,innerWidth)-.5)*2;tmy=(e.clientY/Math.max(1,innerHeight)-.5)*2;},{passive:true});
  motion.addEventListener('change',function(){reduce=motion.matches;stop();schedule();});
  if('IntersectionObserver' in window)new IntersectionObserver(function(entries){inHero=entries[0].intersectionRatio>0;if(inHero)schedule();else{stop();cv.dataset.motion='paused';}},{threshold:.01}).observe(hero);
  prepare();
})();
