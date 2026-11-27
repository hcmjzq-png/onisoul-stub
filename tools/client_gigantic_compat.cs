using System;
using System.Collections;
using System.Reflection;
using UnityEngine;

// COMPAT while the original giant scene is not restored. The town event icon is the original
// PoliticEventGiganticRaidBossButton; its schedule is polled through normal RPC.
public class OniGiganticCompat : MonoBehaviour
{
    private static OniGiganticCompat instance;
    private static string eventId;
    private static string battleOperation;
    private string iconVersion = "", status = "", message = "", pendingApi;
    private string scheduleLabel = "";
    private Hashtable info, result, ranks;
    private bool visible, busy, polling, heldInput, previousInput;
    private float nextPoll;
    private Component input;
    private FieldInfo inputField;
    private Rect window = new Rect(280,110,730,500);
    private static Type T(string name)
    {
        foreach(Assembly assembly in AppDomain.CurrentDomain.GetAssemblies())
        { Type found=assembly.GetType(name,false);if(found!=null)return found; }
        throw new TypeLoadException(name);
    }
    private static object Singleton(string name)
    {
        Type type = T("Singleton`1").MakeGenericType(T(name));
        return type.GetProperty("Instance",BindingFlags.Static|BindingFlags.Public).GetValue(null,null);
    }
    private static bool Allowed()
    {
        Type web=T("WebApiClient");object client=UnityEngine.Object.FindObjectOfType(web);
        return client!=null && !String.IsNullOrEmpty(Convert.ToString(web.GetProperty("Token").GetValue(client,null)));
    }
    public static void Install()
    {
        if(instance!=null)return;
        GameObject root=new GameObject("OniGiganticCompat");DontDestroyOnLoad(root);
        instance=(OniGiganticCompat)root.AddComponent(typeof(OniGiganticCompat));
    }
    private static Component Changer() { return UnityEngine.Object.FindObjectOfType(T("StreamingSceneChanger")) as Component; }
    private static void ChangeScene(string name)
    {
        Component changer=Changer();
        changer.GetType().GetMethod("process",new Type[]{typeof(string),typeof(float),T("StreamingSceneChanger+Callback")}).Invoke(changer,new object[]{name,.3f,null});
    }
    private static bool InTown()
    {
        Component changer=Changer();
        return changer!=null && Convert.ToString(changer.GetType().GetProperty("SceneName").GetValue(changer,null))=="politic";
    }
    public static bool OpenFromTown()
    {
#if ONI_GIGANTIC_NATIVE_SCENE
        // Installed step-2A scene/result assets use the original PoliticButton
        // entry, including its first-time guide and native result HTML path.
        return false;
#else
        if(!Allowed() || !InTown() || String.IsNullOrEmpty(eventId))return false;
        Install();instance.visible=true;instance.result=null;
        instance.Send(instance.status=="open"?"giganticRaidBoss/entryGiganticRaidBoss":instance.status=="pause"?"giganticRaidBoss/getGiganticRaidBossInformation":"giganticRaidBoss/getGiganticRaidBossEventResult",new Hashtable());
        return true;
#endif
    }
    public static bool InterceptScene(string name)
    {
#if ONI_GIGANTIC_NATIVE_SCENE
        // Keep native scene loading and battle return intact after installation.
        return false;
#else
        if(name!="giganticRaidBoss" || !Allowed())return false;
        Install();instance.visible=true;instance.Send("giganticRaidBoss/getGiganticRaidBossInformation",new Hashtable());
        // Release the battle scene through the original town transition.
        Component changer=Changer();
        if(changer!=null && !InTown())ChangeScene("politic");
        return true;
#endif
    }
    // Called before the native retry coroutine: click identity and period are
    // bound once; retries keep them even if the next activity begins.
    public static void Prepare(string api, Hashtable args)
    {
        if(args==null)return;
        Hashtable battle=args["battleInformation"] as Hashtable;
        if(api=="battle/executeBattle" && battle!=null && Convert.ToString(battle["battleType"])=="GIGANTIC_RAIDBOSS_BATTLE")
        {
            if(!args.ContainsKey("operationId"))args["operationId"]=Guid.NewGuid().ToString("N");
            if(!battle.ContainsKey("eventId"))battle["eventId"]=eventId;
            battleOperation=Convert.ToString(args["operationId"]);
        }
        if(api=="giganticRaidBoss/getGiganticRaidBossBattleResult" && !String.IsNullOrEmpty(battleOperation) && !args.ContainsKey("operationId"))args["operationId"]=battleOperation;
        if(api=="trophy/completeTrophy" && Convert.ToString(args["access"])=="giganticRaidBoss")
        {
            if(!args.ContainsKey("operationId"))args["operationId"]=Guid.NewGuid().ToString("N");
            if(!args.ContainsKey("eventId"))args["eventId"]=eventId;
        }
    }
    private void Update()
    {
        if(!Allowed()) { visible=false;return; }
        if(InTown() && !polling && !busy && Time.realtimeSinceStartup>=nextPoll)
        { nextPoll=Time.realtimeSinceStartup+5f;Poll(); }
        if(visible && Input.GetKeyDown(KeyCode.Escape))visible=false;
        if(visible && !heldInput && InTown() && !(bool)Changer().GetType().GetProperty("IsRunning").GetValue(Changer(),null))
        {
            input=UnityEngine.Object.FindObjectOfType(T("UIManager")) as Component;
            if(input!=null) { inputField=input.GetType().GetField("blockInput");if(inputField!=null) { previousInput=(bool)inputField.GetValue(input);inputField.SetValue(input,true);heldInput=true; } }
        }
        if(!visible && heldInput) { if(input!=null && inputField!=null)inputField.SetValue(input,previousInput);heldInput=false; }
    }
    private void Http(string api,Hashtable args,string method)
    {
        Type web=T("WebApiClient");object client=UnityEngine.Object.FindObjectOfType(web);
        if(client==null)throw new InvalidOperationException("Local session unavailable");
        args=(Hashtable)args.Clone();args["token"]=web.GetProperty("Token").GetValue(client,null);
        Delegate cb=Delegate.CreateDelegate(web.GetNestedType("Responder"),this,method);
        object format=Enum.Parse(web.GetNestedType("ResponseFormat"),"Json");
        web.GetMethod("httpCall",BindingFlags.Instance|BindingFlags.NonPublic).Invoke(client,new object[]{api,args,cb,format});
    }
    private void Poll()
    {
        try { polling=true;Http("common/getEventStatuses",new Hashtable(),"OnEvent"); }
        catch(Exception e) { polling=false;Debug.Log("Giant status refresh: "+e.GetBaseException().Message); }
    }
    private void OnCacheReady() {}
    private void OnEvent(object value)
    {
        polling=false;
        try
        {
            Hashtable root=value as Hashtable;
            Hashtable activity=root==null?null:root["giganticRaidBoss"] as Hashtable;
            string id=activity==null?"":Convert.ToString(activity["eventId"]);
            status=activity==null?"":Convert.ToString(activity["status"]);
            if(activity!=null) scheduleLabel="北京时间 "+new DateTime(1970,1,1).AddSeconds(Convert.ToDouble(activity["startTime"])).AddHours(8).ToString("HH:mm:ss")+"–"+new DateTime(1970,1,1).AddSeconds(Convert.ToDouble(activity["endTime"])).AddHours(8).ToString("HH:mm:ss");
            string version=id+":"+status+":"+(activity==null?"":Convert.ToString(activity["isEntry"]));
            eventId=id;
            Component icon=UnityEngine.Object.FindObjectOfType(T("PoliticEventGiganticRaidBossButton")) as Component;
            if(icon==null)return;
            object cache=Singleton("GiganticRaidBossDataCache");
            if(activity!=null)
            {
                MethodInfo setup=cache.GetType().GetMethod("setup");
                Delegate cb=Delegate.CreateDelegate(setup.GetParameters()[1].ParameterType,this,"OnCacheReady");
                setup.Invoke(cache,new object[]{activity,cb});
            }
            if(version!=iconVersion)
            {
                ((MonoBehaviour)icon).StopAllCoroutines();
                icon.GetType().GetField("isEndTime_",BindingFlags.Instance|BindingFlags.NonPublic).SetValue(icon,false);
                icon.GetType().GetField("isValid_",BindingFlags.Instance|BindingFlags.NonPublic).SetValue(icon,false);
                iconVersion=version;
            }
            icon.GetType().GetProperty("Valid").SetValue(icon,activity!=null,null);
        }
        catch(Exception e) { Debug.Log("Giant native icon: "+e.GetBaseException().Message); }
    }
    private void Send(string api,Hashtable args)
    {
        try { busy=true;pendingApi=api;if(!args.ContainsKey("eventId"))args["eventId"]=eventId;Http(api,args,"OnReply"); }
        catch(Exception e) { busy=false;message=e.GetBaseException().Message; }
    }
    private void OnReply(object value)
    {
        busy=false;Hashtable body=value as Hashtable;
        if(body==null) { message="Missing giant response";return; }
        // Nonfatal server envelopes deliberately omit errorReason (the native
        // GameRestarter treats its presence as fatal). Never follow a rejected
        // enrollment with an information call or reuse a stale successful UI.
        if(body.ContainsKey("errorReason") || (body.ContainsKey("succeeded") && !Convert.ToBoolean(body["succeeded"]))
            || (body.ContainsKey("recoverable") && Convert.ToBoolean(body["recoverable"])))
        {
            message=Convert.ToString(body["message"]);
            if(String.IsNullOrEmpty(message))message=Convert.ToString(body["errorReason"]);
            if(String.IsNullOrEmpty(message))message="大合战操作未完成，请刷新后重试。";
            info=null;return;
        }
        if(body.ContainsKey("warning")) { message=Convert.ToString(body["warning"]);return; }
        if(body.ContainsKey("inventoryStatus"))RefreshStatus();
        if(pendingApi=="giganticRaidBoss/entryGiganticRaidBoss")
        { Send("giganticRaidBoss/getGiganticRaidBossInformation",new Hashtable());return; }
        if(body.ContainsKey("phase")) { info=body;eventId=Convert.ToString(body["eventId"]);RefreshStatus(); }
        if(body.ContainsKey("schedule")) { result=body;Send("giganticRaidBoss/getGiganticRaidBossInformation",new Hashtable());return; }
        if(body.ContainsKey("rankers"))ranks=body["rankers"] as Hashtable;
        if(pendingApi=="trophy/completeTrophy") { message="Reward stored; server inventory read back.";Send("giganticRaidBoss/getGiganticRaidBossInformation",new Hashtable()); }
    }
    private void RefreshStatus()
    {
        // Reuse the original full status read instead of applying reward deltas.
        Http("common/getPlayerParams",new Hashtable(),"OnStatus");
    }
    private void OnStatus(object value)
    {
        Hashtable body=value as Hashtable;if(body==null)return;
        object user=Singleton("UserStatus");
        foreach(string field in new string[]{"resources","actionPoints"})
            if(body.ContainsKey(field))user.GetType().GetMethod(field=="resources"?"updateResources":"updateActionPoint").Invoke(user,new object[]{body[field]});
        user.GetType().GetMethod("updateCharacterCount").Invoke(user,new object[]{body});
    }
    private void Attack(int difficulty)
    {
        try {
        object cache=Singleton("BattleGiganticRaidBossCache");Type t=cache.GetType();
        int phase=Convert.ToInt32(info["phase"]),cost=Convert.ToInt32(((Hashtable)info["needPoint"])[difficulty.ToString()]);
        object user=Singleton("UserStatus");
        int level=Convert.ToInt32(user.GetType().GetMethod("getLevelValue",System.Type.EmptyTypes).Invoke(user,null));
        int points=Convert.ToInt32(user.GetType().GetMethod("getActionPointValue",new Type[]{typeof(string)}).Invoke(user,new object[]{"battlePoint"}));
        if(difficulty==0 && level<20) { message="困难模式需要20级。";return; }
        if(points<cost) { message="战点不足，请回主城补充或等待恢复。";return; }
        t.GetProperty("requestPhase").SetValue(cache,phase,null);t.GetProperty("buildingId").SetValue(cache,"none",null);t.GetProperty("battlePoint").SetValue(cache,cost,null);
        object category=Singleton("BattleCategory");category.GetType().GetProperty("category").SetValue(category,Enum.Parse(T("BattleCategory+Category"),"Gigantic"),null);
        object client=UnityEngine.Object.FindObjectOfType(T("WebApiClient"));client.GetType().GetProperty("Difficulty").SetValue(client,difficulty,null);
        visible=false;
        if(heldInput && input!=null) { inputField.SetValue(input,false);heldInput=false; }
        ChangeScene("vsBattle");
        } catch(Exception e) { visible=true;message=e.GetBaseException().Message; }
    }
    private void OnGUI()
    {
        if(!visible && Allowed() && !InTown())
        {
            object category=Singleton("BattleCategory");
            if(Convert.ToString(category.GetType().GetProperty("category").GetValue(category,null))=="Gigantic")
            {
                Component manager=UnityEngine.Object.FindObjectOfType(T("BattleResultManager")) as Component;
                if(manager!=null)
                {
                    FieldInfo field=manager.GetType().GetField("finishButton",BindingFlags.Instance|BindingFlags.NonPublic);
                    GameObject finish=field.GetValue(manager) as GameObject;
                    if(finish!=null && finish.active && GUI.Button(new Rect(Screen.width/2-100,155,200,35),"返回大合战"))
                        ChangeScene("giganticRaidBoss");
                }
            }
        }
        if(!visible || !Allowed())return;
        int depth=GUI.depth;GUI.depth=-10004;window=GUI.Window(1791126,window,Draw,"大合战 | 活动入口 COMPAT");GUI.depth=depth;
    }
    private void Draw(int id)
    {
        GUILayout.Label(scheduleLabel+"（本服配置）");
        GUILayout.Label("本国玩家协力攻击共享首领；战斗使用本人讨伐编队。当前状态："+status);
        if(info!=null)
        {
            GUILayout.Label("阶段 "+info["phase"]+"   首领血量 "+(Convert.ToDouble(info["hp"])-Convert.ToDouble(info["damage"]))+"   连锁 "+info["chain"]);
            GUILayout.Label("个人伤害 "+info["personalDamage"]+"   讨伐点 "+info["punishPoint"]+"   贡献 "+info["contributePoint"]);
        }
        GUI.enabled=!busy;
        if(status=="open" && info!=null)
        {
            GUILayout.BeginHorizontal();
            if(GUILayout.Button("简单出击"))Attack(2);
            if(GUILayout.Button("普通出击"))Attack(1);
            if(GUILayout.Button("困难出击（20级）"))Attack(0);
            GUILayout.EndHorizontal();
        }
        if(info!=null && status!="pause" && status!="")
        {
            Hashtable progress=info["giganticRaidBossPoint"] as Hashtable;
            GUI.enabled=!busy && progress!=null && Convert.ToString(progress["status"])=="complete";
            if(GUILayout.Button("领取当前讨伐目标奖励"))
            { Hashtable args=new Hashtable();args["access"]="giganticRaidBoss";args["category"]="giganticRaidBossPoint";Send("trophy/completeTrophy",args); }
            GUI.enabled=!busy;
            if(GUILayout.Button("读回战况"))Send("giganticRaidBoss/getGiganticRaidBossInformation",new Hashtable());
        }
        GUILayout.BeginHorizontal();
        if(GUILayout.Button("贡献榜"))Send("ranking/getRankersInGiganticRaidBoss",new Hashtable());
        if(GUILayout.Button("最大伤害榜"))Send("ranking/getRankersOfMaxDamageInGiganticRaidBoss",new Hashtable());
        if(GUILayout.Button("国家榜"))Send("ranking/getRankersOfCountriesInGiganticRaidBoss",new Hashtable());
        GUILayout.EndHorizontal();
        if(ranks!=null) for(int i=0;i<Math.Min(10,ranks.Count);i++)
        { Hashtable row=ranks[i.ToString()] as Hashtable;if(row!=null)GUILayout.Label(row["rank"]+"  "+(row.ContainsKey("username")?row["username"]:row["country"])+"  "+row["score"]); }
        if(result!=null)GUILayout.Label("本场讨伐点："+result["punishPoint"]+"   国家名次："+result["countryRank"]);
        if(status=="close" && GUILayout.Button("查看本场战果"))Send("giganticRaidBoss/getGiganticRaidBossEventResult",new Hashtable());
        GUI.enabled=true;
        if(GUILayout.Button("返回主城 / Esc"))visible=false;
        GUILayout.Label(message);GUI.DragWindow(new Rect(0,0,window.width,20));
    }
}
