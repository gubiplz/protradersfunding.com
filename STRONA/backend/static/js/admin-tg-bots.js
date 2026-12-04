/* Panel botów Telegrama (zakładka Telegram): boty, kanały, kto co może,
   lustra starych kanałów na nowe i zmiany czekające na zatwierdzenie.

   Każda zmiana konfiguracji idzie jako SZKIC (POST /api/admin/tg-panel/changes)
   i wchodzi dopiero po „Approve". Działania operacyjne — weryfikacja,
   naprawa webhooka, pominięcie kopii, przebieg teraz — działają od razu,
   bo niczego w konfiguracji nie zmieniają.

   Plik osobno od admin-panel.js: tamten ma ponad 600 KB, a ten kawałek ma
   własne API i własny stan. Funkcje mają prefiks `tgb` (`tgp` zajął edytor postów), bo wszystko tu jest
   globalne i druga deklaracja o tej samej nazwie cicho nadpisuje pierwszą. */

let _tgb=null;

/* Podzakładka widoku Telegram: overview | bots | queue (patrz VIEWS.telegram). */
function tgbZakladka(){
  const z=localStorage.getItem('admin.tg.sub');
  return ['overview','bots','queue'].includes(z)?z:'overview';
}
function tgbUstawZakladke(z){localStorage.setItem('admin.tg.sub',z);go('telegram')}

const TGB_ROLE={
  'env:main':'Payouts, Account Management, Track Record channels · admin DMs by default',
  'env:leads':'Leads chat',
  'env:free':'Free leads chat'};

function tgbBot(k){return (_tgb&&_tgb.bots.find(b=>b.key===k))||{key:k,label:k}}
function tgbKanal(k){return (_tgb&&_tgb.channels.find(c=>c.key===k))||{key:k,title:k}}
function tgbPrzelacznik(rodzaj,klucz,wl){
  /* ON/OFF jako zmiana do zatwierdzenia — jak cała reszta konfiguracji. */
  return `<button class="btn-o sm" style="min-width:58px;${wl?'':'color:var(--red);border-color:var(--red)'}"
    onclick="tgbWlacz('${jsq(rodzaj)}','${jsq(klucz)}',${wl?'false':'true'})"
    title="${wl?'On — click to propose switching it off':'Off — nothing is sent. Click to propose switching it on'}">${wl?'ON':'OFF'}</button>`;
}
function tgbNazwaBota(b){
  const u=b.username||(_tgb&&_tgb.check&&_tgb.check.bots[b.key]&&_tgb.check.bots[b.key].username);
  return u?'@'+u:b.label;
}

async function tgbZaladuj(){
  try{_tgb=await api('/api/admin/tg-panel')}catch(e){_tgb=null;throw e}
  return _tgb;
}

function tgbKomorka(m){
  if(!m)return '<span class="muted">—</span>';
  if(m.status==='administrator'||m.status==='creator'){
    const prawa=[m.can_post?'post':'',m.can_edit?'edit':'',m.can_delete?'delete':''].filter(Boolean).join(' · ');
    return `<span style="color:var(--green)">✓ admin</span><div class="muted" style="font-size:11px">${esc(prawa||'no rights')}</div>`;
  }
  if(m.status==='member')return '<span style="color:var(--amber,#c90)">member only</span>';
  if(m.status==='none')return '<span class="muted">not in channel</span>';
  return `<span style="color:var(--red)" title="${esc(m.error||'')}">error</span>`;
}

function tgbWebhook(w){
  if(!w||!w.state)return '<span class="muted">run a check</span>';
  const opis={ok:'✓ points to us',elsewhere:'points elsewhere',none:'not set',
    missing_updates:'missing: '+(w.missing||[]).join(', '),unknown:'unknown'}[w.state]||w.state;
  const kolor=w.state==='ok'?'var(--green)':'var(--red)';
  return `<span style="color:${kolor}">${esc(opis)}</span>${w.last_error?`<div class="muted" style="font-size:11px">${esc(w.last_error)}</div>`:''}`;
}

function tgbPanelHtml(d){
  if(!d)return `<div class="sec-card" style="margin-bottom:16px"><h3>Bots &amp; channels</h3>
    <div class="muted">Could not load the bot panel.</div></div>`;
  const spr=d.check||{bots:{},matrix:{},channels:{}};
  const czeka=d.changes.filter(z=>z.status==='pending');
  const historia=d.changes.filter(z=>z.status!=='pending');
  const opcjeBotow=(wyb,pusty)=>`<option value="">${esc(pusty)}</option>`+d.bots.map(b=>
    `<option value="${esc(b.key)}" ${b.key===wyb?'selected':''}>${esc(tgbNazwaBota(b))}${b.source==='env'?' ('+esc(b.env)+')':''}</option>`).join('');
  const opcjeKanalow=wyb=>d.channels.map(c=>
    `<option value="${esc(c.key)}" ${c.key===wyb?'selected':''}>${esc(c.title)} · ${esc(c.chat)}</option>`).join('');

  const zmiany=czeka.length?`<div class="warn-box" style="margin:0 0 14px;display:block">
      <b>${czeka.length===1?'1 change waits':czeka.length+' changes wait'} for approval</b> — nothing below changes until you approve.
      <table class="tbl" style="margin-top:8px"><tbody>${czeka.map(z=>`<tr>
        <td>${esc(z.summary)}</td><td class="muted">${esc(z.by)} · ${dstr(z.at)}</td>
        <td style="white-space:nowrap;text-align:right">
          <button class="btn-p sm" onclick="tgbRozstrzygnij('${jsq(z.id)}','approve')">Approve</button>
          <button class="btn-o sm" onclick="tgbRozstrzygnij('${jsq(z.id)}','reject')">Reject</button></td></tr>`).join('')}
      </tbody></table></div>`:'';

  const boty=`<table class="tbl"><thead><tr><th>Bot</th><th>Where from</th><th>Does</th><th>Webhook</th><th></th></tr></thead><tbody>
    ${d.bots.map(b=>{
      const role=[TGB_ROLE[b.key]||'',d.leads_backup===b.key?'backup for leads':'',
                  d.dm_bot===b.key?'admin DMs':''].filter(Boolean).join(' · ')||'<span class="muted">mirrors only</span>';
      const sb=spr.bots[b.key]||{};
      const wl=!(d.off_bots||[]).includes(b.key);
      return `<tr style="${wl?'':'opacity:.55'}"><td>${tgbPrzelacznik('bot',b.key,wl)} <b>${esc(tgbNazwaBota(b))}</b>${sb.error?`<div style="color:var(--red);font-size:12px">${esc(sb.error)}</div>`:''}
          ${b.token_ok?'':'<div style="color:var(--red);font-size:12px">token unreadable — add the bot again</div>'}</td>
        <td>${b.source==='env'?`<span class="mono">${esc(b.env)}</span><div class="muted" style="font-size:11px">change in Vercel</div>`
            :`panel<div class="muted" style="font-size:11px">${esc(b.added_by||'')} ${b.added_at?dstr(b.added_at):''}</div>`}</td>
        <td style="max-width:260px">${role}</td>
        <td>${tgbWebhook(sb.webhook)}</td>
        <td style="white-space:nowrap;text-align:right">
          <button class="btn-o sm" onclick="tgbNaprawWebhook('${jsq(b.key)}')" title="Point this bot's webhook at us, with every update type the panel needs">Fix webhook</button>
          ${b.source==='panel'?`<button class="btn-o sm" onclick="tgbUsunBota('${jsq(b.key)}')">Remove</button>`:''}</td></tr>`}).join('')}
    </tbody></table>
    <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap;align-items:center">
      <input id="tgb-token" class="inp" type="password" autocomplete="off" placeholder="Bot token from @BotFather (123456:AA…)" style="min-width:320px">
      <button class="btn-p sm" onclick="tgbDodajBota()">Add bot</button>
      <span class="muted" style="font-size:12px">The token is checked with Telegram, stored encrypted and never shown again.</span>
    </div>`;

  const macierz=`<div class="tbl-wrap"><table class="tbl"><thead><tr><th>Channel</th>
      ${d.bots.map(b=>`<th>${esc(tgbNazwaBota(b))}</th>`).join('')}<th></th></tr></thead><tbody>
    ${d.channels.map(c=>{
      const info=spr.channels[c.key]||{};
      const wl=!(d.off_channels||[]).includes(c.key);
      return `<tr style="${wl?'':'opacity:.55'}"><td>${tgbPrzelacznik('channel',c.key,wl)} <b>${esc(c.title)}</b><div class="muted mono" style="font-size:11px">${esc(c.chat)}${info.title&&info.title!==c.title?' · '+esc(info.title):''}</div>
          ${c.source==='env'?`<div class="muted" style="font-size:11px">${esc(c.env)}</div>`:''}</td>
        ${d.bots.map(b=>`<td>${tgbKomorka(spr.matrix[b.key+'|'+c.key])}</td>`).join('')}
        <td style="text-align:right;white-space:nowrap"><button class="btn-o sm" onclick="tgbZrobMnieAdminem('${jsq(c.key)}')" title="A bot with the “Add new admins” right promotes your linked Telegram account">Make me admin</button>
          ${c.source==='panel'?`<button class="btn-o sm" onclick="tgbUsunKanal('${jsq(c.key)}')">Remove</button>`:''}</td></tr>`}).join('')}
    </tbody></table></div>
    <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap;align-items:center">
      <input id="tgb-kanal" class="inp" placeholder="@channel, -100… or a link to any post (t.me/c/…/…)" style="min-width:320px">
      <input id="tgb-kanal-t" class="inp" placeholder="Name (optional)" style="width:170px">
      <button class="btn-p sm" onclick="tgbDodajKanal()">Add channel</button>
    </div>
    <div class="muted" style="font-size:12px;margin-top:6px">Invite links (t.me/+…) do not reveal the chat id —
      right-click any post in the channel → Copy link. A bot must be an admin to be seen.</div>
    <div style="display:flex;gap:8px;margin-top:14px;flex-wrap:wrap;align-items:center">
      <select id="tgb-awans-k" class="inp" style="min-width:220px">${opcjeKanalow('env:mgmt')}</select>
      <input id="tgb-awans-u" class="inp" placeholder="@username or numeric Telegram ID" style="min-width:240px">
      <button class="btn-p sm" onclick="tgbAwansuj()">Add as admin</button>
    </div>
    <div class="muted" style="font-size:12px;margin-top:6px">Telegram lets a bot promote only people already in the channel, and look up an @username only
      if that person linked their Telegram in this panel — otherwise paste their numeric ID (from @userinfobot).
      Not in the channel yet? You get a one-time invite to send them; click “Add as admin” again after they join.</div>`;

  const role=`<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px">
    <label>Backup bot for leads<div class="muted" style="font-size:12px;margin:2px 0 6px">Sends the card, the reminders and the edits when the leads bot is refused.</div>
      <select id="tgb-zapas" class="inp">${opcjeBotow(d.leads_backup,'No backup')}</select></label>
    <label>Bot for admin DMs<div class="muted" style="font-size:12px;margin:2px 0 6px">Sign-in codes and alerts. An admin who has not pressed Start there gets them from the main bot.</div>
      <select id="tgb-dm" class="inp">${opcjeBotow(d.dm_bot,'Main bot (TELEGRAM_BOT_TOKEN)')}</select></label>
    </div>
    <div style="margin-top:10px"><button class="btn-o sm" onclick="tgbRole()">Propose roles</button></div>`;

  /* Lustro = te same posty na starym i nowym kanale. Formularz pyta tylko
     o to, co admin wie: który kanał na który i czy odbudować historię.
     Bota dobiera panel (ten, który ma dostęp do obu kanałów), koniec
     historii czyta z publicznego archiwum; reszta siedzi w „Advanced". */
  const lustra=`${d.mirrors.length?`<table class="tbl"><thead><tr><th>Old → new channel</th><th>New posts</th><th>Old posts (history)</th><th>Copies with</th><th></th></tr></thead><tbody>
    ${d.mirrors.map(m=>{
      const koniec=m.backlog_to||0;
      const hist=!koniec?'<span class="muted">not copied</span>'
        :m.backlog_done?`<span style="color:var(--green)">✓ done</span>`
        :`${Math.max(0,m.next_id-1)} of ${koniec} · ${m.per_day}/day${m.last_at?`<div class="muted" style="font-size:11px">last ${dstr(m.last_at)}</div>`:''}`;
      const blad=m.error||(m.access&&!m.access.length?m.access_error:'');
      const zywe=!m.live?'<span class="muted">off</span>'
        :koniec&&!m.backlog_done?'<span class="muted">after the history</span>'
        :`<span style="color:var(--green)">✓ same time</span>${m.queued?` · ${m.queued} waiting`:''}`;
      return `<tr><td><b>${esc(tgbKanal(m.source).title)}</b> → <b>${esc(tgbKanal(m.target).title)}</b>
          ${m.active?'':' <span class="chip">paused</span>'}
          ${blad?`<div style="color:var(--red);font-size:12px;margin-top:3px">${esc(blad)}</div>`:''}</td>
        <td>${zywe}</td>
        <td>${hist}</td>
        <td style="font-size:12px">${m.access&&m.access.length?esc(tgbNazwaBota(tgbBot(m.access[0])))
            :m.bots.length?m.bots.map(k=>esc(tgbNazwaBota(tgbBot(k)))).join(' → '):'<span class="muted">automatic</span>'}</td>
        <td style="white-space:nowrap;text-align:right">
          <button class="btn-o sm" onclick="tgbPrzelaczLustro('${jsq(m.id)}')">${m.active?'Pause':'Resume'}</button>
          <button class="btn-o sm" onclick="tgbEdytujLustro('${jsq(m.id)}')">Edit</button>
          <button class="btn-o sm" onclick="tgbUsunLustro('${jsq(m.id)}')">Remove</button></td></tr>`}).join('')}
    </tbody></table>`:'<div class="muted">No mirrors yet.</div>'}
    <div id="tgb-lustro" style="margin-top:12px;border-top:1px solid var(--line);padding-top:12px">
      <input type="hidden" id="tgb-m-id">
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end">
        <label style="flex:1;min-width:220px">Old channel<select id="tgb-m-src" class="inp">${opcjeKanalow('')}</select></label>
        <span style="padding-bottom:10px">→</span>
        <label style="flex:1;min-width:220px">New channel<select id="tgb-m-dst" class="inp">${opcjeKanalow('')}</select></label>
      </div>
      <label style="display:flex;gap:6px;align-items:center;margin-top:10px"><input id="tgb-m-hist" type="checkbox" checked>
        Also copy the old posts, <input id="tgb-m-pd" class="inp" type="number" min="1" max="96" value="4" style="width:64px"> a day</label>
      <details style="margin-top:8px"><summary class="muted" style="font-size:12.5px">Advanced</summary>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px;margin-top:8px">
          <label>Old posts only between (UTC)<span style="display:flex;gap:6px"><input id="tgb-m-hf" class="inp" type="number" min="0" max="23" value="8">
            <input id="tgb-m-ht" class="inp" type="number" min="1" max="24" value="22"></span></label>
          <label>From post #<input id="tgb-m-od" class="inp" type="number" min="1" value="1"></label>
          <label>To post # <span class="muted" style="font-size:11px">(0 = latest)</span><input id="tgb-m-do" class="inp" type="number" min="0" value="0"></label>
          <label>Copy with<select id="tgb-m-b1" class="inp">${opcjeBotow('','Automatic')}</select></label>
          <label>Then<select id="tgb-m-b2" class="inp">${opcjeBotow('','—')}</select></label>
        </div>
        <label style="display:flex;gap:6px;align-items:center;margin-top:8px"><input id="tgb-m-live" type="checkbox" checked>
          Send new posts and edits to the new channel at the same time</label>
      </details>
      <div style="display:flex;gap:8px;margin-top:10px">
        <button class="btn-p sm" onclick="tgbZapiszLustro()">Propose</button>
        <button class="btn-o sm" onclick="tgbWyczyscLustro()">Clear</button>
      </div>
      <div class="muted" style="font-size:12px;margin-top:6px">Every post that goes out on the old channel goes out on the new one
        at the same time — payouts, Account Management posts, Track Record posters and their edits. The copying bot
        must be an <b>admin of both</b> channels; the panel picks one that is.</div>
    </div>`;

  const kopie=d.copies.length?`<details style="margin-top:14px"><summary>Recent copies (${d.copies.length})</summary>
    <table class="tbl" style="margin-top:8px"><thead><tr><th>When</th><th>Kind</th><th>Post</th><th>Status</th><th>Bot</th><th></th></tr></thead><tbody>
    ${d.copies.map(c=>`<tr><td>${c.at?dstr(c.at):''}</td><td>${esc(c.kind)}</td>
      <td>#${c.source_msg}${c.target_msg?' → #'+c.target_msg:''}</td>
      <td>${esc(c.status)}${c.error?`<div class="muted" style="font-size:11px">${esc(c.error)}</div>`:''}</td>
      <td>${c.bot?esc(tgbNazwaBota(tgbBot(c.bot))):''}</td>
      <td>${c.status==='queued'?`<button class="btn-o sm" onclick="tgbPomin(${c.id})">Skip</button>`:''}</td></tr>`).join('')}
    </tbody></table></details>`:'';

  const hist=historia.length?`<details style="margin-top:10px"><summary>History of changes (${historia.length})</summary>
    <table class="tbl" style="margin-top:8px"><tbody>${historia.map(z=>`<tr>
      <td>${esc(z.summary)}${z.note?`<div class="muted" style="font-size:11px">${esc(z.note)}</div>`:''}</td>
      <td><span class="status ${z.status==='approved'?'funded':z.status==='failed'?'failed':'pending'}"><span class="dot"></span>${esc(z.status)}</span></td>
      <td class="muted" style="font-size:12px">proposed ${esc(z.by)} ${dstr(z.at)}${z.decided_by?`<br>${esc(z.status)} by ${esc(z.decided_by)} ${dstr(z.decided_at)}`:''}</td></tr>`).join('')}
    </tbody></table></details>`:'';

  return `<div class="sec-card" style="margin-bottom:16px">
    <h3>Bots &amp; channels
      <button class="btn-o sm" style="float:right" onclick="tgbSprawdz()">Run check</button></h3>
    <div class="muted" style="font-size:12.5px;margin-bottom:12px">Who can do what, checked live with Telegram
      ${spr.at?`— last check ${dstr(spr.at)}`:'— <b>no check yet</b>, press Run check'}.
      Changes wait as drafts until someone approves them.</div>
    ${zmiany}
    <h4 style="margin:6px 0 8px">Bots</h4>${boty}
    <h4 style="margin:18px 0 8px">Channels — who can do what</h4>${macierz}
    <h4 style="margin:18px 0 8px">Roles</h4>${role}
    <h4 style="margin:18px 0 8px">Same posts on the new channel
      <button class="btn-o sm" style="float:right" onclick="tgbTeraz()" title="One run now — the rhythm still applies">Run now</button></h4>${lustra}
    ${kopie}${hist}
  </div>`;
}

async function tgbZaproponuj(action,data,okMsg){
  try{
    await api('/api/admin/tg-panel/changes',{method:'POST',body:JSON.stringify({action,data})});
    toast(okMsg||'Proposed — approve it at the top of the panel.');
    go('telegram');
  }catch(e){toast(e.message,'err')}
}
async function tgbRozstrzygnij(id,decyzja){
  try{
    const z=await api(`/api/admin/tg-panel/changes/${encodeURIComponent(id)}/${decyzja}`,{method:'POST'});
    toast(z.status==='failed'?'Not applied — '+(z.note||''):(decyzja==='approve'?'Applied.':'Rejected.')+(z.note?' '+z.note:''),
          z.status==='failed'?'err':'ok');
    go('telegram');
  }catch(e){toast(e.message,'err')}
}
async function tgbSprawdz(){
  toast('Checking every bot in every channel…');
  try{await api('/api/admin/tg-panel/check',{method:'POST',timeoutMs:60000});go('telegram')}
  catch(e){toast('Check failed — '+e.message,'err')}
}
/* Prawa admina kanału dla zalogowanego admina, nadane przez bota, który je ma.
   Telegram nie pozwala botowi DODAĆ człowieka do kanału — kto nie jest członkiem,
   dostaje jednorazowy link, dołącza i klika jeszcze raz. */
async function tgbZrobMnieAdminem(k){
  const c=tgbKanal(k);
  try{
    const r=await api(`/api/admin/tg-panel/channels/${encodeURIComponent(k)}/make-me-admin`,{method:'POST',timeoutMs:60000});
    if(r.status==='promoted')toast(`You are now an admin of ${c.title} (via @${r.bot}).`);
    else if(r.status==='already')toast(`You already are an admin of ${c.title}.`);
    else if(r.status==='join_first'){
      if(await askConfirm({title:'Join the channel first',
        body:`Telegram lets a bot promote only members of ${esc(c.title)}. Join with this one-time invite, then click “Make me admin” again.`,
        ok:'Open invite'}))window.open(r.invite_link,'_blank','noopener');
    }
  }catch(e){toast('Not promoted — '+e.message,'err')}
}
async function tgbAwansuj(){
  const k=$('tgb-awans-k').value, u=($('tgb-awans-u').value||'').trim(), c=tgbKanal(k);
  if(!u){toast('Type an @username or a Telegram ID first.','err');return}
  if(!await askConfirm({title:`Make ${esc(u)} an admin of ${esc(c.title)}?`,
    body:'They get the same rights as the bot that promotes them — including adding other admins.',ok:'Add as admin'}))return;
  try{
    const r=await api(`/api/admin/tg-panel/channels/${encodeURIComponent(k)}/promote`,{method:'POST',body:JSON.stringify({user:u}),timeoutMs:60000});
    if(r.status==='promoted')toast(`${u} is now an admin of ${c.title} (via @${r.bot}).`);
    else if(r.status==='already')toast(`${u} already is an admin of ${c.title}.`);
    else if(r.status==='join_first'){
      try{await navigator.clipboard.writeText(r.invite_link)}catch(_){}
      await askConfirm({title:`${esc(u)} is not in ${esc(c.title)} yet`,
        body:`Send them this one-time invite (copied): <b class="mono">${esc(r.invite_link)}</b><br>After they join, click “Add as admin” again.`,ok:'OK'});
    }
  }catch(e){toast('Not promoted — '+e.message,'err')}
}
async function tgbNaprawWebhook(k){
  if(!await askConfirm({title:'Point this webhook at us?',
    body:`${esc(tgbNazwaBota(tgbBot(k)))} will send its updates to this panel, with every update type the panel needs. If it served another service, that service stops getting them.`,
    ok:'Fix webhook'}))return;
  try{await api(`/api/admin/tg-panel/bots/${encodeURIComponent(k)}/webhook`,{method:'POST'});toast('Webhook set.');go('telegram')}
  catch(e){toast('Not set — '+e.message,'err')}
}
function tgbDodajBota(){
  const t=($('tgb-token').value||'').trim();
  if(!t){toast('Paste the token first.','err');return}
  tgbZaproponuj('add_bot',{token:t});
}
async function tgbUsunBota(k){
  if(!await askConfirm({title:'Remove this bot?',body:'Proposes removal: after approval its webhook is deleted and mirrors stop using it.',ok:'Propose',danger:true}))return;
  tgbZaproponuj('remove_bot',{key:k});
}
function tgbDodajKanal(){
  const c=($('tgb-kanal').value||'').trim();
  if(!c){toast('Paste the channel first.','err');return}
  tgbZaproponuj('add_channel',{chat:c,title:($('tgb-kanal-t').value||'').trim()});
}
function tgbWlacz(rodzaj,klucz,wl){
  tgbZaproponuj(rodzaj==='bot'?'set_bot_on':'set_channel_on',{key:klucz,on:wl},
    wl?'Switching on proposed — approve it at the top.':'Switching off proposed — approve it at the top. Until then it keeps sending.');
}
function tgbUsunKanal(k){tgbZaproponuj('remove_channel',{key:k})}
function tgbRole(){
  const zapas=$('tgb-zapas').value,dm=$('tgb-dm').value;
  if(zapas!==(_tgb.leads_backup||''))tgbZaproponuj('set_leads_backup',{bot:zapas});
  if(dm!==(_tgb.dm_bot||''))tgbZaproponuj('set_dm_bot',{bot:dm});
  if(zapas===(_tgb.leads_backup||'')&&dm===(_tgb.dm_bot||''))toast('Nothing changed.');
}
function tgbDaneLustra(){
  const bots=[$('tgb-m-b1').value,$('tgb-m-b2').value].filter(Boolean);
  return {id:$('tgb-m-id').value||'',source:$('tgb-m-src').value,target:$('tgb-m-dst').value,
    bots,history:$('tgb-m-hist').checked,
    per_day:+$('tgb-m-pd').value,hour_from:+$('tgb-m-hf').value,hour_to:+$('tgb-m-ht').value,
    backlog_from:+$('tgb-m-od').value,backlog_to:+$('tgb-m-do').value,
    live:$('tgb-m-live').checked,active:true};
}
function tgbZapiszLustro(){
  if($('tgb-m-src').value===$('tgb-m-dst').value){toast('Pick two different channels.','err');return}
  tgbZaproponuj('set_mirror',tgbDaneLustra());
}
function tgbWyczyscLustro(){
  $('tgb-m-id').value='';$('tgb-m-od').value=1;$('tgb-m-do').value=0;
  $('tgb-m-b1').value='';$('tgb-m-b2').value='';$('tgb-m-hist').checked=true;$('tgb-m-live').checked=true;
}
function tgbEdytujLustro(id){
  const m=_tgb.mirrors.find(x=>x.id===id);if(!m)return;
  $('tgb-m-id').value=m.id;$('tgb-m-src').value=m.source;$('tgb-m-dst').value=m.target;
  $('tgb-m-b1').value=m.bots[0]||'';$('tgb-m-b2').value=m.bots[1]||'';
  $('tgb-m-pd').value=m.per_day;$('tgb-m-hf').value=m.hour_from;$('tgb-m-ht').value=m.hour_to;
  $('tgb-m-od').value=m.backlog_from;$('tgb-m-do').value=m.backlog_to;$('tgb-m-live').checked=!!m.live;
  $('tgb-m-hist').checked=!!m.backlog_to;
  $('tgb-lustro').scrollIntoView({behavior:'smooth',block:'center'});
}
function tgbPrzelaczLustro(id){
  const m=_tgb.mirrors.find(x=>x.id===id);if(!m)return;
  tgbZaproponuj('set_mirror',{...m,active:!m.active},m.active?'Pause proposed — approve it to stop the copies.':'Resume proposed.');
}
async function tgbUsunLustro(id){
  if(!await askConfirm({title:'Remove this mirror?',body:'Copies already on the new channel stay. Waiting copies are dropped.',ok:'Propose',danger:true}))return;
  tgbZaproponuj('remove_mirror',{id});
}
async function tgbPomin(id){
  try{await api(`/api/admin/tg-panel/copies/${id}/skip`,{method:'POST'});go('telegram')}
  catch(e){toast(e.message,'err')}
}
async function tgbTeraz(){
  try{const r=await api('/api/admin/tg-panel/tick',{method:'POST',timeoutMs:60000});
    toast(r.locked?'Another run is in progress — try in a minute.':`Copied ${r.sent||0}, edited ${r.edited||0}.`);go('telegram')}
  catch(e){toast(e.message,'err')}
}
