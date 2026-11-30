const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.join(__dirname, '../assets/pc/web/client/raid');
function page(script) {
  function node(tag) {
    return {tag, children: [], textContent: '', appendChild(n) {this.children.push(n);},
      removeChild(n) {this.children.splice(this.children.indexOf(n), 1);},
      get firstChild() {return this.children[0] || null;}};
  }
  const nodes = {}, messages = [], handlers = {};
  const parent = {sendMessage(value) {messages.push(JSON.parse(value));}, closeFrame() {parent.closed = true;}};
  const env = {parent, location: {protocol:'http:', host:'local.test'},
    document: {createElement:node, getElementById(id) {return nodes[id] || (nodes[id] = node('div'));}},
    setTimeout() {return 1;}, clearTimeout() {},
    addEventListener(name, callback) {handlers[name] = callback;}};
  env.window = env;
  vm.createContext(env);
  for (const file of ['bridge.js', script]) vm.runInContext(fs.readFileSync(path.join(root,file),'utf8'),env,{filename:file});
  return {nodes, messages, parent, receive(data, origin='http://local.test') {handlers.message({data,source:parent,origin});}};
}
function text(n) {return String(n.textContent || '') + n.children.map(text).join('');}
{
  const p = page('ranking.js');
  assert.equal(p.messages[0].str,'display,latest,0,50,showTop');
  const data = {entry:120,myrank:{myrank:1,rank:3,score:456},_span:'daily',unit:'point',captionFileName:'img/raidBoss_daily'};
  for(let i=0;i<50;i++) data[i] = {rank:i+1,score:1000-i,username:i?'other':'<script>test</script>',country:'国',myrank:i===0};
  p.receive(data,'https://wrong.test');
  assert.equal(p.nodes.rows.children.length,0);
  p.receive(data);
  assert.equal(p.nodes.rows.children.length,50);
  assert.equal(p.nodes.rows.children[0].children[1].textContent,'<script>test</script>');
  assert.match(text(p.nodes.mine),/456/);
  assert.match(p.nodes.title.textContent,/恶鬼罗刹/);
  assert.equal(p.nodes.next.disabled,false);
  p.nodes.next.onclick();assert.equal(p.messages.at(-1).str,'display,latest,50,50,showTop');
  p.nodes.last.onclick();assert.equal(p.messages.at(-1).str,'display,pre,0,50,showTop');
  p.nodes.around.onclick();assert.equal(p.messages.at(-1).str,'display,pre,0,50,showAround');
  p.receive({entry:0});assert.equal(p.nodes.rows.children.length,1);assert.match(text(p.nodes.rows),/暂无/);
  p.receive({entry:1,rankingFunc:'getRank_Score_With_Country',0:{rank:1,score:456,country:'纪伊'}});
  assert.equal(p.nodes.rows.children[0].children[1].textContent,'纪伊');
  assert.equal(p.nodes.subject.textContent,'国家');assert.match(p.nodes.rankingWindow.className,/national/);
  p.nodes.close.onclick();assert.equal(p.messages.at(-1).funcName,'closeFrame');assert.equal(p.parent.closed,true);
}
{
  const p=page('ranking.js');
  p.receive({entry:1,unit:'kachi',_span:'weekly',myrank:{myrank:1,rank:1,score:3},
    0:{rank:1,score:3,username:'lord',country:'纪伊',myrank:1}});
  assert.equal(p.nodes.title.textContent,'合战个人排名');
  assert.match(p.nodes.subtitle.textContent,/本国玩家.*每周/);
  assert.equal(p.nodes.scoreLabel.textContent,'战绩积分');
  assert.doesNotMatch(text(p.nodes.mine)+text(p.nodes.subtitle),/讨伐|恶鬼/);
  p.receive({entry:0,unit:'kachi',_span:'daily'});
  assert.match(p.nodes.subtitle.textContent,/每日/);
  assert.match(text(p.nodes.rows),/暂无合战记录/);
  p.receive({entry:0,unit:'kachi',_span:'daily',captionFileName:'img/turfnew_field_west_daily.png'});
  assert.equal(p.nodes.title.textContent,'天下割据战排行');
  assert.equal(p.nodes.subtitle.textContent,'西军 · 日榜');
  assert.match(text(p.nodes.rows),/暂无天下割据战记录/);
  p.receive({entry:1,unit:'kachi',_span:'noSpan',captionFileName:'img/turfnew_total_both_nospan.png',
    0:{rank:1,score:5,username:'lord'}});
  assert.equal(p.nodes.subtitle.textContent,'两军 · 总榜');
  assert.equal(p.nodes.scoreLabel.textContent,'战场积分');
  assert.equal(p.nodes.rows.children[0].children[1].textContent,'lord');
  assert.equal(p.nodes.rows.children[0].children[3].textContent,'5');
  p.receive({entry:1,unit:'percent',countryRanking:1,myrank:{myrank:1,rank:1,score:'75.00'},
    0:{rank:1,score:'75.00',username:'纪伊',myrank:1}});
  assert.equal(p.nodes.title.textContent,'合战国排名');
  assert.equal(p.nodes.subject.textContent,'国家');
  assert.equal(p.nodes.scoreLabel.textContent,'胜率（%）');
  assert.match(p.nodes.subtitle.textContent,/今日胜率/);
  assert.match(text(p.nodes.mine),/75.00/);
  assert.doesNotMatch(p.nodes.subtitle.textContent,/讨伐|恶鬼/);
  p.nodes.last.onclick();
  p.receive({entry:0,unit:'percent',captionFileName:'img/battle_country_country_nospan.png'});
  assert.equal(p.nodes.title.textContent,'合战国排名');
  assert.match(text(p.nodes.rows),/尚无归档/);
}
{
  const p=page('reward.js');assert.equal(p.messages[0].funcName,'request');
  p.receive({ranksize:2,justLow:1,myrank:400,
    0:{low:5000,high:99999,listsize:1,itemlist:{0:{name:'large',amount:7,item:'https://wrong.test/icon.png'}}},
    1:{low:300,high:4999,listsize:1,itemlist:{0:{name:'<b>name</b>',amount:3,item:'assets/item/12345678/87654321.png'}}}});
  const first=p.nodes.rows.children[0];
  assert.match(p.nodes.mine.textContent,/当前点数.*400/);
  assert.doesNotMatch(p.nodes.status.textContent,/讨伐|恶鬼/); // Shared with ordinary VS.
  assert.match(text(first.children[0]),/300/);assert.match(text(first),/×3/);
  assert.equal(first.children[1].children[0].children[0].src,'../assets/item/12345678/87654321.png');
  assert.equal(p.nodes.rows.children[1].children[1].children[0].children[0].src,'../raid/img/item-frame.png');
  p.nodes.close.onclick();assert.equal(p.parent.closed,true);
}
console.log('raid web: bridge origin, paging contract, safe text, reward order/quantity, icon paths and close passed');
