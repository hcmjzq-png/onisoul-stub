(function(){"use strict";
 var api=window.RaidUI={};
 api.node=function(tag,text,cls){var n=document.createElement(tag);if(text!=null)n.textContent=String(text);if(cls)n.className=cls;return n;};
 api.clear=function(node){while(node.firstChild)node.removeChild(node.firstChild);};
 api.number=function(n){return String(n==null?0:n).replace(/\B(?=(\d{3})+(?!\d))/g,",");};
 api.send=function(target,method,value){parent.sendMessage(JSON.stringify({directly:1,objectName:target,funcName:method,str:value}));};
 api.listen=function(callback){window.addEventListener("message",function(e){
  if(e.source!==parent||e.origin!==location.protocol+"//"+location.host)return;
  var data;try{data=typeof e.data==="string"?JSON.parse(e.data):e.data;}catch(ignore){return;}
  if(data&&typeof data==="object")callback(data);
 },false);};
 api.close=function(target){api.send(target,"closeFrame","");parent.closeFrame("");};
 api.empty=function(body,cols,message){var row=api.node("tr",null,"empty"),cell=api.node("td",message);cell.colSpan=cols;row.appendChild(cell);body.appendChild(row);};
}());
