/* HttpArena /tiers/: every framework entry under its tier, and an anonymous vote
   on the tier each belongs in. The page lists the entries; this reads the votes
   from api/votes when it opens and sends a visitor's there (TierVotes.cs in the
   lambda). A vote is { voter, framework, tier }, tier null to take it back. The
   voter is a random key this browser makes and keeps (localStorage ha-voter),
   so it has one vote per entry; the server keeps only a hash of it with the
   entry's name. What this browser voted is kept beside it (ha-tier-votes), read
   again on every use so that two tabs do not undo each other. */
(function(){
  "use strict";
  var page=document.querySelector('.tv-page');
  if(!page || !window.fetch || !window.crypto) return;
  var TIERS=['flagship','emerging','experimental'];
  var LABEL={flagship:'Flagship', emerging:'Emerging', experimental:'Experimental'};
  var rows=[].slice.call(page.querySelectorAll('.tv-row'));
  var sections=[].slice.call(page.querySelectorAll('.tv-sec'));
  var tools=page.querySelector('.tv-tools'), find=document.getElementById('tvFind'),
      only=document.getElementById('tvMoved'), total=document.getElementById('tvTotal');
  var counts={}, key=null, fallback={};
  // fewer votes than this say too little to call an entry one most would move
  var FEW=3;

  function load(k){ try{ return localStorage.getItem(k); }catch(e){ return null; } }
  function save(k,v){ try{ localStorage.setItem(k,v); return true; }catch(e){ return false; } }

  // where storage is blocked, the key and the votes last as long as the page
  function voter(){
    var v=load('ha-voter');
    if(v && /^[A-Za-z0-9_-]{16,64}$/.test(v)) return v;
    if(!key){
      var b=new Uint8Array(16); crypto.getRandomValues(b);
      key=[].map.call(b, function(x){ return (x+256).toString(16).slice(1); }).join('');
    }
    save('ha-voter', key);
    return key;
  }
  function mine(){
    var s=load('ha-tier-votes');
    if(s===null) return fallback;
    try{ return JSON.parse(s) || {}; }catch(e){ return {}; }
  }
  function remember(fw, tier){
    var m=mine();
    if(tier) m[fw]=tier; else delete m[fw];
    if(!save('ha-tier-votes', JSON.stringify(m))) fallback=m;
  }

  function sum(c){ return (c.flagship||0)+(c.emerging||0)+(c.experimental||0); }

  // a majority of the entry's votes, FEW or more, name another tier than the one it is in
  function moved(row){
    var c=counts[row.getAttribute('data-fw')]||{}, n=sum(c), keep=c[row.getAttribute('data-tier')]||0;
    return n>=FEW && n-keep > keep;
  }

  function render(row){
    var fw=row.getAttribute('data-fw'), now=row.getAttribute('data-tier');
    var c=counts[fw]||{}, n=sum(c), my=mine()[fw]||null;
    [].forEach.call(row.querySelectorAll('.tv-b'), function(b){
      var t=b.getAttribute('data-t');
      b.disabled=false;
      b.setAttribute('aria-pressed', my===t ? 'true' : 'false');
      b.querySelector('.tv-c').textContent=n ? String(c[t]||0) : '';
      b.title=(my===t ? 'Your vote. Pick it again to take it back.' : 'Vote ' + LABEL[t] + (t===now ? ': it is right where it is.' : '.'));
    });
    [].forEach.call(row.querySelectorAll('.tv-meter i'), function(bar, i){
      bar.style.width=n ? (100*(c[TIERS[i]]||0)/n)+'%' : '0';
    });
    row.classList.toggle('voted', n>0);
    // named when one other tier has most of the votes on its own, else split
    var tag=row.querySelector('.tv-tag'), away=moved(row), top=null;
    TIERS.forEach(function(t){ if(t!==now && (!top || (c[t]||0)>(c[top]||0))) top=t; });
    var clear=away && 2*(c[top]||0)>n;
    row.classList.toggle('moved', away);
    tag.className='tv-tag' + (away ? (clear ? ' tv-' + top : ' tv-split') : '');
    tag.textContent=away ? 'Most would move it' + (clear ? ' to ' + LABEL[top] : '') : '';
  }

  function summary(){
    var votes=0, voted=0, away=0;
    rows.forEach(function(row){
      var n=sum(counts[row.getAttribute('data-fw')]||{});
      votes+=n; if(n) voted++; if(moved(row)) away++;
    });
    total.textContent=votes
      ? votes + (votes===1 ? ' vote' : ' votes') + ' on ' + voted + (voted===1 ? ' entry' : ' entries') + '. '
        + (away ? away + (away===1 ? ' entry has' : ' entries have') + ' a majority of ' + FEW + ' votes or more for another tier.' : 'No entry has a majority of ' + FEW + ' votes or more for another tier.')
      : 'No votes yet: be the first.';
  }

  // a section's count says how many of its entries are shown while a filter is on
  function filter(){
    var q=(find.value||'').trim().toLowerCase(), m=only.checked, shown=0;
    sections.forEach(function(sec){
      var here=0, all=sec.querySelectorAll('.tv-row');
      [].forEach.call(all, function(row){
        var ok=(!q || row.getAttribute('data-find').indexOf(q)>=0) && (!m || row.classList.contains('moved'));
        row.hidden=!ok; if(ok) here++;
      });
      sec.hidden=!here; shown+=here;
      sec.querySelector('.tv-n').textContent=(q || m) ? here + ' of ' + all.length : String(all.length);
    });
    none.hidden=shown>0;
  }

  function say(row, text){
    var p=row.querySelector('.tv-msg');
    if(!p){ p=document.createElement('p'); p.className='tv-msg'; p.setAttribute('role','status'); row.appendChild(p); }
    p.textContent=text; p.hidden=!text;
  }

  var none=document.createElement('p');
  none.className='tv-note'; none.textContent='No entry matches.'; none.hidden=true;
  tools.parentNode.insertBefore(none, tools.nextSibling);
  find.addEventListener('input', filter);
  only.addEventListener('change', filter);

  page.addEventListener('click', function(e){
    var b=e.target.closest ? e.target.closest('.tv-b') : null;
    if(!b || b.disabled) return;
    var row=b.closest('.tv-row');
    if(row.classList.contains('busy')) return;
    var fw=row.getAttribute('data-fw'), t=b.getAttribute('data-t');
    var next=mine()[fw]===t ? null : t;
    row.classList.add('busy'); say(row, '');
    fetch('/api/votes', {method:'POST', headers:{'Content-Type':'application/json', 'Accept':'application/json'},
                         body:JSON.stringify({voter:voter(), framework:fw, tier:next})})
      .then(function(r){
        return r.json().catch(function(){ return {}; }).then(function(a){
          if(!r.ok) throw new Error(a.message || 'The vote did not go through (' + r.status + '). Try again.');
          return a;
        });
      })
      .then(function(a){ counts[fw]=a.votes || {}; remember(fw, a.tier || null); render(row); summary(); if(only.checked) filter(); })
      .catch(function(err){ say(row, err instanceof TypeError ? 'The site could not be reached. Try again.' : err.message); })
      .then(function(){ row.classList.remove('busy'); });
  });

  tools.hidden=false;
  fetch('/api/votes', {headers:{'Accept':'application/json'}, cache:'no-store'})
    .then(function(r){ if(!r.ok) throw new Error(); return r.json(); })
    .then(function(all){ counts=all || {}; rows.forEach(render); summary(); })
    .catch(function(){ rows.forEach(render); total.textContent='The votes could not be loaded. Reload the page to see them.'; });
})();
