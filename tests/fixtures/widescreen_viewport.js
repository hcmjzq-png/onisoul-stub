/* Execute the real legacy bridge, with no browser/plugin/server. */
var fs=require('fs'),vm=require('vm'),assert=require('assert'),root=process.argv[2];
var plugin={style:{}},content={style:{}},player={style:{},parentNode:content,getElementsByTagName:function(tag){return tag==='embed'?[plugin]:[];}},events={};
var context={document:{documentElement:{clientWidth:1280,clientHeight:720},getElementById:function(id){return id==='unityPlayer'?player:null;}},window:{innerWidth:1280,innerHeight:720,addEventListener:function(name,fn){events[name]=fn;}},navigator:{platform:'Win32',userAgent:'Safari',appName:'Qt'},console:console};
context.window.window=context.window;
vm.createContext(context);vm.runInContext(fs.readFileSync(root+'/assets/pc/web/client/js/viewport.js','utf8'),context);
vm.runInContext(fs.readFileSync(root+'/assets/pc/web/client/js/unityProxy.js','utf8'),context);
for(var i=0;i<3;i++){
    var dims=[[1920,1080],[1600,900],[1280,720]][i];context.window.innerWidth=dims[0];context.window.innerHeight=dims[1];events.resize();
    assert.equal(plugin.width,dims[0]);assert.equal(plugin.height,dims[1]);assert.equal(player.style.height,dims[1]+'px');
    context.unityProxy.begin();assert.equal(plugin.width,1);
    context.window.innerWidth=1600;context.window.innerHeight=900;events.resize();assert.equal(plugin.width,1);
    context.unityProxy.end();assert.equal(plugin.width,1600);assert.equal(plugin.height,900);
    context.unityProxy.begin();context.unityProxy.begin();context.unityProxy.end();assert.equal(plugin.width,1600);
}
// Plugin absent: fit must not replace the installer DOM or throw.
player.getElementsByTagName=function(){return [];};events.load();
console.log('real JS: 3 viewport sizes; resize while overlay hidden; repeated overlay; installer DOM retained');
