(function(){
  var reduce = matchMedia('(prefers-reduced-motion: reduce), (pointer: coarse), (max-width: 700px)').matches || !!(navigator.connection&&navigator.connection.saveData);

  /* client login API */
  var API=window.ZUKUNFT_API_URL||(location.protocol==='file:'||location.hostname==='localhost'||location.hostname==='127.0.0.1'?'http://localhost:5050':'https://zukunft-trading-backend.onrender.com');
  function $(id){return document.getElementById(id);}
  function apiGet(path){return ZukunftRequest(API+path,{}, {timeout:15000});}
  function setPerformanceMetric(key,value,suffix){
    var el=document.querySelector('[data-perf="'+key+'"]');
    if(!el)return;
    if(value===null||value===undefined||value===''){el.textContent='--';return;}
    el.textContent=String(value)+(suffix||'');
  }
  function loadPublicPerformance(){
    apiGet('/public/performance').then(function(data){
      var m=data.metrics||{};
      setPerformanceMetric('dailyProfitLossPct',m.dailyProfitLossPct,'%');
      setPerformanceMetric('winRatePct',m.winRatePct,'%');
      setPerformanceMetric('tradesToday',m.tradesToday,'');
      setPerformanceMetric('backtestPassRatePct',m.backtestPassRatePct,'%');
      setPerformanceMetric('rulesChecked',m.rulesChecked,'');
      setPerformanceMetric('maxDrawdownPct',m.maxDrawdownPct,'%');
      var status=document.getElementById('perfStatus');
      if(status)status.textContent=data.connected&&data.updatedAt?'Updated '+new Date(data.updatedAt).toLocaleString():(data.note||'Awaiting live bot feed');
    }).catch(function(){
      var status=document.getElementById('perfStatus');
      if(status)status.textContent='Performance feed will connect after main bot integration';
    });
  }
  var performancePanel=$('performancePanel');
  if(performancePanel&&'IntersectionObserver' in window){
    var performanceObserver=new IntersectionObserver(function(entries){
      if(entries.some(function(e){return e.isIntersecting;})){loadPublicPerformance();performanceObserver.disconnect();}
    },{rootMargin:'200px'});
    performanceObserver.observe(performancePanel);
  }
  document.querySelectorAll('[data-auth-open]').forEach(function(btn){
    btn.addEventListener('click',function(){window.open('account.html','_blank','noopener');});
  });

  var navEl=document.getElementById('nav'),navInner=document.querySelector('.nav-in'),linksEl=document.querySelector('nav.links');
  var menuPicker=$('menuPicker'),menuTrigger=$('menuTrigger');
  function fitHeader(){
    if(!navEl||!navInner||!linksEl)return;
    navEl.classList.remove('compact');
    if(window.innerWidth<=900){navEl.classList.add('compact');return;}
    var overflow=navInner.scrollWidth>navInner.clientWidth+2;
    if(overflow)navEl.classList.add('compact');
  }
  menuTrigger.addEventListener('click',function(){
    var open=!menuPicker.classList.contains('open');
    menuPicker.classList.toggle('open',open);
    menuTrigger.setAttribute('aria-expanded',String(open));
  });
  document.querySelectorAll('#menuPanel a').forEach(function(a){a.addEventListener('click',function(){menuPicker.classList.remove('open');menuTrigger.setAttribute('aria-expanded','false');});});
  var headerTimer;
  function scheduleHeader(){clearTimeout(headerTimer);headerTimer=setTimeout(fitHeader,100);}
  window.addEventListener('resize',scheduleHeader,{passive:true});
  fitHeader();
  var LANGUAGE_KEY='ztPreferredLanguage';
  var pendingLanguageTimer=null;
  window.googleTranslateElementInit=function(){
    new google.translate.TranslateElement({pageLanguage:'en',autoDisplay:false},'google_translate_element');
    hideTranslateChrome();
    applyStoredLanguageToWidget();
  };
  function hideTranslateChrome(){
    document.body.style.top='0px';
    document.documentElement.style.marginTop='0px';
    document.querySelectorAll('.goog-te-banner-frame,.goog-te-menu-frame,iframe.skiptranslate,.skiptranslate iframe').forEach(function(el){el.style.display='none';});
  }
  function cookieDomains(){
    var host=location.hostname;
    var domains=[''];
    if(!host)return domains;
    domains.push(host);
    domains.push('.'+host);
    var parts=host.split('.');
    if(parts.length>2)domains.push('.'+parts.slice(-2).join('.'));
    return domains.filter(function(v,i,a){return a.indexOf(v)===i;});
  }
  function writeTranslateCookie(value,maxAge){
    cookieDomains().forEach(function(domain){
      var cookie='googtrans='+value+'; path=/; max-age='+maxAge+'; SameSite=Lax';
      if(domain)cookie+='; domain='+domain;
      document.cookie=cookie;
    });
  }
  function clearTranslateState(){
    writeTranslateCookie('',0);
    localStorage.removeItem('googtrans');
    sessionStorage.removeItem('googtrans');
  }
  function reloadForCleanTranslation(){
    if(location.protocol==='file:')return false;
    location.reload();
    return true;
  }
  function setLanguageUi(lang){
    var selected=languages.find(function(item){return item[0]===lang;})||languages[0];
    if(langTrigger)langTrigger.textContent=selected[1];
    document.querySelectorAll('.lang-option').forEach(function(option){
      option.classList.toggle('active',option.dataset.lang===selected[0]);
    });
    document.documentElement.lang=selected[0]||'en';
  }
  function applyStoredLanguageToWidget(){
    var lang=localStorage.getItem(LANGUAGE_KEY)||'';
    setLanguageUi(lang);
    if(!lang)return;
    clearTimeout(pendingLanguageTimer);
    pendingLanguageTimer=setTimeout(function(){
      var combo=document.querySelector('.goog-te-combo');
      if(!combo)return;
      combo.value=lang;
      combo.dispatchEvent(new Event('change'));
      setTimeout(hideTranslateChrome,120);
      setTimeout(fitHeader,400);
    },250);
  }
  function chooseLanguage(lang){
    setLanguageUi(lang);
    if(langPicker){langPicker.classList.remove('open');langTrigger.setAttribute('aria-expanded','false');}
    if(lang===''){
      localStorage.removeItem(LANGUAGE_KEY);
      clearTranslateState();
      if(reloadForCleanTranslation())return;
      var englishCombo=document.querySelector('.goog-te-combo');
      if(englishCombo){englishCombo.value='en';englishCombo.dispatchEvent(new Event('change'));}
      return;
    }
    localStorage.setItem(LANGUAGE_KEY,lang);
    writeTranslateCookie('/en/'+lang,31536000);
    if(reloadForCleanTranslation())return;
    applyStoredLanguageToWidget();
  }
  var languages=[
    ['', 'English'],['de','Deutsch'],['fr','Francais'],['es','Espanol'],['it','Italiano'],['pt','Portugues'],['nl','Nederlands'],['pl','Polski'],
    ['sv','Svenska'],['da','Dansk'],['fi','Suomi'],['no','Norsk'],['el','Greek'],['tr','Turkce'],['hi','Hindi'],['ur','Urdu'],['ar','Arabic'],
    ['zh-CN','Chinese'],['ja','Japanese'],['ko','Korean'],['th','Thai'],['vi','Vietnamese'],['id','Indonesian'],['ms','Malay'],['tl','Filipino'],
    ['ru','Russian'],['uk','Ukrainian'],['cs','Czech'],['ro','Romanian'],['hu','Hungarian'],['he','Hebrew']
  ];
  var langPicker=$('languagePicker'),langTrigger=$('languageTrigger'),langMenu=$('languageMenu');
  languages.forEach(function(item){
    var b=document.createElement('button');
    b.type='button';b.className='lang-option notranslate';b.textContent=item[1];b.dataset.lang=item[0];b.setAttribute('role','option');b.setAttribute('translate','no');
    if(item[0]==='')b.classList.add('active');
    langMenu.appendChild(b);
  });
  langTrigger.addEventListener('click',function(){
    var open=!langPicker.classList.contains('open');
    langPicker.classList.toggle('open',open);
    langTrigger.setAttribute('aria-expanded',String(open));
  });
  langMenu.addEventListener('click',function(e){
    var btn=e.target.closest('.lang-option');if(!btn)return;
    chooseLanguage(btn.dataset.lang);
  });
  document.addEventListener('click',function(e){
    if(langPicker&&!langPicker.contains(e.target)){langPicker.classList.remove('open');langTrigger.setAttribute('aria-expanded','false');}
    if(menuPicker&&!menuPicker.contains(e.target)){menuPicker.classList.remove('open');menuTrigger.setAttribute('aria-expanded','false');}
  });
  function loadTranslation(){
    var selected=localStorage.getItem(LANGUAGE_KEY)||'';
    setLanguageUi(selected);
    if(!selected)return;
    var tr=document.createElement('script');
    tr.src='https://translate.google.com/translate_a/element.js?cb=googleTranslateElementInit';
    tr.async=true;
    tr.onerror=function(){langTrigger.textContent='Language unavailable';};
    document.head.appendChild(tr);
    // Translation can alter header widths. Observe changes instead of polling layout.
    var translationTimer;
    new MutationObserver(function(){clearTimeout(translationTimer);translationTimer=setTimeout(function(){hideTranslateChrome();fitHeader();},120);}).observe(navInner,{childList:true,subtree:true,characterData:true});
  }
  if(localStorage.getItem(LANGUAGE_KEY)){
    if('requestIdleCallback' in window)requestIdleCallback(loadTranslation,{timeout:1500});
    else setTimeout(loadTranslation,300);
  }

  /* nav scrolled */
  var nav=document.getElementById('nav');
  function onScroll(){ nav.classList.toggle('scrolled', window.scrollY>30); }
  window.addEventListener('scroll',onScroll,{passive:true}); onScroll();

  /* active section nav */
  var sectionIds=['about','features','how','future','pricing','faq','career','contact'];
  var navTargets=document.querySelectorAll('nav.links a,#menuPanel a');
  function setActive(id){
    navTargets.forEach(function(a){a.classList.toggle('active',a.getAttribute('href')==='#'+id);});
  }
  var sectionObserver=new IntersectionObserver(function(entries){
    entries.forEach(function(entry){if(entry.isIntersecting)setActive(entry.target.id);});
  },{rootMargin:'-35% 0px -55% 0px',threshold:0.01});
  sectionIds.forEach(function(id){var el=document.getElementById(id);if(el)sectionObserver.observe(el);});

  /* reveal */
  var io=new IntersectionObserver(function(es){es.forEach(function(e){if(e.isIntersecting){e.target.classList.add('in');io.unobserve(e.target);}});},{threshold:.12});
  document.querySelectorAll('.reveal').forEach(function(el){io.observe(el);});

  /* bento cursor glow */
  document.querySelectorAll('.tilt').forEach(function(c){
    c.addEventListener('pointermove',function(e){var r=c.getBoundingClientRect();c.style.setProperty('--mx',(e.clientX-r.left)+'px');c.style.setProperty('--my',(e.clientY-r.top)+'px');});
  });

  /* FAQ accordion */
  var faqItems=document.querySelectorAll('#faq details');
  function resetPageOpenState(){
    faqItems.forEach(function(item){item.open=false;});
    if(typeof syncFaqIcons==='function')syncFaqIcons();
    if(chatbot&&typeof setChatOpen==='function')setChatOpen(false);
    if(langPicker){langPicker.classList.remove('open');langTrigger.setAttribute('aria-expanded','false');}
    if(menuPicker){menuPicker.classList.remove('open');menuTrigger.setAttribute('aria-expanded','false');}
  }
  function syncFaqIcons(){
    faqItems.forEach(function(item){
      var icon=item.querySelector('.plus');
      if(icon)icon.textContent=item.open?'-':'+';
    });
  }
  faqItems.forEach(function(item){
    item.addEventListener('toggle',function(){
      syncFaqIcons();
    });
  });
  syncFaqIcons();
  resetPageOpenState();
  window.addEventListener('pageshow',function(event){if(event.persisted)resetPageOpenState();});
  window.addEventListener('beforeunload',resetPageOpenState);

  /* floating support chatbot */
  var chatbot=document.getElementById('chatbot');
  var chatLaunch=document.getElementById('chatLaunch');
  var chatClose=document.getElementById('chatClose');
  var chatBody=document.getElementById('chatBody');
  var chatForm=document.getElementById('chatForm');
  var chatInput=document.getElementById('chatInput');
  var mascotImage=document.getElementById('mascotImage');
  var mascotStates=[
    {mood:'idle',src:'zukunft-mascot-idle.webp'},
    {mood:'happy',src:'zukunft-mascot-happy.webp'},
    {mood:'thinking',src:'zukunft-mascot-thinking.webp'},
    {mood:'music',src:'zukunft-mascot-music.webp'},
    {mood:'sitting',src:'zukunft-mascot-sitting.webp'},
    {mood:'exercise',src:'zukunft-mascot-exercise.webp'},
    {mood:'sad',src:'zukunft-mascot-sad.webp'},
    {mood:'crying',src:'zukunft-mascot-crying.webp'},
    {mood:'angry',src:'zukunft-mascot-angry.webp'}
  ];
  var mascotIndex=0,mascotMoodTimer=null,mascotCycleTimer=null;
  function setMascotMood(mood,hold){
    if(!mascotImage||!chatLaunch)return;
    var state=mascotStates.find(function(item){return item.mood===mood;})||mascotStates[0];
    chatLaunch.classList.add('is-switching');
    window.setTimeout(function(){
      mascotImage.src=state.src;
      chatLaunch.dataset.mood=state.mood;
      chatLaunch.classList.remove('is-switching');
    },90);
    window.clearTimeout(mascotMoodTimer);
    if(hold){
      mascotMoodTimer=window.setTimeout(function(){setMascotMood('idle',false);},hold);
    }
  }
  function cycleMascotMood(){
    if(!mascotImage||reduce||document.hidden||chatbot.classList.contains('open'))return;
    mascotIndex=(mascotIndex+1)%mascotStates.length;
    setMascotMood(mascotStates[mascotIndex].mood,0);
  }
  if(mascotImage){
    setMascotMood('idle',0);
    function updateMascotCycle(){
      clearInterval(mascotCycleTimer);
      mascotCycleTimer=null;
      if(!reduce&&!document.hidden)mascotCycleTimer=setInterval(cycleMascotMood,12000);
      document.documentElement.classList.toggle('page-hidden',document.hidden);
    }
    updateMascotCycle();
    document.addEventListener('visibilitychange',updateMascotCycle);
    chatLaunch.addEventListener('pointerenter',function(){setMascotMood('happy',2600);});
    chatLaunch.addEventListener('pointerleave',function(){if(!chatbot.classList.contains('open'))setMascotMood('idle',0);});
    chatInput.addEventListener('focus',function(){setMascotMood('thinking',3200);});
  }
  function setChatOpen(open){
    chatbot.classList.toggle('open',open);
    chatLaunch.setAttribute('aria-expanded',String(open));
    if(open)setMascotMood('happy',0);
    if(!open)setMascotMood('idle',0);
    if(open)setTimeout(function(){chatInput.focus();},60);
  }
  function addChatMessage(text,type){
    var msg=document.createElement('div');
    msg.className='chat-msg '+type;
    msg.textContent=text;
    chatBody.appendChild(msg);
    chatBody.scrollTop=chatBody.scrollHeight;
  }
  function botReply(text){
    var lower=text.toLowerCase();
    var reply='Thanks. The assistant can guide signup, Demo and Live access, Binance API setup and account connections, and dashboard questions. A live chatbot connection can be added next.';
    if(lower.indexOf('binance')>-1||lower.indexOf('api')>-1)reply='To connect Binance: open Binance API Management, create an API key, keep withdrawal disabled, enable trade-only access, then paste the key and secret inside your Zukunft account.';
    if(lower.indexOf('payment')>-1||lower.indexOf('subscribe')>-1)reply='No payment is required. Choose Demo or Live, verify your email and connect your APIs.';
    if(lower.indexOf('account')>-1||lower.indexOf('signup')>-1||lower.indexOf('login')>-1)reply='Use Account Signup / Login to create your account, verify email and phone, then continue to Binance API setup.';
    if(lower.indexOf('price')>-1||lower.indexOf('pro')>-1||lower.indexOf('$')>-1)reply='Choose a 7-day Demo with simulated funds or a Live account. No activation payment is required.';
    setMascotMood('thinking',1400);
    setTimeout(function(){addChatMessage(reply,'bot');setMascotMood('happy',2600);},220);
  }
  chatLaunch.addEventListener('click',function(){setChatOpen(!chatbot.classList.contains('open'));});
  chatClose.addEventListener('click',function(){setChatOpen(false);});
  document.querySelectorAll('[data-chat-reply]').forEach(function(btn){
    btn.addEventListener('click',function(){
      var text=btn.dataset.chatReply;
      addChatMessage(text,'user');
      botReply(text);
    });
  });
  chatForm.addEventListener('submit',function(e){
    e.preventDefault();
    var text=chatInput.value.trim();
    if(!text)return;
    addChatMessage(text,'user');
    chatInput.value='';
    botReply(text);
  });

  /* contact form */
  var contactForm=document.getElementById('contactForm');
  if(contactForm){
    contactForm.addEventListener('submit',function(e){
      e.preventDefault();
      var name=document.getElementById('contactName').value.trim();
      var email=document.getElementById('contactEmail').value.trim();
      var message=document.getElementById('contactMessage').value.trim();
      var note=document.getElementById('contactNote');
      if(!name||!email||!message){
        if(note)note.textContent='Please fill name, email and message.';
        return;
      }
      var recipients=['rahul.sodhi2000@gmail.com','ca.vivekgupta23@gmail.com'].join(',');
      var subject='Zukunft Trading website enquiry';
      var body='Name: '+name+'\nEmail: '+email+'\n\nMessage:\n'+message;
      window.location.href='mailto:'+recipients+'?subject='+encodeURIComponent(subject)+'&body='+encodeURIComponent(body);
      if(note)note.textContent='Opening your email app to send the message.';
    });
  }

})();
