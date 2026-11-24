(function(){"use strict";
 var ui=RaidUI,target="__HTMLRewardMediatorObject__",status=document.getElementById("status"),body=document.getElementById("rows"),timer;
 function read(){status.textContent="正在读取讨伐报酬…";clearTimeout(timer);ui.send(target,"request","display");timer=setTimeout(function(){status.textContent="读取尚未完成，请点击刷新重试。";},10000);}
 document.getElementById("close").onclick=function(){ui.close(target);};document.getElementById("refresh").onclick=read;
 ui.listen(function(data){
  if(data.ranksize==null)return;clearTimeout(timer);ui.clear(body);
  var current=Number(data.myrank)||0,records=[];
  for(var i=0;i<data.ranksize;i++)if(data[String(i)])records.push(data[String(i)]);
  if(data.justLow)records.sort(function(a,b){return a.low-b.low;});
  for(var n=0;n<records.length;n++){
   var item=records[n],row=ui.node("tr",null,data.justLow&&current>=item.low?"reached":""),range;
   if(data.justLow)range="累计 "+ui.number(item.low)+" 点";
   else range=item.low===item.high?"第 "+ui.number(item.low)+" 名":"第 "+ui.number(item.low)+" — "+ui.number(item.high)+" 名";
   row.appendChild(ui.node("td",range,"threshold"));var cell=ui.node("td");
   for(var j=0;j<item.listsize;j++){
    var reward=item.itemlist[String(j)];if(!reward)continue;
    var box=ui.node("div",null,"reward-item"),img=ui.node("img",null,"reward-icon"),label=ui.node("span",reward.name,"reward-name");
    img.alt="";img.src=/^assets\/item\/[0-9a-f]{8}\/[0-9a-f]{8}\.png$/.test(reward.item||"")?"../"+reward.item:"../raid/img/item-frame.png";
    img.onerror=function(){this.onerror=null;this.src="../raid/img/item-frame.png";};
    label.appendChild(ui.node("span","  ×"+ui.number(reward.amount),"amount"));box.appendChild(img);box.appendChild(label);cell.appendChild(box);
   }
   row.appendChild(cell);body.appendChild(row);
  }
  if(!records.length)ui.empty(body,2,"暂无报酬记录");
  document.getElementById("mine").textContent=data.justLow?"当前讨伐点数  "+ui.number(current):"当前名次  "+(current>0?ui.number(current):"未上榜");
  status.textContent=data.justLow?"达到目标后，请返回讨伐面板领取报酬。":"排名报酬一览";
 });read();
}());
