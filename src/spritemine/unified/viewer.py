"""The single static page of the unified library. It reads catalog.js (written beside it), so it opens from file://."""

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>SpriteMine - SMB3 library</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root{color-scheme:dark;--bg:#14161a;--panel:#1d2026;--line:#2e333c;--fg:#e6e8ec;--dim:#9aa3b2;--acc:#6cb2ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px system-ui,Segoe UI,sans-serif}
header{position:sticky;top:0;z-index:5;background:var(--panel);border-bottom:1px solid var(--line);padding:10px 16px}
h1{font-size:16px;margin:0 0 8px}nav{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px}
button,select,input{font:inherit;color:var(--fg);background:#262a32;border:1px solid var(--line);border-radius:5px;padding:5px 9px}
button{cursor:pointer}button.on{background:var(--acc);color:#04121f;border-color:var(--acc)}
input[type=search]{min-width:260px}.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.dim{color:var(--dim)}main{padding:14px 16px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:10px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:8px;cursor:pointer;min-height:60px}
.card:hover{border-color:var(--acc)}.thumb{height:130px;display:flex;align-items:center;justify-content:center;
background:repeating-conic-gradient(#20242b 0 25%,#191c22 0 50%) 0 0/16px 16px;border-radius:4px;margin-bottom:6px;overflow:hidden}
.thumb img{max-width:100%;max-height:100%;image-rendering:pixelated}.nm{font-weight:600;word-break:break-word}
.tag{display:inline-block;font-size:11px;padding:1px 6px;border-radius:9px;border:1px solid var(--line);margin-right:4px}
.l-raw{color:#8fd694}.l-decoded{color:#6cb2ff}.l-captured{color:#f2c46d}.l-rendered{color:#c39bff}.l-composed{color:#ff9a8b}
dialog{background:var(--panel);color:var(--fg);border:1px solid var(--line);border-radius:8px;max-width:min(1100px,95vw);width:95vw;max-height:92vh}
dialog img{max-width:100%;image-rendering:pixelated;background:#222;margin:4px 0}pre{background:#101216;padding:8px;overflow:auto;max-height:260px;border-radius:4px}
table{border-collapse:collapse}td,th{padding:4px 10px;border-bottom:1px solid var(--line);text-align:left}
</style></head><body>
<header><h1>SpriteMine - Super Mario Bros. 3 (US PRG1) asset library <span id="rom" class="dim"></span></h1>
<nav id="tabs"></nav>
<div class="row" id="filters"><input id="q" type="search" placeholder="Search names, tags, ids, notes">
<span id="labels"></span><select id="kind"><option value="">all kinds</option></select><span id="count" class="dim"></span></div></header>
<main id="main"></main>
<dialog id="dlg"><div class="row"><b id="dt"></b><span style="flex:1"></span><button onclick="dlg.close()">Close</button></div><div id="db"></div></dialog>
<script src="catalog.js"></script>
<script>
const D=window.SM,C=D.catalog,E=C.entries,$=id=>document.getElementById(id);
const SEC=[...C.sections,"coverage"];let sec=C.sections.find(s=>E.some(e=>e.section===s))||"coverage",labels=new Set(),shown=200;
$("rom").textContent="ROM sha256 "+C.rom_sha256.slice(0,12)+" - "+E.length+" entries";
const esc=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const isImg=p=>/\.(png|gif|apng|jpg)$/i.test(p),isWav=p=>/\.wav$/i.test(p);
function setup(){
 $("tabs").innerHTML=SEC.map(s=>`<button data-s="${s}" class="${s===sec?"on":""}">${s} ${s==="coverage"?"":"("+E.filter(e=>e.section===s).length+")"}</button>`).join("");
 $("tabs").onclick=ev=>{if(ev.target.dataset.s){sec=ev.target.dataset.s;shown=200;setup();render()}};
 $("labels").innerHTML=C.labels.map(l=>`<button data-l="${l}" class="${labels.has(l)?"on":""}">${l}</button>`).join(" ");
 $("labels").onclick=ev=>{const l=ev.target.dataset.l;if(l){labels.has(l)?labels.delete(l):labels.add(l);shown=200;setup();render()}};
 const kinds=[...new Set(E.filter(e=>e.section===sec).map(e=>e.kind))].sort();const k=$("kind"),cur=k.value;
 k.innerHTML='<option value="">all kinds</option>'+kinds.map(x=>`<option>${x}</option>`).join("");k.value=kinds.includes(cur)?cur:"";
 $("filters").style.display=sec==="coverage"?"none":"";
}
$("q").oninput=()=>{shown=200;render()};$("kind").onchange=()=>{shown=200;render()};
function match(e){
 if(e.section!==sec)return false;if(labels.size&&!labels.has(e.label))return false;
 const k=$("kind").value;if(k&&e.kind!==k)return false;
 const t=$("q").value.toLowerCase().split(/\s+/).filter(Boolean);if(!t.length)return true;
 const hay=(e.id+" "+e.name+" "+e.kind+" "+e.label+" "+e.tags.join(" ")+" "+JSON.stringify(e.meta)).toLowerCase();return t.every(w=>hay.includes(w));
}
function thumb(e){
 const im=e.files.find(f=>isImg(f.path)&&!/\.gif$/i.test(f.path))||e.files.find(f=>isImg(f.path));
 if(im)return `<div class="thumb"><img loading="lazy" src="${esc(im.path)}"></div>`;
 if(e.files.some(f=>isWav(f.path)))return `<div class="thumb"><span class="dim">audio</span></div>`;
 return `<div class="thumb"><span class="dim">${esc(e.kind)}</span></div>`;
}
function render(){
 const m=$("main");if(sec==="coverage"){m.innerHTML=coverage();$("count").textContent="";return}
 const hits=E.filter(match);$("count").textContent=hits.length+" shown of "+E.filter(e=>e.section===sec).length;
 m.innerHTML=`<div class="grid">`+hits.slice(0,shown).map(e=>`<div class="card" data-i="${esc(e.id)}">${thumb(e)}<div class="nm">${esc(e.name)}</div>
 <span class="tag l-${e.label}">${e.label}</span><span class="tag">${esc(e.kind)}</span></div>`).join("")+`</div>`+
 (hits.length>shown?`<p><button id="more">Show more (${hits.length-shown} left)</button></p>`:"");
 if($("more"))$("more").onclick=()=>{shown+=400;render()};
}
$("main").onclick=ev=>{const c=ev.target.closest(".card");if(c)open(c.dataset.i)};
function loopFor(e){if(!e.loop)return null;const[k,...r]=e.loop.split(":"),n=r.join(":");return k==="audio"?D.loops.audio.assets[n]:D.loops.panoramas[n]}
function open(id){
 const e=E.find(x=>x.id===id);$("dt").textContent=e.name;const lp=loopFor(e);let h=`<p><span class="tag l-${e.label}">${e.label}</span><span class="tag">${esc(e.kind)}</span> <span class="dim">${esc(e.id)}</span></p>`;
 for(const f of e.files){
  if(isImg(f.path))h+=`<div><img src="${esc(f.path)}"><div class="dim">${esc(f.path)}</div></div>`;
  else if(isWav(f.path))h+=`<div><audio id="au" controls src="${esc(f.path)}"></audio> <span class="dim">${esc(f.path)}</span></div>`;
  else h+=`<div><a href="${esc(f.path)}">${esc(f.path)}</a></div>`;}
 if(lp&&e.section==="audio"){const l=lp.loop,r=D.loops.audio.sample_rate||48000;
  h+=`<p>Loop settings (loops.json): enabled=${l.enabled}, start ${l.start_sample}, end ${l.end_sample??"end of file"}, source ${esc(l.source)}. <label><input type="checkbox" id="lp" ${l.enabled?"checked":""}> loop in this page</label></p>`;}
 else if(lp)h+=`<p>Loop settings for this panorama are in loops.json (panoramas/${esc(e.loop.split(":")[1])}): ${Object.keys(lp.entries||{}).length} per-object entries, ${lp.loop_frames} loop frames.</p>`;
 h+=`<h4>Provenance</h4><pre>${esc(JSON.stringify(e.provenance,null,1))}</pre><h4>Details</h4><pre>${esc(JSON.stringify(e.meta,null,1))}</pre>`;
 h+=`<div class="dim">${e.files.map(f=>esc(f.path)+" sha256 "+f.sha256.slice(0,16)+" ("+f.bytes+" bytes)").join("<br>")}</div>`;
 $("db").innerHTML=h;$("dlg").showModal();
 const a=$("au");if(a&&lp){const r=D.loops.audio.sample_rate||48000,l=lp.loop;
  a.ontimeupdate=()=>{if($("lp").checked&&l.end_sample&&a.currentTime>=l.end_sample/r)a.currentTime=l.start_sample/r};
  a.onended=()=>{if($("lp").checked){a.currentTime=l.start_sample/r;a.play()}}}
}
function coverage(){
 const R=D.report,rows=C.sections.map(s=>`<tr><td>${s}</td>`+C.labels.map(l=>`<td>${E.filter(e=>e.section===s&&e.label===l).length}</td>`).join("")+`<td>${E.filter(e=>e.section===s).length}</td></tr>`).join("");
 let h=`<h3>Entries by section and evidence label</h3><table><tr><th>section</th>${C.labels.map(l=>`<th class="l-${l}">${l}</th>`).join("")}<th>total</th></tr>${rows}</table>
 <p class="dim">${esc(R.coverage_note)}</p><h3>Sources assembled</h3><table><tr><th>stage</th><th>summary</th></tr>`;
 for(const s of R.sources)h+=`<tr><td>${esc(s.stage)}</td><td><code>${esc(JSON.stringify(s))}</code></td></tr>`;
 h+=`</table><h3>Labels</h3><p>raw: bytes from the ROM. decoded: a decoder checked against the ROM. captured: observed in an emulator run or produced by the game's own code on the project's 6502 core. rendered: drawn from decoded or captured data with a stated palette. composed: authored on top of game data (for example panorama loops).</p>`;
 if(R.missing&&R.missing.length)h+=`<h3>Not in this build</h3><ul>${R.missing.map(m=>`<li>${esc(m)}</li>`).join("")}</ul>`;
 return h;
}
setup();render();
</script></body></html>
"""
