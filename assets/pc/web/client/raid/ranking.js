(function(){"use strict";
 var ui=RaidUI,target="__HTMLRankingMediatorObject__",term="latest",start=0,around=false,timer;
 var status=document.getElementById("status"),body=document.getElementById("rows"),mine=document.getElementById("mine");
 function read(){
  status.textContent="正在读取排名…";clearTimeout(timer);
  ui.send(target,"requestRanking","display,"+term+","+start+",50,"+(around?"showAround":"showTop"));
  timer=setTimeout(function(){status.textContent="读取尚未完成，请点击刷新重试。";},10000);
  document.getElementById("current").className=term==="latest"?"selected":"";
  document.getElementById("last").className=term==="pre"?"selected":"";
 }
 document.getElementById("current").onclick=function(){term="latest";start=0;around=false;read();};
 document.getElementById("last").onclick=function(){term="pre";start=0;around=false;read();};
 document.getElementById("around").onclick=function(){around=true;start=0;read();};
 document.getElementById("refresh").onclick=read;
 document.getElementById("previous").onclick=function(){around=false;start=Math.max(0,start-50);read();};
 document.getElementById("next").onclick=function(){around=false;start+=50;read();};
 document.getElementById("close").onclick=function(){ui.close(target);};
 ui.listen(function(data){
  if(data.ranksize!=null||data.entry==null)return;
  clearTimeout(timer);ui.clear(body);
  var caption=data.captionFileName||"",turf=data.unit==="kachi"&&/^img\/turfnew_/.test(caption),
   count=0,countryBattle=data.unit==="percent"&&(!!data.countryRanking||/battle_country/.test(caption)),battle=data.unit==="kachi"&&!turf,
   national=countryBattle||data.rankingFunc==="getRank_Score_With_Country",
   raid=!battle&&!countryBattle&&/raid/i.test(data.captionFileName||""),
   metric=turf?"战场积分":countryBattle?"胜率（%）":battle?"战绩积分":raid?"讨伐点数":"成绩",
   title=turf?"天下割据战排行":countryBattle?"合战国排名":battle?"合战个人排名":raid?"恶鬼罗刹排名":"排行榜";
  document.getElementById("title").textContent=title;
  document.getElementById("scoreLabel").textContent=metric;
  var span=data._span==="daily"?"每日":"每周";
  var turfTeam=/_east_/.test(caption)?"东军":/_west_/.test(caption)?"西军":"两军";
  document.getElementById("subtitle").textContent=turf?turfTeam+" · "+(data._span==="daily"?"日榜":"总榜"):countryBattle?"普通合战 · 各国今日胜率":
   battle?"普通合战 · 本国玩家 · "+span+"战绩积分":raid?"恶鬼罗刹 · "+(national?"国别":span)+"讨伐点数排行":"";
  document.getElementById("rankingWindow").className=national?"window national":"window";
  document.getElementById("subject").textContent=national?"国家":"角色";
  for(var i=0;i<100;i++){var value=data[String(i)];if(!value)continue;
   var row=ui.node("tr",null,value.myrank?"mine-row":"");
   row.appendChild(ui.node("td",ui.number(value.rank),"rank"));
   row.appendChild(ui.node("td",value.username||value.country||"—"));row.appendChild(ui.node("td",value.country||"—","country"));
   row.appendChild(ui.node("td",ui.number(value.score),"score"));body.appendChild(row);count++;
  }
  if(!count)ui.empty(body,4,countryBattle&&term==="pre"?"上期国家榜尚无归档":
   (term==="pre"?"上期":"本期")+"暂无"+(turf?"天下割据战":battle||countryBattle?"合战":raid?"讨伐":"排行")+"记录");
  status.textContent=(term==="pre"?"上期":"本期")+" · 共 "+ui.number(data.entry)+" 条记录";
  var m=data.myrank;mine.textContent=m&&m.myrank?(countryBattle?"本国名次  ":"我的名次  ")+ui.number(m.rank)+"    "+metric+"  "+ui.number(m.score):"尚未进入排名";
  document.getElementById("range").textContent=count?(around?"我的名次附近":String(start+1)+" — "+String(start+count)):"暂无记录";
  document.getElementById("previous").disabled=start===0;
  document.getElementById("next").disabled=count<50||start+count>=Number(data.entry);
 });read();
}());
