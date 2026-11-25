using System;
using System.Collections;
using System.Reflection;
using UnityEngine;

// COMPAT UI: original auction scene is absent. No original layout/art claim.
// Uses the logged-in PC's normal HTTP transport; never grants test balances.
public class OniResourceAuctionCompat : MonoBehaviour
{
    private static OniResourceAuctionCompat instance;
    private bool visible, busy;
    private Hashtable listings = new Hashtable(), selling = new Hashtable();
    private Hashtable lastRequest;
    private string lastApi;
    private string mode = "wood", amount = "100", price = "10", duration = "600";
    private string message = "Read the resource market.";
    private Rect window = new Rect(250,120,780,580);
    private Vector2 scroll;
    private Component input;
    private FieldInfo inputField;
    private bool heldInput, previousInput;

    private static Type Type(string name) { return typeof(OniResourceAuctionCompat).Assembly.GetType(name,true); }
    private static bool Allowed()
    {
        Type debug = Type("OniDebugSurface");
        object owner = debug.GetField("instance",BindingFlags.Static|BindingFlags.NonPublic).GetValue(null);
        return owner != null && (bool)debug.GetField("authorized",BindingFlags.Instance|BindingFlags.NonPublic).GetValue(owner);
    }
    public static void Install()
    {
        if (instance != null) return;
        GameObject root = new GameObject("OniResourceAuctionCompat.LocalOnly");
        DontDestroyOnLoad(root); instance = (OniResourceAuctionCompat)root.AddComponent(typeof(OniResourceAuctionCompat));
    }
    private void Update()
    {
        if (Allowed() && Input.GetKeyDown(KeyCode.F5))
        {
            Component changer = UnityEngine.Object.FindObjectOfType(Type("StreamingSceneChanger")) as Component;
            if (changer != null && Convert.ToString(changer.GetType().GetProperty("SceneName").GetValue(changer,null)) == "politic")
            { visible = !visible; if (visible) Refresh(); }
        }
        if (visible && Input.GetKeyDown(KeyCode.Escape)) visible = false;
        if (visible && !heldInput)
        {
            input = UnityEngine.Object.FindObjectOfType(Type("UIManager")) as Component;
            if (input != null) { inputField = input.GetType().GetField("blockInput"); if (inputField != null) { previousInput = (bool)inputField.GetValue(input); inputField.SetValue(input,true); heldInput=true; } }
        }
        if (!visible && heldInput) { if(input != null && inputField != null) inputField.SetValue(input,previousInput);heldInput=false; }
    }
    private void OnGUI()
    {
        if (visible && Allowed()) { int prior=GUI.depth;GUI.depth=-10002;window = GUI.Window(1790525,window,Draw,"Resource market COMPAT | F5 / Esc");GUI.depth=prior; }
    }
    private void Refresh() { Send("auction/auctionResourceBrowse",BrowseArgs(),false); }
    private static Hashtable BrowseArgs()
    {
        Hashtable args=new Hashtable();args["page_index"]="0";args["item_per_page"]="300";args["sortby"]="credit";args["order"]="ascending";return args;
    }
    private void Draw(int id)
    {
        GUILayout.Label("COMPAT：原拍卖场景缺包。挂牌20级／5槽；扣费、托管、成交均由服务端保存。");
        GUI.enabled=!busy;
        GUILayout.BeginHorizontal(new GUILayoutOption[0]);
        if(GUILayout.Button("刷新市场／库存",new GUILayoutOption[0])) Refresh();
        if(GUILayout.Button("筛选当前资源",new GUILayoutOption[0]))
        {
            Hashtable args=BrowseArgs();args["resource_type"]=mode;args["price_min"]="0";args["price_max"]="9999";args["amount_min"]="1";args["amount_max"]="999999999";
            Send("auction/auctionResourceSearch",args,false);
        }
        if(GUILayout.Button("关闭",new GUILayoutOption[0])) visible=false;
        GUILayout.EndHorizontal();
        GUILayout.Label("卖出资源（wood木／food粮／iron铁／gold金）  数量  小判总价  秒数");
        GUILayout.BeginHorizontal(new GUILayoutOption[0]);
        mode=GUILayout.TextField(mode,12,new GUILayoutOption[]{GUILayout.Width(100)});
        amount=GUILayout.TextField(amount,9,new GUILayoutOption[]{GUILayout.Width(110)});
        price=GUILayout.TextField(price,4,new GUILayoutOption[]{GUILayout.Width(90)});
        duration=GUILayout.TextField(duration,5,new GUILayoutOption[]{GUILayout.Width(100)});
        if(GUILayout.Button("确认挂牌",new GUILayoutOption[0]))
        {
            int slot=0;while(selling.ContainsKey(slot.ToString()))slot++;
            Hashtable args=new Hashtable();args["resource_type"]=mode;args["num"]=amount;args["price"]=price;args["period"]=duration;args["slot_id"]=slot.ToString();
            Send("auction/auctionResourceOnShelf",args,true);
        }
        GUILayout.EndHorizontal();
        GUILayout.Label("挂牌费：floor(1000 + 数量 × 0.001 × 秒数 / 3600) 金币；成交小判全额给卖家。");
        GUILayout.Label("时长仅600／28800／43200／86400；满仓会拒绝，资源继续托管。");
        scroll=GUILayout.BeginScrollView(scroll,new GUILayoutOption[]{GUILayout.Height(290)});
        GUILayout.Label("市场（当前最多300条）");
        foreach(DictionaryEntry entry in listings)
        {
            Hashtable row=entry.Value as Hashtable;if(row==null)continue;
            GUILayout.BeginHorizontal(new GUILayoutOption[0]);
            GUILayout.Label(Row(row),new GUILayoutOption[]{GUILayout.Width(565)});
            if(GUILayout.Button("购买",new GUILayoutOption[0])) { Hashtable args=new Hashtable();args["item_sn"]=row["item_sn"];Send("auction/auctionResourceBuy",args,true); }
            GUILayout.EndHorizontal();
        }
        GUILayout.Label("我的挂牌（到期后撤单取回，手续费不退）");
        foreach(DictionaryEntry entry in selling)
        {
            if(Convert.ToString(entry.Key)=="params")continue;
            Hashtable row=entry.Value as Hashtable;if(row==null)continue;
            GUILayout.BeginHorizontal(new GUILayoutOption[0]);
            GUILayout.Label(Row(row),new GUILayoutOption[]{GUILayout.Width(565)});
            if(GUILayout.Button("撤单／取回",new GUILayoutOption[0])) { Hashtable args=new Hashtable();args["item_sn"]=row["item_sn"];Send("auction/auctionResourceOffShelf",args,true); }
            GUILayout.EndHorizontal();
        }
        GUILayout.EndScrollView();
        GUILayout.Label(message);
        GUI.enabled=!busy && lastRequest!=null;
        if(GUILayout.Button("重试上次买卖（同一操作编号）",new GUILayoutOption[0])) Send(lastApi,lastRequest,false);
        GUI.enabled=true;
        GUI.DragWindow(new Rect(0,0,window.width,20));
    }
    private static string Row(Hashtable row)
    {
        string key=Convert.ToString(row["item_sn"]);if(key.Length>10)key=key.Substring(0,10);
        return key+" | "+row["resource_type"]+" x"+row["num"]+" | "+row["price"]+"小判 | "+row["remain_time"]+"秒";
    }
    private string pendingApi;
    private void Send(string api,Hashtable args,bool mutation)
    {
        try
        {
            if(!Allowed())throw new InvalidOperationException("Local-test identity unavailable");
            if(mutation) { args=(Hashtable)args.Clone();args["operationId"]=Guid.NewGuid().ToString("N");lastApi=api;lastRequest=(Hashtable)args.Clone(); }
            Type web=Type("WebApiClient");object client=UnityEngine.Object.FindObjectOfType(web);
            Hashtable body=(Hashtable)args.Clone();body["token"]=web.GetProperty("Token").GetValue(client,null);
            Delegate callback=Delegate.CreateDelegate(web.GetNestedType("Responder"),this,"Reply");
            object format=Enum.Parse(web.GetNestedType("ResponseFormat"),"Json");
            pendingApi=api;busy=true;message="联机中…";
            web.GetMethod("httpCall",BindingFlags.NonPublic|BindingFlags.Instance).Invoke(client,new object[]{api,body,callback,format});
        }
        catch(Exception error) { busy=false;message=error.GetBaseException().Message; }
    }
    private void Reply(object result)
    {
        busy=false;Hashtable body=result as Hashtable;
        if(body==null){message="Missing response";return;}
        if(body.ContainsKey("errorReason")){message=Convert.ToString(body["errorReason"]);return;}
        if(body.ContainsKey("result"))
        {
            int code=Convert.ToInt32(body["result"]);message=code==1?"交易已保存；已读回库存。":"未成交，结果码 "+code;
            if(code!=1)return;
            Refresh();return;
        }
        if(pendingApi=="auction/auctionResourceBrowse"||pendingApi=="auction/auctionResourceSearch")
        { listings=body;Send("auction/auctionResourceSale",new Hashtable(),false);return; }
        if(pendingApi=="auction/auctionResourceSale")
        { selling=body;Send("common/getPlayerParams",new Hashtable(),false);return; }
        if(pendingApi=="common/getPlayerParams")
        {
            Type status=Type("UserStatus");object owner=Type("Singleton`1").MakeGenericType(status).GetProperty("Instance").GetValue(null,null);
            status.GetMethod("updateResources").Invoke(owner,new object[]{body["resources"]});
            message="市场、我的挂牌和库存已读回。";
        }
    }
}
