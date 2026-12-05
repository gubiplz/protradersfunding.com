const $=id=>document.getElementById(id);
const fmt=n=>(n??0).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
const fmt0=n=>(n??0).toLocaleString('en-US',{maximumFractionDigits:0});
/* Baza zapisuje nagie UTC (bez "Z") — new Date() wziąłby to za czas lokalny.
   Dokładamy "Z" i renderujemy w Europe/Warsaw: dział czyta panel po polsku. */
const dutc=iso=>new Date(/[Zz]|[+-]\d\d:?\d\d$/.test(iso||'')?iso:iso+'Z');
const dstr=iso=>dutc(iso).toLocaleString('en-US',{timeZone:'Europe/Warsaw',month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false});
const wawIso=iso=>dutc(iso).toLocaleString('sv-SE',{timeZone:'Europe/Warsaw'});
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
/* Do interpolacji w onclick="fn('...')". Samo esc() nie wystarcza: parser HTML
   odwija &#39; z powrotem do apostrofu PRZED parsowaniem JS-a, wiec nazwisko
   w rodzaju O'Brien uciety string i przycisk przestawal dzialac. Najpierw
   escape JS-a, potem HTML calego wyniku. */
const jsq=s=>esc(String(s??'').replace(/\\/g,'\\\\').replace(/'/g,"\\'"));
/* Anty-zawieszka przycisków: gasnie na czas fn(), finally ZAWSZE przywraca.
   Drugi klik w trakcie = no-op. fn zwraca 'keep' => zostaje wyłączony. */
async function busy(btn,label,fn){
  if(!btn)return fn();
  if(btn.disabled)return;
  const html=btn.innerHTML;
  btn.disabled=true;if(label)btn.textContent=label;
  let keep=false;
  try{const w=await fn();keep=(w==='keep');return w}
  finally{if(!keep&&btn.isConnected){btn.disabled=false;btn.innerHTML=html}}
}

/* The panel is opened by an administrator ACCOUNT, not a shared token. The
   session is the same as the trader portal (`pf_token`), so a signed-in admin
   moves between the panel and the portal without a second login. */
let TOKEN=localStorage.getItem('pf_token')||null, ME=null;
const adminH=()=>{const h={'Content-Type':'application/json'};
  if(TOKEN)h['Authorization']='Bearer '+TOKEN; return h};
/* Timeout 15 s + JEDEN retry tylko dla GET po błędzie sieci/timeoucie — HTTP
   error (nawet 500) nigdy nie jest ponawiany, żeby mutacje się nie dublowały. */
async function api(path,opts={},_retry){
  const ms=opts.timeoutMs||15000; delete opts.timeoutMs;
  const ctl=new AbortController(),tm=setTimeout(()=>ctl.abort(),ms);
  let r;
  try{r=await fetch(path,{headers:adminH(),...opts,signal:ctl.signal})}
  catch(e){
    clearTimeout(tm);
    if(!_retry&&(opts.method||'GET').toUpperCase()==='GET')return api(path,{...opts,timeoutMs:ms},1);
    throw new Error(e&&e.name==='AbortError'?'Request timed out':'Network error');
  }
  clearTimeout(tm);
  if(r.status===401||r.status===403){signInForm();throw new Error('Access denied')}
  if(!r.ok)throw new Error((await r.json().catch(()=>({}))).detail||r.status);
  return r.json();
}
function signInForm(){
  // The panel has no login of its own and shows NOTHING: there is one entry,
  // the same as for traders. `replace` instead of `href` so the browser
  // back button does not land on an empty panel.
  ME=null;
  // Drop the server-side session cookie first: /portal bounces any admin
  // cookie straight back here, so an orphaned cookie (valid cookie, missing
  // or expired local token) would otherwise loop between the two pages.
  fetch('/api/auth/logout',{method:'POST'}).finally(()=>location.replace('/portal?next=/admin'));
}

function signOut(){
  fetch('/api/auth/logout',{method:'POST'}).finally(()=>{
    TOKEN=null;ME=null;localStorage.removeItem('pf_token');location.replace('/portal')});
}

/* Globalny łapacz błędów JS → telemetria. Dedupe + limit 5/sesję,
   fire-and-forget: prosty fetch zamiast api(), żeby raportowanie nie weszło
   w pętlę z signInForm() przy wygasłej sesji. */
const _jsErrSeen=new Set();
function reportJsError(msg,src){
  try{
    const key=String(msg||'unknown').slice(0,80);
    if(!TOKEN||_jsErrSeen.has(key)||_jsErrSeen.size>=5)return;
    _jsErrSeen.add(key);
    fetch('/api/telemetry',{method:'POST',headers:adminH(),
      body:JSON.stringify({name:'js_error',props:{msg:key,src:String(src||'').slice(0,80),view:'admin'}})}).catch(()=>{});
  }catch(e){}
}
addEventListener('error',e=>reportJsError(e.message,(e.filename||'')+':'+(e.lineno||0)));
addEventListener('unhandledrejection',e=>reportJsError(e.reason&&e.reason.message||e.reason,'promise'));

/* Ikony: Phosphor Icons v2.0.8 (duotone), MIT, (c) Phosphor Icons, https://github.com/phosphor-icons/core */
const ICO={
  layers:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M224,80l-96,56L32,80l96-56Z" opacity="0.2"/><path d="M230.91,172A8,8,0,0,1,228,182.91l-96,56a8,8,0,0,1-8.06,0l-96-56A8,8,0,0,1,36,169.09l92,53.65,92-53.65A8,8,0,0,1,230.91,172ZM220,121.09l-92,53.65L36,121.09A8,8,0,0,0,28,134.91l96,56a8,8,0,0,0,8.06,0l96-56A8,8,0,1,0,220,121.09ZM24,80a8,8,0,0,1,4-6.91l96-56a8,8,0,0,1,8.06,0l96,56a8,8,0,0,1,0,13.82l-96,56a8,8,0,0,1-8.06,0l-96-56A8,8,0,0,1,24,80Zm23.88,0L128,126.74,208.12,80,128,33.26Z"/></svg>',
  grid:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M112,56v48a8,8,0,0,1-8,8H56a8,8,0,0,1-8-8V56a8,8,0,0,1,8-8h48A8,8,0,0,1,112,56Zm88-8H152a8,8,0,0,0-8,8v48a8,8,0,0,0,8,8h48a8,8,0,0,0,8-8V56A8,8,0,0,0,200,48Zm-96,96H56a8,8,0,0,0-8,8v48a8,8,0,0,0,8,8h48a8,8,0,0,0,8-8V152A8,8,0,0,0,104,144Zm96,0H152a8,8,0,0,0-8,8v48a8,8,0,0,0,8,8h48a8,8,0,0,0,8-8V152A8,8,0,0,0,200,144Z" opacity="0.2"/><path d="M200,136H152a16,16,0,0,0-16,16v48a16,16,0,0,0,16,16h48a16,16,0,0,0,16-16V152A16,16,0,0,0,200,136Zm0,64H152V152h48v48ZM104,40H56A16,16,0,0,0,40,56v48a16,16,0,0,0,16,16h48a16,16,0,0,0,16-16V56A16,16,0,0,0,104,40Zm0,64H56V56h48v48Zm96-64H152a16,16,0,0,0-16,16v48a16,16,0,0,0,16,16h48a16,16,0,0,0,16-16V56A16,16,0,0,0,200,40Zm0,64H152V56h48v48Zm-96,32H56a16,16,0,0,0-16,16v48a16,16,0,0,0,16,16h48a16,16,0,0,0,16-16V152A16,16,0,0,0,104,136Zm0,64H56V152h48v48Z"/></svg>',
  wallet:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M224,88V200a8,8,0,0,1-8,8H56a16,16,0,0,1-16-16V64A16,16,0,0,0,56,80H216A8,8,0,0,1,224,88Z" opacity="0.2"/><path d="M216,72H56a8,8,0,0,1,0-16H192a8,8,0,0,0,0-16H56A24,24,0,0,0,32,64V192a24,24,0,0,0,24,24H216a16,16,0,0,0,16-16V88A16,16,0,0,0,216,72Zm0,128H56a8,8,0,0,1-8-8V86.63A23.84,23.84,0,0,0,56,88H216Zm-48-60a12,12,0,1,1,12,12A12,12,0,0,1,168,140Z"/></svg>',
  shield:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M216,56v58.77c0,84.18-71.31,112.07-85.54,116.8a7.54,7.54,0,0,1-4.92,0C111.31,226.86,40,199,40,114.79V56a8,8,0,0,1,8-8H208A8,8,0,0,1,216,56Z" opacity="0.2"/><path d="M208,40H48A16,16,0,0,0,32,56v58.78c0,89.61,75.82,119.34,91,124.39a15.53,15.53,0,0,0,10,0c15.2-5.05,91-34.78,91-124.39V56A16,16,0,0,0,208,40Zm0,74.79c0,78.42-66.35,104.62-80,109.18-13.53-4.51-80-30.69-80-109.18V56H208ZM82.34,141.66a8,8,0,0,1,11.32-11.32L112,148.68l50.34-50.34a8,8,0,0,1,11.32,11.32l-56,56a8,8,0,0,1-11.32,0Z"/></svg>',
  chat:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M224,128A96,96,0,0,1,79.93,211.11h0L42.54,223.58a8,8,0,0,1-10.12-10.12l12.47-37.39h0A96,96,0,1,1,224,128Z" opacity="0.2"/><path d="M128,24A104,104,0,0,0,36.18,176.88L24.83,210.93a16,16,0,0,0,20.24,20.24l34.05-11.35A104,104,0,1,0,128,24Zm0,192a87.87,87.87,0,0,1-44.06-11.81,8,8,0,0,0-4-1.08,7.85,7.85,0,0,0-2.53.42L40,216,52.47,178.6a8,8,0,0,0-.66-6.54A88,88,0,1,1,128,216Zm12-88a12,12,0,1,1-12-12A12,12,0,0,1,140,128Zm-44,0a12,12,0,1,1-12-12A12,12,0,0,1,96,128Zm88,0a12,12,0,1,1-12-12A12,12,0,0,1,184,128Z"/></svg>',
  file:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M208,88H152V32Z" opacity="0.2"/><path d="M213.66,82.34l-56-56A8,8,0,0,0,152,24H56A16,16,0,0,0,40,40V216a16,16,0,0,0,16,16H200a16,16,0,0,0,16-16V88A8,8,0,0,0,213.66,82.34ZM160,51.31,188.69,80H160ZM200,216H56V40h88V88a8,8,0,0,0,8,8h48V216Zm-32-80a8,8,0,0,1-8,8H96a8,8,0,0,1,0-16h64A8,8,0,0,1,168,136Zm0,32a8,8,0,0,1-8,8H96a8,8,0,0,1,0-16h64A8,8,0,0,1,168,168Z"/></svg>',
  bank:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M232,96H24L128,32Z" opacity="0.2"/><path d="M24,104H48v64H32a8,8,0,0,0,0,16H224a8,8,0,0,0,0-16H208V104h24a8,8,0,0,0,4.19-14.81l-104-64a8,8,0,0,0-8.38,0l-104,64A8,8,0,0,0,24,104Zm40,0H96v64H64Zm80,0v64H112V104Zm48,64H160V104h32ZM128,41.39,203.74,88H52.26ZM248,208a8,8,0,0,1-8,8H16a8,8,0,0,1,0-16H240A8,8,0,0,1,248,208Z"/></svg>',
  gear:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M230.1,108.76,198.25,90.62c-.64-1.16-1.31-2.29-2-3.41l-.12-36A104.61,104.61,0,0,0,162,32L130,49.89c-1.34,0-2.69,0-4,0L94,32A104.58,104.58,0,0,0,59.89,51.25l-.16,36c-.7,1.12-1.37,2.26-2,3.41l-31.84,18.1a99.15,99.15,0,0,0,0,38.46l31.85,18.14c.64,1.16,1.31,2.29,2,3.41l.12,36A104.61,104.61,0,0,0,94,224l32-17.87c1.34,0,2.69,0,4,0L162,224a104.58,104.58,0,0,0,34.08-19.25l.16-36c.7-1.12,1.37-2.26,2-3.41l31.84-18.1A99.15,99.15,0,0,0,230.1,108.76ZM128,168a40,40,0,1,1,40-40A40,40,0,0,1,128,168Z" opacity="0.2"/><path d="M128,80a48,48,0,1,0,48,48A48.05,48.05,0,0,0,128,80Zm0,80a32,32,0,1,1,32-32A32,32,0,0,1,128,160Zm109.94-52.79a8,8,0,0,0-3.89-5.4l-29.83-17-.12-33.62a8,8,0,0,0-2.83-6.08,111.91,111.91,0,0,0-36.72-20.67,8,8,0,0,0-6.46.59L128,41.85,97.88,25a8,8,0,0,0-6.47-.6A111.92,111.92,0,0,0,54.73,45.15a8,8,0,0,0-2.83,6.07l-.15,33.65-29.83,17a8,8,0,0,0-3.89,5.4,106.47,106.47,0,0,0,0,41.56,8,8,0,0,0,3.89,5.4l29.83,17,.12,33.63a8,8,0,0,0,2.83,6.08,111.91,111.91,0,0,0,36.72,20.67,8,8,0,0,0,6.46-.59L128,214.15,158.12,231a7.91,7.91,0,0,0,3.9,1,8.09,8.09,0,0,0,2.57-.42,112.1,112.1,0,0,0,36.68-20.73,8,8,0,0,0,2.83-6.07l.15-33.65,29.83-17a8,8,0,0,0,3.89-5.4A106.47,106.47,0,0,0,237.94,107.21Zm-15,34.91-28.57,16.25a8,8,0,0,0-3,3c-.58,1-1.19,2.06-1.81,3.06a7.94,7.94,0,0,0-1.22,4.21l-.15,32.25a95.89,95.89,0,0,1-25.37,14.3L134,199.13a8,8,0,0,0-3.91-1h-.19c-1.21,0-2.43,0-3.64,0a8.1,8.1,0,0,0-4.1,1l-28.84,16.1A96,96,0,0,1,67.88,201l-.11-32.2a8,8,0,0,0-1.22-4.22c-.62-1-1.23-2-1.8-3.06a8.09,8.09,0,0,0-3-3.06l-28.6-16.29a90.49,90.49,0,0,1,0-28.26L61.67,97.63a8,8,0,0,0,3-3c.58-1,1.19-2.06,1.81-3.06a7.94,7.94,0,0,0,1.22-4.21l.15-32.25a95.89,95.89,0,0,1,25.37-14.3L122,56.87a8,8,0,0,0,4.1,1c1.21,0,2.43,0,3.64,0a8,8,0,0,0,4.1-1l28.84-16.1A96,96,0,0,1,188.12,55l.11,32.2a8,8,0,0,0,1.22,4.22c.62,1,1.23,2,1.8,3.06a8.09,8.09,0,0,0,3,3.06l28.6,16.29A90.49,90.49,0,0,1,222.9,142.12Z"/></svg>',
  users:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M136,108A52,52,0,1,1,84,56,52,52,0,0,1,136,108Z" opacity="0.2"/><path d="M117.25,157.92a60,60,0,1,0-66.5,0A95.83,95.83,0,0,0,3.53,195.63a8,8,0,1,0,13.4,8.74,80,80,0,0,1,134.14,0,8,8,0,0,0,13.4-8.74A95.83,95.83,0,0,0,117.25,157.92ZM40,108a44,44,0,1,1,44,44A44.05,44.05,0,0,1,40,108Zm210.14,98.7a8,8,0,0,1-11.07-2.33A79.83,79.83,0,0,0,172,168a8,8,0,0,1,0-16,44,44,0,1,0-16.34-84.87,8,8,0,1,1-5.94-14.85,60,60,0,0,1,55.53,105.64,95.83,95.83,0,0,1,47.22,37.71A8,8,0,0,1,250.14,206.7Z"/></svg>',
  dollar:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M192,168a40,40,0,0,1-40,40H128V128h24A40,40,0,0,1,192,168ZM112,48a40,40,0,0,0,0,80h16V48Z" opacity="0.2"/><path d="M152,120H136V56h8a32,32,0,0,1,32,32,8,8,0,0,0,16,0,48.05,48.05,0,0,0-48-48h-8V24a8,8,0,0,0-16,0V40h-8a48,48,0,0,0,0,96h8v64H104a32,32,0,0,1-32-32,8,8,0,0,0-16,0,48.05,48.05,0,0,0,48,48h16v16a8,8,0,0,0,16,0V216h16a48,48,0,0,0,0-96Zm-40,0a32,32,0,0,1,0-64h8v64Zm40,80H136V136h16a32,32,0,0,1,0,64Z"/></svg>',
  alert:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M215.46,216H40.54C27.92,216,20,202.79,26.13,192.09L113.59,40.22c6.3-11,22.52-11,28.82,0l87.46,151.87C236,202.79,228.08,216,215.46,216Z" opacity="0.2"/><path d="M236.8,188.09,149.35,36.22h0a24.76,24.76,0,0,0-42.7,0L19.2,188.09a23.51,23.51,0,0,0,0,23.72A24.35,24.35,0,0,0,40.55,224h174.9a24.35,24.35,0,0,0,21.33-12.19A23.51,23.51,0,0,0,236.8,188.09ZM222.93,203.8a8.5,8.5,0,0,1-7.48,4.2H40.55a8.5,8.5,0,0,1-7.48-4.2,7.59,7.59,0,0,1,0-7.72L120.52,44.21a8.75,8.75,0,0,1,15,0l87.45,151.87A7.59,7.59,0,0,1,222.93,203.8ZM120,144V104a8,8,0,0,1,16,0v40a8,8,0,0,1-16,0Zm20,36a12,12,0,1,1-12-12A12,12,0,0,1,140,180Z"/></svg>',
  trend:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M232,56v64L168,56Z" opacity="0.2"/><path d="M232,48H168a8,8,0,0,0-5.66,13.66L188.69,88,136,140.69l-34.34-34.35a8,8,0,0,0-11.32,0l-72,72a8,8,0,0,0,11.32,11.32L96,123.31l34.34,34.35a8,8,0,0,0,11.32,0L200,99.31l26.34,26.35A8,8,0,0,0,240,120V56A8,8,0,0,0,232,48Zm-8,52.69L187.31,64H224Z"/></svg>',
  arrow:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false" style="width:15px;height:15px"><path d="M176,128,96,208V48Z" opacity="0.2"/><path d="M181.66,122.34l-80-80A8,8,0,0,0,88,48V208a8,8,0,0,0,13.66,5.66l80-80A8,8,0,0,0,181.66,122.34ZM104,188.69V67.31L164.69,128Z"/></svg>',
  copy:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M216,40V168H168V88H88V40Z" opacity="0.2"/><path d="M216,32H88a8,8,0,0,0-8,8V80H40a8,8,0,0,0-8,8V216a8,8,0,0,0,8,8H168a8,8,0,0,0,8-8V176h40a8,8,0,0,0,8-8V40A8,8,0,0,0,216,32ZM160,208H48V96H160Zm48-48H176V88a8,8,0,0,0-8-8H96V48H208Z"/></svg>',
  mail:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M224,56l-96,88L32,56Z" opacity="0.2"/><path d="M224,48H32a8,8,0,0,0-8,8V192a16,16,0,0,0,16,16H216a16,16,0,0,0,16-16V56A8,8,0,0,0,224,48ZM203.43,64,128,133.15,52.57,64ZM216,192H40V74.19l82.59,75.71a8,8,0,0,0,10.82,0L216,74.19V192Z"/></svg>',
  pulse:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M96,40l33.52,88H56Zm104,88H129.52L160,208Z" opacity="0.2"/><path d="M240,128a8,8,0,0,1-8,8H204.94l-37.78,75.58A8,8,0,0,1,160,216h-.4a8,8,0,0,1-7.08-5.14L95.35,60.76,63.28,131.31A8,8,0,0,1,56,136H24a8,8,0,0,1,0-16H50.85L88.72,36.69a8,8,0,0,1,14.76.46l57.51,151,31.85-63.71A8,8,0,0,1,200,120h32A8,8,0,0,1,240,128Z"/></svg>',
  tag:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M95.8,56.2a28,28,0,1,1-39.6,0A28,28,0,0,1,95.8,56.2Zm104,104a28,28,0,1,0,0,39.6A28,28,0,0,0,199.8,160.2Z" opacity="0.2"/><path d="M205.66,61.64l-144,144a8,8,0,0,1-11.32-11.32l144-144a8,8,0,0,1,11.32,11.31ZM50.54,101.44a36,36,0,0,1,50.92-50.91h0a36,36,0,0,1-50.92,50.91ZM56,76A20,20,0,1,0,90.14,61.84h0A20,20,0,0,0,56,76ZM216,180a36,36,0,1,1-10.54-25.46h0A35.76,35.76,0,0,1,216,180Zm-16,0a20,20,0,1,0-5.86,14.14A19.87,19.87,0,0,0,200,180Z"/></svg>',
  person:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M192,96a64,64,0,1,1-64-64A64,64,0,0,1,192,96Z" opacity="0.2"/><path d="M230.92,212c-15.23-26.33-38.7-45.21-66.09-54.16a72,72,0,1,0-73.66,0C63.78,166.78,40.31,185.66,25.08,212a8,8,0,1,0,13.85,8c18.84-32.56,52.14-52,89.07-52s70.23,19.44,89.07,52a8,8,0,1,0,13.85-8ZM72,96a56,56,0,1,1,56,56A56.06,56.06,0,0,1,72,96Z"/></svg>',
  telegram:'<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M88,200V134.87l44.37,38.91-30.61,31.76A8,8,0,0,1,88,200ZM230.63,32.07,28,111.38A6.23,6.23,0,0,0,29,123.3l59,11.57L232,33.22A1,1,0,0,0,230.63,32.07Z" opacity="0.2"/><path d="M236.88,26.19a9,9,0,0,0-9.16-1.57L25.06,103.93a14.22,14.22,0,0,0,2.43,27.21L80,141.45V200a15.92,15.92,0,0,0,10,14.83,15.91,15.91,0,0,0,17.51-3.73l25.32-26.26L173,220a15.88,15.88,0,0,0,10.51,4,16.3,16.3,0,0,0,5-.79,15.85,15.85,0,0,0,10.67-11.63L239.77,35A9,9,0,0,0,236.88,26.19Zm-61.14,36L86.15,126.35l-49.61-9.73ZM96,200V152.52l24.79,21.74Zm87.53,8L100.85,135.5l119-85.29Z"/></svg>',
};
/* Kolorowe ikony menu: Microsoft Fluent UI System Icons (Color), MIT, https://github.com/microsoft/fluentui-system-icons
   Przekolorowane na pięć barw marki (--fh: turkus, złoto, lazur, fiolet, koral); sąsiednie pozycje nigdy w tej samej. */
const NICO={
  overview:'<svg class="fc" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false" style="--fh:172"><path d="M3 5.25C3 4.00736 4.00736 3 5.25 3H10.25C11.4926 3 12.5 4.00736 12.5 5.25V11C12.5 11.5523 12.0523 12 11.5 12H4C3.44772 12 3 11.5523 3 11V5.25Z" fill="url(#fc-overview-0)"/><path d="M18.75 11.5C19.9926 11.5 21 12.5074 21 13.75V18.75C21 19.9926 19.9926 21 18.75 21H13C12.4477 21 12 20.5523 12 20L12 12.5C12 11.9477 12.4477 11.5 13 11.5L18.75 11.5Z" fill="url(#fc-overview-1)"/><path d="M12.5 20C12.5 20.5523 12.0523 21 11.5 21L5.25 21C4.00736 21 3 19.9926 3 18.75L3 12.5C3 11.9477 3.44772 11.5 4 11.5L11.5 11.5C12.0523 11.5 12.5 11.9477 12.5 12.5L12.5 20Z" fill="url(#fc-overview-2)"/><path d="M15.4103 2.15901C16.2889 1.28033 17.7136 1.28033 18.5922 2.15901L21.8435 5.41027C22.7222 6.28895 22.7222 7.71357 21.8435 8.59225L18.5922 11.8435C17.7136 12.7222 16.2889 12.7222 15.4103 11.8435L12.159 8.59225C11.2803 7.71357 11.2803 6.28895 12.159 5.41027L15.4103 2.15901Z" fill="url(#fc-overview-3)"/><defs><linearGradient id="fc-overview-0" x1="3" y1="3" x2="11.9869" y2="12.4861" gradientUnits="userSpaceOnUse"><stop stop-color="#B9C0C7"/><stop offset="1" stop-color="#889096"/></linearGradient><linearGradient id="fc-overview-1" x1="21" y1="20.3214" x2="12.1914" y2="11.9765" gradientUnits="userSpaceOnUse"><stop stop-color="#63686E"/><stop offset="1" stop-color="#889096"/></linearGradient><linearGradient id="fc-overview-2" x1="3" y1="11.5" x2="12.5" y2="17.6071" gradientUnits="userSpaceOnUse"><stop stop-color="#55595E"/><stop offset="1" stop-color="#383B3D"/></linearGradient><linearGradient id="fc-overview-3" x1="20.5646" y1="10.0015" x2="14.3849" y2="2.38036" gradientUnits="userSpaceOnUse"><stop stop-color="#3FCFB9"/><stop offset="1" stop-color="#53D4C3"/></linearGradient></defs></svg>',
  leads:'<svg class="fc" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false" style="--fh:262"><path d="M20.2503 10C21.2168 10 22.0003 10.7835 22.0003 11.75V15C22.0003 17.1004 20.3814 18.8228 18.3232 18.9872C18.2167 18.9957 18.109 19 18.0003 19C17.8667 19 17.7345 18.9934 17.6042 18.9806C15.5805 18.7818 14 17.0749 14 14.9988V11.75C14 10.8318 14.7071 10.0788 15.6065 10.0058L20.2503 10Z" fill="url(#fc-leads-0)"/><path d="M20.2503 10C21.2168 10 22.0003 10.7835 22.0003 11.75V15C22.0003 17.1004 20.3814 18.8228 18.3232 18.9872C18.2167 18.9957 18.109 19 18.0003 19C17.8667 19 17.7345 18.9934 17.6042 18.9806C15.5805 18.7818 14 17.0749 14 14.9988V11.75C14 10.8318 14.7071 10.0788 15.6065 10.0058L20.2503 10Z" fill="url(#fc-leads-1)" fill-opacity="0.5"/><path d="M8.25033 10C9.21683 10 10.0003 10.7835 10.0003 11.75V15C10.0003 17.1004 8.38136 18.8228 6.32321 18.9872C6.21671 18.9957 6.10903 19 6.00033 19C5.86667 19 5.73454 18.9934 5.60425 18.9806C3.58046 18.7818 2 17.0749 2 14.9988V11.75C2 10.8318 2.70711 10.0788 3.60647 10.0058L8.25033 10Z" fill="url(#fc-leads-2)"/><path d="M8.25033 10C9.21683 10 10.0003 10.7835 10.0003 11.75V15C10.0003 17.1004 8.38136 18.8228 6.32321 18.9872C6.21671 18.9957 6.10903 19 6.00033 19C5.86667 19 5.73454 18.9934 5.60425 18.9806C3.58046 18.7818 2 17.0749 2 14.9988V11.75C2 10.8318 2.70711 10.0788 3.60647 10.0058L8.25033 10Z" fill="url(#fc-leads-3)" fill-opacity="0.5"/><path d="M14.7541 10C15.7205 10 16.5041 10.7835 16.5041 11.75V16.499C16.5041 18.9848 14.4889 21 12.003 21C9.51714 21 7.50195 18.9848 7.50195 16.499V11.75C7.50195 10.7835 8.28545 10 9.25195 10H14.7541Z" fill="url(#fc-leads-4)"/><path d="M14.7541 10C15.7205 10 16.5041 10.7835 16.5041 11.75V16.499C16.5041 18.9848 14.4889 21 12.003 21C9.51714 21 7.50195 18.9848 7.50195 16.499V11.75C7.50195 10.7835 8.28545 10 9.25195 10H14.7541Z" fill="url(#fc-leads-5)"/><path d="M18.5 4C19.8807 4 21 5.11929 21 6.5C21 7.88071 19.8807 9 18.5 9C17.1193 9 16 7.88071 16 6.5C16 5.11929 17.1193 4 18.5 4Z" fill="url(#fc-leads-6)"/><path d="M5.5 4C6.88071 4 8 5.11929 8 6.5C8 7.88071 6.88071 9 5.5 9C4.11929 9 3 7.88071 3 6.5C3 5.11929 4.11929 4 5.5 4Z" fill="url(#fc-leads-7)"/><path d="M12 3C13.6569 3 15 4.34315 15 6C15 7.65685 13.6569 9 12 9C10.3431 9 9 7.65685 9 6C9 4.34315 10.3431 3 12 3Z" fill="url(#fc-leads-8)"/><defs><linearGradient id="fc-leads-0" x1="15.9025" y1="11.1964" x2="20.7033" y2="18.0107" gradientUnits="userSpaceOnUse"><stop offset="0.125321" stop-color="#7E54C9"/><stop offset="1" stop-color="#5B36A9"/></linearGradient><radialGradient id="fc-leads-1" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(12.7427 14.2891) scale(6.43822 12.2867)"><stop offset="0.432701" stop-color="#51319B"/><stop offset="1" stop-color="#51319B" stop-opacity="0"/></radialGradient><linearGradient id="fc-leads-2" x1="3.90251" y1="11.1964" x2="8.70327" y2="18.0107" gradientUnits="userSpaceOnUse"><stop offset="0.125321" stop-color="#AE8FDB"/><stop offset="1" stop-color="#7E54C9"/></linearGradient><radialGradient id="fc-leads-3" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(12.592 14.2891) rotate(180) scale(7.12497 13.5973)"><stop offset="0.432701" stop-color="#51319B"/><stop offset="1" stop-color="#51319B" stop-opacity="0"/></radialGradient><linearGradient id="fc-leads-4" x1="9.64269" y1="11.4623" x2="15.6573" y2="19.3219" gradientUnits="userSpaceOnUse"><stop offset="0.125321" stop-color="#C3AAE4"/><stop offset="1" stop-color="#AE8FDB"/></linearGradient><linearGradient id="fc-leads-5" x1="12.003" y1="8.69048" x2="21.131" y2="22.6477" gradientUnits="userSpaceOnUse"><stop stop-color="#9069D0" stop-opacity="0"/><stop offset="1" stop-color="#A482D8"/></linearGradient><linearGradient id="fc-leads-6" x1="17.189" y1="4.66468" x2="19.7372" y2="8.73356" gradientUnits="userSpaceOnUse"><stop offset="0.125321" stop-color="#7E54C9"/><stop offset="1" stop-color="#5B36A9"/></linearGradient><linearGradient id="fc-leads-7" x1="4.18902" y1="4.66468" x2="6.7372" y2="8.73356" gradientUnits="userSpaceOnUse"><stop offset="0.125321" stop-color="#AE8FDB"/><stop offset="1" stop-color="#7E54C9"/></linearGradient><linearGradient id="fc-leads-8" x1="10.4268" y1="3.79761" x2="13.4846" y2="8.68027" gradientUnits="userSpaceOnUse"><stop offset="0.125321" stop-color="#C3AAE4"/><stop offset="1" stop-color="#AE8FDB"/></linearGradient></defs></svg>',
  clients:'<svg class="fc" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false" style="--fh:212"><path d="M17.7541 14C18.9961 14 20.0029 15.0069 20.0029 16.2489V17.1673C20.0029 17.7407 19.8237 18.2997 19.4903 18.7662C17.9445 20.9295 15.4202 22.0012 11.9999 22.0012C8.57891 22.0012 6.05595 20.929 4.51379 18.7646C4.18182 18.2987 4.00342 17.7409 4.00342 17.1689V16.2489C4.00342 15.0069 5.01027 14 6.25229 14H17.7541Z" fill="url(#fc-clients-0)"/><path d="M17.7541 14C18.9961 14 20.0029 15.0069 20.0029 16.2489V17.1673C20.0029 17.7407 19.8237 18.2997 19.4903 18.7662C17.9445 20.9295 15.4202 22.0012 11.9999 22.0012C8.57891 22.0012 6.05595 20.929 4.51379 18.7646C4.18182 18.2987 4.00342 17.7409 4.00342 17.1689V16.2489C4.00342 15.0069 5.01027 14 6.25229 14H17.7541Z" fill="url(#fc-clients-1)"/><path d="M12.0005 2.00464C14.7619 2.00464 17.0005 4.24321 17.0005 7.00464C17.0005 9.76606 14.7619 12.0046 12.0005 12.0046C9.23906 12.0046 7.00049 9.76606 7.00049 7.00464C7.00049 4.24321 9.23906 2.00464 12.0005 2.00464Z" fill="url(#fc-clients-2)"/><defs><linearGradient id="fc-clients-0" x1="7.80816" y1="15.0636" x2="10.3936" y2="23.3188" gradientUnits="userSpaceOnUse"><stop offset="0.125321" stop-color="#87AEE3"/><stop offset="1" stop-color="#498BD4"/></linearGradient><linearGradient id="fc-clients-1" x1="12.0032" y1="13.0475" x2="15.6233" y2="26.5729" gradientUnits="userSpaceOnUse"><stop stop-color="#5F97DA" stop-opacity="0"/><stop offset="1" stop-color="#7AA6E0"/></linearGradient><linearGradient id="fc-clients-2" x1="9.37853" y1="3.334" x2="14.4749" y2="11.4718" gradientUnits="userSpaceOnUse"><stop offset="0.125321" stop-color="#87AEE3"/><stop offset="1" stop-color="#498BD4"/></linearGradient></defs></svg>',
  accounts:'<svg class="fc" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false" style="--fh:12"><path fill-rule="evenodd" clip-rule="evenodd" d="M13.75 2C14.9926 2 16 3.00736 16 4.25V6L12 8.30957L8 6V4.25C8 3.00736 9.00736 2 10.25 2H13.75ZM10.25 3.5C9.83579 3.5 9.5 3.83579 9.5 4.25V6H14.5V4.25C14.5 3.83579 14.1642 3.5 13.75 3.5H10.25Z" fill="url(#fc-accounts-0)"/><path d="M3 11H21V16.75C21 18.5449 19.5449 20 17.75 20H6.25C4.45508 20 3 18.5449 3 16.75V11Z" fill="url(#fc-accounts-1)"/><path d="M3 11H21V16.75C21 18.5449 19.5449 20 17.75 20H6.25C4.45508 20 3 18.5449 3 16.75V11Z" fill="url(#fc-accounts-2)"/><path d="M3 9.25C3 7.45507 4.45507 6 6.25 6H17.75C19.5449 6 21 7.45507 21 9.25V12.25C21 13.2165 20.2165 14 19.25 14H4.75C3.7835 14 3 13.2165 3 12.25V9.25Z" fill="url(#fc-accounts-3)"/><path d="M13 11H11C10.4477 11 10 11.4477 10 12V14C10 14.5523 10.4477 15 11 15H13C13.5523 15 14 14.5523 14 14V12C14 11.4477 13.5523 11 13 11Z" fill="url(#fc-accounts-4)"/><defs><linearGradient id="fc-accounts-0" x1="7.63695" y1="2.63096" x2="9.95049" y2="9.25272" gradientUnits="userSpaceOnUse"><stop stop-color="#BE4932"/><stop offset="1" stop-color="#A13B2B"/></linearGradient><linearGradient id="fc-accounts-1" x1="3.64286" y1="12.6875" x2="8.50461" y2="29.2657" gradientUnits="userSpaceOnUse"><stop stop-color="#CD5B41"/><stop offset="1" stop-color="#C14B33"/></linearGradient><radialGradient id="fc-accounts-2" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(12 11) rotate(90) scale(9 20.0637)"><stop offset="0.336754" stop-color="#A13B2B"/><stop offset="0.74691" stop-color="#D26F56" stop-opacity="0"/></radialGradient><linearGradient id="fc-accounts-3" x1="4.8" y1="6.33209" x2="13.6229" y2="16.3748" gradientUnits="userSpaceOnUse"><stop stop-color="#E1A490"/><stop offset="0.551691" stop-color="#D57960"/><stop offset="1" stop-color="#C54D35"/></linearGradient><linearGradient id="fc-accounts-4" x1="12" y1="11" x2="12" y2="15" gradientUnits="userSpaceOnUse"><stop stop-color="#E7B8A6"/><stop offset="0.843749" stop-color="#E3AB98"/></linearGradient></defs></svg>',
  activity:'<svg class="fc" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false" style="--fh:172"><path d="M18.8858 6.85687C19.241 7.06998 19.3562 7.53068 19.143 7.88586L16.143 12.8859C15.9299 13.241 15.4692 13.3562 15.114 13.1431C14.7589 12.93 14.6437 12.4693 14.8568 12.1141L17.8568 7.11412C18.0699 6.75893 18.5306 6.64376 18.8858 6.85687Z" fill="url(#fc-activity-0)"/><path d="M18.8858 6.85687C19.241 7.06998 19.3562 7.53068 19.143 7.88586L16.143 12.8859C15.9299 13.241 15.4692 13.3562 15.114 13.1431C14.7589 12.93 14.6437 12.4693 14.8568 12.1141L17.8568 7.11412C18.0699 6.75893 18.5306 6.64376 18.8858 6.85687Z" fill="url(#fc-activity-1)"/><path d="M18.8858 6.85687C19.241 7.06998 19.3562 7.53068 19.143 7.88586L16.143 12.8859C15.9299 13.241 15.4692 13.3562 15.114 13.1431C14.7589 12.93 14.6437 12.4693 14.8568 12.1141L17.8568 7.11412C18.0699 6.75893 18.5306 6.64376 18.8858 6.85687Z" fill="url(#fc-activity-2)"/><path d="M18.8858 6.85687C19.241 7.06998 19.3562 7.53068 19.143 7.88586L16.143 12.8859C15.9299 13.241 15.4692 13.3562 15.114 13.1431C14.7589 12.93 14.6437 12.4693 14.8568 12.1141L17.8568 7.11412C18.0699 6.75893 18.5306 6.64376 18.8858 6.85687Z" fill="url(#fc-activity-3)"/><path d="M13.6707 14.1646C13.856 14.5351 13.7058 14.9856 13.3353 15.1708L6.33533 18.6708C5.96485 18.8561 5.51434 18.7059 5.3291 18.3354C5.14386 17.9649 5.29403 17.5144 5.66451 17.3292L12.6645 13.8292C13.035 13.6439 13.4855 13.7941 13.6707 14.1646Z" fill="url(#fc-activity-4)"/><path d="M13.6707 14.1646C13.856 14.5351 13.7058 14.9856 13.3353 15.1708L6.33533 18.6708C5.96485 18.8561 5.51434 18.7059 5.3291 18.3354C5.14386 17.9649 5.29403 17.5144 5.66451 17.3292L12.6645 13.8292C13.035 13.6439 13.4855 13.7941 13.6707 14.1646Z" fill="url(#fc-activity-5)"/><path d="M13.6707 14.1646C13.856 14.5351 13.7058 14.9856 13.3353 15.1708L6.33533 18.6708C5.96485 18.8561 5.51434 18.7059 5.3291 18.3354C5.14386 17.9649 5.29403 17.5144 5.66451 17.3292L12.6645 13.8292C13.035 13.6439 13.4855 13.7941 13.6707 14.1646Z" fill="url(#fc-activity-6)"/><path d="M13.6707 14.1646C13.856 14.5351 13.7058 14.9856 13.3353 15.1708L6.33533 18.6708C5.96485 18.8561 5.51434 18.7059 5.3291 18.3354C5.14386 17.9649 5.29403 17.5144 5.66451 17.3292L12.6645 13.8292C13.035 13.6439 13.4855 13.7941 13.6707 14.1646Z" fill="url(#fc-activity-7)"/><circle cx="5" cy="18" r="3" fill="url(#fc-activity-8)"/><circle cx="14" cy="14" r="3" fill="url(#fc-activity-9)"/><circle cx="19" cy="6" r="3" fill="url(#fc-activity-10)"/><defs><linearGradient id="fc-activity-0" x1="5.24976" y1="6.74988" x2="21.2435" y2="22.1798" gradientUnits="userSpaceOnUse"><stop stop-color="#B9C0C7"/><stop offset="1" stop-color="#70777D"/></linearGradient><radialGradient id="fc-activity-1" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(3.81387 18.7498) rotate(16.1417) scale(5.23186 6.25119)"><stop offset="0.548597" stop-color="#70777D"/><stop offset="1" stop-color="#70777D" stop-opacity="0"/></radialGradient><radialGradient id="fc-activity-2" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(19.6086 5.65898) rotate(83.4185) scale(4.63728 5.41306)"><stop offset="0.548597" stop-color="#70777D"/><stop offset="1" stop-color="#70777D" stop-opacity="0"/></radialGradient><radialGradient id="fc-activity-3" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(13.9079 13.9) scale(4.67419 4.67272)"><stop offset="0.548597" stop-color="#70777D"/><stop offset="1" stop-color="#70777D" stop-opacity="0"/></radialGradient><linearGradient id="fc-activity-4" x1="5.24976" y1="6.74988" x2="21.2435" y2="22.1798" gradientUnits="userSpaceOnUse"><stop stop-color="#B9C0C7"/><stop offset="1" stop-color="#70777D"/></linearGradient><radialGradient id="fc-activity-5" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(3.81387 18.7498) rotate(16.1417) scale(5.23186 6.25119)"><stop offset="0.548597" stop-color="#70777D"/><stop offset="1" stop-color="#70777D" stop-opacity="0"/></radialGradient><radialGradient id="fc-activity-6" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(19.6086 5.65898) rotate(83.4185) scale(4.63728 5.41306)"><stop offset="0.548597" stop-color="#70777D"/><stop offset="1" stop-color="#70777D" stop-opacity="0"/></radialGradient><radialGradient id="fc-activity-7" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(13.9079 13.9) scale(4.67419 4.67272)"><stop offset="0.548597" stop-color="#70777D"/><stop offset="1" stop-color="#70777D" stop-opacity="0"/></radialGradient><linearGradient id="fc-activity-8" x1="2.75" y1="15.25" x2="9.20376" y2="22.8844" gradientUnits="userSpaceOnUse"><stop stop-color="#53D4C3"/><stop offset="1" stop-color="#2AAA92"/></linearGradient><linearGradient id="fc-activity-9" x1="17" y1="17" x2="7.4" y2="7.4" gradientUnits="userSpaceOnUse"><stop stop-color="#37CDB5"/><stop offset="0.640625" stop-color="#81DFD6"/></linearGradient><linearGradient id="fc-activity-10" x1="21.5" y1="7.9" x2="17.2" y2="3" gradientUnits="userSpaceOnUse"><stop stop-color="#4CD2BF"/><stop offset="1" stop-color="#81DFD6"/></linearGradient></defs></svg>',
  payouts:'<svg class="fc" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false" style="--fh:40"><path d="M12 22C15.866 22 19 20.2091 19 18V16H5V18C5 20.2091 8.13401 22 12 22Z" fill="url(#fc-payouts-0)"/><ellipse cx="12" cy="16" rx="7" ry="4" fill="url(#fc-payouts-1)" stroke="#8A5A16" stroke-width=".7"/><path d="M12 17C15.866 17 19 15.2091 19 13V11H5V13C5 15.2091 8.13401 17 12 17Z" fill="url(#fc-payouts-2)"/><ellipse cx="12" cy="11" rx="7" ry="4" fill="url(#fc-payouts-3)" stroke="#8A5A16" stroke-width=".7"/><path d="M12 12C15.866 12 19 10.2091 19 8V6H5V8C5 10.2091 8.13401 12 12 12Z" fill="url(#fc-payouts-4)"/><ellipse cx="12" cy="6" rx="7" ry="4" fill="url(#fc-payouts-5)" stroke="#8A5A16" stroke-width=".7"/><defs><linearGradient id="fc-payouts-0" x1="8.7133" y1="17.4724" x2="10.8409" y2="22.4422" gradientUnits="userSpaceOnUse"><stop stop-color="#C08A2C"/><stop offset="1" stop-color="#94631C"/></linearGradient><linearGradient id="fc-payouts-1" x1="19.02" y1="19.9969" x2="11.7413" y2="9.57683" gradientUnits="userSpaceOnUse"><stop stop-color="#F7E4A6"/><stop offset="1" stop-color="#E0AE45"/></linearGradient><linearGradient id="fc-payouts-2" x1="8.7133" y1="12.4724" x2="10.8409" y2="17.4422" gradientUnits="userSpaceOnUse"><stop stop-color="#C08A2C"/><stop offset="1" stop-color="#94631C"/></linearGradient><linearGradient id="fc-payouts-3" x1="19.02" y1="14.9969" x2="11.7413" y2="4.57683" gradientUnits="userSpaceOnUse"><stop stop-color="#F7E4A6"/><stop offset="1" stop-color="#E0AE45"/></linearGradient><linearGradient id="fc-payouts-4" x1="8.7133" y1="7.47241" x2="10.8409" y2="12.4422" gradientUnits="userSpaceOnUse"><stop stop-color="#C08A2C"/><stop offset="1" stop-color="#94631C"/></linearGradient><linearGradient id="fc-payouts-5" x1="19.02" y1="9.9969" x2="11.7413" y2="-0.423166" gradientUnits="userSpaceOnUse"><stop stop-color="#F7E4A6"/><stop offset="1" stop-color="#E0AE45"/></linearGradient></defs></svg>',
  kyc:'<svg class="fc" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false" style="--fh:212"><path d="M3 5.75C3 5.33579 3.33579 5 3.75 5C6.41341 5 9.00797 4.05652 11.55 2.15C11.8167 1.95 12.1833 1.95 12.45 2.15C14.992 4.05652 17.5866 5 20.25 5C20.6642 5 21 5.33579 21 5.75V11C21 16.0012 18.0424 19.6757 12.2749 21.9478C12.0982 22.0174 11.9018 22.0174 11.7251 21.9478C5.95756 19.6757 3 16.0012 3 11V5.75Z" fill="url(#fc-kyc-0)"/><path d="M3 5.75C3 5.33579 3.33579 5 3.75 5C6.41341 5 9.00797 4.05652 11.55 2.15C11.8167 1.95 12.1833 1.95 12.45 2.15C14.992 4.05652 17.5866 5 20.25 5C20.6642 5 21 5.33579 21 5.75V11C21 16.0012 18.0424 19.6757 12.2749 21.9478C12.0982 22.0174 11.9018 22.0174 11.7251 21.9478C5.95756 19.6757 3 16.0012 3 11V5.75Z" fill="url(#fc-kyc-1)" fill-opacity="0.5"/><path d="M17.5 12C20.5376 12 23 14.4624 23 17.5C23 20.5376 20.5376 23 17.5 23C14.4624 23 12 20.5376 12 17.5C12 14.4624 14.4624 12 17.5 12Z" fill="url(#fc-kyc-2)"/><path fill-rule="evenodd" clip-rule="evenodd" d="M20.8536 15.1464C21.0488 15.3417 21.0488 15.6583 20.8536 15.8536L16.8536 19.8536C16.6583 20.0488 16.3417 20.0488 16.1464 19.8536L14.1464 17.8536C13.9512 17.6583 13.9512 17.3417 14.1464 17.1464C14.3417 16.9512 14.6583 16.9512 14.8536 17.1464L16.5 18.7929L20.1464 15.1464C20.3417 14.9512 20.6583 14.9512 20.8536 15.1464Z" fill="url(#fc-kyc-3)"/><defs><radialGradient id="fc-kyc-0" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(-4.07143 -9.25) rotate(54.4973) scale(47.5993 42.0478)"><stop offset="0.337728" stop-color="#3D85D1"/><stop offset="0.529425" stop-color="#5290D6"/><stop offset="0.682436" stop-color="#5A94D8"/><stop offset="0.860903" stop-color="#2E7AC6"/></radialGradient><radialGradient id="fc-kyc-1" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(17.7857 18.875) rotate(90) scale(8.125 8.35714)"><stop offset="0.5" stop-color="#2769A5"/><stop offset="1" stop-color="#2769A5" stop-opacity="0"/></radialGradient><linearGradient id="fc-kyc-2" x1="12.3929" y1="14.0625" x2="19.9842" y2="21.9496" gradientUnits="userSpaceOnUse"><stop stop-color="#4E8DD5"/><stop offset="1" stop-color="#2769A5"/></linearGradient><linearGradient id="fc-kyc-3" x1="15.3125" y1="15.51" x2="16.4497" y2="21.1303" gradientUnits="userSpaceOnUse"><stop stop-color="white"/><stop offset="1" stop-color="#A4C0EA"/></linearGradient></defs></svg>',
  tickets:'<svg class="fc" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false" style="--fh:262"><path fill-rule="evenodd" clip-rule="evenodd" d="M22 13.5C22 9.35786 18.6421 6 14.5 6C10.3579 6 7 9.35786 7 13.5C7 17.6421 10.3579 21 14.5 21C15.5997 21 16.6459 20.7628 17.5886 20.3363C18.8468 20.6267 20.2018 20.8765 20.8251 20.9875C21.5127 21.1099 22.1116 20.5063 21.9783 19.8173C21.8605 19.2085 21.5988 17.9 21.2966 16.6749C21.748 15.71 22 14.6335 22 13.5ZM14.5171 18H14.4827C14.4884 18.0001 14.4941 18.0001 14.4999 18.0001C14.5056 18.0001 14.5114 18.0001 14.5171 18Z" fill="url(#fc-tickets-0)"/><path fill-rule="evenodd" clip-rule="evenodd" d="M2 10.5C2 6.35786 5.35791 3 9.5 3C13.6421 3 17 6.35786 17 10.5C17 14.6421 13.6421 18 9.5 18C8.40027 18 7.35413 17.7628 6.41138 17.3363C5.1532 17.6267 3.79822 17.8765 3.17493 17.9875C2.4873 18.1099 1.88843 17.5063 2.02173 16.8173C2.13953 16.2085 2.40125 14.9 2.70337 13.6749C2.25195 12.71 2 11.6335 2 10.5ZM9.48291 15H9.51733C9.5116 15.0001 9.50586 15.0001 9.50012 15.0001C9.49438 15.0001 9.48865 15.0001 9.48291 15Z" fill="url(#fc-tickets-1)"/><defs><radialGradient id="fc-tickets-0" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(11.0266 10.0047) rotate(49.2441) scale(10.5735 10.5821)"><stop offset="0.63" stop-color="#5E37AF"/><stop offset="0.85" stop-color="#7D53C9"/><stop offset="1" stop-color="#8C65CE"/></radialGradient><linearGradient id="fc-tickets-1" x1="2" y1="3" x2="17.0034" y2="18" gradientUnits="userSpaceOnUse"><stop stop-color="#7449C5"/><stop offset="1" stop-color="#7449C5"/></linearGradient></defs></svg>',
  orders:'<svg class="fc" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false" style="--fh:172"><path d="M15 14H21V17.75C21 19.5449 19.5449 21 17.75 21H15V14Z" fill="url(#fc-orders-0)"/><path d="M3 5.25C3 4.00736 4.00736 3 5.25 3H14.75C15.9926 3 17 4.00736 17 5.25V21H6.25C4.45507 21 3 19.5449 3 17.75V5.25Z" fill="url(#fc-orders-1)"/><path d="M6.5 7.75C6.5 7.33579 6.83579 7 7.25 7H12.75C13.1642 7 13.5 7.33579 13.5 7.75C13.5 8.16421 13.1642 8.5 12.75 8.5H7.25C6.83579 8.5 6.5 8.16421 6.5 7.75Z" fill="url(#fc-orders-2)"/><path d="M6.5 7.75C6.5 7.33579 6.83579 7 7.25 7H12.75C13.1642 7 13.5 7.33579 13.5 7.75C13.5 8.16421 13.1642 8.5 12.75 8.5H7.25C6.83579 8.5 6.5 8.16421 6.5 7.75Z" fill="url(#fc-orders-3)"/><path d="M6.5 11.75C6.5 11.3358 6.83579 11 7.25 11H12.75C13.1642 11 13.5 11.3358 13.5 11.75C13.5 12.1642 13.1642 12.5 12.75 12.5H7.25C6.83579 12.5 6.5 12.1642 6.5 11.75Z" fill="url(#fc-orders-4)"/><path d="M6.5 11.75C6.5 11.3358 6.83579 11 7.25 11H12.75C13.1642 11 13.5 11.3358 13.5 11.75C13.5 12.1642 13.1642 12.5 12.75 12.5H7.25C6.83579 12.5 6.5 12.1642 6.5 11.75Z" fill="url(#fc-orders-5)"/><path d="M6.5 15.75C6.5 15.3358 6.83579 15 7.25 15H10.25C10.6642 15 11 15.3358 11 15.75C11 16.1642 10.6642 16.5 10.25 16.5H7.25C6.83579 16.5 6.5 16.1642 6.5 15.75Z" fill="url(#fc-orders-6)"/><path d="M6.5 15.75C6.5 15.3358 6.83579 15 7.25 15H10.25C10.6642 15 11 15.3358 11 15.75C11 16.1642 10.6642 16.5 10.25 16.5H7.25C6.83579 16.5 6.5 16.1642 6.5 15.75Z" fill="url(#fc-orders-7)"/><defs><linearGradient id="fc-orders-0" x1="21" y1="16.8" x2="15.346" y2="18.1988" gradientUnits="userSpaceOnUse"><stop stop-color="#33CCB4"/><stop offset="1" stop-color="#2AA78F"/></linearGradient><linearGradient id="fc-orders-1" x1="5.54545" y1="3.64286" x2="11.3782" y2="20.9645" gradientUnits="userSpaceOnUse"><stop stop-color="#89E1D9"/><stop offset="0.644682" stop-color="#79DDD3"/><stop offset="1" stop-color="#4CD2BF"/></linearGradient><linearGradient id="fc-orders-2" x1="5.6" y1="15" x2="6.38285" y2="17.8183" gradientUnits="userSpaceOnUse"><stop stop-color="#4CD2BF"/><stop offset="1" stop-color="#2AA78F"/></linearGradient><linearGradient id="fc-orders-3" x1="5.1" y1="7" x2="14.6408" y2="15.436" gradientUnits="userSpaceOnUse"><stop stop-color="#4CD2BF"/><stop offset="1" stop-color="#2AA78F"/></linearGradient><linearGradient id="fc-orders-4" x1="5.6" y1="15" x2="6.38285" y2="17.8183" gradientUnits="userSpaceOnUse"><stop stop-color="#4CD2BF"/><stop offset="1" stop-color="#2AA78F"/></linearGradient><linearGradient id="fc-orders-5" x1="5.1" y1="7" x2="14.6408" y2="15.436" gradientUnits="userSpaceOnUse"><stop stop-color="#4CD2BF"/><stop offset="1" stop-color="#2AA78F"/></linearGradient><linearGradient id="fc-orders-6" x1="5.6" y1="15" x2="6.38285" y2="17.8183" gradientUnits="userSpaceOnUse"><stop stop-color="#4CD2BF"/><stop offset="1" stop-color="#2AA78F"/></linearGradient><linearGradient id="fc-orders-7" x1="5.1" y1="7" x2="14.6408" y2="15.436" gradientUnits="userSpaceOnUse"><stop stop-color="#4CD2BF"/><stop offset="1" stop-color="#2AA78F"/></linearGradient></defs></svg>',
  offers:'<svg class="fc" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false" style="--fh:12"><path d="M5.25 4C3.45507 4 2 5.45507 2 7.25V15.75C2 17.5449 3.45507 19 5.25 19H18.75C20.5449 19 22 17.5449 22 15.75V7.25C22 5.45507 20.5449 4 18.75 4H5.25Z" fill="#CECECE"/><path d="M5.25 4C3.45507 4 2 5.45507 2 7.25V15.75C2 17.5449 3.45507 19 5.25 19H18.75C20.5449 19 22 17.5449 22 15.75V7.25C22 5.45507 20.5449 4 18.75 4H5.25Z" fill="url(#fc-offers-0)"/><path d="M7.98594 9.99999L8 3.99823L9.5 4.00175L9.48594 9.99999H22V11.5H9.48242L9.46484 19.0017L7.96485 18.9982L7.98242 11.5H2V9.99999H7.98594Z" fill="black"/><path d="M7.98594 9.99999L8 3.99823L9.5 4.00175L9.48594 9.99999H22V11.5H9.48242L9.46484 19.0017L7.96485 18.9982L7.98242 11.5H2V9.99999H7.98594Z" fill="url(#fc-offers-1)"/><path fill-rule="evenodd" clip-rule="evenodd" d="M6.94004 11.4993C5.58703 11.4675 4.5 10.3607 4.5 9C4.5 7.61929 5.61929 6.5 7 6.5C7.68136 6.5 8.29906 6.77258 8.75 7.21464C9.20094 6.77258 9.81864 6.5 10.5 6.5C11.8807 6.5 13 7.61929 13 9C13 10.3607 11.913 11.4675 10.56 11.4993L12.2803 13.2197C12.5732 13.5126 12.5732 13.9874 12.2803 14.2803C11.9874 14.5732 11.5126 14.5732 11.2197 14.2803L8.75 11.8107L6.28033 14.2803C5.98744 14.5732 5.51256 14.5732 5.21967 14.2803C4.92678 13.9874 4.92678 13.5126 5.21967 13.2197L6.94004 11.4993ZM7 8C6.44772 8 6 8.44772 6 9C6 9.55228 6.44772 10 7 10H8V9C8 8.44772 7.55228 8 7 8ZM10.5 10H9.5V9C9.5 8.44772 9.94772 8 10.5 8C11.0523 8 11.5 8.44772 11.5 9C11.5 9.55228 11.0523 10 10.5 10Z" fill="#515151"/><path fill-rule="evenodd" clip-rule="evenodd" d="M6.94004 11.4993C5.58703 11.4675 4.5 10.3607 4.5 9C4.5 7.61929 5.61929 6.5 7 6.5C7.68136 6.5 8.29906 6.77258 8.75 7.21464C9.20094 6.77258 9.81864 6.5 10.5 6.5C11.8807 6.5 13 7.61929 13 9C13 10.3607 11.913 11.4675 10.56 11.4993L12.2803 13.2197C12.5732 13.5126 12.5732 13.9874 12.2803 14.2803C11.9874 14.5732 11.5126 14.5732 11.2197 14.2803L8.75 11.8107L6.28033 14.2803C5.98744 14.5732 5.51256 14.5732 5.21967 14.2803C4.92678 13.9874 4.92678 13.5126 5.21967 13.2197L6.94004 11.4993ZM7 8C6.44772 8 6 8.44772 6 9C6 9.55228 6.44772 10 7 10H8V9C8 8.44772 7.55228 8 7 8ZM10.5 10H9.5V9C9.5 8.44772 9.94772 8 10.5 8C11.0523 8 11.5 8.44772 11.5 9C11.5 9.55228 11.0523 10 10.5 10Z" fill="url(#fc-offers-2)"/><defs><linearGradient id="fc-offers-0" x1="2" y1="-0.6875" x2="14.4103" y2="24.3659" gradientUnits="userSpaceOnUse"><stop offset="0.125321" stop-color="#D4745B"/><stop offset="0.468144" stop-color="#D8846C"/><stop offset="1" stop-color="#B0432F"/></linearGradient><radialGradient id="fc-offers-1" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(9.5 11.5) scale(25.625 17.0873)"><stop stop-color="#D4765E"/><stop offset="0.378049" stop-color="#CD5B41"/></radialGradient><linearGradient id="fc-offers-2" x1="9.03333" y1="-16.9285" x2="8.45711" y2="23.0712" gradientUnits="userSpaceOnUse"><stop stop-color="#D8856E"/><stop offset="0.80352" stop-color="#CD5B41"/></linearGradient></defs></svg>',
  pool:'<svg class="fc" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false" style="--fh:212"><path d="M6.25391 16L12 15.4688L17.7539 16H17.8187C17.9386 16 18.0575 16.0216 18.1698 16.0637L21.2949 17.2356C21.7181 17.3943 21.9988 17.7983 22 18.25H2C2 17.7989 2.27984 17.3951 2.70225 17.2367L5.83021 16.0637C5.94249 16.0216 6.06142 16 6.18133 16H6.25391Z" fill="url(#fc-pool-0)"/><path d="M2.75 17.5C2.33579 17.5 2 17.8358 2 18.25C2 18.6642 2.33579 19 2.75 19H21.25C21.6642 19 22 18.6642 22 18.25C22 17.8358 21.6642 17.5 21.25 17.5H2.75Z" fill="url(#fc-pool-1)"/><path d="M4 6.25C4 5.00736 5.00736 4 6.25 4H17.75C18.9926 4 20 5.00736 20 6.25V13.75C20 14.9926 18.9926 16 17.75 16H6.25C5.00736 16 4 14.9926 4 13.75V6.25Z" fill="url(#fc-pool-2)"/><defs><linearGradient id="fc-pool-0" x1="22" y1="18.9122" x2="20.7655" y2="12.2542" gradientUnits="userSpaceOnUse"><stop stop-color="#63686E"/><stop offset="1" stop-color="#889096"/></linearGradient><linearGradient id="fc-pool-1" x1="22" y1="18.8929" x2="21.7922" y2="16.1227" gradientUnits="userSpaceOnUse"><stop stop-color="#889096"/><stop offset="1" stop-color="#AAB3BD"/></linearGradient><linearGradient id="fc-pool-2" x1="15.2" y1="4" x2="15.9497" y2="17.7217" gradientUnits="userSpaceOnUse"><stop stop-color="#88AEE3"/><stop offset="1" stop-color="#6A9DDC"/></linearGradient></defs></svg>',
  mail:'<svg class="fc" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false" style="--fh:262"><path d="M22 7.5L22.0001 16.75C22.0001 18.483 20.6437 19.8992 18.9345 19.9948L18.7501 20H5.25012C3.51709 20 2.10088 18.6435 2.00527 16.9344L2.00012 16.75L2 7.5L11.652 12.5564C11.87 12.6705 12.13 12.6705 12.348 12.5564L22 7.5Z" fill="#855CCC"/><path d="M22 7.5L22.0001 16.75C22.0001 18.483 20.6437 19.8992 18.9345 19.9948L18.7501 20H5.25012C3.51709 20 2.10088 18.6435 2.00527 16.9344L2.00012 16.75L2 7.5L11.652 12.5564C11.87 12.6705 12.13 12.6705 12.348 12.5564L22 7.5Z" fill="url(#fc-mail-0)"/><path d="M22 7.5L22.0001 16.75C22.0001 18.483 20.6437 19.8992 18.9345 19.9948L18.7501 20H5.25012C3.51709 20 2.10088 18.6435 2.00527 16.9344L2.00012 16.75L2 7.5L11.652 12.5564C11.87 12.6705 12.13 12.6705 12.348 12.5564L22 7.5Z" fill="url(#fc-mail-1)"/><path d="M22 7.5L22.0001 16.75C22.0001 18.483 20.6437 19.8992 18.9345 19.9948L18.7501 20H5.25012C3.51709 20 2.10088 18.6435 2.00527 16.9344L2.00012 16.75L2 7.5L11.652 12.5564C11.87 12.6705 12.13 12.6705 12.348 12.5564L22 7.5Z" fill="url(#fc-mail-2)" fill-opacity="0.75"/><path d="M22 7.5L22.0001 16.75C22.0001 18.483 20.6437 19.8992 18.9345 19.9948L18.7501 20H5.25012C3.51709 20 2.10088 18.6435 2.00527 16.9344L2.00012 16.75L2 7.5L11.652 12.5564C11.87 12.6705 12.13 12.6705 12.348 12.5564L22 7.5Z" fill="url(#fc-mail-3)" fill-opacity="0.7"/><path d="M2 7.86L11.652 12.9164C11.87 13.0305 12.13 13.0305 12.348 12.9164L22 7.86V7.25002C22 5.4551 20.5449 4.00002 18.75 4.00002L5.25 4C3.45508 4 2 5.45507 2 7.25V7.86Z" fill="url(#fc-mail-4)"/><defs><linearGradient id="fc-mail-0" x1="14.5391" y1="9.95028" x2="20.0046" y2="20.515" gradientUnits="userSpaceOnUse"><stop offset="0.19865" stop-color="#633AB6" stop-opacity="0"/><stop offset="0.430619" stop-color="#633AB6"/></linearGradient><linearGradient id="fc-mail-1" x1="9.1429" y1="8.81579" x2="3.82831" y2="20.8653" gradientUnits="userSpaceOnUse"><stop offset="0.191319" stop-color="#633AB6" stop-opacity="0"/><stop offset="0.430619" stop-color="#633AB6"/></linearGradient><linearGradient id="fc-mail-2" x1="17.2735" y1="14.9574" x2="18.1428" y2="21.1514" gradientUnits="userSpaceOnUse"><stop stop-color="#7449C5" stop-opacity="0"/><stop offset="1" stop-color="#7449C5"/></linearGradient><linearGradient id="fc-mail-3" x1="15.0953" y1="9.03508" x2="16.6812" y2="21.6434" gradientUnits="userSpaceOnUse"><stop offset="0.53288" stop-color="#AF8FDC" stop-opacity="0"/><stop offset="1" stop-color="#AF8FDC"/></linearGradient><linearGradient id="fc-mail-4" x1="7.94161" y1="1.15063" x2="13.98" y2="17.089" gradientUnits="userSpaceOnUse"><stop stop-color="#AF8FDC"/><stop offset="0.461792" stop-color="#855CCC"/><stop offset="1" stop-color="#9873D3"/></linearGradient></defs></svg>',
  telegram:'<svg class="fc" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false" style="--fh:212"><path d="M5.57 12L4.4458 9L13.5888 11.0236C14.634 11.255 14.634 12.745 13.5888 12.9764L4.4458 15.0001L5.57 12Z" fill="url(#fc-telegram-0)"/><path d="M12.8147 12.1974L5.28344 13.4526C5.10705 13.482 4.95979 13.6034 4.89723 13.7709L2.29933 20.7283C2.05066 21.3678 2.72008 21.9778 3.33375 21.671L21.3337 12.671C21.8865 12.3946 21.8865 11.6057 21.3337 11.3293L3.33375 2.32933C2.72008 2.0225 2.05066 2.63254 2.29933 3.27199L4.89723 10.2294C4.95979 10.3969 5.10705 10.5183 5.28344 10.5477L12.8147 11.8029C12.9236 11.821 12.9972 11.9241 12.9791 12.033C12.965 12.1173 12.899 12.1834 12.8147 12.1974Z" fill="url(#fc-telegram-1)"/><path d="M12.8147 12.1974L5.28344 13.4526C5.10705 13.482 4.95979 13.6034 4.89723 13.7709L2.29933 20.7283C2.05066 21.3678 2.72008 21.9778 3.33375 21.671L21.3337 12.671C21.8865 12.3946 21.8865 11.6057 21.3337 11.3293L3.33375 2.32933C2.72008 2.0225 2.05066 2.63254 2.29933 3.27199L4.89723 10.2294C4.95979 10.3969 5.10705 10.5183 5.28344 10.5477L12.8147 11.8029C12.9236 11.821 12.9972 11.9241 12.9791 12.033C12.965 12.1173 12.899 12.1834 12.8147 12.1974Z" fill="url(#fc-telegram-2)"/><defs><radialGradient id="fc-telegram-0" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(1.49365 12.0001) scale(8.00635 0.89286)"><stop stop-color="#2E78C2"/><stop offset="1" stop-color="#2D76BE"/></radialGradient><linearGradient id="fc-telegram-1" x1="2.24609" y1="-5.67642" x2="18.9519" y2="16.5179" gradientUnits="userSpaceOnUse"><stop stop-color="#6098DA"/><stop offset="1" stop-color="#2E78C2"/></linearGradient><linearGradient id="fc-telegram-2" x1="11.9972" y1="7.50481" x2="17.0705" y2="21.2291" gradientUnits="userSpaceOnUse"><stop offset="0.125345" stop-color="#A4C0EA" stop-opacity="0"/><stop offset="0.768599" stop-color="#88AEE3" stop-opacity="0.7"/></linearGradient></defs></svg>',
  telemetry:'<svg class="fc" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false" style="--fh:172"><path d="M15 6C14.4477 6 14 6.44772 14 7C14 7.55228 14.4477 8 15 8H17.0858L13.25 11.8358L11.4571 10.0429C11.0666 9.65237 10.4334 9.65237 10.0429 10.0429L6.79289 13.2929C6.40237 13.6834 6.40237 14.3166 6.79289 14.7071C7.18342 15.0976 7.81658 15.0976 8.20711 14.7071L10.75 12.1642L12.5429 13.9571C12.9334 14.3476 13.5666 14.3476 13.9571 13.9571L18.5007 9.41353L18.5 11.4997C18.4998 12.052 18.9474 12.4998 19.4997 12.5C20.052 12.5002 20.4998 12.0526 20.5 11.5003L20.5015 7.00033C20.5016 6.73505 20.3962 6.48062 20.2087 6.29301C20.0211 6.1054 19.7667 6 19.5015 6H15Z" fill="url(#fc-telemetry-0)"/><path d="M5 4C5 3.44772 4.55228 3 4 3C3.44772 3 3 3.44772 3 4V17.5C3 19.433 4.567 21 6.5 21H20C20.5523 21 21 20.5523 21 20C21 19.4477 20.5523 19 20 19H6.5C5.67157 19 5 18.3284 5 17.5V4Z" fill="url(#fc-telemetry-1)"/><defs><linearGradient id="fc-telemetry-0" x1="5.42296" y1="14.5" x2="24.4583" y2="7.09661" gradientUnits="userSpaceOnUse"><stop stop-color="#3FCFB9"/><stop offset="0.445478" stop-color="#89E1D9"/><stop offset="0.956907" stop-color="#68D9CC"/></linearGradient><linearGradient id="fc-telemetry-1" x1="19.3125" y1="4.125" x2="3.56041" y2="27.5804" gradientUnits="userSpaceOnUse"><stop stop-color="#70777D"/><stop offset="1" stop-color="#B9C0C7"/></linearGradient></defs></svg>',
  settings:'<svg class="fc" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path d="M12.0122 2.25C12.7462 2.25846 13.4773 2.34326 14.1937 2.50304C14.5064 2.57279 14.7403 2.83351 14.7758 3.15196L14.946 4.67881C15.0231 5.37986 15.615 5.91084 16.3206 5.91158C16.5103 5.91188 16.6979 5.87238 16.8732 5.79483L18.2738 5.17956C18.5651 5.05159 18.9055 5.12136 19.1229 5.35362C20.1351 6.43464 20.8889 7.73115 21.3277 9.14558C21.4223 9.45058 21.3134 9.78203 21.0564 9.9715L19.8149 10.8866C19.4607 11.1468 19.2516 11.56 19.2516 11.9995C19.2516 12.4389 19.4607 12.8521 19.8157 13.1129L21.0582 14.0283C21.3153 14.2177 21.4243 14.5492 21.3297 14.8543C20.8911 16.2685 20.1377 17.5649 19.1261 18.6461C18.9089 18.8783 18.5688 18.9483 18.2775 18.8206L16.8712 18.2045C16.4688 18.0284 16.0068 18.0542 15.6265 18.274C15.2463 18.4937 14.9933 18.8812 14.945 19.3177L14.7759 20.8444C14.741 21.1592 14.5122 21.4182 14.204 21.4915C12.7556 21.8361 11.2465 21.8361 9.79803 21.4915C9.48991 21.4182 9.26105 21.1592 9.22618 20.8444L9.05736 19.32C9.00777 18.8843 8.75434 18.498 8.37442 18.279C7.99451 18.06 7.5332 18.0343 7.1322 18.2094L5.72557 18.8256C5.43422 18.9533 5.09403 18.8833 4.87678 18.6509C3.86462 17.5685 3.11119 16.2705 2.6732 14.8548C2.57886 14.5499 2.68786 14.2186 2.94485 14.0293L4.18818 13.1133C4.54232 12.8531 4.75147 12.4399 4.75147 12.0005C4.75147 11.561 4.54232 11.1478 4.18771 10.8873L2.94516 9.97285C2.6878 9.78345 2.5787 9.45178 2.67337 9.14658C3.11212 7.73215 3.86594 6.43564 4.87813 5.35462C5.09559 5.12236 5.43594 5.05259 5.72724 5.18056L7.12762 5.79572C7.53056 5.97256 7.9938 5.94585 8.37577 5.72269C8.75609 5.50209 9.00929 5.11422 9.05817 4.67764L9.22824 3.15196C9.26376 2.83335 9.49786 2.57254 9.8108 2.50294C10.5281 2.34342 11.26 2.25865 12.0122 2.25ZM11.9997 8.99995C10.3428 8.99995 8.9997 10.3431 8.9997 12C8.9997 13.6568 10.3428 15 11.9997 15C13.6565 15 14.9997 13.6568 14.9997 12C14.9997 10.3431 13.6565 8.99995 11.9997 8.99995Z" fill="url(#fc-settings-0)"/><defs><linearGradient id="fc-settings-0" x1="16.6816" y1="20.9953" x2="5.7845" y2="3.99641" gradientUnits="userSpaceOnUse"><stop stop-color="#70777D"/><stop offset="1" stop-color="#B9C0C7"/></linearGradient></defs></svg>',
  more:'<svg class="fc" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path d="M9 5C9 4.44772 9.44772 4 10 4H21C21.5523 4 22 4.44772 22 5C22 5.55228 21.5523 6 21 6H10C9.44772 6 9 5.55228 9 5Z" fill="url(#fc-more-0)"/><path d="M9 12C9 11.4477 9.44772 11 10 11H21C21.5523 11 22 11.4477 22 12C22 12.5523 21.5523 13 21 13H10C9.44772 13 9 12.5523 9 12Z" fill="url(#fc-more-1)"/><path d="M9 19C9 18.4477 9.44772 18 10 18H21C21.5523 18 22 18.4477 22 19C22 19.5523 21.5523 20 21 20H10C9.44772 20 9 19.5523 9 19Z" fill="url(#fc-more-2)"/><path d="M6.24788 16.0021C7.21437 16.0021 7.99788 16.7856 7.99788 17.7521V20.25C7.99788 21.2165 7.21437 22 6.24788 22H3.75C2.7835 22 2 21.2165 2 20.25V17.7521C2 16.7856 2.7835 16.0021 3.75 16.0021H6.24788ZM6.24788 9.00106C7.21437 9.00106 7.99788 9.78456 7.99788 10.7511V13.2489C7.99788 14.2154 7.21437 14.9989 6.24788 14.9989H3.75C2.7835 14.9989 2 14.2154 2 13.2489V10.7511C2 9.78456 2.7835 9.00106 3.75 9.00106H6.24788ZM6.24788 2C7.21437 2 7.99788 2.7835 7.99788 3.75V6.24788C7.99788 7.21437 7.21437 7.99788 6.24788 7.99788H3.75C2.7835 7.99788 2 7.21437 2 6.24788V3.75C2 2.7835 2.7835 2 3.75 2H6.24788Z" fill="url(#fc-more-3)"/><defs><linearGradient id="fc-more-0" x1="7.05" y1="1.71429" x2="20.7" y2="20" gradientUnits="userSpaceOnUse"><stop stop-color="#8E929A"/><stop offset="1" stop-color="#72767E"/></linearGradient><linearGradient id="fc-more-1" x1="7.05" y1="1.71429" x2="20.7" y2="20" gradientUnits="userSpaceOnUse"><stop stop-color="#8E929A"/><stop offset="1" stop-color="#72767E"/></linearGradient><linearGradient id="fc-more-2" x1="7.05" y1="1.71429" x2="20.7" y2="20" gradientUnits="userSpaceOnUse"><stop stop-color="#8E929A"/><stop offset="1" stop-color="#72767E"/></linearGradient><linearGradient id="fc-more-3" x1="3.42632" y1="4.65871" x2="6.48306" y2="20.9342" gradientUnits="userSpaceOnUse"><stop offset="0.125321" stop-color="#AFB3BB"/><stop offset="1" stop-color="#898D95"/></linearGradient></defs></svg>',
};
/* Ikony kafelków statystyk: Microsoft Fluent UI System Icons (Color), MIT. Barwa z kafelka (currentColor),
   głębia z mieszania z bielą/czernią. TI() nadaje każdej kopii własne id gradientów. */
const TICO={
  dollar:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path d="M12 22C15.866 22 19 20.2091 19 18V16H5V18C5 20.2091 8.13401 22 12 22Z" fill="url(#ft__N__dollar0)"/><ellipse cx="12" cy="16" rx="7" ry="4" fill="url(#ft__N__dollar1)" stroke="currentColor" stroke-width=".7" style="stroke:color-mix(in srgb,currentColor 50%,#000)"/><path d="M12 17C15.866 17 19 15.2091 19 13V11H5V13C5 15.2091 8.13401 17 12 17Z" fill="url(#ft__N__dollar2)"/><ellipse cx="12" cy="11" rx="7" ry="4" fill="url(#ft__N__dollar3)" stroke="currentColor" stroke-width=".7" style="stroke:color-mix(in srgb,currentColor 50%,#000)"/><path d="M12 12C15.866 12 19 10.2091 19 8V6H5V8C5 10.2091 8.13401 12 12 12Z" fill="url(#ft__N__dollar4)"/><ellipse cx="12" cy="6" rx="7" ry="4" fill="url(#ft__N__dollar5)" stroke="currentColor" stroke-width=".7" style="stroke:color-mix(in srgb,currentColor 50%,#000)"/><defs><linearGradient id="ft__N__dollar0" x1="8.7133" y1="17.4724" x2="10.8409" y2="22.4422" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 78%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 58%,#000)"/></linearGradient><linearGradient id="ft__N__dollar1" x1="19.02" y1="19.9969" x2="11.7413" y2="9.57683" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 55%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 92%,#fff)"/></linearGradient><linearGradient id="ft__N__dollar2" x1="8.7133" y1="12.4724" x2="10.8409" y2="17.4422" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 78%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 58%,#000)"/></linearGradient><linearGradient id="ft__N__dollar3" x1="19.02" y1="14.9969" x2="11.7413" y2="4.57683" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 55%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 92%,#fff)"/></linearGradient><linearGradient id="ft__N__dollar4" x1="8.7133" y1="7.47241" x2="10.8409" y2="12.4422" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 78%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 58%,#000)"/></linearGradient><linearGradient id="ft__N__dollar5" x1="19.02" y1="9.9969" x2="11.7413" y2="-0.423166" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 55%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 92%,#fff)"/></linearGradient></defs></svg>',
  trend:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path d="M15 6C14.4477 6 14 6.44772 14 7C14 7.55228 14.4477 8 15 8H17.0858L13.25 11.8358L11.4571 10.0429C11.0666 9.65237 10.4334 9.65237 10.0429 10.0429L6.79289 13.2929C6.40237 13.6834 6.40237 14.3166 6.79289 14.7071C7.18342 15.0976 7.81658 15.0976 8.20711 14.7071L10.75 12.1642L12.5429 13.9571C12.9334 14.3476 13.5666 14.3476 13.9571 13.9571L18.5007 9.41353L18.5 11.4997C18.4998 12.052 18.9474 12.4998 19.4997 12.5C20.052 12.5002 20.4998 12.0526 20.5 11.5003L20.5015 7.00033C20.5016 6.73505 20.3962 6.48062 20.2087 6.29301C20.0211 6.1054 19.7667 6 19.5015 6H15Z" fill="url(#ft__N__trend0)"/><path d="M5 4C5 3.44772 4.55228 3 4 3C3.44772 3 3 3.44772 3 4V17.5C3 19.433 4.567 21 6.5 21H20C20.5523 21 21 20.5523 21 20C21 19.4477 20.5523 19 20 19H6.5C5.67157 19 5 18.3284 5 17.5V4Z" fill="url(#ft__N__trend1)"/><defs><linearGradient id="ft__N__trend0" x1="5.42296" y1="14.5" x2="24.4583" y2="7.09661" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/><stop offset="0.445478" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 73%,#fff)"/><stop offset="0.956907" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 87%,#fff)"/></linearGradient><linearGradient id="ft__N__trend1" x1="19.3125" y1="4.125" x2="3.56041" y2="27.5804" gradientUnits="userSpaceOnUse"><stop stop-color="#70777D"/><stop offset="1" stop-color="#B9C0C7"/></linearGradient></defs></svg>',
  layers:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path fill-rule="evenodd" clip-rule="evenodd" d="M13.75 2C14.9926 2 16 3.00736 16 4.25V6L12 8.30957L8 6V4.25C8 3.00736 9.00736 2 10.25 2H13.75ZM10.25 3.5C9.83579 3.5 9.5 3.83579 9.5 4.25V6H14.5V4.25C14.5 3.83579 14.1642 3.5 13.75 3.5H10.25Z" fill="url(#ft__N__layers0)"/><path d="M3 11H21V16.75C21 18.5449 19.5449 20 17.75 20H6.25C4.45508 20 3 18.5449 3 16.75V11Z" fill="url(#ft__N__layers1)"/><path d="M3 11H21V16.75C21 18.5449 19.5449 20 17.75 20H6.25C4.45508 20 3 18.5449 3 16.75V11Z" fill="url(#ft__N__layers2)"/><path d="M3 9.25C3 7.45507 4.45507 6 6.25 6H17.75C19.5449 6 21 7.45507 21 9.25V12.25C21 13.2165 20.2165 14 19.25 14H4.75C3.7835 14 3 13.2165 3 12.25V9.25Z" fill="url(#ft__N__layers3)"/><path d="M13 11H11C10.4477 11 10 11.4477 10 12V14C10 14.5523 10.4477 15 11 15H13C13.5523 15 14 14.5523 14 14V12C14 11.4477 13.5523 11 13 11Z" fill="url(#ft__N__layers4)"/><defs><linearGradient id="ft__N__layers0" x1="7.63695" y1="2.63096" x2="9.95049" y2="9.25272" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 92%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 79%,#000)"/></linearGradient><linearGradient id="ft__N__layers1" x1="3.64286" y1="12.6875" x2="8.50461" y2="29.2657" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 93%,#000)"/></linearGradient><radialGradient id="ft__N__layers2" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(12 11) rotate(90) scale(9 20.0637)"><stop offset="0.336754" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 79%,#000)"/><stop offset="0.74691" stop-color="currentColor" stop-opacity="0" style="stop-color:color-mix(in srgb,currentColor 95%,#fff)"/></radialGradient><linearGradient id="ft__N__layers3" x1="4.8" y1="6.33209" x2="13.6229" y2="16.3748" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 71%,#fff)"/><stop offset="0.551691" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 91%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 94%,#000)"/></linearGradient><linearGradient id="ft__N__layers4" x1="12" y1="11" x2="12" y2="15" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 48%,#fff)"/><stop offset="0.843749" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 68%,#fff)"/></linearGradient></defs></svg>',
  wallet:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path d="M2 7.75C2 5.67893 3.67893 4 5.75 4H18.25C20.3211 4 22 5.67893 22 7.75V16.25C22 18.3211 20.3211 20 18.25 20H5.75C3.67893 20 2 18.3211 2 16.25V7.75Z" fill="url(#ft__N__wallet0)"/><path d="M2 7.75C2 5.67893 3.67893 4 5.75 4H18.25C20.3211 4 22 5.67893 22 7.75V16.25C22 18.3211 20.3211 20 18.25 20H5.75C3.67893 20 2 18.3211 2 16.25V7.75Z" fill="url(#ft__N__wallet1)" fill-opacity="0.5"/><path d="M2 7.75C2 5.67893 3.67893 4 5.75 4H18.25C20.3211 4 22 5.67893 22 7.75V16.25C22 18.3211 20.3211 20 18.25 20H5.75C3.67893 20 2 18.3211 2 16.25V7.75Z" fill="url(#ft__N__wallet2)" fill-opacity="0.5"/><path fill-rule="evenodd" clip-rule="evenodd" d="M11.2803 8.21967C10.9874 7.92678 10.5126 7.92678 10.2197 8.21967C9.92678 8.51256 9.92678 8.98744 10.2197 9.28033L11.4154 10.476C11.1514 10.9227 11 11.4436 11 12C11 12.5564 11.1514 13.0773 11.4154 13.524L10.2197 14.7197C9.92678 15.0126 9.92678 15.4874 10.2197 15.7803C10.5126 16.0732 10.9874 16.0732 11.2803 15.7803L12.476 14.5846C12.9227 14.8486 13.4436 15 14 15C14.5564 15 15.0773 14.8486 15.524 14.5846L16.7197 15.7803C17.0126 16.0732 17.4874 16.0732 17.7803 15.7803C18.0732 15.4874 18.0732 15.0126 17.7803 14.7197L16.5846 13.524C16.8486 13.0773 17 12.5564 17 12C17 11.4436 16.8486 10.9227 16.5846 10.476L17.7803 9.28033C18.0732 8.98744 18.0732 8.51256 17.7803 8.21967C17.4874 7.92678 17.0126 7.92678 16.7197 8.21967L15.524 9.41536C15.0773 9.15145 14.5564 9 14 9C13.4436 9 12.9227 9.15145 12.476 9.41536L11.2803 8.21967ZM14 13.5C14.8284 13.5 15.5 12.8284 15.5 12C15.5 11.1716 14.8284 10.5 14 10.5C13.1716 10.5 12.5 11.1716 12.5 12C12.5 12.8284 13.1716 13.5 14 13.5Z" fill="url(#ft__N__wallet3)"/><path fill-rule="evenodd" clip-rule="evenodd" d="M5.75 7C6.16421 7 6.5 7.33579 6.5 7.75V16.25C6.5 16.6642 6.16421 17 5.75 17C5.33579 17 5 16.6642 5 16.25V7.75C5 7.33579 5.33579 7 5.75 7Z" fill="url(#ft__N__wallet4)"/><defs><linearGradient id="ft__N__wallet0" x1="1.375" y1="2.66667" x2="11.1256" y2="25.6766" gradientUnits="userSpaceOnUse"><stop offset="0.005" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 83%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 87%,#000)"/></linearGradient><radialGradient id="ft__N__wallet1" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(15.5714 12.8) rotate(43.4826) scale(6.10346 4.61251)"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/><stop offset="1" stop-color="currentColor" stop-opacity="0" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/></radialGradient><radialGradient id="ft__N__wallet2" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(7 11.5) rotate(90) scale(6 2.17665)"><stop stop-color="currentColor" stop-opacity="0.7" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/><stop offset="1" stop-color="currentColor" stop-opacity="0" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/></radialGradient><linearGradient id="ft__N__wallet3" x1="10.6998" y1="8.14047" x2="12.0299" y2="16.7147" gradientUnits="userSpaceOnUse"><stop stop-color="#FDFDFD"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 42%,#fff)"/></linearGradient><linearGradient id="ft__N__wallet4" x1="5.13121" y1="7.17558" x2="10.616" y2="12.479" gradientUnits="userSpaceOnUse"><stop stop-color="#FDFDFD"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 42%,#fff)"/></linearGradient></defs></svg>',
  trophy:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path d="M11 18.5V14.8184H12.5V18.5H11Z" fill="currentColor" style="fill:color-mix(in srgb,currentColor 97%,#fff)"/><path d="M11 18.5V14.8184H12.5V18.5H11Z" fill="url(#ft__N__trophy0)"/><path d="M14.253 17.5C15.9861 17.5 17.4023 18.8565 17.4979 20.5656L17.503 20.75V21.25C17.503 21.6297 17.2209 21.9435 16.8548 21.9932L16.753 22H6.75C6.3703 22 6.05651 21.7178 6.00685 21.3518L6 21.25V20.75C6 19.017 7.35645 17.6008 9.06558 17.5051L9.25 17.5H14.253Z" fill="#D9D9D9"/><path d="M14.253 17.5C15.9861 17.5 17.4023 18.8565 17.4979 20.5656L17.503 20.75V21.25C17.503 21.6297 17.2209 21.9435 16.8548 21.9932L16.753 22H6.75C6.3703 22 6.05651 21.7178 6.00685 21.3518L6 21.25V20.75C6 19.017 7.35645 17.6008 9.06558 17.5051L9.25 17.5H14.253Z" fill="url(#ft__N__trophy1)"/><path fill-rule="evenodd" clip-rule="evenodd" d="M3 5.75C3 4.7835 3.7835 4 4.75 4H7.75C8.7165 4 9.5 4.7835 9.5 5.75V8.75C9.5 10.5449 8.04493 12 6.25 12C4.45507 12 3 10.5449 3 8.75V5.75ZM4.75 5.5C4.61193 5.5 4.5 5.61193 4.5 5.75V8.75C4.5 9.7165 5.2835 10.5 6.25 10.5C7.2165 10.5 8 9.7165 8 8.75V5.75C8 5.61193 7.88807 5.5 7.75 5.5H4.75Z" fill="currentColor" style="fill:color-mix(in srgb,currentColor 86%,#fff)"/><path fill-rule="evenodd" clip-rule="evenodd" d="M3 5.75C3 4.7835 3.7835 4 4.75 4H7.75C8.7165 4 9.5 4.7835 9.5 5.75V8.75C9.5 10.5449 8.04493 12 6.25 12C4.45507 12 3 10.5449 3 8.75V5.75ZM4.75 5.5C4.61193 5.5 4.5 5.61193 4.5 5.75V8.75C4.5 9.7165 5.2835 10.5 6.25 10.5C7.2165 10.5 8 9.7165 8 8.75V5.75C8 5.61193 7.88807 5.5 7.75 5.5H4.75Z" fill="url(#ft__N__trophy2)"/><path fill-rule="evenodd" clip-rule="evenodd" d="M14 5.75C14 4.7835 14.7835 4 15.75 4H18.75C19.7165 4 20.5 4.7835 20.5 5.75V8.75C20.5 10.5449 19.0449 12 17.25 12C15.4551 12 14 10.5449 14 8.75V5.75ZM15.75 5.5C15.6119 5.5 15.5 5.61193 15.5 5.75V8.75C15.5 9.7165 16.2835 10.5 17.25 10.5C18.2165 10.5 19 9.7165 19 8.75V5.75C19 5.61193 18.8881 5.5 18.75 5.5H15.75Z" fill="currentColor" style="fill:color-mix(in srgb,currentColor 86%,#fff)"/><path fill-rule="evenodd" clip-rule="evenodd" d="M14 5.75C14 4.7835 14.7835 4 15.75 4H18.75C19.7165 4 20.5 4.7835 20.5 5.75V8.75C20.5 10.5449 19.0449 12 17.25 12C15.4551 12 14 10.5449 14 8.75V5.75ZM15.75 5.5C15.6119 5.5 15.5 5.61193 15.5 5.75V8.75C15.5 9.7165 16.2835 10.5 17.25 10.5C18.2165 10.5 19 9.7165 19 8.75V5.75C19 5.61193 18.8881 5.5 18.75 5.5H15.75Z" fill="url(#ft__N__trophy3)"/><path d="M8.25 2C7.00736 2 6 3.00736 6 4.25V10.25C6 13.4256 8.57436 16 11.75 16C14.9256 16 17.5 13.4256 17.5 10.25V4.25C17.5 3.00736 16.4926 2 15.25 2H8.25Z" fill="black"/><path d="M8.25 2C7.00736 2 6 3.00736 6 4.25V10.25C6 13.4256 8.57436 16 11.75 16C14.9256 16 17.5 13.4256 17.5 10.25V4.25C17.5 3.00736 16.4926 2 15.25 2H8.25Z" fill="url(#ft__N__trophy4)"/><defs><linearGradient id="ft__N__trophy0" x1="10.25" y1="14.082" x2="16.1064" y2="22.2841" gradientUnits="userSpaceOnUse"><stop offset="0.174107" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/><stop offset="0.5625" stop-color="currentColor" stop-opacity="0.988235" style="stop-color:color-mix(in srgb,currentColor 98%,#fff)"/><stop offset="0.852679" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/></linearGradient><linearGradient id="ft__N__trophy1" x1="38.5919" y1="35.5" x2="31.5346" y2="10.6196" gradientUnits="userSpaceOnUse"><stop offset="0.183934" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 85%,#fff)"/></linearGradient><linearGradient id="ft__N__trophy2" x1="7.875" y1="7.33333" x2="1.375" y2="7.33333" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/><stop offset="1" stop-color="currentColor" stop-opacity="0.988235" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/></linearGradient><linearGradient id="ft__N__trophy3" x1="16.1667" y1="7.33333" x2="22.125" y2="7.33333" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/><stop offset="1" stop-color="currentColor" stop-opacity="0.988235" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/></linearGradient><radialGradient id="ft__N__trophy4" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(17.5 15.3913) rotate(-131.738) scale(16.3147 17.4942)"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 85%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/></radialGradient></defs></svg>',
  cal:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path d="M21 7.5V17.75C21 19.5449 19.5449 21 17.75 21H6.25C4.45507 21 3 19.5449 3 17.75V7.5L12 6.5L21 7.5Z" fill="url(#ft__N__cal1)"/><path d="M21 7.5V17.75C21 19.5449 19.5449 21 17.75 21H6.25C4.45507 21 3 19.5449 3 17.75V7.5L12 6.5L21 7.5Z" fill="url(#ft__N__cal2)"/><g filter="url(#ft__N__cal0)"><path d="M7.25 15C7.94036 15 8.5 15.5596 8.5 16.25C8.5 16.9404 7.94036 17.5 7.25 17.5C6.55964 17.5 6 16.9404 6 16.25C6 15.5596 6.55964 15 7.25 15ZM12 15C12.6904 15 13.25 15.5596 13.25 16.25C13.25 16.9404 12.6904 17.5 12 17.5C11.3096 17.5 10.75 16.9404 10.75 16.25C10.75 15.5596 11.3096 15 12 15ZM7.25 10.5C7.94036 10.5 8.5 11.0596 8.5 11.75C8.5 12.4404 7.94036 13 7.25 13C6.55964 13 6 12.4404 6 11.75C6 11.0596 6.55964 10.5 7.25 10.5ZM12 10.5C12.6904 10.5 13.25 11.0596 13.25 11.75C13.25 12.4404 12.6904 13 12 13C11.3096 13 10.75 12.4404 10.75 11.75C10.75 11.0596 11.3096 10.5 12 10.5ZM16.75 10.5C17.4404 10.5 18 11.0596 18 11.75C18 12.4404 17.4404 13 16.75 13C16.0596 13 15.5 12.4404 15.5 11.75C15.5 11.0596 16.0596 10.5 16.75 10.5Z" fill="url(#ft__N__cal3)"/></g><path d="M17.75 3C19.5449 3 21 4.45507 21 6.25V8H3V6.25C3 4.45507 4.45507 3 6.25 3H17.75Z" fill="url(#ft__N__cal4)"/><defs><filter id="ft__N__cal0" x="4.66667" y="9.83333" width="14.6667" height="9.66667" filterUnits="userSpaceOnUse" color-interpolation-filters="sRGB"><feFlood flood-opacity="0" result="BackgroundImageFix"/><feColorMatrix in="SourceAlpha" type="matrix" values="0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 127 0" result="hardAlpha"/><feOffset dy="0.666667"/><feGaussianBlur stdDeviation="0.666667"/><feColorMatrix type="matrix" values="0 0 0 0 0.1242 0 0 0 0 0.323337 0 0 0 0 0.7958 0 0 0 0.32 0"/><feBlend mode="normal" in2="BackgroundImageFix" result="effect1_dropShadow_378174_9792"/><feBlend mode="normal" in="SourceGraphic" in2="effect1_dropShadow_378174_9792" result="shape"/></filter><linearGradient id="ft__N__cal1" x1="15.25" y1="22.7807" x2="9.83449" y2="7.32114" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 50%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 50%,#fff)"/></linearGradient><linearGradient id="ft__N__cal2" x1="13.9286" y1="12.4318" x2="16.625" y2="24.267" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" stop-opacity="0" style="stop-color:color-mix(in srgb,currentColor 36%,#fff)"/><stop offset="1" stop-color="currentColor" stop-opacity="0.7" style="stop-color:color-mix(in srgb,currentColor 73%,#fff)"/></linearGradient><linearGradient id="ft__N__cal3" x1="10.9091" y1="9.69231" x2="13.0595" y2="23.6971" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 87%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 82%,#000)"/></linearGradient><linearGradient id="ft__N__cal4" x1="3" y1="3" x2="18.3717" y2="-1.96312" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 92%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/></linearGradient></defs></svg>',
  shield:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path d="M3 5.75C3 5.33579 3.33579 5 3.75 5C6.41341 5 9.00797 4.05652 11.55 2.15C11.8167 1.95 12.1833 1.95 12.45 2.15C14.992 4.05652 17.5866 5 20.25 5C20.6642 5 21 5.33579 21 5.75V11C21 16.0012 18.0424 19.6757 12.2749 21.9478C12.0982 22.0174 11.9018 22.0174 11.7251 21.9478C5.95756 19.6757 3 16.0012 3 11V5.75Z" fill="url(#ft__N__shield0)"/><path d="M3 5.75C3 5.33579 3.33579 5 3.75 5C6.41341 5 9.00797 4.05652 11.55 2.15C11.8167 1.95 12.1833 1.95 12.45 2.15C14.992 4.05652 17.5866 5 20.25 5C20.6642 5 21 5.33579 21 5.75V11C21 16.0012 18.0424 19.6757 12.2749 21.9478C12.0982 22.0174 11.9018 22.0174 11.7251 21.9478C5.95756 19.6757 3 16.0012 3 11V5.75Z" fill="url(#ft__N__shield1)" fill-opacity="0.5"/><path d="M17.5 12C20.5376 12 23 14.4624 23 17.5C23 20.5376 20.5376 23 17.5 23C14.4624 23 12 20.5376 12 17.5C12 14.4624 14.4624 12 17.5 12Z" fill="url(#ft__N__shield2)"/><path fill-rule="evenodd" clip-rule="evenodd" d="M20.8536 15.1464C21.0488 15.3417 21.0488 15.6583 20.8536 15.8536L16.8536 19.8536C16.6583 20.0488 16.3417 20.0488 16.1464 19.8536L14.1464 17.8536C13.9512 17.6583 13.9512 17.3417 14.1464 17.1464C14.3417 16.9512 14.6583 16.9512 14.8536 17.1464L16.5 18.7929L20.1464 15.1464C20.3417 14.9512 20.6583 14.9512 20.8536 15.1464Z" fill="url(#ft__N__shield3)"/><defs><radialGradient id="ft__N__shield0" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(-4.07143 -9.25) rotate(54.4973) scale(47.5993 42.0478)"><stop offset="0.337728" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/><stop offset="0.529425" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 95%,#fff)"/><stop offset="0.682436" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 92%,#fff)"/><stop offset="0.860903" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 93%,#000)"/></radialGradient><radialGradient id="ft__N__shield1" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(17.7857 18.875) rotate(90) scale(8.125 8.35714)"><stop offset="0.5" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 70%,#000)"/><stop offset="1" stop-color="currentColor" stop-opacity="0" style="stop-color:color-mix(in srgb,currentColor 70%,#000)"/></radialGradient><linearGradient id="ft__N__shield2" x1="12.3929" y1="14.0625" x2="19.9842" y2="21.9496" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 97%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 80%,#000)"/></linearGradient><linearGradient id="ft__N__shield3" x1="15.3125" y1="15.51" x2="16.4497" y2="21.1303" gradientUnits="userSpaceOnUse"><stop stop-color="white"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 37%,#fff)"/></linearGradient></defs></svg>',
  bars:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path fill-rule="evenodd" clip-rule="evenodd" d="M9.9999 4.01637C10.2754 3.99823 10.5 4.22382 10.5 4.49996V10.5C10.5 11.0523 10.9477 11.5 11.5 11.5L17.5 11.5C17.7761 11.5 18.0017 11.7245 17.9836 12.0001C17.7262 15.909 14.4741 19 10.5 19C6.35786 19 3 15.6421 3 11.5C3 7.52588 6.09093 4.27372 9.9999 4.01637Z" fill="url(#ft__N__bars0)"/><path fill-rule="evenodd" clip-rule="evenodd" d="M9.9999 4.01637C10.2754 3.99823 10.5 4.22382 10.5 4.49996V10.5C10.5 11.0523 10.9477 11.5 11.5 11.5L17.5 11.5C17.7761 11.5 18.0017 11.7245 17.9836 12.0001C17.7262 15.909 14.4741 19 10.5 19C6.35786 19 3 15.6421 3 11.5C3 7.52588 6.09093 4.27372 9.9999 4.01637Z" fill="url(#ft__N__bars1)" fill-opacity="0.4"/><path fill-rule="evenodd" clip-rule="evenodd" d="M9.9999 4.01637C10.2754 3.99823 10.5 4.22382 10.5 4.49996V10.5C10.5 11.0523 10.9477 11.5 11.5 11.5L17.5 11.5C17.7761 11.5 18.0017 11.7245 17.9836 12.0001C17.7262 15.909 14.4741 19 10.5 19C6.35786 19 3 15.6421 3 11.5C3 7.52588 6.09093 4.27372 9.9999 4.01637Z" fill="url(#ft__N__bars2)" fill-opacity="0.4"/><path fill-rule="evenodd" clip-rule="evenodd" d="M20 9.40194V9.4552C19.9999 9.48255 19.9997 9.50986 19.9993 9.53713C19.9955 9.79854 19.7764 10 19.515 10H12.5C12.2239 10 12 9.77614 12 9.5V2.48506C12 2.22363 12.2015 2.00452 12.4629 2.00078C12.499 2.00026 12.5352 2 12.5715 2C16.6653 2 19.9856 5.3115 20 9.40194Z" fill="url(#ft__N__bars3)"/><path d="M21.5 12C20.6716 12 20 12.6716 20 13.5V21.5C20 22.3284 20.6716 23 21.5 23C22.3284 23 23 22.3284 23 21.5V13.5C23 12.6716 22.3284 12 21.5 12Z" fill="url(#ft__N__bars4)"/><path d="M16 16.5C16 15.6716 16.6716 15 17.5 15C18.3284 15 19 15.6716 19 16.5V21.5C19 22.3284 18.3284 23 17.5 23C16.6716 23 16 22.3284 16 21.5V16.5Z" fill="url(#ft__N__bars5)"/><path d="M13.5 18C12.6716 18 12 18.6716 12 19.5V21.5C12 22.3284 12.6716 23 13.5 23C14.3284 23 15 22.3284 15 21.5V19.5C15 18.6716 14.3284 18 13.5 18Z" fill="url(#ft__N__bars6)"/><defs><linearGradient id="ft__N__bars0" x1="18.0911" y1="21.4179" x2="-0.12673" y2="3.36618" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 96%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 77%,#fff)"/></linearGradient><radialGradient id="ft__N__bars1" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(13.3057 19.0001) rotate(90) scale(3.86087 3.80424)"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 70%,#000)"/><stop offset="0.749599" stop-color="currentColor" stop-opacity="0" style="stop-color:color-mix(in srgb,currentColor 70%,#000)"/></radialGradient><radialGradient id="ft__N__bars2" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(17.1703 17.0697) rotate(90) scale(3.86087 3.4218)"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 70%,#000)"/><stop offset="1" stop-color="currentColor" stop-opacity="0" style="stop-color:color-mix(in srgb,currentColor 70%,#000)"/></radialGradient><linearGradient id="ft__N__bars3" x1="20.3333" y1="7.53333" x2="19.9735" y2="0.710277" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 77%,#fff)"/></linearGradient><linearGradient id="ft__N__bars4" x1="22.6055" y1="8.62116" x2="30.3976" y2="12.589" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 92%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 82%,#000)"/></linearGradient><linearGradient id="ft__N__bars5" x1="16.75" y1="15.5714" x2="21.9133" y2="19.0787" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 92%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 82%,#000)"/></linearGradient><linearGradient id="ft__N__bars6" x1="12.75" y1="18" x2="15.3612" y2="20.8884" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 92%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 82%,#000)"/></linearGradient></defs></svg>',
  medal:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path d="M17.0019 13.244L17.0011 21.2451C17.0011 21.8528 16.3163 22.2082 15.8194 21.8584L12.001 19.1706L8.18456 21.8583C7.68767 22.2082 7.00271 21.8529 7.00271 21.2451L7.00098 13.2459C8.37047 14.3434 10.1087 14.9999 12.0003 14.9999C13.8929 14.9999 15.632 14.3427 17.0019 13.244Z" fill="url(#ft__N__medal0)"/><path d="M12 2C15.866 2 19 5.13401 19 9C19 12.866 15.866 16 12 16C8.13401 16 5 12.866 5 9C5 5.13401 8.13401 2 12 2Z" fill="url(#ft__N__medal1)"/><defs><radialGradient id="ft__N__medal0" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(12.0014 11.879) rotate(90) scale(13.7943 22.0759)"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 79%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 95%,#fff)"/></radialGradient><radialGradient id="ft__N__medal1" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(-25.25 -47) rotate(56.615) scale(78.1445 66.9271)"><stop offset="0.771547" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/><stop offset="0.990707" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 91%,#000)"/></radialGradient></defs></svg>',
  crown:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path d="M17.999 3C18.2398 3 18.4638 3.11546 18.6038 3.30649L18.6585 3.39288L21.922 9.42119L21.9599 9.51408L21.972 9.5539L21.9921 9.65608L21.9979 9.75C21.9979 9.81904 21.9886 9.88589 21.9711 9.94938L21.9474 10.0124H15.5L13.5 3H17.999Z" fill="#D9D9D9"/><path d="M17.999 3C18.2398 3 18.4638 3.11546 18.6038 3.30649L18.6585 3.39288L21.922 9.42119L21.9599 9.51408L21.972 9.5539L21.9921 9.65608L21.9979 9.75C21.9979 9.81904 21.9886 9.88589 21.9711 9.94938L21.9474 10.0124H15.5L13.5 3H17.999Z" fill="url(#ft__N__crown0)"/><path d="M2.00569 9.84286L2 9.75L2.00285 9.68414L2.01606 9.59539C2.02225 9.56547 2.03015 9.53671 2.03966 9.5087L2.06248 9.45021L2.09048 9.39288L5.33943 3.39288C5.45413 3.18107 5.66229 3.03913 5.89695 3.00695L5.99895 3L10.5 3.00695L8.25 10L2.03966 9.99128C2.02352 9.94377 2.01202 9.89412 2.00569 9.84286Z" fill="#D9D9D9"/><path d="M2.00569 9.84286L2 9.75L2.00285 9.68414L2.01606 9.59539C2.02225 9.56547 2.03015 9.53671 2.03966 9.5087L2.06248 9.45021L2.09048 9.39288L5.33943 3.39288C5.45413 3.18107 5.66229 3.03913 5.89695 3.00695L5.99895 3L10.5 3.00695L8.25 10L2.03966 9.99128C2.02352 9.94377 2.01202 9.89412 2.00569 9.84286Z" fill="url(#ft__N__crown1)"/><path d="M21.9599 9.51408L21.9221 9.42119L21.694 9H15.7657L14.9971 10.5L11.999 18.187L11.9994 21.0003L12.1236 20.9904L12.2008 20.973L12.299 20.94C12.4129 20.8917 12.5162 20.8144 12.5963 20.7081L21.8301 10.2208L21.8706 10.1683C21.876 10.1602 21.8811 10.1523 21.8862 10.144L21.9238 10.0754L21.9712 9.94938C21.9886 9.88589 21.998 9.81904 21.998 9.75L21.9921 9.65608L21.9721 9.5539L21.9599 9.51408Z" fill="url(#ft__N__crown2)"/><path d="M11.9993 21.0003L11.899 20.9937L11.7811 20.9682C11.7209 20.9509 11.6623 20.9254 11.6075 20.8922L11.5983 20.8847C11.5512 20.8564 11.5072 20.8218 11.4672 20.7815L2.17809 10.2352L2.15185 10.2025L2.11178 10.144C2.0563 10.0544 2.01921 9.9523 2.00569 9.84286L2 9.75L2.00285 9.68414L2.01606 9.59539C2.02225 9.56547 2.03015 9.53671 2.03966 9.5087L2.06248 9.45021L2.09048 9.39288L2.30322 9H8.34375L8.998 10.5L11.9989 18.187L11.9993 21.0003Z" fill="#A9A9A9"/><path d="M11.9993 21.0003L11.899 20.9937L11.7811 20.9682C11.7209 20.9509 11.6623 20.9254 11.6075 20.8922L11.5983 20.8847C11.5512 20.8564 11.5072 20.8218 11.4672 20.7815L2.17809 10.2352L2.15185 10.2025L2.11178 10.144C2.0563 10.0544 2.01921 9.9523 2.00569 9.84286L2 9.75L2.00285 9.68414L2.01606 9.59539C2.02225 9.56547 2.03015 9.53671 2.03966 9.5087L2.06248 9.45021L2.09048 9.39288L2.30322 9H8.34375L8.998 10.5L11.9989 18.187L11.9993 21.0003Z" fill="url(#ft__N__crown3)"/><path d="M9.2857 3.52142C9.38511 3.21078 9.67387 3 10 3H14C14.3262 3 14.6149 3.21078 14.7143 3.52142L16.6275 9.5H7.37256L9.2857 3.52142Z" fill="#7C7A7A"/><path d="M9.2857 3.52142C9.38511 3.21078 9.67387 3 10 3H14C14.3262 3 14.6149 3.21078 14.7143 3.52142L16.6275 9.5H7.37256L9.2857 3.52142Z" fill="url(#ft__N__crown4)"/><path d="M7.53254 9L7.28568 9.77142C7.23323 9.93534 7.23875 10.1123 7.30132 10.2727L11.3013 20.5227C11.4136 20.8105 11.691 21 12 21C12.309 21 12.5864 20.8105 12.6987 20.5227L16.6987 10.2727C16.7613 10.1123 16.7668 9.93534 16.7143 9.77142L16.4675 9H7.53254Z" fill="#3F3F3F"/><path d="M7.53254 9L7.28568 9.77142C7.23323 9.93534 7.23875 10.1123 7.30132 10.2727L11.3013 20.5227C11.4136 20.8105 11.691 21 12 21C12.309 21 12.5864 20.8105 12.6987 20.5227L16.6987 10.2727C16.7613 10.1123 16.7668 9.93534 16.7143 9.77142L16.4675 9H7.53254Z" fill="url(#ft__N__crown5)"/><path d="M17.9989 3C18.2398 3 18.4638 3.11546 18.6038 3.30649L18.6585 3.39288L21.922 9.42119L21.9599 9.51408L21.972 9.5539L21.9921 9.65608L21.9979 9.75C21.9979 9.81904 21.9886 9.88589 21.9711 9.94938L21.9237 10.0754L21.8862 10.144C21.8641 10.1796 21.839 10.2136 21.8107 10.2457L21.8705 10.1683L21.846 10.2025L12.5962 20.7081C12.5161 20.8144 12.4128 20.8917 12.2989 20.94L12.2007 20.973L12.1235 20.9904L11.9993 21.0003L11.899 20.9937L11.7811 20.9682C11.7209 20.9509 11.6623 20.9254 11.6075 20.8922L11.5983 20.8847C11.5512 20.8564 11.5072 20.8218 11.4672 20.7815L2.17809 10.2352L2.15185 10.2025L2.11178 10.144C2.0563 10.0544 2.01921 9.9523 2.00569 9.84286L2 9.75L2.00285 9.68414L2.01606 9.59539C2.02225 9.56547 2.03015 9.53671 2.03966 9.5087L2.06248 9.45021L2.09048 9.39288L5.33943 3.39288C5.45413 3.18107 5.66229 3.03913 5.89695 3.00695L5.99895 3H17.9989Z" fill="url(#ft__N__crown6)" fill-opacity="0.7"/><defs><linearGradient id="ft__N__crown0" x1="16.535" y1="3" x2="21.0906" y2="13.6471" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 74%,#000)"/></linearGradient><linearGradient id="ft__N__crown1" x1="9.28571" y1="0.0833332" x2="5.30781" y2="8.95533" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 58%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 95%,#fff)"/></linearGradient><linearGradient id="ft__N__crown2" x1="24.3506" y1="2.99985" x2="13.4623" y2="19.6027" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 85%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 91%,#000)"/></linearGradient><linearGradient id="ft__N__crown3" x1="3.76457" y1="6.59994" x2="11.0503" y2="20.8843" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 92%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 73%,#fff)"/></linearGradient><linearGradient id="ft__N__crown4" x1="12" y1="3" x2="12" y2="11.125" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 89%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 95%,#fff)"/></linearGradient><linearGradient id="ft__N__crown5" x1="11.9936" y1="4.8" x2="11.9936" y2="21" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 91%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/></linearGradient><linearGradient id="ft__N__crown6" x1="-0.0310272" y1="-13.9503" x2="15.1233" y2="22.7985" gradientUnits="userSpaceOnUse"><stop offset="0.53288" stop-color="currentColor" stop-opacity="0" style="stop-color:color-mix(in srgb,currentColor 73%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 73%,#fff)"/></linearGradient></defs></svg>',
  target:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path d="M22 12C22 17.5228 17.5228 22 12 22C6.47715 22 2 17.5228 2 12C2 6.47715 6.47715 2 12 2C17.5228 2 22 6.47715 22 12Z" fill="url(#ft__N__target0)"/><path d="M7.93414 16.0659C8.22703 16.3588 8.22703 16.8336 7.93414 17.1265C7.64124 17.4194 7.16637 17.4194 6.87348 17.1265C4.04217 14.2952 4.04217 9.70478 6.87348 6.87348C8.71833 5.02862 11.3099 4.38674 13.6724 4.94459C14.0755 5.03978 14.3251 5.44375 14.2299 5.84688C14.1347 6.25 13.7308 6.49964 13.3276 6.40444C11.45 5.96107 9.39622 6.47205 7.93414 7.93414C5.68862 10.1797 5.68862 13.8204 7.93414 16.0659ZM17.8879 9.14151C18.2789 9.00477 18.7067 9.21089 18.8435 9.60189C19.7333 12.1463 19.1624 15.0907 17.1265 17.1265C16.8336 17.4194 16.3588 17.4194 16.0659 17.1265C15.773 16.8336 15.773 16.3588 16.0659 16.0659C17.6791 14.4526 18.1344 12.1183 17.4276 10.097C17.2908 9.70605 17.497 9.27824 17.8879 9.14151Z" fill="url(#ft__N__target1)"/><path d="M7.93414 16.0659C8.22703 16.3588 8.22703 16.8336 7.93414 17.1265C7.64124 17.4194 7.16637 17.4194 6.87348 17.1265C4.04217 14.2952 4.04217 9.70478 6.87348 6.87348C8.71833 5.02862 11.3099 4.38674 13.6724 4.94459C14.0755 5.03978 14.3251 5.44375 14.2299 5.84688C14.1347 6.25 13.7308 6.49964 13.3276 6.40444C11.45 5.96107 9.39622 6.47205 7.93414 7.93414C5.68862 10.1797 5.68862 13.8204 7.93414 16.0659ZM17.8879 9.14151C18.2789 9.00477 18.7067 9.21089 18.8435 9.60189C19.7333 12.1463 19.1624 15.0907 17.1265 17.1265C16.8336 17.4194 16.3588 17.4194 16.0659 17.1265C15.773 16.8336 15.773 16.3588 16.0659 16.0659C17.6791 14.4526 18.1344 12.1183 17.4276 10.097C17.2908 9.70605 17.497 9.27824 17.8879 9.14151Z" fill="url(#ft__N__target2)"/><path d="M7.93414 16.0659C8.22703 16.3588 8.22703 16.8336 7.93414 17.1265C7.64124 17.4194 7.16637 17.4194 6.87348 17.1265C4.04217 14.2952 4.04217 9.70478 6.87348 6.87348C8.71833 5.02862 11.3099 4.38674 13.6724 4.94459C14.0755 5.03978 14.3251 5.44375 14.2299 5.84688C14.1347 6.25 13.7308 6.49964 13.3276 6.40444C11.45 5.96107 9.39622 6.47205 7.93414 7.93414C5.68862 10.1797 5.68862 13.8204 7.93414 16.0659ZM17.8879 9.14151C18.2789 9.00477 18.7067 9.21089 18.8435 9.60189C19.7333 12.1463 19.1624 15.0907 17.1265 17.1265C16.8336 17.4194 16.3588 17.4194 16.0659 17.1265C15.773 16.8336 15.773 16.3588 16.0659 16.0659C17.6791 14.4526 18.1344 12.1183 17.4276 10.097C17.2908 9.70605 17.497 9.27824 17.8879 9.14151Z" fill="url(#ft__N__target3)"/><path d="M15.8793 6.66724C16.1063 6.47289 16.4392 6.46645 16.6736 6.65188C16.9079 6.83731 16.9782 7.1627 16.8413 7.42835L16.7121 7.67855C16.6297 7.83794 16.5114 8.06617 16.3683 8.34171C16.082 8.89271 15.6956 9.63332 15.2957 10.3912C14.896 11.1485 14.4816 11.9253 14.1396 12.5478C13.9688 12.8588 13.8144 13.1343 13.688 13.3509C13.5705 13.5523 13.455 13.742 13.369 13.8507C12.7265 14.6628 11.5473 14.8003 10.7352 14.1579C9.92306 13.5154 9.78556 12.3362 10.428 11.524C10.514 11.4154 10.6721 11.2593 10.8411 11.0985C11.0228 10.9257 11.2554 10.7121 11.5187 10.4743C12.0459 9.99823 12.7065 9.41624 13.3516 8.85308C13.9971 8.28953 14.6289 7.74314 15.0993 7.33775C15.3345 7.13502 15.5294 6.96748 15.6656 6.85058L15.8793 6.66724Z" fill="url(#ft__N__target4)"/><defs><linearGradient id="ft__N__target0" x1="9.14286" y1="2" x2="16.8054" y2="20.9218" gradientUnits="userSpaceOnUse"><stop stop-color="#F4F4F4"/><stop offset="1" stop-color="#CBCBCB"/></linearGradient><radialGradient id="ft__N__target1" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(4.46 17.317) scale(15.6599 23.6791)"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 94%,#000)"/><stop offset="0.501441" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 99%,#000)"/></radialGradient><linearGradient id="ft__N__target2" x1="8.5" y1="14.0001" x2="6.17929" y2="16.7148" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" stop-opacity="0" style="stop-color:color-mix(in srgb,currentColor 94%,#000)"/><stop offset="0.579857" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 94%,#000)"/></linearGradient><linearGradient id="ft__N__target3" x1="15.4799" y1="14.3945" x2="17.8179" y2="16.7144" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" stop-opacity="0" style="stop-color:color-mix(in srgb,currentColor 99%,#000)"/><stop offset="0.5625" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 99%,#000)"/></linearGradient><linearGradient id="ft__N__target4" x1="10.0234" y1="6.51703" x2="15.1733" y2="13.1398" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/></linearGradient></defs></svg>',
  spark:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path d="M15.2471 20.258C15.0239 21.2213 14.2011 21.9189 13.2283 21.9935L13.0552 22.0001H10.9435C9.95406 22.0001 9.0883 21.3552 8.79658 20.4236L8.75115 20.2563L8.3457 18.5H15.6539L15.2471 20.258Z" fill="url(#ft__N__spark0)"/><path d="M15.2471 20.258C15.0239 21.2213 14.2011 21.9189 13.2283 21.9935L13.0552 22.0001H10.9435C9.95406 22.0001 9.0883 21.3552 8.79658 20.4236L8.75115 20.2563L8.3457 18.5H15.6539L15.2471 20.258Z" fill="url(#ft__N__spark1)"/><path d="M8.23048 18H15.7698L16.4137 15.2167C16.4247 15.1692 16.4493 15.1259 16.4846 15.0922C18.3144 13.3448 19.25 11.388 19.25 9.25146C19.25 5.2474 16.0041 2.00146 12 2.00146C7.99593 2.00146 4.75 5.2474 4.75 9.25146C4.75 11.388 5.68616 13.3448 7.51701 15.0922C7.55234 15.126 7.57702 15.1693 7.58801 15.2169L8.23048 18Z" fill="url(#ft__N__spark2)"/><path d="M8.46077 18.9994L8.11377 17.4995H15.8858L15.5378 18.9994H8.46077Z" fill="url(#ft__N__spark3)"/><defs><radialGradient id="ft__N__spark0" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(7.41892 7.57078) rotate(71.8063) scale(14.468 24.6328)"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 73%,#fff)"/><stop offset="0.376456" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 88%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 91%,#000)"/></radialGradient><linearGradient id="ft__N__spark1" x1="11.9993" y1="18.5" x2="11.9995" y2="22.0001" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 91%,#000)"/><stop offset="1" stop-color="currentColor" stop-opacity="0" style="stop-color:color-mix(in srgb,currentColor 91%,#000)"/></linearGradient><radialGradient id="ft__N__spark2" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(7.16593 4.01193) rotate(74.8372) scale(18.226 26.4109)"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 73%,#fff)"/><stop offset="0.376456" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 88%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 91%,#000)"/></radialGradient><linearGradient id="ft__N__spark3" x1="11.385" y1="18.0953" x2="12.7254" y2="20.8743" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 55%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 72%,#fff)"/></linearGradient></defs></svg>',
  eye:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path d="M12 2C6.47715 2 2 6.47715 2 12C2 17.5228 6.47715 22 12 22C17.5228 22 22 17.5228 22 12C22 6.47715 17.5228 2 12 2Z" fill="url(#ft__N__eye0)"/><path d="M11.9931 6.64827C11.9435 6.28233 11.6295 6 11.25 6C10.836 6 10.5 6.336 10.5 6.75V12.75L10.5069 12.8517C10.5565 13.2177 10.8705 13.5 11.25 13.5H15.25L15.3517 13.4931C15.7177 13.4435 16 13.1295 16 12.75C16 12.336 15.664 12 15.25 12H12V6.75L11.9931 6.64827Z" fill="url(#ft__N__eye1)"/><defs><linearGradient id="ft__N__eye0" x1="5.33333" y1="0.888889" x2="15.3333" y2="23.1111" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 90%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/></linearGradient><linearGradient id="ft__N__eye1" x1="10.9813" y1="7.14796" x2="9.0098" y2="13.0941" gradientUnits="userSpaceOnUse"><stop stop-color="#FDFDFD"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 40%,#fff)"/></linearGradient></defs></svg>',
  flame:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path d="M10.7878 3.10263C11.283 2.09926 12.7138 2.09925 13.209 3.10263L15.567 7.88036L20.8395 8.6465C21.9468 8.8074 22.3889 10.1682 21.5877 10.9492L17.7724 14.6681L18.6731 19.9193C18.8622 21.0222 17.7047 21.8632 16.7143 21.3425L11.9984 18.8632L7.28252 21.3425C6.29213 21.8632 5.13459 21.0222 5.32374 19.9193L6.2244 14.6681L2.40916 10.9492C1.60791 10.1682 2.05005 8.8074 3.15735 8.6465L8.42988 7.88036L10.7878 3.10263Z" fill="url(#ft__N__flame0)"/><defs><linearGradient id="ft__N__flame0" x1="21.9942" y1="21.9276" x2="1.4273" y2="2.53037" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 85%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/></linearGradient></defs></svg>',
  alert:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path d="M10.0297 3.65893C10.8859 2.1111 13.1111 2.11108 13.9673 3.65888L21.7131 17.6603C22.5427 19.16 21.4581 20.9995 19.7443 20.9995H4.25323C2.53945 20.9995 1.45483 19.16 2.28438 17.6604L10.0297 3.65893Z" fill="url(#ft__N__alert0)"/><path d="M12.9973 17.0009C12.9973 16.4494 12.5502 16.0022 11.9987 16.0022C11.4471 16.0022 11 16.4494 11 17.0009C11 17.5524 11.4471 17.9996 11.9987 17.9996C12.5502 17.9996 12.9973 17.5524 12.9973 17.0009ZM12.7381 9.14764C12.6882 8.7816 12.3742 8.4997 11.9945 8.5C11.5802 8.50033 11.2447 8.83639 11.2451 9.2506L11.2487 13.7522L11.2556 13.854C11.3055 14.22 11.6196 14.5019 11.9993 14.5016C12.4135 14.5013 12.749 14.1652 12.7487 13.751L12.7451 9.2494L12.7381 9.14764Z" fill="url(#ft__N__alert1)"/><defs><linearGradient id="ft__N__alert0" x1="5.12461" y1="-0.392807" x2="16.7187" y2="23.4768" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 95%,#000)"/></linearGradient><linearGradient id="ft__N__alert1" x1="9.33556" y1="8.5" x2="13.7522" y2="18.4051" gradientUnits="userSpaceOnUse"><stop stop-color="#4A4A4A"/><stop offset="1" stop-color="#212121"/></linearGradient></defs></svg>',
  bank:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path d="M4 4.25C4 3.00736 5.00736 2 6.25 2H14.25C15.4926 2 16.5 3.00736 16.5 4.25V9.5H17.75C18.9926 9.5 20 10.5074 20 11.75V21.25C20 21.6642 19.6642 22 19.25 22C11.8104 22 9.78724 22 4.75 22C4.33579 22 4 21.6642 4 21.25V4.25Z" fill="url(#ft__N__bank0)"/><path d="M16.5 18.25C16.5 17.5596 15.9404 17 15.25 17H12L11 19.5L12 22H16.5V18.25Z" fill="url(#ft__N__bank1)"/><path d="M7.5 18.25C7.5 17.5596 8.05964 17 8.75 17H12V22H7.5V18.25Z" fill="url(#ft__N__bank2)"/><path d="M7.5 6.5C7.5 7.05228 7.94772 7.5 8.5 7.5C9.05229 7.5 9.5 7.05228 9.5 6.5C9.5 5.94772 9.05229 5.5 8.5 5.5C7.94772 5.5 7.5 5.94772 7.5 6.5ZM8.5 12.5C7.94772 12.5 7.5 12.9477 7.5 13.5C7.5 14.0523 7.94772 14.5 8.5 14.5C9.05229 14.5 9.5 14.0523 9.5 13.5C9.5 12.9477 9.05229 12.5 8.5 12.5ZM8.5 9C7.94772 9 7.5 9.44771 7.5 10C7.5 10.5523 7.94772 11 8.5 11C9.05229 11 9.5 10.5523 9.5 10C9.5 9.44771 9.05229 9 8.5 9ZM12 5.5C11.4477 5.5 11 5.94772 11 6.5C11 7.05228 11.4477 7.5 12 7.5C12.5523 7.5 13 7.05228 13 6.5C13 5.94772 12.5523 5.5 12 5.5ZM12 12.5C11.4477 12.5 11 12.9477 11 13.5C11 14.0523 11.4477 14.5 12 14.5C12.5523 14.5 13 14.0523 13 13.5C13 12.9477 12.5523 12.5 12 12.5ZM15.5 12.5C14.9477 12.5 14.5 12.9477 14.5 13.5C14.5 14.0523 14.9477 14.5 15.5 14.5C16.0523 14.5 16.5 14.0523 16.5 13.5C16.5 12.9477 16.0523 12.5 15.5 12.5ZM12 9C11.4477 9 11 9.44771 11 10C11 10.5523 11.4477 11 12 11C12.5523 11 13 10.5523 13 10C13 9.44771 12.5523 9 12 9Z" fill="url(#ft__N__bank3)"/><defs><linearGradient id="ft__N__bank0" x1="4" y1="2.625" x2="23.0814" y2="22.1682" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 95%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/></linearGradient><linearGradient id="ft__N__bank1" x1="12.3594" y1="17.4219" x2="16.1315" y2="20.1019" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 82%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 70%,#000)"/></linearGradient><linearGradient id="ft__N__bank2" x1="7.66071" y1="17.9375" x2="11.1061" y2="21.1591" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 82%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 70%,#000)"/></linearGradient><linearGradient id="ft__N__bank3" x1="10.2" y1="4.5" x2="13.488" y2="16.3367" gradientUnits="userSpaceOnUse"><stop stop-color="#FDFDFD"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 50%,#fff)"/></linearGradient></defs></svg>',
  users:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path d="M20.2503 10C21.2168 10 22.0003 10.7835 22.0003 11.75V15C22.0003 17.1004 20.3814 18.8228 18.3232 18.9872C18.2167 18.9957 18.109 19 18.0003 19C17.8667 19 17.7345 18.9934 17.6042 18.9806C15.5805 18.7818 14 17.0749 14 14.9988V11.75C14 10.8318 14.7071 10.0788 15.6065 10.0058L20.2503 10Z" fill="url(#ft__N__users0)"/><path d="M20.2503 10C21.2168 10 22.0003 10.7835 22.0003 11.75V15C22.0003 17.1004 20.3814 18.8228 18.3232 18.9872C18.2167 18.9957 18.109 19 18.0003 19C17.8667 19 17.7345 18.9934 17.6042 18.9806C15.5805 18.7818 14 17.0749 14 14.9988V11.75C14 10.8318 14.7071 10.0788 15.6065 10.0058L20.2503 10Z" fill="url(#ft__N__users1)" fill-opacity="0.5"/><path d="M8.25033 10C9.21683 10 10.0003 10.7835 10.0003 11.75V15C10.0003 17.1004 8.38136 18.8228 6.32321 18.9872C6.21671 18.9957 6.10903 19 6.00033 19C5.86667 19 5.73454 18.9934 5.60425 18.9806C3.58046 18.7818 2 17.0749 2 14.9988V11.75C2 10.8318 2.70711 10.0788 3.60647 10.0058L8.25033 10Z" fill="url(#ft__N__users2)"/><path d="M8.25033 10C9.21683 10 10.0003 10.7835 10.0003 11.75V15C10.0003 17.1004 8.38136 18.8228 6.32321 18.9872C6.21671 18.9957 6.10903 19 6.00033 19C5.86667 19 5.73454 18.9934 5.60425 18.9806C3.58046 18.7818 2 17.0749 2 14.9988V11.75C2 10.8318 2.70711 10.0788 3.60647 10.0058L8.25033 10Z" fill="url(#ft__N__users3)" fill-opacity="0.5"/><path d="M14.7541 10C15.7205 10 16.5041 10.7835 16.5041 11.75V16.499C16.5041 18.9848 14.4889 21 12.003 21C9.51714 21 7.50195 18.9848 7.50195 16.499V11.75C7.50195 10.7835 8.28545 10 9.25195 10H14.7541Z" fill="url(#ft__N__users4)"/><path d="M14.7541 10C15.7205 10 16.5041 10.7835 16.5041 11.75V16.499C16.5041 18.9848 14.4889 21 12.003 21C9.51714 21 7.50195 18.9848 7.50195 16.499V11.75C7.50195 10.7835 8.28545 10 9.25195 10H14.7541Z" fill="url(#ft__N__users5)"/><path d="M18.5 4C19.8807 4 21 5.11929 21 6.5C21 7.88071 19.8807 9 18.5 9C17.1193 9 16 7.88071 16 6.5C16 5.11929 17.1193 4 18.5 4Z" fill="url(#ft__N__users6)"/><path d="M5.5 4C6.88071 4 8 5.11929 8 6.5C8 7.88071 6.88071 9 5.5 9C4.11929 9 3 7.88071 3 6.5C3 5.11929 4.11929 4 5.5 4Z" fill="url(#ft__N__users7)"/><path d="M12 3C13.6569 3 15 4.34315 15 6C15 7.65685 13.6569 9 12 9C10.3431 9 9 7.65685 9 6C9 4.34315 10.3431 3 12 3Z" fill="url(#ft__N__users8)"/><defs><linearGradient id="ft__N__users0" x1="15.9025" y1="11.1964" x2="20.7033" y2="18.0107" gradientUnits="userSpaceOnUse"><stop offset="0.125321" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 99%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 89%,#000)"/></linearGradient><radialGradient id="ft__N__users1" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(12.7427 14.2891) scale(6.43822 12.2867)"><stop offset="0.432701" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 76%,#000)"/><stop offset="1" stop-color="currentColor" stop-opacity="0" style="stop-color:color-mix(in srgb,currentColor 76%,#000)"/></radialGradient><linearGradient id="ft__N__users2" x1="3.90251" y1="11.1964" x2="8.70327" y2="18.0107" gradientUnits="userSpaceOnUse"><stop offset="0.125321" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 73%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 99%,#fff)"/></linearGradient><radialGradient id="ft__N__users3" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(12.592 14.2891) rotate(180) scale(7.12497 13.5973)"><stop offset="0.432701" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 76%,#000)"/><stop offset="1" stop-color="currentColor" stop-opacity="0" style="stop-color:color-mix(in srgb,currentColor 76%,#000)"/></radialGradient><linearGradient id="ft__N__users4" x1="9.64269" y1="11.4623" x2="15.6573" y2="19.3219" gradientUnits="userSpaceOnUse"><stop offset="0.125321" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 59%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 73%,#fff)"/></linearGradient><linearGradient id="ft__N__users5" x1="12.003" y1="8.69048" x2="21.131" y2="22.6477" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" stop-opacity="0" style="stop-color:color-mix(in srgb,currentColor 89%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 79%,#fff)"/></linearGradient><linearGradient id="ft__N__users6" x1="17.189" y1="4.66468" x2="19.7372" y2="8.73356" gradientUnits="userSpaceOnUse"><stop offset="0.125321" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 99%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 89%,#000)"/></linearGradient><linearGradient id="ft__N__users7" x1="4.18902" y1="4.66468" x2="6.7372" y2="8.73356" gradientUnits="userSpaceOnUse"><stop offset="0.125321" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 73%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 99%,#fff)"/></linearGradient><linearGradient id="ft__N__users8" x1="10.4268" y1="3.79761" x2="13.4846" y2="8.68027" gradientUnits="userSpaceOnUse"><stop offset="0.125321" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 59%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 73%,#fff)"/></linearGradient></defs></svg>',
  file:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path d="M6 22H18C19.1046 22 20 21.1046 20 20V9L15 7L13 2H6C4.89543 2 4 2.89543 4 4V20C4 21.1046 4.89543 22 6 22Z" fill="url(#ft__N__file0)"/><path d="M6 22H18C19.1046 22 20 21.1046 20 20V9L15 7L13 2H6C4.89543 2 4 2.89543 4 4V20C4 21.1046 4.89543 22 6 22Z" fill="url(#ft__N__file1)" fill-opacity="0.5"/><path d="M13 7.5V2L20 9H14.5C13.6716 9 13 8.32843 13 7.5Z" fill="url(#ft__N__file2)"/><path d="M8.75 11.5C8.33579 11.5 8 11.8358 8 12.25C8 12.6642 8.33579 13 8.75 13H15.25C15.6642 13 16 12.6642 16 12.25C16 11.8358 15.6642 11.5 15.25 11.5H8.75ZM8.75 14.25C8.33579 14.25 8 14.5858 8 15C8 15.4142 8.33579 15.75 8.75 15.75H15.25C15.6642 15.75 16 15.4142 16 15C16 14.5858 15.6642 14.25 15.25 14.25H8.75ZM8.75 17C8.33579 17 8 17.3358 8 17.75C8 18.1642 8.33579 18.5 8.75 18.5H15.25C15.6642 18.5 16 18.1642 16 17.75C16 17.3358 15.6642 17 15.25 17H8.75Z" fill="url(#ft__N__file3)" fill-opacity="0.9"/><defs><linearGradient id="ft__N__file0" x1="15.2" y1="2" x2="16.8215" y2="18.8699" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 73%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 85%,#fff)"/></linearGradient><radialGradient id="ft__N__file1" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(20.6667 2.625) rotate(133.623) scale(12.562 7.41695)"><stop offset="0.362364" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/><stop offset="1" stop-color="currentColor" stop-opacity="0" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/></radialGradient><linearGradient id="ft__N__file2" x1="16.4883" y1="4.91667" x2="14.7383" y2="7.83333" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 58%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 50%,#fff)"/></linearGradient><linearGradient id="ft__N__file3" x1="16" y1="21.3" x2="8.19591" y2="8.57981" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 57%,#fff)"/><stop offset="1" stop-color="white"/></linearGradient></defs></svg>',
  chat:'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><path fill-rule="evenodd" clip-rule="evenodd" d="M22 13.5C22 9.35786 18.6421 6 14.5 6C10.3579 6 7 9.35786 7 13.5C7 17.6421 10.3579 21 14.5 21C15.5997 21 16.6459 20.7628 17.5886 20.3363C18.8468 20.6267 20.2018 20.8765 20.8251 20.9875C21.5127 21.1099 22.1116 20.5063 21.9783 19.8173C21.8605 19.2085 21.5988 17.9 21.2966 16.6749C21.748 15.71 22 14.6335 22 13.5ZM14.5171 18H14.4827C14.4884 18.0001 14.4941 18.0001 14.4999 18.0001C14.5056 18.0001 14.5114 18.0001 14.5171 18Z" fill="url(#ft__N__chat0)"/><path fill-rule="evenodd" clip-rule="evenodd" d="M2 10.5C2 6.35786 5.35791 3 9.5 3C13.6421 3 17 6.35786 17 10.5C17 14.6421 13.6421 18 9.5 18C8.40027 18 7.35413 17.7628 6.41138 17.3363C5.1532 17.6267 3.79822 17.8765 3.17493 17.9875C2.4873 18.1099 1.88843 17.5063 2.02173 16.8173C2.13953 16.2085 2.40125 14.9 2.70337 13.6749C2.25195 12.71 2 11.6335 2 10.5ZM9.48291 15H9.51733C9.5116 15.0001 9.50586 15.0001 9.50012 15.0001C9.49438 15.0001 9.48865 15.0001 9.48291 15Z" fill="url(#ft__N__chat1)"/><defs><radialGradient id="ft__N__chat0" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(11.0266 10.0047) rotate(49.2441) scale(10.5735 10.5821)"><stop offset="0.63" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 90%,#000)"/><stop offset="0.85" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 99%,#fff)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 91%,#fff)"/></radialGradient><linearGradient id="ft__N__chat1" x1="2" y1="3" x2="17.0034" y2="18" gradientUnits="userSpaceOnUse"><stop stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/><stop offset="1" stop-color="currentColor" style="stop-color:color-mix(in srgb,currentColor 98%,#000)"/></linearGradient></defs></svg>',
};
let _tiN=0;
const TI=k=>TICO[k]?TICO[k].replace(/__N__/g,++_tiN+'_'):ICO[k];

const NAV=[
  {v:'overview',label:'Overview',ico:'grid'},
  {v:'leads',label:'Leads',ico:'users'},
  {v:'clients',label:'Clients',ico:'person'},
  {v:'accounts',label:'Accounts',ico:'layers'},
  {v:'activity',label:'Activity',ico:'pulse'},
  {v:'payouts',label:'Payouts',ico:'wallet'},
  {v:'kyc',label:'KYC',ico:'shield'},
  {v:'tickets',label:'Tickets',ico:'chat'},
  {v:'orders',label:'Orders',ico:'file'},
  {v:'offers',label:'Offers',ico:'tag'},
  {v:'pool',label:'Built-in Terminal',ico:'bank'},
  {v:'mail',label:'Mail',ico:'mail'},
  {v:'telegram',label:'Telegram',ico:'telegram'},
  {v:'telemetry',label:'Telemetry',ico:'trend'},
  {v:'settings',label:'Settings',ico:'gear'},
];
$('side-nav').innerHTML=NAV.map(n=>
  `<button class="sb-link" data-v="${n.v}" onclick="go('${n.v}')" title="${n.label}">${NICO[n.v]||ICO[n.ico]}<span class="sb-txt">${n.label}</span></button>`).join('');

/* Mobile bottom bar: the 4 most-used sections; "More" opens the drawer with
   the full list. Same go()/NAV as the sidebar — one source of truth.
   Leads i Orders to codzienna robota (Telegram -> zamowienie -> mark paid),
   a siedzialy w szufladzie; Payouts/KYC sa od swieta i tam wracaja. */
// Kolorowe ikony menu także w dolnym pasku; własne id gradientów, bo menu boczne jest na tej samej stronie.
const botIco=k=>(NICO[k]||'').replace(/fc-/g,'fcb-');
const MORE_ICO='<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M240,64V192a16,16,0,0,1-16,16H32a16,16,0,0,1-16-16V64A16,16,0,0,1,32,48H224A16,16,0,0,1,240,64Z" opacity="0.2"/><path d="M140,128a12,12,0,1,1-12-12A12,12,0,0,1,140,128Zm56-12a12,12,0,1,0,12,12A12,12,0,0,0,196,116ZM60,116a12,12,0,1,0,12,12A12,12,0,0,0,60,116Z"/></svg>';
$('botnav').innerHTML=['overview','leads','orders','accounts'].map(v=>{
  const n=NAV.find(x=>x.v===v);
  return `<button class="botnav-btn" data-v="${n.v}" onclick="go('${n.v}')">${botIco(n.v)||ICO[n.ico]}<span>${n.label}</span></button>`;
}).join('')+`<button class="botnav-btn" onclick="toggleSide(true)" aria-label="All sections">${botIco('more')||MORE_ICO}<span>More</span></button>`;

const TITLES={
  overview:['Overview','Platform health and items waiting for you'],
  leads:['Leads','Applications from the landing page, and who they turned into'],
  clients:['Clients','Everyone with a portal account — including people who signed up on their own'],
  accounts:['Accounts','All challenge accounts and their live risk metrics'],
  activity:['Activity','Who claimed their account, who signs in, and what each client did'],
  payouts:['Payouts','Every payout booked so far, plus requests waiting for review'],
  kyc:['KYC','Identity verifications awaiting review'],
  tickets:['Tickets','Support conversations with traders'],
  orders:['Orders','Purchases and revenue'],
  offers:['Flash Sale Offers','Time-limited discounts per trader or for everyone, plus the Free Trade Case'],
  pool:['Built-in Terminal','MT5 accounts, sign-ins and the pool of accounts ready to assign'],
  mail:['Mail','Every e-mail the platform tried to send — and which ones failed'],
  telegram:['Telegram','Channels, bots and the posting queue — all in one place'],
  telemetry:['Telemetry','Product events from the last 14 days'],
  settings:['Settings','Admin access and runtime configuration'],
};
/* ---------- theme (shared pf_theme2 key with the trader portal) ---------- */
const THEME_SUN='<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M184,128a56,56,0,1,1-56-56A56,56,0,0,1,184,128Z" opacity="0.2"/><path d="M120,40V16a8,8,0,0,1,16,0V40a8,8,0,0,1-16,0Zm72,88a64,64,0,1,1-64-64A64.07,64.07,0,0,1,192,128Zm-16,0a48,48,0,1,0-48,48A48.05,48.05,0,0,0,176,128ZM58.34,69.66A8,8,0,0,0,69.66,58.34l-16-16A8,8,0,0,0,42.34,53.66Zm0,116.68-16,16a8,8,0,0,0,11.32,11.32l16-16a8,8,0,0,0-11.32-11.32ZM192,72a8,8,0,0,0,5.66-2.34l16-16a8,8,0,0,0-11.32-11.32l-16,16A8,8,0,0,0,192,72Zm5.66,114.34a8,8,0,0,0-11.32,11.32l16,16a8,8,0,0,0,11.32-11.32ZM48,128a8,8,0,0,0-8-8H16a8,8,0,0,0,0,16H40A8,8,0,0,0,48,128Zm80,80a8,8,0,0,0-8,8v24a8,8,0,0,0,16,0V216A8,8,0,0,0,128,208Zm112-88H216a8,8,0,0,0,0,16h24a8,8,0,0,0,0-16Z"/></svg>';
const THEME_MOON='<svg viewBox="0 0 256 256" fill="currentColor" aria-hidden="true" focusable="false"><path d="M227.89,147.89A96,96,0,1,1,108.11,28.11,96.09,96.09,0,0,0,227.89,147.89Z" opacity="0.2"/><path d="M233.54,142.23a8,8,0,0,0-8-2,88.08,88.08,0,0,1-109.8-109.8,8,8,0,0,0-10-10,104.84,104.84,0,0,0-52.91,37A104,104,0,0,0,136,224a103.09,103.09,0,0,0,62.52-20.88,104.84,104.84,0,0,0,37-52.91A8,8,0,0,0,233.54,142.23ZM188.9,190.34A88,88,0,0,1,65.66,67.11a89,89,0,0,1,31.4-26A106,106,0,0,0,96,56,104.11,104.11,0,0,0,200,160a106,106,0,0,0,14.92-1.06A89,89,0,0,1,188.9,190.34Z"/></svg>';
function themeNow(){return document.documentElement.dataset.theme==='dark'?'dark':'light'}
function paintTheme(){
  const t=themeNow();
  document.querySelectorAll('.theme-toggle').forEach(b=>{
    b.innerHTML=(t==='dark'?THEME_SUN:THEME_MOON)
      +'<span class="sb-txt">'+(t==='dark'?'Light mode':'Dark mode')+'</span>';
    b.title=t==='dark'?'Switch to light mode':'Switch to dark mode';
  });
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content',t==='dark'?'#0b0d12':'#f6f7fb');
}
function toggleTheme(){
  const next=themeNow()==='dark'?'light':'dark';
  document.documentElement.dataset.theme=next;
  try{localStorage.setItem('pf_theme2',next)}catch(e){}
  paintTheme();
  /* Charts snapshot token colors at render time — repaint the active view. */
  if(typeof VIEW!=='undefined')go(VIEW);
  /* The account slide-over lives outside #view — redraw its chart too. */
  if(window._oAcc&&document.getElementById('o-chart'))drawAdminChart();
}
paintTheme();

/* Pasek narzedzi kazdego widoku przykleja sie POD topbarem, a topbar zmienia
   wysokosc (safe-area w PWA, zawiniety tytul, doladowane fonty, obrot). Pomiar
   raz przy starcie i na `resize` zostawial stara wysokosc i pasek stawal w
   polowie ekranu — ResizeObserver lapie kazda zmiane. */
const measureTopbar=()=>{const tb=document.querySelector('.topbar');
  if(tb&&tb.offsetHeight)document.documentElement.style.setProperty('--tb-h',tb.offsetHeight+'px')};
measureTopbar();
addEventListener('resize',measureTopbar);
if(window.ResizeObserver&&document.querySelector('.topbar'))
  new ResizeObserver(measureTopbar).observe(document.querySelector('.topbar'));
/* Akcja w pasku widoku („+ Add lead", „↓ CSV"…): na telefonie sama ikona
   w kwadracie 40 px (etykieta w aria-label/title), zeby pasek trzymal
   2 wiersze: szukajka + akcje, pod spodem filtry przewijane w bok. */
/* Pasek filtrów na telefonie przewija się w bok, a klik w filtr przerysowuje
   widok od zera (innerHTML) — pasek wracał na początek i wybrany chip uciekał
   za ekran. Przewinięcie pamiętane per widok i przywracane zaraz po
   przerysowaniu; wybrany chip zawsze zostaje w polu widzenia. */
const TB_SCROLL={};
addEventListener('scroll',e=>{const t=e.target;
  if(t&&t.classList&&t.classList.contains('tb-filters'))TB_SCROLL[VIEW]=t.scrollLeft},true);
function tbRestoreScroll(){
  const f=document.querySelector('#view>.toolbar .tb-filters');
  if(!f||f._tbOk||f.scrollWidth<=f.clientWidth)return;
  f._tbOk=true;
  f.scrollLeft=TB_SCROLL[VIEW]||0;
  const on=f.querySelector('.seg button.on:not([data-all])');
  if(!on)return;
  const r=on.getBoundingClientRect(),fr=f.getBoundingClientRect(),m=16;
  if(r.left<fr.left+m)f.scrollLeft-=fr.left+m-r.left;
  else if(r.right>fr.right-m)f.scrollLeft+=r.right-(fr.right-m);
  TB_SCROLL[VIEW]=f.scrollLeft;
}
if(typeof MutationObserver!=="undefined"&&document.getElementById("view"))
  new MutationObserver(tbRestoreScroll).observe(document.getElementById('view'),{childList:true});
const tbAct=(ico,label,onclick,cls='btn-o',title='')=>`<button class="${cls} sm tb-act" onclick="${onclick}"
    aria-label="${esc(label)}" title="${esc(title||label)}"><span class="tb-ico" aria-hidden="true">${ico}</span><span class="tb-lbl">${esc(label)}</span></button>`;

let VIEW='overview';

/* ---------- wiersze z importu ewidencji wyplat ----------
   Za adresem `…@imported.local` nie stoi klient, ktory sie zapisal, tylko wiersz
   z CSV-ki. Sa potrzebne (prawdziwe wyplaty, prawdziwe certyfikaty), ale na
   listach, po ktorych szuka sie LUDZI, topia prawdziwe konta. Domyslnie ukryte,
   z jednym przelacznikiem na caly panel -- pytanie brzmi "czy dzis patrze takze
   na archiwum", a nie "czy patrze na nie w tej jednej tabeli". */
let IMPORTED=localStorage.getItem('pf_admin_imported')==='1';
const impQ=(sep='?')=>IMPORTED?sep+'imported=1':'';
const impPill=()=>` · <span class="statlink" onclick="toggleImported()"
  title="Rows imported from the payout records: real payouts, but nobody signed up for them"
  >imported ${IMPORTED?'shown':'hidden'}</span>`;
/* Ten sam warunek, ktory serwer stosuje przy `?imported=0` (main.py:_nie_import).
   Potrzebny tutaj, bo JEDNA lista filtruje sie w przegladarce: `/api/admin/payouts`
   celowo oddaje PELNA ksiege pieniedzy -- to jedyna droga do wystawienia
   certyfikatu, wiec endpoint nie ma prawa niczego chowac. Patrz renderPayoutsView. */
const DOMENA_ARCHIWALNA='@imported.local';
const zArchiwum=r=>String(r&&r.trader_email||'').endsWith(DOMENA_ARCHIWALNA);
/* Czy klienci z darmowego lejka są na liście. Osobno od filtrów w grupie, bo
   to inne pytanie: tamte zawężają „jakich", ten mówi „czy w ogóle". Domyślnie
   pokazani — gdyby domyślnie byli ukryci, panel po wdrożeniu wyglądałby jak
   utrata połowy bazy. */
let FREE_SHOWN=localStorage.getItem('pf_admin_free')!=='0';
function toggleFree(on){
  FREE_SHOWN=!!on;
  localStorage.setItem('pf_admin_free',FREE_SHOWN?'1':'0');
  /* Filtr jest po stronie przegladarki, wystarczy przerysowac — ale TEN widok,
     w ktorym stoi checkbox. Sztywne renderClients() z zakladki Activity
     rysowalo liste klientow pod naglowkiem Activity (ta sama pulapka, co
     kiedys karty Telegrama i go('settings')). */
  if(VIEW==='activity')renderActivity();
  else if(VIEW==='payouts')renderPayoutsView();
  else if(VIEW==='orders')renderOrders();
  else if(VIEW==='accounts')renderAccounts();
  else if(VIEW==='kyc')renderKyc();
  else if(VIEW==='tickets')renderTickets();
  else renderClients();
}
/* „Free" to werdykt z `origin` (backend, app/origin.py): lead z darmowego
   lejka LUB grant „free program" LUB ktorykolwiek sygnal z Afryki (kraj z IP
   przy rejestracji/logowaniu, prefiks numeru, KYC, IP zgloszenia). `desk`
   zostaje jak byl (sam lejek) — steruje Telegramem, nie tym filtrem. */
const isFreeOrigin=t=>!!(t&&t.origin&&t.origin.free)||(t&&t.desk==='free');
const freeCheckbox=()=>`<label style="display:flex;align-items:flex-start;gap:6px;font-size:12.5px;cursor:pointer;user-select:none"
    title="Free traffic: a lead from the free funnel, a free account (any grant except Buy 1 Get 1 and imported records), or a client whose country is in Africa or South Asia (India, Pakistan, Bangladesh, Nepal, Sri Lanka — from KYC, phone prefix or IP). Unticking hides them.">
    <input type="checkbox" ${FREE_SHOWN?'checked':''} onchange="toggleFree(this.checked)">Free</label>`;
/* Chip mowi nie tylko ZE free, ale i SKAD: kraj obok, powody w tooltipie —
   inaczej „Free" przy kliencie z polskim KYC wyglada jak blad panelu. */
const COUNTRY_VIA={kyc:'KYC document',phone:'phone prefix at checkout',login:'IP at last sign-in',
  signup:'IP at sign-up',['lead-phone']:'phone prefix on the lead',['lead-ip']:'IP of the application'};
const countryTitle=o=>o&&o.country
  ?`Country from ${COUNTRY_VIA[o.country_via]||o.country_via||'a signal'}`
  :'No country yet — none of: KYC, phone at checkout, IP at sign-up / sign-in, lead phone or application IP. Fills in at their next sign-in.';
/* Mala pigulka, nie `.chip` z panelu bocznego (padding 5x10, pelna czcionka):
   w waskiej kolumnie tamta lamala sie w pol — „Free" w jednej linii, „· NG" w
   drugiej. `nowrap` trzyma separator i pigulke razem; style inline, bo
   admin.css idzie przez @import i potrafi wisiec w cache po deployu. */
const ORG_CHIP='display:inline-block;white-space:nowrap;font-size:10.5px;line-height:1.5;font-weight:600;'
  +'letter-spacing:.02em;padding:0 6px;border-radius:999px;border:1px solid var(--line);'
  +'background:var(--panel2);color:var(--muted);vertical-align:1px';
function freeChip(t){
  const o=(t&&t.origin)||{};
  if(!isFreeOrigin(t))return o.country?`<span style="white-space:nowrap"> · <span class="muted" title="${esc(countryTitle(o))}">${esc(o.country)}</span></span>`:'';
  const why=(o.via||[]).join(', ')||'free funnel';
  return `<span style="white-space:nowrap"> <span class="org-chip" style="${ORG_CHIP}" title="${esc(why)}${o.country?' · '+esc(countryTitle(o)):''}">Free${o.country?' · '+esc(o.country):''}</span></span>`;
}
/* Filtr po odczytanym kraju: lista zbudowana z tego, co JEST na liście (z
   licznikami), plus „No country" — bo brak kraju to tez odpowiedz: nikt bez
   sygnalu nie jest jeszcze niczyj, dostanie go przy nastepnym logowaniu. */
const krajWiersza=t=>(t&&t.origin&&t.origin.country)||'';
/* Wybor trzymany NA STALE (localStorage, jak checkbox Free) i WSPOLNY dla
   Clients i Activity: kto filtruje po kraju, filtruje po tym samym kraju w
   obu miejscach, a po wyjsciu ze strony filtr ma czekac tam, gdzie go zostawil. */
let COUNTRY_FILTER='';
try{COUNTRY_FILTER=localStorage.getItem('pf_admin_country')||''}catch(e){}
function setCountryFilter(v,render){
  COUNTRY_FILTER=v||'';
  try{localStorage.setItem('pf_admin_country',COUNTRY_FILTER)}catch(e){}
  if(typeof window[render]==='function')window[render]();
}
function countrySelect(all,render){
  const n={};all.forEach(t=>{const k=krajWiersza(t)||'-';n[k]=(n[k]||0)+1});
  const cur=COUNTRY_FILTER;
  /* Zapamietany kraj, ktorego nie ma na tej liscie, dalej jest wybrany
     (lista bylaby pusta) — opcja pokazuje go z zerem, zeby dalo sie go zdjac. */
  if(cur&&cur!=='-'&&!n[cur])n[cur]=0;
  const opts=Object.keys(n).filter(k=>k!=='-').sort().map(k=>`<option value="${k}"${cur===k?' selected':''}>${k} · ${n[k]}</option>`).join('');
  return `<select class="inp" style="width:auto;padding:6px 30px 6px 10px;background-position:right 10px center;font-size:12.5px" aria-label="Country"
      title="Country from KYC, phone prefix or IP. “No country” = no signal yet; it fills in at the next sign-in. Remembered across visits and shared by every tab."
      onchange="setCountryFilter(this.value,'${render}')">
      <option value="">Any country</option>${opts}${n['-']?`<option value="-"${cur==='-'?' selected':''}>No country · ${n['-']}</option>`:''}</select>`;
}
const pasujeKraj=(t,c)=>!c||(c==='-'?!krajWiersza(t):krajWiersza(t)===c);
function toggleImported(){
  IMPORTED=!IMPORTED;
  localStorage.setItem('pf_admin_imported',IMPORTED?'1':'0');
  go(VIEW);   // filtr siedzi na serwerze, wiec samo przerysowanie nic nie zmieni
}

/* Ekran przejscia: paski trzymaja wysokosc widoku, kolko w kolorze akcentu mowi,
   ze cos sie dzieje. Same paski na ciemnym motywie czytaly sie jako pusty ekran. */
const LOADING_HTML=(h=260)=>`<div class="view-load">
  <div class="skel" style="height:110px;margin-bottom:16px"></div>
  <div class="skel" style="height:${h}px"></div>
  <div class="vl-mid"><span class="vl-ring"></span><span class="vl-txt">Loading…</span></div>
</div>`;
/* Szkielet w ksztalcie listy leadow: wysokosci ≈ docelowy wiersz/karta,
   zeby wstawienie danych nie podnosilo strony. */
const LEADS_SKEL=()=>`<div class="view-load">
  <div class="skel" style="height:44px;margin-bottom:10px"></div>
  <div class="skel" style="height:14px;width:40%;margin-bottom:10px"></div>
  ${'<div class="skel lead-skel-row"></div>'.repeat(6)}
  <div class="vl-mid"><span class="vl-ring"></span><span class="vl-txt">Loading…</span></div>
</div>`;

/* Numer przelaczenia. Widoki pisza do #view dopiero po powrocie z API, wiec
   wolniejszy POPRZEDNI widok potrafil skonczyc sie PO zmianie zakladki i nadpisac
   nowy — na ekranie zostawal naglowek "Payouts" nad tabela kont. Zlapane przy
   sprawdzaniu wskaznika ladowania. Gdy przebieg okaze sie nieaktualny, przerysowujemy
   biezacy widok; to rzadka sciezka, wiec dodatkowe zapytanie nic nie kosztuje. */
let PRZEJSCIE = 0;

/* ---------- adres pamieta, gdzie jestes ----------
   F5 wyrzucalo na Overview i kazalo szukac swojego miejsca od nowa. Adres
   `#widok:filtr?q=fraza` (np. `#leads:free?q=kowalski`) niesie caly stan listy:
   `:filtr` znika przy `all`, `?q=` przy pustej frazie, wiec typowy adres zostaje
   krotki i czytelny. Kodujemy tylko `q` — wartosci filtrow to `[a-z_]+`. */
const STAN_POL={
  accounts:['_accQ','_accFilter'], activity:['_jrnQ','_jrnFilter'],
  clients:['_cliQ','_cliFilter'],  kyc:['_kycQ','_kycFilter'],
  leads:['_leadQ','_leadFilter'],
  mail:['_mailQ','_mailFilter'],   orders:['_ordQ','_ordFilter'],
  payouts:['_payQ','_payFilter'],  pool:['_poolQ','_poolFilter'],
  tickets:['_tickQ','_tickFilter'],
};
let OSTATNI_HASZ='', ZAPIS_T=0, PIERWSZY_ZAPIS=true;

const haszZe=st=>st.view+(st.filter&&st.filter!=='all'?':'+st.filter:'')
                        +(st.q?'?q='+encodeURIComponent(st.q):'');

function budujHasz(){
  const [kluczQ,kluczF]=STAN_POL[VIEW]||[];
  return haszZe({view:VIEW, filter:kluczF?(window[kluczF]||'all'):'all',
                 q:kluczQ?(window[kluczQ]||''):''});
}
function czytajHasz(){
  const h=location.hash.slice(1);
  if(!h)return null;
  const i=h.indexOf('?');
  const lewa=i<0?h:h.slice(0,i);
  const q=i<0?'':(new URLSearchParams(h.slice(i+1)).get('q')||'');
  const j=lewa.indexOf(':');
  const view=j<0?lewa:lewa.slice(0,j);
  /* Biala lista na TITLES, nie na VIEWS: w VIEWS siedzi `_kycRender`, ktore NIE
     jest async — `go('_kycRender')` rzucilby na `undefined.then(...)` i zostawil
     bialy ekran. Nieznany hasz oddaje null i konczy sie cichym Overview. */
  return Object.prototype.hasOwnProperty.call(TITLES,view)?{view, filter:j<0?'all':lewa.slice(j+1), q}:null;
}
function ustawStan(st){
  const [kluczQ,kluczF]=STAN_POL[st.view]||[];
  if(kluczF)window[kluczF]=st.filter;
  if(kluczQ)window[kluczQ]=st.q;
}
function zapiszStan(push){
  const nowy=budujHasz();
  /* Pierwsze przejscie w sesji nie zostawia za soba wpisu: Wstecz ma wyjsc
     z panelu, a nie wracac na adres bez hasza, ktory nic nie znaczy. Flaga
     gasnie PRZED straznikiem — po F5 adres juz niesie wlasciwy hasz, wiec
     startowe `go()` konczy sie na strazniku i flaga zostawalaby zapalona,
     a nastepne przelaczenie zakladki nadpisywaloby wpis zamiast go dolozyc. */
  const pierwszy=PIERWSZY_ZAPIS; PIERWSZY_ZAPIS=false;
  /* Straznik robi z powtorek koszt zerowy — inaczej auto-odswiezanie co 12 s
     waliloby w limit `history` w Safari, a pisanie w wyszukiwarce zrobiloby
     jeden wpis w historii na znak. */
  if(nowy===OSTATNI_HASZ)return;
  OSTATNI_HASZ=nowy;
  try{history[push&&!pierwszy?'pushState':'replaceState'](null,'','/admin?pwa=1#'+nowy)}catch(_){}
}
const zapiszPozniej=()=>{clearTimeout(ZAPIS_T);ZAPIS_T=setTimeout(()=>zapiszStan(false),250)};
/* Filtry to kilkanascie wpisanych w HTML `onclick="window._xFilter=…;renderX()"`
   i nie wszystkie siedza w `.seg` (banner terminow, statlink, arkusz akcji na
   telefonie). Jeden listener na dokumencie lapie kazdy z nich bez dotykania
   kilkunastu miejsc; `setTimeout(…,0)` czeka, az inline onclick ustawi globala. */
document.addEventListener('click',()=>setTimeout(()=>zapiszStan(false),0));
addEventListener('hashchange',()=>{
  const h=location.hash.slice(1);
  if(h===OSTATNI_HASZ)return;   // wlasny zapis, nie ruch Wstecz/Dalej
  OSTATNI_HASZ=h;               // bzdurny hasz tez: go() nizej go nadpisze
  const st=czytajHasz();
  if(st)ustawStan(st);
  go(st?st.view:'overview');
});

function go(v){
  /* Re-render TEGO SAMEGO widoku (po akcji, undo, odswiezeniu) nie moze rzucac
     admina na gore listy: stara tresc zostaje do przyjscia danych (bez szkieletu,
     ktory skraca strone i ucina scroll), a po przerysowaniu wracamy w to samo
     miejsce. Nowa zakladka dostaje szkielet jak dotad. */
  const samWidok=v===VIEW&&!$('view').querySelector('.view-load');
  const wrocDo=samWidok?scrollY:0;
  const innyWidok=v!==VIEW;
  VIEW=v;
  zapiszStan(innyWidok);   // wpis w historii tylko na zmiane zakladki
  document.querySelectorAll('.sb-link[data-v],.botnav-btn[data-v]').forEach(b=>b.classList.toggle('on',b.dataset.v===v));
  const t=TITLES[v]||['',''];
  $('pg-title').textContent=t[0]; $('pg-crumb').textContent=t[1];
  toggleSide(false);
  const moj=++PRZEJSCIE;
  if(!samWidok)$('view').innerHTML=v==='leads'?LEADS_SKEL():LOADING_HTML(260);
  VIEWS[v]()
    .then(()=>{
      if(moj!==PRZEJSCIE){if(VIEWS[VIEW])VIEWS[VIEW]().catch(()=>{});return}
      if(wrocDo)scrollTo(0,wrocDo);
    })
    .catch(e=>{
      /* Blad zostaje W widoku z przyciskiem ponowienia. Sam toast znikal po
         paru sekundach i na ekranie zostawal wieczny szkielet ladowania. */
      if(moj!==PRZEJSCIE||String(e.message).includes('token'))return;
      $('view').innerHTML=`<div class="empty"><h3>Couldn't load this view</h3>
        <p>${esc(e.message)}</p>
        <button class="btn-p" style="margin-top:14px" onclick="go('${v}')">Try again</button></div>`;
    });
}
function toggleSide(open){
  $('side').classList.toggle('open',open);
  document.body.classList.toggle('nav-open',open);
}
/* scrim + Escape close the drawer (mobile only — the scrim lives in the <=960 MQ) */
document.addEventListener('click',e=>{
  if(!document.body.classList.contains('nav-open'))return;
  /* .botnav: "More" opens the drawer with this same click — without the
     exception the event bubbling to the document would close it immediately */
  if(e.target.closest('#side')||e.target.closest('.burger')||e.target.closest('.botnav'))return;
  toggleSide(false);
});
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'&&document.body.classList.contains('nav-open'))toggleSide(false);
});
function toggleCollapse(){const c=$('side').classList.toggle('collapsed');
  localStorage.setItem('pf_admin_collapsed',c?'1':'0')}
function toast(msg,kind='ok',ms=6000){
  const t=document.createElement('div');t.className='toast '+kind;t.textContent=msg;
  $('toasts').appendChild(t);
  setTimeout(()=>{t.classList.add('out');setTimeout(()=>t.remove(),380)},ms);
}
/* ---------- trwale usuwanie z oknem na cofniecie ----------
   Klikniete usuwanie NIE leci od razu: przez 5 s czeka w kolejce, a admin widzi
   toast z przyciskiem cofniecia i odliczaniem. Dopiero po tym czasie idzie
   zadanie na serwer. Dzieki temu "cofnij" nie musi NICZEGO odtwarzac -- po
   prostu nic sie nie stalo. Odtwarzanie skasowanego wiersza bylo alternatywa
   gorsza: certyfikat ma numer wdrukowany w kod QR, ktory klient ma juz u siebie,
   wiec wiersz odtworzony "taki sam" mialby inny numer i stare odwolania i tak
   zostalyby martwe. Wiersz zostaje widoczny na liscie przez cale odliczanie,
   wiec nie ma falszywego wrazenia, ze juz zniknal. */
const UNDO_MS=5000;
const UNDO_ICO='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"'
  +' stroke-linecap="round" stroke-linejoin="round"><path d="M9 14 4 9l5-5"/>'
  +'<path d="M4 9h10a6 6 0 0 1 0 12h-3"/></svg>';
const _czekajace=new Set();

/* Ostatnio klikniety przycisk — stad bierzemy WIERSZ do schowania. Faza
   przechwytywania, zeby zadzialalo tez dla przyciskow z inline onclick. */
let _ostatniPrzycisk=null;
addEventListener('click',e=>{
  const b=e.target&&e.target.closest&&e.target.closest('button');
  if(b)_ostatniPrzycisk=b;
},true);

function withUndo(opis,wykonaj,wiersz,onUndo){
  /* Wiersz znika OD RAZU, tak jak przy zwyklym usuwaniu — zadanie na serwer
     idzie dopiero po 5 s. Cofniecie w tym oknie przywraca wiersz i nic nie
     wysyla, wiec przywrocenie jest zawsze wierne: nie odtwarzamy rekordu,
     tylko go nie kasujemy. Odtwarzanie bylo alternatywa gorsza — certyfikat ma
     numer wdrukowany w kod QR, ktory klient ma juz u siebie, wiec wiersz
     odtworzony "taki sam" mialby inny numer. */
  const schowaj=wiersz&&wiersz.style?wiersz.style.display:null;
  if(wiersz&&wiersz.style)wiersz.style.display='none';

  const t=document.createElement('div');
  t.className='toast undo';
  t.innerHTML='<span class="undo-txt"></span>'
    +`<button class="undo-btn" type="button" aria-label="Restore">${UNDO_ICO}Undo</button>`;
  const txt=t.querySelector('.undo-txt');
  let zostalo=Math.round(UNDO_MS/1000);
  const rysuj=()=>{txt.textContent=`${opis} — undo within ${zostalo}s`};
  rysuj();
  $('toasts').appendChild(t);

  const zadanie={wykonaj};
  const sprzatnij=()=>{clearTimeout(zadanie.zegar);clearInterval(zadanie.tik);
    _czekajace.delete(zadanie);t.remove()};
  zadanie.anuluj=sprzatnij;
  zadanie.domknij=()=>{sprzatnij();wykonaj()};
  zadanie.tik=setInterval(()=>{zostalo--;if(zostalo>0)rysuj()},1000);
  zadanie.zegar=setTimeout(zadanie.domknij,UNDO_MS);
  t.querySelector('.undo-btn').onclick=()=>{
    sprzatnij();
    if(wiersz&&wiersz.style)wiersz.style.display=schowaj||'';
    /* Widoki bez zywego elementu wiersza (leady renderuja z window._leads)
       przywracaja swoj stan same. */
    if(onUndo)onUndo();
    toast('Restored — nothing was deleted.','ok',3500);
  };
  _czekajace.add(zadanie);
  return zadanie;
}

/* Wyjscie ze strony DOMYKA to, co czeka: admin widzial, ze wiersz zniknal, wiec
   zamkniecie karty nie moze go po cichu przywrocic. `keepalive` na zadaniu
   pozwala mu doleciec juz po zamknieciu strony. iOS w PWA nie wysyla
   `beforeunload` przy zamknieciu aplikacji — stad tez pagehide i schowanie. */
const domknijCzekajace=()=>{[..._czekajace].forEach(z=>z.domknij())};
addEventListener('beforeunload',domknijCzekajace);
addEventListener('pagehide',domknijCzekajace);
document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='hidden')domknijCzekajace()});

/* Toast "zrobione + Cofnij" dla akcji, ktore JUZ poszly na serwer, ale maja
   endpoint odwrotny (approve KYC -> reset). Inaczej niz withUndo: tam zadanie
   czeka 5 s w kolejce, tutaj cofniecie to drugi, jawny request. */
function undoToast(msg,onUndo,ms=8000){
  const t=document.createElement('div');
  t.className='toast undo';
  t.innerHTML='<span class="undo-txt"></span>'
    +`<button class="undo-btn" type="button" aria-label="Undo">${UNDO_ICO}Undo</button>`;
  t.querySelector('.undo-txt').textContent=msg;
  t.querySelector('.undo-btn').onclick=()=>{t.remove();onUndo()};
  $('toasts').appendChild(t);
  setTimeout(()=>{t.classList.add('out');setTimeout(()=>t.remove(),380)},ms);
}

function closeOver(){$('over').classList.remove('open')}
function openOver(title,html){$('o-title').textContent=title;$('o-body').innerHTML=html;$('over').classList.add('open')}

const STATUS_LBL={active:'evaluation',funded:'funded',failed:'failed',passed:'passed',provisioning:'provisioning'};
const PHASE_LBL={eval_1:'Phase 1',eval_2:'Phase 2',funded:'Funded'};
function mini(pct){const p=Math.min(100,Math.max(0,pct||0));
  const c=p>=100?'bad':p>=70?'warn':'ok';
  return `<div class="mini"><i class="${c}" style="width:${p}%"></i></div>`}

/* Kanał do leada, który nie ma czym wysłać, CHOWA swój przycisk — i wtedy brak
   konfiguracji wygląda dokładnie tak samo jak zepsuta funkcja. Ten pasek jest
   jedynym miejscem, gdzie widać różnicę, więc mówi wprost, której zmiennej
   brakuje, zamiast „off". Serwer zwraca `undefined` na starszym deployu:
   wtedy nie ma o czym meldować i chip się nie pojawia. */
function leadChannel(nazwa,brakuje){
  if(!Array.isArray(brakuje))return'';
  return brakuje.length
    ?`<span class="sys warn" title="Set it in the hosting environment, then redeploy">
        <span class="dot"></span>${nazwa}: <b>needs ${brakuje.map(esc).join(', ')}</b></span>`
    :`<span class="sys"><span class="dot"></span>${nazwa}: <b>on</b></span>`;
}

/* ============================ VIEWS ============================ */
const VIEWS={
 /* Telegram w jednym miejscu: stan kanałów, oba boty i kolejka postów.
    Powstało po zamrożeniu konta, którego objawem była CISZA — bot stracił
    uprawnienia we wszystkich kanałach naraz, nic nie zgłosiło błędu, a posty
    po prostu przestały wychodzić. Ta zakładka ma to pokazać, zanim ktoś
    zauważy po tygodniu, że kanał stoi. */
 async telegram(){
  const [kan,pb,rc,posty,tgp]=await Promise.all([
    api('/api/admin/telegram/overview',{timeoutMs:30000}).catch(()=>[]),
    api('/api/admin/payout-engine').catch(()=>null),
    api('/api/admin/reach').catch(()=>null),
    api('/api/admin/channel-posts').catch(()=>[]),
    /* Panel botów (admin-tg-bots.js): boty, kanały, lustra, zmiany do zatwierdzenia. */
    (typeof tgbZaladuj==='function'?tgbZaladuj():Promise.resolve(null)).catch(()=>null)]);

  /* Karty kanalow zniknely — powtarzaly to, co i tak widac w samych kanalach.
     Zostal po nich JEDEN wiersz: kanaly, na ktorych nic nie wyjdzie. Objawem
     zamrozenia byla CISZA, wiec alarm zostaje, sciana kart nie.
     `bot_admin` jest TROJSTANOWE: true / false / null — `null` znaczy „nie dalo
     sie sprawdzic" i NIE jest awaria, wiec nie trafia do alarmu. */
  const chore=(kan||[]).filter(k=>!k.configured||k.bot_admin===false);
  const tr=(kan||[]).find(k=>k.key==='trackrecord')||{};
  const alarm=chore.length?`<div class="warn-box" style="margin:0 0 16px"><div>
    <b>Nothing will be published on ${chore.length===1?'one channel':chore.length+' channels'}.</b>
    ${chore.map(k=>`<br>&middot; <b>${esc(k.title)}</b> &mdash; ${k.configured
      ?`the bot is not an administrator there, or <span class="mono">${esc(k.env)}</span> points at another chat`
      :`no token or chat id: set <span class="mono">${esc(k.env)}</span>`}`).join('')}
    <br><br>Telegram reports no error for this, and Vercel only picks up a changed variable
    on the <b>next build</b>.</div></div>`:'';

  const stan=p=>({draft:'pending',approved:'active',scheduled:'active',
                  published:'funded',failed:'failed'})[p.status]||'pending';
  /* Kolejność cyklu życia, nie alfabetyczna — po alfabecie wyszłoby
     approved, draft, failed, published, scheduled, czyli nic. `failed` na
     końcu, bo to ślepy zaułek, a nie etap. */
  const rangaStanu={draft:0,approved:1,scheduled:2,published:3,failed:4};
  const nazwaKanalu={mgmt:'Account Management',payouts:'Payouts',trackrecord:'Track Record'};
  const wiersz=p=>`<tr>
    <td data-sort="${esc(nazwaKanalu[p.channel]||p.channel)}">${esc(nazwaKanalu[p.channel]||p.channel)}</td>
    <td style="max-width:420px" data-sort="${esc((p.body||'').slice(0,150))}">${esc((p.body||'').slice(0,150))}${(p.body||'').length>150?'…':''}
      ${p.origin&&p.origin!=='panel'?`<div class="muted" style="font-size:11.5px;margin-top:3px">from archive: ${esc(p.origin)}</div>`:''}
      ${p.last_error?`<div style="color:var(--red);font-size:12px;margin-top:4px">${esc(p.last_error)}</div>`:''}</td>
    <td data-sort="${esc(p.proof||'')}">${p.proof?`<span class="chip mono">${esc(p.proof)}</span>`:'<span class="muted">—</span>'}</td>
    <td data-sort="${rangaStanu[p.status]??9}"><span class="status ${stan(p)}"><span class="dot"></span>${esc(p.status)}</span></td>
    <td data-sort="${esc(p.scheduled_for||'')}">${p.scheduled_for?dstr(p.scheduled_for):'<span class="muted">—</span>'}</td>
    <td style="white-space:nowrap">
      ${p.status==='published'
        ?`<button class="btn-o sm" onclick="previewPost(${p.id})" title="${p.post_url?'Open this post on Telegram':'No link — the channel has no username and no message id was stored'}">Preview</button>
          <button class="btn-o sm" onclick="editPost(${p.id})" title="Edit the text — the change goes live on Telegram">Edit</button>`
        :`<button class="btn-o sm" onclick="previewPost(${p.id})" title="How it will look on Telegram — and edit it">Preview</button>
          ${p.status==='draft'||p.status==='failed'?`<button class="btn-o sm" onclick="approvePost(${p.id})">Approve</button>`:''}
          ${p.status==='approved'||p.status==='scheduled'?`<button class="btn-o sm" onclick="schedulePost(${p.id})">Schedule</button>
            <button class="btn-p sm" onclick="publishPost(${p.id})">Publish</button>`:''}`}
      <button class="btn-o sm" onclick="deletePost(${p.id})" title="${p.status==='published'?'Removes it from the channel too':'Removes it from the queue'}">Delete</button>
    </td></tr>`;

  _postyKolejki=Object.fromEntries(posty.map(p=>[p.id,p]));
  _tytulyKanalow=Object.fromEntries((kan||[]).map(k=>[k.key,k.title]));
  const wKolejce=posty.filter(p=>p.status!=='published').length;
  /* Trzy podzakładki zamiast jednej ściany: przegląd (payouty, track record,
     zasięg), boty i kanały, kolejka postów. Wybór zostaje w localStorage,
     żeby powrót do zakładki nie wyrzucał na początek. */
  const sub=typeof tgbZakladka==='function'?tgbZakladka():'overview';
  const czeka=tgp?(tgp.changes||[]).filter(z=>z.status==='pending').length:0;
  const podzakladki=[['overview','Overview',''],
    ['bots','Bots &amp; channels',czeka?` <span class="count-pill">${czeka}</span>`:''],
    ['queue','Posting queue',wKolejce?` <span class="count-pill">${wKolejce}</span>`:'']];
  $('view').innerHTML=`
    ${alarm}
    <div class="seg" role="tablist" style="margin:0 0 16px;display:inline-flex">${podzakladki.map(([k,l,n])=>
      `<button role="tab" data-all="1" aria-selected="${sub===k}" class="${sub===k?'on':''}" onclick="tgbUstawZakladke('${k}')">${l}${n}</button>`).join('')}</div>
    ${sub==='bots'?(typeof tgbPanelHtml==='function'?tgbPanelHtml(tgp):'')
    :sub==='queue'?`
    <div class="sec-card">
      <h3>Posting queue <span class="count-pill">${wKolejce} waiting</span></h3>
      <div class="muted" style="font-size:12.5px;margin-bottom:10px">
        The tick releases <b>one overdue post per run</b>, so content comes back at a rhythm
        rather than in one dump. Every figure needs a source: with no
        <span class="mono">proof</span> a post may not carry an amount or a percentage;
        <span class="mono">payout:&lt;token&gt;</span> pins amounts to that payout,
        <span class="mono">stat:&lt;key&gt;:gte:&lt;value&gt;</span> is re-checked against live
        numbers — once at approval and again right before it goes out.
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;align-items:center">
        <button class="btn-p sm" onclick="newChannelPost('mgmt')">Write a post</button>
        <span style="width:1px;height:22px;background:var(--line)"></span>
        <span class="muted" style="font-size:12px">Refill from the old channel:</span>
        <input id="arch-file" class="inp" type="file" accept=".json,application/json"
          style="max-width:230px" onchange="archivePreview()">
        <input id="arch-h" class="inp" type="number" min="1" max="168" step="1" value="24"
          style="width:74px" title="Hours between posts">
        <button class="btn-o sm" onclick="importArchive()">Queue them</button>
      </div>
      <div id="arch-info" class="muted" style="font-size:12px;margin-bottom:10px">
        Pick the <span class="mono">messages.json</span> from the channel archive. Posts go in
        one every N hours, oldest first — the old channel ran about one a day.</div>
      ${posty.length?`<div class="tbl-wrap"><table class="tbl sortable" data-tkey="admin.channel-posts">
        <thead><tr><th>Channel</th><th>Body</th><th>Proof</th><th>Status</th><th>Scheduled</th><th class="no-sort"></th></tr></thead>
        <tbody>${posty.map(wiersz).join('')}</tbody></table></div>`
        :`<div class="muted">The queue is empty.</div>`}
    </div>`
    :`<div class="tg-cols">
      <div class="tg-col">
        ${payoutCardHtml(pb)}
        ${trackRecordCardHtml(tr)}
      </div>
      <div class="tg-col">
        ${reachCardHtml(rc)}
      </div>
    </div>`}`;
 },
 async overview(){
  const [s,pay,kyc,tick,orders]=await Promise.all([
    api('/api/stats'),api('/api/admin/payout-requests'),api('/api/admin/kyc'),
    api('/api/admin/tickets'),api('/api/admin/orders')]);
  /* Suma z serwera (cała tabela); lista zamówień niżej to tylko 100 ostatnich. */
  const revenue=s.revenue_usd!=null?s.revenue_usd:orders.filter(o=>o.status==='paid').reduce((x,o)=>x+o.amount_usd,0);
  // Do zrobienia przez admina: przegląd (review) i wysyłka (pending); `unlocked` czeka na tradera.
  const pendingPay=pay.filter(r=>r.status==='pending'||r.status==='review').length;
  const openTick=tick.filter(t=>t.status==='open').length;
  const tile=(cls,ico,lbl,val,sub)=>`<div class="stat-tile"><div class="tile-ic ${cls}">${TI(ico)}</div>
    <div><div class="lbl">${lbl}</div><div class="val">${val}</div>${sub?`<div class="sub">${sub}</div>`:''}</div></div>`;
  const todo=(n,label,view,ico,cls='blue')=>`<div class="todo ${n?'has':''}" onclick="go('${view}')">
    <div class="tile-ic ${cls}">${TI(ico)}</div>
    <div><div class="n">${n}</div><div class="l">${label}</div></div><span class="go">${ICO.arrow}</span></div>`;
  /* Konto z ZAKUPU czeka na rachunek z puli po cichu: mail z poświadczeniami
     wychodzi dopiero przy uzbrojeniu, więc póki pula jest pusta, nikt nawet nie
     próbuje wysyłać — i dziennik maili też milczy. Wiersz prowadzi do Built-in Terminal,
     bo tam widać, komu i jakiego rozmiaru rachunku brakuje. */
  /* Kolejność czytania: co czeka na mnie → jak stoi platforma → ostatnie
     zamówienia → stan systemu (konfiguracja, zwykle bez zmian — na dole). */
  const czeka=(pendingPay?1:0)+((kyc.pending||[]).length?1:0)+(openTick?1:0)+(s.mail_failed_7d?1:0)+(s.provisioning?1:0);
  const sec=(s.security_warnings||[]).map(w=>`<div class="sec-warn">${ICO.alert||''}<span>${esc(w)}</span></div>`).join('');
  $('view').innerHTML=`${sec}
    <h4 class="ov-h">Needs attention <small>${czeka?`${czeka} waiting`:'all clear'}</small></h4>
    <div class="todo-grid">
      ${todo(pendingPay,'payout requests to review','payouts','wallet','orange')}
      ${todo((kyc.pending||[]).length,'KYC submissions pending','kyc','shield','blue')}
      ${todo(openTick,'support tickets open','tickets','chat','purple')}
      ${s.mail_failed_7d?todo(s.mail_failed_7d,'e-mails failed to send (7 days)','mail','alert','coral'):''}
      ${s.provisioning?todo(s.provisioning,'accounts waiting for an MT5 account from the pool','pool','bank','teal'):''}
    </div>
    <h4 class="ov-h">Platform</h4>
    <div class="stats-row">
      ${tile('purple','layers','Accounts',s.total,`${s.active} active · ${s.provisioning??0} provisioning`)}
      ${tile('green','trend','Funded',s.funded,`${s.failed} failed`)}
      ${tile('blue','users','Traders',s.traders,`${s.orders_paid} paid orders`
        +(s.traders_free?` · ${s.traders_free} free signups hidden`:'')
        +(s.traders_internal?` · ${s.traders_internal} internal hidden`:''))}
      ${tile('orange','dollar','Revenue','$'+fmt0(revenue),'all paid orders')}
    </div>
    <div class="sec-card card-sm">
      <h3>Recent orders</h3>
      ${orders.length?`<div class="tbl-wrap tw-sm rtbl-wrap" style="border:0;box-shadow:none;border-radius:0"><table class="tbl rtbl"><thead><tr>
        <th>#</th><th>Trader</th><th>Product</th><th>Amount</th><th>Status</th><th>Account</th></tr></thead>
        <tbody>${orders.slice(0,8).map(o=>`<tr>
          <td class="num rt-hide" data-l="#">${o.id}</td><td class="rt-main" data-l="Trader">${esc(o.trader_email||'—')}</td><td data-l="Product">${esc(o.product_key)}</td>
          <td class="num" data-l="Amount">$${fmt(o.amount_usd)}</td>
          <td data-l="Status"><span class="status ${o.status==='paid'?'paid':o.status==='failed'?'failed':'pending'}"><span class="dot"></span>${esc(o.status)}</span></td>
          <td class="num rt-hide" data-l="Account">${accLink(o.account_id)}</td></tr>`).join('')}</tbody></table></div>`
        :'<p class="muted" style="font-size:13px">No orders yet.</p>'}
    </div>
    <h4 class="ov-h" style="margin-top:18px">System</h4>
    <div class="sysbar">
      <span class="sys ${s.stripe==='mock'?'warn':''}"><span class="dot"></span>Payments: <b>${esc(s.stripe)}</b></span>
      <span class="sys"><span class="dot"></span>Provisioning queue: <b>${s.provisioning??0}</b></span>
      <span class="sys"><span class="dot"></span>Pool free: <b>${s.pool_free??0}</b></span>
      ${leadChannel('Client e-mail',s.notify_mail_missing)}
      ${leadChannel('Lead e-mail',s.lead_mail_missing)}
      ${leadChannel('Lead SMS',s.lead_sms_missing)}
    </div>`;
 },

 async accounts(){
  window._accFilter=window._accFilter||'all';
  /* "Free signups" to INNY zbior danych z serwera (konta bez platnosci),
     nie filtr po statusie -- domyslna lista w ogole ich nie zawiera. */
  const ps=[];
  if(window._accFilter==='free')ps.push('free=1');
  if(IMPORTED)ps.push('imported=1');
  const list=await api('/api/accounts'+(ps.length?'?'+ps.join('&'):''));
  window._accs=list;
  renderAccounts();
 },

 async activity(){
  window._jrn=(await api('/api/admin/journal'+impQ())).items||[];
  window._jrnFilter=window._jrnFilter||'all';
  renderActivity();
 },

 async payouts(){
  /* Full list: every booked payout (including ones issued by hand from the
     account card) plus requests that have not become a payout yet. */
  window._payReqs=await api('/api/admin/payouts');
  renderPayoutsView();
 },

 async kyc(){
  /* Lista kanalu FREE leci osobnym zapytaniem, ale rownolegle — to podglad
     przed wysylka hurtowa, a nie czesc kolejki weryfikacji. */
  const [d,free]=await Promise.all([api('/api/admin/kyc'+impQ()),
                                    api('/api/admin/kyc/free-channel')]);
  window._kycData=d; window._kycFree=free;
  renderKyc();
 },

 _kycRender(){
  const d=window._kycData||{};
  const q=(window._kycQ||'').toLowerCase();
  /* Checkbox Free i filtr kraju jak w Clients — po `origin` tradera (kraj z
     KYC wygrywa, wiec tu zwykle zgadza sie z polem Country wniosku). */
  const wszystkie=[...(d.pending||[]),...(d.history||[])];
  const ukryciFree=FREE_SHOWN?0:wszystkie.filter(isFreeOrigin).length;
  const wFiltrze=t=>(FREE_SHOWN||!isFreeOrigin(t))&&pasujeKraj(t,COUNTRY_FILTER);
  const pasuje=t=>wFiltrze(t)&&(!q||[t.full_name,t.email,t.country,t.id_type,t.id_number,t.doc_ref]
    .some(x=>String(x||'').toLowerCase().includes(q)));
  const pending=(d.pending||[]).filter(pasuje), histAll=(d.history||[]).filter(wFiltrze);
  const kf=window._kycFilter||'all';
  const hist=histAll.filter(t=>(kf==='all'||t.status===kf)&&pasuje(t));
  const cards=pending.length?`<div class="badge-grid" style="grid-template-columns:repeat(auto-fill,minmax(min(320px,100%),1fr))">`+
    pending.map(t=>`<div class="panel">
      <div style="display:flex;justify-content:space-between;gap:10px;align-items:flex-start">
        <div><h3 style="font-size:15.5px">${esc(t.full_name||t.email)}</h3>
          <div class="muted" style="font-size:12px">${esc(t.email)}${freeChip(t)}</div></div>
        <span class="status pending"><span class="dot"></span>pending</span>
      </div>
      <div style="margin:12px 0">
        <div class="kv"><span>Country</span><b>${esc(t.country||'—')}</b></div>
        <div class="kv"><span>Date of birth</span><b>${esc(t.dob||'—')}</b></div>
        <div class="kv"><span>Document</span><b>${esc(t.id_type||'—')} ${esc(t.id_number||t.doc_ref||'')}</b></div>
        <div class="kv"><span>Address</span><b style="font-family:var(--body);font-weight:500;text-align:right">${esc(t.address||'—')}</b></div>
        <div class="kv"><span>Submitted</span><b>${t.submitted_at?dstr(t.submitted_at):'—'}</b></div>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px">
        ${(t.docs||[]).length?t.docs.map(k=>`<button class="btn-o sm" onclick="viewDoc(${t.trader_id},'${k}')">${esc(k.replace('_',' '))}</button>`).join('')
          :'<span class="muted" style="font-size:12px">No documents uploaded</span>'}
      </div>
      <div style="display:flex;gap:8px">
        <button class="btn-p" style="flex:1" onclick="approveKyc(${t.trader_id})">Approve</button>
        <button class="btn-o" onclick="rejectKyc(${t.trader_id})">Reject</button>
      </div>
    </div>`).join('')+`</div>`
    :`<div class="empty"><h3>${q?'No pending submissions match':'Nothing to verify'}</h3><p>${
      q?'Check the history below or clear the search.':'KYC submissions from traders show up here.'}</p></div>`;
  const histTbl=histAll.length?`<div class="sec-card card-md" style="margin-top:18px">
    <h3>History</h3>
    <p class="muted" style="font-size:12.5px;margin:4px 0 12px">Past verification decisions.</p>
    <div class="toolbar" style="margin-bottom:10px">
      <div class="tb-filters"><div class="seg">${[['all','All'],['approved','Approved'],['rejected','Rejected']]
        .map(([k,l])=>`<button class="${kf===k?'on':''}"${k==='all'?' data-all="1"':''} onclick="window._kycFilter='${kf===k?'all':k}';renderKyc()">${l}</button>`).join('')}</div>
      <span class="count-pill">${hist.length} of ${histAll.length}${impPill()}</span></div>
    </div>
    ${hist.length?`<div class="tbl-wrap rtbl-wrap"><table class="tbl sortable rtbl" data-tkey="admin.kyc">
      <thead><tr><th>Reviewed</th><th>Trader</th><th>Country</th><th>Document</th><th>Status</th><th class="no-sort">Documents</th><th class="no-sort"></th></tr></thead>
      <tbody>${hist.map(t=>`<tr>
        <td class="muted" data-l="Reviewed" data-sort="${esc(t.reviewed_at||'')}">${t.reviewed_at?dstr(t.reviewed_at):'—'}</td>
        <td class="rt-main" data-l="Trader">${esc(t.full_name||'—')}<div class="muted" style="font-size:11.5px">${esc(t.email)}${freeChip(t)}</div></td>
        <td class="muted" data-l="Country">${esc(t.country||'—')}</td>
        <td class="muted" data-l="Document">${esc(t.id_type||'—')} ${esc(t.id_number||t.doc_ref||'')}</td>
        <td data-l="Status"><span class="status ${t.status==='approved'?'funded':'failed'}"><span class="dot"></span>${esc(t.status)}</span></td>
        <td class="rt-acts">${(t.docs||[]).map(k=>`<button class="btn-o sm" onclick="viewDoc(${t.trader_id},'${k}')">${esc(k.replace('_',' '))}</button>`).join(' ')||'<span class="muted">—</span>'}</td>
        <td class="rt-acts" style="white-space:nowrap"><button class="btn-o sm" onclick="revertKyc(${t.trader_id})"
          title="Undo this decision, back to the pending queue">Revert</button>
          ${XBTN(`deleteKycRow(${t.trader_id},'${jsq(t.email)}')`,'Delete KYC record and uploaded documents')}</td></tr>`).join('')}
      </tbody></table></div>`:`<p class="muted" style="font-size:13px">No ${esc(kf)} decisions${q?' match':''}.</p>`}</div>`:'';
  const pasek=wszystkie.length
    ?`<div class="toolbar">${searchBox('kyc-q','_kycQ','renderKyc','Search name, email, country or document…')}
      ${freeCheckbox()}
      ${countrySelect(wszystkie,'renderKyc')}
      <span class="count-pill">${pending.length} pending${
        ukryciFree?` · <span class="muted">${ukryciFree} free hidden</span>`:''}</span></div>`:'';
  $('view').innerHTML=pasek+freeChannelCard()+cards+histTbl;
 },

 async offers(){
  /* Trade Case dociaga sie obok ofert; jej blad nie zabiera zakladki ofertom. */
  const [d,prods,tc]=await Promise.all([api('/api/admin/offers'),api('/api/products'),
    api('/api/admin/trade-case').catch(e=>({error:e.message}))]);
  window._offers=d.offers||[]; window._offerProds=prods; window._tc=tc;
  renderOffers();
 },

 async mail(){
  /* Lista z Resenda (wyslane i odebrane) dociaga sie w tle przy renderze —
     tu tylko zerujemy ja, zeby wejscie w zakladke pokazalo swiezy stan. */
  window._mailLog=await api('/api/admin/mail-log');
  window._mailSentRs=null;window._mailIn=null;window._nl=null;
  renderMailLog();
 },

 async tickets(){
  window._tickets=await api('/api/admin/tickets');
  renderTickets();
 },

 async orders(){
  window._orders=await api('/api/admin/orders');
  renderOrders();
 },

 async leads(){
  window._leads=await api('/api/admin/leads');
  renderLeads();
 },

 async clients(){
  /* Stan nalotu rejestracji idzie obok listy; jego awaria nie moze zgasic Clients. */
  [window._clients,window._surge]=await Promise.all([api('/api/admin/traders'+impQ()),
    api('/api/admin/signup-surge').catch(()=>null)]);
  window._cliFilter=window._cliFilter||'all';
  renderClients();
 },

 async pool(){
  const tab=window._termTab||'accounts';
  /* window._termAcc: the account picked with "Log" on its row; a tab click clears it. */
  $('view').innerHTML=`<div class="toolbar" style="margin-bottom:14px"><div class="seg">${[['accounts','Accounts'],['trades','Trades log'],['logins','Login log'],['pool','MT5 pool']]
    .map(([k,l])=>`<button class="${tab===k?'on':''}" data-all="1" onclick="window._termTab='${k}';window._termAcc=0;go('pool')">${l}</button>`).join('')}</div></div><div id="term-pane"></div>`;
  if(tab==='accounts')return termAccounts();
  if(tab==='logins')return termLogins(window._termAcc||0);
  if(tab==='trades')return termTrades(window._termAcc||0);
  const poolData=await api('/api/admin/pool');
  const rows=poolData.pool||[], waiting=poolData.waiting||[];
  const free=rows.filter(p=>!p.claimed).length;
  // how many accounts are missing per size — the admin should know WHAT to add
  const missingBySize={};
  waiting.forEach(w=>{missingBySize[w.account_size]=(missingBySize[w.account_size]||0)+1});
  // sizes from the catalog — the pool only makes sense for sizes someone can buy
  const sizeList=poolData.sizes||[];
  window._pool=rows; window._poolSizes=sizeList;
  const sizeOptions=(chosenSize)=>sizeList.map(r=>
    `<option value="${r}"${Number(chosenSize)===r?' selected':''}>$${fmt0(r)}</option>`).join('');
  $('term-pane').innerHTML=`
    ${waiting.length?`<div class="sec-card card-sm" style="border-color:var(--gold-line);background:var(--gold-bg)">
      <h3>${waiting.length} paid ${waiting.length===1?'order is':'orders are'} waiting for an MT5 account</h3>
      <p class="muted" style="font-size:12.5px;margin:6px 0 12px">These challenges are paid for but not tradable yet: the pool has no free account of that size. Add one below or open a real MT5 demo for that trader.</p>
      <div class="tbl-wrap tw-sm rtbl-wrap"><table class="tbl sortable rtbl" data-tkey="admin.pool-waiting">
        <thead><tr><th>Account</th><th>Trader</th><th>Needs size</th><th>Waiting since</th><th class="no-sort"></th></tr></thead>
        <tbody>${waiting.map(w=>`<tr>
          <td class="num" data-l="Account">${accLink(w.account_id)}</td>
          <td class="rt-main" data-l="Trader">${esc(w.trader_email||'—')}</td>
          <td class="num" data-l="Size"><b>$${fmt0(w.account_size)}</b></td>
          <td class="muted" data-l="Since" data-sort="${esc(w.created_at||'')}">${w.created_at?dstr(w.created_at):'—'}</td>
          <td class="rt-acts"><button class="btn-p sm" onclick="provisionReal(${w.account_id})"
            ${poolData.can_generate?'':'disabled title="'+esc(poolData.generate_hint||'Browser channel unavailable')+'"'}>Open real MT5 now</button></td></tr>`).join('')}
        </tbody></table></div>
      <p class="muted" style="font-size:12.5px;margin-top:10px">Missing: ${Object.entries(missingBySize).map(([sizeKey,cnt])=>`<b>${cnt}×</b> $${fmt0(Number(sizeKey))}`).join(', ')}</p>
    </div>`:''}

    <div class="sec-card card-md">
      <h3>Simulated accounts</h3>
      <p class="muted" style="font-size:12.5px;margin-bottom:14px">Generates MT5-style credentials locally, with no real server behind them. Accounts provisioned from these entries are driven by the Trade BOT, not a live feed.</p>
      <div class="pool-form">
        <div><label class="muted" style="font-size:12px">Account size</label>
          <select id="sim-size" class="inp">${sizeOptions(50000)}</select></div>
        <div><label class="muted" style="font-size:12px">How many</label>
          <input id="sim-count" class="inp" type="number" min="1" max="50" value="5"></div>
      </div>
      <button class="btn-p" onclick="genSim()">Generate simulated accounts</button>
      <label style="display:flex;align-items:flex-start;gap:9px;margin-top:14px;font-size:13px;cursor:pointer">
        <input type="checkbox" id="sim-fb" ${poolData.sim_fallback?'checked':''} onchange="setSimFallback(this.checked)">
        Auto-provision simulated credentials when the pool has no matching account
      </label>
      <p class="muted" style="font-size:12px;margin-top:6px">With this on, a paid challenge never waits: if no free account of the right size is in the pool, the platform generates simulated credentials and activates the account right away.</p>
    </div>

    <div class="sec-card card-md">
      <h3>Real MT5 accounts</h3>
      <p class="muted" style="font-size:12.5px;margin-bottom:14px">Opens real demo accounts on MetaQuotes-Demo via <span class="mono">web.metatrader.app</span> and adds them to the pool. Needs a browser: local Chromium, or <span class="mono">BROWSER_CDP_URL</span> (Browserless).</p>
      ${poolData.can_generate?'':`<div class="warn-box" style="margin:0 0 12px"><div>${esc(poolData.generate_hint||'Real MT5 generator unavailable on this host.')}</div></div>`}
      <div class="pool-form">
        <div><label class="muted" style="font-size:12px">Account size</label>
          <select id="real-size" class="inp">${sizeOptions(50000)}</select></div>
        <div><label class="muted" style="font-size:12px">How many</label>
          <input id="real-count" class="inp" type="number" min="1" max="10" value="1"></div>
      </div>
      <button class="btn-p" onclick="genReal()" ${poolData.can_generate?'':'disabled'}>Generate real MT5 accounts</button>
      <label style="display:flex;align-items:flex-start;gap:9px;margin-top:14px;font-size:13px;cursor:pointer">
        <input type="checkbox" id="real-fb" ${poolData.real_fallback?'checked':''} onchange="setRealFallback(this.checked)">
        Auto-provision a real web MT5 demo when the pool has no matching account
      </label>
      <p class="muted" style="font-size:12px;margin-top:6px">Runs before the simulated fallback. Each open takes ~20–30 s and needs the browser channel above.</p>
    </div>

    <div class="sec-card card-md">
      <h3>EA Allowed accounts</h3>
      <p class="muted" style="font-size:12.5px;margin-bottom:14px">The EA Allowed add-on ($299) is the only product that gives the buyer a <b>real</b> MT5 account. Everything else runs on local credentials. Each real account costs us a monthly fee at the provider, so this stays off until the channel is proven.</p>
      <label style="display:flex;align-items:flex-start;gap:9px;font-size:13px;cursor:pointer">
        <input type="checkbox" id="copy-real" ${poolData.copytrading_real?'checked':''} onchange="setCopytradingReal(this.checked)">
        Provision real MT5 accounts for EA Allowed purchases
      </label>
      <p class="muted" style="font-size:12px;margin-top:6px">Off: those accounts get local credentials like everyone else, and the add-on stays what it is — a written permission to run EAs and copy between the trader's own accounts — but an EA needs a real MT5 account to run on. Turning this off never takes a real account away from someone who already has one.</p>
      ${poolData.metaapi_ready?'':`<div class="warn-box" style="margin:12px 0 0"><div><b>No MetaApi token on this deployment.</b> Accounts still get their MT5 credentials from the pool, but nothing connects them to MetaApi — the risk engine reads nothing from them and the dashboard shows a frozen balance. Set <span class="mono">METAAPI_TOKEN</span> in the hosting environment <b>and redeploy</b> (environment variables only apply to a new deployment).</div></div>`}
      ${poolData.copytrading_bez_metaapi>0?`<div class="warn-box" style="margin:12px 0 0"><div><b>${poolData.copytrading_bez_metaapi}</b> live ${poolData.copytrading_bez_metaapi===1?'account has':'accounts have'} the add-on and working MT5 credentials but ${poolData.copytrading_bez_metaapi===1?'is':'are'} not connected to MetaApi yet. The risk engine retries every minute; if this number does not fall, the token or the MetaApi balance is the reason.</div>
        <button class="btn-o sm" style="margin-top:10px" onclick="connectMetaapi(this)">Connect them now</button></div>`:''}
      ${poolData.copytrading_waiting>0?`<div class="warn-box" style="margin:12px 0 0"><div><b>${poolData.copytrading_waiting}</b> paid ${poolData.copytrading_waiting===1?'account is':'accounts are'} waiting for real credentials. They stay in the queue until a channel succeeds or you add a matching account to the pool.</div></div>`:''}
    </div>

    <div class="sec-card card-md">
      <h3>Add account manually</h3>
      <p class="muted" style="font-size:12.5px;margin-bottom:14px">Accounts you created at your broker. Paste the credentials here. Provisioning assigns the first free account of a matching size when a challenge is purchased.</p>
      <div class="pool-form">
        <input id="pl-login" class="inp" inputmode="numeric" autocomplete="off" placeholder="MT5 login">
        <input id="pl-pass" class="inp" spellcheck="false" autocapitalize="off" autocomplete="off" placeholder="Password">
        <input id="pl-server" class="inp" spellcheck="false" autocapitalize="off" placeholder="Server">
        <select id="pl-size" class="inp">${sizeOptions(null)}</select>
      </div>
      <button class="btn-p" onclick="addPool()">+ Add to pool</button>
    </div>
    <div class="stats-row">
      <div class="stat-tile"><div class="tile-ic green">${TI('bank')}</div>
        <div><div class="lbl">Free accounts</div><div class="val">${free}</div></div></div>
      <div class="stat-tile"><div class="tile-ic purple">${TI('users')}</div>
        <div><div class="lbl">Assigned</div><div class="val">${rows.length-free}</div></div></div>
      <div class="stat-tile"><div class="tile-ic blue">${TI('layers')}</div>
        <div><div class="lbl">Total in pool</div><div class="val">${rows.length}</div></div></div>
    </div>
    <div id="pool-list">${poolListHtml()}</div>`;
 },

 async settings(){
  // Payout BOT i Reach BOT przeniosly sie do zakladki Telegram, wiec ten widok
  // nie ciagnie juz ich stanu — dwa zapytania mniej przy kazdym wejsciu.
  const [s,bg,cp,sb,up,rp,kp]=await Promise.all([api('/api/stats'),
    api('/api/admin/bogo-promo').catch(()=>({enabled:false})),
    api('/api/admin/copytrading-offer').catch(()=>({enabled:false,price_usd:299,real_mt5:false})),
    api('/api/admin/split-boost-offer').catch(()=>({enabled:false,price_usd:149,boost_pp:10})),
    api('/api/admin/upgrade-promo').catch(()=>null),
    api('/api/admin/regional-pricing').catch(()=>null),
    api('/api/admin/crypto-pay').catch(()=>null)]);
  $('view').innerHTML=`
    <div class="card-cols">
    ${rp?`<div class="sec-card" style="max-width:560px"><h3>Regional pricing</h3>
      <div class="chip-row" style="margin-bottom:12px">
        <span class="status ${rp.enabled?'funded':'pending'}"><span class="dot"></span>${rp.enabled?'running':'off'}</span>
        <span class="muted" style="font-size:12px">World Bank data · ${esc(rp.data_date||'')}</span>
      </div>
      <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-bottom:10px">
        ${['T1','T2','T3'].map(t=>`<label style="font-size:12px">${t} discount %
          <input id="rp-${t}" class="inp" type="number" min="0" max="90" value="${rp.pct[t]}"></label>`).join('')}
      </div>
      <div style="display:flex;gap:10px;flex-wrap:wrap">
        <button class="btn-p" onclick="setRegionalPricing(${rp.enabled?'false':'true'})">${rp.enabled?'Turn off':'Turn on'}</button>
        <button class="btn-o" onclick="setRegionalPricing(${rp.enabled?'true':'false'})">Save %</button>
      </div>
      <p class="muted" style="font-size:12px;margin-top:10px;line-height:1.55">
        Every plan and add-on is priced for the visitor's country (IP, and KYC once known —
        the less favourable one wins). <b>High-income countries always pay full price</b>
        (EU incl. Poland, US, UK, Gulf, Korea, Singapore). Coupons, flash offers, BOGO and
        Upgrade apply on top of the regional price.</p>
      <details style="font-size:12px;margin-top:6px"><summary class="muted">Countries per tier</summary>
        ${['T1','T2','T3'].map(t=>`<p style="margin:6px 0"><b>${t}</b> (${(rp.tiers[t]||[]).length}): <span class="mono">${esc((rp.tiers[t]||[]).join(' '))}</span></p>`).join('')}
      </details></div>`:''}

    ${kp?`<div class="sec-card" style="max-width:560px"><h3>Crypto payments · ${esc(kp.network)}</h3>
      <div class="chip-row" style="margin-bottom:12px">
        <span class="status ${kp.enabled?'funded':'pending'}"><span class="dot"></span>${kp.enabled?'in the checkout':'off'}</span>
        ${kp.unmatched.length?`<span class="status pending"><span class="dot"></span>${kp.unmatched.length} unmatched</span>`:''}
      </div>
      <label style="font-size:12px">Your TRON wallet address (receives USDT)
        <input id="kp-addr" class="inp mono" placeholder="T…" value="${esc(kp.address||'')}" autocomplete="off" spellcheck="false"></label>
      <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:10px">
        <button class="btn-p" onclick="setCryptoPay(${kp.enabled?'false':'true'})">${kp.enabled?'Turn off':'Turn on'}</button>
        <button class="btn-o" onclick="setCryptoPay(${kp.enabled?'true':'false'})">Save address</button>
      </div>
      <p class="muted" style="font-size:12px;margin-top:10px;line-height:1.55">
        Offered next to card for countries with a regional price. Each order gets a unique amount
        (price minus a few cents); the server checks this address on the TRON blockchain every
        minute and <b>creates the account by itself</b> when the exact amount arrives. Only the
        public address is stored — no keys. Use a wallet you control (an exchange deposit address
        may hold unusual deposits).</p>
      ${kp.unmatched.length?`<table class="tbl" style="margin-top:8px;font-size:12px"><thead><tr><th>Amount</th><th>When</th><th>Tx</th><th></th></tr></thead><tbody>
        ${kp.unmatched.map(t=>`<tr><td>${fmt(t.amount)}</td><td>${esc(new Date(t.at).toLocaleString())}</td>
          <td><a class="mono" href="https://tronscan.org/#/transaction/${encodeURIComponent(t.tx)}" target="_blank" rel="noopener">${esc(t.tx.slice(0,10))}…</a></td>
          <td style="white-space:nowrap"><input class="inp" id="kp-o-${esc(t.tx.slice(0,12))}" placeholder="Order #" inputmode="numeric" style="width:84px;display:inline-block">
            <button class="btn-o sm" onclick="cryptoAssign('${jsq(t.tx)}')">Assign</button>
            <button class="btn-o sm" onclick="cryptoDismiss('${jsq(t.tx)}')">Dismiss</button></td></tr>`).join('')}
      </tbody></table>`:''}</div>`:''}
    <div class="sec-card" style="max-width:560px"><h3>Telegram</h3>
      <p class="muted" style="font-size:13px;margin:6px 0 12px">Payout BOT, Reach BOT,
        channel health and the posting queue now have their own tab — everything about the
        channels in one place.</p>
      <button class="btn-p" onclick="go('telegram')">Open the Telegram tab</button></div>

    ${up?`<div class="sec-card" style="max-width:560px"><h3>Upgrade your size</h3>
      <div class="chip-row" style="margin-bottom:12px">
        <span class="status ${up.active?'funded':'pending'}"><span class="dot"></span>${up.active?'running':'off'}</span>
        <span class="muted" style="font-size:12px">code <b class="mono">${esc(up.code||'')}</b>${up.ends?` · ends ${esc(up.ends)}`:''}</span>
      </div>
      <div style="display:flex;gap:10px;flex-wrap:wrap">
        <button class="btn-p" onclick="setUpgradePromo(${up.enabled?'false':'true'})" ${!up.env_on&&!up.enabled?'disabled':''}>${up.enabled?'Turn off':'Turn on'}</button>
      </div>
      <p class="muted" style="font-size:12px;margin-top:10px;line-height:1.55">
        While it's on, the promo bar runs on the public site and <b>a purchase with the code gets
        the next size up for the same fee</b>. Turning it off hides the bar and the code field and
        stops the upgrade at checkout; orders already paid keep what they got.
        ${!up.env_on?'<br><b style="color:var(--red)">Blocked by the server: PROMO_UPGRADE=false in the environment.</b>'
          :up.enabled&&!up.active?'<br><b style="color:var(--gold)">Switched on, but the end date has passed — change PROMO_UPGRADE_ENDS.</b>':''}</p></div>`:''}

    <div class="sec-card" style="max-width:560px"><h3>Buy 1 Get 1 Free</h3>
      <div class="chip-row" style="margin-bottom:12px">
        <span class="status ${bg.enabled?'funded':'pending'}"><span class="dot"></span>${bg.enabled?'running':'off'}</span>
      </div>
      <div style="display:flex;gap:10px;flex-wrap:wrap">
        <button class="btn-p" onclick="setBogoPromo(${bg.enabled?'false':'true'})">${bg.enabled?'Turn off':'Turn on'}</button>
      </div>
      <p class="muted" style="font-size:12px;margin-top:10px;line-height:1.55">
        While it's on, a bar on the public site announces the promo and <b>every paid order
        automatically gets a second account of the same size</b> — including checkout purchases,
        not just manual orders. Orders are stamped when they are <b>created</b>: turning the promo
        off later does not take BOGO away from a customer who already holds a payment link, and
        turning it on does not add it to orders issued before. For a single lead you can always
        override this with the checkbox in the New order window or on the order itself.</p></div>

    <div class="sec-card" style="max-width:560px"><h3>Split Boost add-on</h3>
      <div class="chip-row" style="margin-bottom:12px">
        <span class="status ${sb.enabled?'funded':'pending'}"><span class="dot"></span>${sb.enabled?'in the cart':'hidden'}</span>
      </div>
      <div style="display:flex;gap:10px;flex-wrap:wrap">
        <button class="btn-p" onclick="setSplitBoostOffer(${sb.enabled?'false':'true'})">${sb.enabled?'Hide from the cart':'Show in the cart'}</button>
      </div>
      <p class="muted" style="font-size:12px;margin-top:10px;line-height:1.55">
        <b>$${fmt(sb.price_usd||149)}</b> — raises Instant Funding profit split by
        <b>+${sb.boost_pp||10} pp</b> (70% → 80%). Shown only when the shop is on
        <b>Instant Funding</b>. While it's off the switch is gone <b>and the server refuses
        the add-on</b>. Accounts already sold keep the boosted split.</p></div>

    <div class="sec-card" style="max-width:560px"><h3>EA Allowed add-on</h3>
      <div class="chip-row" style="margin-bottom:12px">
        <span class="status ${cp.enabled?'funded':'pending'}"><span class="dot"></span>${cp.enabled?'in the cart':'hidden'}</span>
      </div>
      <div style="display:flex;gap:10px;flex-wrap:wrap">
        <button class="btn-p" onclick="setCopytradingOffer(${cp.enabled?'false':'true'})">${cp.enabled?'Hide from the cart':'Show in the cart'}</button>
      </div>
      <p class="muted" style="font-size:12px;margin-top:10px;line-height:1.55">
        <b>$${fmt(cp.price_usd||299)}</b> — permission to run EAs and other automated trading, to copy trades between the trader's own
        accounts and to log in from more than one device. An EA only runs on a real MT5 account, so
        switch on real MT5 for these purchases before selling it. While it's on, the switch appears under
        Challenges; while it's off it is gone <b>and the server refuses the add-on</b>,
        so it cannot be bought by a crafted request either. Accounts already sold keep the
        permission — turning this off changes only what is on sale.
        ${cp.real_mt5
          ? `Accounts bought with it are provisioned as <b>real MT5</b> — switch that off in the
             <a href="#" onclick="window._termTab='pool';go('pool');return false">MT5 pool</a> section of the Built-in Terminal tab.`
          : `Accounts bought with it currently get <b>local credentials</b>, like every other
             account. Real MT5 for them is switched on in the
             <a href="#" onclick="window._termTab='pool';go('pool');return false">MT5 pool</a> section of the Built-in Terminal tab.`}</p></div>

    <div class="sec-card" style="max-width:560px"><h3>Notifications</h3>
      <div class="np-pr" data-push="${PUSH.st}" style="margin-top:12px">${npPushInner()}</div>
      <div data-np-push-help></div>
      <div style="margin-top:6px">
        <div class="lbl" style="font-size:12px;color:var(--muted);margin-top:10px">What buzzes your phone <span style="font-weight:400">(this account, every device — the full list of admin notifications)</span></div>
        <div id="push-cats">${pushCatsHtml()}</div>
        <p class="muted" style="font-size:11.5px;margin-top:8px">Muted categories still land in the bell — they just stop buzzing.</p>
      </div>
      <div id="tg-identity">${tgIdentityHtml()}</div></div>

    <div class="sec-card" style="max-width:560px"><h3>Admin access</h3>
      <p class="muted" style="font-size:13px;margin:6px 0 12px">You are signed in with an administrator account. Access is granted by the <span class="mono">is_admin</span> flag on the account, not by a shared token.</p>
      <div class="kv"><span>Signed in as</span><b>${esc(ME?.email||'—')}</b></div>
      <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:12px">
        <button class="btn-o" onclick="signOut()">Sign out</button>
      </div></div>

    <div class="sec-card" style="max-width:560px"><h3>Runtime</h3>
      <div style="margin-top:8px">
        <div class="kv"><span>Payments</span><b>${esc(s.stripe)}</b></div>
        <div class="kv"><span>Accounts provisioning</span><b>${s.provisioning??0}</b></div>
        <div class="kv"><span>Free pool accounts</span><b>${s.pool_free??0}</b></div>
      </div>
      <p class="muted" style="font-size:12px;margin-top:12px">Runtime values come from the server's environment. Change them in <span class="mono">.env</span> and restart.</p></div>

    <div class="sec-card" style="max-width:560px"><h3>Links</h3>
      <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:10px">
        <a class="btn-o sm" href="/" target="_blank">Public website</a>
        <a class="btn-o sm" href="/docs" target="_blank">API docs</a>
      </div></div>
    </div>`;
  npPaintPush();refreshPush();
  paintTgIdentity();
 },

 async telemetry(){
  const d=await api('/api/admin/telemetry');
  const items=d.items||[];
  $('view').innerHTML=items.length?`
    <p class="muted" style="font-size:12.5px;margin-bottom:10px">Click a row to see the individual events; click a trader email inside to see everything that user did.</p>
    <div class="tbl-wrap tw-sm rtbl-wrap"><table class="tbl sortable rtbl" data-tkey="admin.telemetry">
    <thead><tr><th>Day</th><th>Event</th><th style="text-align:right">Count</th>
      <th style="text-align:right">Unique traders</th></tr></thead>
    <tbody>${items.map(i=>`<tr class="clickable" onclick="openTelemetryDetail('${jsq(i.day)}','${jsq(i.name)}')">
      <td class="num" data-l="Day">${esc(i.day)}</td><td class="rt-main" data-l="Event">${esc(i.name)}</td>
      <td class="num" style="text-align:right" data-l="Count">${i.count}</td>
      <td class="num" style="text-align:right" data-l="Traders">${i.traders}</td></tr>`).join('')}
    </tbody></table></div>`
    :`<div class="empty"><h3>No events yet</h3>
      <p>Product events (signups, logins, orders, check-ins) land here as traders use the platform.</p></div>`;
 },
};


/* ---------- accounts: filters + table ---------- */
/* Search boxes re-render the whole view on every keystroke, so the input is
   torn down and rebuilt and a bare focus() lands with the caret at position 0
   — typing came out reversed ("ale" -> "ela"). Focus AND restore the caret. */
function qFocus(id,pos){
  const el=document.getElementById(id); if(!el)return;
  el.focus();
  const p=(pos==null?el.value.length:Math.min(pos,el.value.length));
  try{el.setSelectionRange(p,p)}catch(e){}
}
/* Wyszukiwarki: pole, w którym człowiek pisze, NIE jest przebudowywane.
   Dawniej każdy znak przerysowywał cały widok (innerHTML) razem z polem, a
   qFocus tylko przenosił kursor do nowego — na telefonie przepadały przez to
   podpowiedzi i autokorekta klawiatury (kompozycja słowa w Gboard/iOS),
   przytrzymany Backspace kasował jeden znak i stawał, a znaki wpisane w
   trakcie przerysowania ginęły. Teraz widok renderuje się do ukrytego
   bliźniaka o tym samym id (render pisze przez $('view') / $('pool-list')),
   a do żywego DOM-u wraca wszystko POZA gałęzią z polem: pasek zostaje,
   podmieniają się jego pozostałe dzieci (filtry, licznik, „×"). Raz na
   klatkę; w trakcie kompozycji IME — dopiero po jej końcu. Gdy układ się nie
   zgadza (inny kontener, pole zniknęło), stara droga: render + qFocus. */
function qInput(el,stateKey,render){
  window[stateKey]=el.value;
  zapiszPozniej();
  if(el._qComp||el._qRaf)return;
  el._qRaf=requestAnimationFrame(()=>{el._qRaf=0;qRender(el,render)});
}
function qRender(el,render){
  const fn=window[render];
  if(typeof fn!=='function')return;
  const stara=()=>{const p=el.selectionStart;fn();qFocus(el.id,p)};
  const root=el.isConnected&&el.parentElement?el.parentElement.closest('[id]'):null;
  if(!root)return stara();
  const id=root.id,tmp=document.createElement(root.tagName);
  tmp.hidden=true;tmp.className=root.className;
  root.id='';tmp.id=id;root.after(tmp);
  try{fn()}finally{tmp.id='';root.id=id}
  const nowe=tmp.querySelector('#'+CSS.escape(el.id));
  const glebokosc=(w,do_)=>{let n=0;while(w&&w!==do_){w=w.parentElement;n++}return w?n:-1};
  if(!nowe||glebokosc(el,root)!==glebokosc(nowe,tmp)){
    // render poszedł gdzie indziej albo inny układ: bliźniak do kosza, stara droga
    tmp.remove();return stara();
  }
  let s=el,n=nowe;
  while(s!==root){
    const sp=s.parentElement,np=n.parentElement,nk=[...np.childNodes],i=nk.indexOf(n);
    [...sp.childNodes].forEach(c=>{if(c!==s)c.remove()});
    nk.slice(0,i).forEach(c=>sp.insertBefore(c,s));
    nk.slice(i+1).forEach(c=>sp.appendChild(c));
    if(sp!==root)sp.className=np.className;
    s=sp;n=np;
  }
  tmp.remove();
}
/* One search box, one behaviour: the field survives typing (qInput) and a
   clear "x" sits inside it on the right whenever there is anything to clear. */
function searchBox(id,stateKey,render,ph){
  const val=window[stateKey]||'';
  /* Jedyny generator pol wyszukiwania w panelu — dopisanie tu `zapiszPozniej()`
     sprawia, ze wpisana fraza przezywa F5 we WSZYSTKICH widokach naraz. */
  return `<span class="q-wrap"><input class="inp" id="${id}" placeholder="${ph}" value="${esc(val)}"
      oninput="qInput(this,'${stateKey}','${render}')"
      oncompositionstart="this._qComp=1" oncompositionend="this._qComp=0;qInput(this,'${stateKey}','${render}')">
    ${val?`<button class="q-x" type="button" aria-label="Clear search" title="Clear"
      onclick="window.${stateKey}='';${render}();qFocus('${id}');zapiszStan(false)">&times;</button>`:''}</span>`;
}

/* ---------- mail: dziennik doręczeń ----------
   SMTP pada po cichu (notify łapie wyjątek, żeby nie wywrócić requestu) —
   ta zakładka to jedyne miejsce, gdzie „mail nie wyszedł" widać, zanim
   zgłosi to klient. Fallback jest już pod ręką: Copy link przy zaproszeniu
   do portalu, Pay link przy zamówieniu, poświadczenia MT5 w karcie konta. */
/* Sufit renderowania długich list: przy tysiącach wierszy telefon dławi się
   nie danymi, a samym innerHTML. Dane siedzą już w pamięci — „Show all"
   tylko zdejmuje sufit dla bieżącego widoku. */
const LIST_CAP=100;
function capList(rows,flag,rerender){
  if(window[flag]||rows.length<=LIST_CAP)return{rows,more:''};
  return{rows:rows.slice(0,LIST_CAP),
    more:`<button class="btn-o" style="display:block;margin:12px auto" onclick="window.${flag}=1;${rerender}()">Show all ${rows.length}</button>`};
}

/* ---------- Mail: wyslane i odebrane, platforma i Forex Passing ----------
   Sent = dziennik platformy (MailLog: wszystko, co wychodzi przez SMTP PTF)
   + lista wyslanych z API Resenda (wszystko spod Forex Passing, razem z
   automatami do leadow, ze statusem doreczenia). Received = Resend Receiving.
   Marka All / PTF / Forex Passing zapamietana na stale i wspolna dla obu.
   PUŁAPKA: nazwy funkcji w tym pliku sa globalne — `loadInbox` byl juz zajety
   przez dzwonek powiadomien i po cichu nadpisal pierwsza wersje tego widoku
   (wieczne „ladowanie"). Stad przedrostek `mail…` i test na duplikaty. */
let MAIL_BRAND='all';
try{MAIL_BRAND=localStorage.getItem('pf_admin_mailbrand')||'all'}catch(e){}
const BRAND_LABEL={ptf:'PTF',fx:'Forex Passing'};
function setMailBrand(b){
  MAIL_BRAND=b||'all';
  try{localStorage.setItem('pf_admin_mailbrand',MAIL_BRAND)}catch(e){}
  renderMailLog();
}
function setMailBox(b){window._mailBox=b;window._mailAll=0;renderMailLog()}
function mailSwitches(){
  const box=window._mailBox||'sent';
  return `<div class="seg">${[['sent','Sent'],['in','Received'],['nl','Newsletter']].map(([k,l])=>
      `<button class="${box===k?'on':''}" onclick="setMailBox('${k}')">${l}</button>`).join('')}</div>
    <div class="seg" title="Which brand: the platform address or the Forex Passing desk. Remembered across visits.">${
      [['all','All'],['ptf','PTF'],['fx','Forex Passing']].map(([k,l])=>
      `<button class="${MAIL_BRAND===k?'on':''}"${k==='all'?' data-all="1"':''} onclick="setMailBrand('${k}')">${l}</button>`).join('')}</div>`;
}
/* Dane z Resenda laduja sie leniwie i niezaleznie od dziennika: zakladka Mail
   pokazuje dziennik od razu, a lista z Resenda dojezdza, gdy przyjdzie. Blad
   nigdy nie zostawia wiecznego ladowania — zapisuje sie jako `errors`. */
async function loadMailRemote(kind,force){
  const pole=kind==='in'?'_mailIn':'_mailSentRs';
  if(window[pole]&&!force)return window[pole];
  try{window[pole]=await api(kind==='in'?'/api/admin/mail/inbox':'/api/admin/mail/sent',{timeoutMs:20000})}
  catch(e){window[pole]={items:[],errors:[e.message],configured:true,domains:{}}}
  return window[pole];
}
async function refreshMailRemote(btn){
  const kind=window._mailBox==='in'?'in':'sent';
  await busy(btn,'Loading…',async()=>{
    if(kind==='sent')window._mailLog=await api('/api/admin/mail-log');
    await loadMailRemote(kind,true);renderMailLog();
  });
}
function mailRemoteLater(kind){
  loadMailRemote(kind).then(()=>{if(VIEW==='mail'&&(window._mailBox||'sent')===(kind==='in'?'in':'sent'))renderMailLog()});
}
const mailKto=m=>m.trader_id?`<span class="chip" title="A client with this e-mail">client</span>`
  :m.lead_id?`<span class="chip" title="A lead with this e-mail">lead</span>`:'';
/* Status z Resenda (`last_event`) po ludzku: doreczony / otwarty / odbity. */
const RS_STATUS={delivered:['delivered','paid'],opened:['opened','paid'],clicked:['clicked','paid'],
  sent:['sent','pending'],queued:['queued','pending'],scheduled:['scheduled','pending'],
  delivery_delayed:['delayed','pending'],bounced:['bounced','failed'],complained:['spam report','failed'],
  failed:['failed','failed'],canceled:['canceled','failed']};
const rsFailed=m=>(RS_STATUS[m.last_event]||[])[1]==='failed';
/* Dziennik SMTP daje nagie UTC z „T" („2026-09-23T17:00:00"), Resend —
   ze spacją, mikrosekundami i „+00" („2026-09-23 20:50:15.674981+00").
   Porównane jako tekst spacja przegrywa z „T", więc każdy mail do leada
   lądował pod mailami platformy z tego samego dnia. Jeden format (ISO UTC
   z „Z") dla sortu listy i dla `data-sort` nagłówka Date. */
const mailTs=ts=>{
  if(!ts)return '';
  const s=String(ts).trim().replace(' ','T').replace(/(\.\d{3})\d+/,'$1').replace(/([+-]\d\d)$/,'$1:00');
  const d=dutc(s);
  return isNaN(d)?'':d.toISOString();
};
/* Szukajka: każde słowo musi trafić w którekolwiek pole (kolejność dowolna),
   np. „geol payout" albo „lead failed". */
const mailMatch=(q,pola)=>{
  const slowa=q.toLowerCase().split(/\s+/).filter(Boolean);
  if(!slowa.length)return true;
  const tekst=pola.map(x=>String(x||'').toLowerCase()).join(' \u0001 ');
  return slowa.every(w=>tekst.includes(w));
};

/* Kopia odebranych maili na zwykłą skrzynkę (POST /api/admin/mail/forward). */
function mailFwdBar(f){
  f=f||{on:false,to:''};
  return `<div class="panel" id="mfwd" style="display:flex;flex-wrap:wrap;gap:10px 14px;align-items:center;padding:12px 16px;margin:0 0 14px">
    <b>Forwarding</b>
    <label class="nlp-sw"><span>${f.on?'On':'Off'}</span><label class="switch"><input type="checkbox" id="mfwd-on" ${f.on?'checked':''}
      aria-label="Forward received mail" onchange="this.closest('.nlp-sw').firstElementChild.textContent=this.checked?'On':'Off'"><i></i></label></label>
    <input id="mfwd-to" class="inp" type="text" inputmode="email" maxlength="600" style="flex:1 1 240px;min-width:0"
      value="${esc(f.to||'')}" placeholder="you@gmail.com, team@example.com" aria-label="Forward to">
    <button class="btn-p sm" onclick="mailFwdSave(this)">Save</button>
    <span class="muted" style="font-size:var(--fs-cap);flex-basis:100%">A copy of every received e-mail goes to these addresses (up to 5, comma-separated). Reply in your mailbox goes straight to the sender.</span>
  </div>`;
}
async function mailFwdSave(btn){
  const on=$('mfwd-on').checked,to=$('mfwd-to').value;
  btn.disabled=true;
  try{
    const f=await api('/api/admin/mail/forward',{method:'POST',body:JSON.stringify({on,to})});
    if(window._mailIn)window._mailIn.forward=f;
    $('mfwd-to').value=f.to||'';
    toast(f.on?'Forwarding on':'Forwarding off');
  }catch(e){toast(e.message||'Could not save','err')}
  finally{btn.disabled=false}
}
function renderMailInbox(){
  const d=window._mailIn;
  if(!d){
    $('view').innerHTML=`<div class="toolbar">${mailSwitches()}</div><div class="empty"><h3>Loading received mail…</h3></div>`;
    mailRemoteLater('in');
    return;
  }
  const list=(d.items||[]).map(m=>({...m,ts:mailTs(m.created_at)}))
    .sort((a,b)=>(b.ts>a.ts)-(b.ts<a.ts));
  const q=window._inboxQ||'';
  const rows=list.filter(m=>(MAIL_BRAND==='all'||m.brand===MAIL_BRAND)&&
    mailMatch(q,[m.from,m.from_email,m.subject,(m.to||[]).join(' '),m.trader_name,m.lead_name,
      m.trader_id?'client':'',m.lead_id?'lead':'',BRAND_LABEL[m.brand]]));
  const cap=capList(rows,'_mailAll','renderMailLog');
  const dom=d.domains||{};
  const pusto=!d.configured
    ?`<div class="empty"><h3>Receiving is not connected</h3><p>Set <b>RESEND_API_KEY</b> on the server. Received mail is read from Resend.</p></div>`
    :list.length?`<div class="empty"><h3>No e-mails match</h3><p>Try a different search or brand.</p></div>`
    :`<div class="empty"><h3>Nothing received yet</h3><p>Mail shows up here once the domain receives through Resend:
        in Resend open <b>Domains → ${esc([...(dom.ptf||[]),...(dom.fx||[])].join(' / ')||'your domain')} → Receiving</b>
        and add the MX record it gives you at the DNS provider.</p></div>`;
  $('view').innerHTML=`
    <div class="toolbar">
      ${mailSwitches()}
      ${searchBox('inbox-q','_inboxQ','renderMailLog','Search sender, subject or address…')}
      <span class="count-pill">${rows.length} of ${list.length}</span>
      <button class="btn-o sm" onclick="refreshMailRemote(this)">Refresh</button>
      <button class="btn-p sm" onclick="openMailCompose()">Compose</button>
    </div>
    ${mailFwdBar(d.forward)}
    ${(d.errors||[]).map(e=>`<p class="lead-statline" style="color:var(--gold)">⚠ ${esc(e)}</p>`).join('')}
    ${rows.length?`<div class="tbl-wrap tw-wide rtbl-wrap"><table class="tbl sortable rtbl" data-tkey="admin.inbox">
      <thead><tr><th>Date</th><th>From</th><th>Subject</th><th>To</th><th>Brand</th></tr></thead>
      <tbody>${cap.rows.map(m=>`<tr class="clickable" onclick="openMailItem('in','${jsq(m.id)}',${m.k||0})">
        <td class="muted" data-l="Date" data-sort="${esc(m.ts)}">${m.ts?dstr(m.ts):'—'}</td>
        <td class="rt-main" data-l="From">${esc(m.trader_name||m.lead_name||m.from||'—')} ${mailKto(m)}
          <div class="muted" style="font-size:var(--fs-cap)">${esc(m.from_email||'')}${m.own_domain?` <span style="color:var(--red,#e5484d);font-weight:600" title="Our own domain in incoming mail is usually phishing. Open it to see whether it was authenticated.">⚠ our domain, check before trusting</span>`:''}</div></td>
        <td data-l="Subject">${esc(m.subject||'(no subject)')}${m.attachments?` <span class="muted" title="Attachments">· ${m.attachments} file${m.attachments>1?'s':''}</span>`:''}</td>
        <td class="muted" data-l="To">${esc((m.to||[]).join(', '))}</td>
        <td class="muted" data-l="Brand">${esc(BRAND_LABEL[m.brand]||'other')}</td></tr>`).join('')}
      </tbody></table></div>${cap.more}`:pusto}`;
}

/* ---------- newsletter: lista zapisów ze strony + wysyłka do wszystkich ---------- */
async function renderNewsletter(){
  if(!window._nl){try{window._nl=await api('/api/admin/newsletter')}catch(e){window._nl={subscribers:[],active:0,total:0,error:e.message}}}
  if(!window._nlp){try{window._nlp=await api('/api/admin/newsletter/popup');window._nlp.saved=window._nlp.config.variant}catch(e){window._nlp=null}}
  const d=window._nl, q=(window._nlQ||'').toLowerCase(), kamp=window._nlCamp||'';
  const rows=(d.subscribers||[]).filter(s=>(!q||s.email.includes(q))&&(!kamp||s.campaign===kamp));
  $('view').innerHTML=`
    <div class="toolbar">${mailSwitches()}
      ${searchBox('nl-q','_nlQ','renderNewsletter','Search email…')}
      ${(d.campaigns||[]).length?`<select class="inp" aria-label="Campaign" onchange="window._nlCamp=this.value;renderNewsletter()">
        <option value="">All campaigns</option>${d.campaigns.map(c=>`<option value="${esc(c)}"${c===kamp?' selected':''}>${esc(nlpKampania(c))}</option>`).join('')}</select>`:''}
      <span class="count-pill">${d.active} active · ${d.total} total</span>
      <a class="btn-o sm" href="/api/admin/newsletter.csv" onclick="return nlCsv(event)">Export CSV${kamp?' (campaign)':''}</a>
      <button class="btn-o sm" onclick="openCampaign()">Campaign with timer</button>
      <button class="btn-p sm" onclick="openNlCompose()">Send to all</button>
    </div>
    ${d.error?`<p class="lead-statline" style="color:var(--gold)">⚠ ${esc(d.error)}</p>`:''}
    ${window._nlp?nlpCard(window._nlp):''}
    <p class="muted" style="font-size:12.5px;margin:0 0 12px">Signups from the popup and the strip above the footer.
      Every newsletter carries an unsubscribe link. Giveaway draws: pick the campaign above, export the CSV and draw from it.</p>
    ${rows.length?`<div class="tbl-wrap rtbl-wrap"><table class="tbl sortable rtbl" data-tkey="admin.newsletter">
      <thead><tr><th>Email</th><th>Source</th><th>Campaign</th><th>Subscribed</th><th>Status</th></tr></thead>
      <tbody>${rows.map(s=>`<tr>
        <td class="rt-main" data-l="Email">${esc(s.email)}</td>
        <td class="muted" data-l="Source">${esc(s.source||'—')}</td>
        <td class="muted" data-l="Campaign">${esc(s.campaign?nlpKampania(s.campaign):'—')}</td>
        <td class="muted" data-l="Subscribed" data-sort="${esc(s.created_at||'')}">${s.created_at?dstr(s.created_at):'—'}</td>
        <td data-l="Status"><span class="status ${s.unsubscribed_at?'failed':'paid'}"><span class="dot"></span>${s.unsubscribed_at?'unsubscribed':'active'}</span></td>
      </tr>`).join('')}</tbody></table></div>`
      :`<div class="empty"><h3>No subscribers yet</h3><p>Signups from the website land here.</p></div>`}`;
  nlpPodglad();
}
async function nlCsv(e){
  /* Fetch z tokenem admina — zwykły link nie niesie nagłówka. */
  e.preventDefault();
  const kamp=window._nlCamp||'';
  try{const r=await fetch('/api/admin/newsletter.csv'+(kamp?'?campaign='+encodeURIComponent(kamp):''),{headers:H()});const b=await r.blob();
    const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='newsletter.csv';a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),2000);
  }catch(err){toast('Error: '+err.message,'err')}
  return false;
}
/* ---------- popup newslettera: wyłącznik, wariant, teksty, opóźnienie ---------- */
const NLP_WARIANTY=[
  ['discount','Discount','% off the first challenge'],
  ['flash','Flash sale','% off with a countdown'],
  ['giveaway','Giveaway','Win a free account'],
  ['updates','Updates only','No incentive'],
];
function nlpKampania(c){
  const [v,x]=String(c).split(':');
  const n={discount:'Discount',flash:'Flash sale',giveaway:'Giveaway',updates:'Updates'}[v]||v;
  return x?`${n} · ${x}`:n;
}
function nlpStan(){
  /* Bieżący stan formularza (albo zapisany config, zanim ktoś coś ruszy). */
  const c={...(window._nlp?.config||{})}, f=$('nlp-form');
  if(!f)return c;
  c.on=$('nlp-on').checked; c.variant=f.dataset.variant;
  ['code','ends_at','prize','draw_date','title','body','cta','delay_s'].forEach(k=>{const el=$('nlp-'+k);if(el)c[k]=el.value});
  c.delay_s=+c.delay_s||180;
  if(c.ends_at&&!/[zZ]|[+-]\d\d:\d\d$/.test(c.ends_at))c.ends_at=new Date(c.ends_at).toISOString();
  return c;
}
function nlpTekst(t,c){
  const pct=((window._nlp?.coupons||[]).find(x=>x.code===c.code)||{}).pct??10;
  const d=c.draw_date?new Date(c.draw_date+'T12:00:00Z'):null;
  return String(t||'').replace(/\{pct\}/g,pct).replace(/\{prize\}/g,c.prize||'$50K')
    .replace(/\{draw_date\}/g,d?d.toLocaleDateString('en-US',{month:'long',day:'numeric',timeZone:'UTC'}):'…');
}
function nlpPodglad(){
  const c=nlpStan(), def=(window._nlp?.defaults||{})[c.variant]||{}, box=$('nlp-prev');
  if(!box)return;
  box.innerHTML=`<div class="nlp-prev-card${c.on?'':' off'}">
    ${c.variant==='flash'?'<span class="nlp-prev-tag">Ends in 2d 4h 10m</span>':c.variant==='giveaway'?`<span class="nlp-prev-tag">Giveaway · draw on ${esc(nlpTekst('{draw_date}',c))}</span>`:''}
    <b>${esc(nlpTekst(c.title||def.title,c))}</b><p>${esc(nlpTekst(c.body||def.body,c))}</p>
    <span class="nlp-prev-btn">${esc(nlpTekst(c.cta||def.cta,c))}</span></div>
    ${c.on?'':'<p class="muted" style="font-size:12px;margin:8px 0 0">The popup is off. The footer strip still uses this offer.</p>'}`;
}
function nlpCard(n){
  const c=n.config, live=n.live||{};
  const dl=c.ends_at?new Date(c.ends_at):null;
  const lok=dl&&!isNaN(dl)?new Date(dl.getTime()-dl.getTimezoneOffset()*6e4).toISOString().slice(0,16):'';
  const def=(n.defaults||{})[c.variant]||{};
  const pole=(id,label,html)=>`<label class="nlp-f" for="nlp-${id}"><span>${label}</span>${html}</label>`;
  const kody=`<select id="nlp-code" class="inp" onchange="nlpPodglad()">${(n.coupons||[]).map(k=>
    `<option value="${esc(k.code)}"${k.code===c.code?' selected':''}>${esc(k.code)} · ${k.pct}%</option>`).join('')}</select>`;
  const pola={
    discount:pole('code','Coupon code',kody),
    flash:pole('code','Coupon code',kody)+pole('ends_at','Ends (your time)',`<input id="nlp-ends_at" type="datetime-local" class="inp" value="${esc(lok)}" oninput="nlpPodglad()">`),
    giveaway:pole('prize','Prize',`<input id="nlp-prize" class="inp" maxlength="30" value="${esc(c.prize||'')}" placeholder="$50K" oninput="nlpPodglad()">`)
      +pole('draw_date','Draw date',`<input id="nlp-draw_date" type="date" class="inp" value="${esc(c.draw_date||'')}" oninput="nlpPodglad()">`),
    updates:'',
  }[c.variant];
  const opoz=[60,120,180,300,600,900,1200];
  return `<div class="panel nlp" id="nlp-form" data-variant="${esc(c.variant)}">
    <div class="nlp-head">
      <div><h3>Signup popup</h3>
        <p class="muted">Shown after the visitor spends the time below on the public pages. The footer strip gives the same offer.</p></div>
      <label class="nlp-sw"><span>${c.on?'On':'Off'}</span><label class="switch"><input type="checkbox" id="nlp-on" ${c.on?'checked':''}
        onchange="this.closest('.nlp-sw').firstElementChild.textContent=this.checked?'On':'Off';nlpPodglad()"><i></i></label></label>
    </div>
    <div class="nlp-vars" role="radiogroup" aria-label="Popup offer">${NLP_WARIANTY.map(([k,t,o])=>
      `<button type="button" role="radio" aria-checked="${k===c.variant}" class="nlp-var${k===c.variant?' on':''}" onclick="nlpWariant('${k}')"><b>${t}</b><span>${o}</span></button>`).join('')}</div>
    <div class="nlp-grid">
      <div class="nlp-fields">
        ${pola}
        ${pole('title','Headline',`<input id="nlp-title" class="inp" maxlength="120" value="${esc(c.title||'')}" placeholder="${esc(def.title||'')}" oninput="nlpPodglad()">`)}
        ${pole('body','Text',`<textarea id="nlp-body" class="inp" rows="3" maxlength="400" placeholder="${esc(def.body||'')}" oninput="nlpPodglad()">${esc(c.body||'')}</textarea>`)}
        ${pole('cta','Button',`<input id="nlp-cta" class="inp" maxlength="40" value="${esc(c.cta||'')}" placeholder="${esc(def.cta||'')}" oninput="nlpPodglad()">`)}
        ${pole('delay_s','Show after',`<select id="nlp-delay_s" class="inp">${opoz.map(s=>`<option value="${s}"${s===c.delay_s?' selected':''}>${s<120?s+' seconds':s/60+' minutes'} on the site</option>`).join('')}</select>`)}
        <p class="muted" style="font-size:11.5px;margin:0">Empty fields use the default text. Placeholders: {pct}, {prize}, {draw_date}.${c.variant==='flash'?' Coupon codes do not expire at checkout; the popup and its offer stop at the end time.':''}</p>
      </div>
      <div class="nlp-side"><span class="muted" style="font-size:12px">Preview</span><div id="nlp-prev"></div></div>
    </div>
    <div class="nlp-foot">
      <span class="muted" style="font-size:12px">Live now: <b>${esc(live.on===false?'popup off':nlpKampania(live.campaign||'updates'))}</b>${
        c.variant!==n.saved?' · <span style="color:var(--gold)">unsaved changes</span>'
        :live.variant&&live.variant!==n.saved?' (the saved offer has ended)':''}</span>
      <button type="button" class="btn-p sm" id="nlp-save" onclick="nlpZapisz(this)">Save popup</button>
    </div>
  </div>`;
}
function nlpWariant(v){
  const c=nlpStan();c.variant=v;c.title=c.body=c.cta='';
  window._nlp={...window._nlp,config:c};renderNewsletter();
}
async function nlpZapisz(btn){
  const c=nlpStan();
  await busy(btn,null,async()=>{
    try{window._nlp=await api('/api/admin/newsletter/popup',{method:'POST',body:JSON.stringify(c)});window._nlp.saved=window._nlp.config.variant;
      toast(c.on?'✅ Popup saved. It is live on the site within a minute.':'✅ Saved. The popup is off.','ok',7000);
      renderNewsletter();
    }catch(e){toast('Error: '+e.message,'err')}
  });
}
function openNlCompose(){
  const w=document.createElement('div');w.id='nl-modal';w.className='modal-wrap';
  w.onclick=e=>{if(e.target===w)w.remove()};
  const n=(window._nl||{}).active||0;
  w.innerHTML=`<div class="modal" role="dialog" aria-modal="true" onclick="event.stopPropagation()">
    <div class="modal-head"><h3>Newsletter to ${n} subscriber${n===1?'':'s'}</h3></div>
    <label class="muted" style="font-size:12px">Subject</label>
    <input id="nl-subj" class="inp" maxlength="160" placeholder="e.g. New $500K tier + 20% off this week" style="margin-bottom:10px">
    <label class="muted" style="font-size:12px">Message (plain text, paragraphs separated by a blank line)</label>
    <textarea id="nl-body" class="inp" rows="9" maxlength="20000" placeholder="Hi,&#10;&#10;…"></textarea>
    <label class="muted" style="font-size:12px;display:block;margin-top:10px">Send a test first (optional)</label>
    <div style="display:flex;gap:8px;margin-bottom:12px">
      <input id="nl-test" class="inp" type="email" placeholder="your@email" style="flex:1">
      <button class="btn-o" onclick="nlSend(true,this)">Send test</button>
    </div>
    <div style="display:flex;gap:10px">
      <button class="btn-p" id="nl-go" onclick="nlSend(false,this)">Send to all (${n})</button>
      <button class="btn-o" onclick="$('nl-modal').remove()">Cancel</button>
    </div></div>`;
  document.body.appendChild(w);
  setTimeout(()=>$('nl-subj')?.focus(),50);
}
/* Kampania z grafiką i odliczaniem: newsletter + traderzy ze zgodą na oferty, każdy adres raz. */
/* Gotowe teksty kampanii. {pct} i {plans} wypelnia oferta (przycisk Campaign
   w Offers); bez oferty trzeba je wpisac recznie — campSend nie wysle maila
   z niewypelnionym nawiasem. Drobny druk mowi tylko to, co robi kasa (rabat
   sam przy checkoucie, lepsza z dwoch znizek) — zadnych obietnic czasu. */
const CAMP_FINE='Discount applies automatically at checkout to {plans}. If you also have a coupon, the better of the two applies.';
const CAMP_PRESETS=[
  {label:'Flash sale',tpl:'flash-sale',subject:'Flash sale: {pct}% off until the timer runs out',
   offer:'{pct}% off {plans}',cta:'Claim {pct}% off',
   body:'For a short time every covered challenge is {pct}% cheaper.\n\nNo code needed: the discount is already in the price at checkout. When the timer hits zero, prices go back to normal.',fine:CAMP_FINE},
  {label:'Black Friday',tpl:'black-friday',subject:'Black Friday: {pct}% off every challenge',
   offer:'Black Friday: {pct}% off {plans}',cta:'Get my challenge',
   body:'Our biggest discount of the year is live.\n\nPick your account size and the {pct}% discount is applied at checkout automatically. It ends with the countdown above.',fine:CAMP_FINE},
  {label:'Cyber Monday',tpl:'flash-sale',subject:'Cyber Monday: {pct}% off, last day',
   offer:'Cyber Monday: {pct}% off {plans}',cta:'Claim the offer',
   body:'Missed Black Friday? This is the last call.\n\n{pct}% off is applied at checkout until the timer runs out.',fine:CAMP_FINE},
  {label:'Weekend sale',tpl:'weekend-sale',subject:'Weekend sale: {pct}% off challenges',
   offer:'{pct}% off {plans} this weekend',cta:'Start this weekend',
   body:'Markets are closed, which makes it a good moment to set up your next challenge.\n\n{pct}% off is applied at checkout until Sunday night.',fine:CAMP_FINE},
  {label:'Last chance',tpl:'flash-sale',subject:'Last chance: {pct}% off ends soon',
   offer:'{pct}% off {plans}, ending soon',cta:'Use it before it ends',
   body:'A quick reminder: the {pct}% discount is about to end.\n\nIf you planned to start a challenge, now is the cheapest moment.',fine:CAMP_FINE},
  {label:'Buy 1 Get 1 Free',tpl:'bogo',subject:'Buy one challenge, get a second one free',
   offer:'Buy any challenge, get a second one of the same size free',cta:'Claim my free account',
   body:'Two attempts for the price of one.\n\nBuy any challenge while the timer runs and we add a second account of the same size to your dashboard.',
   fine:'One free account per customer, same size as the purchased challenge.'},
  {label:'New year',tpl:'flash-sale',subject:'New year, new account: {pct}% off',
   offer:'{pct}% off {plans} to start the year',cta:'Start the year funded',
   body:'Start the new year with a fresh challenge.\n\n{pct}% off is applied at checkout until the timer runs out.',fine:CAMP_FINE},
];
function campVars(s){const v=(window._camp||{}).vars||{};
  return String(s||'').replace(/\{(pct|plans)\}/g,(m,k)=>v[k]!=null&&v[k]!==''?v[k]:m)}
function campPreset(i){
  const p=CAMP_PRESETS[+i];if(!p)return;
  $('camp-subj').value=campVars(p.subject);$('camp-offer').value=campVars(p.offer);
  $('camp-body').value=campVars(p.body);$('camp-cta').value=campVars(p.cta);
  $('camp-fine').value=campVars(p.fine);campTpl(p.tpl);
}
/* Z oferty: rabat, plany i koniec oferty jako licznik — reszta z presetu. */
function offerCampaign(id){
  const o=(window._offers||[]).find(x=>x.id===id);if(!o)return;
  const pct=o.discount_pct%1?o.discount_pct.toFixed(2):String(o.discount_pct);
  const plans=(o.plans_label&&!/^all/i.test(o.plans_label))?o.plans_label:'every challenge';
  return openCampaign({vars:{pct,plans},ends_at:o.ends_at,preset:0,title:o.title||''});
}
async function openCampaign(pre){
  pre=pre||{};
  let info;try{info=await api('/api/admin/campaign')}catch(e){toast('Error: '+e.message,'err');return}
  window._camp={tpl:info.templates[0].key,vars:pre.vars||null};
  const w=document.createElement('div');w.id='camp-modal';w.className='modal-wrap';
  w.onclick=e=>{if(e.target===w)w.remove()};
  const kaf=info.templates.map(t=>`<button type="button" class="camp-tpl" data-k="${esc(t.key)}" onclick="campTpl('${jsq(t.key)}')"
      style="border:2px solid transparent;border-radius:12px;padding:0;background:none;cursor:pointer;overflow:hidden">
      <img src="${esc(t.image)}" alt="${esc(t.label)}" style="display:block;width:100%;aspect-ratio:1"></button>`).join('');
  w.innerHTML=`<div class="modal" role="dialog" aria-modal="true" onclick="event.stopPropagation()" style="max-width:640px">
    <div class="modal-head"><h3>Campaign to ${info.audience} recipient${info.audience===1?'':'s'}</h3></div>
    <p class="muted" style="font-size:12.5px;margin:0 0 10px">Newsletter subscribers and traders who agreed to offers. Each address gets it once; unsubscribed people are skipped.</p>
    <label class="muted" style="font-size:12px">Ready text${pre.vars?` <span class="muted">(filled from offer: −${esc(pre.vars.pct)}%)</span>`:''}</label>
    <select id="camp-preset" class="inp" onchange="campPreset(this.value)" style="margin-bottom:10px">
      <option value="">Choose a preset…</option>${CAMP_PRESETS.map((p,i)=>`<option value="${i}">${esc(p.label)}</option>`).join('')}</select>
    <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-bottom:12px">${kaf}</div>
    <label class="muted" style="font-size:12px">Subject</label>
    <input id="camp-subj" class="inp" maxlength="160" placeholder="e.g. Black Friday: a second challenge on us" style="margin-bottom:8px">
    <label class="muted" style="font-size:12px">Offer (gold box under the picture)</label>
    <input id="camp-offer" class="inp" maxlength="200" placeholder="e.g. Buy any challenge, get a second one of the same size free" style="margin-bottom:8px">
    <label class="muted" style="font-size:12px">Message (paragraphs separated by a blank line)</label>
    <textarea id="camp-body" class="inp" rows="4" maxlength="4000" style="margin-bottom:8px"></textarea>
    <div style="display:grid;grid-template-columns:1fr 2fr;gap:8px">
      <div><label class="muted" style="font-size:12px">Button</label><input id="camp-cta" class="inp" maxlength="40" value="Claim the offer"></div>
      <div><label class="muted" style="font-size:12px">Button link (empty = store)</label><input id="camp-url" class="inp" maxlength="300" placeholder="https://protradersfunding.com/portal?view=store"></div>
    </div>
    <label class="muted" style="font-size:12px;display:block;margin-top:8px">Offer ends (your local time) — shown as a live countdown; empty = no timer</label>
    <input id="camp-end" class="inp" type="datetime-local" style="margin-bottom:8px">
    <label class="muted" style="font-size:12px">Fine print (terms, limits)</label>
    <input id="camp-fine" class="inp" maxlength="600" placeholder="e.g. Offer ends 30 Nov 23:59 UTC. One free account per customer." style="margin-bottom:10px">
    <div style="display:flex;gap:8px;margin-bottom:12px">
      <input id="camp-test" class="inp" type="email" placeholder="your@email" style="flex:1">
      <button class="btn-o" onclick="campSend(true,this)">Send test</button>
    </div>
    <div style="display:flex;gap:10px">
      <button class="btn-p" onclick="campSend(false,this)">Send to all (${info.audience})</button>
      <button class="btn-o" onclick="$('camp-modal').remove()">Cancel</button>
    </div></div>`;
  document.body.appendChild(w);campTpl(window._camp.tpl);
  if(pre.ends_at){const t=new Date(pre.ends_at);if(!isNaN(t)){t.setMinutes(t.getMinutes()-t.getTimezoneOffset());$('camp-end').value=t.toISOString().slice(0,16)}}
  if(pre.preset!=null){$('camp-preset').value=String(pre.preset);campPreset(pre.preset)}
}
function campTpl(k){window._camp.tpl=k;document.querySelectorAll('.camp-tpl').forEach(b=>b.style.borderColor=b.dataset.k===k?'var(--acc)':'transparent')}
async function campSend(test,btn){
  const v=id=>$(id).value.trim(), end=v('camp-end');
  const body={template:window._camp.tpl,subject:v('camp-subj'),offer:v('camp-offer'),body:v('camp-body'),
    cta_label:v('camp-cta'),cta_url:v('camp-url'),fine_print:v('camp-fine'),ends_at:end?new Date(end).toISOString():null,
    test_to:test?v('camp-test'):null};
  if(!body.subject){toast('Subject is required.','err');return}
  const brak=[body.subject,body.offer,body.body,body.cta_label,body.fine_print].join(' ').match(/\{(pct|plans)\}/);
  if(brak){toast(`Fill in ${brak[0]} first (or open the campaign from an offer).`,'err',8000);return}
  if(test&&!body.test_to){toast('Enter a test address.','err');return}
  if(!test&&!await askConfirm({title:'Send this campaign now?',
    body:'One email per recipient, each with its own unsubscribe link. Up to 500 per click; click again to continue with the rest. <b>It cannot be recalled.</b>',
    ok:'Send',danger:true}))return;
  await busy(btn,null,async()=>{
    try{const r=await api('/api/admin/campaign/send',{method:'POST',body:JSON.stringify(body),timeoutMs:120000});
      toast(test?`✅ Test sent to ${body.test_to}`:`✅ Sent ${r.sent}${r.already_sent?`, ${r.already_sent} already had it`:''}${r.failed?`, ${r.failed} failed`:''}${r.remaining?` · ${r.remaining} left: click Send again`:''}`,'ok',10000);
    }catch(e){toast('Error: '+e.message,'err')}
  });
}
async function nlSend(test,btn){
  const subject=$('nl-subj').value.trim(), body=$('nl-body').value.trim();
  if(!subject||!body){toast('Subject and message are required.','err');return}
  const test_to=test?$('nl-test').value.trim():null;
  if(test&&!test_to){toast('Enter a test address.','err');return}
  const n=(window._nl||{}).active||0;
  if(!test&&!await askConfirm({title:`Send this newsletter to ${n} subscribers?`,
    body:'It goes out right away, one email per subscriber, each with its own unsubscribe link. <b>It cannot be recalled.</b>',
    ok:'Send to all',danger:true}))return;
  await busy(btn,null,async()=>{
    try{const r=await api('/api/admin/newsletter/send',{method:'POST',body:JSON.stringify({subject,body,test_to}),timeoutMs:120000});
      toast(test?`✅ Test sent to ${test_to}`:`✅ Sent to ${r.sent} subscriber${r.sent===1?'':'s'}${r.failed?` (${r.failed} failed)`:''}`,'ok',8000);
      if(!test)$('nl-modal').remove();
    }catch(e){toast('Error: '+e.message,'err')}
  });
}
function renderMailLog(){
  if(window._mailBox==='in')return renderMailInbox();
  if(window._mailBox==='nl')return renderNewsletter();
  const d=window._mailLog||{};
  const rs=window._mailSentRs;
  if(!rs)mailRemoteLater('sent');
  const rsOk=!!(rs&&rs.configured&&!(rs.errors||[]).length);
  /* Jeden wiersz na mail. Mail spod Forex Passing zapisuje sie tez w dzienniku
     (`admin_message_fx`) — gdy lista z Resenda doszla bez bledu, bierzemy go
     stamtad (ma status doreczenia), a kopie z dziennika chowamy. */
  const zDziennika=(d.entries||[]).filter(m=>!(rsOk&&m.event==='admin_message_fx')).map(m=>({
    kind:'log',id:m.id,ts:mailTs(m.ts),to:m.to,subject:m.subject,brand:m.event==='admin_message_fx'?'fx':'ptf',
    ok:m.ok,failed:!m.ok,error:m.error,can_resend:m.can_resend,has_body:m.has_body,
    label:m.event==='admin_message_fx'?'written · Forex Passing':m.event==='admin_message'?'written · platform':(m.event||'—').replace(/_/g,' '),
    status:m.ok?['sent','paid']:['failed','failed']}));
  const zResenda=((rs&&rs.items)||[]).map(m=>({
    kind:'rs',id:m.id,k:m.k||0,ts:mailTs(m.created_at),to:(m.to||[]).join(', '),subject:m.subject,brand:m.brand,
    ok:!rsFailed(m),failed:rsFailed(m),trader_id:m.trader_id,lead_id:m.lead_id,name:m.trader_name||m.lead_name,
    label:'Resend · '+(BRAND_LABEL[m.brand]||'other'),status:RS_STATUS[m.last_event]||[m.last_event||'sent','pending']}));
  const list=[...zDziennika,...zResenda].sort((a,b)=>(b.ts>a.ts)-(b.ts<a.ts));
  const q=window._mailQ||'', f=window._mailFilter||'all';
  const rows=list.filter(m=>(f==='all'||(f==='failed'?m.failed:!m.failed))&&
    (MAIL_BRAND==='all'||m.brand===MAIL_BRAND)&&
    mailMatch(q,[m.to,m.name,m.subject,m.label,m.status[0],m.error,BRAND_LABEL[m.brand],
      m.trader_id?'client':'',m.lead_id?'lead':'']));
  const cap=capList(rows,'_mailAll','renderMailLog');
  $('view').innerHTML=`
    <div class="toolbar">
      ${searchBox('mail-q','_mailQ','renderMailLog','Search recipient, name, subject, template or status…')}
      <div class="tb-filters">${mailSwitches()}
      <div class="seg">${[['all','All'],['sent','Sent'],['failed','Failed']]
        .map(([k,l])=>`<button class="${f===k?'on':''}"${k==='all'?' data-all="1"':''} onclick="window._mailFilter='${f===k?'all':k}';renderMailLog()">${l}</button>`).join('')}</div>
      <span class="count-pill">${rows.length} of ${list.length}${rs?'':' · <span class="muted">loading Resend…</span>'}</span></div>
      ${tbAct('↻','Refresh','refreshMailRemote(this)','btn-o','Fetch the latest from Resend')}
      ${tbAct('✎','Compose','openMailCompose()','btn-p','Write an e-mail to a client, a lead or any address — from the platform or from Forex Passing, with templates')}
    </div>
    ${(rs&&rs.errors||[]).map(e=>`<p class="lead-statline" style="color:var(--gold)">⚠ Resend: ${esc(e)}</p>`).join('')}
    ${d.failed_7d?`<p class="lead-statline" style="color:var(--gold)">⚠ ${d.failed_7d} e-mail${d.failed_7d>1?'s':''} failed in the last 7 days — deliver the content another way (copy the portal-invite link, the pay link or the MT5 credentials from the account card), then check the SMTP settings.</p>`:''}
    ${rows.length?`<div class="tbl-wrap tw-wide rtbl-wrap"><table class="tbl sortable rtbl" data-tkey="admin.maillog">
      <thead><tr><th>Date</th><th>To</th><th>Subject</th><th>Template</th><th>Status</th><th></th></tr></thead>
      <tbody>${cap.rows.map(m=>`<tr${m.kind==='rs'?` class="clickable" onclick="openMailItem('sent','${jsq(m.id)}',${m.k})"`:m.kind==='log'&&m.has_body?` class="clickable" onclick="openMailItem('log','${jsq(m.id)}',0)"`:''}>
        <td class="muted" data-l="Date" data-sort="${esc(m.ts)}">${m.ts?dstr(m.ts):'—'}</td>
        <td class="rt-main" data-l="To">${esc(m.to||'—')} ${mailKto(m)}</td>
        <td data-l="Subject">${esc(m.subject||'—')}</td>
        <td class="muted" data-l="Template">${esc(m.label)}</td>
        <td data-l="Status"><span class="status ${m.status[1]}"><span class="dot"></span>${esc(m.status[0])}</span>
          ${m.error?`<div class="muted" style="font-size:var(--fs-cap);max-width:260px;word-break:break-word">${esc(m.error)}</div>`:''}</td>
        <td class="rt-acts">${m.can_resend?`<button class="btn-o sm" onclick="event.stopPropagation();resendMail(${m.id},this)"
          title="Send this one again — the links inside are generated fresh, because the originals expire">Resend</button>`:''}</td></tr>`).join('')}
      </tbody></table></div>${cap.more}`
    :list.length?`<div class="empty"><h3>No e-mails match</h3><p>Try a different search, brand or filter.</p></div>`
    :`<div class="empty"><h3>Nothing sent yet</h3><p>Every e-mail the platform sends will be listed here, including the ones that fail.</p></div>`}`;
}

/* Tresc maila (wyslanego z Resenda albo odebranego): HTML idzie do ramki
   z pustym `sandbox` (bez skryptow, bez formularzy, bez dostepu do panelu) —
   mail od obcego nie moze niczego tu uruchomic. */
async function openMailItem(kind,id,k){
  let m;
  const base=kind==='in'?'/api/admin/mail/inbox/':kind==='log'?'/api/admin/mail-log/':'/api/admin/mail/sent/';
  try{m=await api(base+encodeURIComponent(id)+(kind==='log'?'':'?k='+(k||0)))}
  catch(e){toast('Mail: '+e.message,'err');return}
  m.kind=kind;window._mailOpen=m;
  document.getElementById('mailitem-modal')?.remove();
  const box=document.createElement('div');
  box.id='mailitem-modal';box.className='modal-wrap';
  const tresc=m.html
    ?`<iframe sandbox="" referrerpolicy="no-referrer" style="width:100%;height:55vh;border:1px solid var(--line);border-radius:10px;background:#fff" srcdoc="${esc(m.html)}"></iframe>`
    :`<pre style="white-space:pre-wrap;word-break:break-word;font-family:var(--body);font-size:13.5px;margin:0">${esc(m.text||'(empty)')}</pre>`;
  const st=kind==='sent'?(RS_STATUS[m.last_event]||[m.last_event||'sent','pending'])
    :kind==='log'?(m.ok?['sent','paid']:['failed','failed']):null;
  box.innerHTML=`<div class="modal" style="max-width:760px" onclick="event.stopPropagation()">
    <div class="modal-head"><h3>${esc(m.subject||'(no subject)')}</h3>
      <button class="icon-btn" aria-label="Close" onclick="document.getElementById('mailitem-modal').remove()">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div>
    <div class="kv"><span>From</span><b>${esc(m.from||'—')}</b></div>
    <div class="kv"><span>To</span><b>${esc((m.to||[]).join(', '))}</b></div>
    <div class="kv"><span>${kind==='in'?'Received':'Sent'}</span><b>${dstr(m.created_at)} · ${esc(BRAND_LABEL[m.brand]||'other')}</b></div>
    ${st?`<div class="kv"><span>Status</span><b><span class="status ${st[1]}"><span class="dot"></span>${esc(st[0])}</span></b></div>`:''}
    ${(m.attachments||[]).length?`<div class="kv"><span>Attachments</span><b>${m.attachments.map(a=>esc(a.filename||'file')).join(', ')}</b></div>`:''}
    ${m.spoof?`<p class="lead-statline" style="color:var(--red,#e5484d);font-weight:600;margin:12px 0 0">⚠ Phishing: the sender pretends to be our own domain, but the message was not authenticated. Links are removed. Do not reply, do not log in anywhere from it.</p>`:''}
    <div style="margin:14px 0">${tresc}</div>
    <div style="display:flex;gap:8px;flex-wrap:wrap">
      ${kind==='in'&&!m.spoof?`<button class="btn-p" onclick="replyMailItem()">Reply</button>`:''}
      ${m.trader_id?`<button class="btn-o" onclick="document.getElementById('mailitem-modal').remove();openTraderJournal(${m.trader_id},'${jsq(m.person_email||'')}')">Open client</button>`:''}
      ${m.lead_id?`<button class="btn-o" onclick="document.getElementById('mailitem-modal').remove();openLead(${m.lead_id})">Open lead</button>`:''}
    </div></div>`;
  box.onclick=()=>box.remove();
  document.body.appendChild(box);
}
/* Odpowiedz idzie tym samym oknem co kazdy mail z panelu, spod marki, na
   ktora przyszedl list — klient pisal do Forex Passing, odpowiedz przychodzi
   od Forex Passing. Znany klient = jego karta (i szybkie przyciski). */
function replyMailItem(){
  const m=window._mailOpen;if(!m)return;
  document.getElementById('mailitem-modal')?.remove();
  const t=m.trader_id?(window._clients||[]).find(x=>x.id===m.trader_id):null;
  const temat=/^re:/i.test(m.subject||'')?m.subject:'Re: '+(m.subject||'');
  const cytat=(m.text||'').trim().split('\n').slice(0,20).map(l=>'> '+l).join('\n');
  const thread=m.message_id?{in_reply_to:m.message_id,references:m.references||''}:null;
  return openMailComposer({trader:t||null,email:m.from_email,from:m.brand||'ptf',thread,
    subject:temat,body:'\n\n'+(cytat?`On ${dstr(m.created_at)}, ${m.from} wrote:\n${cytat}`:'')});
}
/* Ponowienie NIE jest kopia archiwalnego maila: tokeny w linkach sa jednorazowe
   i wygasaja, wiec serwer sklada te sama wiadomosc od nowa. Stad ostrzezenie
   o wygaszeniu poprzedniego linku — klient, ktory wroci do starego maila,
   trafi na martwy adres. */
async function resendMail(id,btn){
  const m=((window._mailLog||{}).entries||[]).find(x=>x.id===id);if(!m)return;
  if(!await askConfirm({title:'Send this e-mail again?',
    body:`<b>${esc(m.subject||'')}</b> goes to <b>${esc(m.to||'')}</b> once more. `
      +`Any link inside is generated fresh, so a link from the earlier copy may stop working.`,
    ok:'Send again',cancel:'Not now'}))return;
  await busy(btn,'Sending…',async()=>{
    try{
      await api('/api/admin/mail-log/'+id+'/resend',{method:'POST'});
      toast('Sent again.');
      window._mailLog=await api('/api/admin/mail-log');
      renderMailLog();
    }catch(e){toast('Not sent: '+e.message,'err')}
  });
}

/* ---------- tickets: search + filters + list ---------- */
function renderTickets(){
  const list=window._tickets||[];
  window._tickFilter=window._tickFilter||'all';
  const q=(window._tickQ||'').toLowerCase(), f=window._tickFilter;
  /* Checkbox Free i filtr kraju po `origin` autora biletu (jak w Clients). */
  const ukryciFree=FREE_SHOWN?0:list.filter(isFreeOrigin).length;
  const rows=list.filter(t=>(f==='all'||t.status===f)&&
    (FREE_SHOWN||!isFreeOrigin(t))&&pasujeKraj(t,COUNTRY_FILTER)&&
    (!q||String(t.id).includes(q)||(t.subject||'').toLowerCase().includes(q)
      ||(t.trader_email||'').toLowerCase().includes(q)));
  /* X siedzi W wierszu, ktory sam otwiera rozmowe, wiec musi zatrzymac klikniecie —
     inaczej kazde usuniecie otwieraloby przy okazji watek. Do `delTicket` idzie
     samo id: temat bywa z apostrofem ("Can't log in"), a wstrzykniety w inline
     onclick rozwalilby ten atrybut. */
  const row=t=>`
    <div class="ticket-row" onclick="openTicket(${t.id})">
      <div class="tile-ic ${t.status==='open'?'orange':t.status==='answered'?'green':'gray'}" style="width:36px;height:36px;flex:0 0 36px">${TI('chat')}</div>
      <div class="sub"><b>${esc(t.subject)}</b>
        <span>${t.ref?`#${esc(t.ref)} · `:''}${esc(t.trader_email||'—')}${freeChip(t)} · ${t.messages} message${t.messages>1?'s':''} · ${dstr(t.last_ts)}</span></div>
      <span class="status ${t.status==='closed'?'failed':t.status==='answered'?'paid':'pending'}"><span class="dot"></span>${esc(t.status)}</span>
      ${XBTN(`event.stopPropagation();delTicket(${t.id})`,'Delete this ticket and its conversation')}
    </div>`;
  const seg=[['all','All'],['open','Open'],['answered','Answered'],['closed','Closed']];
  const active=rows.filter(t=>t.status!=='closed'), closed=rows.filter(t=>t.status==='closed');
  $('view').innerHTML=`
    <div class="toolbar">
      ${searchBox('tick-q','_tickQ','renderTickets','Search subject, e-mail or #…')}
      <div class="tb-filters"><div class="seg">${seg.map(([k,l])=>`<button class="${f===k?'on':''}"${k==='all'?' data-all="1"':''} onclick="window._tickFilter='${f===k?'all':k}';renderTickets()">${l}</button>`).join('')}</div>
      ${freeCheckbox()}
      ${countrySelect(list,'renderTickets')}
      <span class="count-pill">${rows.length} of ${list.length}${
        ukryciFree?` · <span class="muted">${ukryciFree} free hidden</span>`:''}</span></div>
    </div>`
    +(active.length?`<div class="tbl-wrap">`+active.map(row).join('')+`</div>`
      :closed.length?'' // samo History: pusta sekcja "open" nic nie wnosi
      :q||f!=='all'||!FREE_SHOWN||COUNTRY_FILTER?`<div class="empty"><h3>No tickets match</h3><p>Try a different search or filter.</p></div>`
      :`<div class="empty"><h3>No open tickets</h3><p>Support conversations started by traders appear here.</p></div>`)
    +(closed.length?`<div class="sec-card" style="margin-top:18px">
      <h3>History</h3>
      <p class="muted" style="font-size:12.5px;margin:4px 0 12px">Closed tickets. Click to review the conversation.</p>
      <div class="tbl-wrap">`+closed.map(row).join('')+`</div></div>`:'');
}

/* Konto firmowe: bez właściciela i bez rachunku MT5 za plecami — czysty bot
   pod tablicę wyników. Osobna zakładka, a pozostałe filtry ich NIE pokazują:
   wymieszane z klientami zawyżałyby każdy rzut oka na realną sprzedaż. */
const isHouse=a=>!a.trader_id&&!a.mt5_backed;
function renderAccounts(){
  const list=window._accs||[];
  const q=(window._accQ||'').toLowerCase();
  const f=window._accFilter;
  /* Checkbox Free i filtr kraju po `origin` WLASCICIELA konta (to samo, co w
     Clients). Uwaga na nazwy: segment "Free signups" znaczy "niepłacący" (inny
     zbior z serwera), checkbox "Free" znaczy "z darmowego lejka / Afryka". */
  const ukryciFree=FREE_SHOWN?0:list.filter(isFreeOrigin).length;
  const rows=list.filter(a=>(f==='house'?isHouse(a):!isHouse(a)&&(f==='all'||f==='free'||a.status===f))&&
    (FREE_SHOWN||!isFreeOrigin(a))&&pasujeKraj(a,COUNTRY_FILTER)&&
    (!q||String(a.login).includes(q)||(a.trader_name||'').toLowerCase().includes(q)
      ||(a.trader_email||'').toLowerCase().includes(q)||(a.product_key||'').includes(q)));
  const cap=capList(rows,'_accAll','renderAccounts');
  const seg=[['all','All'],['active','Evaluation'],['funded','Funded'],['failed','Failed'],['provisioning','Provisioning'],['free','Free signups'],['house','House bots']];
  $('view').innerHTML=`
    <div class="toolbar">
      ${searchBox('acc-q','_accQ','renderAccounts','Search login, trader, email or plan…')}
      <div class="tb-filters"><div class="seg">${seg.map(([k,l])=>`<button class="${f===k?'on':''}"${k==='all'?' data-all="1"':''} onclick="accSeg('${k}')">${l}</button>`).join('')}</div>
      ${freeCheckbox()}
      ${countrySelect(list,'renderAccounts')}
      <span class="count-pill">${rows.length} of ${list.length}${
        ukryciFree?` · <span class="muted">${ukryciFree} free hidden</span>`:''}${impPill()}</span></div>
      ${tbAct('↓','Statements .xlsx','exportStatements(this)','btn-o','One Excel file with every managed account: trades, daily summary, equity curve, payouts and rule breaches. Free signups are not included.')}
    </div>
    ${rows.length?`<div class="tbl-wrap tw-wide rtbl-wrap"><table class="tbl sortable rtbl" data-tkey="admin.accounts.v2">
      <thead><tr><th>Created</th><th>Paid</th><th>Login</th><th>Trader</th><th>Plan</th><th>Phase</th><th>Status</th>
        <th title="Trade BOT">Bot</th>
        <th style="text-align:right">Balance</th><th style="text-align:right">Equity</th><th style="text-align:right">P&amp;L</th>
        <th>Daily</th><th>Max DD</th><th class="no-sort"></th></tr></thead>
      <tbody>${cap.rows.map(a=>{const m=a.metrics||{};
        return `<tr class="clickable" onclick="openAccount(${a.id})">
          <td class="muted rt-hide" style="white-space:nowrap" data-l="Created" data-sort="${esc(a.created_at||'')}">${a.created_at?dstr(a.created_at):'—'}</td>
          <td class="muted rt-hide" style="white-space:nowrap" data-l="Paid" data-sort="${esc(a.paid_at||'')}">${a.paid_at?dstr(a.paid_at):'—'}</td>
          <td class="num rt-main" style="font-weight:600" data-l="Login">${a.status==='provisioning'?'<span class="muted">pending…</span>':esc(a.login)}</td>
          <td data-l="Trader">${esc(a.trader_name||'—')}${a.trader_email?`<div class="muted" style="font-size:var(--fs-cap)">${esc(a.trader_email)}${freeChip(a)}</div>`:''}</td>
          <td class="muted" data-l="Plan">${esc(a.product_key)}</td>
          <td class="muted" data-l="Phase">${PHASE_LBL[a.phase]||esc(a.phase)}</td>
          <td data-l="Status"><span class="status ${esc(a.status)}"><span class="dot"></span>${STATUS_LBL[a.status]||esc(a.status)}</span></td>
          <td data-l="Bot" data-sort="${a.bot_enabled?(a.bot_paused?1:2):0}" title="${a.bot_enabled?(a.bot_paused?'Trade BOT paused':'Trade BOT running'):'Trade BOT off'}">${a.bot_enabled?(a.bot_paused?'🟡':'🟢'):'🔴'}</td>
          <td class="num" style="text-align:right" data-l="Balance">$${fmt(a.balance)}</td>
          <td class="num rt-hide" style="text-align:right" data-l="Equity">$${fmt(a.equity)}</td>
          <td class="num ${(m.profit_pct||0)>=0?'up':'down'}" style="text-align:right" data-l="P&amp;L">${(m.profit_pct||0)>=0?'+':''}${(m.profit_pct||0).toFixed(2)}%</td>
          <td data-l="Daily" data-sort="${(m.daily_loss_used_pct||0).toFixed(2)}">${mini(m.daily_loss_used_pct)}</td>
          <td data-l="Max DD" data-sort="${(m.overall_dd_used_pct||0).toFixed(2)}">${mini(m.overall_dd_used_pct)}</td>
          <td class="rt-acts rt-desk" style="text-align:right" onclick="event.stopPropagation()">${
            XBTN(`deleteAccountRow(${a.id},'${jsq(a.login)}','${jsq(a.trader_name||'')}')`,'Delete account')}</td></tr>`}).join('')}
      </tbody></table></div>${cap.more}`
      :`<div class="empty"><h3>No accounts match</h3><p>Try a different search or filter.</p></div>`}`;
}

/* Przejscie do/z "Free signups" wymaga NOWEJ listy z serwera; pozostale
   przyciski tylko filtruja te, ktora juz jest w przegladarce. */
function accSeg(k){
  const prev=window._accFilter;
  window._accFilter=(prev===k)?'all':k;
  if((prev==='free')!==(window._accFilter==='free'))go('accounts');
  else renderAccounts();
}

/* ---------- kyc: seg buttons need a global to call ---------- */
function renderKyc(){VIEWS._kycRender()}

/* Kanal FREE: darmowy challenge dostaje ktos, kogo jeszcze nie znamy, a prezent
   sciaga dublerow — wiec przed dalszym korzystaniem z panelu ma sie zweryfikowac.
   Wysylka jest hurtowa i NIEODWRACALNA, dlatego karta pokazuje imienna liste
   przed klikiem, a nie sam licznik. */
function freeChannelCard(){
  const f=window._kycFree||{};
  const czeka=f.waiting||[], gotowe=f.done||[];
  if(!czeka.length&&!gotowe.length)return '';
  const lista=czeka.slice(0,12).map(t=>`<span class="chip">${esc(t.email)}</span>`).join(' ')
    +(czeka.length>12?`<span class="chip">+${czeka.length-12} more</span>`:'');
  const wstrzymani=gotowe.filter(t=>t.kyc_locked&&t.kyc_status!=='approved').length;
  return `<div class="sec-card card-md" style="margin-bottom:18px">
    <h3>Free challenge — identity checks</h3>
    <p class="muted" style="font-size:12.5px;margin:4px 0 12px">Traders who were handed a free account.
      Asking pauses their dashboard until you approve the documents — the MT5 account keeps trading either way.</p>
    <div class="kv"><span>Waiting for a request</span><b>${czeka.length}</b></div>
    <div class="kv"><span>Already asked</span><b>${gotowe.length}</b></div>
    <div class="kv"><span>Dashboard paused now</span><b>${wstrzymani}</b></div>
    ${czeka.length?`<div class="chip-row" style="margin:12px 0">${lista}</div>
      <button class="btn-p" onclick="askFreeChannelKyc(this)">Ask all ${czeka.length} to verify</button>`
    :'<p class="muted" style="font-size:12.5px;margin-top:10px">Everyone from the free channel has already been asked.</p>'}
  </div>`;
}
/* Serwer wysyla paczkami (limit czasu funkcji), wiec petla chodzi do `left===0`.
   Przerwana w polowie nie szkodzi: ponowne klikniecie zaczyna od tych, ktorzy
   maila jeszcze nie dostali. */
async function askFreeChannelKyc(btn){
  const czeka=(window._kycFree||{}).waiting||[];
  if(!czeka.length)return;
  if(!await askConfirm({title:`Ask ${czeka.length} free-challenge trader${czeka.length===1?'':'s'} to verify?`,
    body:'Each of them gets an e-mail with a link to the Verification tab, and their dashboard stays paused '
      +'until you approve the documents. Their trading account keeps running. E-mails cannot be unsent.',
    ok:'Send the requests',requireText:'SEND'}))return;
  btn.disabled=true;
  let wyslane=0;
  try{
    for(;;){
      const r=await api('/api/admin/kyc/free-channel/request',{method:'POST'});
      wyslane+=r.count||0;
      btn.textContent=`Sending… ${wyslane}/${czeka.length}`;
      if(!r.count||!r.left)break;
    }
    toast(`Verification requested from ${wyslane} trader${wyslane===1?'':'s'}.`,'ok');
  }catch(e){toast(`Error after ${wyslane} sent: ${e.message}`,'err')}
  go('kyc');
}

/* ---------- pool: search + state filter (list only — the forms above keep
   whatever the admin typed, so only #pool-list re-renders) ---------- */
/* ---------- Built-in Terminal: who owns each MT5 account, where it signs in from ---------- */
function termWhere(l){return [l.city,l.country].filter(Boolean).join(', ')||'—'}
function termAccHtml(){
  const d=window._term||{accounts:[]};
  const q=(window._termQ||'').toLowerCase(), f=window._termFilter||'all';
  const list=d.accounts.filter(a=>
    (f==='all'||(f==='flagged'&&a.flags.length)||(f==='blocked'&&a.blocked)||(f==='never'&&!a.last_login))&&
    (!q||String(a.login).includes(q)||(a.trader.email||'').toLowerCase().includes(q)||(a.trader.name||'').toLowerCase().includes(q)
      ||((a.last_login||{}).ip||'').includes(q)));
  return `<div class="toolbar">
      ${searchBox('term-q','_termQ','renderTermList','Search login, trader or IP…')}
      <div class="tb-filters"><div class="seg">${[['all','All'],['flagged','Flagged'],['blocked','Blocked'],['never','Never signed in']]
        .map(([k,l])=>`<button class="${f===k?'on':''}"${k==='all'?' data-all="1"':''} onclick="window._termFilter='${f===k?'all':k}';renderTermList()">${l}</button>`).join('')}</div>
      <span class="count-pill">${list.length} of ${d.accounts.length}</span></div>
    </div>`
    +(list.length?`<div class="tbl-wrap tw-wide rtbl-wrap"><table class="tbl sortable rtbl" data-tkey="admin.term">
      <thead><tr><th>MT5 login</th><th>Owner</th><th>Account</th><th>Last sign-in</th><th>Checks</th><th class="no-sort"></th></tr></thead>
      <tbody>${list.map(a=>{const l=a.last_login;return `<tr>
        <td class="num rt-main" data-l="MT5 login"><b>${esc(a.login)}</b><div class="muted" style="font-size:12px">${esc(a.server||'')}</div>${termPwHtml(a)}</td>
        <td data-l="Owner">${esc(a.trader.name||'—')}<div class="muted" style="font-size:12px">${esc(a.trader.email||'')} · portal ${esc(a.trader.portal_country||a.trader.signup_country||'—')}</div></td>
        <td class="num" data-l="Account">${accLink(a.id)} · $${fmt0(a.size)}<div class="muted" style="font-size:12px">${esc(a.status)} · $${fmt0(a.equity)} · ${a.open_positions} open${a.bot?' · bot'+(a.managed_consent?' · consent '+dstr(a.managed_consent):' · no consent'):''}${a.pool?(a.pool.simulated?' · simulated':' · pool #'+a.pool.id):''}</div></td>
        <td data-l="Last sign-in" data-sort="${esc(l?l.at:'')}">${l?`${dstr(l.at)}<div class="muted" style="font-size:12px">${esc(l.ip||'—')} · ${esc(termWhere(l))}<br>${esc(l.device)}</div>`:'<span class="muted">Never</span>'}</td>
        <td data-l="Checks">${a.blocked?'<div class="dn"><b>Blocked</b></div>':''}${a.pool_mismatch?'<div class="dn">Pool entry does not match</div>':''}${a.flags.map(x=>`<div style="color:var(--gold,#b8892f)" title="${esc(x.detail)}">${esc(x.label)}</div>`).join('')||(a.blocked||a.pool_mismatch?'':'<span class="muted">OK</span>')}</td>
        <td class="rt-acts"><button class="btn-o sm" onclick="termView(${a.id})" title="Open the terminal as this trader (read-only, 2 h)">View</button>
          <button class="btn-o sm" onclick="termHistory(${a.id})" title="Trades of this account and who opened each one (sign-ins are under Login log)">Log</button>
          <button class="btn-o sm" onclick="termOut(${a.id})" title="End every terminal session of this account">Sign out</button>
          <button class="btn-o sm" onclick="termBlock(${a.id},${!a.blocked})" title="${a.blocked?'Let the trader sign in again':'Sign out and refuse new sign-ins'}">${a.blocked?'Unblock':'Block'}</button>
          ${a.open_positions?`<button class="btn-o sm" style="color:var(--red)" onclick="termCloseAll(${a.id},${a.open_positions})" title="Close every open position at the current price and cancel pending orders">Close all</button>`:''}</td></tr>`}).join('')}</tbody></table></div>`
    :`<div class="empty"><h3>Nothing here</h3><p>No MT5 account matches this filter.</p></div>`);
}
/* MT5 passwords under the login: hidden until clicked, click again to hide; the trader
   password copies on click once shown. Investor password only when the account has one. */
function termPwHtml(a){
  if(!a.password)return '';
  const shown=!!(window._termPw||{})[a.id];
  if(!shown)return `<button type="button" class="muted" style="background:none;border:0;padding:0;cursor:pointer;font:inherit;font-size:12px;text-decoration:underline" onclick="termPwToggle(${a.id})">Show passwords</button>`;
  return `<div class="mono" style="font-size:12px;line-height:1.5">pw <b style="cursor:copy" title="Click to copy" onclick="termCopy(this.textContent,'Password')">${esc(a.password)}</b>
    ${a.investor_password?`<br>investor <b style="cursor:copy" title="Click to copy" onclick="termCopy(this.textContent,'Investor password')">${esc(a.investor_password)}</b>`:''}
    <br><button type="button" class="muted" style="background:none;border:0;padding:0;cursor:pointer;font:inherit;font-size:12px;text-decoration:underline" onclick="termPwToggle(${a.id})">Hide</button></div>`;
}
function termPwToggle(id){window._termPw=window._termPw||{};window._termPw[id]=!window._termPw[id];renderTermList()}
function termCopy(txt,co){(navigator.clipboard?navigator.clipboard.writeText(txt):Promise.reject()).then(()=>toast(co+' copied.','ok')).catch(()=>prompt('Copy:',txt))}
function renderTermList(){const el=document.getElementById('term-list');if(el)el.innerHTML=termAccHtml()}
async function termAccounts(){
  const [d,poolData]=await Promise.all([api('/api/admin/terminal/overview'),api('/api/admin/pool')]);
  window._term=d;
  const s=d.stats, waiting=(poolData.waiting||[]).length;
  $('term-pane').innerHTML=`
    ${waiting?`<div class="warn-box" style="margin:0 0 14px"><div><b>${waiting}</b> paid ${waiting===1?'order is':'orders are'} waiting for an MT5 account. <a href="#" onclick="window._termTab='pool';go('pool');return false">Open the MT5 pool</a></div></div>`:''}
    <div class="stats-row">
      <div class="stat-tile"><div><div class="lbl">MT5 accounts</div><div class="val">${s.accounts}</div></div></div>
      <div class="stat-tile"><div><div class="lbl">Signed in, last 30 days</div><div class="val">${s.signed_in}</div></div></div>
      <div class="stat-tile"><div><div class="lbl">Sign-ins, 24 h</div><div class="val">${s.logins_24h}</div></div></div>
      <div class="stat-tile"><div><div class="lbl">Failed sign-ins, 24 h</div><div class="val">${s.failed_24h}</div></div></div>
      <div class="stat-tile"><div><div class="lbl">Flagged</div><div class="val">${s.flagged}</div></div></div>
      <div class="stat-tile"><div><div class="lbl">Open positions</div><div class="val">${s.open_positions}</div></div></div>
    </div>
    <label style="display:flex;align-items:center;gap:9px;margin:0 0 14px;font-size:13px;cursor:pointer">
      <input type="checkbox" ${d.orders_paused?'checked':''} onchange="termPause(this)">
      Pause new orders in the terminal. Traders can still close positions and change TP/SL.
    </label>
    <p class="muted" style="font-size:12.5px;margin:0 0 14px">Checks cover the last 30 days. They only flag: a VPN or a trip looks the same, so nothing is blocked automatically.</p>
    <div id="term-list">${termAccHtml()}</div>`;
}
async function termLogins(accountId){
  const f=!!window._termFailed;
  const d=await api('/api/admin/terminal/logins?limit=300'+(accountId?'&account_id='+accountId:'')+(f?'&failed=true':''));
  $('term-pane').innerHTML=`<div class="toolbar"><div class="tb-filters"><div class="seg">
      <button class="${f?'':'on'}" onclick="window._termFailed=false;termLogins(${accountId||0})">All</button>
      <button class="${f?'on':''}" onclick="window._termFailed=true;termLogins(${accountId||0})">Failed</button></div>
      ${accountId?`<span class="count-pill">Account #${accountId} <a href="#" onclick="window._termAcc=0;termLogins(0);return false" title="Show every account">×</a></span>`:''}</div></div>`
    +(d.logins.length?`<div class="tbl-wrap tw-wide rtbl-wrap"><table class="tbl sortable rtbl" data-tkey="admin.term-log">
      <thead><tr><th>When</th><th>MT5 login</th><th>Result</th><th>IP</th><th>Location</th><th>Device</th><th>Last seen</th></tr></thead>
      <tbody>${d.logins.map(l=>`<tr>
        <td data-l="When" data-sort="${esc(l.at||'')}">${dstr(l.at)}</td>
        <td class="num rt-main" data-l="MT5 login">${esc(l.login)}${l.account_id?` · ${accLink(l.account_id)}`:''}</td>
        <td data-l="Result">${l.ok?(l.revoked?'<span class="muted">Signed out</span>':'<span class="up">Active</span>'):'<span class="dn">Failed</span>'}</td>
        <td class="num" data-l="IP">${esc(l.ip||'—')}</td>
        <td data-l="Location">${esc(termWhere(l))}</td>
        <td data-l="Device">${esc(l.device)}${l.device_id?` <span class="muted mono">${esc(l.device_id)}</span>`:''}</td>
        <td data-l="Last seen" data-sort="${esc(l.last_seen||'')}">${l.last_seen?dstr(l.last_seen):'—'}</td></tr>`).join('')}</tbody></table></div>`
    :`<div class="empty"><h3>No sign-ins yet</h3><p>Terminal sign-ins appear here.</p></div>`);
}
/* "Log" on an account row: that account's trades (with who opened each one); the
   Login log tab shows its sign-ins. The account stays picked until a tab is clicked. */
function termHistory(id){
  window._termTab='trades'; window._termAcc=id;
  go('pool');
}
const TERM_SRC={terminal:['Terminal','Opened by the trader in the Built-in Terminal'],
  bot:['Trade BOT','Placed by the Trade BOT'],bot_plan:['BOT plan','Trade BOT plan in progress, hidden from the trader until it closes'],
  managed:['Managed','End of a Trade BOT plan shown to the trader as a Managed position']};
async function termTrades(accountId){
  const f=window._termSrc||'', st=window._termSt||'';
  const q=new URLSearchParams({limit:'300'});
  if(accountId)q.set('account_id',accountId); if(f)q.set('source',f); if(st)q.set('status',st);
  const d=await api('/api/admin/terminal/trades?'+q);
  const segBtn=(k,v,l,cur)=>`<button class="${cur===v?'on':''}" onclick="window.${k}='${v}';termTrades(${accountId||0})">${l}</button>`;
  const px=(t,v)=>v==null?'—':Number(v).toFixed(t.px_dec);
  $('term-pane').innerHTML=`<div class="toolbar"><div class="tb-filters">
      <div class="seg">${segBtn('_termSrc','','All sources',f)}${segBtn('_termSrc','terminal','Terminal',f)}${segBtn('_termSrc','bot','Trade BOT',f)}${segBtn('_termSrc','managed','Managed',f)}</div>
      <div class="seg">${segBtn('_termSt','','All',st)}${segBtn('_termSt','open','Open',st)}${segBtn('_termSt','closed','Closed',st)}</div>
      ${accountId?`<span class="count-pill">Account #${accountId} <a href="#" onclick="window._termAcc=0;termTrades(0);return false" title="Show every account">×</a></span>`:''}</div></div>`
    +(d.trades.length?`<div class="tbl-wrap tw-wide rtbl-wrap"><table class="tbl sortable rtbl" data-tkey="admin.term-trades">
      <thead><tr><th>Opened</th><th>Account</th><th>Source</th><th>Market</th><th>Side</th><th>Lots</th><th>Entry</th><th>Exit</th><th>Closed</th><th>P&amp;L</th></tr></thead>
      <tbody>${d.trades.map(t=>{const s=TERM_SRC[t.source]||[t.source,''];return `<tr>
        <td data-l="Opened" data-sort="${esc(t.opened_at||'')}">${dstr(t.opened_at)}</td>
        <td class="num rt-main" data-l="Account">${esc(t.login)} · ${accLink(t.account_id)}</td>
        <td data-l="Source"><span class="${t.source==='terminal'?'':'muted'}" title="${esc(s[1])}"><b>${esc(s[0])}</b></span></td>
        <td data-l="Market">${esc(t.symbol)}</td>
        <td data-l="Side"><span class="${t.side==='buy'?'up':'dn'}">${t.side==='buy'?'Long':'Short'}</span></td>
        <td class="num" data-l="Lots">${t.lots}</td>
        <td class="num" data-l="Entry">${px(t,t.entry)}</td>
        <td class="num" data-l="Exit">${t.status==='open'?'<span class="up">Open</span>':px(t,t.close)}</td>
        <td data-l="Closed" data-sort="${esc(t.closed_at||t.plan_close_at||'')}">${t.closed_at?dstr(t.closed_at):(t.plan_close_at?`<span class="muted">plan ${dstr(t.plan_close_at)}</span>`:'—')}</td>
        <td class="num ${t.pnl>=0?'up':'dn'}" data-l="P&amp;L">${t.source==='bot_plan'?`<span class="muted">plan ${t.plan_pnl>=0?'+':''}$${fmt0(t.plan_pnl||0)}</span>`:(t.pnl>=0?'+':'-')+'$'+Math.abs(t.pnl).toFixed(2)}</td></tr>`}).join('')}</tbody></table></div>`
    :`<div class="empty"><h3>No trades</h3><p>Nothing matches this filter.</p></div>`);
}
async function termView(id){
  try{const r=await api(`/api/admin/terminal/accounts/${id}/view`,{method:'POST'});
    window.open('/trade#imp='+encodeURIComponent(r.token),'_blank');
  }catch(e){toast('Error: '+e.message,'err')}
}
async function termOut(id){
  if(!await askConfirm({title:'Sign this account out of the terminal?',body:'Every open terminal session of this account ends. The trader can sign in again with the MT5 login.',ok:'Sign out'}))return;
  try{const r=await api(`/api/admin/terminal/accounts/${id}/sign-out`,{method:'POST'});
    toast(`${r.signed_out} ${r.signed_out===1?'session':'sessions'} ended.`,'ok');go('pool');
  }catch(e){toast('Error: '+e.message,'err')}
}
async function termBlock(id,blocked){
  if(blocked&&!await askConfirm({title:'Block terminal access?',body:'The trader is signed out and can\'t sign in to the terminal. Open positions stay open.',ok:'Block',danger:true}))return;
  try{await api(`/api/admin/terminal/accounts/${id}/block`,{method:'POST',body:JSON.stringify({blocked})});
    toast(blocked?'Terminal access blocked.':'Terminal access restored.','ok');go('pool');
  }catch(e){toast('Error: '+e.message,'err')}
}
async function termCloseAll(id,n){
  if(!await askConfirm({title:`Close ${n} open ${n===1?'position':'positions'}?`,body:'Every position of this account closes at the current price and pending orders are cancelled. The trader sees it in the history as "Closed by admin". This cannot be undone.',ok:'Close all',danger:true}))return;
  try{const r=await api(`/api/admin/terminal/accounts/${id}/close-all`,{method:'POST'});
    toast(`${r.closed} ${r.closed===1?'position':'positions'} closed.`,'ok');go('pool');
  }catch(e){toast('Error: '+e.message,'err')}
}
async function termPause(cb){
  try{await api('/api/admin/terminal/orders-paused',{method:'POST',body:JSON.stringify({paused:cb.checked})});
    toast(cb.checked?'New orders paused.':'New orders allowed.','ok');
  }catch(e){cb.checked=!cb.checked;toast('Error: '+e.message,'err')}
}
function poolSizeOptions(chosen){
  return (window._poolSizes||[]).map(r=>`<option value="${r}"${Number(chosen)===r?' selected':''}>$${fmt0(r)}</option>`).join('');
}
function poolState(p){return p.retired_reason?'retired':p.claimed?'assigned':'free'}
function poolListHtml(){
  const rows=window._pool||[];
  if(!rows.length)return `<div class="empty"><h3>Pool is empty</h3><p>Add the MT5 accounts you created at your broker. Provisioning takes credentials only from here.</p></div>`;
  const q=(window._poolQ||'').toLowerCase();
  const f=window._poolFilter||'all';
  const list=rows.filter(p=>(f==='all'||poolState(p)===f)&&
    (!q||String(p.platform_login||'').toLowerCase().includes(q)
      ||(p.platform_server||'').toLowerCase().includes(q)
      ||(p.trader_email||'').toLowerCase().includes(q)));
  return `<div class="toolbar">
      ${searchBox('pool-q','_poolQ','renderPoolList','Search login, server or trader…')}
      <div class="tb-filters"><div class="seg">${[['all','All'],['free','Free'],['assigned','Assigned'],['retired','Retired']]
        .map(([k,l])=>`<button class="${f===k?'on':''}"${k==='all'?' data-all="1"':''} onclick="window._poolFilter='${f===k?'all':k}';renderPoolList()">${l}</button>`).join('')}</div>
      <span class="count-pill">${list.length} of ${rows.length}</span></div>
    </div>`
    +(list.length?`<div class="tbl-wrap tw-wide rtbl-wrap"><table class="tbl sortable rtbl" data-tkey="admin.pool">
      <thead><tr><th>#</th><th>Login</th><th class="no-sort">Password</th><th>Server</th><th>Size</th><th>State</th><th>Assigned to</th><th>When</th><th class="no-sort"></th></tr></thead>
      <tbody>${list.map(p=>`<tr>
        <td class="num rt-hide" data-l="#">${p.id}</td><td class="num rt-main" data-l="Login">${esc(p.platform_login)}${p.simulated?'<div class="muted" style="font-size:10.5px;letter-spacing:.06em">SIMULATED</div>':'<div class="muted" style="font-size:10.5px;letter-spacing:.06em">REAL MT5</div>'}</td>
        <td data-l="Password">${p.platform_password?`<span class="mono" style="cursor:pointer" title="Click to reveal"
          onclick="this.textContent=this.textContent==='••••••••'?this.dataset.p:'••••••••'" data-p="${esc(p.platform_password)}">••••••••</span>`:'<span class="muted">—</span>'}</td>
        <td class="muted" data-l="Server">${esc(p.platform_server)}</td><td class="num" data-l="Size">$${fmt0(p.account_size)}</td>
        <td data-l="Status">${p.retired_reason?`<span class="status failed"><span class="dot"></span>retired</span>`
          :p.claimed?`<span class="status pending"><span class="dot"></span>assigned</span>`
          :'<span class="status funded"><span class="dot"></span>free</span>'}</td>
        <td data-l="Assigned">${p.claimed?`${esc(p.trader_email||'—')}<div class="muted" style="font-size:11.5px">${p.retired_reason?esc(p.retired_reason)+' — not reusable':`account ${accLink(p.claimed_by_account_id)}${p.account_status?' · '+esc(p.account_status):''}`}</div>`:'<span class="muted">—</span>'}</td>
        <td class="muted" data-l="When" data-sort="${esc(p.claimed_at||'')}">${p.claimed_at?dstr(p.claimed_at):'—'}</td>
        <td class="rt-acts" style="white-space:nowrap">
          <button class="btn-o sm" onclick="editPool(${p.id})">Edit</button>
          ${p.claimed&&!p.retired_reason?''
            :' '+XBTN(`delPool(${p.id},'${jsq(p.platform_login)}',${p.retired_reason?1:0})`,
                      p.retired_reason?'Delete this retired entry':'Remove from pool')}</td></tr>
        <tr id="pool-edit-${p.id}" class="tr-sub" style="display:none"><td colspan="9" style="background:var(--bg)">
          <div class="pool-form" style="margin:6px 0">
            <input id="ed-login-${p.id}" class="inp" inputmode="numeric" value="${esc(p.platform_login)}" placeholder="MT5 login">
            <input id="ed-pass-${p.id}" class="inp" spellcheck="false" autocapitalize="off" autocomplete="off" placeholder="New password (leave empty to keep)">
            <input id="ed-server-${p.id}" class="inp" spellcheck="false" autocapitalize="off" value="${esc(p.platform_server)}" placeholder="Server">
            ${p.claimed?'':`<select id="ed-size-${p.id}" class="inp">${poolSizeOptions(p.account_size)}</select>`}
          </div>
          <button class="btn-p sm" onclick="savePool(${p.id},${p.claimed})">Save</button>
          <button class="btn-o sm" onclick="editPool(${p.id})">Cancel</button>
          ${p.claimed?`<span class="muted" style="font-size:12px;margin-left:10px">Assigned — new credentials also go to the trader's account; size is locked.</span>`:''}
        </td></tr>`).join('')}
      </tbody></table></div>`
      :`<div class="empty"><h3>No accounts match</h3><p>Try a different search or filter.</p></div>`);
}
function renderPoolList(){const el=document.getElementById('pool-list');if(el)el.innerHTML=poolListHtml()}

/* ---------- payouts: status filter + table ----------
   NB: renderPayouts(id) already exists (the slide-over payout card),
   hence the -View suffix — a second declaration would shadow it. */
function renderPayoutsView(){
  const list=window._payReqs||[];
  const f=window._payFilter||'all';
  const q=(window._payQ||'').toLowerCase();
  /* Wiersze archiwalne (import ewidencji + Payout BOT) odsiewamy TUTAJ, a nie
     na serwerze jak na pozostalych zakladkach. Dwa powody: endpoint jest ksiega
     pieniedzy i ma oddawac komplet, a dzieki pelnej liscie w pamieci widac, ILE
     wierszy jest schowanych -- bez tego "3 of 3" wygladaloby jak utrata bazy.
     Wnioski traderow maja prawdziwe adresy, wiec nie znikaja nigdy. */
  const widoczne=IMPORTED?list:list.filter(r=>!zArchiwum(r));
  const ukryte=list.length-widoczne.length;
  /* Ten sam checkbox Free co w Clients/Activity — wiersz wyplaty niesie
     `origin` swojego tradera (endpoint liczy je raz dla calej listy). */
  const ukryciFree=FREE_SHOWN?0:widoczne.filter(isFreeOrigin).length;
  const rows=widoczne.filter(r=>(f==='all'||r.status===f)&&(FREE_SHOWN||!isFreeOrigin(r))&&
    pasujeKraj(r,COUNTRY_FILTER)&&
    (!q||String(r.account_login||'').toLowerCase().includes(q)
      ||(r.trader_email||'').toLowerCase().includes(q)
      ||(r.method||'').toLowerCase().includes(q)||(r.status||'').includes(q)));
  const seg=[['all','All'],['pending','Pending'],['approved','Approved'],['paid','Paid'],['rejected','Rejected']];
  $('view').innerHTML=`
    <div class="toolbar">
      ${list.length?`${searchBox('pay-q','_payQ','renderPayoutsView','Search account, trader or method…')}
      <div class="tb-filters"><div class="seg">${seg.map(([k,l])=>`<button class="${f===k?'on':''}"${k==='all'?' data-all="1"':''} onclick="window._payFilter='${f===k?'all':k}';renderPayoutsView()">${l}</button>`).join('')}</div>
      ${freeCheckbox()}
      ${countrySelect(widoczne,'renderPayoutsView')}
      <span class="count-pill">${rows.length} of ${list.length}${
        ukryte?` · <span class="muted">${ukryte} imported hidden</span>`:''}${
        ukryciFree?` · <span class="muted">${ukryciFree} free hidden</span>`:''}${impPill()}</span></div>`:''}
      ${tbAct('⤓','Import history','openPayoutImport()','btn-o','Import past payouts from the payout records')}
    </div>`+(rows.length?`<div class="tbl-wrap tw-wide rtbl-wrap"><table class="tbl sortable rtbl" data-tkey="admin.payouts">
    <thead><tr><th>Date</th><th>Account</th><th>Trader</th><th>Profit</th><th>Amount</th><th>Method</th><th>Status</th><th class="no-sort">Certificate</th><th class="no-sort"></th></tr></thead>
    <tbody>${rows.map(r=>`<tr>
      <td class="muted" data-l="Date" data-sort="${esc(r.ts||'')}">${dstr(r.ts)}</td><td class="num rt-main" data-l="Account">${accLink(r.account_id,r.account_login)}${r.ondemand?' <span class="express-pill" title="On-demand Payout add-on — no 14-day wait between requests">ON-DEMAND</span>':''}</td>
      <td data-l="Trader">${esc(r.trader_email||'—')}${freeChip(r)}${r.regional_warning?`<div style="font-size:var(--fs-cap);color:var(--gold);max-width:280px">⚠ ${esc(r.regional_warning)}</div>`:''}</td>
      <td class="num" data-l="Profit">$${fmt(r.profit_amount)}</td><td class="num up" data-l="Amount" data-sort="${r.total??r.trader_share}">$${fmt(r.total??r.trader_share)}${r.fee_refund?`<div class="muted" style="font-size:var(--fs-cap);font-weight:400">incl. $${fmt(r.fee_refund)} fee credit</div>`:''}</td>
      <td data-l="Method">${(()=>{const d=r.details||{};
        /* Wniosek bez danych płatniczych (przegląd / czeka na tradera) nie ma
           jeszcze metody — „—" zamiast zgadniętego USDT. */
        if(r.kind==='request'&&!d.address)return '<span class="muted">—</span>';
        const label=r.method==='usdt'?'USDT':r.method==='vusdt'?'vUSDT':r.method==='wise'?'Wise':'Bank';
        const nowy=r.wallet_new?' <span class="wallet-new" title="Different from the wallet on this trader\'s previous payout">New wallet</span>':'';
        if(r.method==='usdt'||r.method==='vusdt')return esc(label)+nowy+payAddrHtml(d.network,d.address);
        const info=r.method==='wise'?(d.email||'')
          :[d.holder,d.iban,d.swift,d.bank_name].filter(Boolean).join(' · ');
        return `${esc(label)}${info?`<div class="muted mono" style="font-size:var(--fs-cap);max-width:260px;word-break:break-all">${esc(info)}</div>`:''}`})()}</td>
      <td data-l="Status"><span class="status ${r.status==='paid'?'paid':(r.status==='pending'||r.status==='review')?'pending'
        :(r.status==='approved'||r.status==='unlocked')?'active':'failed'}"><span class="dot"></span>${
        esc(r.kind!=='request'?r.status:r.status==='review'?'to review':r.status==='unlocked'?'awaiting payment details'
          :r.status==='pending'&&r.method==='usdt'?'to send':r.status)}</span>
        ${r.status==='rejected'&&r.reject_reason?`<div class="muted" style="font-size:var(--fs-cap);max-width:200px">${esc(r.reject_reason)}</div>`:''}</td>
      <td class="rt-acts" style="white-space:nowrap">${r.kind!=='payout'?'<span class="muted">—</span>'
        :r.cert_url
          ?`<a class="btn-o sm" href="${r.cert_url}" target="_blank">Open</a>
            <button class="btn-o sm" onclick="copyCert('${location.origin}${r.cert_url}')">Copy link</button>
            <button class="btn-o sm" onclick="setCertLp(${r.id},${r.show_on_lp?'false':'true'})"
              title="${r.show_on_lp?'Currently shown in the landing-page payout strip':'Currently not on the landing page'}">
              ${r.show_on_lp?'Take off the LP':'Put on the LP'}</button>
            <button class="btn-o sm" onclick="revokeCert(${r.id})">Revoke</button>`
          :`<button class="btn-o sm" onclick="askCertLp(${r.id})">Generate</button>`}</td>
      <td class="rt-acts" style="text-align:right;white-space:nowrap">${r.kind==='request'&&r.status==='review'
        ?`<button class="btn-p sm" onclick="unlockPayout(${r.id},this)" title="Confirms the requested amount; the trader then adds or confirms the payment details">Approve request</button>
          <button class="btn-o sm" onclick="rejectPayout(${r.id},this)">Reject</button>`
        :r.kind==='request'&&r.status==='unlocked'
        ?`<span class="muted" style="font-size:var(--fs-cap)">Waiting for the payment details</span>
          <button class="btn-o sm" onclick="rejectPayout(${r.id},this)">Reject</button>`
        :r.kind==='request'&&r.status==='pending'
        ?(r.method==='vusdt'
          ?`<span class="muted" style="font-size:var(--fs-cap)" title="Paid automatically once the Polygon transfer confirms">Settles on-chain</span>`
          :`<button class="btn-p sm" onclick="approvePayout(${r.id},this,${r.total??r.trader_share},${r.fee_refund||0})" title="Send $${fmt(r.total??r.trader_share)} in USDT to the wallet first">Mark as paid</button>
          <button class="btn-o sm" onclick="rejectPayout(${r.id},this)">Reject</button>`)
        :(r.kind==='payout'&&r.method==='vusdt'
          ?`<button class="btn-o sm" onclick="undoVusdtPayout(${r.id},${r.trader_share},'${jsq(r.account_login||'')}')"
              title="Removes the payout and its request and puts the profit back on the account">Undo payout</button> `:'')
        +XBTN(`deletePayoutRow('${r.kind}',${r.id},${r.trader_share},'${jsq(r.account_login||'')}')`,
              r.kind==='payout'?'Delete payout':'Delete request')}</td></tr>`).join('')}
    </tbody></table></div>
    <p class="muted" style="font-size:11.5px;margin-top:10px">Two steps: the trader requests an amount; <b>Approve request</b> confirms it and the trader adds a wallet (or confirms the saved one — a change needs a code from their e-mail; <b>New wallet</b> marks it). For USDT, send the full <b>Amount</b> and click <b>Mark as paid</b>. For vUSDT the transfer settles on Polygon by itself. The first payout on an account already includes the challenge fee credit in its Amount.</p>`
    /* Gdy WSZYSTKO, co jest w ksiedze, to wiersze archiwalne, zwykle "No payouts
       match" wskazywaloby na wyszukiwarke -- a schowal je przelacznik. */
    :!widoczne.length&&ukryte?`<div class="empty"><h3>Only imported payouts here</h3>
      <p>All ${ukryte} rows come from the payout records, and imported rows are hidden.
      <span class="statlink" onclick="toggleImported()">Show them</span>.</p></div>`
    :list.length?`<div class="empty"><h3>No payouts match</h3><p>Try a different search or filter.</p></div>`
    :`<div class="empty"><h3>No payouts yet</h3><p>Payouts you issue and requests from funded traders both land here.</p></div>`);
}

/* ---------- orders: search + payment flags ---------- */
function renderOrders(){
  const list=window._orders||[];
  const q=(window._ordQ||'').toLowerCase();
  const f=window._ordFilter||'all';
  /* Free / kraj: to samo `origin` co w Clients — USA to high ticket, free i
     Afryka low; kafelki liczone z wierszy PO filtrze, wiec przychod dzieli sie
     razem z lista. */
  const ukryciFree=FREE_SHOWN?0:list.filter(isFreeOrigin).length;
  const rows=list.filter(o=>
    (f==='all'||(f==='awaiting'?(o.flag==='awaiting_crypto'&&o.status==='pending'):o.status===f))&&
    (FREE_SHOWN||!isFreeOrigin(o))&&pasujeKraj(o,COUNTRY_FILTER)&&
    (!q||(o.trader_email||'').toLowerCase().includes(q)
    ||(o.product_key||'').includes(q)||(o.status||'').includes(q)
    ||(o.flag||'').includes(q)||String(o.id)===q));
  const cap=capList(rows,'_ordAll','renderOrders');
  /* Kafelki opisuja TO, CO WIDAC pod nimi — czyli zbior po filtrze i szukajce.
     Wczesniej liczyly sie z calej listy, wiec przelaczenie na "Failed" zostawialo
     nad pusta tabela pelny przychod. Ten sam blad byl w portalu na Challenges. */
  const paid=rows.filter(o=>o.status==='paid');
  /* Granty BOGO ($0, provider "grant") to nie sprzedaz: w liczniku i sredniej
     zanizalyby srednia i zawyzaly liczbe oplaconych zamowien. */
  const sold=paid.filter(o=>o.provider!=='grant');
  const revenue=sold.reduce((s,o)=>s+o.amount_usd,0);
  const avg=sold.length?revenue/sold.length:0;
  const zawezone=rows.length!==list.length;
  /* Endpoint oddaje 100 ostatnich — kafelki mówią wtedy wprost, z czego liczą. */
  const podpis=zawezone?`<div class="sub">of ${list.length} ${list.length>=100?'latest':'total'}</div>`
    :(list.length>=100?'<div class="sub">latest 100 orders</div>':'');
  $('view').innerHTML=`
    <div class="stats-row">
      <div class="stat-tile"><div class="tile-ic green">${TI('dollar')}</div>
        <div><div class="lbl">Revenue</div><div class="val">$${fmt0(revenue)}</div><div class="sub">${sold.length} paid orders</div></div></div>
      <div class="stat-tile"><div class="tile-ic blue">${TI('file')}</div>
        <div><div class="lbl">Orders ${zawezone?'shown':'total'}</div><div class="val">${rows.length}</div>
          <div class="sub">${rows.length-paid.length} unpaid</div></div></div>
      <div class="stat-tile"><div class="tile-ic purple">${TI('trend')}</div>
        <div><div class="lbl">Average order</div><div class="val">$${fmt0(avg)}</div>${podpis}</div></div>
    </div>
    <div class="toolbar">
      ${searchBox('ord-q','_ordQ','renderOrders','Search email, product, status…')}
      <div class="tb-filters"><div class="seg">${[['all','All'],['paid','Paid'],['pending','Pending'],['awaiting','Awaiting crypto'],['failed','Failed']]
        .map(([k,l])=>`<button class="${f===k?'on':''}"${k==='all'?' data-all="1"':''} onclick="window._ordFilter='${f===k?'all':k}';renderOrders()">${l}</button>`).join('')}</div>
      ${freeCheckbox()}
      ${countrySelect(list,'renderOrders')}
      <span class="count-pill">${rows.length} of ${list.length}${
        ukryciFree?` · <span class="muted">${ukryciFree} free hidden</span>`:''}</span></div>
      ${tbAct('+','New order','openManualOrder()','btn-p','Record an order the customer pays outside Stripe (crypto, transfer)')}
    </div>
    ${rows.length?`<div class="tbl-wrap tw-wide rtbl-wrap"><table class="tbl sortable rtbl" data-tkey="admin.orders">
      <thead><tr><th>#</th><th>Date</th><th>Trader</th><th>Product</th><th>Amount</th><th>Provider</th><th>Status</th><th>Account</th><th class="no-sort"></th></tr></thead>
      <tbody>${cap.rows.map(o=>`<tr>
        <td class="num rt-hide" data-l="#">${o.id}</td><td class="muted" data-l="Date" data-sort="${esc(o.created_at||'')}">${dstr(o.created_at)}</td>
        <td class="rt-main" data-l="Trader">${esc(o.trader_email||'—')}${freeChip(o)}</td>
        <td data-l="Product">${esc(o.product_key)}${o.bogo?` <span class="up" style="font-size:var(--fs-cap)" title="Buy 1 Get 1 Free — paying this order also creates a free second account of the same size">+1 free</span>`:''}${o.open_funded?` <span class="up" style="font-size:var(--fs-cap)" title="Opens straight as a funded account when paid — skips the evaluation">funded</span>`:''}${o.weekend_trading?` <span class="up" style="font-size:var(--fs-cap)" title="Weekend Trading add-on — 2 extra trading days/week">wknd</span>`:''}${o.copytrading?` <span class="up" style="font-size:var(--fs-cap)" title="EA Allowed (Expert Advisor) add-on — EAs, copying between the customer's own accounts and more than one device; real MT5 account">EA</span>`:''}${o.brand==='fx'?` <span class="up" style="font-size:var(--fs-cap)" title="The payment page shows Forex Passing branding — no PTF anywhere on it">FX</span>`:''}</td>
        <td class="num" data-l="Amount">$${fmt(o.amount_usd)}${o.coupon?` <span class="up" style="font-size:var(--fs-cap)">(${esc(o.coupon)})</span>`:''}</td>
        <td class="muted rt-hide" data-l="Provider">${esc(o.provider)}</td>
        <td data-l="Status"><span class="status ${o.status==='paid'?'paid':o.status==='failed'?'failed':'pending'}"><span class="dot"></span>${esc(o.status)}</span>
          ${o.status==='pending'&&o.flag==='awaiting_crypto'?'<div class="muted" style="font-size:var(--fs-cap);white-space:nowrap">⏳ awaiting crypto</div>':''}
          ${o.regional?`<div class="muted" style="font-size:var(--fs-cap);white-space:nowrap" title="Regional (PPP) price tier and country">🌍 Regional ${esc(o.regional)}${o.pay_method?` · ${esc(o.pay_method)}${o.pay_country?' '+esc(o.pay_country):''}`:''}</div>`:''}
          ${o.crypto_tx?`<div class="muted mono" style="font-size:var(--fs-cap)"><a href="https://tronscan.org/#/transaction/${encodeURIComponent(o.crypto_tx)}" target="_blank" rel="noopener">tx ${esc(o.crypto_tx.slice(0,10))}…</a></div>`:''}
          ${o.flag==='bogo_grant_failed'?'<div style="font-size:var(--fs-cap);white-space:nowrap;color:var(--red)" title="The paid order promised a free second account, but creating it failed. Use Grant challenge to add it by hand.">⚠ BOGO grant failed — grant manually</div>':''}
          ${o.flag==='credits_shortfall'?'<div style="font-size:var(--fs-cap);white-space:nowrap;color:var(--red)" title="The order was discounted with store credits, but a parallel checkout had already spent them — the company covered the difference.">⚠ credits shortfall — discount without coverage</div>':''}
          ${o.flag==='fraud'?'<div style="font-size:var(--fs-cap);white-space:nowrap;color:var(--red)" title="The card issuer reported this payment as fraudulent (early fraud warning). The charge was refunded automatically and the card was blocklisted. Do not provision anything for this order.">⚠ fraud — auto-refunded</div>':''}
          ${o.flag==='disputed'?'<div style="font-size:var(--fs-cap);white-space:nowrap;color:var(--red)" title="The cardholder opened a chargeback. Respond with evidence in the Stripe dashboard — this cannot be handled from the panel.">⚠ chargeback opened</div>':''}
          ${o.status!=='paid'&&o.payment_address?`<div class="muted" title="${esc((o.payment_network?o.payment_network+' · ':'')+o.payment_address)}"
            style="font-size:var(--fs-cap);max-width:190px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(o.payment_network?o.payment_network+' · ':'')}${esc(o.payment_address)}</div>`:''}
          ${o.status==='failed'&&o.fail_reason?`<div class="muted" style="font-size:var(--fs-cap);max-width:200px">${esc(o.fail_reason)}</div>`:''}</td>
        <td class="num" data-l="Account">${accLink(o.account_id)}</td>
        <td class="rt-acts" style="white-space:nowrap">${o.status==='paid'?'':`
          ${o.status==='pending'?`<button class="btn-o sm" onclick="payLink(${o.id})"
            title="Copy a card-payment link for this order — send it to the customer">Pay link</button>
          <button class="btn-o sm" onclick="flagOrder(${o.id},'${o.flag==='awaiting_crypto'?'':'awaiting_crypto'}')"
            title="${o.flag==='awaiting_crypto'?'Clear the awaiting-crypto flag':'Mark as awaiting crypto payment'}">${o.flag==='awaiting_crypto'?'Clear flag':'Crypto?'}</button>
          <button class="btn-o sm" onclick="toggleOrderBogo(${o.id},${o.bogo?'false':'true'})"
            title="${o.bogo?'Remove the free second account from this order':'Buy 1 Get 1 Free — add a free second account of the same size when this order is paid'}">${o.bogo?'BOGO ✓':'BOGO'}</button>
          <button class="btn-o sm" onclick="markOrderFailed(${o.id})" title="Payment is not coming, close the order with a reason">Mark failed</button>`:''}
          <button class="btn-p sm" onclick="markOrderPaid(${o.id},'${jsq(o.trader_email||'')}',${o.amount_usd})" title="Confirm the payment arrived, creates the account">Mark paid</button>`}
          ${XBTN(`deleteOrderRow(${o.id},'${jsq(o.trader_email||'')}',${o.amount_usd},${o.account_id||0})`,'Delete order')}</td></tr>`).join('')}
      </tbody></table></div>${cap.more}`
      :`<div class="empty"><h3>${list.length?'No orders match':'No orders yet'}</h3>${list.length?'<p>Try a different search or filter.</p>':''}</div>`}`;
}

/* ---------- Leads ----------
   Applications from the landing page. Two kinds of column live side by side and
   the difference matters: `status` is set by hand as the conversation moves,
   while "Bought" is derived from orders at read time and cannot be edited here.
   Nobody marks a lead as a customer — paying is what makes them one.

   The statuses read as one line: we wrote → they answered → it went quiet, or
   they are out. Contact goes through Telegram, so "we wrote" is a state that
   lasts, not a call that either connected or did not. */
/* 'burned' is the trash can: the lead vanishes from the working list into the
   Trash chip, but the row survives — permanent delete stays a separate call. */
const LEAD_STATUSES=[['new','New'],['messaged','Messaged'],['replied','Replied'],
  ['no_reply','No reply'],['rejected','Rejected'],['burned','Burned']];
const leadLabel=s=>(LEAD_STATUSES.find(([k])=>k===s)||[,s])[1];
/* Why we lost them. A closed list, not a text field: "too expensive", "price",
   "costs too much" and "$$" are four rows in a report and one answer nobody can
   count — and this is the only field meant to say WHY rather than HOW MANY.
   Codes must match models.LOST_REASONS; the wording here is the panel's own,
   the way the status labels above are. */
const LOST_STATUSES=['rejected','burned'];
const LOST_REASONS=[['price','💸 Too expensive'],['competitor','🏃 Bought elsewhere'],
  ['not_qualified','🚫 Does not qualify'],['ghosted','👻 Stopped replying'],
  ['spam','🤖 Bot / junk'],['other','❔ Something else']];
const lostLabel=k=>(LOST_REASONS.find(([c])=>c===k)||[,k])[1];
/* The questionnaire answers are what the grade is made of, and they are the first
   thing you want in front of you when writing. Hover rather than a column: four
   free-text answers would push the rest of the row off the screen. */
const leadAnswers=a=>Object.entries(a||{}).map(([q,v])=>`${q} → ${v}`).join('\n');

/* ---------- click-to-message ----------
   The desk writes the same first message every time, so it lives here once.
   Telegram prefills the draft both by handle and by phone number
   (t.me/+<phone>?text=); phone actions still drop the opener on the clipboard
   as a fallback for older Telegram clients. Edit the text below to change what
   the team opens with. */
const leadOpener=l=>{const first=(l.name||'').trim().split(/\s+/)[0]||'there';
  return `Hey ${first}, this is the Forex Passing desk — your application just landed with me. `
    +`Ready to walk you through the next step when you are.`};
function copyOpener(id){
  const l=(window._leads||[]).find(x=>x.id===id)
    ||(window._leadOpen&&window._leadOpen.id===id?window._leadOpen:null);
  if(!l)return;
  const txt=leadOpener(l);
  (navigator.clipboard?navigator.clipboard.writeText(txt):Promise.reject())
    .then(()=>toast('Opener copied — paste it in the chat'))
    .catch(()=>{prompt('Copy the opener:',txt)});
}
/* Klik w telegramowy przycisk = pierwszy kontakt: status „new" sam przechodzi
   w „messaged", a niczyj lead staje się TWÓJ — ten sam gest, który otwiera
   czat, robi całą księgowość (przyciski na kanale TG robią to samo). Undo
   cofa jedno i drugie, gdy chat otworzył się przez pomyłkę; każdy inny
   status zostaje w spokoju — drugi klik niczego nie psuje. */
async function markMessaged(id){
  const row=(window._leads||[]).find(x=>x.id===id);
  const l=row||(window._leadOpen&&window._leadOpen.id===id?window._leadOpen:null);
  if(!l||l.status!=='new')return;
  const przejmuje=!l.owner&&!!meMail();
  const odswiez=()=>{
    if(VIEW==='leads')renderLeads();
    if(window._leadOpen&&window._leadOpen.id===id)openLead(id);
  };
  const ustaw=(status,owner)=>{
    if(row){row.status=status;if(owner!==undefined)row.owner=owner}
    if(window._leadOpen&&window._leadOpen.id===id){
      window._leadOpen.status=status;
      if(owner!==undefined)window._leadOpen.owner=owner;
    }
  };
  try{
    const d=await api('/api/admin/leads/'+id,{method:'POST',
      body:JSON.stringify({status:'messaged',...(przejmuje?{owner:meMail()}:{})})});
    ustaw(d.status,przejmuje?meMail():undefined);
    if(row)row.contacted_at=d.contacted_at;
    odswiez();
    /* 30 s, nie 8: klik przełącza na Telegrama — undo musi doczekać powrotu */
    undoToast(przejmuje?'Messaged — and it’s yours.':'Marked as messaged.',async()=>{
      await api('/api/admin/leads/'+id,{method:'POST',
        body:JSON.stringify({status:'new',...(przejmuje?{owner:''}:{})})});
      ustaw('new',przejmuje?'':undefined);
      odswiez();
    },30000);
  }catch(e){toast('Error: '+e.message,'err')}
}
/* Ostatnia droga do kogoś, komu Telegram nie dochodzi: SMS z linkiem z
   powrotem na Telegram. Ta wysyłka KOSZTUJE i nie da się jej cofnąć, więc
   inaczej niż reszta ikon nie leci od razu — pytanie pokazuje dokładną treść
   (składa ją serwer, panel tylko wyświetla) i numer, na który pójdzie.

   Odmowa „już poszedł" nie jest tu błędem, tylko drugim pytaniem: admin, który
   klika ponownie, zwykle wie, że pierwszy nie doszedł. Dopiero jego świadome
   „tak" wysyła powtórkę.

   Statusu tu NIE ruszamy: robi to serwer, tą samą transakcją co wysyłkę.
   Osobny strzał z przeglądarki mógłby nie dojść i zostawiłby leada z SMS-em
   w świecie, a na liście „do napisania". */
async function sendLeadSms(id){
  const l=(window._leads||[]).find(x=>x.id===id)
    ||(window._leadOpen&&window._leadOpen.id===id?window._leadOpen:null);
  if(!l)return;
  const pyt=(tytul,tresc,ok)=>askConfirm({title:tytul,body:tresc,ok:ok,cancel:'Not now'});
  const podglad=`Goes to <b>${esc(l.phone||'')}</b> as a paid text message:<br><br>`
    +`<span style="color:var(--txt)">${esc(l.sms_text||'')}</span>`;
  if(!await pyt('Send this text?',podglad,'Send'))return;
  const strzal=async force=>api('/api/admin/leads/'+id+'/sms'+(force?'?force=true':''),
    {method:'POST'});
  try{
    await strzal(false);
  }catch(e){
    if(!/already went out/i.test(e.message)){toast('Not sent: '+e.message,'err');return}
    if(!await pyt('Send it a second time?',
      'This lead already had one text from us. Send another only if you know the '
      +'first one did not arrive — from their side a repeat reads as pestering.',
      'Send again'))return;
    try{await strzal(true)}catch(e2){toast('Not sent: '+e2.message,'err');return}
  }
  toast('Text sent — it points them back to Telegram');
  if(VIEW==='leads')await VIEWS.leads();
  if(window._leadOpen&&window._leadOpen.id===id)openLead(id);
}
/* Dno drabiny kontaktu: adres jest jedynym polem, którego formularz nie puszcza
   pustego, więc ten kanał zawsze ma dokąd pójść. Podgląd pokazuje CAŁY tekst,
   nie zapowiedź — to jest mail podpisany marką landingu i wychodzi w czyimś
   imieniu, więc klikający ma prawo zobaczyć go, zanim to się stanie.

   Powtórka pyta drugi raz z innego powodu niż przy SMS-ie: mail nic nie
   kosztuje, ale ten sam tekst drugi raz w tej samej skrzynce czyta się jak
   automat i unieważnia jedyne zdanie, które ten mail ma do sprzedania — że
   aplikację czytał człowiek. */
async function sendLeadEmail(id){
  const l=(window._leads||[]).find(x=>x.id===id)
    ||(window._leadOpen&&window._leadOpen.id===id?window._leadOpen:null);
  if(!l)return;
  const pyt=(tytul,tresc,ok)=>askConfirm({title:tytul,body:tresc,ok:ok,cancel:'Not now'});
  const podglad=`Goes to <b>${esc(l.email||'')}</b>, subject `
    +`<b>${esc(l.mail_subject||'')}</b>:<br><br>`
    +`<span style="color:var(--txt);white-space:pre-wrap">${esc(l.mail_text||'')}</span>`;
  if(!await pyt('Send this e-mail?',podglad,'Send'))return;
  const strzal=async force=>api('/api/admin/leads/'+id+'/email'+(force?'?force=true':''),
    {method:'POST'});
  try{
    await strzal(false);
  }catch(e){
    if(!/already went out/i.test(e.message)){toast('Not sent: '+e.message,'err');return}
    if(!await pyt('Send it a second time?',
      'This lead already had this exact e-mail from us. The same text twice reads '
      +'as an autoresponder — send again only if you know the first one never arrived.',
      'Send again'))return;
    try{await strzal(true)}catch(e2){toast('Not sent: '+e2.message,'err');return}
  }
  toast('E-mail sent — it points them back to Telegram');
  if(VIEW==='leads')await VIEWS.leads();
  if(window._leadOpen&&window._leadOpen.id===id)openLead(id);
}
/* Mail pisany z ręki: temat i treść wpisuje admin, serwer ubiera je w papier
   firmowy marki z landingu (akapit będący samym linkiem -> zielony przycisk,
   blok po „--" -> szara stopka). Szablony mieszkają na SERWERZE, nie w
   localStorage: z panelu korzysta więcej niż jedno urządzenie i szablon
   zapisany na laptopie musi istnieć na telefonie. {name} podmienia się na
   imię PRZED podglądem — admin zatwierdza dokładnie to, co wyjdzie. */
const mailFill=(t,l)=>String(t||'')
  .replaceAll('{name}',String(l.name||'').trim().split(/\s+/)[0]||'there');
/* ===== JEDNO okno maila: Clients, Leads i zakladka Mail =====================
   Do 2026-09 byly dwa okna o tych samych polach (klient: spod platformy, lead:
   spod marki landingu) i zadnego wyboru nadawcy. Teraz jest jedno:
   * odbiorca = klient (z karty), lead (z olowka) albo adres wpisany z reki
     (przycisk Compose w zakladce Mail) — z podpowiedziami z listy klientow
     i wyszukiwarki leadow;
   * nadawca = Pro Traders Funding (adres platformy, zlota papeteria, jak
     poswiadczenia MT5) albo Forex Passing (marka landingu, zielona papeteria,
     Resend) — domyslnie ptf dla klienta, fx dla leada;
   * szablony: wbudowane (w kodzie, per nadawca, nie do skasowania — „Save
     template" robi kopie) plus zapisane przez dzial; lista przefiltrowana po
     nadawcy, szablon z nadawca przestawia selektor.
   Wysylka: klient -> /traders/{id}/email, lead -> /leads/{id}/email-custom,
   adres -> /api/admin/mail/send (serwer dopasowuje klienta i leada po mailu,
   zeby slad trafil do tej samej historii). {name} podmienia sie PRZED
   podgladem — admin zatwierdza dokladnie to, co wyjdzie. */
let _mailCtx=null;
const SENDER_LABEL={ptf:'Pro Traders Funding · platform address',fx:'Forex Passing · partner desk'};
function mailSubtitle(){
  const from=$('lm-from')?$('lm-from').value:'ptf';
  const to=_mailCtx&&(_mailCtx.email||'')||($('lm-to')?$('lm-to').value.trim():'');
  return (to?`Goes to <b>${esc(to)}</b> `:'Goes to the address above ')
    +(from==='fx'
      ?'from <b>Forex Passing</b> — the green letterhead of the landing page, the brand they applied through.'
      :'from the <b>platform address</b> — the same gold letterhead as their MT5 credentials.')
    +' A paragraph that is just a link becomes a button, everything after a <b>--</b> line becomes the grey footer, and <b>{name}</b> becomes their first name.';
}
async function openMailComposer(ctx){
  ctx=ctx||{};
  const t=ctx.trader||null,l=ctx.lead||null;
  _mailCtx={trader:t,lead:l,mark:ctx.mark||null,
    /* Reply na odebrany mail: naglowki watku, zeby odpowiedz byla u klienta w tym samym watku */
    thread:ctx.thread||null,
    email:(t&&t.email)||(l&&l.email)||(ctx.email||''),
    name:(t&&(t.full_name||''))||(l&&(l.name||''))||''};
  let tpls=[],senders={ptf:{ready:true,missing:[]},fx:{ready:false,missing:['?']}};
  try{[tpls,senders]=await Promise.all([api('/api/admin/email-templates'),api('/api/admin/mail/senders')])}
  catch(e){toast('Mail: '+e.message,'err')}
  window._mailTpls=tpls||[];window._mailSenders=senders;
  document.getElementById('mail-modal')?.remove();
  const fixed=!!(t||l);
  const from0=ctx.from||(l?'fx':'ptf');
  const box=document.createElement('div');
  box.id='mail-modal';box.className='modal-wrap';
  const senderOpt=k=>`<option value="${k}"${senders[k]&&senders[k].ready?'':' disabled'}${k===from0?' selected':''}>${SENDER_LABEL[k]}${
    senders[k]&&senders[k].ready?'':' — not configured: '+esc((senders[k]&&senders[k].missing||[]).join(', '))}</option>`;
  box.innerHTML=`<div class="modal" onclick="event.stopPropagation()">
    <div class="modal-head"><h3>${fixed?'E-mail to '+esc(_mailCtx.name||_mailCtx.email):'New e-mail'}</h3>
      <button class="icon-btn" aria-label="Close" onclick="document.getElementById('mail-modal').remove()">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div>
    ${t?`<div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px">
      ${t.awaiting_claim
        ?`<button class="btn-o sm" onclick="clientMailQuick(${t.id},'invite')"
            title="The “set your password” e-mail — a fresh link, valid 7 days">Send portal invite</button>
          <button class="btn-o sm" onclick="copyPortalInvite(${t.id})"
            title="Same link, into your clipboard — for Telegram when e-mail keeps missing">Copy invite link</button>`
        :`<button class="btn-o sm" onclick="clientMailQuick(${t.id},'reset')"
            title="Exactly what “Forgot password” sends them — a 1-hour link, straight to their inbox">Send password reset</button>`}
    </div>`:''}
    <div class="stack">
      <div><label class="muted" style="font-size:12px">To</label>
        <input id="lm-to" class="inp" list="lm-to-list" autocomplete="off" placeholder="name@example.com"
          value="${esc(_mailCtx.email)}" ${fixed?'readonly':''} oninput="mailToSuggest(this.value)" onchange="$('lm-sub').innerHTML=mailSubtitle()">
        <datalist id="lm-to-list"></datalist></div>
      <div><label class="muted" style="font-size:12px">From</label>
        <select id="lm-from" class="inp" onchange="paintMailTpls($('lm-tpl').value);$('lm-sub').innerHTML=mailSubtitle()">
          ${senderOpt('ptf')}${senderOpt('fx')}</select></div>
      <p class="muted" id="lm-sub" style="font-size:12.5px;margin:0"></p>
      <div><label class="muted" style="font-size:12px">Template</label>
        <div style="display:flex;gap:8px;align-items:center">
          <select id="lm-tpl" class="inp" style="flex:1;min-width:0" onchange="fillMailTpl()"></select>
          <button class="btn-o sm" type="button" id="lm-shuffle" onclick="mailShuffle()" style="display:none"
            title="A different take on the same update — same numbers, different wording">Another wording</button>
        </div></div>
      <div><label class="muted" style="font-size:12px">Subject</label>
        <input id="lm-subject" class="inp" placeholder="Subject"></div>
      <div><label class="muted" style="font-size:12px">Message</label>
        <textarea id="lm-body" class="inp" rows="12" spellcheck="false"
          placeholder="Hi {name},"></textarea></div>
      <div style="display:flex;gap:8px;align-items:center">
        <input id="lm-name" class="inp" style="flex:1;min-width:0" placeholder="Template name">
        <button class="btn-o sm" type="button" onclick="saveMailTpl()"
          title="Saved for everyone using the panel, under the sender picked above. A built-in template is saved as your own copy.">Save template</button>
        <button class="btn-o sm" type="button" id="lm-del" onclick="delMailTpl()"
          style="display:none">Delete</button>
      </div>
      <button class="btn-p lg" style="width:100%" id="lm-send" onclick="sendComposedMail()">Send</button>
    </div></div>`;
  box.onclick=()=>box.remove();
  document.body.appendChild(box);
  /* Nadawca domyslny moze byc wylaczony (brak konfiguracji) — wtedy select
     zostaje na pierwszej dostepnej opcji, a nie na wyszarzonej. */
  const sel=$('lm-from');
  if(sel.selectedOptions[0]&&sel.selectedOptions[0].disabled){
    const ok=[...sel.options].find(o=>!o.disabled);if(ok)sel.value=ok.value;
  }
  $('lm-sub').innerHTML=mailSubtitle();
  paintMailTpls('');
  if(ctx.subject)$('lm-subject').value=ctx.subject;
  if(ctx.body){$('lm-body').value=ctx.body;$('lm-body').focus();$('lm-body').setSelectionRange(0,0);return}
  (fixed?$('lm-subject'):$('lm-to')).focus();
}
/* Wrappery pod stare nazwy — wolaja je karty klienta i leada (i test panelu). */
function openLeadMail(id){
  const l=(window._leads||[]).find(x=>x.id===id)
    ||(window._leadOpen&&window._leadOpen.id===id?window._leadOpen:null);
  if(!l)return;
  return openMailComposer({lead:l});
}
function openClientMail(id){
  const t=(window._clients||[]).find(x=>x.id===id);
  if(!t)return;
  return openMailComposer({trader:t});
}
function openMailCompose(){return openMailComposer({})}
/* ===== Telegram z KONTA ADMINA — okno w Clients ==============================
   Panel NIE wysyla nic sam: otwiera czat z gotowym tekstem (t.me/<handle>?text=),
   a „wyslij" naciska czlowiek w swojej aplikacji, z konta, na ktorym jest
   zalogowany (@forex_passing_admin). Automat piszacy z konta uzytkownika to
   dokladnie to, za co Telegram zamraza konta — i za co padlo poprzednie.
   Zeby DM-y nie wygladaly na automat: kazdy szablon ma kilka ujec tej samej
   tresci, losowane przy otwarciu, z przyciskiem „inne ujecie"; {name} to
   pierwsze imie. Po otwarciu czatu panel zapisuje slad (historia leada).
   W Clients lead `new` przechodzi na `messaged`. W Leads to okno otwiera
   OSOBNY przycisk „Message" (szybkie przyciski karty zostaja, jak byly) i
   status rusza tylko przy pierwszym kontakcie z leadem, ktorego nikt nie
   wzial — wtedy idzie powiadomienie „messaged"; kazda kolejna wiadomosc
   zostaje wylacznie w historii (`_pierwszy_kontakt` po stronie serwera). */
let _tgCtx=null;
const leadById=id=>(window._leads||[]).find(x=>x.id===id)
  ||(window._leadOpen&&window._leadOpen.id===id?window._leadOpen:null);
async function openTgComposer(id,opts){
  opts=opts||{};
  const lead=opts.lead||null;
  const t=lead?null:(window._clients||[]).find(x=>x.id===id);
  if(!t&&!lead)return;
  const traderId=t?t.id:(lead.trader_id||null);
  let tpls=[];
  try{tpls=(await api('/api/admin/email-templates')).filter(x=>x.sender==='tg'&&(!x.dynamic||traderId))}
  catch(e){toast('Templates: '+e.message,'err')}
  window._tgTpls=tpls;
  const kto=t?(t.full_name||t.email):(lead.name||lead.email);
  const uchwyt=String((t?t.telegram:lead.telegram)||'').trim().replace(/^https?:\/\/t\.me\//i,'').replace(/^@/,'');
  // Telefon także dla klienta (z leada albo z konta) — zapas, gdy uchwyt z
  // ankiety nie prowadzi do żadnego konta na Telegramie.
  const cyfry=String((lead?lead.phone:t&&t.phone)||'').replace(/\D/g,'');
  _tgCtx={trader:t,lead,traderId,phone:cyfry.length>=8?cyfry:'',
    name:(kto||'').trim().split(/\s+/)[0]||'there'};
  document.getElementById('tg-modal')?.remove();
  const box=document.createElement('div');
  box.id='tg-modal';box.className='modal-wrap';
  box.innerHTML=`<div class="modal" onclick="event.stopPropagation()">
    <div class="modal-head"><h3>${lead?'Message to':'Telegram to'} ${esc(kto)}</h3>
      <button class="icon-btn" aria-label="Close" onclick="document.getElementById('tg-modal').remove()">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div>
    ${lead?`<div class="seg" style="margin-bottom:12px"><button class="on" type="button">Telegram</button>
      <button type="button" ${lead.email?'':'disabled title="No e-mail on this lead"'} onclick="leadMsgEmail(${lead.id})">E-mail</button></div>
    <p class="muted" style="font-size:12.5px;margin-bottom:12px">${lead.status==='new'&&!lead.owner
      ?'Nobody has taken this lead yet — this first message marks it <b>messaged</b> and everyone gets the notification.'
      :'Goes into the lead’s history only — the status and owner stay as they are.'}</p>`:''}
    <p class="muted" style="font-size:12.5px;margin-bottom:12px">Opens the chat in <b>your</b> Telegram with the text
      already typed — you press send from the account you are logged into. Nothing goes out from here by itself.
      <b>{name}</b> becomes their first name; “Another wording” swaps in a different take on the same message.</p>
    <div class="stack">
      <div><label class="muted" style="font-size:12px">Their handle</label>
        <input id="tg-to" class="inp" placeholder="@handle" value="${esc(uchwyt?'@'+uchwyt:'')}" oninput="tgCheckLater()"
          title="${uchwyt?'From their application':_tgCtx.phone?'No handle — “Open in Telegram” finds the chat by their phone number and copies the text':'No handle on file — ask them for it, or paste it here'}">
        <div id="tg-to-ok" style="font-size:12px;margin-top:5px;line-height:1.45"></div></div>
      <div><label class="muted" style="font-size:12px">Template</label>
        <select id="tg-tpl" class="inp" onchange="tgFill()">
          <option value="">— write your own —</option>
          ${tpls.map(x=>`<option value="${esc(String(x.id))}">${esc(x.name)}</option>`).join('')}</select></div>
      <div><label class="muted" style="font-size:12px">Message</label>
        <textarea id="tg-body" class="inp" rows="7" spellcheck="true" placeholder="Hey {name}, …"></textarea>
        <div style="display:flex;gap:8px;align-items:center;margin-top:6px;flex-wrap:wrap">
          <button class="btn-o sm" type="button" id="tg-shuffle" onclick="tgShuffle()" style="display:none">Another wording</button>
          <span class="muted" id="tg-count" style="font-size:var(--fs-cap)"></span></div></div>
      <div style="display:flex;gap:8px;align-items:center">
        <input id="tg-name" class="inp" style="flex:1;min-width:0" placeholder="Save as template (name)">
        <button class="btn-o sm" type="button" onclick="tgSaveTpl()">Save template</button>
      </div>
      <div style="display:flex;gap:8px">
        <button class="btn-o lg" style="flex:1" onclick="tgCopy()" title="Copy the text — for when the chat is already open on your phone">Copy text</button>
        <button class="btn-p lg" style="flex:1" id="tg-open" onclick="tgOpen()">Open in Telegram</button>
      </div>
    </div></div>`;
  box.onclick=()=>box.remove();
  document.body.appendChild(box);
  $('tg-body').oninput=tgCount;
  (uchwyt?$('tg-tpl'):$('tg-to')).focus();
  _tgSprawdzony={h:'',exists:null};
  tgCheck();
}
/* Uchwyt z ankiety bywa imieniem („CorneliusRogers"), a nie nazwą konta —
   Telegram odpowiadał wtedy „ten użytkownik nie istnieje" i nie było wiadomo,
   czy zawinił panel. Sprawdzamy od razu przy otwarciu okna i przy wpisywaniu;
   wynik zapamiętany, bo `tgOpen` nie może czekać na sieć (window.open po
   await blokują przeglądarki). */
let _tgSprawdzony={h:'',exists:null},_tgCheckT=null;
function tgCheckLater(){clearTimeout(_tgCheckT);_tgCheckT=setTimeout(tgCheck,500)}
async function tgCheck(){
  const el=$('tg-to-ok');if(!el)return;
  const h=tgHandle();
  if(!h){_tgSprawdzony={h:'',exists:null};el.innerHTML='';return}
  el.innerHTML='<span class="muted">Checking @'+esc(h)+' on Telegram…</span>';
  let r=null;try{r=await api('/api/admin/telegram/handle?h='+encodeURIComponent(h))}catch(e){}
  if(tgHandle()!==h)return;   // w międzyczasie wpisano coś innego
  _tgSprawdzony={h,exists:r?r.exists:null};
  if(!r||r.exists==null){el.innerHTML='';return}
  const tel=_tgCtx&&_tgCtx.phone;
  el.innerHTML=r.exists
    ?'<span class="up">&#10003; '+esc(r.name||('@'+h))+'</span>'
    :'<span class="down"><b>No Telegram account is called @'+esc(h)+'.</b></span> '
      +(tel?'“Open in Telegram” will open the chat by their phone number (+'+esc(tel)+') with the text typed in.'
           :'Ask them for their real handle, or use “Copy text”.');
}
/* W panelu zainstalowanym na telefonie (PWA) link https://t.me otwierał się
   w przeglądarce WEWNĄTRZ aplikacji: ta przekazywała go Telegramowi i zostawała
   pusta — po powrocie biały ekran. tg:// idzie prosto do aplikacji Telegram.
   W zwykłej przeglądarce zostaje t.me: na komputerze bez Telegrama tg:// nie
   zrobiłby nic, a t.me pokaże stronę z przyciskiem. */
const _tgPwa=()=>{try{return matchMedia('(display-mode: standalone)').matches||navigator.standalone===true}catch(e){return false}};
function tgLink(h,tel,text){
  /* Link po numerze TEŻ przyjmuje gotowy tekst (core.telegram.org/api/links:
     t.me/+<numer>?text= i tg://resolve?phone=<numer>&text=). Stary komentarz
     twierdził inaczej i czat po numerze otwierał się z pustym polem. */
  const t=text?encodeURIComponent(text):'';
  if(_tgPwa())return h?'tg://resolve?domain='+encodeURIComponent(h)+(t?'&text='+t:'')
                      :'tg://resolve?phone='+tel+(t?'&text='+t:'');
  return h?'https://t.me/'+encodeURIComponent(h)+(t?'?text='+t:''):'https://t.me/+'+tel+(t?'?text='+t:'');
}
/* „Message" w Leads: to samo okno w trybie leada; przelacznik na e-mail
   otwiera wspolne okno maila z ta sama zasada statusu (`mark: 'first'`). */
function openLeadMessage(id){
  const l=leadById(id);if(!l)return;
  return openTgComposer(l.id,{lead:l});
}
function leadMsgEmail(id){
  const l=leadById(id);if(!l)return;
  document.getElementById('tg-modal')?.remove();
  return openMailComposer({lead:l,mark:'first'});
}
function tgText(){return String($('tg-body').value||'').trim().replaceAll('{name}',(_tgCtx&&_tgCtx.name)||'there')}
function tgCount(){const n=tgText().length;$('tg-count').textContent=n?n+' characters':''}
/* Losowanie ujecia z pamiecia: „Another wording" nie wraca do zadnego z
   kilku ostatnio pokazanych, dopoki ma z czego wybierac. */
const _wordingHist={};
function pickWording(key,variants,current){
  const v=(variants||[]).filter(Boolean);if(!v.length)return '';
  const hist=_wordingHist[key]||(_wordingHist[key]=[]);
  let pool=v.filter(x=>x!==current&&!hist.includes(x));
  if(!pool.length)pool=v.filter(x=>x!==current);
  if(!pool.length)pool=v;
  /* „Another wording" ma zmieniac cala wiadomosc, nie jedno zdanie: losujemy
     tylko z ujec, ktore maja najwiecej zdan innych niz tekst na ekranie. */
  const zdania=t=>String(t||'').split(/(?<=[.!?])\s+|\n+/).map(s=>s.trim()).filter(Boolean);
  const teraz=new Set(zdania(current));
  if(teraz.size&&pool.length>3){
    const inne=x=>zdania(x).filter(s=>!teraz.has(s)).length;
    const best=Math.max(...pool.map(inne));
    const top=pool.filter(x=>inne(x)>=best-1);
    if(top.length)pool=top;
  }
  const pick=pool[Math.floor(Math.random()*pool.length)];
  hist.push(pick);while(hist.length>Math.min(6,Math.max(1,v.length-1)))hist.shift();
  return pick;
}
/* Szablony „dynamic: insights" biora tresc z serwera — liczby konta tego
   klienta (stan, transakcje, co dalej), nie nawiasy do reki. */
async function insightsFor(traderId){
  if(!traderId)return null;
  try{return await api('/api/admin/traders/'+traderId+'/insights')}
  catch(e){toast('Live numbers: '+e.message,'err');return null}
}
async function tgFill(){
  const t=(window._tgTpls||[]).find(x=>String(x.id)===$('tg-tpl').value);
  $('tg-shuffle').style.display='none';
  if(!t){tgCount();return}
  let v=t.variants&&t.variants.length?t.variants:[t.body];
  if(t.dynamic==='insights'){
    $('tg-body').value='Loading the live numbers…';
    const ins=await insightsFor(_tgCtx&&_tgCtx.traderId);
    if(!ins||!(ins.variants||[]).length){
      $('tg-body').value='';toast('No accounts on this client yet — nothing to report.','err',6000);tgCount();return;
    }
    v=ins.variants;t.variants=v;                       // „Another wording" losuje z tych samych
  }
  $('tg-body').value=pickWording('tg:'+t.id,v,'');
  $('tg-shuffle').style.display=v.length>1?'':'none';
  $('tg-name').value=t.builtin?t.name+' (copy)':t.name;
  tgCount();
}
function tgShuffle(){
  const t=(window._tgTpls||[]).find(x=>String(x.id)===$('tg-tpl').value);
  const v=(t&&t.variants)||[];if(v.length<2)return;
  $('tg-body').value=pickWording('tg:'+t.id,v,$('tg-body').value);
  tgCount();
}
function tgHandle(){
  const h=String($('tg-to').value||'').trim().replace(/^https?:\/\/t\.me\//i,'').replace(/^@/,'').replace(/[?#].*$/,'');
  return /^[A-Za-z][A-Za-z0-9_]{4,31}$/.test(h)?h:'';
}
async function tgLog(handle,text){
  const c=_tgCtx||{};
  const url=c.lead?'/api/admin/leads/'+c.lead.id+'/telegram-note'
    :c.trader?'/api/admin/traders/'+c.trader.id+'/telegram-note':null;
  if(!url)return null;
  try{return await api(url,{method:'POST',body:JSON.stringify({text,handle})})}
  catch(e){toast('Sent, but not logged: '+e.message,'err');return null}
}
async function tgCopy(){
  const text=tgText();if(!text){toast('Write the message first.','err');return}
  try{await navigator.clipboard.writeText(text);toast('Copied — paste it into the chat.')}
  catch(e){toast('Could not copy — select the text and copy it by hand.','err');return}
  const r=await tgLog(tgHandle(),text);
  if(r&&r.marked&&_tgCtx&&_tgCtx.lead){toast('Marked messaged.');if(VIEW==='leads')await VIEWS.leads()}
}
async function tgOpen(){
  const text=tgText();if(!text){toast('Write the message first.','err');$('tg-body').focus();return}
  let h=tgHandle();
  // Uchwyt, o którym już wiemy, że nie istnieje, nie jest otwierany — Telegram
  // i tak odpowie „użytkownik nie istnieje". Jest numer: idziemy po numerze.
  const zly=!!h&&_tgSprawdzony.h===h&&_tgSprawdzony.exists===false;
  const tel=(!h||zly)&&_tgCtx&&_tgCtx.phone;
  if(zly&&!tel){toast('@'+h+' is not a Telegram account — ask them for their real handle, or use “Copy text”.','err',8000);$('tg-to').focus();return}
  if(zly)h='';
  if(!h&&!tel){toast('Enter a valid Telegram handle (5–32 letters, digits or _).','err');$('tg-to').focus();return}
  /* Tekst jest w linku (text=), ale nie każda aplikacja go przyjmuje:
     Telegram na telefonie wpisuje go sam, Telegram na Macu otwiera pusty czat.
     Dlatego ZAWSZE także do schowka — i zapis startuje TERAZ, w chwili
     kliknięcia, przed otwarciem karty. Wcześniej szedł po window.open, kiedy
     panel tracił już fokus na rzecz nowej karty, a przeglądarka odmawia
     zapisu do schowka stronie bez fokusu — na komputerze schowek zostawał
     pusty. Bez await przed window.open: okno po asynchronicznej przerwie jest
     blokowane. PWA: przejście dopiero po zapisie, bo location.href zostawia
     stronę. */
  const url=tgLink(h,tel,text);
  const kopia=(navigator.clipboard?navigator.clipboard.writeText(text):Promise.reject()).then(()=>true,()=>false);
  if(_tgPwa()){await kopia;location.href=url}
  else window.open(url,'_blank','noopener');
  const skopiowane=await kopia;
  const r=await tgLog(h,text);
  document.getElementById('tg-modal')?.remove();
  const mac=/Mac|iPhone|iPad/.test(navigator.platform||navigator.userAgent||'');
  toast((h?'Chat opened with the text ready.':'Chat opened by phone number with the text ready.')
    +(skopiowane?` If the field is empty (Telegram on a computer ignores it), paste with ${mac?'⌘V':'Ctrl+V'} — it is copied.`:'')
    +(r&&r.marked?' Marked messaged.':''),'ok',skopiowane?9000:6000);
  if(VIEW==='clients')await VIEWS.clients();
  if(_tgCtx&&_tgCtx.lead){const id=_tgCtx.lead.id;
    if(VIEW==='leads')await VIEWS.leads();if(window._leadOpen&&window._leadOpen.id===id)openLead(id)}
}
async function tgSaveTpl(){
  const name=$('tg-name').value.trim(),body=$('tg-body').value.trim();
  if(!name){toast('Give the template a name.','err');$('tg-name').focus();return}
  if(!body){toast('Write the message first.','err');return}
  try{
    const t=await api('/api/admin/email-templates',{method:'POST',
      body:JSON.stringify({name,subject:'(telegram)',body,sender:'tg'})});
    window._tgTpls=(await api('/api/admin/email-templates')).filter(x=>x.sender==='tg');
    const s=$('tg-tpl');
    s.innerHTML='<option value="">— write your own —</option>'
      +window._tgTpls.map(x=>`<option value="${esc(String(x.id))}">${esc(x.name)}</option>`).join('');
    s.value=String(t.id);
    toast('Template saved.');
  }catch(e){toast('Not saved: '+e.message,'err')}
}
/* Podpowiedzi adresu: klienci z pamieci (lista Clients, jesli byla otwarta)
   plus leady z serwera od dwoch znakow. Datalist, nie wlasny dropdown — jedna
   linia i dziala na telefonie. */
let _mailToTimer=null;
async function mailToSuggest(q){
  q=(q||'').trim().toLowerCase();
  const dl=$('lm-to-list');if(!dl)return;
  const local=(window._clients||[]).filter(t=>fold(t.email).includes(fold(q))||fold(t.full_name).includes(fold(q))).slice(0,8)
    .map(t=>({email:t.email,label:(t.full_name||'')+' · client'}));
  const paint=list=>{dl.innerHTML=list.map(x=>`<option value="${esc(x.email)}">${esc(x.label)}</option>`).join('')};
  paint(local);
  clearTimeout(_mailToTimer);
  if(q.length<2)return;
  _mailToTimer=setTimeout(async()=>{
    try{
      const leads=await api('/api/admin/leads?q='+encodeURIComponent(q));
      const seen=new Set(local.map(x=>x.email.toLowerCase()));
      paint(local.concat(leads.filter(l=>!seen.has(String(l.email||'').toLowerCase())).slice(0,8)
        .map(l=>({email:l.email,label:(l.name||'')+' · lead'+(l.source?' · '+l.source:'')}))));
    }catch(e){}
  },250);
}
function paintMailTpls(sel){
  const s=$('lm-tpl');if(!s)return;
  const from=$('lm-from')?$('lm-from').value:'ptf';
  const all=window._mailTpls||[];
  const pasuje=t=>!t.sender||t.sender===from;
  const opt=t=>`<option value="${esc(String(t.id))}">${esc(t.name)}</option>`;
  const built=all.filter(t=>t.builtin&&pasuje(t)),saved=all.filter(t=>!t.builtin&&pasuje(t));
  s.innerHTML='<option value="">— start from scratch —</option>'
    +(built.length?`<optgroup label="Built-in · ${from==='fx'?'Forex Passing':'Pro Traders Funding'}">${built.map(opt).join('')}</optgroup>`:'')
    +(saved.length?`<optgroup label="Saved">${saved.map(opt).join('')}</optgroup>`:'');
  s.value=String(sel||'');
  if(s.value!==String(sel||''))s.value='';
  const cur=all.find(x=>String(x.id)===s.value);
  /* Nie atrybut `hidden`: reguła klasy .btn-o ustawia display i wygrywa z
     arkuszem przeglądarki, więc przycisk zostawał widoczny mimo atrybutu. */
  $('lm-del').style.display=cur&&!cur.builtin?'':'none';
}
/* Klient, ktorego liczby ma wziac szablon „insights": z karty (trader), z leada
   (jesli juz sie zarejestrowal) albo z wpisanego adresu dopasowanego do listy
   klientow, gdy byla otwarta. */
function mailTraderId(){
  const c=_mailCtx||{};
  if(c.trader)return c.trader.id;
  if(c.lead&&c.lead.trader_id)return c.lead.trader_id;
  const to=(c.email||($('lm-to')&&$('lm-to').value)||'').trim().toLowerCase();
  const t=(window._clients||[]).find(x=>String(x.email||'').toLowerCase()===to);
  return t?t.id:null;
}
async function fillMailTpl(){
  const t=(window._mailTpls||[]).find(x=>String(x.id)===$('lm-tpl').value);
  $('lm-del').style.display=t&&!t.builtin?'':'none';
  $('lm-shuffle').style.display='none';
  if(!t)return;
  /* Szablon z nadawca przestawia selektor — „Free account is ready" spod
     platformy to inna wiadomosc niz spod marki, przez ktora czlowiek sie zglosil. */
  if(t.sender&&$('lm-from').value!==t.sender){
    const o=[...$('lm-from').options].find(o=>o.value===t.sender);
    if(o&&!o.disabled){$('lm-from').value=t.sender;$('lm-sub').innerHTML=mailSubtitle();paintMailTpls(t.id)}
  }
  $('lm-subject').value=t.subject;$('lm-name').value=t.builtin?t.name+' (copy)':t.name;
  if(t.dynamic==='insights'){
    /* „Weekly update" z LICZBAMI tego klienta — serwer sklada tekst z metryk
       konta, ksiegi transakcji i wyplat. Bez klienta/kont nie ma czego wstawic. */
    const tid=mailTraderId();
    if(!tid){$('lm-body').value='';toast('Pick a client first — the update is built from their account numbers.','err',7000);return}
    $('lm-body').value='Loading the live numbers…';
    const ins=await insightsFor(tid);
    if(!ins||!(ins.mail_variants||[]).length){$('lm-body').value='';toast('No accounts on this client yet — nothing to report.','err',6000);return}
    t.variants=ins.mail_variants;
    $('lm-body').value=pickWording('mail:'+t.id,t.variants,'');
    $('lm-shuffle').style.display=t.variants.length>1?'':'none';
    return;
  }
  $('lm-body').value=t.body;
}
function mailShuffle(){
  const t=(window._mailTpls||[]).find(x=>String(x.id)===$('lm-tpl').value);
  const v=(t&&t.variants)||[];if(v.length<2)return;
  $('lm-body').value=pickWording('mail:'+t.id,v,$('lm-body').value);
}
async function saveMailTpl(){
  const name=$('lm-name').value.trim(),subject=$('lm-subject').value.trim(),
    body=$('lm-body').value.trim(),sender=$('lm-from').value;
  if(!name){toast('Give the template a name.','err');$('lm-name').focus();return}
  if(!subject||!body){toast('Subject and message are both required.','err');return}
  try{
    const t=await api('/api/admin/email-templates',{method:'POST',
      body:JSON.stringify({name,subject,body,sender})});
    window._mailTpls=await api('/api/admin/email-templates');
    paintMailTpls(t.id);
    toast('Template saved.');
  }catch(e){toast('Not saved: '+e.message,'err')}
}
async function delMailTpl(){
  const t=(window._mailTpls||[]).find(x=>String(x.id)===$('lm-tpl').value);
  if(!t||t.builtin)return;
  if(!await askConfirm({title:'Delete this template?',
    body:`<b>${esc(t.name)}</b> disappears for everyone using the panel. E-mails already sent stay in each lead's history.`,
    ok:'Delete',danger:true}))return;
  try{
    await api('/api/admin/email-templates/'+t.id,{method:'DELETE'});
    window._mailTpls=(window._mailTpls||[]).filter(x=>x.id!==t.id);
    paintMailTpls('');
    toast('Template deleted.');
  }catch(e){toast('Error: '+e.message,'err')}
}
async function sendComposedMail(){
  const c=_mailCtx||{};
  const to=(c.email||$('lm-to').value||'').trim();
  if(!to||!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(to)){toast('Enter a valid e-mail address.','err');$('lm-to').focus();return}
  const sender=$('lm-from').value;
  /* Imie: z karty (klient/lead), a przy wpisanym adresie — z listy klientow,
     jesli byla otwarta. Reszte domyka serwer (zna klienta i leada po mailu),
     wiec {name} zostaje w tekscie, gdy tu imienia nie ma. */
  const znany=!c.name&&(window._clients||[]).find(t=>String(t.email||'').toLowerCase()===to.toLowerCase());
  const who={name:c.name||(znany&&znany.full_name)||''};
  const fill=s=>who.name?mailFill(s,who):s;
  const subject=fill($('lm-subject').value.trim());
  const body=fill($('lm-body').value.trim());
  if(!subject||!body){toast('Subject and message are both required.','err');return}
  /* Szablon ma miejsca do uzupelnienia w nawiasach kwadratowych — mail z takim
     nawiasem to mail z widocznym rusztowaniem. Serwer odmawia tak samo. */
  const rusztowanie=(body+'\n'+subject).match(/\[[^\[\]\n]{4,}\]/);
  if(rusztowanie){toast('Fill in the bracketed part first: '+rusztowanie[0].slice(0,60),'err',8000);$('lm-body').focus();return}
  /* Wysylka jest nieodwracalna i (przy fx) wychodzi pod cudza marka, wiec
     klikajacy widzi CALY tekst po podmianie {name} i nadawce. */
  if(!await askConfirm({title:'Send this e-mail?',
    body:`Goes to <b>${esc(to)}</b> from <b>${esc(sender==='fx'?'Forex Passing':'the platform address')}</b>, subject <b>${esc(subject)}</b>:<br><br>`
      +`<span style="color:var(--txt);white-space:pre-wrap">${esc(body)}</span>`,
    ok:'Send',cancel:'Not yet'}))return;
  await busy($('lm-send'),'Sending…',async()=>{
    try{
      const id=c.trader?c.trader.id:(c.lead?c.lead.id:null);
      const th=c.thread||{};
      if(c.trader)await api('/api/admin/traders/'+id+'/email',{method:'POST',body:JSON.stringify({subject,body,sender,...th})});
      else if(c.lead)await api('/api/admin/leads/'+id+'/email-custom',{method:'POST',body:JSON.stringify({subject,body,sender,mark:c.mark||undefined,...th})});
      else await api('/api/admin/mail/send',{method:'POST',body:JSON.stringify({to,subject,body,sender,...th})});
      document.getElementById('mail-modal')?.remove();
      toast('E-mail sent.');
      if(c.lead){if(VIEW==='leads')await VIEWS.leads();if(window._leadOpen&&window._leadOpen.id===id)openLead(id)}
      if(VIEW==='mail')await VIEWS.mail();
    }catch(e){toast('Not sent: '+e.message,'err')}
  });
}
/* Stare nazwy, na wypadek wywolan z innych miejsc panelu. */
const sendCustomLeadMail=()=>sendComposedMail();
const sendClientMail=()=>sendComposedMail();
async function clientMailQuick(id,kind){
  const t=(window._clients||[]).find(x=>x.id===id);if(!t)return;
  const invite=kind==='invite';
  if(!await askConfirm({title:invite?'Send the portal invite?':'Send a password reset?',
    body:`Goes to <b>${esc(t.email)}</b> — a link to `
      +(invite?'set their portal password, valid for 7 days. Earlier links keep working until they expire or the password is set.'
             :'choose a new portal password, valid for 1 hour. The link never passes through this panel.'),
    ok:'Send',cancel:'Not now'}))return;
  try{
    await api('/api/admin/traders/'+id+(invite?'/portal-invite':'/password-reset'),{method:'POST'});
    toast(invite?'Invite sent — the link works for 7 days':'Reset e-mail sent — the link works for 1 hour');
    document.getElementById('mail-modal')?.remove();
  }catch(e){toast('Not sent: '+e.message,'err')}
}
/* Same shape the landing validates against. A handle that fails it ("gubi
   please") renders as plain text: a dead t.me link looks like contact and
   is not, and the desk should see the typo, not chase it. */
const TG_HANDLE_RE=/^@?[A-Za-z][A-Za-z0-9_]{4,31}$/;
function leadTgLink(l){
  const h=String(l.telegram||'').replace(/^@/,'');
  if(!h)return'';
  /* Sam podgląd profilu, bez księgowości: „napisz i oznacz jako messaged"
     mieszka na ikonie samolotu niżej. Klik w dane kontaktowe nie może po
     cichu zmieniać statusu leada ani przypisywać właściciela. */
  return TG_HANDLE_RE.test(h)
    ?`<a href="https://t.me/${esc(h)}" target="_blank" rel="noopener"
        title="Open the Telegram profile — the paper plane below writes to them">@${esc(h)}</a>`
    :`<span class="muted" title="Not a valid Telegram handle — ask for the right one">${esc(l.telegram)}</span>`;
}
/* Three icon actions (owner's spec): paper plane = write on Telegram by the
   HANDLE the lead left (prefilled opener); phone = Telegram chat looked up by
   the PHONE NUMBER (prefilled too; the opener also goes to the clipboard as a
   fallback); copy = just the opener. Each icon shows only when its target
   actually exists — a dead t.me link looks like contact and is not.
   Links come from `tgLink`: in the panel installed on a phone they are tg://
   straight into the Telegram app — https://t.me with target=_blank opened an
   in-app browser there that went blank after handing over to Telegram. */
const ICO_TG='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M22 2 11 13M22 2l-7 20-4-9-9-4z"/></svg>';
const ICO_PHONE='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1.9.3 1.8.6 2.6a2 2 0 0 1-.5 2.1L8 9.6a16 16 0 0 0 6 6l1.2-1.2a2 2 0 0 1 2.1-.5c.8.3 1.7.5 2.6.6a2 2 0 0 1 1.7 2z"/></svg>';
const ICO_COPY='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>';
const ICO_SMS='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M21 11.5a8.4 8.4 0 0 1-9 8.5 9.5 9.5 0 0 1-2.8-.4L3 21l1.4-4.2A8.4 8.4 0 0 1 12 3a8.4 8.4 0 0 1 9 8.5z"/></svg>';
const ICO_MAIL='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="2.5" y="4.5" width="19" height="15" rx="2"/><path d="m3 6 9 6.5L21 6"/></svg>';
const ICO_TPL='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/><path d="M8.5 10.5h7M8.5 13.5h4.5"/></svg>';
const ICO_PEN='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>';
/* Uchwyt z ankiety bywa imieniem („CorneliusRogers"), a nie kontem. Ikona
   samolotu otwierała wtedy martwy czat. Każdy widoczny uchwyt sprawdzamy raz
   w tle (ten sam endpoint co okno wiadomości) i przy „nie ma takiego konta"
   samolot znika — zostaje telefon, który otwiera czat po numerze. Wynik
   w pamięci strony i w sessionStorage, żeby przewijanie listy nie pytało
   t.me o to samo. */
const _tgStan=(()=>{try{return JSON.parse(sessionStorage.getItem('pf_tg_stan')||'{}')}catch(e){return{}}})();
let _tgStanT=null,_tgStanTrwa=false;
function tgSprawdzWidoczneLater(){clearTimeout(_tgStanT);_tgStanT=setTimeout(tgSprawdzWidoczne,300)}
async function tgSprawdzWidoczne(){
  if(_tgStanTrwa)return;_tgStanTrwa=true;
  try{
    const doSprawdzenia=[...new Set([...document.querySelectorAll('a[data-tg-h]')]
      .map(a=>a.dataset.tgH.toLowerCase()))].filter(h=>!(h in _tgStan)).slice(0,30);
    for(let i=0;i<doSprawdzenia.length;i+=4){
      await Promise.all(doSprawdzenia.slice(i,i+4).map(async h=>{
        try{const r=await api('/api/admin/telegram/handle?h='+encodeURIComponent(h));
          if(r&&r.exists!=null)_tgStan[h]=r.exists}catch(e){}
      }));
    }
    try{sessionStorage.setItem('pf_tg_stan',JSON.stringify(_tgStan))}catch(e){}
    document.querySelectorAll('a[data-tg-h]').forEach(a=>{
      if(_tgStan[a.dataset.tgH.toLowerCase()]===false)a.remove()});
  }finally{_tgStanTrwa=false}
}
function leadPhoneActs(l){
  const h=String(l.telegram||'').replace(/^@/,'');
  const handleOk=TG_HANDLE_RE.test(h)&&_tgStan[h.toLowerCase()]!==false;
  if(handleOk&&!(h.toLowerCase() in _tgStan))tgSprawdzWidoczneLater();
  const digits=String(l.phone||'').replace(/\D/g,'');
  const intl=String(l.phone||'').trim().startsWith('+')&&digits.length>=8;
  if(!handleOk&&!intl&&!l.sms_ready&&!l.mail_ready)return'';
  const opener=leadOpener(l);
  const cel=_tgPwa()?'':' target="_blank" rel="noopener"';
  return `<span class="lead-acts">${handleOk
    ?`<a class="act-btn" title="Write on Telegram to @${esc(h)} — opener prefilled"
        aria-label="Telegram by handle" data-tg-h="${esc(h)}" href="${esc(tgLink(h,'',opener))}"${cel}
        onclick="copyOpener(${l.id});markMessaged(${l.id})">${ICO_TG}</a>`:''}${intl
    ?`<a class="act-btn" title="Telegram chat by the phone number — opener prefilled"
        aria-label="Telegram by phone" href="${esc(tgLink('',digits,opener))}"${cel}
        onclick="copyOpener(${l.id});markMessaged(${l.id})">${ICO_PHONE}</a>`:''}${l.sms_ready
    ?`<button class="act-btn" type="button" aria-label="Send a text message"
        title="Text them the Telegram link — for people the Telegram side never reaches"
        onclick="sendLeadSms(${l.id})">${ICO_SMS}</button>`:''}${l.mail_ready
    ?`<button class="act-btn" type="button" aria-label="Send the e-mail"
        title="E-mail them the Telegram link — the only channel that always has somewhere to go"
        onclick="sendLeadEmail(${l.id})">${ICO_MAIL}</button>`:''}${l.email
    ?`<button class="act-btn" type="button" aria-label="Write an e-mail"
        title="Write your own e-mail — from Forex Passing or the platform, templates included"
        onclick="openLeadMail(${l.id})">${ICO_PEN}</button>`:''}
    <button class="act-btn" type="button" aria-label="Message with a template"
      title="Message with a template — Telegram or e-mail. Changes the status only on the first message to a lead nobody has taken."
      onclick="openLeadMessage(${l.id})">${ICO_TPL}</button>
    <button class="act-btn" type="button" title="Copy the opener"
      aria-label="Copy the opener" onclick="copyOpener(${l.id})">${ICO_COPY}</button></span>`;
}

/* Ten sam prefiks, po którym backend wybiera grupę na Telegramie
   (`telegram.lead_chat_id`) — free-* to inny koszt i inni ludzie do obsługi,
   więc jedno źródło prawdy decyduje i o czacie, i o zakładce. */
const isFreeLead=l=>String(l.source||'').toLowerCase().startsWith('free');
/* Konto rozdaje się z listy dopiero w zakładce Free — kliknięcie zakłada
   PRAWDZIWE konto MT5 i wysyła maila, więc nie ma prawa wisieć obok każdego
   płatnego leada. Gdy konto już jest, przycisk ustępuje miejsca stanowi:
   drugi grant i tak dostałby 409, ale klikać nie ma po co. */
function leadFreeBtn(l){
  return l.accounts>0
    ?'<span class="muted" style="font-size:var(--fs-cap)" title="A challenge account has already been opened for this e-mail">🎁 account opened</span>'
    :`<button class="btn-o sm" onclick="grantFreeAccount(${l.id})"
        title="Open the free $25K challenge for them — real account, credentials by e-mail">🎁 Free account</button>`;
}

/* Dwa realne pudla w szukajce: nazwisko z ogonkiem i numer przepisany z
   rozmowy. „Zielinski" ma znalezc „Zielinskiego", a „601 234 567" — zapisane
   „+48601234567". Fold zdejmuje ogonki po OBU stronach, telefon porownuje sie
   po samych cyfrach i od konca, bo kierunkowy bywa pominiety. */
/* NFD rozklada wylacznie litery bedace "baza + znak diakrytyczny". Te piec to
   osobne znaki alfabetu i przechodza przez fold nietkniete — bez mapy "Lukasz"
   nie znajduje "Łukasza". Polskie ł jest tu obowiazkowe, reszta wchodzi przy
   okazji, bo lista leadow jest miedzynarodowa. Zapis przez \\u..., bo te znaki
   sa tu jedynym nie-ASCII w KODZIE i normalizacja pliku zjadlaby je po cichu. */
const OSOBNE={'\u0142':'l','\u00f8':'o','\u00e6':'ae','\u00df':'ss','\u0131':'i'};
const fold=s=>String(s||'').normalize('NFD').replace(/[\u0300-\u036f]/g,'')
  .toLowerCase().replace(/[\u0142\u00f8\u00e6\u00df\u0131]/g,c=>OSOBNE[c]);
const digits=s=>String(s||'').replace(/\D/g,'');

/* Kampania w jednej linijce: skad i ktora. utm_medium, utm_content i
   identyfikator klikniecia zostaja w danych — sa w wyszukiwarce, ale nikt nie
   dzieli budzetu po slowie „paid", a kazde dodatkowe pole spycha kontakt nizej.
   Ruch bez oznaczenia daje pusty string, czyli nic sie nie rysuje: „brak
   kampanii" to normalny stan, nie brak danych. */
const campaignLabel=c=>[c&&c.utm_source,c&&c.utm_campaign].filter(Boolean).join(' / ');

function renderLeads(){
  const list=window._leads||[];
  const q=(window._leadQ||'').toLowerCase();
  /* Prog szesciu cyfr: krotszy fragment trafialby w polowe bazy i wyszukiwarka
     mowilaby „jest ich pieciu" zamiast pokazac tego jednego. */
  const qf=fold(q), qd=digits(q);
  const f=window._leadFilter||'all';
  /* Burned leads live ONLY behind the Trash chip — every other filter works on
     the living list, so a burned lead really is out of the way. */
  const kosz=list.filter(l=>l.status==='burned');
  const zywe=list.filter(l=>l.status!=='burned');
  const baza=f==='burned'?kosz:zywe;
  const rows=baza.filter(l=>
    (f==='all'||f==='burned'||(f==='bought'?(l.paid_usd>0||l.bought)
      :f==='due'?(l.next_due&&dueDays(l.next_due)<=0)
      :f==='mine'?l.owner===meMail()
      :f==='free'?(isFreeLead(l)||isFreeOrigin(l))
      :f==='unowned'?!l.owner
      :l.status===f))&&
    (!q||fold(l.email).includes(qf)||fold(l.name).includes(qf)
     ||fold(l.ref).includes(qf)||fold(l.note).includes(qf)
     /* Po wartosciach, nie po kluczach: szuka sie „sierpien" albo wklejonego
        fbclid, nigdy slowa „utm_campaign". */
     ||fold(Object.values(l.campaign||{}).join(' ')).includes(qf)
     ||fold('@'+String(l.telegram||'').replace(/^@/,'')).includes(qf)
     ||(qd.length>=6&&digits(l.phone).endsWith(qd))));
  /* Kolejność wpłynięcia, od najnowszego: świeży lead jest wart najwięcej i ma
     być pierwszy, bez wyprzedzania przez zaległe follow-upy — te wołają o
     siebie banerem i chipem „Due". */
  rows.sort((a,b)=>String(b.created_at||'').localeCompare(String(a.created_at||'')));
  /* Same rule as Orders: the numbers describe WHAT IS VISIBLE below them, so
     switching to "Rejected" cannot leave the full revenue sitting on top. */
  /* „Bought" = zapłacone zamówienie ALBO ręczny przełącznik (deal poza sklepem);
     przychód sumuje tylko realne zamówienia — ręczne oznaczenie nie niesie kwoty. */
  const bought=rows.filter(l=>l.paid_usd>0||l.bought);
  const revenue=bought.reduce((s,l)=>s+(l.paid_usd||0),0);
  const waiting=rows.filter(l=>l.status==='new').length;
  /* Counted over the WHOLE list, not the filtered rows: a follow-up that came
     due is the one thing that must not hide behind the filter you left on. */
  const due=zywe.filter(l=>l.next_due&&dueDays(l.next_due)<=0).length;
  /* Statusy i „Unclaimed" filtruje się rzadziej niż Due/Mine/Bought/Free —
     mieszkają w dolnym arkuszu pod jednym chipem, zamiast rozpychać toolbar do
     12 chipów. Kosz ma własny chip, więc w arkuszu statusów go nie ma. */
  const sheetActive=[...LEAD_STATUSES.filter(([k])=>k!=='burned'),['unowned','Unclaimed']]
    .find(([k])=>k===f);
  $('view').innerHTML=`
    ${due&&f!=='due'?`<button class="due-banner" onclick="window._leadFilter='due';renderLeads()">⏰ ${due} follow-up${due>1?'s':''} due — someone is waiting to hear back</button>`:''}
    <div class="toolbar lead-toolbar">
      ${searchBox('lead-q','_leadQ','renderLeads','Search name, email, phone or partner…')}
      <div class="tb-filters"><div class="seg">${[['all','All'],['due','Due'],['mine','Mine'],['free','Free'],['bought','Bought']]
        .map(([k,l])=>`<button class="${f===k?'on':''}"${k==='all'?' data-all="1"':''} onclick="window._leadFilter='${f===k?'all':k}';renderLeads()">${l}</button>`).join('')}
        <button class="${sheetActive?'on':''}" onclick="${sheetActive?`window._leadFilter='all';renderLeads()`:'openLeadStatusSheet()'}">${sheetActive?sheetActive[1]:'Status ▾'}</button>
        ${kosz.length?`<button class="${f==='burned'?'on':''}" title="Burned leads"
          onclick="window._leadFilter='${f==='burned'?'all':'burned'}';renderLeads()">🗑 ${kosz.length}</button>`:''}</div></div>
      ${tbAct('↓','CSV','exportLeads(this)','btn-o','Every lead, the trash included, as a spreadsheet')}
      ${tbAct('+','Add lead','openNewLead()','btn-p','Somebody who wrote to us without filling the form')}
    </div>
    ${rows.length?`<p class="lead-statline">${rows.length}${rows.length!==baza.length?` of ${baza.length}`:''} lead${rows.length===1&&rows.length===baza.length?'':'s'}${f==='burned'?' in the trash':''}${
        waiting?` · <span class="statlink" onclick="window._leadFilter='new';renderLeads()">${waiting} untouched</span>`:''} · ${bought.length} bought · $${fmt0(revenue)}</p>
    <div class="tbl-wrap tw-wide lead-wrap rtbl-wrap"><table class="tbl sortable lead-tbl rtbl" data-tkey="admin.leads.v3">
      <thead><tr><th>Date</th><th>Lead</th><th>Contact</th><th>Source</th>
        <th>Status</th><th>Bought</th><th>Note</th></tr></thead>
      <tbody>${rows.map(l=>`<tr class="clickable" onclick="if(event.target.closest('a,button,input,textarea,select'))return;openLead(${l.id})">
        <td class="muted rt-hide" data-l="Date" data-sort="${esc(l.created_at||'')}">${dstr(l.created_at)}</td>
        <td data-l="Lead" class="rt-main"><b>${esc(l.name||'—')}</b>${
          l.tier?`<span class="g-dot" title="${esc(l.tier)} ${l.score}&#10;${esc(leadAnswers(l.answers))}">${l.tier==='high'?'🔥':l.tier==='warm'?'🟡':'⚪️'}</span>`:''}
          <span class="lead-when">${dstr(l.created_at)}</span>
          ${l.owner?`<div style="font-size:var(--fs-cap)" title="Taken by">👤 ${esc(l.owner)}</div>`:''}
          ${l.applications>1?`<div class="muted" style="font-size:var(--fs-cap)" title="Filled the form more than once">↻ applied ${l.applications}×</div>`:''}
          ${l.outcome==='not_qualified'?`<div class="muted" style="font-size:var(--fs-cap)">${
            l.source==='safe'?'safe page lead — warm up':'failed the questionnaire'}</div>`:''}</td>
        <td data-l="Contact">${l.telegram?`<div>${leadTgLink(l)}</div>`:''}
          ${l.phone?`<div class="muted lead-ph"><a href="tel:${esc(l.phone)}">${esc(l.phone)}</a>${
            l.phone_iso?` ${esc(l.phone_iso)}`:''}</div>`:''}
          ${l.phone||l.telegram||l.mail_ready?`<div class="lead-act-row">${leadPhoneActs(l)}</div>`:''}</td>
        <td class="muted" data-l="Source">${esc(l.source||'—')}${
          isFreeLead(l)?' <span title="Free challenge funnel — no money changes hands">🆓</span>':''}${
          l.ref?`<div style="font-size:var(--fs-cap)">🤝 ref: ${esc(leadRef(l))}</div>`:''}${
          campaignLabel(l.campaign)?`<div style="font-size:var(--fs-cap)" title="${
            esc(Object.entries(l.campaign).map(([k,v])=>k+'='+v).join('\n'))
          }">ad: ${esc(campaignLabel(l.campaign))}</div>`:''}${
          f==='free'?`<div class="lead-act-row">${leadFreeBtn(l)}</div>`:''}</td>
        <td data-l="Status"><button type="button" class="status status-tap ${LEAD_STATUS_CLS[l.status]||'pending'}"
            aria-label="Change status" title="${l.lost_reason?esc(lostLabel(l.lost_reason)):'Change status'}"
            onclick="openLeadStatusFor(${l.id})"><span class="dot"></span>${esc(leadLabel(l.status))}</button>
          ${l.next_due?`<div class="due ${dueDays(l.next_due)<=0?'now':''}">⏰ ${dueLabel(l.next_due)}</div>`
            :l.owner&&(l.status==='messaged'||l.status==='replied')?'<div class="due now">no next step</div>'
            :l.contacted_at?`<div class="muted" style="font-size:var(--fs-cap)">${dstr(l.contacted_at)}</div>`:''}</td>
        <td class="num" data-l="Bought" data-sort="${l.paid_usd>0?l.paid_usd:l.bought?0.5:0}">${
          l.paid_usd>0?`<span class="status paid"><span class="dot"></span>$${fmt0(l.paid_usd)}</span>`
          :l.bought?'<span class="status paid"><span class="dot"></span>bought</span>'
          :'<span class="muted no-buy">—</span>'}</td>
        <td data-l="Note" class="muted lead-note" title="${esc(l.note||'')}">${esc((l.note||'').split('\n')[0])}</td></tr>`).join('')}
      </tbody></table></div>`
      :`<div class="empty"><h3>${list.length?'No leads match':'No leads yet'}</h3>
        <p>${list.length?'Try a different search or filter.':'Applications from the landing page land here.'}</p></div>`}`;
}

/* Filtr po statusie w dolnym arkuszu (ten sam #act-sheet co long-press):
   pięć statusów + „Unclaimed" rozpychało toolbar do jedenastu chipów, a
   filtruje się nimi rzadziej niż Due/Mine/Bought/Free. Wybrany wraca do
   toolbara jako chip z ✕ w miejscu „Status ▾". */
function openLeadStatusSheet(){
  if(document.getElementById('act-sheet'))return;
  const veil=document.createElement('div');veil.id='act-veil';veil.className='sheet-veil';
  veil.onclick=closeActSheet;
  const s=document.createElement('div');s.id='act-sheet';s.className='sheet';
  s.innerHTML=`<div class="sheet-grab"></div><div class="act-sheet-title">Filter by status</div>
    <div class="act-sheet-list">${[...LEAD_STATUSES.filter(([k])=>k!=='burned'),['unowned','Unclaimed — nobody took it']]
      .map(([k,lab])=>`<button class="btn-o" onclick="window._leadFilter='${k}';renderLeads();closeActSheet()">${lab}</button>`).join('')}</div>`;
  document.body.append(veil,s);
  requestAnimationFrame(()=>s.classList.add('open'));
}

/* Tap w pigułkę statusu na wierszu: arkusz zmiany statusu TEGO leada.
   Zmiana z listy była możliwa tylko przez szufladę albo long-press, którego
   nie widać — pigułka jest na wierzchu i sama zapowiada, co się stanie. */
function openLeadStatusFor(id){
  if(document.getElementById('act-sheet'))return;
  const l=(window._leads||[]).find(x=>x.id===id);
  if(!l)return;
  const veil=document.createElement('div');veil.id='act-veil';veil.className='sheet-veil';
  veil.onclick=closeActSheet;
  const s=document.createElement('div');s.id='act-sheet';s.className='sheet';
  s.innerHTML=`<div class="sheet-grab"></div>
    <div class="act-sheet-title">${esc(l.name||l.email||'Lead')} — status</div>
    <div class="act-sheet-list">${LEAD_STATUSES.map(([k,lab])=>
      `<button class="${l.status===k?'btn-p':k==='burned'?'btn-danger':'btn-o'}"
        onclick="setLeadStatus(${id},'${k}')">${k==='burned'?'🔥 Burned — to trash':lab}${l.status===k?' ✓':''}</button>`).join('')}</div>`;
  document.body.append(veil,s);
  requestAnimationFrame(()=>s.classList.add('open'));
}

/* Drugi krok po „Rejected"/„Burned". Status NIE jest jeszcze zapisany — idzie
   razem z powodem w jednym żądaniu, więc zamknięty arkusz zostawia leada tam,
   gdzie był: na roboczej liście. Ten kierunek jest celowy. Lead widoczny o jeden
   klik za dużo kosztuje klik; lead, który po cichu zjechał do kosza, kosztuje
   leada. Na Telegramie jest odwrotnie — tam status zapisuje pierwszy tap, bo
   ktoś odkłada telefon w połowie i to jego chcemy uratować. */
function askLostReason(id,status){
  const l=leadNow(id)||{};
  const tresc=`<div class="sheet-grab"></div>
    <div class="act-sheet-title">${esc(l.name||l.email||'Lead')} — why did we lose them?</div>
    <div class="act-sheet-list">${LOST_REASONS.map(([k,lab])=>
      `<button class="btn-o" onclick="setLeadStatus(${id},'${status}','${k}')">${lab}</button>`).join('')}</div>`;
  /* Przerysowanie OTWARTEGO arkusza zamiast drugiego obok: to ten sam wybór,
     krok dalej. `closeActSheet` sprząta swój dopiero po animacji, więc nowy
     i tak nie miałby się gdzie zmieścić. */
  const otwarty=document.getElementById('act-sheet');
  if(otwarty){otwarty.innerHTML=tresc;return}
  const veil=document.createElement('div');veil.id='act-veil';veil.className='sheet-veil';
  veil.onclick=closeActSheet;
  const s=document.createElement('div');s.id='act-sheet';s.className='sheet';
  s.innerHTML=tresc;
  document.body.append(veil,s);
  requestAnimationFrame(()=>s.classList.add('open'));
}

/* Szuflada jest świeższa od wiersza (przyszła z osobnego zapytania), ale przy
   deep-linku wiersza może nie być wcale, a przy widoku listy — szuflady. */
const leadNow=id=>(window._leadOpen&&window._leadOpen.id===id?window._leadOpen:null)
  ||(window._leads||[]).find(x=>x.id===id)||null;

/* Jeden zapis statusu dla listy i szuflady. Jak patchLead, ale bez otwierania
   szuflady — akcja z listy ma zostawić admina na liście. Szuflada odświeża się
   tylko, gdy akurat wisi na tym leadzie. */
async function setLeadStatus(id,status,reason){
  const row=(window._leads||[]).find(x=>x.id===id);
  const teraz=leadNow(id);
  /* Powodu nie pytamy drugi raz przy `rejected` ↔ `burned`: to dwa odcienie
     tej samej decyzji, a nie nowa. Arkusza tu NIE zamykamy — przerysowuje się
     na drugi krok. */
  if(reason===undefined&&LOST_STATUSES.includes(status)&&!(teraz&&teraz.lost_reason))
    return askLostReason(id,status);
  closeActSheet();
  if(teraz&&teraz.status===status&&reason===undefined)return;
  const patch=reason===undefined?{status}:{status,lost_reason:reason};
  try{
    await api('/api/admin/leads/'+id,{method:'POST',body:JSON.stringify(patch)});
    if(row){row.status=status;
      if(reason!==undefined)row.lost_reason=reason;
      /* Backend gasi przypomnienia przy spaleniu — bez tego lokalna lista
         pokazywalaby "⏰ in 7d" na leadzie lezacym w koszu az do refetchu. */
      if(status==='burned')row.next_due=null}
    if(VIEW==='leads')renderLeads();
    if(window._leadOpen&&window._leadOpen.id===id)await openLead(id);
    toast((status==='burned'?'Moved to trash':'Marked as '+leadLabel(status))
      +(reason===undefined?'':' — '+lostLabel(reason)));
  }catch(e){toast('Error: '+e.message,'err')}
}

/* Who is sitting at the panel = the signed-in admin account. Leads are owned
   by the ADMIN EMAIL ("bartek@s"), the same identity the Telegram buttons sign
   with once the account is paired (Settings → Notifications) — one name for
   one person everywhere, no prompt() and no per-browser nickname. */
const meMail=()=>(ME&&ME.email)||'';

/* One writer for the small per-lead fields. The drawer re-renders from the
   server afterwards on purpose: owner, grade and reminders read off each other
   (taking a lead changes which buttons make sense), and patching four spots by
   hand is how they drift apart. */
async function patchLead(id,patch,msg){
  try{
    await api('/api/admin/leads/'+id,{method:'POST',body:JSON.stringify(patch)});
    toast(msg);
    await openLead(id);      // re-reads the lead and syncs the row behind it
    renderLeads();
  }catch(e){toast('Error: '+e.message,'err')}
}

function claimLead(id){
  const who=meMail();
  if(!who){toast('Session expired — sign in again','err');return}
  patchLead(id,{owner:who},'Yours — write to them');
}

/* Kasowanie leada — przez to samo 5-sekundowe okno undo co certyfikaty,
   zamiast modala z pytaniem: wiersz znika od razu, DELETE idzie na serwer
   dopiero po odliczaniu, a „Undo" po prostu niczego nie wysyła. Wiersze
   testowe i pomyłki muszą znikać naprawdę: `leads.email` jest unikalny,
   a ukryty wiersz blokowałby adres. */
function deleteLead(id){
  const lista=(window._leads||[]).slice();
  const l=lista.find(x=>x.id===id)
    ||(window._leadOpen&&window._leadOpen.id===id?window._leadOpen:{});
  const kto=l.name||l.email||('#'+id);
  closeOver();
  window._leads=lista.filter(x=>x.id!==id);
  if(VIEW==='leads')renderLeads();
  const przywroc=()=>{window._leads=lista;if(VIEW==='leads')renderLeads()};
  withUndo(`Deleting lead ${kto}`,async()=>{
    try{
      /* keepalive jak w xdel: DELETE idzie 5 s po kliknieciu — zamkniecie
         karty w tym oknie nie moze zgubic zadania. */
      await api('/api/admin/leads/'+id,{method:'DELETE',keepalive:true});
    }catch(e){
      toast('Error: '+e.message,'err');
      przywroc();
    }
  },null,przywroc);
}

/* ---------- one lead: the history behind the row ----------
   The table answers "where does this lead stand"; this answers "how did it get
   there". The list cannot show it: one person is one row on purpose, so a second
   application overwrites the first and only the counter survives. Every write
   also lands in lead_events, and that is what gets read back here. */
const LEAD_STATUS_CLS={new:'pending',messaged:'pending',replied:'paid',
  no_reply:'failed',rejected:'failed',burned:'failed'};
const LEAD_EVENT_LBL={applied:'Applied',status:'Status',note:'Note',reminder:'Reminder',
  claim:'Owner',tier:'Grade',bought:'Bought',sms:'Text sent',email:'E-mail sent',
  granted:'Free account'};
/* Reminders are sent to US, never to the lead — the landing they applied through
   is a separate brand. The wording says who is being nudged. */
const LEAD_REMINDER_LBL={no_contact:'Nobody wrote to them yet',bought:'Bought — stop treating as a lead',
  stalled:'Conversation led nowhere',ref_bought:'Referral bought — matching account due to the partner',
  ref_payout:'Referral\'s 1st payout — Instant matching account due now'};
/* Czyj link: imie partnera, gdy baza partnera je oddala, inaczej sam slug. */
const leadRef=l=>l.ref_partner?`${l.ref_partner.split(' · ')[0]} (${l.ref})`:l.ref;

function leadEventDetail(e){
  if(e.kind==='reminder')return LEAD_REMINDER_LBL[e.detail]||e.detail.replace(/^planned: /,'');
  /* Kind 'status' niesie dwie rzeczy: przejście „new → rejected" i powód
     „lost: price". Kody idą do bazy po angielsku i tak samo wyglądają w CSV —
     historia ma pokazać to, co widać na przyciskach. */
  if(e.kind==='status'&&e.detail.startsWith('lost: '))
    return 'Lost — '+lostLabel(e.detail.slice(6));
  if(e.kind==='status')return e.detail.split('→').map(s=>leadLabel(s.trim())).join(' → ');
  return e.detail;
}

/* Whole days, not hours: a reminder set for Friday is "in 2 days" all Wednesday
   long, and "3 hours overdue" is not a thing anyone acts on differently. */
const dueDays=iso=>{const a=dutc(iso),b=new Date();
  a.setHours(0,0,0,0);b.setHours(0,0,0,0);return Math.round((a-b)/86400000)};
const dueLabel=iso=>{const d=dueDays(iso);
  return d<0?`${-d}d overdue`:d===0?'due today':d===1?'tomorrow':`in ${d}d`};

/* Ready-made follow-ups. These are the messages that actually get sent after a
   first exchange — the point is that scheduling one costs a single click,
   because a reminder nobody sets is a lead nobody writes back to.
   [label, days from now, repeat every N days (0 = once), what to do] */
const REMINDER_PRESETS=[
  ['No reply',2,0,'Write again — a different time of day than last time.'],
  ['Asked to wait',1,0,'Asked us to write later — at the time you agreed on.'],
  ['Thinking about it',5,0,'Wanted to think it over. Ask what is still open.'],
  ['Too expensive',7,0,'Hesitated on price — bring up the smaller account or the current promo.'],
  ['No money yet',14,0,'Had no funds at the time. Ask whether anything changed.'],
  ['Promised to pay',1,0,'Said they would pay — check whether the order actually came through.'],
  ['Not right now',30,0,'Said not right now. Check whether they are still trading and on what.'],
  ['Bought — weekly',7,7,'Account update: how the challenge is going, whether the rules are clear, how far from the loss limit.'],
];

/* Where this lead stands, in the order the work happens: who has it, how far the
   conversation got, how good they turned out to be. All three are moderation,
   not data from the landing page — several people work the same Telegram
   channel, so these are the things that have to be fixable from here as well as
   from the channel buttons. */
function leadModCard(l){
  const grades=[['high','🔥 High'],['warm','🟡 Warm'],['cold','⚪️ Cold']];
  const ja=meMail();
  return `<div class="lead-card sec-card">
    <div class="mod-row">
      <div><div class="lbl">Handled by</div>
        <div class="mod-who">${l.owner?esc(l.owner):'<span class="muted">nobody took it yet</span>'}</div></div>
      <div class="mod-btns">${l.owner
        ?`${l.owner===ja?'':`<button class="btn-p" onclick="claimLead(${l.id})">Take over</button>`}
          <button class="btn-o" onclick="patchLead(${l.id},{owner:''},'Released — back in the pool')">Release</button>`
        :`<button class="btn-p" onclick="claimLead(${l.id})">Take it</button>`}</div>
    </div>
    <div class="mod-row">
      <div><div class="lbl">Where it stands</div>
        <div class="muted" style="font-size:11.5px">we wrote → they answered → it went quiet, or they are out</div></div>
      <div class="seg wrap">${LEAD_STATUSES.map(([k,lab])=>
        `<button class="${l.status===k?'on':''}" onclick="setLeadStatus(${l.id},'${k}')">${lab}</button>`).join('')}</div>
    </div>
    ${l.lost_reason?`<div class="mod-row">
      <div><div class="lbl">Why we lost them</div>
        <div class="muted" style="font-size:11.5px">the one thing a report can answer with "why"</div></div>
      <div class="seg wrap">${LOST_REASONS.map(([k,lab])=>
        `<button class="${l.lost_reason===k?'on':''}" onclick="patchLead(${l.id},{lost_reason:'${k}'},'Reason: ${k}')">${lab}</button>`).join('')}</div>
    </div>`:''}
    <div class="mod-row">
      <div><div class="lbl">Grade</div>
        <div class="muted" style="font-size:11.5px">scored from the form — correct it once you have talked</div></div>
      <div class="seg wrap">${grades.map(([k,lab])=>
        `<button class="${l.tier===k?'on':''}" onclick="patchLead(${l.id},{tier:'${k}'},'Grade set to ${k}')">${lab}</button>`).join('')}</div>
    </div>
    ${l.paid_usd>0?'':`<div class="mod-row">
      <div><div class="lbl">Bought</div>
        <div class="muted" style="font-size:11.5px">deal closed outside the store — a paid order counts itself</div></div>
      <div class="mod-btns"><button class="btn-o" onclick="patchLead(${l.id},{bought:${!l.bought}},'${
        l.bought?'Unmarked':'Marked as bought'}')">${l.bought?'Bought ✓ — unmark':'Mark as bought'}</button></div>
    </div>`}
  </div>`;
}

/* Closing the sale, from the same screen as the conversation. The Orders tab
   cannot do this one: it picks a customer from the list of accounts, and a lead
   has none until somebody pays. */
function leadSellCard(l){
  return `<div class="lead-card sec-card">
    <div class="mod-row">
      <div><div class="lbl">Sell a challenge</div>
        <div class="muted" style="font-size:11.5px">Opens an unpaid order and copies a card payment link to send them.</div></div>
      <button class="btn-p" onclick="sellToLead()">Payment link</button>
    </div>
  </div>`;
}
function sellToLead(){
  const l=window._leadOpen;
  if(!l)return;
  openManualOrder(null,{id:l.id,email:l.email,name:l.name});
}

/* Druga strona tej samej szuflady: leadowi z free nic się nie sprzedaje, tylko
   wydaje obiecane konto. Warunku nie sprawdza panel — obietnica z landingu bywa
   rozliczana ręcznie w rozmowie, więc decyzję podejmuje człowiek, a ekran tylko
   pilnuje, żeby wiedział, co klika. */
function leadFreeCard(l){
  if(!isFreeLead(l))return'';
  const jest=l.accounts>0;
  return `<div class="lead-card sec-card">
    <div class="mod-row">
      <div><div class="lbl">Free challenge</div>
        <div class="muted" style="font-size:11.5px">${jest
          ?'They already have a challenge account on this e-mail — nothing left to hand out here.'
          :'Opens a real 2-step $25K account and e-mails the login with a link to set the password.'}</div></div>
      ${jest?'<span class="status paid"><span class="dot"></span>account opened</span>'
        :`<button class="btn-p" onclick="grantFreeAccount(${l.id})">🎁 Free account</button>`}
    </div>
  </div>`;
}
/* Nie ma cofnięcia: za oknem potwierdzenia jedzie konto MT5 z puli i mail do
   klienta. Dlatego pytanie mówi wprost, na jaki adres to leci. */
async function grantFreeAccount(id){
  const l=(window._leads||[]).find(x=>x.id===id)
    ||(window._leadOpen&&window._leadOpen.id===id?window._leadOpen:{});
  if(!await askConfirm({title:'Open the free $25K account?',
    body:`<b>${esc(l.email||'')}</b> gets a real 2-step $25K challenge account and an `
      +`e-mail with the login and a “set your password” link. This is the same thing `
      +`a paid order does — there is no undo from here.`,ok:'Open the account'}))return;
  try{
    const r=await api('/api/admin/leads/'+id+'/free-account',{method:'POST'});
    toast(r.login?`Account ${r.login} is live — credentials e-mailed.`:'Account opened.');
    if(VIEW==='leads')await VIEWS.leads();
    openLead(id);
  }catch(e){toast('Not opened: '+e.message,'err')}
}

/* Konto założone ZA klienta nie ma hasła znanego komukolwiek — pierwszy link
   „ustaw hasło" jedzie w mailu z poświadczeniami, ale żyje 7 dni. Ta karta to
   druga szansa: świeży link bez przepychania klienta przez „forgot password".
   „Copy link" jest tu nie dla wygody, tylko na wypadek, gdy MAIL jest
   problemem (spam, literówka w adresie, cicha awaria SMTP) — wtedy link
   idzie klientowi na Telegramie z ręki. Karta znika, gdy klient hasło
   ustawi — wtedy panel nie ma tu nic do roboty. */
function inviteRow(tid,ctx){
  return `<div class="mod-row">
      <div><div class="lbl">Portal access</div>
        <div class="muted" style="font-size:11.5px">We opened this account for them and no password has been set yet. Send a fresh “set your password” link (valid 7 days) — or copy it and deliver it yourself when e-mail is the problem.</div></div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end">
        <button class="btn-o" onclick="copyPortalInvite(${tid})"
          title="Generates the link without sending anything — paste it to the client on Telegram or SMS">Copy link</button>
        <button class="btn-p" onclick="sendPortalInvite(${tid},'${ctx}')">Send invite</button>
      </div>
    </div>`;
}
/* Przy stanie innym niz „awaiting" zaproszenia nie wygenerujemy — serwer nie da
   wejsciowki na konto z zywym haslem (`portal-invite` odmawia) i slusznie. Ale pusta
   szuflada kazala dzialowi zgadywac, czemu przycisku nie ma, wiec kazdy stan
   mowi tu o sobie. Dla „password" zostaje droga bezpieczna: reset idzie
   WYLACZNIE na adres klienta, panel linku nie oglada. */
function leadInviteCard(l){
  if(!l.trader_id)return'';
  const st=l.portal_state||(l.must_set_password?'awaiting':'password');
  if(st==='awaiting')return`<div class="lead-card sec-card">${inviteRow(l.trader_id,'lead')}</div>`;
  const opis=st==='google'
    ?'Signs in with Google — no portal password needed.'
    :'Portal password already set. If they cannot get in, send them a reset link.';
  return `<div class="lead-card sec-card"><div class="mod-row">
      <div><div class="lbl">Portal access</div>
        <div class="muted" style="font-size:11.5px">${opis}</div></div>
      ${st==='google'?'':`<div style="display:flex;justify-content:flex-end">
        <button class="btn-o" onclick="sendLeadReset()">Send reset e-mail</button></div>`}
    </div></div>`;
}
async function sendLeadReset(){
  const l=window._leadOpen;if(!l)return;
  if(!await askConfirm({title:'Send a password reset?',
    body:`Goes to <b>${esc(l.email)}</b> — a link to choose a new portal password, `
      +`valid for 1 hour. The link never passes through this panel.`,
    ok:'Send',cancel:'Not now'}))return;
  try{await api('/api/auth/forgot',{method:'POST',body:JSON.stringify({email:l.email})})}
  catch(e){toast('Not sent: '+e.message,'err');return}
  toast('Reset e-mail sent — the link works for 1 hour');
}
async function sendPortalInvite(tid,ctx){
  const email=ctx==='lead'&&window._leadOpen?window._leadOpen.email
    :(window._oAcc&&window._oAcc.trader_email)||'';
  if(!await askConfirm({title:'Send the portal invite?',
    body:`Goes to <b>${esc(email)}</b> — a link to set their portal password, `
      +`valid for 7 days. Earlier links keep working until they expire or the `
      +`password is set.`,
    ok:'Send',cancel:'Not now'}))return;
  try{await api('/api/admin/traders/'+tid+'/portal-invite',{method:'POST'})}
  catch(e){toast('Not sent: '+e.message,'err');return}
  toast('Invite sent — the link works for 7 days');
  if(ctx==='lead'&&window._leadOpen)openLead(window._leadOpen.id);
}
async function copyPortalInvite(tid){
  let d;
  try{d=await api('/api/admin/traders/'+tid+'/portal-invite?send=false',{method:'POST'})}
  catch(e){toast('Error: '+e.message,'err');return}
  try{await navigator.clipboard.writeText(d.setup_url);
    toast('Link copied — valid 7 days, works once')}
  catch(e){
    /* iOS poza gestem albo http: schowek odmawia — link ma być widoczny,
       skoro już powstał i został odnotowany w historii leada. */
    await askConfirm({title:'Copy this link',body:`<span class="mono" style="word-break:break-all;font-size:12px">${esc(d.setup_url)}</span>`,ok:'Done'});
  }
}

/* Osobna karta na dole, nie przycisk obok „Release": to jedyna operacja w tej
   zakładce, której nie da się cofnąć, i ma być trudniej ją kliknąć przez pomyłkę
   niż zmienić status. */
function leadDangerCard(l){
  return `<div class="lead-card sec-card danger-zone">
    <div class="mod-row">
      <div><div class="lbl">Delete</div>
        <div class="muted" style="font-size:11.5px">For test entries and duplicates. History, follow-ups and the channel card go with it — you get 5 seconds to undo.</div></div>
      <button class="btn-danger" onclick="deleteLead(${l.id})">Delete lead</button>
    </div>
  </div>`;
}

/* Scheduling a call back. Everything here goes to OUR Telegram desk on the day
   it is due — the lead never hears from this panel, because the landing they
   applied through is a separate brand. */
function leadReminderCard(l){
  const rem=l.reminders||[];
  const open=rem.filter(r=>r.active),closed=rem.filter(r=>!r.active);
  return `<div class="lead-card sec-card">
    <h4>Follow-up</h4>
    ${open.length?`<div class="rem-list">${open.map(r=>`
      <div class="rem ${dueDays(r.due_at)<=0?'now':''}">
        <div class="rem-txt"><div>${esc(r.text)}</div>
          <div class="muted">${dueLabel(r.due_at)}${r.repeat_days?` · repeats every ${r.repeat_days}d`:''}${
            r.sent_count?` · sent ${r.sent_count}×`:''}${r.created_by==='cron'?' · automatic':''}</div></div>
        ${XBTN(`cancelLeadReminder(${l.id},${r.id})`,'Done — dismiss this follow-up')}
      </div>`).join('')}</div>`:'<p class="muted" style="font-size:12.5px">Nothing scheduled.</p>'}
    <div class="chip-row rem-presets">${REMINDER_PRESETS.map(([lab,days,,text],i)=>
      `<button class="chip preset" title="${esc(text)} — in ${days}d"
        onclick="schedulePreset(${l.id},${i})">${lab} · ${days}d</button>`).join('')}</div>
    <input id="rem-text" class="inp sm" placeholder="Or in your own words…">
    <div class="rem-when">
      <label>in <input id="rem-days" class="inp sm" type="number" min="0" max="365" value="3"> days</label>
      <label title="Keeps nudging on the same cycle until you cancel it">
        <input id="rem-rep" type="checkbox"> and keep repeating</label>
      <button class="btn-p" onclick="addLeadReminder(${l.id})">Schedule</button>
    </div>
    ${closed.length?`<details style="margin-top:10px"><summary class="muted" style="font-size:12px;cursor:pointer">${closed.length} closed</summary>
      ${closed.map(r=>`<div class="rem off"><div class="rem-txt"><div>${esc(r.text)}</div>
        <div class="muted">${r.sent_count?`sent ${r.sent_count}×`:'never sent'}${r.last_sent_at?` · last ${dstr(r.last_sent_at)}`:''}</div>
      </div></div>`).join('')}</details>`:''}
  </div>`;
}

/* Chip presetu od razu planuje: jeden dotyk zamiast „wypełnij → przewiń →
   Schedule". POST zwraca id, więc Undo kasuje przez istniejący endpoint
   cancel. Własny tekst i nietypowy termin dalej idą przez formularz niżej. */
async function schedulePreset(id,i){
  const [lab,days,rep,text]=REMINDER_PRESETS[i];
  try{
    const r=await api(`/api/admin/leads/${id}/reminders`,
      {method:'POST',body:JSON.stringify({text,due_in_days:days,repeat_days:rep>0?rep:null})});
    await openLead(id);renderLeads();
    undoToast(`${lab} — in ${days}d${rep>0?`, repeats every ${rep}d`:''}.`,async()=>{
      await api(`/api/admin/leads/${id}/reminders/${r.id}/cancel`,{method:'POST'});
      await openLead(id);renderLeads();
    });
  }catch(e){toast('Error: '+e.message,'err')}
}

async function addLeadReminder(id){
  const text=($('rem-text').value||'').trim();
  const days=parseInt($('rem-days').value,10);
  if(!text){toast('Write what needs doing','err');return}
  if(!(days>=0)){toast('Set how many days from now','err');return}
  /* One number does both jobs: "in 7 days" that repeats means every 7 days.
     A second field for the cycle length was one more thing to get wrong. */
  const repeat=$('rem-rep').checked?days||1:null;
  try{
    await api(`/api/admin/leads/${id}/reminders`,
      {method:'POST',body:JSON.stringify({text,due_in_days:days,repeat_days:repeat})});
    toast(repeat?`Scheduled — repeats every ${repeat}d`:'Reminder scheduled');
    await openLead(id);renderLeads();
  }catch(e){toast('Error: '+e.message,'err')}
}

async function cancelLeadReminder(id,rid){
  try{
    await api(`/api/admin/leads/${id}/reminders/${rid}/cancel`,{method:'POST'});
    await openLead(id);renderLeads();
    /* Ten sam wzorzec co przy planowaniu presetem: cancel nie kasuje wiersza,
       wiec Undo po prostu zapala go z powrotem — z licznikiem i terminem. */
    undoToast('Reminder dismissed.',async()=>{
      await api(`/api/admin/leads/${id}/reminders/${rid}/reactivate`,{method:'POST'});
      await openLead(id);renderLeads();
    });
  }catch(e){toast('Error: '+e.message,'err')}
}

/* Pobranie idzie przez fetch, nie przez zwykły <a href>: autoryzacja panelu
   siedzi w nagłówku, a link nie ma jak go donieść — dostałby 403. Nazwę pliku
   podaje serwer, więc data w nazwie jest warszawska tak samo jak daty w środku. */
/* Pobranie pliku spod trasy ADMINA. Zwykły <a href> tu nie wystarczy: panel
   autoryzuje się nagłówkiem, którego link nie poniesie — stąd fetch + blob. */
async function sciagnij(sciezka,btn,domyslna,komunikat){
  const napis=btn.textContent;
  btn.disabled=true;btn.textContent='…';
  try{
    const r=await fetch(sciezka,{headers:adminH()});
    if(!r.ok){
      /* Serwer tłumaczy odmowę zdaniem (np. brakująca biblioteka na hostingu).
         Samo „HTTP 503" kazałoby szukać błędu w danych. */
      let opis='HTTP '+r.status;
      try{opis=(await r.json()).detail||opis}catch(e){}
      throw new Error(opis);
    }
    const zNaglowka=(r.headers.get('content-disposition')||'').match(/filename="([^"]+)"/);
    const a=document.createElement('a');
    a.href=URL.createObjectURL(await r.blob());
    a.download=zNaglowka?zNaglowka[1]:domyslna;
    document.body.append(a);a.click();a.remove();
    /* Zwolnienie adresu od razu po click() potrafi uciąć pobieranie, które
       jeszcze się nie zaczęło — stąd odroczenie zamiast revoke w tej samej
       linijce. */
    setTimeout(()=>URL.revokeObjectURL(a.href),10000);
    const ile=r.headers.get('x-accounts-exported');
    toast(komunikat?(ile?komunikat.replace('{n}',ile):komunikat):'Exported.','ok',7000);
  }catch(e){toast('Export failed: '+e.message,'err',9000)}
  finally{btn.disabled=false;btn.textContent=napis}
}
async function exportLeads(btn){
  return sciagnij('/api/admin/leads.csv',btn,'leads.csv');
}
/* Wyciąg ze WSZYSTKICH prowadzonych rachunków w jednym skoroszycie. Darmowe
   rejestracje są poza zakresem — nie prowadzimy ich tak jak płatnych. */
async function exportStatements(btn){
  return sciagnij('/api/admin/statements.xlsx',btn,'account-statements.xlsx',
    'Exported {n} accounts — trades, daily summary, equity curve, payouts and breaches.');
}

/* Leada wpisanego z ręki nie da się dziś dodać nigdzie indziej: kto napisał na
   Telegramie prosto z reklamy, nie ma ani konta, ani wiersza w tabeli leadów. */
function openNewLead(){
  document.getElementById('lead-modal')?.remove();
  const box=document.createElement('div');
  box.id='lead-modal';box.className='modal-wrap';
  box.innerHTML=`<div class="modal" onclick="event.stopPropagation()">
    <div class="modal-head"><h3>Add lead</h3>
      <button class="icon-btn" aria-label="Close" onclick="document.getElementById('lead-modal').remove()">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div>
    <p class="muted" style="font-size:12.5px;margin-bottom:14px">For somebody who reached us without the form — a reply to an ad, a message on Telegram.
      They land in the same list as everyone else, with history, reminders and the card on the channel.</p>
    <div class="stack">
      <div><label class="muted" style="font-size:12px">E-mail</label>
        <input id="nl-email" class="inp" type="email" inputmode="email" autocapitalize="off"
          spellcheck="false" placeholder="name@example.com"></div>
      <div><label class="muted" style="font-size:12px">Full name</label>
        <input id="nl-name" class="inp" placeholder="Optional"></div>
      <div><label class="muted" style="font-size:12px">Phone</label>
        <input id="nl-phone" class="inp" type="tel" inputmode="tel" placeholder="+48 601 234 567"></div>
      <div><label class="muted" style="font-size:12px">Telegram</label>
        <input id="nl-telegram" class="inp" autocapitalize="off" spellcheck="false" placeholder="@handle"></div>
      <div><label class="muted" style="font-size:12px">Country</label>
        <input id="nl-country" class="inp" placeholder="Optional"></div>
      <div><label class="muted" style="font-size:12px">First note</label>
        <textarea id="nl-note" class="inp" rows="3" placeholder="What they wrote, what they want"></textarea></div>
      <button class="btn-p lg" style="width:100%" id="nl-go" onclick="submitNewLead()">Add lead</button>
      <p class="hint">Marked as <b>manual</b>, so the landing page conversion keeps counting only the people it actually brought in.</p>
    </div></div>`;
  box.onclick=()=>box.remove();
  document.body.appendChild(box);
  $('nl-email').focus();
}

async function submitNewLead(){
  const email=$('nl-email').value.trim();
  if(!email){toast('E-mail is required.','err');$('nl-email').focus();return}
  const btn=$('nl-go');btn.disabled=true;
  try{
    const r=await api('/api/admin/leads',{method:'POST',body:JSON.stringify({
      email,name:$('nl-name').value.trim(),phone:$('nl-phone').value.trim(),
      telegram:$('nl-telegram').value.trim(),country:$('nl-country').value.trim(),
      note:$('nl-note').value.trim()})});
    document.getElementById('lead-modal')?.remove();
    /* Ten mail już jest — otwieramy tamtą kartę zamiast udawać, że dodaliśmy
       nowego. Kto go prowadzi, jest tu najważniejsze: bez tego dwie osoby piszą
       do tego samego człowieka. */
    if(r.existing)toast(r.owner?`Already in the list — ${r.owner} is on it.`
      :'Already in the list, nobody took it yet.','warn',7000);
    else toast('Lead added.');
    await VIEWS.leads();
    openLead(r.id);
  }catch(e){toast('Error: '+e.message,'err');btn.disabled=false}
}

/* Notatka to jedyne pole ze streszczeniem ROZMOWY — nie da sie jej odtworzyc
   z niczego innego w bazie. Zapis szedl na `onchange`, wiec wygasla sesja,
   brak zasiegu albo przypadkowe zamkniecie szuflady kasowaly ja bez sladu;
   pasek offline sam przyznaje, ze zmiany przepadna. Kopia lezy lokalnie od
   pierwszego znaku i znika DOPIERO, gdy serwer potwierdzi zapis.

   Safari w trybie prywatnym rzuca z `localStorage` — wtedy pole ma zachowac
   sie jak dotad, a nie zabrac ze soba zapisu notatki.

   Deklaracje funkcji, nie obiekt w `const`: `oninput` w atrybucie siega po
   nazwe do obiektu globalnego, a `const` na nim nie laduje. */
function noteKey(id){return 'leadnote:'+id}
function draftNote(id,v){try{localStorage.setItem(noteKey(id),v)}catch(e){}}
function dropNote(id){try{localStorage.removeItem(noteKey(id))}catch(e){}}
function noteText(l){
  try{const v=localStorage.getItem(noteKey(l.id));return v===null?(l.note||''):v}
  catch(e){return l.note||''}
}

/* Osobno od `patchLead`, bo tamten zjada blad w swoim `catch` i wolajacy nie
   odrozni zapisanego od przepadnietego — a od tego zalezy, czy wolno skasowac
   kopie. Czyscimy PRZED `openLead`, inaczej przerysowana szuflada wczytalaby
   wlasny nieaktualny draft z powrotem. */
async function saveLeadNote(id,val){
  try{
    await api('/api/admin/leads/'+id,
      {method:'POST',body:JSON.stringify({note:val.trim()})});
    dropNote(id);
    toast('Note saved');
    await openLead(id);
    renderLeads();
  }catch(e){toast('Not saved, the text is kept here: '+e.message,'err',7000)}
}

async function openLead(id){
  let l;
  try{l=await api('/api/admin/leads/'+id)}
  catch(e){toast('Error: '+e.message,'err');return}
  /* The detail call is the freshest thing we have, so the row behind the drawer
     is patched from it. Otherwise scheduling a reminder here leaves the table
     still saying the lead has nothing due. */
  const row=(window._leads||[]).find(x=>x.id===id);
  if(row)Object.assign(row,{owner:l.owner,tier:l.tier,status:l.status,note:l.note,
    lost_reason:l.lost_reason,next_due:l.next_due,contacted_at:l.contacted_at});
  /* copyOpener sięga tu, gdy wiersza nie ma w liście (deep-link z pusha,
     zanim tabela się dociągnie). Przyciski w szufladzie czytają leada stąd
     z drugiego powodu: mail i nazwisko podane przez inline onclick trzeba by
     wcisnąć w atrybut HTML, a nazwiska bywają z apostrofem. */
  window._leadOpen=l;
  const ev=l.events||[],ords=l.orders||[];
  /* Wejście z bannera „follow-ups due" ma od razu pokazywać CO jest do
     zrobienia — bez przewijania do karty Follow-up w połowie szuflady. */
  const zalegle=(l.reminders||[]).filter(r=>r.active&&dueDays(r.due_at)<=0);
  openOver(l.name||l.email,`
    ${zalegle.length?`<div class="due-banner" style="cursor:default">⏰ ${dueLabel(zalegle[0].due_at)} — ${esc(zalegle[0].text)}</div>`:''}
    <div class="chip-row">
      <span class="status ${LEAD_STATUS_CLS[l.status]||'pending'}"><span class="dot"></span>${esc(leadLabel(l.status))}</span>
      ${l.lost_reason?`<span class="chip">${esc(lostLabel(l.lost_reason))}</span>`:''}
      ${l.tier?`<span class="chip">${esc(l.tier)} ${l.score}</span>`:''}
      ${l.paid_usd>0?`<span class="status paid"><span class="dot"></span>paid $${fmt0(l.paid_usd)}</span>`
        :l.bought?'<span class="status paid"><span class="dot"></span>bought</span>':''}
      ${l.applications>1?`<span class="chip">applied ${l.applications}×</span>`:''}
      ${l.outcome==='not_qualified'?`<span class="chip">${l.source==='safe'?'safe page lead':'failed the questionnaire'}</span>`:''}
    </div>
    <div class="chip-row">
      ${l.telegram?`<span class="chip">${leadTgLink(l)}</span>`:''}
      <span class="chip"><a href="mailto:${esc(l.email)}">${esc(l.email)}</a></span>
      ${l.phone?`<span class="chip"><a href="tel:${esc(l.phone)}">${esc(l.phone)}</a></span>`:''}
      ${l.country?`<span class="chip">${esc(l.country)}</span>`:''}
      ${l.source?`<span class="chip">${esc(l.source)}</span>`:''}${l.ref?`<span class="chip" title="${esc(l.ref_partner||l.ref)}">🤝 ref: ${esc(leadRef(l))}</span>`:''}
      ${campaignLabel(l.campaign)?`<span class="chip" title="${
        esc(Object.entries(l.campaign).map(([k,v])=>k+'='+v).join('\n'))
      }">ad: ${esc(campaignLabel(l.campaign))}</span>`:''}
    </div>
    ${l.phone||l.telegram||l.mail_ready?`<div class="chip-row" style="margin-top:2px">${leadPhoneActs(l)}</div>`:''}
    ${Object.keys(l.answers||{}).length?`<div class="lead-card sec-card"><h4>Answers</h4>
      ${Object.entries(l.answers).map(([q,v])=>`<div class="note-line"><span class="muted">${esc(q)}</span><br><b>${esc(v)}</b></div>`).join('')}
      <p class="muted" style="font-size:11.5px;margin-top:8px">From the latest application — earlier ones sit in the history below.</p></div>`:''}
    ${leadModCard(l)}
    ${leadReminderCard(l)}
    ${leadFreeCard(l)}
    ${leadSellCard(l)}
    ${leadInviteCard(l)}
    <div class="lead-card sec-card"><h4>Notes</h4>
      <textarea class="inp" rows="${Math.min(6,noteText(l).split('\n').length+1)}"
        placeholder="What they wrote, what they want — one line per note"
        oninput="draftNote(${l.id},this.value)"
        onchange="saveLeadNote(${l.id},this.value)">${esc(noteText(l))}</textarea>
      <p class="muted" style="font-size:11.5px;margin-top:8px">Reply to the lead's message on Telegram and it lands here too.</p></div>
    ${ords.length?`<h4 style="margin:16px 0 6px">Orders</h4>
      <div class="tbl-wrap"><table class="tbl">
      <thead><tr><th>Date</th><th>Product</th><th>Amount</th><th>Status</th>
        <th title="Buy 1 Get 1 Free — paying the order also creates a free second account of the same size">BOGO</th></tr></thead>
      <tbody>${ords.map(o=>`<tr><td class="muted" style="white-space:nowrap">${dstr(o.created_at)}</td>
        <td>${esc(o.product_key)}</td><td class="num">$${fmt0(o.amount_usd)}</td>
        <td><span class="status ${o.status==='paid'?'paid':o.status==='failed'?'failed':'pending'}"><span class="dot"></span>${esc(o.status)}</span></td>
        <td>${o.status==='paid'
          ?(o.bogo?'<span class="up" style="font-size:var(--fs-cap)">2 accounts</span>':'<span class="muted">—</span>')
          :`<button class="btn-o sm" onclick="toggleOrderBogo(${o.id},${o.bogo?'false':'true'},${l.id})"
             title="${o.bogo?'Remove the free second account from this order':'Add a free second account of the same size when this order is paid'}">${o.bogo?'On ✓':'Off'}</button>`}</td></tr>`).join('')}
      </tbody></table></div>`
      :'<p class="muted" style="font-size:12.5px;margin-top:14px">No orders on this e-mail address.</p>'}
    ${ev.length?`<details class="lead-his"><summary>History (${ev.length})</summary>
      <div class="tbl-wrap"><table class="tbl" style="table-layout:fixed">
      <thead><tr><th style="width:104px">When</th><th style="width:96px">What</th><th>Details</th></tr></thead>
      <tbody>${ev.map(e=>`<tr>
        <td class="muted" style="white-space:nowrap">${dstr(e.created_at)}</td>
        <td>${esc(LEAD_EVENT_LBL[e.kind]||e.kind)}
          <div class="muted" style="font-size:var(--fs-cap)">${esc(e.actor||'—')}</div></td>
        <td><div style="font-size:12px">${esc(leadEventDetail(e))}</div>
          ${e.body?`<div class="lead-sent">${esc(e.body)}</div>`:''}
          ${Object.keys(e.answers||{}).length?`<div class="muted" style="font-size:11.5px;margin-top:4px">${
            Object.entries(e.answers).map(([q,v])=>`${esc(q)} → <b>${esc(v)}</b>`).join('<br>')}</div>`:''}</td></tr>`).join('')}
      </tbody></table></div></details>`
      :'<p class="muted" style="font-size:12.5px;margin-top:14px">No history yet — it starts with the first change.</p>'}
    ${leadDangerCard(l)}`);
}
/* Jedno zdanie o mailu z instrukcją wpłaty. Brak adresu portfela MUSI krzyczeć:
   klient dostaje wtedy prośbę o zapłatę bez informacji, gdzie zapłacić, a admin
   nie ma jak tego zauważyć po swojej stronie. */
function mailInfo(d){
  if(!d.emailed)return['No e-mail sent.','ok'];
  return d.payment_details?['Payment instructions e-mailed.','ok']
    :['E-mail sent WITHOUT payment details — send the customer the wallet address yourself.','err'];
}
/* Ostatnio użyty adres. Adresy są rotowane i wpisywane ręcznie, więc panel go
   PODPOWIADA, ale nigdy nie wysyła bez pokazania adminowi — jedna literówka
   znaczy, że pieniądze klienta trafiają do kogoś obcego. */
function lastWallet(){try{return JSON.parse(localStorage.getItem('pf_wallet')||'{}')}catch(e){return{}}}
function saveWallet(address,network){
  try{localStorage.setItem('pf_wallet',JSON.stringify({address,network}))}catch(e){}}

function askWallet(opts={}){
  return new Promise(resolve=>{
    const ost=lastWallet();
    const box=document.createElement('div');
    box.className='modal-wrap';
    const done=v=>{box.remove();resolve(v)};
    box.innerHTML=`<div class="modal" onclick="event.stopPropagation()">
      <div class="modal-head"><h3>${opts.title||'Payment address'}</h3>
        <button class="icon-btn" id="wa-x" aria-label="Close">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div>
      <p class="muted" style="font-size:12.5px;margin-bottom:14px">This goes straight into the customer's e-mail.
        Paste it, don't retype it — a wrong address means the money is gone for good.</p>
      <div class="stack">
        <div><label class="muted" style="font-size:12px">Network</label>
          <input id="wa-net" class="inp" placeholder="e.g. USDT · TRC20" value="${esc(opts.network||ost.network||'')}"></div>
        <div><label class="muted" style="font-size:12px">Wallet address</label>
          <input id="wa-addr" class="inp" spellcheck="false" placeholder="Paste the wallet address" value="${esc(opts.address||ost.address||'')}"></div>
        <button class="btn-p lg" style="width:100%" id="wa-go">${opts.confirmLabel||'Send instructions'}</button>
        <p class="hint">Leave both empty to send the e-mail without payment details — it then tells the customer the address will follow.</p>
      </div></div>`;
    box.onclick=()=>done(null);
    box.querySelector('#wa-x').onclick=()=>done(null);
    box.querySelector('#wa-go').onclick=()=>{
      const address=(box.querySelector('#wa-addr').value||'').trim();
      const network=(box.querySelector('#wa-net').value||'').trim();
      if(address)saveWallet(address,network);
      done({address,network})};
    document.body.appendChild(box);
    box.querySelector('#wa-addr').focus();
  });
}

async function flagOrder(id,flag){
  const o=(window._orders||[]).find(x=>x.id===id);
  let dane={};
  if(flag){
    dane=await askWallet({title:`Awaiting crypto payment — order #${id}`,
      address:o&&o.payment_address,network:o&&o.payment_network});
    if(dane===null)return;
  }
  try{const d=await api(`/api/admin/orders/${id}/flag`,{method:'POST',body:JSON.stringify({
      flag,payment_address:dane.address||null,payment_network:dane.network||null})});
    if(o){o.flag=flag||null;
      if(dane.address){o.payment_address=dane.address;o.payment_network=dane.network||null}}
    const [txt,kind]=mailInfo(d);
    toast(flag?`Marked as awaiting crypto payment. ${txt}`:'Flag cleared.',flag?kind:'ok',7000);
    renderOrders()}
  catch(e){toast('Error: '+e.message,'err')}
}
/* Decyzja BOGO per zamówienie. `leadId` przychodzi z szuflady leada — wtedy
   odświeżamy szufladę; bez niego jesteśmy w zakładce Orders i wystarczy
   podmienić wpis w lokalnej liście. */
async function toggleOrderBogo(id,on,leadId){
  try{await api(`/api/admin/orders/${id}/bogo`,{method:'POST',body:JSON.stringify({bogo:on})});
    toast(on?'BOGO on — paying this order will also create a free second account of the same size.'
            :'BOGO off — this order creates one account.','ok',7000);
    const o=(window._orders||[]).find(x=>x.id===id); if(o)o.bogo=on;
    if(leadId)await openLead(leadId); else renderOrders();
  }catch(e){toast('Error: '+e.message,'err')}
}
/* Link do zapłaty kartą za KONKRETNE zamówienie — do wklejenia klientowi na
   Telegramie. Token jest stały, więc drugie kliknięcie daje ten sam adres i nie
   unieważnia linku, którego klient już używa. */
async function payLink(id,prefix){
  let d;
  try{d=await api(`/api/admin/orders/${id}/pay-link`,{method:'POST'})}
  catch(e){toast('Error: '+e.message,'err');return}
  /* Ten sam token wisi pod dwiema markami. Który wysłać, wie admin, który przed
     chwilą z tym człowiekiem rozmawiał — zamówienie nie wie, skąd on przyszedł,
     więc zgadywanie za niego kończyłoby się linkiem z obcą marką. Bez
     PARTNER_PAY_BASE_URL nie ma z czego wybierać i nic się nie zmienia. */
  const url=d.partner_url?await askPayBrand(d.url,d.partner_url):d.url;
  if(!url)return;
  try{await navigator.clipboard.writeText(url);
    toast(`🔗 ${prefix?prefix+' ':''}Payment link copied — paste it to the customer.`,'ok',9000)}
  catch(e){showPayLink(url)}   /* Safari bez gestu / http: kopiowanie odpada, a link musi być widoczny */
}
/* Nazwy marek biorą się z samych adresów, a nie z kodu: domena partnera żyje
   w zmiennej środowiskowej serwera i nie ma prawa trafić do repozytorium. */
function askPayBrand(ourUrl,partnerUrl){
  const host=u=>{try{return new URL(u).hostname.replace(/^www\./,'')}catch(e){return u}};
  return new Promise(resolve=>{
    const box=document.createElement('div');box.className='modal-wrap';
    const done=v=>{box.remove();resolve(v)};
    box.innerHTML=`<div class="modal" onclick="event.stopPropagation()">
      <div class="modal-head"><h3>Which page should they land on?</h3>
        <button class="icon-btn" id="pb-x" aria-label="Close">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div>
      <p class="muted" style="font-size:12.5px;margin-bottom:14px">Same order, same amount — only the page differs. Send the brand this customer came from.</p>
      <div class="stack">
        <button class="btn-p lg" style="width:100%" data-u="${esc(ourUrl)}">${esc(host(ourUrl))}</button>
        <button class="btn-o lg" style="width:100%" data-u="${esc(partnerUrl)}">${esc(host(partnerUrl))}</button>
        <p class="hint">Either way the card is charged by us — that is the name on the statement.</p>
      </div></div>`;
    box.onclick=()=>done(null);
    box.querySelector('#pb-x').onclick=()=>done(null);
    box.querySelectorAll('button[data-u]').forEach(b=>b.onclick=()=>done(b.dataset.u));
    document.body.appendChild(box);
  });
}
function showPayLink(url){
  const box=document.createElement('div');box.className='modal-wrap';
  box.innerHTML=`<div class="modal" onclick="event.stopPropagation()">
    <div class="modal-head"><h3>Payment link</h3></div>
    <p class="muted" style="font-size:12.5px;margin-bottom:12px">This browser blocked the copy — select it and copy by hand.</p>
    <input class="inp" readonly value="${esc(url)}"></div>`;
  box.onclick=()=>box.remove();
  document.body.appendChild(box);
  const i=box.querySelector('input');i.focus();i.select();
}
async function markOrderFailed(id){
  const reason=await askReason({
    title:`Mark order #${id} as failed`,
    hint:'The reason stays on the order in this panel. The trader is not e-mailed.',
    label:'Reason (kept in this panel)',
    presets:['Payment never arrived','Payment declined by the provider','Duplicate order',
             'Cancelled by the customer','Suspected fraud'],
    confirmLabel:'Mark failed',danger:true});
  if(reason===null)return;
  try{await api(`/api/admin/orders/${id}/mark-failed`,{method:'POST',body:JSON.stringify({reason})});
    toast('Order marked as failed.','ok');go('orders')}
  catch(e){toast('Error: '+e.message,'err')}
}
async function markOrderPaid(id,email,amount){
  /* Echo zamówienia w pytaniu: akcja zakłada konto i pali kupon, a przy
     kilkunastu wierszach „Mark paid" łatwo trafić o linijkę za nisko. */
  const kogo=email?`#${id} — ${esc(email)}${amount!=null?` · $${fmt(amount)}`:''}`:`#${id}`;
  if(!await askConfirm({title:'Mark this order as paid?',
    body:`${kogo}. This creates the challenge account and sends the trader their credentials, exactly like a completed card payment.`,
    ok:'Mark as paid'}))return;
  try{const d=await api(`/api/admin/orders/${id}/mark-paid`,{method:'POST'});
    /* Zamowienie BOGO tworzy DWA konta — toast musi to powiedziec, a gdy grant
       nie wyszedl, admin ma sie dowiedziec od razu, nie z dzwonka po fakcie. */
    toast(d.already?'This order was already paid.'
      :d.bogo&&d.bogo_grant_ok?`✅ Paid. Account #${d.account_id} + free BOGO account created.`
      :d.bogo?`⚠️ Paid, account #${d.account_id} created — but the BOGO grant FAILED. Grant the second account manually.`
      :`✅ Paid. Account #${d.account_id} created.`,d.bogo&&!d.bogo_grant_ok?'err':'ok',d.bogo?9000:undefined);
    go('orders')}
  catch(e){toast('Error: '+e.message,'err')}
}

/* Bot pace is stored as a short key; the chip shows what it actually means. */
/* The style sets how long the bot holds a position and how many it takes (tradebot.STYLE_PLAN). */
const STYLE_TXT={scalper:'Scalp · 5–45 min · 10–25 a day',balanced:'Intraday · 45 min–6 h · 2–6 a day',swing:'Swing · 6 h–3 days · 2–5 a week'};

/* Numer konta w tabeli ma być drzwiami, nie ślepą liczbą — łańcuch
   zamówienie→konto kończył się na ręcznym szukaniu w zakładce Accounts. */
function accLink(id,label){
  const txt=label!=null&&label!==''?esc(String(label)):id?'#'+id:'';
  if(!id)return txt||'—';
  return `<a href="#" onclick="openAccount(${id});return false" title="Open the account card">${txt}</a>`;
}
async function openAccount(id){
  const a=await api('/api/accounts/'+id);
  const m=a.metrics||{};
  const cred=(l,v)=>v?`<div class="kv"><span>${l}</span><b>${esc(v)}</b></div>`:'';
  openOver(`${a.login} · ${a.trader_name||'—'}`,`
    <div class="chip-row">
      <span class="status ${esc(a.status)}"><span class="dot"></span>${STATUS_LBL[a.status]||esc(a.status)}</span>
      ${a.trader_email?`<span class="chip">${esc(a.trader_email)}</span>`:''}
      <span class="chip">${PHASE_LBL[a.phase]||esc(a.phase)}</span>
      <span class="chip">${esc(a.product_key)}</span>
      <span class="chip">DD <b>${esc(a.drawdown_type)}</b></span>
      <span class="chip">split <b>${a.profit_split_pct}%</b></span>
      ${a.source==='grant'?`<span class="status passed" style="text-transform:none">🎁 granted${a.grant_note?' · '+esc(a.grant_note):''}</span>`:''}
      ${a.bot_enabled?`<span class="status ${a.bot_paused?'pending':'funded'}" style="text-transform:none">${a.bot_paused?'⏸ Trade BOT paused':'🤖 Trade BOT'}</span>`:''}
    </div>
    ${a.breach_reason?`<div class="breach-item">Breached: ${esc(a.breach_reason)}</div>`:''}
    <div class="panel">
      <div style="display:flex;justify-content:flex-end;margin-bottom:8px">
        <div class="seg-mini"><span>Objective lines</span>
          <span class="sw">
            <button data-on="1" class="${objLinesOn()?'on':''}" onclick="setObjLinesAdmin(true)">On</button>
            <button data-on="0" class="${objLinesOn()?'':'on'}" onclick="setObjLinesAdmin(false)">Off</button>
          </span></div>
      </div>
      <div style="height:220px;position:relative"><canvas id="o-chart"></canvas></div>
    </div>
    <div class="sec-card" style="margin:0">
      <h3 style="font-size:15px;margin-bottom:10px">Objectives</h3>
      <div class="progress-list">
        ${m.profit_target_pct?bar('Profit target',(m.profit_pct/m.profit_target_pct*100),false,`${(m.profit_pct||0).toFixed(2)}% / ${m.profit_target_pct}%`):''}
        ${bar('Daily loss used',m.daily_loss_used_pct,true,`floor $${fmt(m.daily_floor)}`)}
        ${bar('Max drawdown used',m.overall_dd_used_pct,true,`floor $${fmt(m.overall_floor)}`)}
      </div>
      <div class="kv" style="margin-top:12px"><span>Trading days</span><b>${m.trading_days}/${m.min_trading_days}</b></div>
      <div class="kv"><span>Initial balance</span><b>$${fmt(a.initial_balance)}</b></div>
      <div class="kv"><span>Created</span><b>${a.created_at?dstr(a.created_at):'—'}</b></div>
    </div>
    <div class="sec-card" style="margin:0">
      <h3 style="font-size:15px;margin-bottom:10px">MT5 credentials</h3>
      ${cred('Server',a.platform_server)}${cred('Login',a.platform_login)}
      ${cred('Password',a.platform_password)}
      ${a.mt5_backed===false?'<div class="kv"><span>Backed by MT5</span><b>no, generated locally</b></div>':''}
      ${!a.platform_password?'<p class="muted" style="font-size:12.5px">Not provisioned yet.</p>':''}
    </div>
    ${(a.trader_must_set_password&&a.trader_id)?`<div class="sec-card" style="margin:0">${inviteRow(a.trader_id,'acc')}</div>`:''}
    ${a.trader_id?`<div class="sec-card" style="margin:0" id="client-card">
      <h3 style="font-size:15px;margin-bottom:10px">Client</h3>
      <div class="muted" style="font-size:12.5px">Loading…</div>
    </div>`:''}
    <div class="sec-card" style="margin:0">
      <h3 style="font-size:15px;margin-bottom:10px">Phase</h3>
      <div class="chip-row" style="margin-bottom:10px">
        <span class="chip">now <b>${PHASE_LBL[a.phase]||esc(a.phase)}</b></span>
        <span class="status ${esc(a.status)}"><span class="dot"></span>${STATUS_LBL[a.status]||esc(a.status)}</span>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        ${a.phase!=='eval_1'?`<button class="btn-o sm" onclick="setPhase(${a.id},'eval_1')">Back to Phase 1</button>`:''}
        ${(a.steps>=2&&a.phase!=='eval_2')?`<button class="btn-o sm" onclick="setPhase(${a.id},'eval_2')">Move to Phase 2</button>`:''}
        ${a.phase!=='funded'?`<button class="btn-p sm" onclick="setPhase(${a.id},'funded')">Make funded</button>`:''}
        ${a.status!=='failed'?`<button class="btn-o sm" style="border-color:var(--red-line);color:var(--red)" onclick="breachAccount(${a.id},'${jsq(a.login||'')}',${a.copytrading?'true':'false'})">Breach account</button>`:''}
      </div>
      <p class="muted" style="font-size:12px;margin-top:10px;line-height:1.55">
        The risk engine promotes accounts automatically once the profit target and minimum
        trading days are met, but only while something feeds the account. With the live feed
        off, this is the way to move a trader forward. Changing the phase <b>resets balance,
        drawdown and the trading-day counter</b>, exactly like an automatic promotion.</p>
    </div>
    <div class="sec-card" style="margin:0" id="cert-card">
      <h3 style="font-size:15px;margin-bottom:10px">Certificates</h3>
      <div class="muted" style="font-size:12.5px">Loading…</div>
    </div>
    <div class="sec-card" style="margin:0" id="payout-card">
      <h3 style="font-size:15px;margin-bottom:10px">Payouts &amp; certificates</h3>
      <div class="muted" style="font-size:12.5px">Loading…</div>
    </div>
    <div class="sec-card" style="margin:0">
      <h3 style="font-size:15px;margin-bottom:10px">Rule breaches</h3>
      ${(a.breaches||[]).length?a.breaches.map(b=>`<div class="breach-item" style="margin-bottom:8px">${dstr(b.ts)} · [${esc(b.type)}] ${esc(b.detail)}</div>`).join('')
        :'<p class="muted" style="font-size:12.5px">None recorded.</p>'}
    </div>
    <div class="sec-card" style="margin:0" id="hist-card">
      <h3 style="font-size:15px;margin-bottom:10px">History</h3>
      <div class="muted" style="font-size:12.5px">Loading…</div>
    </div>
    <div class="sec-card" style="margin:0">
      <h3 style="font-size:15px;margin-bottom:10px">Trade BOT</h3>
      ${a.bot_enabled?`
        <div class="chip-row" style="margin-bottom:12px">
          <span class="status ${a.bot_paused?'pending':'funded'}"><span class="dot"></span>${a.bot_paused?'paused':'running'}</span>
          <span class="chip">style <b>${esc(STYLE_TXT[a.bot_style||'balanced']||a.bot_style)}</b></span>
          ${a.bot_target_pct?`<span class="chip">${a.bot_target_pct>0?'stops at':'drifts to'} <b>${pctS(a.bot_target_pct)}</b></span>`:''}
          ${(a.bot_outcome&&a.bot_outcome.mode==='doom')?`<span class="status failed"><span class="dot"></span>riding down</span>`:''}
        </div>
        ${(a.bot_target_pct && (a.bot_target_pct>0?(m.profit_pct||0) >= a.bot_target_pct
            :Math.abs((m.profit_pct||0)-a.bot_target_pct)<=0.02))?`
          <div class="warn-box" style="margin:0 0 12px;background:var(--gold-bg);border:1px solid var(--gold-line);color:var(--gold-ink)">
            <b style="display:block">Target reached — the bot stopped opening positions</b>
            It is still running at ${pctS(m.profit_pct||0)}, just idle. Change the target below to continue from here.
          </div>`:''}
        ${a.market_closed?`
          <div class="warn-box" style="margin:0 0 12px;background:var(--gold-bg);border:1px solid var(--gold-line);color:var(--gold-ink)">
            <b style="display:block">Market closed. The bot takes no positions until Monday</b>
            This challenge has no Weekend Trading add-on, so there is nothing it could trade right now.
            It stays on and picks up on its own when the week opens.
          </div>`:''}
        ${botOutcomeBox(a)}
        <div style="display:flex;gap:8px;align-items:flex-end;flex-wrap:wrap;margin-bottom:12px">
          <div><label class="muted" style="font-size:12px">Target profit</label>
            <input id="bot-newtarget" class="inp" type="number" step="0.1"
                   min="${(a.bot_outcome&&a.bot_outcome.min_target_pct)??-9.5}"
                   style="max-width:130px" value="${(a.bot_target_pct||0).toFixed(2)}"
                   oninput="botTargetPreview(this.value,${a.initial_balance||0})"
                   onkeydown="if(event.key==='Enter')setBotTarget(${a.id})"></div>
          <button class="btn-o" onclick="setBotTarget(${a.id})">Update target</button>
          <span class="muted" id="bot-tgt-usd" style="font-size:12px;padding-bottom:10px">${botTargetUsd(a.bot_target_pct||0,a.initial_balance||0)}</span>
        </div>
        <div style="display:flex;gap:10px;flex-wrap:wrap">
          <button class="btn-p" onclick="pauseBot(${a.id},${a.bot_paused?'false':'true'})">${a.bot_paused?'Resume bot':'Pause bot'}</button>
          <button class="btn-o" style="border-color:var(--red-line);color:var(--red)" onclick="stopBot(${a.id})">Stop bot</button>
        </div>
        <p class="muted" style="font-size:12px;margin-top:10px;line-height:1.55">
          <b>Target</b> is a hard cap: the account profit the bot never trades past, precise
          to 0.01% — the last trade lands the balance exactly on it. Raise it to let the bot
          keep going, or set <b>0</b> for no limit. A target <b>below the current result</b> — lower
          than where the account is now, or negative (e.g. −2) — makes the bot drift down to it the
          way a trader has a bad stretch: some green days, then bigger red ones, stopping exactly
          there, always above the drawdown floor. Changing it never resyncs the balance,
          so the equity curve continues without a jump.
          <b>Pause</b> only stops new entries — an open position runs to its close, the account
          stays on bot data and the balance is kept. <b>Stop</b> ends the bot for good and
          resyncs the balance to the live feed.</p>`
      :`
        ${a.market_closed?`
          <div class="warn-box" style="margin:0 0 12px;background:var(--gold-bg);border:1px solid var(--gold-line);color:var(--gold-ink)">
            <b style="display:block">Market closed. Nothing will happen until Monday</b>
            You can start the bot now, but with no Weekend Trading add-on on this challenge it
            stays flat over the weekend and opens its first position when the week opens.
          </div>`:''}
        <div class="pool-form">
          <div><label class="muted" style="font-size:12px">Style</label>
            <select id="bot-style" class="inp">
              <option value="scalper">Scalp — 5–45 min per trade, 10–25 a day</option>
              <option value="balanced" selected>Intraday — 45 min to 6 h, 2–6 a day</option>
              <option value="swing">Swing — 6 h to 3 days, 2–5 a week</option>
            </select></div>
          <div><label class="muted" style="font-size:12px">Target %</label>
            <input id="bot-target" class="inp" type="number" step="0.1" min="-9.5" value="0"
              placeholder="0 = no limit" title="Positive: stops at that profit. Negative: drifts down to it. 0: no limit."></div>
        </div>
        <button class="btn-p" onclick="startBot(${a.id})">Start Trade BOT</button>`}
      <p class="muted" style="font-size:12px;margin-top:12px;line-height:1.55">
        Fills this account's dashboard with trading activity: varied instruments, a positive
        equity curve, always inside the account's own risk rules.
        <b>While the bot runs, this account is not read from MT5</b>, so the portal will
        diverge from the trader's MT5 terminal, and stopping the bot resyncs the
        balance back to the real account. <b>The style sets how long each position is held
        and how many the bot takes</b>, the same in the history and in live trading, so on
        any chart interval the account looks like one trader. Forex, metals and indices are
        closed before the weekend, so the bot does not open them when there is not enough
        week left for its shortest hold. <b>Nothing trades over the weekend</b> unless the
        challenge has the Weekend Trading add-on, and then only crypto, which can be held
        through it.</p>
    </div>
    <div class="sec-card" style="margin:0" id="bot-tune-card"></div>
    <div style="display:flex;gap:8px;flex-wrap:wrap">
      <button class="btn-o" style="border-color:var(--gold-line);color:var(--gold)" onclick="clearHistory(${a.id},'${jsq(a.login)}')"
        title="Deletes every trade and the whole equity curve, and puts the account back on its starting capital">Clear track record</button>
      <button class="btn-o" style="border-color:var(--red-line);color:var(--red)" onclick="deleteAccount(${a.id},'${jsq(a.login)}')">Delete account</button>
      ${a.trader_id?`<button class="btn-o" style="border-color:var(--red-line);color:var(--red)" onclick="deleteTrader(${a.trader_id},'${jsq(a.trader_email||a.trader_name||'')}')"
        title="Removes the client and ALL their data, freeing the e-mail for a fresh signup">Delete client &amp; all data</button>`:''}
    </div>`);
  renderCerts(a.id);
  renderPayouts(a.id);
  renderBotTuning(a.id);
  renderHistory(a.id);
  if(a.trader_id)renderClientCard(a.trader_id,a.trader_email||a.trader_name||'');
  window._oAcc=a;
  drawAdminChart();
}

/* ---------- Flash sale offers ---------- */
/* Chipy statusow reuzywaja klas kont z portal.css — oferta nie ma wlasnych. */
const OFFER_STATUS_CLS={active:'active',pending:'pending',expired:'provisioning',used:'passed',cancelled:'failed'};
// Grafiki maili o ofertach (notify.CAMPAIGN_TEMPLATES): mail ma odliczanie do końca oferty.
const OFFER_TPL=[['flash-sale','Flash Sale'],['black-friday','Black Friday'],['bogo','Buy 1 Get 1 Free'],
  ['weekend-sale','Weekend Sale'],['just-for-you','Just for you'],['welcome','Welcome']];
function renderOffers(){
  const rows=window._offers||[],prods=window._offerProds||[];
  const zywe=rows.filter(o=>['active','pending'].includes(o.status));
  const local=d=>{const t=new Date(d);t.setMinutes(t.getMinutes()-t.getTimezoneOffset());return t.toISOString().slice(0,16)};
  const za24=local(new Date(Date.now()+24*3600*1000));
  $('view').innerHTML=`
    <div class="sec-card card-md">
      <h3>New offer</h3>
      <p class="muted" style="font-size:12.5px;margin:6px 0 14px">Cuts the catalog price of the covered plans for a limited time. The discount is applied automatically at checkout — no code. If the client also has a coupon, the <b>better</b> of the two applies (never both).</p>
      <div class="pool-form">
        <div><label class="muted" style="display:block;font-size:12px;margin-bottom:4px">Discount %</label>
          <input id="of-pct" class="inp" type="number" min="1" max="90" step="0.5" value="30" style="width:100%"></div>
        <div><label class="muted" style="display:block;font-size:12px;margin-bottom:4px">Plans</label>
          <select id="of-scope" class="inp" style="width:100%" onchange="$('of-keys-box').style.display=this.value==='keys'?'':'none'">
            <option value="all">All plans</option>
            <option value="2step">All 2-Step</option>
            <option value="instant">All Instant Funding</option>
            <option value="keys">Specific plans…</option>
          </select></div>
        <div><label class="muted" style="display:block;font-size:12px;margin-bottom:4px">Trader (empty = everyone)</label>
          <input id="of-email" class="inp" type="email" placeholder="client@example.com" style="width:100%"
            oninput="const s=$('of-single');s.disabled=!this.value.trim();if(s.disabled)s.checked=false"></div>
        <div><label class="muted" style="display:block;font-size:12px;margin-bottom:4px">Ends</label>
          <input id="of-ends" class="inp" type="datetime-local" value="${za24}" style="width:100%"></div>
        <div><label class="muted" style="display:block;font-size:12px;margin-bottom:4px">Title (banner &amp; mail)</label>
          <input id="of-title" class="inp" placeholder="Weekend flash sale" style="width:100%"></div>
        <div><label class="muted" style="display:block;font-size:12px;margin-bottom:4px">E-mail picture</label>
          <div style="display:flex;gap:8px;align-items:center">
          <select id="of-tpl" class="inp" style="flex:1" onchange="$('of-tpl-img').src='/static/img/campaigns/'+this.value+'.jpg'">
            ${OFFER_TPL.map(([k,l])=>`<option value="${k}">${l}</option>`).join('')}</select>
          <img id="of-tpl-img" src="/static/img/campaigns/flash-sale.jpg" alt="" style="width:38px;height:38px;border-radius:8px;object-fit:cover"></div></div>
      </div>
      <div id="of-keys-box" style="display:none;margin-top:10px">
        <div class="muted" style="font-size:12px;margin-bottom:6px">Covered plans</div>
        <div style="display:flex;flex-wrap:wrap;gap:8px 14px">${prods.map(p=>`
          <label style="display:flex;align-items:flex-start;gap:6px;font-size:12.5px;cursor:pointer">
            <input type="checkbox" class="of-key" value="${esc(p.key)}">
            <span>${esc(p.label)} <span class="muted">$${fmt0(p.price_usd)}</span></span>
          </label>`).join('')}</div>
      </div>
      <div style="display:flex;flex-wrap:wrap;gap:10px 18px;margin-top:12px;font-size:13px">
        <label style="display:flex;align-items:flex-start;gap:7px;cursor:pointer">
          <input type="checkbox" id="of-single" disabled>
          <span>Single use <span class="muted">(personal offers only — burns after one purchase)</span></span></label>
        <label style="display:flex;align-items:flex-start;gap:7px;cursor:pointer">
          <input type="checkbox" id="of-mail"> Send e-mail</label>
        <label style="display:flex;align-items:flex-start;gap:7px;cursor:pointer">
          <input type="checkbox" id="of-push"> Send push</label>
      </div>
      <p class="muted" style="font-size:12px;margin:8px 0 12px">The portal always shows a countdown banner to everyone the offer covers. E-mail and push go out only if ticked here.</p>
      <button class="btn-p" onclick="busy(this,'Creating…',offerCreate)">Create offer</button>
    </div>

    <div class="sec-card">
      <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap"><h3 style="margin:0">Offers${zywe.length?` <small class="muted">(${zywe.length} live)</small>`:''}</h3>
        <button class="btn-o sm" style="margin-left:auto" onclick="openCampaign()">Campaign with timer</button></div>
      ${rows.length?`<div class="tbl-wrap tw-sm rtbl-wrap"><table class="tbl rtbl">
        <thead><tr><th>#</th><th>Offer</th><th>Who</th><th>Plans</th><th>Window</th><th>Status</th><th>Bought</th><th class="no-sort"></th></tr></thead>
        <tbody>${rows.map(o=>`<tr>
          <td class="num" data-l="#">${o.id}</td>
          <td class="rt-main" data-l="Offer"><b>−${o.discount_pct%1?o.discount_pct.toFixed(2):o.discount_pct}%</b>${o.title?` · ${esc(o.title)}`:''}${o.single_use?' <span class="muted">(single use)</span>':''}</td>
          <td data-l="Who">${o.trader_email?esc(o.trader_email):'<b>Everyone</b>'}</td>
          <td data-l="Plans">${esc(o.plans_label||'')}</td>
          <td class="muted" data-l="Window">${o.starts_at?dstr(o.starts_at)+' – ':'until '}${dstr(o.ends_at)}</td>
          <td data-l="Status"><span class="status ${OFFER_STATUS_CLS[o.status]||'provisioning'}"><span class="dot"></span>${esc(o.status)}</span></td>
          <td class="num" data-l="Bought">${o.bought||0}${o.revenue_usd?` <small class="muted">$${fmt(o.revenue_usd)}</small>`:''}</td>
          <td class="rt-acts">${['active','pending'].includes(o.status)?`
            ${o.trader_email?'':`<button class="btn-o sm" onclick="offerCampaign(${o.id})" title="Campaign e-mail with countdown, filled from this offer">Campaign</button>`}
            <button class="btn-o sm" onclick="offerNotify(${o.id})">Notify</button>
            <button class="btn-o sm danger" onclick="offerCancel(${o.id})">Cancel</button>`:''}</td>
        </tr>`).join('')}</tbody></table></div>`
      :'<p class="muted" style="font-size:13px">No offers yet. The first one you create appears here with its live status and sales.</p>'}
    </div>
    ${tcCard()}`;
  tcSzanse();
}

/* ---------- Free Trade Case: pula nagród, wyłącznik, statystyki ----------
   Stan formularza czytamy z DOM-u (jak popup newslettera); tbody rysuje się od
   nowa tylko przy dodaniu/usunięciu wiersza i zmianie typu. Klucze nagród
   nadaje serwer z treści (typ + wartość), więc formularz ich nie pokazuje. */
const TC_TYPY=[['code','Discount code'],['account','Free challenge'],['points','Bonus points']];
function tcEtykieta(r){
  if(r.type==='code')return `${+r.pct||0}% off any challenge`;
  if(r.type==='points')return `${fmt0(+r.points||0)} bonus points`;
  const p=((window._tc||{}).products||[]).find(x=>x.key===r.product_key);
  return p?`Free ${p.label.replace(/(\d+(?:\.\d+)?[KM])$/,'$$$1')} challenge`:'Free challenge';
}
function tcWiersz(r,i){
  const prods=(window._tc||{}).products||[];
  const wartosc=r.type==='code'
    ?`<span class="tc-unit"><input class="inp tc-pct" type="number" min="1" max="90" step="0.5" value="${esc(r.pct??10)}" oninput="tcAuto(${i})" aria-label="Discount %"><i>%</i></span>`
    :r.type==='account'
    ?`<select class="inp tc-prod" onchange="tcAuto(${i})" aria-label="Challenge">${prods.map(p=>
        `<option value="${esc(p.key)}"${p.key===r.product_key?' selected':''}>${esc(p.label)} · $${fmt0(p.price_usd)}</option>`).join('')}
        ${r.product_key&&!prods.some(p=>p.key===r.product_key)?`<option value="${esc(r.product_key)}" selected>${esc(r.product_key)} (not on sale)</option>`:''}</select>`
    :`<span class="tc-unit"><input class="inp tc-pts" type="number" min="1" max="100000" step="1" value="${esc(r.points??100)}" oninput="tcAuto(${i})" aria-label="Points"><i>pts</i></span>`;
  return `<tr data-i="${i}" data-auto="${r.auto?'1':'0'}">
    <td class="rt-main" data-l="Prize"><input class="inp tc-label" maxlength="60" value="${esc(r.label||'')}"
      placeholder="${esc(tcEtykieta(r))}" oninput="this.closest('tr').dataset.auto='0'" aria-label="Prize label"></td>
    <td data-l="Type"><select class="inp tc-type" onchange="tcTyp(${i},this.value)" aria-label="Prize type">${TC_TYPY.map(([k,l])=>
      `<option value="${k}"${k===r.type?' selected':''}>${l}</option>`).join('')}</select></td>
    <td data-l="Value">${wartosc}</td>
    <td data-l="Weight"><input class="inp tc-w" type="number" min="0" step="any" value="${esc(r.weight??1)}" oninput="tcSzanse()" aria-label="Weight"></td>
    <td class="num tc-odds" data-l="Odds">—</td>
    <td class="rt-acts"><button type="button" class="icon-btn" onclick="tcUsun(${i})" aria-label="Remove prize" title="Remove">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M18 6 6 18M6 6l12 12"/></svg></button></td>
  </tr>`;
}
function tcStan(){
  const rows=[...document.querySelectorAll('#tc-rows tr')].map(tr=>{
    const typ=tr.querySelector('.tc-type').value;
    const r={type:typ,label:tr.querySelector('.tc-label').value.trim(),weight:parseFloat(tr.querySelector('.tc-w').value),
      auto:tr.dataset.auto==='1'};
    /* Pole wartości czytamy po tym, co JEST w wierszu — po zmianie typu w
       selekcie komórka ma jeszcze pole starego typu (tcTyp zaraz ją przerysuje). */
    const pct=tr.querySelector('.tc-pct'),prod=tr.querySelector('.tc-prod'),pts=tr.querySelector('.tc-pts');
    if(pct)r.pct=parseFloat(pct.value);
    if(prod)r.product_key=prod.value;
    if(pts)r.points=parseInt(pts.value,10);
    return r;
  });
  return {on:!!$('tc-on')?.checked,prizes:rows};
}
function tcRysuj(prizes){
  const tb=$('tc-rows');if(!tb)return;
  tb.innerHTML=prizes.map(tcWiersz).join('');
  $('tc-add').disabled=prizes.length>=((window._tc||{}).max_prizes||12);
  tcSzanse();
}
/* Szansa = waga / suma wag — ta sama arytmetyka co trade_case.szanse. */
function tcSzanse(){
  const tr=[...document.querySelectorAll('#tc-rows tr')];
  const w=tr.map(t=>{const v=parseFloat(t.querySelector('.tc-w').value);return v>0?v:0});
  const suma=w.reduce((a,b)=>a+b,0);
  tr.forEach((t,i)=>{const c=t.querySelector('.tc-odds');
    c.textContent=suma&&w[i]?(Math.round(w[i]/suma*1000)/10)+'%':'—';
    c.classList.toggle('bad',!w[i])});
}
/* Etykieta podąża za wartością, dopóki admin jej sam nie przepisał. */
function tcAuto(i){
  const tr=document.querySelector(`#tc-rows tr[data-i="${i}"]`);if(!tr)return;
  const r=tcStan().prizes[i], pole=tr.querySelector('.tc-label');
  pole.placeholder=tcEtykieta(r);
  if(tr.dataset.auto==='1'||!pole.value.trim()){pole.value=tcEtykieta(r);tr.dataset.auto='1'}
}
function tcTyp(i,typ){
  const s=tcStan(), r=s.prizes[i];
  r.type=typ;
  if(typ==='code')r.pct=r.pct||10;
  if(typ==='points')r.points=r.points||100;
  if(typ==='account')r.product_key=r.product_key||(((window._tc||{}).products||[])[0]||{}).key;
  if(r.auto||!r.label){r.label=tcEtykieta(r);r.auto=true}
  tcRysuj(s.prizes);
}
function tcDodaj(){
  const s=tcStan();
  const r={type:'code',pct:10,weight:1,auto:true};r.label=tcEtykieta(r);
  s.prizes.push(r);tcRysuj(s.prizes);
  document.querySelector('#tc-rows tr:last-child .tc-label')?.focus();
}
function tcUsun(i){const s=tcStan();s.prizes.splice(i,1);tcRysuj(s.prizes)}
async function tcZapisz(btn){
  const s=tcStan();
  if(!s.prizes.length){toast('Add at least one prize','err');return}
  if(s.prizes.some(r=>!(r.weight>0))){toast('Every prize needs a weight greater than 0','err');return}
  s.prizes=s.prizes.map(({auto,...r})=>({...r,label:r.label||tcEtykieta(r)}));
  await busy(btn,'Saving…',async()=>{
    try{window._tc=await api('/api/admin/trade-case',{method:'POST',body:JSON.stringify(s)});
      toast(s.on?'✅ Trade Case saved. Traders see the new pool within a minute.':'✅ Saved. The Trade Case is off.','ok',7000);
      renderOffers();
    }catch(e){toast('Error: '+e.message,'err')}
  });
}
function tcCard(){
  const t=window._tc;
  if(!t)return '';
  if(t.error)return `<div class="sec-card"><h3>Free Trade Case</h3><p class="lead-statline" style="color:var(--gold)">⚠ ${esc(t.error)}</p></div>`;
  const c=t.config, st=t.stats||{};
  const nazwa=Object.fromEntries((c.prizes||[]).map(p=>[p.key,p.label]));
  return `<div class="sec-card tc" id="tc-form">
    <div class="nlp-head">
      <div><h3>Free Trade Case</h3>
        <p class="muted">One free case per verified trader: three face-down cards, every card pays. Shown as a banner on Challenges and a card in Rewards.
          Direct link for campaigns: <code>/portal?case=1</code> (sign-up keeps it). Codes are personal, one-time and valid ${t.code_days||30} days.</p></div>
      <label class="nlp-sw"><span>${c.on?'On':'Off'}</span><label class="switch"><input type="checkbox" id="tc-on" ${c.on?'checked':''}
        onchange="this.closest('.nlp-sw').firstElementChild.textContent=this.checked?'On':'Off'"><i></i></label></label>
    </div>
    <div class="tbl-wrap rtbl-wrap tc-wrap"><table class="tbl rtbl tc-tbl">
      <thead><tr><th>Prize (shown to traders)</th><th>Type</th><th>Value</th><th>Weight</th><th class="num">Odds</th><th class="no-sort"></th></tr></thead>
      <tbody id="tc-rows">${(c.prizes||[]).map(p=>({...p,auto:p.label===tcEtykieta(p)})).map(tcWiersz).join('')}</tbody>
    </table></div>
    <div class="nlp-foot">
      <button type="button" class="btn-o sm" id="tc-add" onclick="tcDodaj()" ${(c.prizes||[]).length>=(t.max_prizes||12)?'disabled':''}>+ Add prize</button>
      <span class="muted tc-hint">Odds = weight ÷ total weight. A free challenge whose plan is taken off sale drops out of the pool. Free challenges can only drop for clients with a paid order; everyone else draws from the remaining prizes.</span>
      <button type="button" class="btn-p sm" onclick="tcZapisz(this)">Save case</button>
    </div>
    <div class="tc-stats">
      <div class="tc-kpi"><b class="mono">${fmt0(st.opened||0)}</b><span>case${st.opened===1?'':'s'} opened</span></div>
      <div class="tc-per">${(st.per_prize||[]).length?(st.per_prize||[]).map(p=>
        `<span class="tc-chip">${esc(nazwa[p.key]||p.label)} <b class="mono">${fmt0(p.count)}</b></span>`).join('')
        :'<span class="muted" style="font-size:12.5px">Nobody has opened a case yet.</span>'}</div>
    </div>
    ${(st.recent||[]).length?`<h4 class="tc-sub">Recent openings</h4>
    <div class="tbl-wrap tw-sm rtbl-wrap"><table class="tbl rtbl">
      <thead><tr><th>Trader</th><th>Prize</th><th>Opened</th></tr></thead>
      <tbody>${st.recent.map(r=>`<tr>
        <td class="rt-main" data-l="Trader">${esc(r.email)}</td>
        <td data-l="Prize">${esc(r.prize)}${r.type==='account'&&r.account_id?` <span class="muted">· account #${r.account_id}</span>`:''}</td>
        <td class="muted" data-l="Opened" data-sort="${esc(r.opened_at||'')}">${r.opened_at?dstr(r.opened_at):'—'}</td></tr>`).join('')}
      </tbody></table></div>`:''}
  </div>`;
}
async function offerCreate(){
  const scope=$('of-scope').value;
  const keys=[...document.querySelectorAll('.of-key:checked')].map(c=>c.value);
  const ends=$('of-ends').value;
  const pct=parseFloat($('of-pct').value);
  if(!(pct>0&&pct<=90)){toast('Discount must be between 0 and 90%','err');return}
  if(scope==='keys'&&!keys.length){toast('Tick at least one plan','err');return}
  if(!ends){toast('Pick an end date','err');return}
  if(new Date(ends)<=new Date()){toast('End date must be in the future','err');return}
  const body={discount_pct:pct,scope,
    plan_keys:scope==='keys'?keys:null,
    trader_email:$('of-email').value.trim()||null,
    ends_at:new Date(ends).toISOString(),
    title:$('of-title').value.trim()||null,
    single_use:$('of-single').checked,
    send_email:$('of-mail').checked,send_push:$('of-push').checked,email_template:$('of-tpl').value};
  try{
    const r=await api('/api/admin/offers',{method:'POST',body:JSON.stringify(body)});
    toast(r.queued?'Offer created — notifications are going out in the background'
      :`Offer created${r.emailed?` — ${r.emailed} e-mail${r.emailed===1?'':'s'} sent`:''}${r.skipped_optout?` (${r.skipped_optout} opted out)`:''}`);
    VIEWS.offers();
  }catch(e){toast(e.message,'err')}
}
async function offerCancel(id){
  if(!await askConfirm({title:'Cancel this offer?',danger:true,ok:'Cancel offer',
    body:'The discount disappears from the store and checkout immediately. Orders already paid keep their price.'}))return;
  try{await api(`/api/admin/offers/${id}/cancel`,{method:'POST'});toast('Offer cancelled');VIEWS.offers()}
  catch(e){toast(e.message,'err')}
}
async function offerNotify(id){
  if(!await askConfirm({title:'Send notifications again?',ok:'Send',
    body:'Sends the e-mail and push about this offer to everyone it covers. Traders who opted out of marketing are skipped.'}))return;
  try{
    const r=await api(`/api/admin/offers/${id}/notify`,{method:'POST',
      body:JSON.stringify({send_email:true,send_push:true})});
    toast(r.queued?'Notifications are going out in the background'
      :`Sent — ${r.emailed||0} e-mail${(r.emailed||0)===1?'':'s'}, ${r.pushed||0} push${(r.pushed||0)===1?'':'es'}${r.skipped_optout?`, ${r.skipped_optout} opted out`:''}`);
  }catch(e){toast(e.message,'err')}
}

/* ---------- objective lines on the slide-over chart (same as the portal) ---------- */
function objLinesOn(){try{return localStorage.getItem('pf_obj_lines')!=='off'}catch(e){return true}}
function setObjLinesAdmin(on){
  try{localStorage.setItem('pf_obj_lines',on?'on':'off')}catch(e){}
  document.querySelectorAll('.seg-mini button').forEach(b=>b.classList.toggle('on',(b.dataset.on==='1')===on));
  drawAdminChart();
}
function adminDetailLines(){
  const a=window._oAcc; if(!a)return [];
  const m=a.metrics||{},th=chartTheme(),L=[];
  if(m.target_equity)L.push({y:m.target_equity,label:'Target',color:th.green});
  if(m.daily_floor)L.push({y:m.daily_floor,label:'Daily loss limit',color:th.gold});
  if(m.overall_floor)L.push({y:m.overall_floor,label:'Max loss',color:th.red});
  L.push({y:a.initial_balance,label:'Account size',color:th.dim});
  return L;
}
function drawAdminChart(){
  const a=window._oAcc,c=(a&&a.equity_curve)||[];
  if(window._oChart){window._oChart.destroy();window._oChart=null}
  if(!document.getElementById('o-chart')||c.length<2)return;
  window._oChart=new Chart($('o-chart'),equityChartConfig(c,{lines:objLinesOn()?adminDetailLines():[]}));
}
function bar(label,pct,danger,suffix){const p=Math.min(100,Math.max(0,pct||0));
  const cls=danger?(p>=100?'bad':p>=70?'warn':'mid'):'ok';
  return `<div><div class="prog-top"><span>${label}</span><b>${suffix||''} · ${(pct||0).toFixed(1)}%</b></div>
    <div class="prog-bar"><i class="${cls}" style="width:${p}%"></i></div></div>`}

async function startBot(id){
  const body={style:$('bot-style').value,
    target_pct:parseFloat($('bot-target').value||'0')||0};
  try{await api(`/api/admin/accounts/${id}/bot`,{method:'POST',body:JSON.stringify(body)});
    toast('🤖 Trade BOT started. The dashboard starts filling on the next poller tick.','ok',8000);
    openAccount(id);
  }catch(e){toast('Error: '+e.message,'err')}
}
/* ---------- account timeline (orders, payments, breaches, payouts) ---------- */
async function renderHistory(id){
  const el=$('hist-card'); if(!el)return;
  let d; try{d=await api(`/api/accounts/${id}/history`)}catch(e){
    el.innerHTML='<h3 style="font-size:15px">History</h3>'
      +`<p class="muted" style="font-size:12.5px">Could not load: ${esc(e.message)}</p>`;return}
  const ic={order:'🧾',payment:'💳',breach:'⛔',payout:'💸',account:'🏁'};
  el.innerHTML=`<h3 style="font-size:15px;margin-bottom:10px">History</h3>`
    +((d.items||[]).length?d.items.map(i=>`
      <div class="kv" style="align-items:flex-start">
        <span style="white-space:nowrap" class="muted">${dstr(i.ts)}</span>
        <b style="text-align:right;font-weight:500">${ic[i.kind]||'·'} ${esc(i.label)}</b>
      </div>`).join('')
      :'<p class="muted" style="font-size:12.5px">Nothing recorded yet.</p>');
}

/* ---------- dziennik klienta (kto, kiedy, co robił) ---------- */
const JRN_ICO={login:'🔑',view:'👀',order:'🧾',payment:'💳',breach:'⛔',payout:'💸',
  account:'🏁',ticket:'🎫',telemetry:'⚡'};
function journalChips(t){
  const chips=[];
  if(t.awaiting_claim)chips.push('<span class="status pending"><span class="dot"></span>awaiting claim</span>');
  else if(t.claimed_at)chips.push(`<span class="status passed"><span class="dot"></span>claimed ${dstr(t.claimed_at)}</span>`);
  if(t.invited_at)chips.push(`<span class="chip">invite sent ${dstr(t.invited_at)}</span>`);
  if(t.logged_in_today)chips.push('<span class="status funded"><span class="dot"></span>signed in today</span>');
  else if(t.last_login_at)chips.push(`<span class="chip">last sign-in ${dstr(t.last_login_at)}</span>`);
  else chips.push('<span class="status failed"><span class="dot"></span>never signed in</span>');
  chips.push(`<span class="chip">${t.logins_7d||0} sign-in${t.logins_7d===1?'':'s'} in 7 days</span>`);
  if(t.last_seen_at&&t.last_seen_at!==t.last_login_at)chips.push(`<span class="chip">last seen ${dstr(t.last_seen_at)}</span>`);
  if(t.kyc_status)chips.push(`<span class="chip">KYC <b>${esc(t.kyc_status)}</b></span>`);
  if(t.kyc_requested_at)chips.push(`<span class="chip">KYC asked ${dstr(t.kyc_requested_at)}</span>`);
  if(t.kyc_locked&&t.kyc_status!=='approved')chips.push('<span class="status failed"><span class="dot"></span>portal paused</span>');
  return `<div class="chip-row" style="margin-bottom:12px">${chips.join('')}</div>`;
}
/* Prosba o weryfikacje wysylana z reki. Klient, ktory przeszedl ewaluacje i nigdy
   nie wszedl w zakladke KYC, nie dostaje od nas w tej sprawie ZADNEGO maila —
   wychodzi to dopiero przy wniosku o wyplate, ktory trzeba wtedy odrzucic.
   Dziala takze przed funded: prosba sama otwiera weryfikacje temu klientowi
   (`kyc_requested_at` po stronie serwera). Przycisku nie ma tylko przy
   pending/approved, bo dokumenty juz sa i nie ma o co prosic. */
function kycAskBtn(t,gdzie){
  if(!t||t.kyc_status==='approved'||t.kyc_status==='pending')return '';
  return `<button class="btn-o sm" style="margin-top:10px" onclick="requestKyc(${t.id},'${jsq(t.email||'')}','${gdzie}')">`
    +`${t.kyc_requested_at?'Ask for verification again':'Ask for verification'}</button>`;
}
async function requestKyc(tid,email,gdzie){
  if(!await askConfirm({title:'Ask this client to verify their identity?',
    body:'They get an e-mail with a link to the Verification tab, and it opens '
      +'verification for them — also before their first funded account.',
    ok:'Send the request'}))return;
  try{await api(`/api/admin/kyc/${tid}/request`,{method:'POST'});
    toast('Verification request sent.','ok');
    /* Odswiezamy TE szuflade, z ktorej padlo klikniecie: karta klienta i dziennik
       renderuja sie do tego samego overlaya, wiec zgadywanie zamienialoby jedna
       w druga. */
    if(gdzie==='journal')openTraderJournal(tid,email); else renderClientCard(tid,email);
  }catch(e){toast('Error: '+e.message,'err')}
}
function journalTimeline(items){
  if(!(items||[]).length)return '<p class="muted" style="font-size:12.5px">Nothing recorded yet.</p>';
  /* Data raz, nad grupą wpisów — sto wierszy z pełnym timestampem czyta się
     gorzej niż dzień jako nagłówek i sama godzina przy wpisie. */
  let out='',dzien='';
  for(const i of items){
    const w=wawIso(i.ts||'');
    const d=w.slice(0,10);
    if(d!==dzien){dzien=d;out+=`<div class="muted" style="font-size:11.5px;letter-spacing:.04em;text-transform:uppercase;margin:14px 0 4px">${dstr(i.ts).split(',')[0]||d}</div>`}
    out+=`<div class="kv" style="align-items:flex-start">
      <span style="white-space:nowrap" class="muted">${w.slice(11,16)}</span>
      <b style="text-align:right;font-weight:500">${JRN_ICO[i.kind]||'·'} ${esc(i.label)}</b>
    </div>`;
  }
  return out;
}
/* Podgląd portalu oczami klienta: token sesji z panelu, otwierany w nowej
   karcie. Token idzie w URL-u i portal chowa go do sessionStorage — sesja
   właściciela w localStorage zostaje nietknięta (wspólny origin!). */
async function impersonate(tid){
  try{
    const r=await api(`/api/admin/traders/${tid}/impersonate`,{method:'POST'});
    window.open('/portal?impersonate=1#imp='+encodeURIComponent(r.token),'_blank');
  }catch(e){toast('Error: '+e.message,'err')}
}
async function renderClientCard(tid,email){
  const el=$('client-card'); if(!el)return;
  let d; try{d=await api(`/api/admin/traders/${tid}/journal`)}catch(e){
    el.innerHTML='<h3 style="font-size:15px">Client</h3>'
      +`<p class="muted" style="font-size:12.5px">Could not load: ${esc(e.message)}</p>`;return}
  const t=d.trader||{};
  el.innerHTML=`<h3 style="font-size:15px;margin-bottom:10px">Client</h3>
    ${journalChips(t)}
    <div class="kv"><span>E-mail</span><b>${esc(t.email||email||'—')}</b></div>
    <div class="kv"><span>Signed up</span><b>${t.created_at?dstr(t.created_at):'—'}</b></div>
    <div style="margin-top:12px">${msgRow(tid)}</div>
    <div style="display:flex;gap:8px;flex-wrap:wrap">
      <button class="btn-o sm" style="margin-top:10px" onclick="openTraderJournal(${tid},'${jsq(t.email||email||'')}')">Full activity journal</button>
      <button class="btn-o sm" style="margin-top:10px" onclick="impersonate(${tid})">View portal as client</button>
      ${kycAskBtn(t,'card')}
    </div>`;
}
/* „Message" w dzienniku (Activity) i na karcie Client (Accounts): te same okna
   co w Clients — e-mail i Telegram z szablonami. Okna biora klienta z listy
   Clients (tam jest uchwyt Telegrama z leada i `awaiting_claim` pod
   zaproszenie), a z tych zakladek lista moze jeszcze nie byc wczytana — wtedy
   dociagamy ja raz, tym samym filtrem importu. */
const msgRow=tid=>`<div class="jrn-msg"><span class="muted">Message</span>
    <button class="btn-p sm" onclick="jrnMessage(${tid},'mail')"
      title="E-mail from the platform or Forex Passing address — templates, or resend the portal invite / password link">E-mail</button>
    <button class="btn-p sm" onclick="jrnMessage(${tid},'tg')"
      title="Open a Telegram chat from your own account with a template ready to send">Telegram</button></div>`;
async function jrnMessage(tid,kanal){
  if(!(window._clients||[]).some(x=>x.id===tid)){
    try{window._clients=await api('/api/admin/traders'+impQ())}
    catch(e){toast('Error: '+e.message,'err');return}
  }
  if(!(window._clients||[]).some(x=>x.id===tid)){toast('This client cannot be messaged from the panel.','err');return}
  return kanal==='tg'?openTgComposer(tid):openClientMail(tid);
}
async function openTraderJournal(tid,email){
  let d; try{d=await api(`/api/admin/traders/${tid}/journal`)}catch(e){toast('Error: '+e.message,'err');return}
  const t=d.trader||{};
  openOver(`Journal · ${t.email||email||('trader #'+tid)}`,
    journalChips(t)
    +msgRow(tid)
    +`<div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn-o sm" onclick="impersonate(${tid})">View portal as client</button>${kycAskBtn(t,'journal')}</div>`
    +`<p class="muted" style="font-size:12.5px;margin:2px 0">Everything this client did — sign-ins, portal visits, orders, payouts, tickets — newest first.</p>`
    +journalTimeline(d.items));
}

/* Zakladka Activity: te same dane co karta Client, ale dla WSZYSTKICH naraz —
   filtry odpowiadaja na pytania dzialu („kto nie odebral konta?", „kto zamilkl?")
   bez klikania po kolei w kazde konto. */
/* Ruch liczy sie po LAST SEEN (kazde otwarcie portalu z zapamietana sesja),
   nie po logowaniu: kto wbija na strone bez logowania, tez jest aktywny.
   Logowanie zostaje osobna kolumna z wlasnym zielonym „today". */
const JRN_FILTERS=[
  ['all','All',()=>true],
  ['today','Active today',t=>t.seen_today],
  ['awaiting','Awaiting claim',t=>t.awaiting_claim],
  ['never','Never seen',t=>!t.last_seen_at],
  ['quiet','Quiet 7+ days',t=>t.last_seen_at&&!t.active_days_7d],
];
function renderActivity(){
  const all=window._jrn||[];
  const f=window._jrnFilter||'all';
  const q=(window._jrnQ||'').toLowerCase();
  const test=(JRN_FILTERS.find(x=>x[0]===f)||JRN_FILTERS[0])[2];
  /* Ten sam checkbox i ten sam werdykt co w Clients (`origin` z backendu) —
     odznaczony chowa tych samych ludzi z tego samego powodu. */
  const kraj=COUNTRY_FILTER;
  const rows=all.filter(t=>test(t)&&(FREE_SHOWN||!isFreeOrigin(t))&&pasujeKraj(t,kraj)&&(!q||[t.email,t.full_name]
    .some(x=>String(x||'').toLowerCase().includes(q))));
  const ukryci=FREE_SHOWN?0:all.filter(isFreeOrigin).length;
  const chip=t=>t.awaiting_claim
    ?'<span class="status pending"><span class="dot"></span>awaiting claim</span>'
    :(t.claimed_at?'<span class="status passed"><span class="dot"></span>claimed</span>'
                  :'<span class="muted">—</span>');
  const login=t=>t.logged_in_today
    ?'<span class="status funded"><span class="dot"></span>today</span>'
    :(t.last_login_at?dstr(t.last_login_at)
      :'<span class="status failed"><span class="dot"></span>never</span>');
  $('view').innerHTML=`<div class="toolbar">
      ${searchBox('jrn-q','_jrnQ','renderActivity','Search name or email…')}
      <div class="tb-filters"><div class="seg">${JRN_FILTERS.map(([k,l])=>
        `<button class="${f===k?'on':''}"${k==='all'?' data-all="1"':''}
          onclick="window._jrnFilter='${f===k?'all':k}';renderActivity()">${l}</button>`).join('')}</div>
      ${freeCheckbox()}
      ${countrySelect(all,'renderActivity')}
      <span class="count-pill">${rows.length} of ${all.length}${
        ukryci?` · <span class="muted">${ukryci} free hidden</span>`:''}${impPill()}</span></div>
    </div>`
    +(rows.length?`<div class="tbl-wrap rtbl-wrap"><table class="tbl sortable rtbl" data-tkey="admin.activity">
      <thead><tr><th>Client</th><th>Claim</th><th>Last sign-in</th><th>7 days</th><th>Last seen</th><th>Accounts</th><th>KYC</th></tr></thead>
      <tbody>${rows.map(t=>`<tr class="clickable" onclick="openTraderJournal(${t.id},'${jsq(t.email||'')}')">
        <td class="rt-main" data-l="Client">${esc(t.full_name||'—')}<div class="muted" style="font-size:11.5px">${esc(t.email)}${freeChip(t)}</div></td>
        <td data-l="Claim" data-sort="${t.awaiting_claim?0:(t.claimed_at?2:1)}">${chip(t)}</td>
        <td data-l="Last sign-in" data-sort="${esc(t.last_login_at||'')}">${login(t)}</td>
        <td class="muted" data-l="7 days" data-sort="${t.active_days_7d||0}" title="Days with any activity in the last 7 (portal opened, not just signed in)${t.logins_7d?' · '+t.logins_7d+' sign-in'+(t.logins_7d>1?'s':''):''}">${t.active_days_7d?t.active_days_7d+(t.active_days_7d>1?' days':' day'):'—'}</td>
        <td class="muted" data-l="Last seen" data-sort="${esc(t.last_seen_at||'')}">${t.last_seen_at?dstr(t.last_seen_at):'—'}</td>
        <td class="muted" data-l="Accounts" data-sort="${t.accounts}">${t.accounts||'—'}</td>
        <td class="muted" data-l="KYC">${esc(t.kyc_status||'—')}</td></tr>`).join('')}
      </tbody></table></div>`
    :`<div class="empty"><h3>${q||f!=='all'?'No clients match':'No clients yet'}</h3><p>${
      q||f!=='all'?'Clear the search or pick another filter.':'Client accounts show up here as they appear.'}</p></div>`);
}

/* Zakladka Clients: katalog WSZYSTKICH zarejestrowanych i to, co mozna im
   wyslac. Klient byl dotad widoczny tylko przez slad, ktory po sobie zostawil —
   leada z formularza, zamowienie albo konto. Kto zalozyl konto sam z portalu,
   nie mial zadnego z tych trzech i nie pojawial sie w panelu nigdzie, wiec nie
   dalo sie mu wystawic linku do platnosci. Activity odpowiada na „kto sie
   loguje", ta lista na „co moge z nim zrobic". */
const CLI_FILTERS=[
  ['all','All',()=>true],
  ['bought','Bought',t=>(t.paid_usd||0)>0],
  ['noacc','No account yet',t=>!t.accounts],
  ['kyc','KYC pending',t=>t.kyc_status==='pending'],
  ['credits','Has credits',t=>t.credits_usd>0],
  ['held','Held',t=>t.signup_hold],
];
/* Nalot rejestracji: konta zalozone w jego trakcie maja `signup_hold` — bez
   darmowej Trade Case i maili marketingowych, dopoki admin ich nie zwolni.
   Pasek widac, gdy nalot trwa albo zostaly wstrzymane konta do przejrzenia. */
function surgeBar(shown){
  const s=window._surge;
  if(!s||!(s.active||s.held))return '';
  const held=(window._cliFilter==='held'),n=shown.length;
  return `<div class="sec-card card-sm" style="border-color:var(--gold-line);background:var(--gold-bg);margin-bottom:14px">
    <h3>${s.active?'Signup surge in progress':'Accounts held after a signup surge'}</h3>
    <p class="muted" style="font-size:12.5px;margin:4px 0 10px">${s.active
      ?`${s.last_15min} sign-ups in the last 15 minutes, ${s.last_hour} in the last hour. New accounts still work, but they are put on hold.`
      :'The surge is over.'} <b>${s.held}</b> ${s.held===1?'account is':'accounts are'} on hold: no free Trade Case, no welcome or marketing e-mail until you release ${s.held===1?'it':'them'}.</p>
    <div style="display:flex;gap:8px;flex-wrap:wrap">
      ${held?`<button class="btn-p sm" ${n?'':'disabled'} onclick="heldAct('release')">Release ${n} shown</button>
        <button class="btn-o sm" ${n?'':'disabled'} style="border-color:var(--red-line);color:var(--red)" onclick="heldAct('delete')">Delete ${n} shown</button>`
        :`<button class="btn-p sm" onclick="window._cliFilter='held';renderClients()">Review held accounts</button>`}
      ${s.active?`<button class="btn-o sm" onclick="endSurge()" title="Stops putting new accounts on hold. Accounts already held stay held.">End surge now</button>`:''}
    </div></div>`;
}
async function heldAct(what){
  const ids=(window._heldShown||[]);
  if(!ids.length)return;
  const del=what==='delete';
  if(!await askConfirm(del
    ?{title:`Delete ${ids.length} held account${ids.length===1?'':'s'} and ALL their data?`,
      body:'Removes every held account in this list for good. Accounts with a paid order are kept. <b>This cannot be undone.</b>',
      ok:'Delete them',danger:true,requireText:'DELETE'}
    :{title:`Release ${ids.length} held account${ids.length===1?'':'s'}?`,
      body:'They get the free Trade Case and marketing e-mail like any other client.',ok:'Release'}))return;
  try{
    const r=await api('/api/admin/signup-hold/'+what,{method:'POST',body:JSON.stringify({ids})});
    toast(del?`${r.deleted} deleted`+(r.kept_paying?`, ${r.kept_paying} kept (paid order)`:''):`${r.released} released`,'ok',7000);
    go('clients');
  }catch(e){toast(e.message,'err')}
}
async function endSurge(){
  if(!await askConfirm({title:'End the signup surge now?',
    body:'New accounts stop being put on hold for at least an hour. Accounts already held stay held until you release or delete them.',ok:'End surge'}))return;
  try{await api('/api/admin/signup-surge/end',{method:'POST'});go('clients')}catch(e){toast(e.message,'err')}
}
function renderClients(){
  const all=window._clients||[];
  const f=window._cliFilter||'all';
  const q=(window._cliQ||'').toLowerCase(), qf=fold(q);
  const test=(CLI_FILTERS.find(x=>x[0]===f)||CLI_FILTERS[0])[2];
  /* Desk liczy backend z leada dopasowanego po mailu — patrz /api/admin/traders.
     Klient bez leada (rejestracja wprost z portalu) nie ma desku i zostaje na
     liście niezależnie od checkboxa: nie przyszedł z darmowego lejka. */
  const kraj=COUNTRY_FILTER;
  const rows=all.filter(t=>test(t)&&(FREE_SHOWN||!isFreeOrigin(t))&&pasujeKraj(t,kraj)&&
    (!q||fold(t.email).includes(qf)||fold(t.full_name).includes(qf)));
  const ukryci=FREE_SHOWN?0:all.filter(isFreeOrigin).length;
  const cap=capList(rows,'_cliAll','renderClients');
  window._heldShown=rows.filter(t=>t.signup_hold).map(t=>t.id);
  $('view').innerHTML=surgeBar(window._heldShown)+`<div class="toolbar">
      ${searchBox('cli-q','_cliQ','renderClients','Search name or email…')}
      <div class="tb-filters"><div class="seg">${CLI_FILTERS.map(([k,l])=>
        `<button class="${f===k?'on':''}"${k==='all'?' data-all="1"':''}
          onclick="window._cliFilter='${f===k?'all':k}';renderClients()">${l}</button>`).join('')}</div>
      ${freeCheckbox()}
      ${countrySelect(all,'renderClients')}
      <span class="count-pill">${rows.length} of ${all.length}${
        ukryci?` · <span class="muted">${ukryci} free hidden</span>`:''}${impPill()}</span></div>
    </div>`
    +(rows.length?`<div class="tbl-wrap tw-wide rtbl-wrap"><table class="tbl sortable rtbl" data-tkey="admin.clients">
      <thead><tr><th>Joined</th><th>Client</th><th>Accounts</th><th>KYC</th>
        <th>Credits</th><th>Actions</th></tr></thead>
      <tbody>${cap.rows.map(t=>`<tr>
        <td class="muted" data-l="Joined" data-sort="${esc(t.created_at||'')}">${t.created_at?dstr(t.created_at):'—'}</td>
        <td class="rt-main" data-l="Client">${esc(t.full_name||'—')}
          ${t.awaiting_claim?'<span class="status pending" style="margin-left:6px"><span class="dot"></span>awaiting claim</span>':''}
          ${t.signup_hold?'<span class="status pending" style="margin-left:6px" title="Signed up during a signup surge: no free Trade Case or marketing e-mail until released"><span class="dot"></span>held</span>':''}
          <div class="muted" style="font-size:11.5px">${esc(t.email)}${freeChip(t)}</div>
          ${t.referred_count?`<div class="muted" style="font-size:var(--fs-cap)" title="Traders who signed up with this client's referral code">brought ${t.referred_count}</div>`:''}</td>
        <td class="muted" data-l="Accounts" data-sort="${t.accounts}">${t.accounts||'—'}</td>
        <td data-l="KYC">${t.kyc_status&&t.kyc_status!=='none'
          ?`<span class="status ${t.kyc_status==='approved'?'funded':t.kyc_status==='rejected'?'failed':'pending'}"><span class="dot"></span>${esc(t.kyc_status)}</span>`
          :'<span class="muted">—</span>'}</td>
        <td class="num" data-l="Credits" data-sort="${t.credits_usd}">${t.credits_usd?'$'+fmt(t.credits_usd):'<span class="muted">—</span>'}</td>
        <td class="rt-acts" style="white-space:nowrap">
          <button class="btn-p sm" onclick="openManualOrder(${t.id})"
            title="New order for this client — pick the plan, then copy a card payment link or take crypto">Sell / pay link</button>
          <button class="btn-o sm" onclick="openClientMail(${t.id})"
            title="Write to them from the platform address — or resend the portal invite / password link">E-mail</button>
          <button class="btn-o sm" onclick="openTgComposer(${t.id})"
            title="${t.telegram?'Open a Telegram chat with @'+esc(t.telegram)+' from your own account, text ready to send':'Write to them on Telegram from your own account — you will need their handle'}">Telegram</button>
          <button class="btn-o sm" onclick="openTraderJournal(${t.id},'${jsq(t.email||'')}')"
            title="Everything this client did — sign-ins, orders, payouts, tickets">Journal</button>
          <button class="btn-o sm" onclick="impersonate(${t.id})"
            title="Open the portal the way this client sees it">View as client</button></td></tr>`).join('')}
      </tbody></table></div>${cap.more}`
    :`<div class="empty"><h3>${q||f!=='all'?'No clients match':'No clients yet'}</h3><p>${
      q||f!=='all'?'Clear the search or pick another filter.'
        :'Everyone who signs up — on their own or through an order — shows up here.'}</p></div>`);
}

/* ---------- achievement certificates ---------- */
async function renderCerts(id){
  const el=$('cert-card'); if(!el)return;
  let list; try{list=await api(`/api/admin/accounts/${id}/certificates`)}catch(e){
    el.innerHTML='<h3 style="font-size:15px">Certificates</h3>'
      +`<p class="muted" style="font-size:12.5px">Could not load: ${esc(e.message)}</p>`;return}
  el.innerHTML=`<h3 style="font-size:15px;margin-bottom:10px">Certificates</h3>
    ${list.map(c=>`<div class="kv" style="align-items:center;flex-wrap:wrap;row-gap:6px">
      <span>${esc(c.label)}</span>
      <span style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;justify-content:flex-end;row-gap:6px">
        ${c.url
          ? `<a class="btn-o sm" href="${c.url}" target="_blank">Open</a>
             <button class="btn-o sm" onclick="copyCert('${location.origin}${c.url}')">Copy link</button>`
          : c.available
            ? `<button class="btn-p sm" onclick="makeAchievementCert(${id},'${c.kind}')">Issue</button>`
            : `<span class="muted" style="font-size:12px">not reached yet</span>`}
      </span></div>`).join('')}
    <p class="muted" style="font-size:12px;margin-top:10px;line-height:1.55">
      Each stage gets its own document with its own verifiable number. A certificate can only be
      issued for a stage the account actually reached. Move the phase first if you need it earlier.</p>`;
}
async function makeAchievementCert(id,kind){
  try{const r=await api(`/api/admin/accounts/${id}/certificate`,{method:'POST',body:JSON.stringify({kind})});
    toast(`Certificate issued: ${location.origin}${r.url}`,'ok',9000); renderCerts(id);
  }catch(e){toast('Error: '+e.message,'err')}
}

/* ---------- shared confirmation ----------
   Pytanie w oknie PANELU, nie przegladarki. Natywny confirm() przedstawial sie
   jako "Komunikat ze strony protradersfunding.com", mial przyciski w jezyku
   systemu i wygladal identycznie dla skasowania klienta i dla zatrzymania bota
   — czyli nie niosl zadnej informacji o wadze decyzji.

   `requireText` zastepuje osobny prompt(): przy operacjach nieodwracalnych
   admin wpisuje slowo w TYM SAMYM oknie, zamiast odpowiadac na dwa systemowe
   monity pod rzad. Zwraca Promise<bool>. */
function askConfirm({title,body,ok='Confirm',cancel='Cancel',danger=false,requireText=null}){
  return new Promise(resolve=>{
    const w=document.createElement('div');
    w.className='modal-wrap'; w.id='ask-modal';
    let zamkniete=false;
    const koniec=v=>{
      if(zamkniete)return; zamkniete=true;
      document.removeEventListener('keydown',klawisz);
      w.remove(); resolve(v);
    };
    const klawisz=e=>{if(e.key==='Escape')koniec(false)};
    w.onclick=e=>{if(e.target===w)koniec(false)};
    w.innerHTML=`<div class="modal" onclick="event.stopPropagation()" role="dialog" aria-modal="true">
      <div class="modal-head"><h3>${esc(title)}</h3>
        <button class="icon-btn" id="ask-x" aria-label="Close">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div>
      <p class="muted" style="font-size:12.5px;line-height:1.6;margin:2px 0 14px">${body}</p>
      ${requireText?`<input class="inp" id="ask-txt" autocomplete="off" spellcheck="false"
        placeholder="Type ${esc(requireText)} to confirm" style="margin-bottom:14px">`:''}
      <div style="display:flex;gap:10px;flex-wrap:wrap">
        <button class="${danger?'btn-danger':'btn-p'}" id="ask-ok"${requireText?' disabled':''}>${esc(ok)}</button>
        <button class="btn-o" id="ask-no">${esc(cancel)}</button>
      </div></div>`;
    document.body.appendChild(w);
    const bOk=w.querySelector('#ask-ok');
    bOk.onclick=()=>koniec(true);
    w.querySelector('#ask-no').onclick=()=>koniec(false);
    w.querySelector('#ask-x').onclick=()=>koniec(false);
    if(requireText){
      const inp=w.querySelector('#ask-txt');
      inp.oninput=()=>{bOk.disabled=inp.value.trim().toUpperCase()!==requireText.toUpperCase()};
      inp.onkeydown=e=>{if(e.key==='Enter'&&!bOk.disabled)koniec(true)};
      inp.focus();
    }else{
      bOk.focus();
    }
  });
}

/* ---------- shared reason picker ----------
   Every admin action that needs a trader-facing reason goes through this modal:
   pick a preset from the list or choose Custom… and type your own.
   Resolves with the reason string, or null when the admin cancels. */
function askReason(opts){
  return new Promise(resolve=>{
    const box=document.createElement('div');
    box.id='reason-modal';box.className='modal-wrap';
    const done=v=>{box.remove();resolve(v)};
    box.innerHTML=`<div class="modal" onclick="event.stopPropagation()">
      <div class="modal-head"><h3>${opts.title}</h3>
        <button class="icon-btn" id="rs-x" aria-label="Close">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div>
      ${opts.hint?`<p class="muted" style="font-size:12.5px;margin-bottom:14px">${opts.hint}</p>`:''}
      <div class="stack">
        <div><label class="muted" style="font-size:12px">${opts.label||'Reason (shown to the trader)'}</label>
          <select id="rs-sel" class="inp">
            ${opts.presets.map(p=>`<option>${p}</option>`).join('')}
            <option value="__custom__">Custom…</option></select></div>
        <textarea id="rs-txt" class="inp hidden" rows="3" maxlength="200"
          placeholder="Write your own reason"></textarea>
        <button class="btn-p lg" style="width:100%${opts.danger?';background:var(--red)':''}"
          id="rs-go">${opts.confirmLabel||'Confirm'}</button>
        ${opts.altLabel?`<button class="btn-o lg" style="width:100%;color:var(--red);border-color:var(--red)"
          id="rs-alt" title="${opts.altTitle||''}">${opts.altLabel}</button>`:''}
      </div></div>`;
    box.onclick=()=>done(null);
    box.querySelector('#rs-x').onclick=()=>done(null);
    const sel=box.querySelector('#rs-sel'),txt=box.querySelector('#rs-txt');
    sel.onchange=()=>{const c=sel.value==='__custom__';
      txt.classList.toggle('hidden',!c); if(c)txt.focus()};
    /* Z altLabel wynik to {reason, alt} — alt=true po drugim przycisku.
       Bez altLabel zostaje sam string, jak dla dotychczasowych wywolan. */
    const wybierz=alt=>{
      const custom=sel.value==='__custom__';
      const v=custom?(txt.value||'').trim():sel.value;
      if(custom&&!v){txt.focus();return}
      done(opts.altLabel?{reason:v,alt}:v)};
    box.querySelector('#rs-go').onclick=()=>wybierz(false);
    if(opts.altLabel)box.querySelector('#rs-alt').onclick=()=>wybierz(true);
    document.body.appendChild(box);
  });
}

/* ---------- payouts + certificates ---------- */
/* `copytrading` decyduje o dwóch podpowiedziach, nie o uprawnieniu — serwer
   i tak odrzuca te powody dla konta z dodatkiem (main.py). Chodzi o to, żeby
   panel nie proponował kliknięcia, które zaraz odbije się z błędem: trader
   z add-onem MA na piśmie zgodę na kopiowanie między swoimi kontami i na wiele
   urządzeń, więc breach za to jest naszym błędem, nie jego. „Account sharing"
   znika z listy razem z nimi, bo w tej sytuacji jest mylące — oddanie
   poświadczeń komuś obcemu dalej jest zakazane i wtedy trzeba to napisać
   wprost, własnymi słowami. */
async function breachAccount(id,login,copytrading){
  const powody=['Daily loss limit exceeded','Maximum drawdown exceeded',
    'Prohibited trading strategy','Using an EA without the EA Allowed add-on',
    'News trading violation','Account sharing','Closed by the risk desk'];
  const breachReason=await askReason({
    title:login?`Breach account ${esc(login)}`:'Breach this account',danger:true,confirmLabel:'Breach account',
    hint:'The account is closed as <b>failed</b> and the reason below is shown to the trader in the portal and by e-mail.'
      +(copytrading?'<br><b>This account holds the EA Allowed add-on</b> — EAs, copying between the trader\'s own accounts and using more than one device are allowed on it.':''),
    presets:copytrading?powody.filter(p=>!/copy trading|account sharing|\bEA\b/i.test(p)):powody});
  if(breachReason===null)return;   // Cancel
  try{const r=await api(`/api/admin/accounts/${id}/breach`,{method:'POST',
      body:JSON.stringify({reason:breachReason})});
    toast(`Account closed: ${r.reason}`,'ok',8000); openAccount(id);
  }catch(e){toast('Error: '+e.message,'err')}
}

async function setPhase(id,phase){
  const phaseNames={eval_1:'Phase 1',eval_2:'Phase 2',funded:'Funded'};
  if(!await askConfirm({title:`Move this account to ${phaseNames[phase]}?`,
    body:'Balance, drawdown and the trading-day counter reset, same as an automatic promotion.',
    ok:`Move to ${phaseNames[phase]}`}))return;
  try{await api(`/api/admin/accounts/${id}/phase`,{method:'POST',body:JSON.stringify({phase})});
    toast(`Account moved to ${phaseNames[phase]}.`,'ok'); openAccount(id);
  }catch(e){toast('Error: '+e.message,'err')}
}

async function renderPayouts(id){
  const el=$('payout-card'); if(!el)return;
  let d; try{d=await api(`/api/admin/accounts/${id}/payouts`)}catch(e){
    el.innerHTML='<h3 style="font-size:15px">Payouts &amp; certificates</h3>'
      +`<p class="muted" style="font-size:12.5px">Could not load: ${esc(e.message)}</p>`;return}
  const lista=d.payouts.length?d.payouts.map(p=>`
    <div class="kv" style="align-items:center;flex-wrap:wrap;row-gap:6px">
      <span>${dstr(p.ts)} · profit $${fmt(p.profit_amount)}${p.note?' · '+esc(p.note):''}</span>
      <span style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;justify-content:flex-end;row-gap:6px">
        <b class="up">$${fmt(p.trader_share)}</b>${p.fee_refund?`<span class="muted" style="font-size:11px">incl. $${fmt(p.fee_refund)} fee credit</span>`:''}
        ${p.cert_url
          ? `<span class="status ${p.show_on_lp?'paid':'pending'}" title="Landing page strip">
               <span class="dot"></span>${p.show_on_lp?'On landing page':'Not published'}</span>
             <a class="btn-o sm" href="${p.cert_url}" target="_blank">Certificate</a>
             <button class="btn-o sm" onclick="copyCert('${location.origin}${p.cert_url}')">Copy link</button>
             <button class="btn-o sm" onclick="setCertLp(${p.id},${p.show_on_lp?'false':'true'},${id})">
               ${p.show_on_lp?'Take off the LP':'Put on the LP'}</button>
             <button class="btn-o sm" onclick="revokeCert(${p.id},${id})">Revoke</button>`
          : `<button class="btn-o sm" onclick="askCertLp(${p.id},${id})">Generate</button>`}
      </span>
    </div>`).join('')
    : '<p class="muted" style="font-size:12.5px">No payouts on this account yet.</p>';
  const pool=d.payout_pool_usd;
  el.innerHTML=`<h3 style="font-size:15px;margin-bottom:10px">Payouts &amp; certificates</h3>
    ${lista}
    <div class="kv" style="align-items:center;flex-wrap:wrap;row-gap:6px;margin-top:12px">
      <span>Payout pool</span>
      <span style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;justify-content:flex-end;row-gap:6px">
        ${pool!=null?`<b class="up">$${fmt(pool)}</b>`
                    :'<span class="muted" style="font-size:12px">formula mode — profit × split</span>'}
        <input id="pool-amount" class="inp" type="number" step="0.01" min="0"
          placeholder="e.g. 500" style="width:110px">
        <button class="btn-o sm" onclick="setPayoutPool(${id})">Set</button>
        ${pool!=null?`<button class="btn-o sm" onclick="clearPayoutPool(${id})">Clear</button>`:''}
      </span>
    </div>
    <p class="muted" style="font-size:12px;margin:4px 0 0;line-height:1.5">
      A set pool <b>replaces</b> the profit × split formula as the amount the trader can
      request — regardless of what the chart shows. Payouts are deducted from the pool and
      the balance is <b>not</b> reset. Clear it to go back to the formula.</p>
    ${d.payout_days_left?`<p class="muted" style="font-size:12px;margin:8px 0 0;line-height:1.5">
      The trader <b>cannot request</b> yet: this plan opens its first payout after
      <b>${d.min_trading_days} trading days</b> and the account has <b>${d.trading_days}</b>
      (${d.payout_days_left} to go). Issuing one from here goes through anyway — the wait is
      a rule for their request form, not for you.</p>`:''}
    ${d.status!=='funded'?`<p class="muted" style="font-size:12.5px;margin-top:12px">
        Payouts can only be issued on a <b>funded</b> account. This one is
        <b>${esc(d.status)}</b>. Move the phase to Funded first.
        ${pool!=null?'The pool is already set and will apply once the account is funded.':''}</p>`:`
    <div class="pool-form" style="margin-top:14px">
      <div><label class="muted" style="font-size:12px">Trader payout ($)${d.fee_refund?` <span title="First payout on this account: the challenge fee credit is added to this amount">+ $${fmt(d.fee_refund)} fee credit</span>`:''}</label>
        <input id="po-amount" class="inp" type="number" step="0.01" min="0.01" value="${d.suggested_share||''}"
          placeholder="${d.suggested_share?'':'enter an amount'}" data-refund="${d.fee_refund||0}"></div>
      <div><label class="muted" style="font-size:12px">Method</label>
        <select id="po-method" class="inp">
          <option value="bank">Bank transfer</option><option value="crypto">Crypto (USDT)</option>
          <option value="wise">Wise</option><option value="rise">Rise</option></select></div>
      <div><label class="muted" style="font-size:12px">Note (optional)</label>
        <input id="po-note" class="inp" placeholder="e.g. 1st payout"></div>
    </div>
    <label style="display:flex;align-items:flex-start;gap:8px;margin:12px 0;font-size:12.5px">
      <input type="checkbox" id="po-lp" checked>
      <span>Show this payout on the landing page strip
        <span class="muted">(the certificate, its QR and the verification link are created either
        way — this only decides whether the trader's payout is shown publicly)</span></span>
    </label>
    <button class="btn-p" onclick="issuePayout(${id},${pool!=null})">Issue payout + certificate</button>`}
    <p class="muted" style="font-size:12px;margin-top:10px;line-height:1.55">
      ${pool!=null
        ?`Payout pool <b>$${fmt(pool)}</b> → suggested <b>$${fmt(d.suggested_share)}</b>.
          Issuing a payout books it and <b>deducts it from the pool</b> — the account
          balance keeps running (the bot paints it), so nothing is reset.`
        :`Current profit <b>$${fmt(d.profit)}</b> · split <b>${d.split_pct}%</b> → suggested
          <b>$${fmt(d.suggested_share)}</b>. Issuing a payout books it and
          <b>resets the account balance to its starting capital</b>, exactly like approving
          a trader's request. The paid-out profit stops counting toward the next one.`}</p>`;
}
const BOT_TUNE=[
  ['win_rate','Win rate','0.01','Share of trades that close green. 0.68 = 68 out of 100.'],
  ['avg_r','Avg R','0.1','How big a winner is next to a loser. 2 = wins are twice the size.'],
  ['risk_pct','Risk per trade %','0.01','Percent of the balance a single position puts at stake.'],
  ['daily_target_pct','Daily target %','0.01','How much the account gains on a day that goes well.'],
  ['red_day_odds','Red-day odds','0.01','Chance a day ends in the red. 0.2 = one day in five.'],
  ['swing','Swing (floating)','0.05','How far an open position wanders from its planned result before it closes.'],
];
let BT_ADV_OPEN=false;
async function renderBotTuning(id){
  const el=$('bot-tune-card'); if(!el)return;
  /* Zwinięta domyślnie (prośba właściciela) — to strojenie charakteru konta,
     po które sięga się rzadko. Stan rozwinięcia żyje do przeładowania, żeby
     zapis nadpisań nie zwijał sekcji pod ręką. */
  const zwin=(tresc)=>{el.innerHTML=`<details class="bt-adv"${BT_ADV_OPEN?' open':''}
      ontoggle="BT_ADV_OPEN=this.open"><summary><h3 style="font-size:15px;margin:0">Trade BOT — advanced</h3></summary>
      <div class="bt-adv-body">${tresc}</div></details>`};
  let d; try{d=await api(`/api/admin/accounts/${id}/bot/tuning`)}catch(e){
    zwin(`<p class="muted" style="font-size:12.5px">Could not load: ${esc(e.message)}</p>`);return}
  const pola=BOT_TUNE.map(([k,label,step,hint])=>{
    const [lo,hi]=d.limits[k]||[0,0];
    /* Swing nie wychodzi z ziarna konta — jest jedna stala dla wszystkich,
       więc „auto" pokazuje wartość domyślną, a nie wylosowaną. */
    return `<div><label class="muted" style="font-size:12px" title="${esc(hint)}">${label}</label>
      <input id="bt-${k}" class="inp" type="number" step="${step}" min="${lo}" max="${hi}"
        value="${d.override[k]??''}" placeholder="auto">
      <div class="muted" style="font-size:11px;margin-top:3px">auto: ${d.auto[k]} · ${lo}–${hi}</div></div>`}).join('');
  const ile=BOT_TUNE.filter(([k])=>d.override[k]!=null).length+(d.override.symbols?1:0);
  zwin(`<p class="muted" style="font-size:12px;margin:0 0 12px;line-height:1.55">
      Leave a field empty and it stays as it is now: rolled once from this account's own seed,
      so no two accounts trade alike. Fill one in and <b>this account only</b> follows your
      number. ${ile?`<b>${ile} field${ile>1?'s':''} overridden.</b>`:'Nothing overridden yet.'}</p>
    <div class="pool-form">${pola}</div>
    <div style="margin-bottom:12px">
      <label class="muted" style="font-size:12px">Instruments</label>
      <input id="bt-symbols" class="inp" value="${esc(d.override.symbols||'')}" placeholder="auto">
      <div class="muted" style="font-size:11px;margin-top:3px">
        auto: ${d.auto.symbols.join(', ')}<br>Comma separated, from: ${d.instruments.join(', ')}.</div>
    </div>
    <div style="display:flex;gap:10px;flex-wrap:wrap">
      <button class="btn-p" onclick="saveBotTuning(${id})">Save overrides</button>
      ${ile?`<button class="btn-o" onclick="clearBotTuning(${id})">Reset to auto</button>`:''}
    </div>
    <p class="muted" style="font-size:12px;margin-top:10px;line-height:1.55">
      Changes apply to the <b>next</b> position the bot opens — trades already closed stay as
      they were. A profit target or the drawdown ride still wins over these numbers: they set
      the account's character, the target sets where it has to end up.</p>`);
}
async function saveBotTuning(id){
  const body={};
  for(const [k] of BOT_TUNE){const v=$('bt-'+k).value.trim(); body[k]=v===''?null:parseFloat(v)}
  for(const [k,label] of BOT_TUNE){
    if(body[k]!==null&&!isFinite(body[k])){toast(`${label} is not a number.`,'err');return}}
  body.symbols=$('bt-symbols').value.trim();
  try{await api(`/api/admin/accounts/${id}/bot/tuning`,{method:'POST',body:JSON.stringify(body)});
    toast('Bot overrides saved.','ok'); renderBotTuning(id);
  }catch(e){toast('Error: '+e.message,'err')}
}
async function clearBotTuning(id){
  try{await api(`/api/admin/accounts/${id}/bot/tuning`,{method:'POST',body:JSON.stringify({})});
    toast('Back to the values from this account\'s seed.','ok'); renderBotTuning(id);
  }catch(e){toast('Error: '+e.message,'err')}
}
async function setPayoutPool(id){
  const v=parseFloat($('pool-amount').value);
  if(!(v>=0)){toast('Enter a pool amount of 0 or more.','err');return}
  try{const r=await api(`/api/admin/accounts/${id}/payout-pool`,{method:'POST',
      body:JSON.stringify({amount:v})});
    toast(`Payout pool set to $${fmt(r.payout_pool_usd)}. The trader can now request up to $${fmt(r.payout_available)}.`,'ok');
    renderPayouts(id);
  }catch(e){toast('Error: '+e.message,'err')}
}
async function clearPayoutPool(id){
  try{await api(`/api/admin/accounts/${id}/payout-pool`,{method:'POST',
      body:JSON.stringify({amount:null})});
    toast('Payout pool cleared — back to the profit × split formula.','ok');
    renderPayouts(id);
  }catch(e){toast('Error: '+e.message,'err')}
}
async function issuePayout(id,poolMode){
  const amount=parseFloat($('po-amount').value||'0');
  if(!(amount>0)){toast('Enter a payout amount greater than 0.','err');return}
  const naLp=$('po-lp')?$('po-lp').checked:true;
  const zwrot=+$('po-amount').dataset.refund||0;
  if(!await askConfirm({title:`Issue a payout of $${fmt(amount+zwrot)}?`,
    body:(poolMode?'It is booked as paid and deducted from the payout pool — the balance is not reset. '
                  :'It is booked as paid and the account balance resets to its starting capital. ')
      +(zwrot?`It includes the $${fmt(zwrot)} challenge fee credit (first payout on this account). `:'')
      +(naLp?'The certificate will also show on the landing page.'
            :'The certificate stays off the landing page.'),
    ok:'Issue payout',danger:true}))return;
  try{const p=await api(`/api/admin/accounts/${id}/payout`,{method:'POST',
      body:JSON.stringify({amount,method:$('po-method').value,note:($('po-note').value||'').trim()||null,
        show_on_lp:naLp})});
    toast(`✅ Payout $${fmt(p.trader_share)} issued${naLp?' and published on the landing page':''}. `
      +`Certificate: ${location.origin}${p.cert_url}`,'ok',10000);
    openAccount(id);
  }catch(e){toast('Error: '+e.message,'err')}
}
/* Publishing on the landing page is a separate decision from issuing the
   document, so it gets a real dialog instead of confirm(): in a native confirm
   "Cancel" cannot tell "do not publish" apart from "do not issue at all". */
function askCertLp(pid,accId){
  const w=document.createElement('div'); w.id='lp-modal'; w.className='modal-wrap';
  w.onclick=e=>{if(e.target===w)w.remove()};
  w.innerHTML=`<div class="modal" onclick="event.stopPropagation()">
    <div class="modal-head"><h3>Publish this payout on the landing page?</h3></div>
    <p class="muted" style="font-size:12.5px;margin:2px 0 14px">
      The certificate is created either way, with its QR code and a working
      <b>/verify</b> link the trader can share. This only decides whether the payout also shows up
      on the public strip on the landing page, with the name masked.</p>
    <div style="display:flex;gap:10px;flex-wrap:wrap">
      <button class="btn-p" onclick="makeCert(${pid},${accId||'null'},true)">Yes, show it on the landing page</button>
      <button class="btn-o" onclick="makeCert(${pid},${accId||'null'},false)">No, keep it private</button>
      <button class="btn-o" onclick="$('lp-modal').remove()">Cancel</button>
    </div></div>`;
  document.body.appendChild(w);
}
/* accId comes from the account slide-over; the Payouts view calls these
   without it and then the whole list is reloaded instead. */
async function makeCert(pid,accId,onLp){
  const m=$('lp-modal'); if(m)m.remove();
  try{await api(`/api/admin/payouts/${pid}/certificate`,{method:'POST',
      body:JSON.stringify({show_on_lp:onLp!==false})});
    toast(onLp===false
      ? 'Certificate generated. It stays off the landing page.'
      : 'Certificate generated and published on the landing page.','ok');
    accId?renderPayouts(accId):VIEWS.payouts();
  }catch(e){toast('Error: '+e.message,'err')}
}
/* Publikacja i sam dokument to dwie rozne rzeczy: zdjecie wpisu z pasa NIE
   zabiera traderowi certyfikatu ani linku do weryfikacji. */
async function setCertLp(pid,show,accId){
  try{await api(`/api/admin/payouts/${pid}/lp`,{method:'POST',body:JSON.stringify({show})});
    toast(show?'Published on the landing page.':'Taken off the landing page. The certificate still works.','ok');
    accId?renderPayouts(accId):VIEWS.payouts();
  }catch(e){toast('Error: '+e.message,'err')}
}
/* Revoking kills the DOCUMENT — the public link stops working. To only take an
   entry off the strip use setCertLp(). The payout row stays either way. */
async function revokeCert(pid,accId){
  /* Bez okna potwierdzenia: withUndo i tak trzyma zadanie 5 s z przyciskiem
     cofniecia, a certyfikat da sie wygenerowac od nowa — podwojna zapora
     (confirm + undo) tylko spowalniala moderacje na telefonie. */
  withUndo('Revoking the certificate',async()=>{
    try{await api(`/api/admin/payouts/${pid}/certificate`,{method:'DELETE'});
      toast('Certificate revoked. Removed from the landing page.','ok');
      accId?renderPayouts(accId):VIEWS.payouts();
    }catch(e){toast('Error: '+e.message,'err')}
  });
}
/* Adres portfela w tabeli wyplat: 42 znaki lamane po 10 rozpychaly komorke na
   pol ekranu. W wierszu skrot 0x56e0…b193 (dosc, zeby poznac portfel), pelny
   adres dopiero po „show" — z kopiowaniem, bo przepisywanie go recznie to
   przelew w prozni. */
const skrotAdresu=a=>a.length>14?a.slice(0,6)+'…'+a.slice(-4):a;
function payAddrHtml(net,addr){
  net=String(net||'').trim();addr=String(addr||'').trim();
  if(!addr)return net?`<div class="muted mono pay-addr">${esc(net)}</div>`:'';
  const krotki=skrotAdresu(addr)===addr;
  return `<div class="muted mono pay-addr" data-addr="${esc(addr)}">${net?esc(net)+' · ':''}<span class="pa-short">${esc(skrotAdresu(addr))}</span>${
    krotki?'':`<span class="pa-full" hidden>${esc(addr)}</span>
    <button type="button" class="pa-btn" onclick="event.stopPropagation();payAddrToggle(this)" aria-expanded="false">show</button>`}
    <button type="button" class="pa-btn pa-copy"${krotki?'':' hidden'} onclick="event.stopPropagation();payAddrCopy(this)">copy</button></div>`;
}
function payAddrToggle(b){
  const box=b.closest('.pay-addr'),full=box.querySelector('.pa-full'),open=full.hidden;
  full.hidden=!open;box.querySelector('.pa-short').hidden=open;
  box.querySelector('.pa-copy').hidden=!open;
  b.textContent=open?'hide':'show';b.setAttribute('aria-expanded',String(open));
}
function payAddrCopy(b){
  const a=b.closest('.pay-addr').dataset.addr;
  (navigator.clipboard?navigator.clipboard.writeText(a):Promise.reject())
    .then(()=>toast('Wallet address copied.','ok'),()=>{prompt('Copy the address:',a)});
}
function copyCert(url){navigator.clipboard.writeText(url)
  .then(()=>toast('Certificate link copied.','ok'),()=>toast('Could not copy.','err'))}

async function pauseBot(id,paused){
  try{await api(`/api/admin/accounts/${id}/bot`,{method:'PATCH',body:JSON.stringify({paused})});
    toast(paused?'⏸ Bot paused. No new entries, the account keeps its balance.'
                :'▶️ Bot resumed.','ok');
    /* Karta konta to overlay NAD tabelą — bez tego kropka bota w wierszu
       pod spodem świeciłaby po staremu aż do ręcznego odświeżenia. */
    const row=(window._accs||[]).find(x=>x.id===id);
    if(row){row.bot_paused=paused;if(VIEW==='accounts')renderAccounts()}
    openAccount(id);
  }catch(e){toast('Error: '+e.message,'err')}
}

/* ---------- Trade BOT: outcome ----------
   Zdanie „zda / nie zda" + presety. Arytmetyka jest po stronie serwera
   (_bot_outcome w main.py): sufit bota i próg fazy to dwie różne formuły
   w dwóch modułach — porównywanie ich w JS rozjechałoby się przy pierwszej
   zmianie reguł. */
const pctS=v=>(v>0?'+':v<0?'−':'')+Math.abs(v).toFixed(2)+'%';
function botTargetUsd(pct,base){
  return (pct&&base)?`= $${fmt(Math.round(base*(1+pct/100)))}`:'';
}
function botTargetPreview(v,base){
  const el=$('bot-tgt-usd'); if(el)el.textContent=botTargetUsd(parseFloat(v)||0,base);
}
function botOutcomeBox(a){
  const o=a.bot_outcome; if(!o)return'';
  const usd=v=>'$'+fmt(v);
  if(o.mode==='doom')return`
    <div class="warn-box" style="margin:0 0 12px;background:var(--red-bg);border:1px solid var(--red-line)">
      <b style="display:block;color:var(--red)">Riding down to a breach</b>
      The bot is losing on purpose, heading for the ${o.doom_limit==='daily'?'daily-loss':'max-drawdown'}
      floor of <b>${usd(o.doom_floor)}</b>${o.doom_deadline?`, aiming to get there around ${dstr(o.doom_deadline)}`:''}.
      The breach itself is booked by the risk engine, so the history reads like a trader
      who lost it — not like an admin action.
    </div>
    <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px">
      <button class="btn-o sm" onclick="cancelDoom(${a.id})">Call the ride-down off</button>
    </div>`;
  let msg='';
  const P='<p class="muted" style="font-size:12.5px;margin:0 0 12px;line-height:1.55">';
  if(o.descent_equity!=null&&o.cap_pct>0){
    msg=`${P}Above the target — the bot works down to <b>${pctS(o.cap_pct)}</b> = ${usd(o.descent_equity)}
      the way a trader has a weaker stretch: some green days, then bigger red ones. It stops exactly there.${
      o.phase_target_equity!=null?` The phase target is ${pctS(o.phase_target_pct)} (${usd(o.phase_target_equity)}).`:''}</p>`;
  }else if(o.cap_pct<0){
    msg=o.descent_equity!=null
      ?`${P}Drifting down to <b>${pctS(o.cap_pct)}</b> = ${usd(o.descent_equity)} — a bad stretch, not a
        collapse: some green days, then bigger red ones. It stops exactly there, above the drawdown
        floor. <b style="color:var(--red)">This account does not pass</b> while the target is negative.</p>`
      :o.cap_equity!=null
      ?`${P}Below the target — the bot works back up to <b>${pctS(o.cap_pct)}</b> = ${usd(o.cap_equity)} and stops there.</p>`
      :`${P}Sitting on the target of <b>${pctS(o.cap_pct)}</b>. Change it to move the account again.</p>`;
  }else if(o.cap_overshot){
    msg=`<div class="warn-box" style="margin:0 0 12px">
      <b style="display:block">Already above the cap</b>
      The balance is past +${o.cap_pct.toFixed(2)}% (${usd(o.cap_equity)}) and cannot be walked
      back without a visible jump in the equity curve. Raise the cap to let it continue,
      or clear the track record and start over.
    </div>`;
  }else if(o.cap_equity!=null&&o.phase_target_equity!=null){
    const cap=`Cap <b>+${o.cap_pct.toFixed(2)}%</b> = ${usd(o.cap_equity)}`;
    const cel=`phase target <b>+${o.phase_target_pct.toFixed(2)}%</b> = ${usd(o.phase_target_equity)}`;
    const kiedy=o.target_deadline?` The bot is pacing itself to get there around <b>${dstr(o.target_deadline)}</b>.`:'';
    if(o.will_pass===false)
      msg=`${P}${cap}, ${cel} — <b style="color:var(--red)">short by ${Math.abs(o.gap_pp).toFixed(2)} pp.
        This account never passes.</b>${kiedy}</p>`;
    else if(o.days_missing>0)
      msg=`${P}${cap} clears the ${cel}, but the phase also needs <b>${o.min_trading_days} trading
        days</b> (${o.trading_days} so far, ${o.days_missing} missing) — <b class="up">it passes</b> once the days are in.${kiedy}</p>`;
    else
      msg=`${P}${cap} clears the ${cel} — <b class="up">this account passes</b> once the bot gets there.${kiedy}</p>`;
  }else if(o.phase_target_equity!=null){
    msg=`${P}No cap — the bot trades straight past the phase target of
      +${o.phase_target_pct.toFixed(2)}% (${usd(o.phase_target_equity)}), so the account
      <b class="up">passes</b> as soon as the trading days are in.</p>`;
  }
  return msg+`<div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px">
    ${o.phase_target_pct>0?`
      <button class="btn-o sm" onclick="setBotOutcome(${a.id},${(o.phase_target_pct+0.02).toFixed(2)})">Will pass · +${(o.phase_target_pct+0.02).toFixed(2)}%</button>
      <button class="btn-o sm" onclick="setBotOutcome(${a.id},${(o.phase_target_pct-0.03).toFixed(2)})">Miss by 0.03 pp · +${(o.phase_target_pct-0.03).toFixed(2)}%</button>`:''}
    ${o.cap_pct?`<button class="btn-o sm" onclick="setBotOutcome(${a.id},0)">${o.cap_pct>0?'No cap':'Clear target'}</button>`:''}
    <button class="btn-o sm" style="border-color:var(--red-line);color:var(--red)" onclick="makeItFail(${a.id})">Make it fail…</button>
  </div>`;
}
async function setBotOutcome(id,pct){
  /* mode:'profit' idzie zawsze — ustawienie celu na bocie w trybie zjazdu ma
     znaczyć „zmieniłem zdanie, wracamy po zysk", a nie błąd 400. */
  let dni;
  if(pct>0){
    /* Bez terminu bot szedłby losowym tempem persony i moment zdania byłby
       przypadkowy — pytamy o dni tak samo, jak Make it fail pyta o zjazd. */
    const v=await askReason({
      title:'How long should it take?',confirmLabel:'Set the pace',
      hint:'The bot paces its daily gains to land on the target in roughly this many days — '
          +'red days and weekends included, like a real trader passing a phase. '
          +'On real funding platforms a pass typically takes <b>1–3 weeks per phase</b>.',
      label:'Reach the target over',
      presets:['7 days','14 days','21 days','30 days','No deadline — free pace']});
    if(v===null)return;
    if(/free pace/i.test(v))dni=0;
    else{dni=parseFloat(v);
      if(isNaN(dni)||dni<=0){toast('Give the number of days, e.g. "14".','err');return}}
  }
  try{
    const r=await api(`/api/admin/accounts/${id}/bot`,{method:'PATCH',
      body:JSON.stringify({mode:'profit',target_pct:pct,
        ...(dni!==undefined?{target_days:dni}:{})})});
    const o=r.bot_outcome||{};
    const kiedy=o.target_deadline?` Aiming for around ${dstr(o.target_deadline)}.`:'';
    toast(!pct?'🎯 Cap removed. The bot trades with no profit limit.'
      :pct<0?`📉 Target ${pctS(r.bot_target_pct)} — the bot drifts there like a bad stretch (some green days, bigger red ones) and stops.`
      :o.will_pass===false?`🎯 Cap +${r.bot_target_pct}% — short of the phase target by ${Math.abs(o.gap_pp).toFixed(2)} pp. This account will not pass.${kiedy}`
      :o.will_pass?`🎯 Cap +${r.bot_target_pct}% — clears the phase target. This account will pass.${kiedy}`
      :`🎯 Target set to +${r.bot_target_pct}%. The bot continues from here.${kiedy}`,'ok',7000);
    openAccount(id);
  }catch(e){toast('Error: '+e.message,'err')}
}
async function setBotTarget(id){
  const cel=parseFloat($('bot-newtarget').value);
  if(isNaN(cel)){toast('Enter a target, e.g. 8 or −2.','err');return}
  await setBotOutcome(id,cel);
}
async function makeItFail(id){
  /* askReason zwraca string — presety to liczba dni, Custom… pozwala wpisać
     własną. Parsujemy pierwszą liczbę z odpowiedzi. */
  const v=await askReason({
    title:'Make this account fail',danger:true,confirmLabel:'Start the ride-down',
    hint:'The bot starts <b>losing on purpose</b>: a believable losing streak spread over the days '
        +'chosen below, down to the max-drawdown floor, where the <b>risk engine</b> books the breach '
        +'and the trader gets the standard e-mail. In the history it reads like a trader who lost it, '
        +'not like an admin action. Any profit cap is removed — the two are mutually exclusive.',
    label:'Ride it down over',
    presets:['2 days','3 days','5 days','7 days']});
  if(v===null)return;
  const dni=parseFloat(v);
  if(isNaN(dni)||dni<=0){toast('Give the number of days, e.g. "4".','err');return}
  try{
    const r=await api(`/api/admin/accounts/${id}/bot`,{method:'PATCH',
      body:JSON.stringify({mode:'doom',doom_days:dni})});
    const o=r.bot_outcome||{};
    toast(`📉 Ride-down started: down to $${fmt(o.doom_floor)} over ~${dni} day${dni===1?'':'s'}. `
      +'The risk engine books the breach when it gets there.','ok',9000);
    openAccount(id);
  }catch(e){toast('Error: '+e.message,'err')}
}
async function cancelDoom(id){
  try{await api(`/api/admin/accounts/${id}/bot`,{method:'PATCH',body:JSON.stringify({mode:'profit'})});
    toast('Ride-down called off. The bot goes back to normal trading, with no cap.','ok');
    openAccount(id);
  }catch(e){toast('Error: '+e.message,'err')}
}
async function stopBot(id){
  // After stopping, the account returns to the real feed and resyncs to the
  // MT5 account state — generated profit vanishes from the dashboard. The admin
  // must know that BEFORE clicking: from outside it looks like data loss.
  if(!await askConfirm({title:'Stop the Trade BOT?',
    body:'The account goes back to the live MT5 feed, so its balance and equity curve resync to the '
      +'real account. <b>The generated profit disappears from the dashboard.</b> The trade history stays.',
    ok:'Stop the bot',danger:true}))return;
  try{const r=await api(`/api/admin/accounts/${id}/bot`,{method:'DELETE'});
    toast(`Bot stopped. Balance $${fmt(r.balance)}, and the account goes back to the live MT5 feed.`,'ok',8000);
    openAccount(id);
  }catch(e){toast('Error: '+e.message,'err')}
}

/* Wyjscie z bota odpalonego na zlym koncie. Stop tego nie zalatwia: zostawia
   obnizone saldo i cala historie, ktora trader widzi u siebie w portalu.
   Konto zostaje, wiec przycisk nie jest czerwony — ale dorobku nie da sie
   odzyskac, dlatego mimo to pyta. */
async function clearHistory(id,login){
  if(!await askConfirm({title:`Clear the track record of ${login}?`,
    body:'Every trade, the entire equity curve and any rule breaches are deleted, and the account goes '
      +'back to the starting capital of its current phase — as if nobody had ever traded on it. '
      +'<b>The Trade BOT is switched off</b> along with its style, pace and target, so starting it '
      +'again is a fresh decision.<br><br>The phase, certificates and payouts are left alone. '
      +'<b>This cannot be undone.</b>',
    ok:'Clear the record',danger:true}))return;
  try{
    const r=await api(`/api/admin/accounts/${id}/clear-history`,{method:'POST'});
    toast(`Track record cleared: ${r.trades} trade${r.trades===1?'':'s'} and ${r.snapshots} `
      +`reading${r.snapshots===1?'':'s'} removed, balance back to $${fmt(r.balance)}.`,'ok',8000);
    openAccount(id);
  }catch(e){toast('Error: '+e.message,'err')}
}

/* Ta sama sciezka co X w tabeli: jedno pytanie, 5 s na cofniecie. Wczesniej
   przycisk w slide-overze kasowal OD RAZU — jedyne usuwanie w panelu bez okna
   na „jednak nie". Slide-over zamyka sie dopiero po potwierdzeniu. */
async function deleteAccount(id,login){
  if(await deleteAccountRow(id,login))closeOver();
}
async function deleteTrader(tid,who){
  /* Jedno okno zamiast dwoch: wczesniej admin odpowiadal na confirm(), a zaraz
     potem na prompt() o wpisanie DELETE — dwa systemowe monity pod rzad pod
     najgrozniejsza operacja w panelu. Teraz pytanie i potwierdzenie sa razem. */
  if(!await askConfirm({title:`Delete ${who} and ALL their data?`,
    body:'This permanently removes their profile, every challenge account, orders, KYC documents, '
      +'payouts, tickets and notifications.<br><br>The e-mail address becomes free again, so the '
      +'client can sign up from scratch. <b>This cannot be undone.</b>',
    ok:'Delete everything',danger:true,requireText:'DELETE'}))return;
  try{
    const r=await api('/api/admin/traders/'+tid,{method:'DELETE'});
    closeOver();toast(`Client ${r.email} deleted (${r.accounts_removed} account${r.accounts_removed===1?'':'s'}). E-mail is free again.`,'ok',8000);
    go('accounts');
  }catch(e){toast('Error: '+e.message,'err')}
}

/* ---------- actions ---------- */
/* Obie akcje pod busy(): drugi klik w trakcie requestu to no-op. Serwer ma
   własną blokadę (warunkowy UPDATE), ale bez tej dubel kończył się mylącym
   „already handled" zamiast po prostu nie zadziałać. */
async function rejectPayout(id,btn){
  await busy(btn,null,async()=>{
    const res=await askReason({
      title:'Reject this payout request',danger:true,confirmLabel:'Reject request',
      hint:'The trader sees the reason under the request status and gets it by e-mail.',
      /* Powody, ktore ODPADLY, bo wniosek z nimi nie ma jak dojsc do admina:
         „Profit target not met" (konto musi byc funded, a `profit > 0` jest
         warunkiem zlozenia), „Minimum trading days not met" (od 2026-09-22
         bramkuje `payout_days_left` na OBU planach) i „KYC verification
         incomplete" (`request_payout` wymaga `kyc_status == "approved"`).
         Zostawienie ich w liscie produkowalo odmowy sprzeczne z tym, co
         system wpuscil. Reszta to rzeczy, ktorych automat NIE sprawdza:
         otwarte pozycje i naruszenia regulaminu widoczne dopiero w przegladzie.
         Numery sekcji sa celowo w tresci — trader dostaje ja mailem i ma
         miec czym sprawdzic, o ktora regule chodzi. */
      presets:['Open positions at the time of the request',
        'Trading activity under review',
        'Prohibited trading activity — Terms §6',
        'Exploiting demo pricing, latency or feed errors — Terms §6',
        'Account traded by an unapproved third party — Terms §6-7',
        'More than one registration for the same person — Terms §3',
        'Chargeback or payment dispute on this account — Terms §6',
        'Identity does not match the account holder — Terms §6'],
      /* Drugi przycisk: odrzuca wniosek i zamyka konto jako failed z tym samym
         powodem (serwer: breach=true, ta sama sciezka co Breach w karcie konta). */
      altLabel:'Reject &amp; breach account',
      altTitle:'Also closes the account as failed with this reason (portal + e-mail)'});
    if(res===null)return;   // Cancel
    const {reason,alt:breach}=res;
    try{const d=await api(`/api/admin/payout-requests/${id}/reject`,{method:'POST',
        body:JSON.stringify({reason,breach})});
      toast(d.breached?'Request rejected and account breached.':'Request rejected.','ok',d.breached?8000:6000);
      go('payouts')}
    catch(e){toast('Error: '+e.message,'err')}
  });
}
/* Krok 1 z 2: odblokowanie wniosku — nic nie płaci, trader dostaje maila i
   formularz kwoty z portfelem. Jeden tap jak przy KYC, bo pomyłkę zamyka Reject. */
async function unlockPayout(id,btn){
  await busy(btn,null,async()=>{
    try{await api(`/api/admin/payout-requests/${id}/approve`,{method:'POST'});
      toast('Approved. The trader now adds or confirms the payment details.','ok');go('payouts');
    }catch(e){toast('Error: '+e.message,'err')}
  });
}
async function approvePayout(id,btn,total,refund){
  await busy(btn,null,async()=>{
    if(!await askConfirm({title:total?`Mark $${fmt(total)} as paid?`:'Mark this payout as paid?',
      body:(total?`Send <b>$${fmt(total)}</b> in USDT to the trader's wallet first`
                 +(refund?` (the profit share plus the $${fmt(refund)} challenge fee credit)`:'')+'. '
                 :'Send the USDT to the trader\'s wallet first. ')
        +'This books the payout. <b>It cannot be undone.</b>',
      ok:'Mark as paid',danger:true}))return;
    try{const d=await api(`/api/admin/payout-requests/${id}/approve`,{method:'POST'});
      toast(`✅ Paid $${fmt(d.total_paid)}${d.fee_refund?` (incl. $${fmt(d.fee_refund)} fee credit)`:''}`,'ok');
      go('payouts');
    }catch(e){toast('Error: '+e.message,'err')}
  });
}
async function approveKyc(tid){
  /* Jeden tap, zero okien — pomylke cofa przycisk w toascie (istniejacy
     endpoint /reset, ten sam co Revert w historii). */
  try{
    await api(`/api/admin/kyc/${tid}/approve`,{method:'POST'});go('kyc');
    undoToast('KYC approved.',async()=>{
      try{await api(`/api/admin/kyc/${tid}/reset`,{method:'POST'});
        toast('Approval undone — back in the pending queue.','ok');go('kyc');
      }catch(e){toast('Error: '+e.message,'err')}
    });
  }catch(e){toast('Error: '+e.message,'err')}
}
async function rejectKyc(tid){
  const reason=await askReason({
    title:'Reject this verification',danger:true,confirmLabel:'Reject KYC',
    hint:'The trader is asked to submit their KYC again. The reason shows in their portal and in the e-mail.',
    presets:['Document unreadable or blurry','Document expired',
      'Name does not match the account','Incomplete documents']});
  if(reason===null)return;   // Cancel
  try{await api(`/api/admin/kyc/${tid}/reject`,{method:'POST',
      body:JSON.stringify({reason})});toast('KYC rejected.','ok');go('kyc')}
  catch(e){toast('Error: '+e.message,'err')}
}
async function revertKyc(tid){
  if(!await askConfirm({title:'Revert this KYC decision?',
    body:'The application goes back to the pending queue. The trader is <b>not</b> notified.',
    ok:'Revert decision'}))return;
  try{await api(`/api/admin/kyc/${tid}/reset`,{method:'POST'});toast('Decision reverted. Back in the pending queue.','ok');go('kyc')}
  catch(e){toast('Error: '+e.message,'err')}
}
async function viewDoc(tid,kind){
  const r=await fetch(`/api/admin/kyc/${tid}/doc/${kind}`,{headers:adminH()});
  if(!r.ok){toast('Could not load the document.','err');return}
  window.open(URL.createObjectURL(await r.blob()),'_blank');
}

/* ---------- telemetry drill-down ---------- */
function telemetryRows(items){
  return `<div class="tbl-wrap rtbl-wrap"><table class="tbl rtbl">
    <thead><tr><th>Time</th><th>Event</th><th>Trader</th><th>Details</th></tr></thead>
    <tbody>${items.map(e=>{
      let props='';
      try{props=Object.entries(JSON.parse(e.props||'{}')).map(([k,v])=>`${esc(k)}: ${esc(v)}`).join(' · ')}
      catch(_){props=esc(e.props||'')}
      return `<tr><td class="muted" style="white-space:nowrap" data-l="Time">${dstr(e.ts)}</td>
        <td class="rt-main" data-l="Event">${esc(e.name)}</td>
        <td data-l="Trader">${e.trader_id?`<a href="#" onclick="openTraderJournal(${e.trader_id},'${jsq(e.email||'')}');return false">${esc(e.email||('#'+e.trader_id))}</a>`:'<span class="muted">—</span>'}</td>
        <td class="muted" style="font-size:11.5px" data-l="Details">${props||'—'}</td></tr>`}).join('')}
    </tbody></table></div>`;
}
async function openTelemetryDetail(day,name){
  try{const d=await api(`/api/admin/telemetry/events?day=${encodeURIComponent(day)}&name=${encodeURIComponent(name)}`);
    const items=d.items||[];
    openOver(`${name} · ${day}`,items.length?telemetryRows(items)
      :'<div class="empty"><h3>No events</h3></div>')}
  catch(e){toast('Error: '+e.message,'err')}
}
async function openTicket(id){
  /* Wołane z onclick i z dzwonka — usunięty ticket albo brak sieci kończyły
     się cichym unhandled rejection zamiast komunikatu. */
  let t;
  try{t=await api('/api/admin/tickets/'+id)}catch(e){toast('Error: '+e.message,'err');return}
  const otwarty=t.status!=='closed';
  /* Rozmowa jak w komunikatorze (chat-kit.js). „Reply & close" przeszło do
     nagłówka jako „Close ticket" — wpisany tekst i tak idzie przed zamknięciem. */
  openOver(`#${t.ref||t.id} · ${t.subject}`,`
    <div class="chip-row">
      <span class="status ${t.status==='closed'?'failed':t.status==='answered'?'paid':'pending'}"><span class="dot"></span>${esc(t.status)}</span>
      <span class="chip">${esc(t.trader_email||'—')}</span>
      <span class="chip">opened ${dstr(t.created_at)}</span>
      ${otwarty?`<button class="btn-o sm" style="margin-left:auto" onclick="replyTicket(${t.id},true)"
        title="Close the ticket. Anything typed below is sent first.">Close ticket</button>`:''}
    </div>
    ${chatHtml(t.thread,{me:'admin',them:'Trader',tz:'Europe/Warsaw',names:{ai:'AI assistant',ai_note:'AI handover note (team only)'}})}
    ${otwarty?`<div class="tk-compose">${chatCompose({id:'tk-reply',send:`replyTicket(${t.id},false)`,
      placeholder:'Reply to the trader…'})}</div>`:'<p class="chat-closed">This ticket is closed.</p>'}`);
  /* Rozmowa otwiera się na OSTATNIEJ wiadomości, jak w komunikatorze. */
  requestAnimationFrame(()=>{const b=$('o-body');if(b)b.scrollTop=b.scrollHeight});
  /* Pisanie = przejęcie rozmowy: trader widzi w czacie konsultanta i „is typing…".
     Sygnał najwyżej co 3 s, tylko gdy w polu coś jest. */
  const pole=$('tk-reply');
  if(pole){let ost=0;pole.addEventListener('input',()=>{
    const teraz=Date.now();
    if(!pole.value.trim()||teraz-ost<3000)return;
    ost=teraz;api('/api/admin/tickets/'+id+'/typing',{method:'POST'}).catch(()=>{});
  })}
}
async function replyTicket(id,close){
  const el=$('tk-reply');const msg=el?el.value.trim():'';
  if(!msg&&!close){toast('Write a reply first.','err');return}
  try{await api(`/api/admin/tickets/${id}/reply`,{method:'POST',body:JSON.stringify({message:msg,close:!!close})});
    closeOver();toast(close?'Ticket closed.':'Reply sent. Trader notified by e-mail.','ok');go('tickets');
  }catch(e){toast('Error: '+e.message,'err')}
}
async function addPool(){
  const body={platform_login:$('pl-login').value.trim(),platform_password:$('pl-pass').value.trim(),
    platform_server:$('pl-server').value.trim(),
    account_size:parseFloat($('pl-size').value||'0')};
  if(!body.platform_login||!body.platform_password||!body.platform_server||!body.account_size){
    toast('Login, password, server and account size are all required.','err');return}
  try{await api('/api/admin/pool',{method:'POST',body:JSON.stringify(body)});toast('Added to pool.','ok');go('pool')}
  catch(e){toast('Error: '+e.message,'err')}
}
async function genSim(){
  const size=parseFloat($('sim-size').value||'0'), cnt=parseInt($('sim-count').value||'1',10);
  try{const r=await api('/api/admin/pool/generate-simulated',{method:'POST',
      body:JSON.stringify({account_size:size,count:cnt})});
    toast(`${r.created.length} simulated account${r.created.length===1?'':'s'} added to the pool.`,'ok');
    go('pool');
  }catch(e){toast('Error: '+e.message,'err')}
}
async function genReal(){
  const size=parseFloat($('real-size').value||'0'), cnt=parseInt($('real-count').value||'1',10);
  if(cnt>2){toast('Open at most 2 at a time — each takes ~40s and the server cuts off at 60s.','err',8000);return}
  toast(`Opening ${cnt} real MT5 demo${cnt===1?'':'s'} via Browserless — usually ~40s each…`,'ok',12000);
  try{const r=await api('/api/admin/pool/generate',{method:'POST',
      body:JSON.stringify({account_size:size,count:cnt}), timeoutMs:58000});
    const n=(r.created||[]).length;
    toast(`${n} real MT5 account${n===1?'':'s'} added to the pool.`
      +(r.errors&&r.errors.length?` (${r.errors.length} failed)`:''),'ok',8000);
    go('pool');
  }catch(e){toast('Error: '+e.message,'err')}
}
async function provisionReal(accountId){
  if(!await askConfirm({title:'Open a real MT5 demo for this trader?',
    body:'Opens a MetaQuotes-Demo account via web.metatrader.app using the trader\'s name and email, then activates the challenge with those credentials. Takes ~30–45 seconds.',
    ok:'Open real MT5'}))return;
  toast('Opening real MT5 demo — usually ~40s…','ok',12000);
  try{const r=await api('/api/admin/accounts/'+accountId+'/provision-real',{method:'POST', timeoutMs:58000});
    toast(`Real MT5 ready: ${r.platform_login}@${r.platform_server}`,'ok',8000);
    go('pool');
  }catch(e){toast('Error: '+e.message,'err')}
}
async function connectMetaapi(btn){
  await busy(btn,'Connecting…',async()=>{
    try{
      const r=await api('/api/admin/pool/reconnect',{method:'POST',body:'{}'});
      /* Powod z serwera, nie domysl: „nic nie podpieto" bez wyjasnienia
         kosztowalo juz jedna runde zgadywania. */
      const powod=(r.problems||[]).map(p=>`${p.account}: ${p.reason}`).join('\n');
      toast(r.connected
        ? `Connected ${r.connected} account${r.connected>1?'s':''} to MetaApi.${r.still_missing?`\n${r.still_missing} still waiting.\n${powod}`:''}`
        : `Nothing connected.\n${powod||'No account is waiting for a connection.'}`,
        r.connected?'ok':'err',14000);
    }catch(e){toast('Error: '+e.message,'err')}
  });
  go(VIEW);
}
async function setCopytradingReal(on){
  try{await api('/api/admin/pool/copytrading-real',{method:'POST',body:JSON.stringify({enabled:!!on})});
    toast(on?'EA Allowed purchases will get real MT5 accounts.':'EA Allowed purchases will get local credentials.','ok');
  }catch(e){toast(e.message||'Could not save','err'); go(VIEW)}
}
async function setCopytradingOffer(on){
  try{await api('/api/admin/copytrading-offer',{method:'POST',body:JSON.stringify({enabled:!!on})});
    toast(on?'EA Allowed is now offered in the cart.':'EA Allowed is hidden from the cart.','ok');
  }catch(e){toast(e.message||'Could not save','err')}
  go(VIEW);
}
async function setSplitBoostOffer(on){
  try{await api('/api/admin/split-boost-offer',{method:'POST',body:JSON.stringify({enabled:!!on})});
    toast(on?'Split Boost is now offered on Instant plans.':'Split Boost is hidden from the cart.','ok');
  }catch(e){toast(e.message||'Could not save','err')}
  go(VIEW);
}
async function setRealFallback(on){
  try{await api('/api/admin/pool/real-fallback',{method:'POST',body:JSON.stringify({enabled:on})});
    toast(on?'Auto-provisioning of real web MT5 demos is ON.':'Real auto-provisioning turned off.','ok');
  }catch(e){toast('Error: '+e.message,'err');go('pool')}
}
/* ---------- Payout BOT ---------- */
/* ---------- Reach BOT: zasieg pod postami kanalu ----------
   Karta stoi obok Payout BOT-a, bo to jego przedluzenie: kazdy opublikowany
   certyfikat dostaje reakcje i wyswietlenia od razu po wyjsciu na kanal.
   Adres i klucz dostawcy siedza w env (REACH_API_URL / REACH_API_KEY) —
   panel steruje tylko tym, co i ile. */
/* Lista obslugiwanych kanalow. WIDOCZNA ZAWSZE, takze przy wylaczonym
   automacie — admin ma wiedziec, gdzie to poleci, ZANIM kliknie Turn on.
   Kanal wyplat (TELEGRAM_CHAT_ID) jest na liscie na stale: Payout BOT i tak
   tam publikuje. Status „bot admin" nie jest kosmetyka: bez uprawnien
   Telegram nie przysyla postow i automat po cichu nic nie robi. */
function reachChannelsHtml(rc){
  const lista=rc.channels||[];
  const bot=rc.bot_username?('@'+esc(rc.bot_username)):'the bot';
  const wiersz=(k,i)=>{
    const stan=k.payout?`<span class="chip" style="font-size:var(--fs-cap)">posts from Payout BOT</span>`
      :k.bot_admin===false?`<span class="chip" style="font-size:var(--fs-cap);border-color:var(--red-line);color:var(--red)">add ${bot} as admin</span>`
      :k.bot_admin?`<span class="chip" style="font-size:var(--fs-cap)">auto ready</span>`
      :`<span class="chip" style="font-size:var(--fs-cap)">status unknown</span>`;
    /* Puste pole ilosci = „jak globalnie" — placeholder pokazuje wtedy liczbe,
       ktora naprawde poleci, zeby admin nie musial jej szukac wyzej w karcie. */
    return `<div class="mod-row" style="flex-wrap:wrap;align-items:center;gap:10px">
      <label style="display:flex;gap:9px;align-items:flex-start;cursor:pointer;flex:1;min-width:0">
        <input type="checkbox" data-rcch="${i}" ${k.on?'checked':''} onchange="reachChannelEdit()">
        <span style="min-width:0">
          <span class="lbl" style="display:block">${esc(k.label||('@'+k.username))}</span>
          <span class="muted" style="font-size:11.5px">@${esc(k.username)}</span>
        </span>
      </label>
      ${stan}
      ${k.payout?'':`<button class="act-btn" title="Remove" onclick="reachDropChannel('${jsq(k.username)}')">&times;</button>`}
      <div class="rc-ch" id="rc-ch-${i}" data-mode="${k.qty_mode==='range'?'range':'fixed'}">
        <div class="seg rc-ch-seg" role="radiogroup" aria-label="Amount per post on this channel">
          ${[['fixed','Fixed'],['range','Range']].map(([m,l])=>`<button type="button" data-all="1" data-m="${m}"
            class="${(k.qty_mode==='range'?'range':'fixed')===m?'on':''}" onclick="reachChannelMode(${i},'${m}')">${l}</button>`).join('')}</div>
        <div class="rc-ch-q">
          <div class="rc-pair"><span class="rc-lbl">Reactions</span><input id="rc-qr-${i}" class="inp" type="number" min="0" step="1"
              placeholder="reactions — ${rcZakres(rc.qty_reactions,rc.qty_reactions_max)}"
              value="${k.qty_reactions??''}" onchange="reachChannelEdit()" oninput="this.classList.remove('rc-bad')" aria-label="Reactions (from)"
            ><span class="rc-to">to</span><input id="rc-qr2-${i}" class="inp rc-max" type="number" min="0" step="1"
              placeholder="to" value="${k.qty_reactions_max??''}" onchange="reachChannelEdit()" oninput="this.classList.remove('rc-bad')" aria-label="Reactions (to)"></div>
          <div class="rc-pair"><span class="rc-lbl">Views</span><input id="rc-qv-${i}" class="inp" type="number" min="0" step="1"
              placeholder="views — ${rcZakres(rc.qty_views,rc.qty_views_max)}"
              value="${k.qty_views??''}" onchange="reachChannelEdit()" oninput="this.classList.remove('rc-bad')" aria-label="Views (from)"
            ><span class="rc-to">to</span><input id="rc-qv2-${i}" class="inp rc-max" type="number" min="0" step="1"
              placeholder="to" value="${k.qty_views_max??''}" onchange="reachChannelEdit()" oninput="this.classList.remove('rc-bad')" aria-label="Views (to)"></div>
        </div>
      </div>
    </div>`;
  };
  /* Stan webhooka bota glownego: „auto ready" mowi tylko, ze bot jest adminem.
     Czy Telegram faktycznie wysyla nam posty, wie dopiero getWebhookInfo. */
  const wh=rc.webhook||{};
  const WH={ok:['Telegram reports new posts to the panel instantly','ok'],
    off:['Telegram is not sending this bot\'s updates anywhere','bad'],
    elsewhere:[`Telegram sends this bot's updates to ${esc(wh.host||'another address')}, not to the panel`,'bad'],
    redirect:[`The webhook is set to ${esc(wh.host||'another spelling of this site')}, which redirects — Telegram does not follow redirects, so posts never arrive`,'bad'],
    no_channel_posts:['The webhook skips channel posts','bad'],
    unknown:['Could not check the Telegram connection','unk'],
    no_bot:['No bot token on the server','unk']}[wh.state]||null;
  const whRow=WH?`<div class="mod-row" style="align-items:center;gap:10px;flex-wrap:wrap">
      <span class="status ${WH[1]==='ok'?'funded':WH[1]==='bad'?'failed':'pending'}"><span class="dot"></span>${WH[1]==='ok'?'live':WH[1]==='bad'?'not connected':'unknown'}</span>
      <span style="flex:1;min-width:200px;font-size:12.5px">${WH[0]}
        ${wh.url?`<span class="muted mono" style="display:block;font-size:11px;word-break:break-all">${esc(wh.url)}${
          wh.allowed?' · '+esc(wh.allowed.join(', ')):' · all update types'}${wh.pending?` · <b>${wh.pending}</b> waiting`:''}</span>`:''}
        ${wh.last_error?`<span class="muted" style="display:block;font-size:11.5px">Last Telegram error${wh.last_error_at?' ('+dstr(wh.last_error_at)+')':''}: ${esc(wh.last_error)}</span>`:''}</span>
      ${WH[1]==='bad'&&wh.fixable?`<button class="btn-o sm" onclick="reachFixWebhook(this,${wh.state==='elsewhere'})">Fix</button>`:''}
    </div>`:'';
  return `<div style="margin:2px 0 14px;padding-top:12px;border-top:1px dashed var(--line)">
    <div class="lbl" style="font-size:12px;color:var(--muted);margin-bottom:6px">New posts</div>
    ${whRow}
    <p class="muted" style="font-size:11.5px;margin:6px 0 12px">Backup: every ${rc.scan_every_min||10} minutes the panel
      also reads the public page of each ticked channel, so a post Telegram didn't report still gets
      its reactions and views (posts older than 48 h are skipped).</p>
    <div class="lbl" style="font-size:12px;color:var(--muted);margin-bottom:6px">Channels served
      <span id="rc-ch-st" class="rc-st" role="status" aria-live="polite"></span></div>
    ${lista.length?lista.map(wiersz).join(''):`<p class="muted" style="font-size:12px">No channel is being served yet.</p>`}
    <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px">
      <input id="rc-new" class="inp" style="flex:1;min-width:180px" placeholder="@channel">
      <input id="rc-newlabel" class="inp" style="flex:1;min-width:140px" placeholder="Label (optional)">
      <button class="btn-o" onclick="reachAddChannel(this)">Add channel</button>
    </div>
    <p class="muted" style="font-size:11.5px;margin:8px 0 0">Ticked channels get reactions and
      views under every new post while the bot is on. A channel other than the payout one needs
      ${bot} added as its administrator — Telegram only reports posts from channels the bot
      administers.</p></div>`;
}
async function reachFixWebhook(btn,cudzy){
  if(cudzy&&!await askConfirm({title:'Point the bot at the panel?',
    body:'This bot\'s updates currently go to another address. If another system uses this bot, it will stop receiving them.',
    ok:'Point to the panel'}))return;
  return busy(btn,'Fixing…',async()=>{
    try{const r=await api('/api/admin/reach/webhook',{method:'POST',body:JSON.stringify({force:!!cudzy})});
      toast(r.webhook&&r.webhook.state==='ok'?'Telegram now reports new posts to the panel.':'Saved — check the status line.','ok');
      go(VIEW);
    }catch(e){toast('Error: '+e.message,'err')}
  });
}
async function reachSaveChannels(kanaly,btn){
  return busy(btn,'Saving…',async()=>{
    try{await api('/api/admin/reach/channels',{method:'POST',body:JSON.stringify({channels:kanaly})});
      go(VIEW);   // karta zyje w dwoch widokach — wracamy tam, skad kliknieto
    }catch(e){toast('Error: '+e.message,'err')}
  });
}
function reachCurrentChannels(){
  /* Kanal wyplat wraca na liste po stronie serwera, wiec wysylamy tez jego
     stan — inaczej odznaczenie go nie mialoby jak przetrwac zapisu. */
  const lista=(window._reach&&window._reach.channels)||[];
  /* Puste pole zostaje NULL-em, nie zerem: zero znaczy „nie zamawiaj tego
     wcale", a puste „jak globalnie" — panel nie moze tych stanow zlepic.
     Tryb Range przy kanale: kazdy post dostaje losowa liczbe z „od–do". */
  const ile=id=>{const el=$(id);if(!el)return null;const v=(el.value||'').trim();
    return v===''?null:Number(v)};
  return lista.map((k,i)=>{
    const cb=document.querySelector(`[data-rcch="${i}"]`);
    const box=$(`rc-ch-${i}`),zakres=(box?box.dataset.mode:k.qty_mode)==='range';
    return {username:k.username,label:k.label,on:cb?cb.checked:k.on,
            qty_mode:zakres?'range':'fixed',
            qty_reactions:ile(`rc-qr-${i}`),qty_views:ile(`rc-qv-${i}`),
            qty_reactions_max:zakres?ile(`rc-qr2-${i}`):null,qty_views_max:zakres?ile(`rc-qv2-${i}`):null};
  });
}
/* Przełącznik Fixed/Range przy kanale: pokazuje pola „to" i od razu zapisuje
   tryb (jak każda zmiana na liście kanałów). */
function reachChannelMode(i,m){
  const box=$(`rc-ch-${i}`);if(!box)return;
  box.dataset.mode=m;
  box.querySelectorAll('.rc-ch-seg button').forEach(b=>b.classList.toggle('on',b.dataset.m===m));
  reachChannelEdit();
}
/* Zakres „od–do" przy kanale sprawdzany TUTAJ, przed wysylka: w trakcie
   edycji bywa chwilowo odwrocony (nowe „od" 25 przy starym „do" 20) i serwer
   odbilby go czerwonym toastem, zanim admin zdazy poprawic drugie pole. */
function reachRangeBad(i){
  const box=$(`rc-ch-${i}`);if(!box)return false;
  let zle=false;
  for(const [a,b] of [['rc-qr','rc-qr2'],['rc-qv','rc-qv2']]){
    const lo=$(`${a}-${i}`),hi=$(`${b}-${i}`);if(!lo||!hi)continue;
    const l=lo.value.trim(),h=hi.value.trim();
    const bad=box.dataset.mode==='range'&&h!==''&&(l===''||Number(h)<Number(l));
    /* Wlasna klasa, nie .bad: globalny focusout zdejmuje .bad z kazdego pola,
       ktore przechodzi checkValidity — a odwrocony zakres je przechodzi. */
    hi.classList.toggle('rc-bad',bad);lo.classList.toggle('rc-bad',bad&&l==='');
    if(bad)zle=true;
  }
  return zle;
}
/* Pola przy kanale zapisuja sie PO CICHU, bez przerysowania widoku. Pelne
   go(VIEW) po kazdym polu podmienialo karte sekunde pozniej — akurat wtedy,
   gdy admin pisal juz w nastepnym polu: fokus i wpisane cyfry znikaly.
   Stan zbierany od razu przy zmianie (po przejsciu na inna zakladke pol juz
   nie ma), wysylka w kolejce — dwa POST-y nie wyprzedza sie nawzajem. */
let _rcQ=Promise.resolve(),_rcN=0;
function reachChannelEdit(){
  const lista=(window._reach&&window._reach.channels)||[];
  const st=$('rc-ch-st');
  if(lista.map((k,i)=>reachRangeBad(i)).some(Boolean)){
    if(st){st.textContent='“to” can’t be below “from” — not saved';st.className='rc-st bad'}
    return;
  }
  const kanaly=reachCurrentChannels(),n=++_rcN;
  if(st){st.textContent='Saving…';st.className='rc-st'}
  _rcQ=_rcQ.then(async()=>{
    if(n!==_rcN)return;   // czeka juz nowszy komplet — ten jest nieaktualny
    try{
      await api('/api/admin/reach/channels',{method:'POST',body:JSON.stringify({channels:kanaly})});
      if(n===_rcN&&st){st.textContent='Saved';st.className='rc-st ok'}
    }catch(e){
      if(st){st.textContent='Not saved';st.className='rc-st bad'}
      toast('Error: '+e.message,'err');
    }
  });
  return _rcQ;
}
async function reachAddChannel(btn){
  const nazwa=($('rc-new').value||'').trim();
  if(!nazwa){toast('Paste a channel name first.','err');return}
  const lista=reachCurrentChannels();
  lista.push({username:nazwa,label:($('rc-newlabel').value||'').trim(),on:true});
  return reachSaveChannels(lista,btn);
}
async function reachDropChannel(username){
  return reachSaveChannels(reachCurrentChannels().filter(k=>k.username!==username));
}
/* Odtwarzanie treści ze starego kanału. Plik wgrywa się TUTAJ, bo archiwum nie
   leży w repozytorium i leżeć nie może — jest publiczne, a to treści partnera. */
async function archiveFilePosts(){
  const f=($('arch-file')||{}).files?.[0];
  if(!f)return null;
  try{
    const d=JSON.parse(await f.text());
    const posts=Array.isArray(d)?d:d.posts;
    if(!Array.isArray(posts))throw new Error('no "posts" array');
    return posts;
  }catch(e){toast('That file does not look like a channel archive — '+e.message,'err');return null}
}
/* Podglad liczony na serwerze TĄ SAMĄ funkcją, która potem importuje — inaczej
   panel obiecywałby co innego, niż wykona import. */
async function archivePreview(){
  const posts=await archiveFilePosts(); if(!posts)return;
  try{
    const r=await api('/api/admin/archive/import',{method:'POST',
      body:JSON.stringify({posts,dry_run:true})});
    $('arch-info').innerHTML=`<b>${r.total}</b> posts in the file · <b>${r.auto}</b> will be `
      +`scheduled · <b>${r.manual}</b> land as drafts, because they make a time-bound claim `
      +`(“last month”, a named month, a date). Repeated months later those simply read false, `
      +`and the <span class="mono">archive:</span> proof cannot catch it — it confirms where `
      +`the text came from, not that the numbers still hold.`;
  }catch(e){toast('Could not read the file — '+e.message,'err')}
}
async function importArchive(){
  const posts=await archiveFilePosts();
  if(!posts){toast('Pick the archive file first.','err');return}
  const h=Number(($('arch-h')||{}).value||24);
  if(!(h>=1&&h<=168)){toast('Hours must be between 1 and 168.','err');return}
  if(!await askConfirm({title:'Queue the archived posts?',
      body:`They go out one every ${h} h, oldest first. Anything making a time-bound claim `
           +`lands as a draft instead — it keeps its slot but will not go out until you `
           +`approve it.`,
      ok:'Queue'}))return;
  try{
    const r=await api('/api/admin/archive/import',{method:'POST',
      body:JSON.stringify({posts,every_hours:h})});
    const bez=r.photos_not_restored||[];
    toast(`Queued ${r.added} posts (${r.needs_review} need a look, ${r.skipped} already there)`
      +(r.photos_restored?` · photos put back on ${r.photos_restored} queued posts`:'')
      +(r.photos_missing?` · ${r.photos_missing} photos could not be copied — those posts wait as drafts`:'')
      +(bez.length?` · ${bez.length} queued posts still have no photo — see below`:'')+'.');
    if(bez.length){
      // Zostaje na ekranie importu: powod (miniatura filmu, nieudane pobranie)
      // jest tym, co trzeba wiedziec, zeby dopiac grafike recznie.
      $('arch-info').innerHTML='<b>Still without a photo:</b><br>'+bez.map(esc).join('<br>');
      return;
    }
    go('telegram');
  }catch(e){toast('Import failed — '+e.message,'err')}
}

/* ---------- kolejka postów na kanały ---------- */
/* Odmowa walidatora to informacja dla piszącego, nie błąd techniczny — dlatego
   trafia do toasta w CAŁOŚCI („statystyka wynosi dziś X, a post zakłada Y"),
   zamiast zostać zamieniona na ogólne „nie udało się zapisać". */
async function approvePost(id){
  try{
    await api(`/api/admin/channel-posts/${id}/approve`,{method:'POST'});
    toast('Approved. Schedule it, or publish now.');
    go('telegram');
  }catch(e){toast('Not approved — '+e.message,'err')}
}
async function publishPost(id){
  if(!await askConfirm({title:'Publish to the channel?',
      body:'The claims are re-checked first: a post approved earlier must still be true now.',
      ok:'Publish'}))return;
  try{
    await api(`/api/admin/channel-posts/${id}/publish`,{method:'POST'});
    toast('Published.');
    go('telegram');
  }catch(e){toast('Not published — '+e.message,'err')}
}
/* Termin wpisuje się lokalnym czasem przeglądarki; `toISOString()` przelicza go
   na UTC, bo w tym backendzie wszystkie znaczniki są w UTC. Bez tego post
   zaplanowany na 18:00 wyszedłby o 20:00 latem. */
async function schedulePost(id){
  const teraz=new Date(Date.now()-new Date().getTimezoneOffset()*60000)
    .toISOString().slice(0,16);
  const kiedy=prompt('When should it go out? (YYYY-MM-DDTHH:MM, your local time)',teraz);
  if(!kiedy)return;
  const d=new Date(kiedy);
  if(isNaN(d)){toast('That date does not parse.','err');return}
  try{
    await api(`/api/admin/channel-posts/${id}/schedule`,{method:'POST',
      body:JSON.stringify({scheduled_for:d.toISOString()})});
    toast('Scheduled. The tick releases one overdue post per run.');
    go('telegram');
  }catch(e){toast('Not scheduled — '+e.message,'err')}
}
async function deletePost(id){
  const p=_postyKolejki[id]||{};
  const wyszedl=p.status==='published';
  if(!await askConfirm({title:'Delete this post?',
    body:wyszedl?'It is <b>published</b> — this removes it from the Telegram channel as well, for everyone. Views and reactions go with it.'
                :'It has not been published — it just leaves the queue.',
    ok:'Delete',danger:true}))return;
  try{
    await api(`/api/admin/channel-posts/${id}`,{method:'DELETE'});
    toast(wyszedl?'Removed from the channel and the queue.':'Removed from the queue.');
    go('telegram');
  }catch(e){
    /* Telegram odmówił (bot bez uprawnień, wiadomość już skasowana ręcznie):
       wiersz został. Drugie pytanie kasuje SAM wiersz — świadomie. */
    if(wyszedl&&/Telegram refused/i.test(e.message)){
      if(!await askConfirm({title:'Telegram would not delete it',
        body:esc(e.message)+'<br><br>Delete only the queue entry? The post stays on the channel unless you remove it there.',
        ok:'Delete the entry only',danger:true}))return;
      try{await api(`/api/admin/channel-posts/${id}?force=1`,{method:'DELETE'});toast('Queue entry removed.');go('telegram')}
      catch(e2){toast('Error: '+e2.message,'err')}
      return;
    }
    toast('Error: '+e.message,'err');
  }
}
/* ---------- podgląd posta jak na Telegramie + edycja w tym samym oknie ---------- */
/* Kopia robocza siedzi w `_tgp`, a nie w polach formularza: makieta, licznik
   i zapis czytają jedno źródło, więc to, co widać, jest tym, co pójdzie na
   serwer. Logika Telegrama (parser znaczników, wybór grafiki) żyje
   w tg-preview.js, żeby dało się ją sprawdzić bez przeglądarki. */
let _postyKolejki={},_tytulyKanalow={},_tgp=null;
const TGP_KANALY={mgmt:'Account Management',payouts:'Payouts',trackrecord:'Track Record'};

/* „Preview" opublikowanego posta prowadzi DO POSTA — na kanał, nie do makiety.
   Makieta ma sens, dopóki post nie wyszedł; potem prawdą jest to, co wisi na
   Telegramie, i tam ma trafić klikający. Kanał prywatny dostaje link
   t.me/c/… (backend `telegram.post_url`); bez linku zostaje komunikat. */
function previewPost(id){
  const p=_postyKolejki[id];
  if(!p){toast('This post is no longer in the queue — refresh the tab.','err');return}
  if(p.status==='published'){
    if(p.post_url)window.open(p.post_url,'_blank','noopener');
    else toast('No link to this post — the channel has no username and no message id was stored. Use Edit to see the text.','err',8000);
    return;
  }
  editPost(id);
}
/* Edycja w oknie bocznym. Post nieopublikowany: tekst i grafika, zapis cofa do
   szkicu (i ponownie zatwierdza, jeśli był zatwierdzony). Post OPUBLIKOWANY:
   sam tekst — zapis idzie na Telegram (`editMessageText`/`Caption`) i dopiero
   po jego zgodzie do bazy; grafiki tą drogą Telegram nie podmienia. */
function editPost(id){
  const p=_postyKolejki[id];
  if(!p){toast('This post is no longer in the queue — refresh the tab.','err');return}
  _tgp={...p,media_url:p.media_url||'',_wymiary:'',
        _oryginal:{kind:p.kind,media_url:p.media_url||''}};
  const wyszedl=p.status==='published';
  openOver(wyszedl?'Edit the published post':'Preview on Telegram',`
    <div id="tgp-live"></div>
    <div id="tgp-stan" style="margin-top:10px"></div>
    <div class="tgp-edit">
      <label class="muted" for="tgp-body">Text · Telegram HTML only: &lt;b&gt; &lt;i&gt; &lt;u&gt; &lt;s&gt;
        &lt;a href&gt; &lt;code&gt; &lt;blockquote&gt;</label>
      <textarea id="tgp-body" class="inp" rows="10" oninput="_tgp.body=this.value;tgpOdswiez()"></textarea>
      <p class="tgp-hint">A line that is just <b>Get started</b> or <b>Click here…</b>, and every
        <b>@…admin</b> mention, goes out as a link to that admin's DM with the message typed in —
        like on the old channel. Text you already wrapped in &lt;a href&gt; stays as written.</p>
      ${wyszedl?`<p class="tgp-hint">Published${p.post_url?' — <a href="'+esc(p.post_url)+'" target="_blank" rel="noopener">open on Telegram</a>':''}.
        Saving rewrites the text on the channel in place (views and reactions stay). The graphic
        cannot be swapped on a published post — delete and post again for that.</p>`
      :`<label class="muted">Graphic</label>
      <div class="tgp-media-row">
        <span id="tgp-media-lbl" class="tgp-media-lbl"></span>
        <label class="btn-o sm tgp-file">Upload image<input type="file"
          accept="image/png,image/jpeg" onchange="tgpWgraj(this)"></label>
        <button class="btn-o sm" id="tgp-bez" onclick="tgpBezGrafiki()">Remove</button>
        <button class="btn-o sm" id="tgp-przywroc" onclick="tgpPrzywroc()">Restore original</button>
      </div>
      <p class="tgp-hint">PNG or JPG, up to 5 MB. Our own graphics (payout certificates) are
        <b>1320 × 1320 px</b>, square — upload that size and the channel stays consistent.
        Portrait up to 4:5 (1080 × 1350) also shows in full; the preview follows the file's
        proportions.</p>`}
      <div style="display:flex;gap:8px;margin-top:6px">
        <button class="btn-o lg" style="flex:1" onclick="closeOver()">Cancel</button>
        <button class="btn-p lg" style="flex:1" id="tgp-zapisz" onclick="tgpZapisz()">${wyszedl?'Save to Telegram':'Save'}</button>
      </div>
      ${wyszedl?'':`<p class="tgp-hint">${p.status==='approved'||p.status==='scheduled'
        ?'Saving re-runs the approval checks, so the post keeps its place'
          +(p.scheduled_for?' and its time ('+esc(dstr(p.scheduled_for))+')':'')
          +' — or tells you why it cannot.'
        :'This post is a draft: saving keeps it a draft until you approve it.'}</p>`}
    </div>`);
  $('tgp-body').value=p.body||'';
  tgpOdswiez();
}

function tgpOdswiez(){
  const p=_tgp;
  if(!p||!$('tgp-live'))return;
  const kiedy=p.published_at||p.scheduled_for;
  const godzina=(kiedy?dutc(kiedy):new Date()).toLocaleTimeString('en-GB',
    {timeZone:'Europe/Warsaw',hour:'2-digit',minute:'2-digit'});
  $('tgp-live').innerHTML=tgMakieta({
    tytul:_tytulyKanalow[p.channel]||TGP_KANALY[p.channel]||p.channel,godzina,post:p});
  tgDopasujZrzuty($('tgp-live'));

  const t=tgHtml(p.body),g=tgGrafika(p),limit=tgLimit(p.kind,g.typ);
  const problemy=[...t.problemy];
  if(g.problem)problemy.push(g.problem);
  if(t.widoczne>limit)problemy.push(`The text has ${t.widoczne} characters and the limit `
    +`${limit===TG_LIMIT_TEKSTU?'for this post':'under a video or page screenshot'} is ${limit} — it will not be approved.`);
  // Telegram tnie podpis pod zdjeciem na 1024 znakach; dluzszy tekst wychodzi
  // jako zwykly post z duzym podgladem tego zdjecia nad tekstem.
  const dlugi=g.typ==='image'&&t.widoczne>TG_LIMIT_PODPISU;
  const zrodlo={image:dlugi?'ready image, shown as a large preview above the text (over 1,024 characters is too long for a photo caption)'
      :'ready image — Telegram fetches this exact file',
    page:'screenshot of a page — the channel gets a 1320 × 1320 px capture of what you see here',
    video:'video clip',none:'no graphic, text only'}[g.typ];
  $('tgp-stan').innerHTML=`<div class="tgp-counter${t.widoczne>limit?' over':''}">`
    +`${t.widoczne} / ${limit} characters · ${esc(zrodlo)}</div>`
    +(problemy.length?`<div class="warn-box" style="margin-top:8px"><div>${problemy.map(esc).join('<br>')}</div></div>`:'');

  if($('tgp-media-lbl')){
    $('tgp-media-lbl').textContent=g.typ==='none'&&!p.media_url?'none'
      :p._wymiary?'uploaded · '+p._wymiary
      :String(p.media_url).replace(/^https?:\/\//,'');
    const zmieniona=p.kind!==p._oryginal.kind||(p.media_url||'')!==p._oryginal.media_url;
    $('tgp-przywroc').hidden=!zmieniona;
    $('tgp-bez').hidden=p.kind==='text'&&!p.media_url;
  }
}

/* Wgranie NIE zmienia posta — daje adres, który trafia do kopii roboczej.
   Post zmienia się dopiero przy „Save", tą samą bramką co tekst. */
async function tgpWgraj(inp){
  const f=inp.files&&inp.files[0];
  inp.value='';
  if(!f||!_tgp)return;
  if(f.size>5*1024*1024){toast('The image is over 5 MB — Telegram refuses photos sent by URL above that.','err');return}
  const fd=new FormData();
  fd.append('file',f);
  toast('Uploading…');
  try{
    // Własne nagłówki, bo domyślne `api()` wymusza JSON, a to jest multipart.
    const r=await api('/api/admin/post-media',{method:'POST',body:fd,timeoutMs:60000,
      headers:TOKEN?{Authorization:'Bearer '+TOKEN}:{}});
    Object.assign(_tgp,{kind:'photo',media_url:r.url,_wymiary:`${r.width} × ${r.height} px`});
    tgpOdswiez();
    toast(`Uploaded, ${r.width} × ${r.height} px. Save to put it on the post.`);
  }catch(e){toast('Not uploaded — '+e.message,'err')}
}
function tgpBezGrafiki(){Object.assign(_tgp,{kind:'text',media_url:'',_wymiary:''});tgpOdswiez()}
function tgpPrzywroc(){
  Object.assign(_tgp,{kind:_tgp._oryginal.kind,media_url:_tgp._oryginal.media_url,_wymiary:''});
  tgpOdswiez();
}

/* Edycja na serwerze cofa post do szkicu (zmieniona treść nie jest już tą
   zatwierdzoną). Gdyby na tym się kończyło, zaplanowany post po poprawce
   literówki cicho wypadałby z planu — a „Save" ma znaczyć „wyjdzie tak, jak
   widzę". Dlatego post, który BYŁ zatwierdzony, od razu przechodzi to samo
   zatwierdzenie jeszcze raz: walidator sprawdza nową treść, termin zostaje.
   Odmowa jest pokazana w całości, a post zostaje szkicem — nie udajemy sukcesu. */
async function tgpZapisz(){
  const p=_tgp;
  if(!p)return;
  const body=(p.body||'').trim();
  if(!body){toast('The post has no text.','err');return}
  const bylZatwierdzony=p.status==='approved'||p.status==='scheduled';
  const btn=$('tgp-zapisz');
  if(btn)btn.disabled=true;
  try{
    await api(`/api/admin/channel-posts/${p.id}`,{method:'PATCH',body:JSON.stringify({
      channel:p.channel,kind:p.kind,body,media_url:p.media_url||null,
      proof:p.proof||'',scheduled_for:p.scheduled_for||null})});
    if(p.status==='published'){
      toast('Text updated on Telegram.');
      closeOver();go('telegram');return;
    }
    if(bylZatwierdzony){
      try{
        await api(`/api/admin/channel-posts/${p.id}/approve`,{method:'POST'});
        toast(p.scheduled_for?'Saved — it goes out exactly as previewed, on its schedule.'
                             :'Saved and approved — publish or schedule it.');
      }catch(e){toast('Saved, but it is a draft again: '+e.message,'err',10000)}
    }else toast('Saved as a draft. Approve it to send.');
    closeOver();
    go('telegram');
  }catch(e){toast('Not saved — '+e.message,'err')}
  finally{if(btn)btn.disabled=false}
}

function newChannelPost(kanal){
  const box=document.createElement('div');
  box.id='cpost-modal';box.className='modal-wrap';
  const opt=(v,l)=>`<option value="${v}"${v===(kanal||'mgmt')?' selected':''}>${l}</option>`;
  box.innerHTML=`<div class="modal" onclick="event.stopPropagation()" style="max-width:720px">
    <div class="modal-head"><h3>New channel post</h3>
      <button class="icon-btn" onclick="document.getElementById('cpost-modal').remove()">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div>
    <p class="muted" style="font-size:12.5px;margin-bottom:14px">Every figure needs a source.
      With no <code>proof</code> a post may not carry an amount or a percentage.
      <code>payout:&lt;cert_token&gt;</code> pins every amount to that payout;
      <code>stat:&lt;key&gt;:gte:&lt;value&gt;</code> is re-checked against live numbers —
      once at approval and again right before it goes out.</p>
    <div class="stack">
      <div class="pool-form">
        <div><label class="muted" style="font-size:12px">Channel</label>
          <select id="cp-ch" class="inp">
            ${opt('mgmt','Account Management')}${opt('payouts','Payouts')}${opt('trackrecord','Track Record')}
          </select></div>
        <div><label class="muted" style="font-size:12px">Type</label>
          <select id="cp-kind" class="inp"><option value="text">Text</option><option value="photo">Photo</option><option value="video">Video</option></select></div>
      </div>
      <textarea id="cp-body" class="inp" rows="9" placeholder="Post body — HTML allowed"></textarea>
      <input id="cp-proof" class="inp" placeholder="proof — empty, payout:&lt;cert_token&gt; or stat:payouts_total_usd:gte:186000">
      <input id="cp-media" class="inp" placeholder="photo: URL of a ready image, or of a page to screenshot · video: URL of the .mp4">
      <div style="display:flex;gap:8px">
        <button class="btn-o lg" style="flex:1" onclick="document.getElementById('cpost-modal').remove()">Cancel</button>
        <button class="btn-p lg" style="flex:1" onclick="saveChannelPost()">Save as draft</button>
      </div>
      <p class="hint">A draft publishes nothing. Approving is the moment a person takes
        responsibility for the wording — so it is a separate click, not a checkbox here.</p>
    </div></div>`;
  box.onclick=()=>box.remove();
  document.body.appendChild(box);
}
async function saveChannelPost(){
  const body=($('cp-body').value||'').trim();
  if(!body){toast('The post has no body.','err');return}
  try{
    await api('/api/admin/channel-posts',{method:'POST',body:JSON.stringify({
      channel:$('cp-ch').value, kind:$('cp-kind').value, body,
      proof:($('cp-proof').value||'').trim(),
      media_url:($('cp-media').value||'').trim()||null})});
    document.getElementById('cpost-modal')?.remove();
    toast('Saved as a draft. Approve it when the claims check out.');
    go('telegram');
  }catch(e){toast('Not saved — '+e.message,'err')}
}

/* Karta kanalu track record. Stoi obok obu botow, bo jest tym samym rodzajem
   rzeczy — narzedziem jednego kanalu. Wczesniej przycisk siedzial w pasku
   kolejki postow, czyli przy CZYMS INNYM: kolejka dotyczy account managementu,
   a to sa cztery plakaty na osobnym kanale. */
function trackRecordCardHtml(tr){
  if(!tr||!tr.key)return'';
  const zdrowie=tr.bot_admin===true
    ?`<span class="status funded"><span class="dot"></span>administrator</span>`
    :tr.bot_admin===false
      ?`<span class="status failed"><span class="dot"></span>no access</span>`
      :`<span class="status pending"><span class="dot"></span>not checked</span>`;
  return `<div class="sec-card" style="max-width:560px"><h3>Track Record</h3>
    <div class="chip-row" style="margin-bottom:12px">
      ${zdrowie}
      ${tr.handle?`<a class="chip" href="https://t.me/${esc(tr.handle.slice(1))}" target="_blank" rel="noopener">${esc(tr.handle)}</a>`:''}
      ${tr.bot_username?`<span class="chip">bot <b>@${esc(tr.bot_username)}</b></span>`:''}
    </div>
    <p class="muted" style="font-size:12.5px;margin:0 0 12px;line-height:1.55">
      Four posters that are <b>edited in place</b>, never reposted — that is how they keep the
      views and reactions they have collected. Refreshing recalculates the series on the site
      first, then redraws the posters from it and rewrites the channel description.</p>
    ${trCeleHtml(tr)}
    ${tr.refresh_ready||trLustra().length
      ?`<button class="btn-p" onclick="refreshTrackRecord(this)">Refresh track record</button>`
      :`<div class="warn-box" style="margin:0"><div>Set <span class="mono">TRACKRECORD_DEPLOY_HOOK</span>
         to the site's Vercel deploy hook to get the button here. Vercel picks a changed variable
         up on the <b>next build</b>, so nothing happens until one runs.</div></div>`}
    ${tr.workflow_url?`<a class="btn-o" style="margin-left:8px" target="_blank" rel="noopener"
      href="${esc(tr.workflow_url)}">Past runs</a>`:''}
    <p class="hint" style="margin-top:10px">It takes a few minutes and you will not see it finish
      here — the posts change on the channel.</p>
  </div>`;
}

/* Lustra kanalu Track Record z panelu botow (admin-tg-bots.js) — ich kopie
   plakatow odswieza PTF sam, bo edycji robionych przez bota glownego
   Telegram nam nie zglasza. */
function trLustra(){
  return (typeof _tgb!=='undefined'&&_tgb?_tgb.mirrors:[]).filter(m=>m.source==='env:trackrecord');
}
function trCeleHtml(tr){
  const lustra=trLustra();
  const boty=typeof _tgb!=='undefined'&&_tgb?_tgb.bots.filter(b=>!(_tgb.off_bots||[]).includes(b.key)):[];
  const nazwa=k=>{const c=(_tgb.channels||[]).find(x=>x.key===k);return c?c.title:k};
  return `<div style="margin:0 0 12px;display:grid;gap:6px">
    <div class="muted" style="font-size:12px">Refresh on</div>
    <label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="tr-site" ${tr.refresh_ready?'checked':'disabled'}>
      <span><b>${esc(tr.handle||'Old channel')}</b> <span class="muted" style="font-size:12px">— site pipeline${tr.refresh_ready?'':' (set TRACKRECORD_DEPLOY_HOOK)'}</span></span></label>
    ${lustra.map(m=>`<label style="display:flex;gap:8px;align-items:center"><input type="checkbox" class="tr-kopia" value="${esc(m.id)}" checked>
      <span><b>${esc(nazwa(m.target))}</b> <span class="muted" style="font-size:12px">— copy${m.refreshed_at?`, refreshed ${dstr(m.refreshed_at)}${m.refresh_result?' · '+esc(m.refresh_result):''}`:''}${m.refresh_at?`, next ${dstr(m.refresh_at)}`:''}</span></span></label>`).join('')}
    ${lustra.length?`<label style="display:flex;gap:8px;align-items:center;margin-top:4px"><span class="muted" style="font-size:12px">Copies with</span>
      <select id="tr-bot" class="inp" style="max-width:260px"><option value="">the bot that copied them</option>
      ${boty.map(b=>`<option value="${esc(b.key)}">${esc(typeof tgbNazwaBota==='function'?tgbNazwaBota(b):b.label)}</option>`).join('')}</select></label>`
      :`<div class="muted" style="font-size:12px">To refresh a copy on a new channel too, add a mirror from Track Record in <b>Bots &amp; channels</b>.</div>`}
  </div>`;
}

/* Reczne odswiezenie track recordu. Panel nie rysuje plakatow i nie edytuje
   postow — pociaga za jeden sznurek: deploy strony przelicza serie, a udany
   deploy budzi workflow, ktory zrzuca strone na cztery plakaty, podmienia je
   w ISTNIEJACYCH postach (zostaja przy swoich wyswietleniach i reakcjach)
   i przepisuje opis kanalu. Odpowiedz to 202 — przyjete, nie zrobione. */
async function refreshTrackRecord(btn){
  const site=!!($('tr-site')&&$('tr-site').checked);
  const copies=[...document.querySelectorAll('.tr-kopia:checked')].map(x=>x.value);
  const bot=$('tr-bot')?$('tr-bot').value:'';
  if(!site&&!copies.length){toast('Tick at least one channel.','err');return}
  if(!await askConfirm({title:'Refresh the track record?',
      body:(site?'The site recalculates the series from the live panel, then the four posters are '
        +'redrawn and swapped into the existing posts, and the channel description is rewritten. '
        +'It takes a few minutes and you will not see it finish here — check the channel.':'')
        +(copies.length?(site?`<br><br>The copies on the new channel follow about 12 minutes later, from the fresh posters.`
          :'The copies on the new channel are rewritten from the current posts on the old channel, now.'):''),
      ok:'Refresh'}))return;
  return busy(btn,'Starting…',async()=>{
    try{
      const r=await api('/api/admin/trackrecord/refresh',{method:'POST',timeoutMs:60000,
        body:JSON.stringify({site,copies,bot})});
      toast(r.detail||'Refresh started.','ok',9000);
      go('telegram');
    }catch(e){toast('Not started — '+e.message,'err',9000)}
  });
}

/* Czyszczenie listy kanałów Reach BOT-a. Kanał wypłat wraca na listę sam —
   tak działa `reach.kanaly()`, więc pusta lista nie znaczy „nic nie podbijamy". */
async function clearReachChannels(){
  if(!await askConfirm({title:'Clear the channel list?',
      body:'Only the payouts channel stays — it comes back on the list by itself. You add the rest by hand.',
      ok:'Clear'}))return;
  try{
    await api('/api/admin/reach/channels',{method:'POST',body:JSON.stringify({channels:[]})});
    toast('List cleared.');
    go(VIEW);
  }catch(e){toast('Error: '+e.message,'err')}
}

/* Karta Payout BOT-a. Wyjeta z widoku ustawien, bo pokazuje sie teraz
   w zakladce Telegram — jedno miejsce na wszystko, co dotyczy kanalow.
   Wywolanie z dwoch widokow bylo tansze niz druga kopia markupu, ktora
   rozjechalaby sie przy pierwszej zmianie tekstu. */
function payoutCardHtml(pb){
  if(!pb)return'';
  const brakuje=[!pb.telegram_ready?'Telegram channel':null,!pb.renderer_ready?'certificate renderer':null].filter(Boolean);
  return `<div class="sec-card" style="max-width:560px"><h3>Payout BOT</h3>
      <div class="chip-row" style="margin-bottom:12px">
        <span class="status ${pb.enabled?'funded':'pending'}"><span class="dot"></span>${pb.enabled?'running':'off'}</span>
        <span class="chip">window <b>${String(pb.win_from).padStart(2,'0')}:00&ndash;${String(pb.win_to).padStart(2,'0')}:00 ${esc(pb.timezone||'Warsaw')}</b></span>
        <span class="chip">today's slot <b>${esc(pb.today_slot||'--:--')} ${esc(pb.timezone||'Warsaw')}</b></span>
        <span class="chip">on landing <b>${pb.lp_pct}%</b></span>
        <span class="chip">last run <b>${esc(pb.last_day||'never')}</b></span>
        ${pb.last_result?`<span class="chip" ${/FAILED/.test(pb.last_result)?'style="border-color:var(--red-line);color:var(--red)"':''}>last post <b>${esc(pb.last_result)}</b></span>`:''}
      </div>
      ${brakuje.length?`<div class="warn-box" style="margin:0 0 12px">
        <div><b>Not configured yet: ${brakuje.join(' and ')}</b>
        The payout and its certificate are still created, but nothing is published.
        Set <span class="mono">TELEGRAM_BOT_TOKEN</span>, <span class="mono">TELEGRAM_CHAT_ID</span>
        and <span class="mono">SHOT_API_URL</span> in the environment.</div></div>`:''}
      <div class="pool-form">
        <div><label class="muted" style="font-size:12px">Window from (Warsaw hour)</label>
          <input id="pb-from" class="inp" type="number" min="0" max="23" step="1" value="${pb.win_from}"></div>
        <div><label class="muted" style="font-size:12px">Window to (Warsaw hour)</label>
          <input id="pb-to" class="inp" type="number" min="0" max="23" step="1" value="${pb.win_to}"></div>
        <div><label class="muted" style="font-size:12px">Chance of landing page %</label>
          <input id="pb-lp" class="inp" type="number" min="0" max="100" step="1" value="${pb.lp_pct}"></div>
        <div><label class="muted" style="font-size:12px">Profit min %</label>
          <input id="pb-min" class="inp" type="number" min="0.5" max="40" step="0.1" value="${pb.gross_min_pct}"></div>
        <div><label class="muted" style="font-size:12px">Profit max %</label>
          <input id="pb-max" class="inp" type="number" min="0.5" max="40" step="0.1" value="${pb.gross_max_pct}"></div>
      </div>
      <div style="margin-bottom:12px"><label class="muted" style="font-size:12px">Account sizes</label>
        <input id="pb-sizes" class="inp" value="${pb.sizes.map(n=>n.toFixed(0)).join(',')}" placeholder="50000,100000,200000"></div>
      <div style="display:flex;gap:10px;flex-wrap:wrap">
        <button class="btn-p" onclick="savePayoutBot()">Save settings</button>
        <button class="btn-o" onclick="togglePayoutBot(${pb.enabled?'false':'true'})">${pb.enabled?'Turn off':'Turn on'}</button>
        <button class="btn-o" onclick="runPayoutBot()">Run once now</button>
      </div>
      <p class="muted" style="font-size:12px;margin-top:10px;line-height:1.55">
        Creates <b>one payout a day</b> with today's date and a funded archive account behind it.
        The posting minute is <b>drawn fresh every day</b> inside your window (Warsaw time,
        DST-aware), so posts never land at the same time twice. Site traffic releases the post at
        that exact minute; with zero traffic it falls back to the daily tick, which fires from the
        start of the window. <b>Every payout gets a public certificate</b> and is posted to
        the channel; only the share above lands on the certificate strip on the landing page, so it
        does not fill up with the same entries.
        <b>Run once now</b> replaces today's automatic run rather than adding to it.</p></div>`;
}

function reachCardHtml(rc){
  window._reach=rc;
  if(!rc)return'';
  const b=rc.balance||{};
  const saldo=b.error?`<span class="chip" style="border-color:var(--red-line);color:var(--red)">balance <b>${esc(b.error)}</b></span>`
    :`<span class="chip">balance <b>$${fmt(b.value)}</b></span>
      <span class="chip"${b.low?' style="border-color:var(--red-line);color:var(--red)"':''}>about <b>${b.posts_left}</b> more posts</span>
      <span class="chip">${rc.cost_from==='provider'?'':'~'}<b>$${(rc.unit_cost||0).toFixed(3)}</b> per post</span>`;
  return `<div class="sec-card" style="max-width:560px"><h3>Reach BOT</h3>
    <div class="chip-row" style="margin-bottom:12px">
      <span class="status ${rc.enabled?'funded':'pending'}"><span class="dot"></span>${rc.enabled?'running':'off'}</span>
      ${rc.provider_ready?saldo:''}
      ${rc.last_result?`<span class="chip">last <b>${esc(rc.last_result)}</b></span>`:''}
    </div>
    ${rc.reactions_positive===false?`<div class="warn-box" style="margin:0 0 12px">
      <div><b>This is not the positive reactions service.</b> Service
      <span class="mono">${rc.svc_reactions}</span> is
      &bdquo;${esc(rc.name_reactions)}&rdquo; — the negative variant sits one id away from the
      positive one, so check the id before turning this on.</div></div>`:''}
    ${!rc.provider_ready?`<div class="warn-box" style="margin:0 0 12px">
      <div><b>Provider not configured.</b> Set <span class="mono">REACH_API_URL</span> and
      <span class="mono">REACH_API_KEY</span> in the environment. Posts still go out, they just
      get no extra reach.</div></div>`:''}
    <div class="rc-qty" id="rc-qty" data-mode="${rc.qty_mode||'fixed'}">
      <div class="seg" style="margin-bottom:10px" role="radiogroup" aria-label="Amount per post">
        ${[['fixed','Fixed'],['range','Range']].map(([m,l])=>`<button type="button" data-all="1"
          class="${(rc.qty_mode||'fixed')===m?'on':''}" onclick="reachQtyMode('${m}')">${l}</button>`).join('')}</div>
      <div class="pool-form">
        <div><label class="muted" style="font-size:12px">Reactions per post</label>
          <div class="rc-pair"><input id="rc-qr" class="inp" type="number" min="0" step="1" value="${rc.qty_reactions}"
            aria-label="Reactions (from)"><span class="rc-to">to</span><input id="rc-qr2" class="inp" type="number" min="0"
            step="1" value="${rc.qty_reactions_max??rc.qty_reactions}" aria-label="Reactions (to)"></div></div>
        <div><label class="muted" style="font-size:12px">Views per post</label>
          <div class="rc-pair"><input id="rc-qv" class="inp" type="number" min="0" step="1" value="${rc.qty_views}"
            aria-label="Views (from)"><span class="rc-to">to</span><input id="rc-qv2" class="inp" type="number" min="0"
            step="1" value="${rc.qty_views_max??rc.qty_views}" aria-label="Views (to)"></div></div>
        <div><label class="muted" style="font-size:12px">Warn below ($)</label>
          <input id="rc-min" class="inp" type="number" min="0" step="0.5" value="${rc.min_balance}"></div>
      </div>
      <p class="muted rc-range-hint" style="font-size:11.5px;margin:-4px 0 10px">Each post gets a random
        number from each range, so no two posts show exactly the same counts. The balance check
        counts the top of the range.</p>
    </div>
    ${reachChannelsHtml(rc)}

    <details style="margin:2px 0 12px">
      <summary class="muted" style="font-size:12px;cursor:pointer">Provider services</summary>
      <div class="pool-form" style="margin-top:8px">
        <div><label class="muted" style="font-size:12px">Reactions service id</label>
          <input id="rc-sr" class="inp" type="number" min="1" step="1" value="${rc.svc_reactions}"></div>
        <div><label class="muted" style="font-size:12px">Views service id</label>
          <input id="rc-sv" class="inp" type="number" min="1" step="1" value="${rc.svc_views}"></div>
      </div>
      ${rc.name_reactions?`<p class="muted" style="font-size:11.5px;margin:8px 0 0">
        Ordering <b>${esc(rc.name_reactions)}</b>${rc.name_views?` and <b>${esc(rc.name_views)}</b>`:''}.</p>`:''}
      <p class="muted" style="font-size:11.5px;margin:6px 0 0">Which product to order at the
        provider. Only worth touching if a service is retired or you want a different one —
        the price per post is read from the provider's own price list.</p>
    </details>
    <div style="display:flex;gap:10px;flex-wrap:wrap">
      <button class="btn-p" onclick="saveReach(this)">Save settings</button>
      <button class="btn-o" onclick="toggleReach(${rc.enabled?'false':'true'},this)">${rc.enabled?'Turn off':'Turn on'}</button>
      <button class="btn-o" onclick="clearReachChannels()">Clear channel list</button>
    </div>
    <div style="margin-top:14px;padding-top:14px;border-top:1px dashed var(--line)">
      <label class="muted" style="font-size:12px">Boost a single post</label>
      <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:4px">
        <input id="rc-link" class="inp" style="flex:1;min-width:220px" placeholder="https://t.me/channel/123">
        <input id="rc-bqr" class="inp" style="width:112px" inputmode="numeric" placeholder="reactions">
        <input id="rc-bqv" class="inp" style="width:112px" inputmode="numeric" placeholder="views">
        <button class="btn-o" onclick="boostReach(this)">Boost</button>
      </div>
      <p class="muted" style="font-size:11.5px;margin:6px 0 0">Leave the two numbers empty to use
        whatever that channel is set to — fill them in to order a different amount just this once.</p>
    </div>
    <p class="muted" style="font-size:12px;margin-top:10px;line-height:1.55">
      Every post the Payout BOT publishes gets its reactions and views <b>right after it goes
      out</b> — that is what the switch controls. Paste a link above to order for anything else
      on the channel; that one works even while the bot is off. The balance
      alert lands in the bell and on your phone once a day while the account is below the
      threshold, and orders stop automatically when there is not enough left for one post.</p></div>`;
}
/* Stała albo zakres — przełącznik tylko pokazuje/chowa pola „to"; zapis
   dopiero przyciskiem „Save settings", jak reszta karty. */
function reachQtyMode(m){
  const box=$('rc-qty');if(!box)return;
  box.dataset.mode=m;
  box.querySelectorAll('.seg button').forEach(b=>b.classList.toggle('on',b.getAttribute('onclick').includes(`'${m}'`)));
}
const rcZakres=(lo,hi)=>lo==null?'':(hi!=null&&hi>lo?`${lo}-${hi}`:String(lo));
async function saveReach(btn){
  const zakres=($('rc-qty')&&$('rc-qty').dataset.mode)==='range';
  const body={
    qty_reactions:parseInt($('rc-qr').value,10), qty_views:parseInt($('rc-qv').value,10),
    svc_reactions:parseInt($('rc-sr').value,10), svc_views:parseInt($('rc-sv').value,10),
    min_balance:parseFloat($('rc-min').value),
  };
  if(Object.values(body).some(v=>isNaN(v))){toast('Fill every field with a number.','err');return}
  body.qty_mode=zakres?'range':'fixed';
  const qr2=parseInt($('rc-qr2').value,10),qv2=parseInt($('rc-qv2').value,10);
  if(zakres){
    if(isNaN(qr2)||isNaN(qv2)){toast('Fill both ends of each range.','err');return}
    if(qr2<body.qty_reactions||qv2<body.qty_views){toast('The second number of a range has to be the bigger one.','err');return}
  }
  if(!isNaN(qr2))body.qty_reactions_max=qr2;
  if(!isNaN(qv2))body.qty_views_max=qv2;
  return busy(btn,'Saving…',async()=>{
    try{await api('/api/admin/reach',{method:'POST',body:JSON.stringify(body)});
      toast('Reach BOT settings saved.','ok'); go(VIEW);
    }catch(e){toast('Error: '+e.message,'err')}
  });
}
async function toggleReach(on,btn){
  return busy(btn,'…',async()=>{
    try{await api('/api/admin/reach',{method:'POST',body:JSON.stringify({enabled:on})});
      toast(on?'Reach BOT is on. Every published post gets its reactions and views.'
              :'Reach BOT is off. Posts go out with no extra reach.','ok');
      go(VIEW);
    }catch(e){toast('Error: '+e.message,'err')}
  });
}
async function boostReach(btn){
  const link=($('rc-link').value||'').trim();
  if(!link){toast('Paste a post link first.','err');return}
  const ile=id=>{const v=(($(id)||{}).value||'').trim();return v===''?null:Number(v)};
  const body={link,qty_reactions:ile('rc-bqr'),qty_views:ile('rc-bqv')};
  return busy(btn,'Ordering…',async()=>{
    try{const r=await api('/api/admin/reach/boost',{method:'POST',body:JSON.stringify(body)});
      const q=r.quantities||{};
      toast(`Ordered ${q.qty_reactions??'?'} reactions and ${q.qty_views??'?'} views `
            +`(${r.ordered}/2 services).`+(r.balance!=null?` Balance $${fmt(r.balance)}.`:''),'ok',7000);
      go(VIEW);
    }catch(e){toast('Error: '+e.message,'err')}
  });
}

async function savePayoutBot(){
  const body={
    win_from:parseInt($('pb-from').value,10),
    win_to:parseInt($('pb-to').value,10),
    lp_pct:parseFloat($('pb-lp').value),
    gross_min_pct:parseFloat($('pb-min').value),
    gross_max_pct:parseFloat($('pb-max').value),
    sizes:($('pb-sizes').value||'').split(',').map(x=>parseFloat(x.trim())).filter(x=>x>0),
  };
  if(Object.values(body).some(v=>typeof v==='number'&&isNaN(v))){
    toast('Fill every field with a number.','err');return}
  try{await api('/api/admin/payout-engine',{method:'POST',body:JSON.stringify(body)});
    toast('Payout BOT settings saved.','ok'); go(VIEW);
  }catch(e){toast('Error: '+e.message,'err')}
}
async function togglePayoutBot(on){
  try{await api('/api/admin/payout-engine',{method:'POST',body:JSON.stringify({enabled:on})});
    toast(on?'Payout BOT is on. It posts once a day at a random minute inside your window.'
            :'Payout BOT is off. No new payouts are generated.','ok');
    go(VIEW);
  }catch(e){toast('Error: '+e.message,'err')}
}
async function runPayoutBot(){
  /* Ten przebieg ZASTEPUJE dzisiejszy automatyczny i od razu publikuje na kanale,
     wiec admin musi wiedziec, na co klika — stad dialog, a nie samo klikniecie. */
  if(!await askConfirm({title:'Run the Payout BOT now?',
    body:'It creates one payout dated today, issues its public certificate and posts it to the '
      +'Telegram channel straight away. <b>This replaces today\'s scheduled run.</b>',
    ok:'Run it now'}))return;
  try{const r=await api('/api/admin/payout-engine/run',{method:'POST'});
    if(!r.created){toast('Nothing was created: '+(r.skipped||r.error||'unknown reason'),'err',8000)}
    else toast(`Payout created: ${r.trader} · $${fmt(r.amount_usd)}`
      +(r.posted?(r.photo?' · posted with the certificate image.':' · posted as text only.')
                :' · not posted: '+(r.reason||'channel off')),'ok',9000);
    go(VIEW);
  }catch(e){toast('Error: '+e.message,'err')}
}

async function setRegionalPricing(on){
  const pct={};['T1','T2','T3'].forEach(t=>{const v=$('rp-'+t);if(v)pct[t]=parseInt(v.value,10)||0});
  try{await api('/api/admin/regional-pricing',{method:'POST',body:JSON.stringify({enabled:on,pct})});
    toast(on?'Regional pricing is ON — visitors from discounted countries see their regional price everywhere.'
            :'Regional pricing is off — everyone sees catalogue prices.','ok',7000);
    go('settings');
  }catch(e){toast('Error: '+e.message,'err')}
}
async function setCryptoPay(on){
  const address=($('kp-addr')&&$('kp-addr').value||'').trim();
  try{await api('/api/admin/crypto-pay',{method:'POST',body:JSON.stringify({enabled:on,address})});
    toast(on?'Crypto payments are ON — USDT (TRC-20) is offered in the checkout and checked automatically.'
            :'Crypto payments are off (address saved).','ok',7000);
    go('settings');
  }catch(e){toast('Error: '+e.message,'err')}
}
async function cryptoAssign(tx){
  const pole=$('kp-o-'+tx.slice(0,12));
  const id=parseInt((pole&&pole.value||'').replace(/\D/g,''),10);
  if(!id){toast('Type the order number next to the payment first.','err');return}
  try{await api('/api/admin/crypto-transfers/'+encodeURIComponent(tx)+'/assign',{method:'POST',body:JSON.stringify({order_id:id})});
    toast('Payment assigned — the account is being created.','ok',7000);go('settings');
  }catch(e){toast('Error: '+e.message,'err')}
}
async function cryptoDismiss(tx){
  try{await api('/api/admin/crypto-transfers/'+encodeURIComponent(tx)+'/dismiss',{method:'POST'});go('settings')}
  catch(e){toast('Error: '+e.message,'err')}
}
async function setBogoPromo(on){
  try{await api('/api/admin/bogo-promo',{method:'POST',body:JSON.stringify({enabled:on})});
    toast(on?'Buy 1 Get 1 Free is ON — the site shows the promo bar and every new paid order gets a free second account.'
            :'Buy 1 Get 1 Free is off. Orders created while it was on keep their free account.','ok',8000);
    go('settings');
  }catch(e){toast('Error: '+e.message,'err')}
}
async function setUpgradePromo(on){
  try{await api('/api/admin/upgrade-promo',{method:'POST',body:JSON.stringify({enabled:on})});
    toast(on?'Upgrade promo is ON — the bar is back on the site and the code upgrades purchases.'
            :'Upgrade promo is off — bar hidden, the code no longer upgrades new purchases.','ok',7000);
    go('settings');
  }catch(e){toast('Error: '+e.message,'err')}
}
async function setSimFallback(on){
  try{await api('/api/admin/pool/sim-fallback',{method:'POST',body:JSON.stringify({enabled:on})});
    toast(on?'Auto-provisioning of simulated credentials is ON.':'Auto-provisioning turned off.','ok');
  }catch(e){toast('Error: '+e.message,'err');go('pool')}
}
function editPool(id){
  /* '' zamiast 'table-row': na telefonie wiersz edycji jest kartą (display:flex
     z .rtbl) i wpisany na sztywno table-row rozjechałby układ. */
  const w=$('pool-edit-'+id); w.style.display=(w.style.display==='none'?'':'none');
}
async function savePool(id,claimed){
  const body={platform_login:$('ed-login-'+id).value.trim(),
              platform_server:$('ed-server-'+id).value.trim()};
  const newPass=$('ed-pass-'+id).value.trim();
  if(newPass)body.platform_password=newPass;
  if(!claimed){const s=parseFloat($('ed-size-'+id).value||'0'); if(s>0)body.account_size=s}
  if(!body.platform_login||!body.platform_server){toast('Login and server cannot be empty.','err');return}
  try{
    const r=await api('/api/admin/pool/'+id,{method:'PATCH',body:JSON.stringify(body)});
    toast(r.propagated_to_account?`Saved. Credentials also updated on account #${r.propagated_to_account}.`
                                 :'Pool entry saved.','ok');
    go('pool');
  }catch(e){toast('Error: '+e.message,'err')}
}
function delPool(id,login,retired){
  /* Wycofany wpis to jedyny slad, ze ten login u brokera juz komus wyszedl —
     pytanie musi to powiedziec wprost, bo po skasowaniu nic nie powstrzyma
     wpisania go do puli po raz drugi. */
  xdel(`/api/admin/pool/${id}`,
    retired
      ? `Delete the retired entry ${login}?\n\nThe trader account behind it is gone, so nothing `
        +`breaks. You do lose the record that this login was already handed out — nothing will `
        +`stop it from being added to the pool again. This cannot be undone.`
      : `Remove ${login} from the pool?\n\nAn account currently assigned to a trader stays. `
        +`This cannot be undone.`,
    ()=>go('pool'),retired?'Retired entry deleted.':'Removed from the pool.');
}

/* ---------- modal: grant a challenge ---------- */
const GRANT_REASONS=['BOGO promotion','Free upgrade','Compensation','Partner deal','Contest prize','Marketing campaign'];

const grantOpt=(t,chosen)=>`<option value="${t.id}"${chosen===t.id?' selected':''}>`
  +`${esc(t.email)}${t.full_name?' — '+esc(t.full_name):''} (${t.accounts} acc.`
  +`${t.referred_count?` · ${t.referred_count} referred`:''})</option>`;

function grantFilter(){
  const all=window._grantTraders||[],q=($('g-search').value||'').trim().toLowerCase();
  const sel=$('g-trader'),chosen=parseInt(sel.value);
  const hit=q?all.filter(t=>(t.email+' '+(t.full_name||'')).toLowerCase().includes(q)):all;
  sel.innerHTML=hit.map(t=>grantOpt(t,chosen)).join('');
  // Filtering can drop the selected trader out of the list; without this the
  // select ends up with nothing chosen and the grant would post NaN as the id.
  if(sel.selectedIndex<0&&hit.length)sel.selectedIndex=0;
  $('g-count').textContent=`· ${hit.length} of ${all.length}`;
  grantPick();
}

/* Safari paints the selection in an unfocused listbox a barely visible grey,
   so tapping a trader looks like it did nothing. Spell out who gets the grant. */
function grantPick(){
  const t=$('g-trader').selectedOptions[0];
  $('g-picked').innerHTML=t?`Granting to <b>${esc(t.textContent.split(' (')[0])}</b>`
                          :'<b>No trader selected</b>';
}

async function openGrant(traderId){
  let products=[],traders=[];
  try{[products,traders]=await Promise.all([
    (await fetch('/api/products')).json(), api('/api/admin/traders')])}catch(e){toast('Error: '+e.message,'err');return}
  if(!traders.length){toast('No registered traders yet.','err');return}
  window._grantTraders=traders;
  /* Reopening stacks a second #grant-modal, and submitGrant() reads the FIRST
     match by id — the hidden one, still on its default trader. */
  document.getElementById('grant-modal')?.remove();
  const box=document.createElement('div');
  box.id='grant-modal';box.className='modal-wrap';
  box.innerHTML=`<div class="modal" onclick="event.stopPropagation()">
    <div class="modal-head"><h3>Grant a challenge</h3>
      <button class="icon-btn" aria-label="Close" onclick="document.getElementById('grant-modal').remove()">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div>
    <p class="muted" style="font-size:12.5px;margin-bottom:14px">Creates a real MT5 account for the trader without payment and e-mails them the credentials. The account behaves exactly like a purchased one.</p>
    <div class="stack">
      <div><label class="muted" style="font-size:12px">Trader <span class="muted" id="g-count" style="opacity:.65"></span></label>
        <input id="g-search" class="inp" style="margin-bottom:7px" placeholder="Search by e-mail or name" oninput="grantFilter()">
        <select id="g-trader" class="inp" size="6" onchange="grantPick()">${traders.map(t=>grantOpt(t,traderId)).join('')}</select>
        <div class="muted" id="g-picked" style="font-size:12.5px;margin-top:6px"></div></div>
      <div><label class="muted" style="font-size:12px">Challenge</label>
        <select id="g-product" class="inp">${products.map(p=>
          `<option value="${esc(p.key)}">${esc(p.label)} — $${fmt0(p.account_size)} · normally $${fmt0(p.price_usd)}</option>`).join('')}</select></div>
      <div><label class="muted" style="font-size:12px">Customer paid for <span style="opacity:.65">(optional, BOGO upgrade)</span></label>
        <select id="g-paid" class="inp">
          <option value="">— not a paid upgrade —</option>
          ${products.map(p=>`<option value="${esc(p.key)}">${esc(p.label)} — $${fmt0(p.account_size)}</option>`).join('')}</select></div>
      <div><label class="muted" style="font-size:12px">Reason (shown to the trader)</label>
        <select id="g-reason" class="inp" onchange="document.getElementById('g-note').value=this.value">
          ${GRANT_REASONS.map(r=>`<option>${r}</option>`).join('')}</select></div>
      <input id="g-note" class="inp" value="${GRANT_REASONS[0]}" placeholder="Label on the e-mail badge">
      <label style="display:flex;align-items:flex-start;gap:9px;font-size:13px;cursor:pointer">
        <input type="checkbox" id="g-funded">
        <span>Start as <b>funded</b>, skipping the evaluation entirely</span></label>
      <button class="btn-p lg" style="width:100%" id="g-go" onclick="submitGrant()">Grant &amp; create account</button>
      <p class="hint">Trader gets an e-mail with the allocation and MT5 credentials.</p>
    </div></div>`;
  box.onclick=()=>box.remove();
  document.body.appendChild(box);
  grantFilter();
  // The list scrolls, so a preselected trader can sit off-screen and look as
  // if the modal never picked them up.
  $('g-trader').selectedOptions[0]?.scrollIntoView({block:'nearest'});
}
async function submitGrant(){
  const wybrany=parseInt($('g-trader').value);
  if(!wybrany){toast('Pick a trader first.','err');return}
  const body={trader_id:wybrany,product_key:$('g-product').value,
    note:($('g-note').value||'').trim()||null,
    bogo_paid_key:$('g-paid').value||null,
    funded:$('g-funded').checked};
  /* Drugi tap = drugie konto z mailem do tradera — blokada na czas requestu. */
  const btn=$('g-go');btn.disabled=true;
  try{
    const r=await api('/api/admin/grant',{method:'POST',body:JSON.stringify(body)});
    document.getElementById('grant-modal')?.remove();
    toast(`🎁 Granted ${r.product_key} to ${r.trader_email}.\n${r.status==='provisioning'
      ?'MT5 account is being created. Credentials e-mailed within a minute.'
      :'Credentials e-mailed to the trader.'}`,'ok',9000);
    go('accounts');
  }catch(e){toast('Error: '+e.message,'err');btn.disabled=false}
}

/* ---------- one delete control for the whole panel ----------
   Every table deletes through the same small red X, so "Delete" vs "Remove"
   never means two different things again. Undo-style actions (Revert on a KYC
   decision, Revoke on a certificate) keep their own labelled buttons — they are
   reversible and must not read as destruction. */
const XBTN=(call,tip)=>`<button class="btn-x" title="${esc(tip)}" aria-label="${esc(tip)}" onclick="${call}">
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"
    stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg></button>`;

/* Jedno okno dla wszystkich piatki przyciskow X. Wolajacy podaja tekst w tym
   samym ksztalcie co dawniej ("pytanie\n\nskutki"), wiec pierwszy akapit staje
   sie tytulem, reszta trescia — zaden call site nie wymagal zmiany.
   esc() jest tu OBOWIAZKOWE: te teksty niosa login, e-mail i nazwisko klienta,
   ktore w natywnym confirm() byly zwyklym tekstem, a tutaj trafiaja do HTML-a. */
async function xdel(url,question,after,okMsg){
  /* Wiersz ustalamy PRZED oknem potwierdzenia. Szukamy go po ostatnio klknietym
     przycisku (bo `xdel` wolaja inline'owe onclicki), a klikniecie "Delete"
     w oknie jest KOLEJNYM klknieciem w <button> — po nim `_ostatniPrzycisk`
     wskazuje juz przycisk modala i `closest` nie znajduje niczego. Wiersz nie
     znikal wiec wcale: zostawal na ekranie az do przeladowania widoku, a odliczanie
     do cofniecia sugerowalo, ze cos sie stalo. Dotyczylo to wszystkich piatki X-ow.
     `.ticket-row` obok `tr`, bo zgloszenia nie sa tabela, tylko kaflami.
     `_row` maja klony przyciskow w arkuszu long-press — klon zyje poza tabela,
     wiec closest() nie znalazlby wiersza do schowania. */
  const wiersz=_ostatniPrzycisk&&(_ostatniPrzycisk._row||_ostatniPrzycisk.closest('tr, .ticket-row'));
  const [tytul,...reszta]=String(question).split('\n\n');
  if(!await askConfirm({title:tytul.trim(),
    body:esc(reszta.join('\n').trim()).replace(/\n/g,'<br>'),
    ok:'Delete',danger:true}))return false;
  withUndo(tytul.trim().replace(/\?+$/,''),async()=>{
    try{const r=await api(url,{method:'DELETE',keepalive:true});
      toast(typeof okMsg==='function'?okMsg(r):(okMsg||'Deleted.'),'ok');
      if(typeof after==='function')after(r);
    }catch(e){
      toast('Error: '+e.message,'err');
      if(wiersz&&wiersz.style)wiersz.style.display='';   // nie udalo sie — wroc
    }
  },wiersz);
  /* Prawda/falsz mowi wolajacemu, czy usuwanie POSZLO do kolejki — slide-over
     konta zamyka sie tylko wtedy, nie przy „Cancel". */
  return true;
}

/* Removes the whole row from the ledger — a mistyped payout, a duplicate, an
   import to undo. The account balance is NOT rewound: a payout booked with a
   balance reset took the profit off the account days ago and replaying that on
   a live account would overwrite its current equity. */
function deletePayoutRow(kind,id,amount,login){
  const co=kind==='payout'?`the $${fmt(amount)} payout on account ${login}`:'this payout request';
  xdel(kind==='payout'?`/api/admin/payouts/${id}`:`/api/admin/payout-requests/${id}`,
    `Delete ${co}?\n\nThe record disappears from the ledger and from every total. `
    +`The account balance stays as it is now. This cannot be undone.`,
    ()=>VIEWS.payouts(),
    r=>r.had_certificate?'Deleted. Its certificate is gone from the landing page too.':'Deleted.');
}

/* Testowa wypłata vUSDT: w przeciwieństwie do „Delete payout" oddaje zysk na
   konto i kasuje wniosek, więc konto wraca do stanu sprzed testu. */
async function undoVusdtPayout(id,amount,login){
  if(!await askConfirm({title:`Undo the $${fmt(amount)} vUSDT payout on ${esc(login)}?`,
    body:'The payout and its request disappear and the profit goes back on the account. '
      +'The tokens already sent stay on-chain.',ok:'Undo payout',danger:true}))return;
  try{const r=await api(`/api/admin/payouts/${id}/undo`,{method:'POST'});
    toast(`Undone. ${r.balance_restored?`$${fmt(r.balance_restored)} back on the account.`:''}`,'ok');
    VIEWS.payouts();
  }catch(e){toast('Error: '+e.message,'err')}
}

function deleteAccountRow(id,login,trader){
  return xdel(`/api/accounts/${id}`,
    `Delete account ${login}${trader?` (${trader})`:''}?\n\nIts trades, snapshots, payouts and `
    +`certificates go with it. This cannot be undone.`,
    ()=>go('accounts'));
}

function deleteOrderRow(id,email,amount,accId){
  xdel(`/api/admin/orders/${id}`,
    `Delete order #${id} — $${fmt(amount)}${email?` from ${email}`:''}?\n\n`
    +(accId?`Account ${accId} created from it STAYS.\n`:'')
    +`A paid order also leaves the revenue figure in Overview. This cannot be undone.`,
    ()=>go('orders'));
}

/* Temat bierzemy z ostatnio pobranej listy, a nie z atrybutu HTML — patrz komentarz
   przy `row` w widoku Tickets. Gdy go nie ma, pytanie i tak jest jednoznaczne
   dzieki numerowi zgloszenia. */
function delTicket(id){
  const t=(window._tickets||[]).find(x=>x.id===id);
  xdel(`/api/admin/tickets/${id}`,
    `Delete ticket #${t&&t.ref?t.ref:id}${t?` — ${t.subject}`:''}?\n\n`
    +`The whole conversation${t&&t.messages?` (${t.messages} message${t.messages>1?'s':''})`:''} `
    +`goes with it and the trader loses it from their portal too. Closing a ticket only ends it; `
    +`this erases it. This cannot be undone.`,
    ()=>go('tickets'),'Ticket deleted.');
}

function deleteKycRow(tid,email){
  xdel(`/api/admin/kyc/${tid}`,
    `Delete the KYC record for ${email}?\n\nThe submitted data and the uploaded ID scans are `
    +`erased from the server, and the trader can start verification from scratch. `
    +`To only undo your decision, use Revert instead.`,
    ()=>go('kyc'),
    r=>r.files_removed?`Deleted. ${r.files_removed} file(s) erased from the server.`:'Deleted.');
}

/* ---------- modal: import historical payouts ----------
   For payouts settled before this panel existed (bank transfer, spreadsheet,
   notebook). They land as internal records so the totals stop lying; the public
   certificate is a separate, deliberate click per payout. */
const PI_HEAD='full_name,amount_usd,date,account_size,program,email,note,kyc';
function openPayoutImport(){
  const box=document.createElement('div');
  box.id='payimp-modal';box.className='modal-wrap';
  box.innerHTML=`<div class="modal" onclick="event.stopPropagation()" style="max-width:760px">
    <div class="modal-head"><h3>Import historical payouts</h3>
      <button class="icon-btn" aria-label="Close" onclick="document.getElementById('payimp-modal').remove()">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div>
    <p class="muted" style="font-size:12.5px;margin-bottom:14px">Paste one payout per line, CSV,
      starting with the header row. Missing traders and funded accounts are created for you.
      <code>program</code> is <code>2step</code> or <code>instant</code>, <code>kyc</code> is
      <code>none</code> (default), <code>pending</code>, <code>approved</code> or
      <code>rejected</code>.<br>
      <b>No public certificates are issued</b> — the entries stay internal until you press
      Generate on a payout you can back with a transfer confirmation.</p>
    <div class="stack">
      <textarea id="pi-csv" class="inp" rows="9" spellcheck="false"
        style="font-family:var(--mono,ui-monospace,monospace);font-size:12px;line-height:1.6"
        placeholder="${PI_HEAD}&#10;Jane Example,2480,2026-07-03,50000,2step,jane@example.com,,approved">${PI_HEAD}
</textarea>
      <div id="pi-out"></div>
      <div style="display:flex;gap:8px">
        <button class="btn-o lg" style="flex:1" onclick="payoutImport(false)">Preview</button>
        <button class="btn-p lg" style="flex:1" onclick="payoutImport(true)">Import</button>
      </div>
      <p class="hint">Preview changes nothing. Re-importing the same file is safe, because the same
        person, amount and day is never added twice.</p>
    </div></div>`;
  box.onclick=()=>box.remove();
  document.body.appendChild(box);
}
async function payoutImport(commit){
  const csv=($('pi-csv').value||'').trim();
  if(!csv){toast('Paste the CSV first.','err');return}
  const out=$('pi-out');
  out.innerHTML='<p class="muted" style="font-size:12.5px">Working…</p>';
  let r;
  try{r=await api('/api/admin/payouts/import',{method:'POST',body:JSON.stringify({csv,commit})})}
  catch(e){out.innerHTML=`<p class="muted" style="font-size:12.5px;color:var(--red)">Error: ${esc(e.message)}</p>`;return}
  if(!r.ok){
    out.innerHTML=`<div class="sec-card" style="padding:12px"><b style="font-size:12.5px">Fix these lines first</b>
      ${r.errors.map(x=>`<div class="muted" style="font-size:12px;margin-top:4px">${esc(x)}</div>`).join('')}</div>`;
    return;
  }
  out.innerHTML=`<div class="tbl-wrap" style="max-height:260px;overflow:auto"><table class="tbl">
    <thead><tr><th>Name</th><th>Amount</th><th>Date</th><th>Account</th><th>Status</th></tr></thead>
    <tbody>${r.rows.map(w=>`<tr>
      <td>${esc(w.full_name)}</td><td class="num up">$${fmt(w.amount_usd)}</td>
      <td class="muted">${esc(w.date)}</td>
      <td class="muted">${esc(w.program)} $${fmt0(w.account_size)}</td>
      <td>${w.duplicate?'<span class="muted">already in the database</span>'
        :commit?'<span class="up">imported</span>':'<span class="muted">will be added</span>'}</td>
    </tr>`).join('')}</tbody></table></div>`;
  if(commit){
    toast(`✅ ${r.added} payout(s) imported${r.skipped?`, ${r.skipped} skipped as duplicates`:''}. `
      +'They are internal records. No certificates were issued.','ok',9000);
    VIEWS.payouts();
  }
}

/* ---------- modal: order paid outside Stripe (card link, crypto, transfer) ----------
   Opens two ways. From Orders you pick an existing customer. From a lead card you
   pass `lead` ({id,email,name}) and there is nobody to pick — the lead has no
   account and will not open one just to receive a payment link. The backend
   creates it from the e-mail, which is also the only way this ever shows up as
   "Bought": that column is derived from traders by e-mail, not stored. */
async function openManualOrder(traderId,lead){
  let products=[],traders=[],pct=0;
  /* Rabat partnerski jest miły, ale nie jest warunkiem sprzedaży: gdyby jego
     odczyt wywrócił okno, admin nie wystawiłby ŻADNEGO zamówienia przez zniżkę,
     której akurat nie ma. Brak odpowiedzi = zero = okno bez tej opcji. */
  let bogoOn=false;
  try{[products,traders,pct,bogoOn]=await Promise.all([
    (await fetch('/api/products')).json(),lead?[]:api('/api/admin/traders'),
    api('/api/admin/partner-terms').then(d=>d.discount_pct||0).catch(()=>0),
    /* Pre-fill checkboxa BOGO stanem globalnej promocji — admin widzi domyślną
       decyzję i może ją nadpisać dla tego jednego zamówienia. */
    api('/api/admin/bogo-promo').then(d=>!!d.enabled).catch(()=>false)])}
  catch(e){toast('Error: '+e.message,'err');return}
  if(!lead&&!traders.length){toast('No registered traders yet.','err');return}
  window._moTraders=traders;window._moLead=lead||null;window._moPartnerPct=pct;
  document.getElementById('order-modal')?.remove();
  const box=document.createElement('div');
  box.id='order-modal';box.className='modal-wrap';
  box.innerHTML=`<div class="modal" onclick="event.stopPropagation()">
    <div class="modal-head"><h3>New order</h3>
      <button class="icon-btn" aria-label="Close" onclick="document.getElementById('order-modal').remove()">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div>
    <p class="muted" style="font-size:12.5px;margin-bottom:14px" id="mo-lead">For a customer paying outside Stripe — crypto or a transfer.
      The order lands as <b>unpaid</b>; the account is created only when you hit <b>Mark paid</b>, exactly like a card payment.</p>
    <div class="stack">
      <div class="seg" id="mo-method" style="width:100%">
        <button type="button" class="on" onclick="moMethod('crypto')">Crypto / transfer</button>
        <button type="button" onclick="moMethod('link')">Card payment link</button>
      </div>
      <div><label class="muted" style="font-size:12px">Payment page brand</label>
        <div class="seg" id="mo-brand" style="width:100%">
          <button type="button" class="on" onclick="moBrand('ptf')">Pro Traders Funding</button>
          <button type="button" onclick="moBrand('fx')">Forex Passing</button>
        </div>
        <p class="hint" id="mo-brand-hint" style="display:none;margin-top:6px">The payment page renders
          <b>Forex Passing</b> colours and logo — no PTF anywhere on it. No e-mail goes out
          (our mails are PTF-branded); send the link yourself, e.g. on Telegram.</p></div>
      <div><label class="muted" style="font-size:12px">Payment page headline <span style="opacity:.65">(optional)</span></label>
        <input id="mo-headline" class="inp" maxlength="80"
          placeholder="e.g. Weekend Flash Sale — empty keeps the default"></div>
      ${lead?`<div><label class="muted" style="font-size:12px">Customer</label>
        <div class="inp" style="display:flex;flex-direction:column;gap:2px">
          <b>${esc(lead.name||lead.email)}</b>
          <span class="muted" style="font-size:12px">${esc(lead.email)}</span></div></div>`
      :`<div><label class="muted" style="font-size:12px">Customer</label>
        <input id="mo-search" class="inp" type="search" autocapitalize="off" style="margin-bottom:7px" placeholder="Search by e-mail or name" oninput="moFilter()">
        <select id="mo-trader" class="inp" size="5"></select></div>`}
      <div><label class="muted" style="font-size:12px">Challenge</label>
        <select id="mo-product" class="inp" onchange="moPrice()">${products.map(p=>
          `<option value="${esc(p.key)}" data-price="${p.price_usd}">${esc(p.label)} — $${fmt0(p.account_size)} · $${fmt(p.price_usd)}</option>`).join('')}</select></div>
      <div style="display:grid;grid-template-columns:1fr 130px;gap:10px">
        <div><label class="muted" style="font-size:12px">Amount to collect (USD)</label>
          <input id="mo-amount" class="inp" type="number" inputmode="decimal" step="0.01" min="0"></div>
        <div><label class="muted" style="font-size:12px">Discount %</label>
          <input id="mo-discount" class="inp" type="number" inputmode="numeric" step="1" min="0" max="90"
            placeholder="e.g. 30" oninput="const p=$('mo-partner');if(p)p.checked=false;moPrice()"
            title="Recalculates the amount from the list price and shows a crossed-out list price on the payment page"></div>
      </div>
      ${pct?`<label style="display:flex;align-items:flex-start;gap:9px;font-size:13px;cursor:pointer">
        <input type="checkbox" id="mo-partner"${lead?' checked':''} onchange="moPrice()">
        <span>Partner price <b>−${pct}%</b>
          <span class="muted">— the rate agreed for customers the partner brings in</span></span></label>`:''}
      <label style="display:flex;align-items:flex-start;gap:9px;font-size:13px;cursor:pointer">
        <input type="checkbox" id="mo-bogo"${bogoOn?' checked':''}>
        <span><b>Buy 1 Get 1 Free</b>
          <span class="muted">— a second account of the same size is created automatically once this order is paid</span></span></label>
      <label style="display:flex;align-items:flex-start;gap:9px;font-size:13px;cursor:pointer">
        <input type="checkbox" id="mo-weekend" onchange="moWeekend()">
        <span><b>Weekend Trading</b> <b>+$199</b>
          <span class="muted">— 2 extra trading days/week; added on top of the amount, outside the discount</span></span></label>
      <label id="mo-wkfree-row" style="display:none;align-items:flex-start;gap:9px;font-size:13px;cursor:pointer;margin-left:25px">
        <input type="checkbox" id="mo-wkfree" onchange="moPrice()">
        <span><b>On the house</b>
          <span class="muted">— the add-on still lands on the account, but the $199 is not charged; the page shows it as FREE</span></span></label>
      <label style="display:flex;align-items:flex-start;gap:9px;font-size:13px;cursor:pointer">
        <input type="checkbox" id="mo-copy" onchange="moPrice()">
        <span><b>EA Allowed</b> <b>+$299</b>
          <span class="muted">— EAs, copying between the customer's own accounts and more than one device; the account is provisioned on a real MT5 account when that is switched on in MT5 Pool</span></span></label>
      <label style="display:flex;align-items:flex-start;gap:9px;font-size:13px;cursor:pointer">
        <input type="checkbox" id="mo-funded">
        <span><b>Open as funded</b>
          <span class="muted">— the account skips the evaluation and starts straight in the funded phase once this order is paid</span></span></label>
      <div class="stack" id="mo-crypto">
        <div><label class="muted" style="font-size:12px">Network</label>
          <input id="mo-network" class="inp" placeholder="e.g. USDT · TRC20" value="${esc(lastWallet().network||'')}"></div>
        <div><label class="muted" style="font-size:12px">Wallet address <span style="opacity:.65">(goes into the e-mail)</span></label>
          <input id="mo-address" class="inp" spellcheck="false" autocapitalize="off" autocomplete="off" placeholder="Paste the wallet address" value="${esc(lastWallet().address||'')}"></div>
        <label style="display:flex;align-items:flex-start;gap:9px;font-size:13px;cursor:pointer">
          <input type="checkbox" id="mo-awaiting" checked>
          <span>Mark as <b>awaiting crypto payment</b></span></label>
        <label style="display:flex;align-items:flex-start;gap:9px;font-size:13px;cursor:pointer">
          <input type="checkbox" id="mo-mail" checked>
          E-mail the customer the payment instructions</label>
      </div>
      <button class="btn-p lg" style="width:100%" id="mo-go" onclick="submitManualOrder()">Create order</button>
      <p class="hint">The amount is exactly what you type — coupons and store credits are not applied,
        and nothing leaves the customer's balance until the payment is confirmed.</p>
    </div></div>`;
  box.onclick=()=>box.remove();
  document.body.appendChild(box);
  /* A lead is always here to be sent a link, so start there. */
  moMethod(lead?'link':(window._moMethodPref||'crypto'));
  /* Marka NIE jest zapamiętywana między otwarciami: wysłanie klientowi PTF
     strony w barwach FX (albo odwrotnie) to błąd, który ma być niemożliwy
     z rozpędu — każde okno startuje od PTF. */
  moBrand('ptf');
  if(!lead)moFilter(traderId);
  moPrice();
}
/* Jak klient płaci. Link kartą nie ma nic wspólnego z portfelem, więc pola
   crypto znikają — inaczej admin wysyłałby maila z adresem USDT komuś, kogo
   właśnie kieruje do kasy Stripe'a.

   Dwie różne rzeczy trzymamy celowo osobno: `_moMethod` to stan TEGO okna i
   z niego czyta `submitManualOrder`, a `_moMethodPref` to zapamiętany domyślny
   wybór zakładki Orders. Lead zawsze startuje na linku i nie ma prawa tego
   wyboru nadpisać następnym otwarciom. */
function moMethod(m){
  window._moMethod=m;
  if(!window._moLead)window._moMethodPref=m;
  const link=m==='link';
  $('mo-method').querySelectorAll('button').forEach((b,i)=>b.classList.toggle('on',(i===1)===link));
  $('mo-crypto').style.display=link?'none':'';
  $('mo-go').textContent=link?'Create order & copy payment link':'Create order';
  $('mo-lead').innerHTML=(link
    ?`The order lands as <b>unpaid</b> and you get a link to our payment page — send it to the customer
      (Telegram, chat, e-mail). They pay by card, the account is created automatically. The link never expires.`
    :`For a customer paying outside Stripe — crypto or a transfer.
      The order lands as <b>unpaid</b>; the account is created only when you hit <b>Mark paid</b>, exactly like a card payment.`)
    +(window._moLead?`<br><br>This lead has no account yet, so one is opened on their e-mail.
      They have no password for it — they get in through <b>“Forgot password?”</b>. Once the
      payment goes through, the lead shows up as <b>Bought</b> on its own.`:'');
}
function moFilter(preselect){
  const q=($('mo-search').value||'').toLowerCase();
  const all=window._moTraders||[];
  const hit=q?all.filter(t=>(t.email||'').toLowerCase().includes(q)
                          ||(t.full_name||'').toLowerCase().includes(q)):all;
  const sel=$('mo-trader');
  sel.innerHTML=hit.map(t=>`<option value="${t.id}"${preselect===t.id?' selected':''}>${esc(t.email)}${t.full_name?' — '+esc(t.full_name):''}</option>`).join('');
  // Szukajka potrafi wyrzucić zaznaczonego z listy — bez tego POST poszedłby
  // z NaN zamiast id klienta.
  if(sel.selectedIndex<0&&hit.length)sel.selectedIndex=0;
  sel.selectedOptions[0]?.scrollIntoView({block:'nearest'});
}
/* Cenę partnerską liczy panel, a nie serwer, bo admin ma ją zobaczyć ZANIM
   kliknie „utwórz" — kwota, która zmienia się po zatwierdzeniu, to przy
   pieniądzach zła niespodzianka. Serwer odnotowuje tylko, że rabat był. */
function moPrice(){
  const o=$('mo-product').selectedOptions[0];
  if(!o)return;
  /* Cena partnerska i ręczny rabat się NIE składają (serwer to samo mówi 400-tką):
     zaznaczenie partnera czyści pole rabatu, wpisanie rabatu odznacza partnera. */
  const partner=$('mo-partner')?.checked;
  if(partner)$('mo-discount').value='';
  const pct=partner?(window._moPartnerPct||0)
    :Math.min(90,Math.max(0,parseFloat($('mo-discount').value)||0));
  /* Weekend POZA rabatem — ta sama kolejność co w checkoucie (kupon dotyczy
     planu). $199 jest zaszyte jak w portalu (portal-app.js, wiersz add-onu).
     Weekend „on the house" nie dolicza nic. */
  const wk=($('mo-weekend')?.checked&&!$('mo-wkfree')?.checked)?199:0;
  const cp=$('mo-copy')?.checked?299:0;
  $('mo-amount').value=(o.dataset.price*(1-pct/100)+wk+cp).toFixed(2);
}
/* Pod-checkbox „gratis" pokazuje się tylko przy zaznaczonym weekendzie —
   odznaczenie weekendu go czyści, żeby nie został cichy stan z poprzedniej
   decyzji i nie wysłał „free" bez samego add-onu. */
function moWeekend(){
  const on=$('mo-weekend').checked;
  $('mo-wkfree-row').style.display=on?'flex':'none';
  if(!on)$('mo-wkfree').checked=false;
  moPrice();
}
function moBrand(m){
  window._moBrand=m;
  $('mo-brand').querySelectorAll('button').forEach((b,i)=>b.classList.toggle('on',(i===1)===(m==='fx')));
  $('mo-brand-hint').style.display=m==='fx'?'':'none';
}
async function submitManualOrder(){
  const lead=window._moLead;
  const tid=lead?0:parseInt($('mo-trader').value);
  if(!lead&&!tid){toast('Pick a customer first.','err');return}
  const amount=parseFloat($('mo-amount').value);
  if(!(amount>=0)){toast('Enter the amount to collect.','err');return}
  const disc=$('mo-partner')?.checked?0:Math.round(parseFloat($('mo-discount').value)||0);
  if(disc<0||disc>90){toast('Discount must be between 0 and 90%.','err');return}
  const link=window._moMethod==='link';
  const addr=link?'':($('mo-address').value||'').trim();
  const net=link?'':($('mo-network').value||'').trim();
  /* Mail z instrukcją płatności bez adresu/sieci to prośba „zapłać donikąd" —
     blokada tylko gdy mail faktycznie wyjdzie. */
  if(!link&&$('mo-mail').checked&&(!addr||!net)){
    toast('The payment e-mail needs a wallet address and network — fill both or untick the e-mail.','err');return}
  if(addr)saveWallet(addr,net);
  /* Na wolnej sieci drugi tap przed odpowiedzia zalozylby DRUGIE zamowienie
     (i konto leada) — blokada jak w submitNewLead. */
  const btn=$('mo-go');btn.disabled=true;
  try{
    const r=await api('/api/admin/orders',{method:'POST',body:JSON.stringify({
      ...(lead?{email:lead.email}:{trader_id:tid}),
      product_key:$('mo-product').value,amount_usd:amount,
      partner_discount:!!$('mo-partner')?.checked,
      brand:window._moBrand||'ptf',
      open_funded:!!$('mo-funded')?.checked,
      weekend_trading:!!$('mo-weekend')?.checked,
      weekend_free:!!$('mo-wkfree')?.checked,
      copytrading:!!$('mo-copy')?.checked,
      headline:($('mo-headline')?.value||'').trim(),
      ...(disc>0?{discount_pct:disc}:{}),
      bogo:!!$('mo-bogo')?.checked,
      flag:(!link&&$('mo-awaiting').checked)?'awaiting_crypto':'',
      payment_address:addr,payment_network:net,
      notify_trader:!link&&$('mo-mail').checked})});
    document.getElementById('order-modal')?.remove();
    // Nowe konto trzeba powiedzieć wprost: klient go nie zakładał i nie zna
    // hasła, więc dział musi wiedzieć, co odpowiedzieć na "nie mogę się zalogować".
    const konto=r.trader_created?' New account opened — they log in via “Forgot password?”.':'';
    if(link){await payLink(r.id,`Order #${r.id} for ${r.trader_email} — $${fmt(r.amount_usd)}.${konto}`)}
    else{const [txt,kind]=mailInfo(r);
      toast(`🧾 Order #${r.id} for ${r.trader_email} — $${fmt(r.amount_usd)}. ${txt}${konto}`,kind,9000)}
    // Z karty leada zostajemy przy leadzie: nowe zamówienie dopisuje się do
    // jego tabeli Orders, a skok do zakładki Orders gubiłby miejsce w robocie.
    if(lead){await openLead(lead.id);renderLeads()}
    else go('orders');
  }catch(e){toast('Error: '+e.message,'err');btn.disabled=false}
}

/* ---------- modal: store credits ---------- */
async function openCredits(traderId){
  let traders=[];
  try{traders=await api('/api/admin/traders')}catch(e){toast('Error: '+e.message,'err');return}
  if(!traders.length){toast('No registered traders yet.','err');return}
  document.getElementById('credits-modal')?.remove();
  const box=document.createElement('div');
  box.id='credits-modal';box.className='modal-wrap';
  box.innerHTML=`<div class="modal" onclick="event.stopPropagation()">
    <div class="modal-head"><h3>Add store credits</h3>
      <button class="icon-btn" aria-label="Close" onclick="document.getElementById('credits-modal').remove()">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div>
    <p class="muted" style="font-size:12.5px;margin-bottom:14px">Credits are a USD store balance:
      they reduce the price of the trader's next challenge automatically at checkout.
      Use a negative amount to correct a mistake.</p>
    <div class="stack">
      <div><label class="muted" style="font-size:12px">Trader</label>
        <select id="cr-trader" class="inp" onchange="creditsBalance()">${traders.map(t=>
          `<option value="${t.id}" data-credits="${t.credits_usd||0}"${traderId===t.id?' selected':''}>${esc(t.email)}${t.full_name?' — '+esc(t.full_name):''}</option>`).join('')}</select></div>
      <div class="muted" id="cr-balance" style="font-size:12.5px"></div>
      <input id="cr-amount" class="inp" type="number" inputmode="numeric" step="1" placeholder="Amount in USD, e.g. 100">
      <input id="cr-note" class="inp" placeholder="Note for the ledger, e.g. Contest prize">
      <button class="btn-p lg" style="width:100%" id="cr-go" onclick="submitCredits()">Add credits</button>
      <p class="hint">The balance is spent automatically on the trader's next purchase.</p>
    </div></div>`;
  box.onclick=()=>box.remove();
  document.body.appendChild(box);
  creditsBalance();
}
function creditsBalance(){
  const sel=$('cr-trader'),el=$('cr-balance');
  const v=sel&&sel.selectedOptions[0]?parseFloat(sel.selectedOptions[0].dataset.credits||'0'):0;
  if(el)el.textContent='Current balance: $'+fmt(v);
}
async function submitCredits(){
  const amount=parseFloat($('cr-amount').value);
  if(!amount){toast('Enter a non-zero amount.','err');return}
  /* Drugi tap = saldo doliczone dwa razy — blokada na czas requestu. */
  const btn=$('cr-go');btn.disabled=true;
  try{
    const r=await api(`/api/admin/traders/${$('cr-trader').value}/credits`,{method:'POST',
      body:JSON.stringify({amount,note:($('cr-note').value||'').trim()||null})});
    document.getElementById('credits-modal')?.remove();
    toast(`💳 ${r.email} now has $${fmt(r.credits_usd)} in store credits.`,'ok',7000);
  }catch(e){toast('Error: '+e.message,'err');btn.disabled=false}
}

/* ---------- modal: new account ---------- */
async function openCreate(){
  let products=[];
  try{products=await (await fetch('/api/products')).json()}catch(e){}
  document.getElementById('create-modal')?.remove();
  const box=document.createElement('div');
  box.id='create-modal';box.className='modal-wrap';
  box.innerHTML=`<div class="modal" onclick="event.stopPropagation()">
    <div class="modal-head"><h3>New challenge account</h3>
      <button class="icon-btn" aria-label="Close" onclick="document.getElementById('create-modal').remove()">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div>
    <p class="muted" style="font-size:12.5px;margin-bottom:14px">Everything typed by hand, from an MT5 account outside the pool — nothing is taken from MT5 Pool and its state stays untouched. Drawdown type comes from the plan you pick.</p>
    <div class="stack">
      <div><label class="muted" style="font-size:12px" for="c-login">MT5 login</label>
        <input id="c-login" class="inp" inputmode="numeric" autocomplete="off" placeholder="e.g. 100099"></div>
      <div><label class="muted" style="font-size:12px" for="c-pass">MT5 password</label>
        <input id="c-pass" class="inp" spellcheck="false" autocapitalize="off" autocomplete="off" placeholder="As set at the broker"></div>
      <div><label class="muted" style="font-size:12px" for="c-server">MT5 server</label>
        <input id="c-server" class="inp" spellcheck="false" autocapitalize="off" placeholder="e.g. MetaQuotes-Demo"></div>
      <div><label class="muted" style="font-size:12px" for="c-name">Trader name</label>
        <input id="c-name" class="inp" autocapitalize="words" placeholder="Shown in the portal and e-mails"></div>
      <div><label class="muted" style="font-size:12px" for="c-email">Trader e-mail <span style="opacity:.65">(links the account to their portal)</span></label>
        <input id="c-email" class="inp" type="email" inputmode="email" autocapitalize="off" spellcheck="false" placeholder="trader@example.com"></div>
      <div><label class="muted" style="font-size:12px">Challenge</label>
        <select id="c-product" class="inp">${products.map(p=>
          `<option value="${esc(p.key)}">${esc(p.label)} — $${fmt0(p.account_size)} · normally $${fmt0(p.price_usd)}</option>`).join('')}</select></div>
      <div><label class="muted" style="font-size:12px">Promotion <span style="opacity:.65">(optional, shown to the trader)</span></label>
        <select id="c-reason" class="inp" onchange="document.getElementById('c-note').value=this.value">
          <option value="">— no promotion —</option>
          ${GRANT_REASONS.map(r=>`<option>${r}</option>`).join('')}</select></div>
      <input id="c-note" class="inp" placeholder="Label on the e-mail badge">
      <div><label class="muted" style="font-size:12px">Customer paid for <span style="opacity:.65">(optional, BOGO upgrade)</span></label>
        <select id="c-paid" class="inp">
          <option value="">— not a paid upgrade —</option>
          ${products.map(p=>`<option value="${esc(p.key)}">${esc(p.label)} — $${fmt0(p.account_size)}</option>`).join('')}</select></div>
      <button class="btn-p lg" style="width:100%" id="c-go" onclick="submitCreate()">Create account</button>
      <p class="hint">If the e-mail matches a registered trader, the account shows up in their portal and they get the credentials by e-mail.</p>
    </div></div>`;
  box.onclick=()=>box.remove();
  document.body.appendChild(box);
}
async function submitCreate(){
  const body={login:$('c-login').value.trim(),
    platform_password:$('c-pass').value.trim()||null,
    platform_server:$('c-server').value.trim()||null,
    trader_name:$('c-name').value.trim(),
    trader_email:$('c-email').value.trim()||null,
    product_key:$('c-product').value,
    note:($('c-note').value||'').trim()||null,
    bogo_paid_key:$('c-paid').value||null};
  if(!body.login){toast('MT5 login is required.','err');return}
  /* Drugi tap = drugie konto z tym samym loginem — blokada na czas requestu. */
  const btn=$('c-go');btn.disabled=true;
  try{const r=await api('/api/accounts',{method:'POST',body:JSON.stringify(body)});
    document.getElementById('create-modal')?.remove();
    toast(r.email_unknown?'Account created, but no trader with that e-mail, so it has no owner yet.'
          :r.linked_trader?`Account created for ${r.linked_trader}.`:'Account created.',
          r.email_unknown?'err':'ok');
    go('accounts');
  }catch(e){toast('Error: '+e.message,'err');btn.disabled=false}
}

/* ---------- dzwonek: panel powiadomień ----------
   Lista pod dzwonkiem to agregat kolejek z /api/admin/inbox (zamówienia, KYC,
   wnioski, bilety, zdarzenia leadów). Przeczytane i usunięte trzyma serwer,
   per admin (admin_inbox_marks), więc telefon i laptop widzą to samo.
   Wspólne klocki (ikony, gesty, push, czas) — static/js/np-kit.js.

   Klik w pozycję prowadzi PROSTO do rzeczy (bilet, wniosek o wypłatę, karta
   leada…), bez ekranu pośredniego. Przeczytane/usuń — tylko gestem
   przesunięcia (i hurtem w Edit), żeby wiersz nie był zaśmiecony przyciskami. */
let INBOX=[];
const NP={tab:'all',open:false,nav:'list',edit:false,picked:new Set(),
  expanded:new Set(),fresh:new Set(),hiding:new Set(),gone:new Set(),loaded:false,known:null,dirty:false,ctxRow:null};
try{const t=localStorage.getItem('pf_admin_inbox_tab');if(['all','leads','free','prop'].includes(t))NP.tab=t}catch(_){}
const NP_TABS=[['all','All'],['leads','Leads'],['free','Free'],['prop','Prop']];

/* Rodzaj zdarzenia → ikona, kolor, podpis. Wcześniej każde zdarzenie leada
   miało ten sam trójkąt ostrzeżenia, bo panel nie znał rodzaju. */
const NP_KIND={
  applied:['userPlus','acc','New lead'],taken:['userCheck','green','Taken'],
  released:['undo','gold','Released'],status:['arrows','purple','Status changed'],
  reminder:['alarm','gold','Follow-up'],note:['note','blue','Note'],tier:['trend','purple','Tier changed'],
  bought:['bag','green','Bought'],sms:['sms','blue','SMS sent'],email:['mail','blue','Email sent'],
  telegram:['send','blue','Telegram message'],granted:['gift','green','Free account'],
  delivery:['truck','blue','Delivery'],
  order:['bag','green','Order'],kyc:['shield','blue','KYC'],payout:['wallet','purple','Payout request'],
  ticket:['chat','acc','Ticket'],
};
function npKind(i){
  if(i.type!=='lead')return NP_KIND[i.type]?i.type:'order';
  if(i.kind==='claim')return /^released/i.test(i.body||'')?'released':'taken';
  return NP_KIND[i.kind]?i.kind:'status';
}
const npCat=i=>i.type==='lead'?(i.desk==='free'?'free':'leads'):'prop';
const npWho=i=>i.type==='lead'?(i.who||i.title):i.title;
const npCap=s=>s?s.charAt(0).toUpperCase()+s.slice(1):s;
/* `child` = wiersz w rozwiniętym stosie: rodzaj stoi już w pogrubionym
   tytule, więc tekst go nie powtarza („Released / Released"). Autora
   pokazujemy tylko, gdy to człowiek (adres z @), a nie landing czy cron. */
function npText(i,child){
  const b=String(i.body||'').trim();
  if(i.type!=='lead')return b;
  const k=npKind(i),lab=NP_KIND[k][2],kto=/@/.test(i.actor||'')?i.actor:'';
  if(k==='released')return kto?`Released by ${kto}`:'Released back to the pool';
  if(k==='status')return `Status: ${b}`;
  if(k==='taken'||k==='reminder')return npCap(b)||lab;
  const szczeg=b&&b!==i.kind&&b!=='applied'?b:'';
  if(child)return npCap(szczeg)||(kto?`By ${kto}`:lab);
  return szczeg?`${lab} · ${szczeg}`:lab;
}
const npPref=k=>{const p=ME&&ME.ui_prefs&&ME.ui_prefs.inbox;return !(p&&p[k]===false)};
const npVisible=()=>INBOX.filter(i=>!NP.hiding.has(i.id)&&(NP.tab==='all'||i.cat===NP.tab));
const npUnread=tab=>INBOX.filter(i=>!i.read&&!NP.hiding.has(i.id)&&(tab==='all'||i.cat===tab)).length;
const npItem=id=>INBOX.find(i=>i.id===id);

async function loadInbox(){
  try{
    const d=await api('/api/admin/inbox');
    const items=(d.items||[]).filter(i=>i.id&&!NP.gone.has(i.id)).map(i=>({...i,cat:npCat(i)}));
    /* „Nowe" (wjazd z góry) = naprawdę nowsze od wszystkiego, co już było.
       Starsza pozycja, która dosunęła się na miejsce usuniętej, nie udaje
       świeżego powiadomienia. */
    if(NP.known){
      const top=INBOX.reduce((m,i)=>i.ts>m?i.ts:m,'');
      items.forEach(i=>{if(!NP.known.has(i.id)&&i.ts>top)NP.fresh.add(i.id)});
    }
    NP.known=new Set(items.map(i=>i.id));
    INBOX=items;NP.loaded=true;
    npBadge();
    if(NP.open){
      if(npSwiping())NP.dirty=true;else npRenderList();
      npSeg(true);
    }
  }catch(_){}
}
function npBadge(){
  const n=npUnread('all'),dot=$('bell-dot');
  if(!dot)return;
  npBumpNum(dot,n);
  if(n){dot.textContent=n>9?'9+':n;dot.style.display='block'}
  else dot.style.display='none';
}

function npEnsure(){
  if($('np'))return;
  document.body.insertAdjacentHTML('beforeend',`
  <div class="np-scrim" id="np-scrim"></div>
  <section class="np" id="np" role="dialog" aria-modal="true" aria-label="Notifications" inert>
    <div class="np-body">
      <div class="np-pg np-list" id="np-list">
        <div class="np-grab" data-np-drag></div>
        <header class="np-bar" data-np-drag>
          <div class="np-bar-l"><button type="button" class="np-tbtn" data-np="edit">Edit</button></div>
          <div class="np-bar-t">Notifications</div>
          <div class="np-bar-r">
            <button type="button" class="np-ibtn np-gear" data-np="settings" aria-label="Notification settings">${npI('gear')}</button>
            <button type="button" class="np-ibtn" data-np="close" aria-label="Close">${npI('x',2.2)}</button>
            <span class="np-editacts">
              <button type="button" class="np-act" data-np="bulkread" disabled>Mark read</button>
              <button type="button" class="np-act danger" data-np="bulkdel" disabled>Delete</button>
            </span>
          </div>
        </header>
        <div class="np-scroll" id="np-scroll">
          <div class="np-lt"><div><h2>Notifications</h2><small id="np-sub"></small></div>
            <button type="button" class="np-tbtn np-noedit" data-np="allread">Mark all read</button>
            <button type="button" class="np-tbtn np-onedit" data-np="selall">Select all</button></div>
          <div class="np-pr" data-push="${PUSH.st}" data-np="pushrow">${npPushInner()}</div>
          <div class="np-segw"><div class="np-seg" id="np-seg" role="tablist" aria-label="Filter"></div></div>
          <div class="np-items" id="np-items" role="list"></div>
        </div>
      </div>
      <div class="np-pg np-settings" id="np-settings" inert></div>
    </div>
  </section>
  <div class="np-ctx" id="np-ctx" role="menu"></div>`);
  const seg=$('np-seg');
  seg.style.setProperty('--n',NP_TABS.length);
  seg.innerHTML='<span class="np-pill"></span>'+NP_TABS.map(([k,l])=>
    `<button type="button" role="tab" data-np-tab="${k}"><span>${l}</span><b class="np-n zero"></b></button>`).join('');
  $('np-scroll').addEventListener('scroll',()=>npCtxClose(),{passive:true});
  npPaintPush();npSeg(false);npNav('list');
}

function openInbox(){npSetOpen(!NP.open)}
function npSetOpen(open){
  npEnsure();
  NP.open=open;
  const np=$('np');
  np.classList.toggle('open',open);
  $('np-scrim').classList.toggle('open',open);
  np.inert=!open;
  document.documentElement.classList.toggle('np-lock',open);
  if(open){
    np.style.transform='';
    refreshPush();
    npRenderList({anim:'f'});npSeg(false);
    loadInbox();
  }else{
    npCtxClose();if(NP.edit)npSetEdit(false);npObserve(false);
    if(NP.nav!=='list')setTimeout(()=>{if(!NP.open)npNav('list')},400);
  }
}

function npSeg(bump){
  const seg=$('np-seg');
  if(!seg)return;
  seg.style.setProperty('--i',Math.max(0,NP_TABS.findIndex(t=>t[0]===NP.tab)));
  npQ('button',seg).forEach(b=>{
    const on=b.dataset.npTab===NP.tab;
    b.setAttribute('aria-selected',String(on));b.tabIndex=on?0:-1;
    const el=b.querySelector('.np-n'),n=b.dataset.npTab==='all'?0:npUnread(b.dataset.npTab);
    el.textContent=n>99?'99+':n;el.classList.toggle('zero',!n);
    if(bump)npBumpNum(el,n);else el.dataset.n=n;
  });
  const all=npUnread('all'),sub=$('np-sub');
  if(sub)sub.textContent=all?`${all} unread`:'All caught up';
  const ar=document.querySelector('[data-np="allread"]');
  if(ar)ar.disabled=!npUnread(NP.tab);
  const ed=document.querySelector('[data-np="edit"]');
  if(ed)ed.disabled=!npVisible().length&&!NP.edit;
}
function npSetTab(tab){
  if(tab===NP.tab)return;
  const dir=NP_TABS.findIndex(t=>t[0]===tab)>NP_TABS.findIndex(t=>t[0]===NP.tab)?'r':'l';
  NP.tab=tab;NP.picked.clear();
  try{localStorage.setItem('pf_admin_inbox_tab',tab)}catch(_){}
  npSeg(false);
  const sc=$('np-scroll'),segw=document.querySelector('.np-segw');
  if(sc&&segw&&sc.scrollTop>segw.offsetTop)sc.scrollTop=segw.offsetTop;
  npRenderList({anim:dir});
  if(NP.edit)npEditbar();
}

/* Stos: kolejne zdarzenia JEDNEGO leada z tego samego dnia jako jedna karta
   („Clarisse Castro · 4"), rozwijana jak stos powiadomień w iOS. */
function npBlocks(items){
  if(!npPref('group'))return items.map(one=>({one}));
  const out=[],by=new Map();
  for(const i of items){
    if(!i.lead_id){out.push({one:i});continue}
    let b=by.get(i.lead_id);
    if(!b){b={key:'L'+i.lead_id,items:[]};by.set(i.lead_id,b);out.push(b)}
    b.items.push(i);
  }
  return out.map(b=>b.items&&b.items.length===1?{one:b.items[0]}:b);
}
const npSwipeBg=()=>`<div class="np-ra" aria-hidden="true">
  <button type="button" class="np-ra-l" data-np-act="read" tabindex="-1"><span class="if-unread">${npI('check',2.4)}</span><span class="if-read">${npI('dot')}</span><span class="if-unread">Read</span><span class="if-read">Unread</span></button>
  <button type="button" class="np-ra-r" data-np-act="del" tabindex="-1"><span>Delete</span>${npI('trash')}</button></div>`;
function npRow(i,o={}){
  const k=NP_KIND[npKind(i)];
  const glowny=o.child?k[2]:npWho(i);
  const chip=!o.child&&i.cat==='free'?'<span class="np-chip">Free</span>':'';
  return `<div class="np-row${i.read?'':' unread'}${NP.picked.has(i.id)?' picked':''}" data-id="${esc(i.id)}" role="listitem" style="--d:${o.d||0}">
    ${npSwipeBg()}
    <div class="np-rb${o.sep?' np-sepd':''}" tabindex="0" data-np-open="${esc(i.id)}">
      <span class="np-ck" aria-hidden="true">${npI('check',3)}</span><span class="np-dot" aria-hidden="true"></span>
      <span class="np-ico" style="--k:var(--${k[1]})">${npI(k[0])}</span>
      <div class="np-txt"><div class="np-l1"><span class="np-who">${esc(glowny)}</span>${chip}<time data-ts="${esc(i.ts)}">${esc(npRel(i.ts))}</time></div>
        <div class="np-l2">${esc(npText(i,o.child))}</div></div>
    </div></div>`;
}
function npStack(b,sep,dzien){
  const sk=b.key+'|'+dzien,open=NP.expanded.has(sk),top=b.items[0],k=NP_KIND[npKind(top)];
  const unread=b.items.some(i=>!i.read),picked=b.items.every(i=>NP.picked.has(i.id));
  const reszta=[...new Set(b.items.slice(1).map(i=>NP_KIND[npKind(i)][2]))].join(' · ');
  const chip=top.cat==='free'?'<span class="np-chip">Free</span>':'';
  return `<div class="np-stk${open?' open':''}" data-key="${esc(sk)}">
    <div class="np-row np-stk-h${unread?' unread':''}${picked?' picked':''}" data-ids="${esc(b.items.map(i=>i.id).join(','))}">
      ${npSwipeBg()}
      <div class="np-rb${sep?' np-sepd':''}" tabindex="0" data-np-toggle="${esc(sk)}" aria-expanded="${open}">
        <span class="np-ck" aria-hidden="true">${npI('check',3)}</span><span class="np-dot" aria-hidden="true"></span>
        <span class="np-ico" style="--k:var(--${k[1]})">${npI(k[0])}</span>
        <div class="np-txt"><div class="np-l1"><span class="np-who">${esc(npWho(top))}</span><span class="np-cnt">${b.items.length}</span>${chip}<time data-ts="${esc(top.ts)}">${esc(npRel(top.ts))}</time></div>
          <div class="np-l2">${esc(npText(top))}</div>
          <div class="np-l3">Earlier: ${esc(reszta)}</div></div>
        <span class="np-chev">${npI('chevD',2.2)}</span>
      </div></div>
    <div class="np-kids"><div class="np-kids-in">${b.items.map((i,n)=>npRow(i,{child:true,sep:true,d:n})).join('')}</div></div>
  </div>`;
}
function npRenderList(o={}){
  const box=$('np-items');
  if(!box)return;
  if(!NP.loaded){
    box.innerHTML=`<div class="np-sk">${'<div class="np-sk-r"><span class="np-sk-i"></span><span class="np-sk-t"><span class="np-sk-l" style="display:block;width:55%"></span><span class="np-sk-l" style="display:block;width:85%"></span></span></div>'.repeat(6)}</div>`;
    return;
  }
  const items=npVisible();
  if(!items.length){
    box.innerHTML=`<div class="np-empty"><span class="np-e-ic">${npI('checkCircle')}</span><b>You're all caught up</b><span>${
      NP.tab==='prop'?'Orders, KYC and payout requests land here. Support chats have their own bubble.'
      :NP.tab==='free'?'Leads from the free funnel land here.'
      :'New leads, claims, statuses and follow-ups land here.'}</span></div>`;
  }else{
    const dni=[];let cur=null;
    for(const i of items){
      const lab=npDayLabel(i.ts);
      if(!cur||cur.lab!==lab)dni.push(cur={lab,items:[]});
      cur.items.push(i);
    }
    const tabName=(NP_TABS.find(t=>t[0]===NP.tab)||[])[1];
    box.innerHTML=dni.map(d=>`<section class="np-day"><h3 class="np-day-h">${d.lab}</h3><div class="np-grp">${
      npBlocks(d.items).map((b,n)=>b.one?npRow(b.one,{sep:n>0}):npStack(b,n>0,d.lab)).join('')}</div></section>`).join('')
      +`<button type="button" class="np-clr" data-np="clear">${NP.tab==='all'?'Delete all':`Delete all in ${tabName}`}</button>`;
  }
  if(o.anim&&!npRM()){box.classList.remove('in-l','in-r','in-f');void box.offsetWidth;box.classList.add('in-'+o.anim)}
  NP.fresh.forEach(id=>{
    const r=box.querySelector(`.np-row[data-id="${CSS.escape(id)}"]`);
    if(!r)return;
    const stk=r.closest('.np-stk');
    if(stk&&!stk.classList.contains('open')){const h=stk.querySelector('.np-stk-h');h.classList.remove('pulse');void h.offsetWidth;h.classList.add('pulse')}
    else npGrow(r);
  });
  NP.fresh.clear();
  npObserve(true);
}
function npPaintRead(){
  npQ('#np-items .np-row[data-id]').forEach(r=>{const i=npItem(r.dataset.id);r.classList.toggle('unread',!!i&&!i.read)});
  npQ('#np-items .np-row[data-ids]').forEach(r=>r.classList.toggle('unread',npIds(r).some(id=>{const i=npItem(id);return i&&!i.read})));
}
/* Przeczytane: od razu w panelu, zapis na serwer w tle. */
function npMark(ids,read=true){
  const zm=INBOX.filter(i=>ids.includes(i.id)&&i.read!==read);
  if(!zm.length)return;
  zm.forEach(i=>i.read=read);
  npPaintRead();npSeg(false);npBadge();
  api('/api/admin/inbox/mark',{method:'POST',body:JSON.stringify({ids:zm.map(i=>i.id),read})}).catch(()=>{});
}
/* Usuwanie przez withUndo: wiersz znika od razu, serwer dostaje zapis po 5 s,
   „Undo" w tym czasie po prostu niczego nie wysyła.
   - Id trafiają do NP.hiding OD RAZU (nie po animacji): kolejne usunięcie w
     tych 300 ms przerysowuje listę i dawniej wskrzeszało zwijany wiersz.
   - Znikają z NP.hiding dopiero po POTWIERDZONYM zapisie (i zostają w NP.gone
     na resztę sesji) — odświeżenie, które wyszło przed zapisem, nie przywróci
     ich; nieudany zapis przywraca je jawnie, zamiast po cichu przy następnym
     odświeżeniu.
   - `cat` = „Delete all" w zakładce: serwer dostaje granicę czasu dla całej
     kategorii, więc starsze pozycje nie wjeżdżają na miejsce usuniętych. */
let npPending=null;
function npDelete(ids,cat){
  ids=ids.filter(id=>!NP.hiding.has(id));
  if(!ids.length)return;
  if(npPending)npPending.domknij();   // jeden toast naraz, poprzednie idzie na serwer
  npCtxClose();npCloseSwipes();
  const set=new Set(ids),box=$('np-items');
  const els=[];
  npQ('.np-stk',box).forEach(s=>{if(npIds(s.querySelector('.np-stk-h')).every(id=>set.has(id)))els.push(s)});
  npQ('.np-row[data-id]',box).forEach(r=>{if(set.has(r.dataset.id)&&!els.some(s=>s.contains(r)))els.push(r)});
  ids.forEach(id=>{NP.hiding.add(id);NP.picked.delete(id)});
  els.forEach(npCollapse);
  npSeg(false);npBadge();if(NP.edit)npEditbar();
  setTimeout(()=>{if(!npSwiping())npRenderList()},npRM()?0:300);
  const przywroc=()=>{ids.forEach(id=>NP.hiding.delete(id));npRenderList();npSeg(true);npBadge()};
  const przed=ids.map(id=>(npItem(id)||{}).ts||'').sort().pop();
  const zad=withUndo(ids.length===1?'Notification deleted':`${ids.length} notifications deleted`,
    ()=>{
      if(npPending===zad)npPending=null;
      (cat?api('/api/admin/inbox/clear',{method:'POST',keepalive:true,body:JSON.stringify({cat,before:przed})})
         :api('/api/admin/inbox/mark',{method:'POST',keepalive:true,body:JSON.stringify({ids,hidden:true})}))
        .then(()=>{ids.forEach(id=>{NP.gone.add(id);NP.hiding.delete(id)});INBOX=INBOX.filter(i=>!set.has(i.id))})
        .catch(()=>{przywroc();toast("Couldn't delete — the notifications are back.",'err')});
    },null,
    ()=>{if(npPending===zad)npPending=null;ids.forEach(id=>NP.fresh.add(id));przywroc()});
  npPending=zad;
}
function npRowAct(act,row){
  const ids=npIds(row);
  if(!ids.length)return;
  if(act==='del')return npDelete(ids);
  if(act==='read'){npMark(ids,ids.some(id=>{const i=npItem(id);return i&&!i.read}));npCloseSwipes()}
}
function npToggleStack(sk){
  const el=npQ('#np-items .np-stk').find(s=>s.dataset.key===sk);
  if(!el)return;
  const open=!NP.expanded.has(sk);
  open?NP.expanded.add(sk):NP.expanded.delete(sk);
  el.classList.toggle('open',open);
  el.querySelector('.np-stk-h > .np-rb').setAttribute('aria-expanded',String(open));
}

/* Tryb Edit: zaznaczanie i akcje hurtem. */
function npSetEdit(on){
  NP.edit=on;NP.picked.clear();
  $('np').classList.toggle('editing',on);
  const b=document.querySelector('[data-np="edit"]');if(b)b.textContent=on?'Done':'Edit';
  npQ('#np-items .picked').forEach(r=>r.classList.remove('picked'));
  npCloseSwipes();npEditbar();
}
function npPaintPicked(){
  npQ('#np-items .np-row[data-id]').forEach(r=>r.classList.toggle('picked',NP.picked.has(r.dataset.id)));
  npQ('#np-items .np-row[data-ids]').forEach(r=>r.classList.toggle('picked',npIds(r).every(id=>NP.picked.has(id))));
}
function npEditbar(){
  const n=NP.picked.size,vis=npVisible();
  const del=document.querySelector('[data-np="bulkdel"]'),rd=document.querySelector('[data-np="bulkread"]'),
        all=document.querySelector('[data-np="selall"]');
  if(!del)return;
  del.textContent=n?`Delete ${n}`:'Delete';del.disabled=!n;rd.disabled=!n;
  rd.textContent=n&&![...NP.picked].some(id=>{const i=npItem(id);return i&&!i.read})?'Mark unread':'Mark read';
  all.textContent=vis.length&&vis.every(i=>NP.picked.has(i.id))?'Deselect all':'Select all';
}
function npPick(row){
  const ids=npIds(row),all=ids.every(id=>NP.picked.has(id));
  ids.forEach(id=>all?NP.picked.delete(id):NP.picked.add(id));
  npPaintPicked();npEditbar();
}

function npNav(nav){
  NP.nav=nav;
  const np=$('np');if(!np)return;
  np.classList.toggle('nav-settings',nav==='settings');
  if(nav==='settings')npRenderSettings();
  $('np-list').inert=nav==='settings';
  $('np-settings').inert=nav!=='settings';
}
const npBack=()=>npNav('list');

/* Klik w pozycję = prosto do rzeczy. Bilet i lead mają własne okno; wniosek o
   wypłatę, KYC i zamówienie to wiersz na liście — zakładka otwiera się,
   przewija do NIEGO i podświetla go na chwilę (akcje Approve/Reject są w
   wierszu, więc „Review payout" to po prostu ten wiersz). */
function npOpenItem(id){
  const i=npItem(id);if(!i)return;
  npMark([id],true);
  npGoTo(i);
}
function npGoTo(i){
  npSetOpen(false);
  if(i.lead_id){go('leads');openLead(i.lead_id);return}
  if(i.type==='ticket'&&i.ref){go('tickets');openTicket(i.ref);return}
  go(i.view);
  const sel={payout:[`[onclick^="approvePayout(${i.ref},"]`,`[onclick^="unlockPayout(${i.ref},"]`,`[onclick^="deletePayoutRow('request',${i.ref},"]`],
    kyc:[`[onclick="approveKyc(${i.ref})"]`],
    order:[`[onclick^="deleteOrderRow(${i.ref},"]`,`[onclick^="markOrderPaid(${i.ref},"]`]}[i.type];
  if(sel&&i.ref)npReveal(sel.map(s=>'#view '+s).join(','));
}
function npReveal(sel){
  let n=0;
  const t=setInterval(()=>{
    const el=document.querySelector(sel);
    if(!el&&++n<50)return;
    clearInterval(t);
    if(!el)return;
    const box=el.closest('tr,.sec-card,.lead-card,[class*="card"]')||el;
    box.scrollIntoView({behavior:npRM()?'auto':'smooth',block:'center'});
    box.classList.remove('np-flash');void box.offsetWidth;box.classList.add('np-flash');
    setTimeout(()=>box.classList.remove('np-flash'),2600);
  },100);
}

/* ---------- push na tym urządzeniu: stan i przełącznik w np-kit.js ---------- */
function npCatCount(){
  const cats=(ME&&ME.ui_prefs&&ME.ui_prefs.admin_push)||{},klucze=PUSH_GROUPS.flatMap(g=>g[1].map(r=>r[0]));
  return [klucze.filter(k=>cats[k]!==false).length,klucze.length];
}
function npPushOnText(){
  const [on,all]=npCatCount();
  return on===all?'On · every category buzzes':`On · ${on} of ${all} categories buzz`;
}

/* KOMPLETNA lista tego, co może brzęczeć u admina, w trzech grupach. Wyciszane
   per KONTO (ui_prefs.admin_push) — jedna decyzja gasi wszystkie urządzenia
   admina. Brak wpisu = kategoria brzęczy; nowa kategoria zdarzeń dzwoni u
   wszystkich, dopóki ktoś jej świadomie nie zgasi. Klucz = nazwa zdarzenia
   z `notify.notify_admins`, bo tym porównuje `_chca_push`. */
const PUSH_GROUPS=[
  ['Leads',[['lead_new','New leads','Someone finished the questionnaire','userPlus','acc'],
    ['lead_action','Lead activity','Claims, releases and status changes','arrows','purple'],
    ['lead_reminder','Follow-ups & nudges','Reminders you planned on a lead','alarm','gold']]],
  /* Darmowy lejek ma własny czat na Telegramie (LEADS NIGERIA), więc ma też
     własne przełączniki — inaczej wyciszenie jednego desku gasiło oba. Grupa
     nazywa się od LEJKA, nie od kanału: warunkiem jest darmowe zgłoszenie. */
  ['Leads Free',[['free_new','New free leads','Free account requests','userPlus','green'],
    ['free_action','Free lead activity','Claims, releases and status changes','arrows','purple'],
    ['free_reminder','Free follow-ups','Reminders on free leads','alarm','gold']]],
  ['Prop',[['admin_order','Orders & payments','New challenge purchases','bag','green'],
    ['admin_kyc','KYC submissions','Documents waiting for review','shield','blue'],
    ['admin_payout','Payout requests','Traders asking to be paid','wallet','purple'],
    /* Wiadomości supportu nie trafiają do dzwonka — w panelu pokazuje je dymek
       czatu (admin-support.js); ten przełącznik steruje pushem na telefon. */
    ['admin_ticket','Support chat','New trader messages in the support bubble','chat','acc'],
    ['admin_reach','Channel reach & balance','Telegram post milestones','megaphone','blue'],
    ['fraud','Chargebacks & fraud','Disputes and early fraud warnings','octagon','red']]],
];
function pushCatsHtml(){
  const cats=(ME&&ME.ui_prefs&&ME.ui_prefs.admin_push)||{};
  return PUSH_GROUPS.map(([grupa,katy])=>`<h4 class="np-sec-h">${esc(grupa)}</h4><div class="np-grp flat">${katy.map(([k,l,opis,ic,c])=>`
    <div class="np-cell"><span class="np-ci" style="--k:var(--${c})">${npI(ic,2)}</span>
      <span class="np-ct"><b>${esc(l)}</b><span>${esc(opis)}</span></span>
      <button type="button" class="np-sw" role="switch" data-np-cat="${k}" aria-checked="${cats[k]!==false}" aria-label="${esc(l)}"><i></i></button></div>`).join('')}</div>`).join('');
}
async function npSavePrefs(prefs,cofnij){
  try{
    await api('/api/me',{method:'PATCH',body:JSON.stringify({ui_prefs:prefs})});
    ME.ui_prefs=prefs;
  }catch(e){cofnij();toast('Error: '+e.message,'err')}
}
async function setPushCat(k,on){
  const prefs=(ME&&ME.ui_prefs&&typeof ME.ui_prefs==='object')?{...ME.ui_prefs}:{};
  const cats={...(prefs.admin_push||{})};
  if(on)delete cats[k];else cats[k]=false;
  prefs.admin_push=cats;
  const maluj=v=>npQ(`[data-np-cat="${k}"]`).forEach(s=>s.setAttribute('aria-checked',String(v)));
  maluj(on);
  await npSavePrefs(prefs,()=>maluj(!on));
  npPaintPush();
}
async function setInboxPref(k,on){
  const prefs=(ME&&ME.ui_prefs&&typeof ME.ui_prefs==='object')?{...ME.ui_prefs}:{};
  prefs.inbox={...(prefs.inbox||{}),[k]:on};
  const maluj=v=>npQ(`[data-np-pref="${k}"]`).forEach(s=>s.setAttribute('aria-checked',String(v)));
  maluj(on);
  if(ME)ME.ui_prefs=prefs;
  if(k==='group')npRenderList();
  if(k==='seen')npObserve(true);
  await npSavePrefs(prefs,()=>maluj(!on));
  if(k==='sent')loadInbox();   // filtr stoi na serwerze — lista przychodzi na nowo
}
function npRenderSettings(){
  const box=$('np-settings');if(!box)return;
  const linked=ME&&ME.telegram_linked;
  const pref=(k,ic,c,t,opis,on=npPref(k))=>`<div class="np-cell"><span class="np-ci" style="--k:var(--${c})">${npI(ic,2)}</span>
    <span class="np-ct"><b>${t}</b><span>${opis}</span></span>
    <button type="button" class="np-sw" role="switch" data-np-pref="${k}" aria-checked="${on}" aria-label="${t}"><i></i></button></div>`;
  /* „Wysłane" domyślnie WYŁĄCZONE (odwrotnie niż reszta): mail, SMS czy
     Telegram wysłany przez dział to własna akcja, nie nowina. */
  const wyslane=!!(ME&&ME.ui_prefs&&ME.ui_prefs.inbox&&ME.ui_prefs.inbox.sent===true);
  box.innerHTML=`
    <header class="np-bar"><div class="np-bar-l"><button type="button" class="np-tbtn np-back" data-np="back">${npI('chevL',2.4)}<span>Back</span></button></div>
      <div class="np-bar-t">Notification settings</div><div class="np-bar-r"></div></header>
    <div class="np-scroll"><div class="np-set">
      <h4 class="np-sec-h">This device</h4>
      <div class="np-grp flat"><div class="np-pr" data-push="${PUSH.st}" style="margin:0;border-radius:0;box-shadow:none">${npPushInner()}</div>
        <div data-np-push-help></div></div>
      <p class="np-sec-f">Push is per device. Switch it on on every phone and computer that should buzz.</p>
      ${pushCatsHtml()}
      <p class="np-sec-f">These apply to every device on your account. A muted category still lands in this list — it just doesn't buzz.</p>
      <h4 class="np-sec-h">Telegram</h4>
      <div class="np-grp flat"><div class="np-cell"><span class="np-ci" style="--k:var(--blue)">${npI('send',2)}</span>
        <span class="np-ct"><b>Telegram identity</b><span>${linked?'Connected'+(ME.telegram_username?' as '+esc(ME.telegram_username):''):'Not linked yet'}</span></span>
        ${linked?'<button type="button" class="np-pillbtn" data-np="tgtest">Send test</button>'
          :'<button type="button" class="np-pillbtn" data-np="tglink">Link</button>'}</div></div>
      <h4 class="np-sec-h">This list</h4>
      <div class="np-grp flat">
        ${pref('group','layers','purple','Group by lead','Events about one lead stack into one card')}
        ${pref('seen','eye','blue','Mark as read when seen','After two seconds on screen')}
        ${pref('sent','mail','gold','Messages you sent','Emails, SMS and Telegram messages the team sent to leads',wyslane)}
      </div>
      <div class="np-grp flat" style="margin-top:28px"><button type="button" class="np-cell danger" data-np="clearall"><b>Delete all notifications</b></button></div>
    </div></div>`;
  npPaintPush();
}
function npObserve(on){
  npObserveSeen(on&&NP.open&&npPref('seen')?$('np-scroll'):null,
    on?npQ('#np-items .np-row.unread'):[],ids=>npMark(ids,true),
    ()=>NP.open&&NP.nav!=='settings'&&!NP.edit);
}

/* Menu pod prawym przyciskiem myszy — na dotyku są gesty. */
function npCtxClose(){const m=$('np-ctx');if(m)m.classList.remove('show');NP.ctxRow=null}
addEventListener('contextmenu',e=>{
  const rb=e.target.closest&&e.target.closest('#np-items .np-rb');
  if(!rb||NP.edit)return;
  e.preventDefault();
  const row=rb.closest('.np-row'),ids=npIds(row),m=$('np-ctx');
  const unread=ids.some(id=>{const i=npItem(id);return i&&!i.read});
  NP.ctxRow=row;
  m.innerHTML=`<button type="button" data-np-cact="open">${npI('chevR')}${ids.length>1?'Show events':'Open'}</button>
    <button type="button" data-np-cact="read">${npI(unread?'check':'dot')}${unread?'Mark as read':'Mark as unread'}</button>
    <hr><button type="button" class="danger" data-np-cact="del">${npI('trash')}Delete${ids.length>1?` ${ids.length}`:''}</button>`;
  m.classList.add('show');
  const r=m.getBoundingClientRect();
  const x=Math.min(e.clientX,innerWidth-r.width-8),y=Math.min(e.clientY,innerHeight-r.height-8);
  m.style.left=x+'px';m.style.top=y+'px';
  m.style.setProperty('--ox',(e.clientX-x)+'px');m.style.setProperty('--oy',(e.clientY-y)+'px');
});

addEventListener('click',e=>{
  const t=e.target;
  if(!t.closest)return;
  if(!t.closest('#np-ctx'))npCtxClose();
  if(t.id==='np-scrim')return npSetOpen(false);
  const cact=t.closest('[data-np-cact]');
  if(cact){
    const row=NP.ctxRow,ids=npIds(row),a=cact.dataset.npCact;npCtxClose();
    if(!row)return;
    if(a==='del')return npDelete(ids);
    if(a==='read')return npRowAct('read',row);
    if(a==='open')return row.dataset.ids?npToggleStack(row.closest('.np-stk').dataset.key):npOpenItem(ids[0]);
    return;
  }
  const cat=t.closest('[data-np-cat]');
  if(cat)return setPushCat(cat.dataset.npCat,cat.getAttribute('aria-checked')!=='true');
  const pref=t.closest('[data-np-pref]');
  if(pref)return setInboxPref(pref.dataset.npPref,pref.getAttribute('aria-checked')!=='true');
  const tab=t.closest('[data-np-tab]');
  if(tab)return npSetTab(tab.dataset.npTab);
  const a=t.closest('[data-np]');
  if(a){
    switch(a.dataset.np){
      case 'push':return npTogglePush();
      case 'pushrow':if(['ios','denied','nokey','unsupported'].includes(PUSH.st))npNav('settings');return;
      case 'close':return npSetOpen(false);
      case 'settings':return npNav('settings');
      case 'back':return npBack();
      case 'edit':return npSetEdit(!NP.edit);
      case 'allread':return npMark(npVisible().filter(x=>!x.read).map(x=>x.id),true);
      case 'selall':{
        const vis=npVisible(),all=vis.every(x=>NP.picked.has(x.id));
        vis.forEach(x=>all?NP.picked.delete(x.id):NP.picked.add(x.id));
        npPaintPicked();return npEditbar();
      }
      case 'bulkread':{
        const ids=[...NP.picked];
        npMark(ids,ids.some(id=>{const x=npItem(id);return x&&!x.read}));
        return npEditbar();
      }
      case 'bulkdel':return npDelete([...NP.picked]);
      case 'clear':return npArm(a,npVisible().length,()=>npDelete(npVisible().map(x=>x.id),NP.tab));
      case 'clearall':{const ids=INBOX.filter(x=>!NP.hiding.has(x.id)).map(x=>x.id);
        return npArm(a,ids.length,()=>{npNav('list');npDelete(ids,'all')})}
      case 'tgtest':return tgLinkTest(a);
      case 'tglink':npSetOpen(false);go('settings');return;
    }
    return;
  }
  const act=t.closest('[data-np-act]');
  if(act)return npRowAct(act.dataset.npAct,act.closest('.np-row'));
  const rb=t.closest('#np-items .np-rb');
  if(rb){
    if(+rb.dataset.off)return npSlide(rb,0);
    const row=rb.closest('.np-row');
    if(NP.edit)return npPick(row);
    if(rb.dataset.npToggle)return npToggleStack(rb.dataset.npToggle);
    return npOpenItem(rb.dataset.npOpen);
  }
});
addEventListener('keydown',e=>{
  if(!NP.open)return;
  if(e.key==='Escape'){
    if($('np-ctx').classList.contains('show'))return npCtxClose();
    if(NP.edit)return npSetEdit(false);
    if(NP.nav==='settings')return npBack();
    return npSetOpen(false);
  }
  const el=document.activeElement;
  const segB=el&&el.closest&&el.closest('#np-seg button');
  if(segB&&(e.key==='ArrowLeft'||e.key==='ArrowRight')){
    e.preventDefault();
    const i=NP_TABS.findIndex(t=>t[0]===NP.tab)+(e.key==='ArrowRight'?1:-1);
    const nowa=NP_TABS[(i+NP_TABS.length)%NP_TABS.length][0];
    npSetTab(nowa);document.querySelector(`[data-np-tab="${nowa}"]`).focus();
    return;
  }
  const rb=el&&el.closest&&el.closest('#np-items .np-rb');
  if(!rb||NP.edit)return;
  if(e.key==='Delete'||e.key==='Backspace'){e.preventDefault();return npRowAct('del',rb.closest('.np-row'))}
  if(e.key==='Enter'||e.key===' '){e.preventDefault();return rb.click()}
  if(e.key==='ArrowDown'||e.key==='ArrowUp'){
    e.preventDefault();
    const wszystkie=npQ('#np-items .np-rb').filter(x=>x.offsetHeight>4&&!x.closest('.np-stk:not(.open) .np-kids'));
    const n=wszystkie.indexOf(rb)+(e.key==='ArrowDown'?1:-1);
    if(wszystkie[n])wszystkie[n].focus();
  }
});
npGestures({items:'#np-items',panel:'#np',list:'#np-list',editing:()=>NP.edit,open:()=>NP.open,
  onAct:(act,row)=>npRowAct(act,row),onDismiss:()=>npSetOpen(false),
  onTabSwipe:dir=>{
    if(NP.nav!=='list')return false;
    const nast=NP_TABS[NP_TABS.findIndex(t=>t[0]===NP.tab)+dir];
    if(!nast)return false;
    npSetTab(nast[0]);return true;
  },
  onEnd:()=>{if(NP.dirty){NP.dirty=false;setTimeout(()=>npRenderList(),350)}}});
setInterval(()=>{if(NP.open)npQ('#np-items time[data-ts]').forEach(t=>t.textContent=npRel(t.dataset.ts))},30000);

/* Tożsamość Telegrama z ŻYWYM statusem: po wydaniu kodu panel odpytuje
   GET /api/me/telegram-link co 3 s i sam przełącza się na „Connected as @nick"
   w chwili, gdy /start dojdzie — bez przeładowania. „Send test message" to
   dowód działania połączenia w drugą stronę: bot pisze do admina DM. */
function tgIdentityHtml(){
  const linked=ME&&ME.telegram_linked;
  return `<div class="mod-row" style="margin-top:14px;padding-top:14px;border-top:1px dashed var(--line)">
    <div><div class="lbl">Telegram identity</div>
      <div class="muted" style="font-size:11.5px" id="tg-link-state">${linked
        ?`<span style="color:var(--green)">●</span> Connected${ME.telegram_username?' as <b>'+esc(ME.telegram_username)+'</b>':''}
           — on the LEADS channel you show as <b>${esc(ME.telegram_username||meMail())}</b>`
        :'Not linked — channel clicks sign with your Telegram @username (or first name)'}</div></div>
    <div class="mod-btns">
      ${linked?`<button class="btn-o" onclick="tgLinkTest(this)">Send test message</button>`:''}
      <button class="btn-o" onclick="tgLinkCode()">${linked?'Re-link':'Link Telegram'}</button>
    </div>
  </div>
  <p class="muted" id="tg-link-code" style="font-size:12px;margin-top:8px"></p>`;
}
/* Wejście w Settings dociąga świeży stan z serwera: ME z boota potrafi być
   starsze niż parowanie (PWA wybudzona z uśpienia nie przeładowuje appki,
   a /start dochodzi przecież z telefonu, obok panelu) — bez tego „Not linked"
   wisiało mimo poprawnie zapisanego parowania. */
async function paintTgIdentity(){
  const box=$('tg-identity');
  if(!box)return;
  try{
    const st=await api('/api/me/telegram-link');
    if(ME){ME.telegram_linked=st.linked;ME.telegram_username=st.username}
    box.innerHTML=tgIdentityHtml();
  }catch(_){/* zostaje render z ME */}
}
async function tgLinkCode(){
  try{
    const d=await api('/api/me/telegram-link',{method:'POST'});
    const bot=d.bot?`<a href="https://t.me/${esc(d.bot)}" target="_blank" rel="noopener"><b>@${esc(d.bot)}</b></a>`
                   :'the <b>desk bot</b>';
    $('tg-link-code').innerHTML=`Open a private chat with ${bot} on Telegram and send:
      <span class="mono" style="user-select:all">/start ${esc(d.code)}</span>
      <span id="tg-wait">— waiting for your message…</span>`;
    tgPollLink(40,++_tgGen);
  }catch(e){toast('Error: '+e.message,'err')}
}
/* Pokolenie pętli: drugi „Generate code" w trakcie odpytywania startował
   drugą pętlę (clearTimeout nie łapie tej, która akurat czeka na fetch),
   a wyjście z Settings nie zatrzymywało żadnej. */
let _tgPoll=0,_tgGen=0;
async function tgPollLink(pozostalo,gen){
  clearTimeout(_tgPoll);
  if(gen!==_tgGen||!$('tg-wait'))return;
  if(pozostalo<=0){
    const w=$('tg-wait');
    if(w)w.textContent='— nothing arrived in 2 minutes; send the code and reopen Settings.';
    return;
  }
  try{
    const st=await api('/api/me/telegram-link');
    if(st.linked){
      ME.telegram_linked=true;ME.telegram_username=st.username;
      const box=$('tg-identity');
      if(box)box.innerHTML=tgIdentityHtml();
      toast('✅ Telegram connected'+(st.username?' as '+st.username:''),'ok');
      return;
    }
  }catch(_){/* chwilowy błąd sieci — następna próba za 3 s */}
  if(gen!==_tgGen)return;
  _tgPoll=setTimeout(()=>tgPollLink(pozostalo-1,gen),3000);
}
async function tgLinkTest(btn){
  await busy(btn,'Sending…',async()=>{
    try{
      await api('/api/me/telegram-link/test',{method:'POST'});
      toast('📨 Test sent — check your Telegram','ok');
    }catch(e){toast('Test failed: '+e.message,'err')}
  });
}
/* ---------- deep-link z powiadomienia ----------
   Push niesie url `/admin?lead=<id>`. Trzy drogi, którymi może przyjść:
   zimny start (parametr w adresie — boot niżej), klik przy otwartym panelu
   (postMessage z sw.js) i powrót uśpionej PWA na iOS, gdzie postMessage
   przepada — stąd wpis w Cache Storage czytany przy każdym powrocie.
   Osobny klucz od portalu, żeby na wspólnym profilu desktop żadna z aplikacji
   nie zjadała cudzych kliknięć. */
function openLeadFromUrl(url){
  let lead=null,chat=null;
  try{const p=new URL(url,location.origin).searchParams;lead=p.get('lead');chat=p.get('chat')}catch(_){}
  if(!ME)return;
  /* Push supportu (/admin?chat=<id>) otwiera rozmowę w dymku czatu, nad bieżącym widokiem. */
  if(chat&&window.asOpenChat){window.asOpenChat(+chat);return}
  if(!lead)return;
  go('leads');openLead(+lead);
}
async function applyPendingLead(){
  try{
    const c=await caches.open('pf-nav');const r=await c.match('/__pending-nav-admin');
    if(!r)return;
    const d=await r.json();await c.delete('/__pending-nav-admin');
    if(Date.now()-d.ts<30000)openLeadFromUrl(d.url);
  }catch(_){}
}
if('serviceWorker' in navigator){
  navigator.serviceWorker.addEventListener('message',e=>{
    const d=e.data||{};
    if(d.type!=='navigate')return;
    try{caches.open('pf-nav').then(c=>c.delete('/__pending-nav-admin'))}catch(_){}
    openLeadFromUrl(d.url);
  });
  navigator.serviceWorker.startMessages?.();
}
document.addEventListener('visibilitychange',()=>{
  if(document.visibilityState!=='visible')return;
  applyPendingLead();setTimeout(applyPendingLead,600); /* zapis SW bywa jeszcze w locie */
});

/* ---------- start + auto-refresh ---------- */
if(localStorage.getItem('pf_admin_collapsed')==='1')$('side').classList.add('collapsed');
(async()=>{
  if(!TOKEN)return signInForm();
  try{
    const m=await api('/api/auth/me');
    if(!m.is_admin)return signInForm();
    ME=m; $('tok-state').textContent=m.email;
    $('app-shell').style.visibility='visible';   // only now reveal the panel
    /* Deep-link z pusha (zimny start): /admin?lead=<id> otwiera kartę leada.
       Adres wraca na /admin?pwa=1 — NIE na gołe /admin: bez `pwa=1` odświeżenie
       strony po wygaśnięciu ciasteczka trafia w celowy 404 serwera i admin
       "wylatuje z aplikacji", zamiast przejść przez furtkę i ekran logowania. */
    const lead=new URLSearchParams(location.search).get('lead');
    const czat=new URLSearchParams(location.search).get('chat');
    /* Hasz trzeba odczytac PRZED przepisaniem adresu i dokleic z powrotem —
       inaczej `replaceState` nizej skasowalby wlasnie odzyskany stan. */
    const st=czytajHasz();
    const hasz=st?'#'+haszZe(st):'';
    if(location.search!=='?pwa=1'||location.hash!==hasz)
      history.replaceState(null,'','/admin?pwa=1'+hasz);
    OSTATNI_HASZ=hasz.slice(1);
    if(lead){go('leads');openLead(+lead)}   // deep-link z pusha wygrywa z haszem
    else if(st){ustawStan(st);go(st.view)}  // globale PRZED go(): widok czyta je od razu
    else go('overview');
    if(czat&&window.asOpenChat)window.asOpenChat(+czat);   // push supportu: rozmowa w dymku
    applyPendingLead();
    loadInbox();
  }catch(e){
    if(e&&e.message==='Access denied')return; /* api() already redirected to login */
    /* Blad sieci na zimnym starcie (PWA w windzie, słaby zasięg): bez tego
       szkielet zostawał niewidoczny na zawsze — martwy bialy ekran. */
    document.body.insertAdjacentHTML('beforeend',
      `<div style="position:fixed;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;padding:24px;text-align:center;background:var(--bg,#f6f7fb);z-index:99">
        <div style="font-weight:700">No connection</div>
        <div style="font-size:13px;color:#64748b">The panel could not load. Check your network and try again.</div>
        <button class="btn-p" onclick="location.reload()">Retry</button>
      </div>`);
  }
})();
setInterval(()=>{
  if(document.hidden)return;
  /* Nie przerysowuj pod rekami: re-render zabija fokus i kursor w wyszukiwarce
     albo w polu otwartego modala — tick poczeka na nastepny obrot. */
  const a=document.activeElement;
  if(a&&(a.tagName==='INPUT'||a.tagName==='TEXTAREA'||a.tagName==='SELECT'))return;
  if(VIEW==='overview'||VIEW==='accounts')odswiezWTle(VIEW);
},12000);
/* Odświeżenie z timera omija go(), więc nie miało jego strażnika: admin
   przechodził na inną zakładkę, a spóźniona odpowiedź Overview wpisywała się
   pod tytuł „Clients". Jeśli w międzyczasie było przejście, rysujemy jeszcze
   raz WŁAŚCIWY widok — tak samo jak go() przy wyścigu. */
function odswiezWTle(v){
  const moj=PRZEJSCIE;
  VIEWS[v]().then(()=>{
    if(moj!==PRZEJSCIE||VIEW!==v){if(VIEWS[VIEW])VIEWS[VIEW]().catch(()=>{})}
  }).catch(()=>{});
}
/* Lista leadow to jedyny widok, w ktorym dane zmienia KTOS INNY — klik
   „Przejmuje" leci z kanalu, nie z tego panelu. Bez odswiezania dwie osoby
   pisza do tego samego czlowieka, bo obie maja wiersz z `owner: null` sprzed
   kwadransa. Wolniej niz tick wyzej, bo to pelna tabela plus cztery zapytania
   zbiorcze, a „kto wzial" zmienia sie rzadziej niz equity. */
setInterval(()=>{
  if(document.hidden||VIEW!=='leads')return;
  const a=document.activeElement;
  if(a&&(a.tagName==='INPUT'||a.tagName==='TEXTAREA'||a.tagName==='SELECT'))return;
  /* Szuflada i arkusz mieszkaja poza `#view`, wiec przerysowanie tabeli ich nie
     zamyka — ale podmiana listy pod reka w trakcie wybierania statusu wyglada
     jak awaria panelu. Odswiezenie poczeka na zamkniecie. */
  if($('act-sheet')||$('over').classList.contains('open'))return;
  odswiezWTle('leads');
},30000);
setInterval(()=>{if(!document.hidden&&ME)loadInbox()},60000);

/* ---------------- offline ----------------
   PWA otwarta w windzie pokazuje ostatnie dane, ale kazdy zapis przepadnie.
   Pasek mowi to wprost, zamiast pozwalac klikac w proznie. */
/* navigator.onLine=false bywa falszywe (VPN, wirtualne karty sieciowe,
   Mac po uspieniu) — pasek wisial przy dzialajacym panelu. Zanim go pokazemy,
   pytamy serwer: odpowiedz = jestesmy online, pasek znika. */
function serwerOdpowiada(){
  const c=new AbortController();setTimeout(()=>c.abort(),4000);
  return fetch('/static/robots.txt?ping='+Date.now(),{method:'HEAD',cache:'no-store',signal:c.signal})
    .then(r=>r.ok,()=>false);
}
async function paintOffline(){
  const bar=()=>document.querySelector('.offline-bar');
  if(navigator.onLine||await serwerOdpowiada()){bar()&&bar().remove();return}
  if(bar())return;
  const b=document.createElement('div');b.className='offline-bar';
  b.textContent='Offline — showing the last loaded data, changes will not save.';
  /* Nad paskiem gornym, w normalnym ukladzie. Przyklejony na fixed zaslanialby
     hamburger i przyciski akcji — akurat wtedy, gdy trzeba przejsc do widoku,
     ktory sie zdazyl zaladowac. */
  const m=document.querySelector('.main');
  m?m.prepend(b):document.body.prepend(b);
}
addEventListener('online',()=>{paintOffline();toast('Back online.','ok',3000)});
addEventListener('offline',paintOffline);
paintOffline();

/* ---------------- walidacja przy wyjsciu z pola ----------------
   Jedna delegacja dla wszystkich formularzy panelu: pole .inp z trescia,
   ktore nie przechodzi checkValidity (type=email, required, min itd.),
   dostaje czerwona ramke i komunikat przegladarki pod spodem — style .bad
   i .field-err juz istnieja w portal.css. Puste pole nie krzyczy: wymagane
   braki wylapuje i tak przycisk zapisu. */
document.addEventListener('focusout',e=>{
  const el=e.target;
  if(!(el instanceof HTMLInputElement)||!el.classList.contains('inp'))return;
  const nast=el.nextElementSibling;
  const err=nast&&nast.classList&&nast.classList.contains('field-err')?nast:null;
  if(el.value&&!el.checkValidity()){
    el.classList.add('bad');
    const box=err||el.insertAdjacentElement('afterend',
      Object.assign(document.createElement('div'),{className:'field-err'}));
    box.textContent=el.validationMessage;
  }else{el.classList.remove('bad');err&&err.remove()}
});

/* ---------------- szybkie akcje: long-press na karcie (telefon) ----------------
   Przyciski wiersza mieszkaja na dole karty .rtbl — przytrzymanie karty pol
   sekundy otwiera dolny arkusz (portalowy .sheet) ze SKLONOWANYMI przyciskami.
   cloneNode zachowuje inline onclick, wiec klony robia dokladnie to samo;
   `_row` wskazuje zrodlowy wiersz, zeby undo po usunieciu schowalo wlasciwa
   karte (patrz xdel). */
function closeActSheet(){
  const s=document.getElementById('act-sheet');
  if(!s)return;
  s.classList.remove('open');
  setTimeout(()=>{s.remove();document.getElementById('act-veil')?.remove()},180);
}
function openActSheet(tr){
  if(document.getElementById('act-sheet'))return;
  /* `:scope>.btn-x` lapie X na kaflu ticketa — tam przycisk lezy prosto
     w wierszu, nie w komorce .rt-acts. */
  /* `.rt-desk` = akcje celowo schowane na telefonie (usunięcie konta) —
     przytrzymanie karty nie może ich wnieść tylnymi drzwiami. */
  const btns=[...tr.querySelectorAll('.rt-acts button,.rt-acts a,.lead-acts button,.lead-acts a,:scope>.btn-x')]
    .filter(b=>!b.closest('.rt-desk'));
  if(!btns.length)return;
  const veil=document.createElement('div');veil.id='act-veil';veil.className='sheet-veil';
  veil.onclick=closeActSheet;
  const s=document.createElement('div');s.id='act-sheet';s.className='sheet';
  s.innerHTML='<div class="sheet-grab"></div><div class="act-sheet-title"></div><div class="act-sheet-list"></div>';
  const tytul=(tr.querySelector('.rt-main, .sub b')?.innerText||'').trim().split('\n')[0];
  s.querySelector('.act-sheet-title').textContent=tytul||'Actions';
  const list=s.querySelector('.act-sheet-list');
  btns.forEach(b=>{
    const c=b.cloneNode(true);
    c._row=tr;
    /* przyciski-ikony (X, kopiowanie openera) dostaja w arkuszu podpis z title */
    if(!c.textContent.trim()&&(b.title||b.getAttribute('aria-label')))
      c.append(' '+(b.title||b.getAttribute('aria-label')));
    c.addEventListener('click',closeActSheet);
    list.appendChild(c);
  });
  document.body.append(veil,s);
  requestAnimationFrame(()=>s.classList.add('open'));
  try{navigator.vibrate&&navigator.vibrate(10)}catch(_){}
}
let _lpT=null,_lpXY=null,_lpFired=false;
addEventListener('touchstart',e=>{
  if(!matchMedia('(max-width:860px)').matches)return;
  const tr=e.target.closest&&e.target.closest('table.rtbl tr,.ticket-row');
  if(!tr||tr.classList.contains('tr-sub'))return;
  /* start na przycisku/polu = zwykla interakcja, nie long-press */
  if(e.target.closest('button,a,input,select,textarea'))return;
  _lpXY=[e.touches[0].clientX,e.touches[0].clientY];
  _lpT=setTimeout(()=>{
    _lpT=null;_lpFired=true;openActSheet(tr);
    setTimeout(()=>{_lpFired=false},700);   // gdy click w ogole nie przyjdzie
  },500);
},{passive:true});
addEventListener('touchmove',e=>{
  if(!_lpT)return;
  const dx=e.touches[0].clientX-_lpXY[0],dy=e.touches[0].clientY-_lpXY[1];
  if(dx*dx+dy*dy>100){clearTimeout(_lpT);_lpT=null}   // to przewijanie, nie przytrzymanie
},{passive:true});
addEventListener('touchend',()=>{if(_lpT){clearTimeout(_lpT);_lpT=null}});
addEventListener('touchcancel',()=>{if(_lpT){clearTimeout(_lpT);_lpT=null}});
/* po otwarciu arkusza klik konczacy przytrzymanie nie moze otworzyc wiersza */
addEventListener('click',e=>{
  if(_lpFired){_lpFired=false;e.stopPropagation();e.preventDefault()}
},true);

/* ---------------- pull-to-refresh (mobile / PWA) ----------------
   Zainstalowana PWA nie ma przycisku ani gestu odswiezania — jedyna droga do
   swiezych danych bylo przelaczenie zakladki. Pociagniecie w dol przy samej
   gorze strony przeladowuje DANE biezacego widoku (nie cala strone: pelny
   reload traci stan i na slabym zasiegu potrafi wywalic z panelu). */
(function(){
  if(!('ontouchstart' in window))return;
  let startY=0,startX=0,pull=0,armed=false,pion=false,busy=false,el=null;
  const THRESH=72;
  function ind(){
    if(el)return el;
    el=document.createElement('div');el.id='ptr';
    el.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><path d="M21 12a9 9 0 1 1-3-6.7"/><path d="M21 3v6h-6"/></svg>';
    document.body.appendChild(el);return el;
  }
  /* Gest rusza tylko, gdy przewija sie sam dokument: wewnetrzne scrolle
     (szuflada, arkusz, tabela) maja wlasna fizyke i nie moga odpalac odswiezania. */
  function wewnetrznyScroll(n){
    for(;n&&n!==document.body;n=n.parentElement){
      if(n.nodeType!==1)continue;
      const s=getComputedStyle(n);
      if((s.overflowY==='auto'||s.overflowY==='scroll')&&n.scrollHeight>n.clientHeight+1)return true;
      /* pasek przewijany w BOK (filtry, przyciski w wierszu, chipy): palec
         przesuwa go poziomo i zjeżdża przy tym w dół — to nie jest odświeżanie */
      if((s.overflowX==='auto'||s.overflowX==='scroll')&&n.scrollWidth>n.clientWidth+1)return true;
    }
    return false;
  }
  addEventListener('touchstart',e=>{
    armed=false;pull=0;
    if(busy||!ME||window.scrollY>0)return;
    if($('over').classList.contains('open')||document.getElementById('act-sheet')
       ||document.body.classList.contains('nav-open'))return;
    const a=document.activeElement;
    if(a&&/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName))return; /* klawiatura otwarta */
    if(wewnetrznyScroll(e.target))return;
    if(e.target.closest&&e.target.closest('#as-panel'))return; /* okno supportu */
    startY=e.touches[0].clientY;startX=e.touches[0].clientX;armed=true;pion=false;
  },{passive:true});
  addEventListener('touchmove',e=>{
    if(!armed||busy)return;
    pull=e.touches[0].clientY-startY;
    /* Kierunek rozstrzyga pierwszy wyraźny ruch: bardziej w bok niż w dół =
       to przesuwanie czegoś poziomo, gest odświeżania odpada do końca dotyku. */
    const dx=Math.abs(e.touches[0].clientX-startX);
    if(!pion){
      if(dx<10&&Math.abs(pull)<10)return;
      if(dx>=Math.abs(pull)*.7){armed=false;if(el){el.classList.remove('show','ready');el.style.transform=''}return}
      pion=true;
    }
    const i=ind();
    if(pull<=8){i.classList.remove('show','ready');return}
    const p=Math.min(pull,120);
    i.classList.add('show');
    i.style.transform=`translateX(-50%) translateY(${Math.round(p*0.55)}px) rotate(${Math.round(p*2)}deg)`;
    i.classList.toggle('ready',pull>THRESH);
  },{passive:true});
  async function koniec(){
    if(!armed)return;armed=false;
    const i=ind(),odpal=pull>THRESH&&!busy;
    pull=0;
    if(!odpal){i.classList.remove('show','ready');i.style.transform='';return}
    busy=true;i.classList.remove('ready');i.classList.add('show','spin');
    i.style.transform='translateX(-50%) translateY(46px)';
    /* Minimalne pol sekundy krecenia — blyskajacy na ulamek klatki wskaznik
       wyglada jak usterka, nie jak potwierdzenie. */
    const chwila=new Promise(r=>setTimeout(r,500));
    try{await Promise.all([(VIEWS[VIEW]||(()=>Promise.resolve()))(),loadInbox(),chwila])}
    catch(_){}
    busy=false;i.classList.remove('show','spin');i.style.transform='';
  }
  addEventListener('touchend',koniec,{passive:true});
  addEventListener('touchcancel',koniec,{passive:true});
})();

/* ---------------- klawiatura ekranowa vs dolny pasek ----------------
   position:fixed na iOS nie wie nic o klawiaturze: pasek "przykleja sie" nad
   nia albo zawisa w polowie ekranu. Na czas pisania pasek znika
   (body.kb-open w portal.css), wraca po zamknieciu klawiatury. */
/* Klawiatura ekranowa vs dolny pasek: position:fixed na iOS nie wie o niej nic
   i pasek zawisa nad polem edycji w połowie ekranu — na czas pisania znika
   (body.kb-open w portal.css). Stan liczymy z FAKTÓW (aktywne pole w DOM-ie +
   zwężony visualViewport), a nie z samego focusout: zamknięcie okna z polem
   odpowiedzi usuwało pole z DOM-u bez focusout i pasek znikał do przeładowania. */
function kbSprawdz(){
  const a=document.activeElement;
  const pole=!!(a&&a.isConnected&&a.matches&&
    a.matches('input:not([type=checkbox]):not([type=radio]):not([type=file]):not([type=button]),textarea,select'));
  const vv=window.visualViewport;
  const klawiatura=pole&&(!vv||vv.height<window.innerHeight-120);
  document.body.classList.toggle('kb-open',klawiatura);
}
addEventListener('focusin',()=>setTimeout(kbSprawdz,60));
addEventListener('focusout',()=>setTimeout(kbSprawdz,80));
addEventListener('click',()=>setTimeout(kbSprawdz,150),true);
if(window.visualViewport)visualViewport.addEventListener('resize',kbSprawdz);
