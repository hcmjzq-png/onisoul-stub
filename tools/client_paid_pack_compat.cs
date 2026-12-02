using System;
using System.Collections;
using System.Collections.Generic;
using System.Reflection;
using UnityEngine;

// Local compatibility UI for missing/expired booster content. All mutations
// travel through the existing WebApiClient HTTP transport with its real token.
public class OniPaidPackCompat : MonoBehaviour
{
    private static OniPaidPackCompat instance;
    private bool visible;
    private bool busy;
    private bool buying;
    private bool national;
    private bool gigantic;
    private bool cog;
    private bool daily;
    private bool travel;
    private Hashtable travelData;
    private Hashtable travelRequest;
    private static string travelJourney;

    // Called once at httpCall entry, before its existing retry coroutine.
    public static void PrepareMutation(string api, Hashtable args)
    {
        if (args == null) return;
        // One identity per httpCall intent, retained by its existing retry
        // coroutine. Used by operations that may still be valid after their first commit.
        if (api != "politic/lottery/lot" && api != "politic/errantry/send3" && api != "politic/errantry/receive3" && api != "politic/errantry/call3"
            && api != "deck/powerUpCharacter" && api != "deck/powerUpEquip"
            && api != "deck/gradeUpCharacter" && api != "deck/gradeUpEquip"
            && api != "deck/inheritCharacterSkill" && api != "deck/setSkillcoins" && api != "deck/setSkillSlot"
            && api != "deck/sellTactics" && api != "deck/transferStoreCharacters"
            && api != "deck/enlargeCharacterLimit" && api != "deck/extendCharacterStore"
            && api != "deck/enlargeEquipLimit" && api != "deck/useStorageExpansionItem"
#if ONI_NATIVE_BOOSTER
            && api != "politic/boosterPack/buy"
#endif
            ) return;
        if (!args.ContainsKey("operationId")) args["operationId"] = Guid.NewGuid().ToString("N");
        if ((api == "politic/errantry/receive3" || api == "politic/errantry/call3") && !args.ContainsKey("journeyId")) args["journeyId"] = travelJourney;
    }
    // Original send/getStatus consumers both call TravelCommerce.updateTravel.
    public static void TrackTravel(Hashtable args)
    {
        if (args != null && args.ContainsKey("journeyId")) travelJourney = Convert.ToString(args["journeyId"]);
    }
    private Hashtable dailyData;
    private string originalToken;
    private string giantStatus = "请先报名参加巨恶测试场。";
    private double dedication;
    private double power;
    private double rankingScore;
    private Hashtable lastDonation;
    private int packPrice;
    private string packName = "";
    private string packFeedback;
    private string message = "先查看当前卡包和单抽价格。";
    private Hashtable lastPurchase;
    private Component input;
    private FieldInfo inputField;
    private bool heldInput;
    private bool previousInput;
    private MethodInfo debugPanelCheck;
    private bool resolvedPanelCheck;
    private string sentApi;
    private Rect window = new Rect(620, 40, 580, 310);

    public static void Install()
    {
        if (instance != null) return;
        GameObject root = new GameObject("OniPaidPackCompat.LocalOnly");
        DontDestroyOnLoad(root);
        instance = (OniPaidPackCompat)root.AddComponent(typeof(OniPaidPackCompat));
    }

    private static Type Type(string name)
    {
        Type found = typeof(OniPaidPackCompat).Assembly.GetType(name, false);
        if (found != null) return found;
        foreach (Assembly assembly in AppDomain.CurrentDomain.GetAssemblies())
        {
            found = assembly.GetType(name, false);
            if (found != null) return found;
        }
        throw new TypeLoadException(name);
    }
    private static bool Allowed()
    {
        Type debug = Type("OniDebugSurface");
        object owner = debug.GetField("instance", BindingFlags.Static | BindingFlags.NonPublic).GetValue(null);
        return owner != null && (bool)debug.GetField("authorized", BindingFlags.Instance | BindingFlags.NonPublic).GetValue(owner);
    }
    public static void CloseForPlayerTools()
    {
        if (instance == null) return;
        instance.visible = false;
        instance.ReleaseInput();
    }

    private void ReleaseInput()
    {
        if (heldInput && input != null) inputField.SetValue(input, previousInput);
        heldInput = false;
    }

    private static string CurrentScene()
    {
        Component scene = UnityEngine.Object.FindObjectOfType(Type("StreamingSceneChanger")) as Component;
        return scene == null ? "" : Convert.ToString(scene.GetType().GetProperty("SceneName").GetValue(scene, null));
    }

    private bool ShowingPack
    {
        get { return visible && !daily && !travel && !national && !gigantic && !cog; }
    }

    public static bool TryOpenCastlePerk()
    {
#if ONI_NATIVE_BOOSTER
        return false;
#else
        if (!Allowed()) return false;
        Install();
        if (!instance.ShowingPack) instance.OpenPack();
        return true;
#endif
    }

#if ONI_NATIVE_BOOSTER
    private static Hashtable nativeBooster;

    public static void ReadNativeBooster(object result)
    {
        Hashtable reply = result as Hashtable;
        nativeBooster = reply == null ? null : reply["localBooster"] as Hashtable;
    }

    private static bool IsNativeBooster(string id)
    {
        return nativeBooster != null && id != null && id == nativeBooster["id"] as string;
    }

    public static string NativeBoosterEnd(string date, string id)
    {
        // Only the in-scene date filter sees this local override.
        return IsNativeBooster(id) ? "none" : date;
    }

    public static bool HasBoosterSelection(List<string> ids, int selected)
    {
        return ids != null && selected >= 0 && selected < ids.Count;
    }

    public static GameObject BindBoosterMaskCamera(GameObject camera)
    {
        if (camera == null && CurrentScene() == "boosterPack")
            camera = GameObject.Find("MainCamera");
        return camera;
    }

    private static object SingletonInstance(string name)
    {
        return Type("Singleton`1").MakeGenericType(Type(name)).GetProperty("Instance").GetValue(null, null);
    }

    private static void NativeBoosterMessage(string message)
    {
        Type window = Type("WindowController");
        object owner = Type("ServiceLocator`1").MakeGenericType(window).GetProperty("Instance").GetValue(null, null);
        window.GetMethod("createMessageWindowCS").Invoke(owner, new object[] { message, true, false, true, null });
    }

    public static void LocalBoosterRecharge()
    {
        NativeBoosterMessage("本地測試小判請回城下町，按 F8 進行一鍵補給。");
    }

    public static bool LocalBoosterDetails(string id)
    {
        if (!IsNativeBooster(id)) return false;
        ArrayList items = nativeBooster["items"] as ArrayList;
        object table = SingletonInstance("ItemsTableAccessor");
        MethodInfo name = table.GetType().GetMethod("getName", new Type[] { typeof(string) });
        string examples = "";
        for (int i = 0; i < Math.Min(items.Count, 4); ++i)
            examples += (i == 0 ? "" : "、") + Convert.ToString(name.Invoke(table, new object[] { items[i] }));
        NativeBoosterMessage("經典 BP 試抽：每輪限 " + nativeBooster["limit"] + " 抽，支援單抽與十連。\n"
            + "獎池共 " + items.Count + " 名武將，包含 " + examples + "。\n武將欄空間不足時，獎品送入收件箱。");
        return true;
    }

    public static void LoadBoosterCover(Component sprite, string bundle, string asset, Delegate callback)
    {
        Type spriteType = sprite.GetType();
        if (IsNativeBooster("pack10002") && asset == "booster10002_01")
        {
            // The pack cover is missing. Use an installed prize portrait in the same slot.
            object table = SingletonInstance("CharacterTableAccessor");
            object[] card = new object[] { "chara1_00344_01", 1 };
            bundle = (string)table.GetType().GetMethod("getAssetName").Invoke(table, card);
            asset = (string)table.GetType().GetMethod("getImageName", new Type[] { typeof(string), typeof(int), typeof(string) })
                .Invoke(table, new object[] { card[0], card[1], "_3_01" });
            spriteType.GetMethod("setSize").Invoke(sprite, new object[] { 256f, 256f });
            Component simple = sprite.GetComponent(Type("SimpleSprite"));
            simple.GetType().GetField("lowerLeftPixel").SetValue(simple, new Vector2(0f, 1024f));
            simple.GetType().GetField("pixelDimensions").SetValue(simple, new Vector2(1024f, 1024f));
        }
        spriteType.GetMethod("load", new Type[] { typeof(string), typeof(string), callback.GetType() })
            .Invoke(sprite, new object[] { bundle, asset, callback });
    }

    public static void RefreshBoosterSelection(Component booster)
    {
        if (booster != null) booster.GetType().GetMethod("setUp").Invoke(booster, null);
    }

    public static int NativeBoosterCapacity(int capacity, string id, bool ticket)
    {
        return IsNativeBooster(id) && !ticket ? int.MaxValue : capacity;
    }

    public static void HideNativeBoosterTicket(Component button, string id)
    {
        if (IsNativeBooster(id) && button != null) button.gameObject.SetActiveRecursively(false);
    }

    public static string NativeBoosterThumbnail(string variant)
    {
        return IsNativeBooster("pack10002") ? "_1_02" : variant;
    }

    public static IDictionaryEnumerator OrderedBoosterPrizes(Hashtable prizes)
    {
        if (!IsNativeBooster("pack10002")) return prizes.GetEnumerator();
        SortedList ordered = new SortedList(StringComparer.Ordinal);
        foreach (DictionaryEntry prize in prizes) ordered.Add(prize.Key, prize.Value);
        return ordered.GetEnumerator();
    }

    public static object PrepareNativeBoosterReply(object result)
    {
        Hashtable reply = result as Hashtable;
        if (reply == null || !IsNativeBooster(reply["boosterPackId"] as string)) return result;
        Hashtable inbox = reply["toInbox"] as Hashtable;
        if (inbox == null || inbox.Count == 0) return result;
        // Delegated prizes do not yet have character IDs. The stock renderer
        // needs one CharacterStatus per animation and subtracts inbox IDs.
        Hashtable display = (Hashtable)reply.Clone();
        display["items"] = new Hashtable();
        display["toInbox"] = new Hashtable();
        return display;
    }

    public static bool ShowNativeBoosterInbox(IList items, Component scene)
    {
        if (items.Count != 0 || !IsNativeBooster("pack10002")) return false;
        scene.GetType().GetMethod("setEnableCollider").Invoke(scene, new object[] { false });
        scene.GetType().GetMethod("setColliderDelegate").Invoke(scene, new object[] { null });
        NativeBoosterMessage("武將欄空間不足，本次抽到的武將已送入收件箱。");
        return true;
    }
#endif

    private void OpenPack()
    {
        national = gigantic = cog = daily = travel = false;
        visible = true;
        window = new Rect(620, 40, 580, 310);
        if (busy) return;
        lastPurchase = null;
        packFeedback = null;
        RefreshPack();
    }

    private void Update()
    {
        if (!resolvedPanelCheck)
        {
            debugPanelCheck = Type("OniDebugSurface").GetMethod("PlayerPanelOpen");
            resolvedPanelCheck = true;
        }
        if (debugPanelCheck != null && (bool)debugPanelCheck.Invoke(null, null)) { CloseForPlayerTools(); return; }
        bool packKey = Input.GetKeyDown(KeyCode.F9) && !Input.GetKey(KeyCode.LeftShift) && !Input.GetKey(KeyCode.RightShift);
        if (packKey)
        {
            string scene = CurrentScene();
            packKey = scene == "politic" || scene == "boosterPack";
        }
        if (Allowed() && Input.GetKeyDown(KeyCode.F6))
        {
            Component changer = UnityEngine.Object.FindObjectOfType(Type("StreamingSceneChanger")) as Component;
            if (changer != null && Convert.ToString(changer.GetType().GetProperty("SceneName").GetValue(changer,null)) == "politic")
            {
                travel = visible = true; daily = national = gigantic = cog = false;
                window = new Rect(550,100,650,390);
                Send("politic/errantry/getStatus3",new Hashtable(),false);
            }
        }
        if (visible && travel)
        {
            if (Input.GetKeyDown(KeyCode.Escape)) travel = visible = false;
            else if (!busy && Input.GetKeyDown(KeyCode.R)) Send("politic/errantry/getStatus3",new Hashtable(),false);
            else if (!busy && Input.GetKeyDown(KeyCode.C)) TravelSubmit(-1);
            else if (!busy && Input.GetKeyDown(KeyCode.T) && travelRequest != null)
                Send(travelRequest.ContainsKey("buildingId")?"politic/errantry/send3":"politic/errantry/receive3",travelRequest,false);
            else if (!busy) for (int i=0;i<6;i++) if (Input.GetKeyDown((KeyCode)((int)KeyCode.Alpha1+i))) TravelSubmit(i);
        }
        if (Input.GetKeyDown(KeyCode.F10) || Input.GetKeyDown(KeyCode.F11) || Input.GetKeyDown(KeyCode.F12))
        { travel = daily = false; window = new Rect(620, 40, 580, 310); }
        if (!Allowed()) visible = false;
        else if (packKey)
        {
            if (ShowingPack) visible = false;
            else OpenPack();
        }
        else if (ShowingPack && Input.GetKeyDown(KeyCode.Escape)) visible = false;
        else if (Input.GetKeyDown(KeyCode.F10)) { visible = !national || !visible; national = true; gigantic = cog = false; }
        else if (Input.GetKeyDown(KeyCode.F11)) { visible = !gigantic || !visible; gigantic = true; national = cog = false; }
        else if (Input.GetKeyDown(KeyCode.F12)) { visible = !cog || !visible; cog = true; national = gigantic = false; }
        else if (Allowed() && Input.GetKeyDown(KeyCode.F7))
        {
            Component changer = UnityEngine.Object.FindObjectOfType(Type("StreamingSceneChanger")) as Component;
            if (changer != null && Convert.ToString(changer.GetType().GetProperty("SceneName").GetValue(changer, null)) == "politic")
                TryOpenDaily("dailyMission");
        }
        if (visible && daily)
        {
            if (Input.GetKeyDown(KeyCode.Escape)) { daily = visible = false; window = new Rect(620,40,580,310); }
            else if (!busy && Input.GetKeyDown(KeyCode.R)) Send("dailymission/getDailyMission",new Hashtable(),false);
            else if (!busy && dailyData != null)
            {
                KeyCode[] keys = { KeyCode.Alpha1,KeyCode.Alpha2,KeyCode.Alpha3,KeyCode.Alpha4,KeyCode.Alpha5,KeyCode.Alpha6 };
                for (int i=0;i<keys.Length;i++) if (Input.GetKeyDown(keys[i])) DailySubmit(i<4?i:i-4,i>=4);
            }
        }
        if (!visible)
        {
            ReleaseInput(); return;
        }
        if (input == null)
        {
            input = UnityEngine.Object.FindObjectOfType(Type("UIManager")) as Component;
            if (input != null) inputField = input.GetType().GetField("blockInput");
        }
        if (inputField != null)
        {
            if (!heldInput) { previousInput = (bool)inputField.GetValue(input); heldInput = true; }
            inputField.SetValue(input, true);
        }
    }
    private void RefreshPack()
    {
        packName = "";
        packPrice = 0;
        Hashtable args = new Hashtable();
        args["action"] = "packStatus";
        Send("debug/localPlayerTools", args, false);
    }
    private void OnGUI()
    {
        if (!visible || !Allowed()) return;
        int prior = GUI.depth;
        GUI.depth = -10001;
        window = GUI.Window(7909, window, Draw, ShowingPack ? "特典 · 本地卡包" :
            daily ? "每日任务" : "本地工具 · F10 国力 · F11 巨恶 · F12 登录测试");
        GUI.depth = prior;
    }
    private void Draw(int id)
    {
        if (travel) { DrawTravel(); return; }
        if (daily) { DrawDaily(); return; }
        if (cog) { DrawCog(); return; }
        if (gigantic) { DrawGigantic(); return; }
        if (national) { DrawNation(); return; }
        if (!String.IsNullOrEmpty(packName)) GUILayout.Label(packName);
        GUILayout.Label("每次用测试小判抽一张武将。抽到后重新打开编成查看。");
        GUI.enabled = !busy;
        if (GUILayout.Button("刷新卡包和价格")) RefreshPack();
        GUI.enabled = !busy && !String.IsNullOrEmpty(packName) && packPrice > 0;
        if (GUILayout.Button(packPrice > 0 ? "单抽一张（" + packPrice + " 小判）" : "单抽一张"))
        {
            lastPurchase = new Hashtable();
            lastPurchase["boosterPackId"] = "pack10001";
            lastPurchase["quantity"] = 1;
            lastPurchase["cost"] = packPrice;
            lastPurchase["operationId"] = Guid.NewGuid().ToString("N");
            Send("politic/boosterPack/buy", lastPurchase, true);
        }
        GUI.enabled = !busy && lastPurchase != null;
        if (GUILayout.Button("重试上一次抽卡（不会重复扣费）")) Send("politic/boosterPack/buy", lastPurchase, true);
        GUI.enabled = true;
        if (GUILayout.Button("返回城下町（Esc）")) visible = false;
        GUILayout.Label(message);
        GUI.DragWindow(new Rect(0, 0, window.width, 20));
    }
    public static bool TryOpenDaily(string sceneName)
    {
        if (sceneName != "dailyMission" || !Allowed()) return false;
        Install();
        instance.daily = true; instance.visible = true;
        instance.national = instance.gigantic = instance.cog = false;
        instance.busy = false;
        instance.window = new Rect(170, 130, 900, 560);
        instance.travel = false;
        instance.Send("dailymission/getDailyMission", new Hashtable(), false);
        return true;
    }
    private void DrawDaily()
    {
        GUILayout.Label("每日任务 · 1–4 领奖 · 5–6 换药 · R 刷新 · Esc 返回主城");
        if (dailyData != null)
        {
            GUILayout.Label("活跃点数 " + dailyData["point"] + " · 北京时间每天零点刷新");
            Hashtable missions = dailyData["mission"] as Hashtable;
            string[] ids = { "daily_mission_9", "daily_mission_21", "daily_mission_28", "daily_mission_41" };
            string[] names = { "抽一次鬼签", "完成一场普通合战", "买一张建筑图纸", "收获林业、田地或炼铁产物" };
            for (int i = 0; i < ids.Length; i++)
            {
                Hashtable row = missions[ids[i]] as Hashtable;
                if (row != null) GUILayout.Label(names[i] + "   " + row["curCount"] + " / " + row["totalCount"] + "   +" + row["getPoint"]);
            }
            DrawDailyRewards("reward", "getDailyMissionReward", false);
            DrawDailyRewards("exchange", "exchangeDailyMissionItem", true);
        }
        GUI.enabled = !busy;
        if (GUILayout.Button("刷新任务进度")) Send("dailymission/getDailyMission", new Hashtable(), false);
        GUI.enabled = true;
        if (GUILayout.Button("返回主城"))
        {
            daily = visible = false;
            window = new Rect(620, 40, 580, 310);
        }
        GUILayout.Label(message);
        GUI.DragWindow(new Rect(0, 0, window.width, 20));
    }
    private void DrawDailyRewards(string section, string api, bool exchange)
    {
        Hashtable rewards = dailyData[section] as Hashtable;
        for (int i = 0; i < rewards.Count; i++)
        {
            Hashtable row = rewards[i.ToString()] as Hashtable;
            bool claimed = Convert.ToBoolean(row["state"]);
            GUI.enabled = !busy && !claimed && Convert.ToDouble(dailyData["point"]) >= Convert.ToDouble(row["point"]);
            string item = Convert.ToString(row["itemId"]);
            string name = item == "item11_0000101" ? "金钱" : item == "item11_0000201" ? "木材" :
                item == "item11_0000301" ? "粮食" : item == "item11_0000401" ? "铁矿" :
                item == "item07_0010001" ? "内政点回复药" : "物语点回复药";
            if (GUILayout.Button((exchange ? "兑换" : "领取") + name + " ×" + row["amount"]
                + " · " + row["point"] + " 点" + (claimed ? " · 已领" : "")))
            {
                DailySubmit(i,exchange);
            }
        }
        GUI.enabled = true;
    }
    private void OnDailyReply(object result)
    {
        Hashtable body = result as Hashtable;
        if (ReplyFailed(body)) { busy = false; return; }
        if (body.ContainsKey("daily"))
        {
            dailyData = body["daily"] as Hashtable;
            Send("common/getPlayerParams", new Hashtable(), false);
        }
        else if (sentApi != "dailymission/getDailyMission") Send("dailymission/getDailyMission", new Hashtable(), false);
        else { busy = false; message = "暂时没读到每日任务，请刷新重试。"; }
    }
    private void DailySubmit(int index,bool exchange)
    {
        if (busy || dailyData == null) return;
        Hashtable rows = dailyData[exchange?"exchange":"reward"] as Hashtable;
        Hashtable row = rows[index.ToString()] as Hashtable;
        if (row==null || Convert.ToBoolean(row["state"]) || Convert.ToDouble(dailyData["point"])<Convert.ToDouble(row["point"])) return;
        Hashtable args = new Hashtable(); args["rewardIndex"] = index;
        Send("dailymission/"+(exchange?"exchangeDailyMissionItem":"getDailyMissionReward"),args,false);
    }
    private void DrawNation()
    {
        GUILayout.Label("先在桌面工具开启国力测试。回这里可捐金钱，看国力和排名变化。");
        GUILayout.Label("供纳 " + dedication + "   国力 " + power + "   排名分 " + rankingScore);
        GUI.enabled = !busy;
        if (GUILayout.Button("刷新国力和排名")) Send("common/getBriefOfNationalPower",new Hashtable(),false);
        if (GUILayout.Button("供纳 1000 金钱"))
        {
            lastDonation = new Hashtable();
            Hashtable article = new Hashtable(); article["item11_0000101"] = 1000;
            lastDonation["category"] = "gold"; lastDonation["article"] = article;
            lastDonation["operationId"] = Guid.NewGuid().ToString("N");
            Send("common/dedicate",lastDonation,false);
        }
        GUI.enabled = !busy && lastDonation != null;
        if (GUILayout.Button("重试同一次供纳")) Send("common/dedicate",lastDonation,false);
        GUI.enabled = true;
        if (GUILayout.Button("关闭")) visible = false;
        GUILayout.Label(message);
        GUI.DragWindow(new Rect(0,0,window.width,20));
    }
    private void DrawTravel()
    {
        GUILayout.Label("旅交易 · 派武将出发，返回后领取奖励。");
        GUILayout.Label("1–6 选路线出发 · C 领奖 · R 刷新 · T 重试 · Esc 返回主城");
        if (travelData != null)
        {
            Hashtable trip = travelData["errantry"] as Hashtable;
            GUILayout.Label("队伍总知略 " + travelData["totalIntelligence"]);
            if (trip != null && trip.ContainsKey("journeyId"))
            {
                double due = Convert.ToDouble(trip["dueTime"]);
                double now = (DateTime.UtcNow-new DateTime(1970,1,1)).TotalSeconds;
                GUILayout.Label("距离返回还有 " + Math.Max(0,(int)(due-now)) + " 秒");
            }
            Hashtable options = travelData["options"] as Hashtable;
            if (options != null) for(int i=0;i<6;i++)
            {
                Hashtable row = options["errantry_"+(i+1).ToString("00000")] as Hashtable;
                if (row != null) GUILayout.Label("路线 "+(i+1)+" · 所需知略 "+row["leastTotalIntelligence"]
                    +" · 内政点 "+((ArrayList)row["costAmounts"])[0]+"、金钱 "+((ArrayList)row["costAmounts"])[1]+" · "+row["dueInterval"]+" 秒");
            }
        }
        GUILayout.Label(message);
        GUILayout.Label("请等队伍返回后领取奖励，完成后回主城查看资源。");
        if (GUILayout.Button("刷新行程")) Send("politic/errantry/getStatus3",new Hashtable(),false);
        if (GUILayout.Button("关闭")) travel = visible = false;
        GUI.DragWindow(new Rect(0,0,window.width,20));
    }
    private void TravelSubmit(int route)
    {
        if (travelData == null) return;
        Hashtable args = new Hashtable(); args["mapId"] = 0; args["operationId"] = Guid.NewGuid().ToString("N");
        if (route >= 0)
        {
            Hashtable trip = travelData["errantry"] as Hashtable;
            if (trip != null && trip.ContainsKey("isActive") && (bool)trip["isActive"]) { message="先领取当前行程的奖励，再出发。";return; }
            object building = travelData["availableBuildingId"];
            if (building == null || Convert.ToString(building)=="") { message="主城没有空闲的交易建筑。";return; }
            args["buildingId"] = Convert.ToString(building); args["errantryId"] = "errantry_"+(route+1).ToString("00000");
        }
        else
        {
            Hashtable trip = travelData["errantry"] as Hashtable;
            if (trip == null || !trip.ContainsKey("journeyId") || !(bool)trip["isActive"]) {message="现在没有进行中的行程。";return;}
            if ((DateTime.UtcNow-new DateTime(1970,1,1)).TotalSeconds < Convert.ToDouble(trip["dueTime"])) {message="队伍还没回来，请等倒计时结束。";return;}
            args["journeyId"] = trip["journeyId"];
        }
        travelRequest = args;
        Send(route>=0?"politic/errantry/send3":"politic/errantry/receive3",args,false);
    }
    private void OnTravelReply(object result)
    {
        busy=false;
        Hashtable body=result as Hashtable;
        if (ReplyFailed(body)) return;
        Hashtable map=body["0"] as Hashtable;
        if(map != null)
        {
            travelData=map;TrackTravel(map["errantry"] as Hashtable);
            Type status=Type("UserStatus");
            object owner=Type("Singleton`1").MakeGenericType(status).GetProperty("Instance").GetValue(null,null);
            status.GetMethod("updateErrantry").Invoke(owner,new object[]{body});
            Send("common/getPlayerParams",new Hashtable(),false);
        }
        else
        {
            if(body.ContainsKey("results"))
            {
                int slots=((Hashtable)body["results"]).Count;
                message="已领取 "+slots+" 名武将的奖励，正在刷新资源。";
            }
            else TrackTravel(body);
            Send("politic/errantry/getStatus3",new Hashtable(),false);
        }
    }
    private void Send(string api, Hashtable args, bool purchase)
    {
        try
        {
            if (!Allowed()) throw new InvalidOperationException("Local-test identity unavailable");
            Type web = Type("WebApiClient");
            object client = UnityEngine.Object.FindObjectOfType(web);
            if (client == null) throw new InvalidOperationException("Log in to the existing local client first");
            string token = (string)web.GetProperty("Token").GetValue(client, null);
            if (String.IsNullOrEmpty(token)) throw new InvalidOperationException("No local session");
            Hashtable parameters = (Hashtable)args.Clone();
            parameters["token"] = token;
            Type responder = web.GetNestedType("Responder");
            Delegate callback = Delegate.CreateDelegate(responder, this,
                api == "common/getPlayerParams" ? "OnStatus" :
                  api == "debug/localPlayerTools" ? "OnPackStatus" :
                  api.StartsWith("politic/errantry/") ? "OnTravelReply" :
                  api.StartsWith("dailymission/") ? "OnDailyReply" :
                api == "debug/localCogTicket" ? "OnCogTicket" :
                api.StartsWith("giganticRaidBoss/") ? "OnGiganticReply" :
                (api == "common/dedicate" || api == "common/getBriefOfNationalPower" || api == "ranking/getBriefOfNationalPower")
                ? "OnNationReply" : "OnReply");
            object format = Enum.Parse(web.GetNestedType("ResponseFormat"), "Json");
            busy = true; buying = purchase; sentApi = api; message = "正在读取本地测试服，请稍等。";
            web.GetMethod("httpCall", BindingFlags.NonPublic | BindingFlags.Instance).Invoke(client,
                new object[] { api, parameters, callback, format });
        }
        catch (Exception error) { busy = false; message = Friendly(error.GetBaseException().Message); }
    }
    private void DrawCog()
    {
        GUILayout.Label("本地登录测试。使用当前角色测试登录流程。");
        GUI.enabled = !busy && originalToken == null;
        if (GUILayout.Button("开始本地登录测试")) Send("debug/localCogTicket",new Hashtable(),false);
        GUI.enabled = !busy;
        if (GUILayout.Button("刷新当前角色")) Send("common/getPlayerParams",new Hashtable(),false);
        GUI.enabled = !busy && originalToken != null;
        if (GUILayout.Button("桌面回退后，恢复原登录"))
        {
            Type web = Type("WebApiClient");
            web.GetProperty("Token").SetValue(UnityEngine.Object.FindObjectOfType(web),originalToken,null);
            Type configs = Type("Configs");
            object config = UnityEngine.Object.FindObjectOfType(configs);
            if (config != null) configs.GetMethod("storeCookie",new Type[] { typeof(string),typeof(int) }).Invoke(config,new object[] { originalToken, (int)DateTime.UtcNow.Subtract(new DateTime(1970,1,1)).TotalSeconds });
            originalToken = null;
            Send("common/getPlayerParams",new Hashtable(),false);
        }
        GUI.enabled = true;
        if (GUILayout.Button("关闭")) visible = false;
        GUILayout.Label(message);
        GUI.DragWindow(new Rect(0,0,window.width,20));
    }
    private void OnCogTicket(object result)
    {
        try
        {
            Hashtable body = (Hashtable)result;
            Type web = Type("WebApiClient");
            originalToken = (string)web.GetProperty("Token").GetValue(UnityEngine.Object.FindObjectOfType(web),null);
            Type keeper = Type("SessionKeeper");
            object owner = UnityEngine.Object.FindObjectOfType(keeper);
            Delegate callback = Delegate.CreateDelegate(keeper.GetNestedType("Callback"),this,"OnCogLogged");
            keeper.GetMethod("debugLoginCog").Invoke(owner,new object[] { body["loginId"],body["password"],callback });
            message = "正在登录本地角色，请稍等。";
        }
        catch (Exception error) { busy = false; message = Friendly(error.GetBaseException().Message); }
    }
    private void OnCogLogged(bool existing)
    {
        message = "已登录本地角色：" + existing;
        Send("common/getPlayerParams",new Hashtable(),false);
    }
    private void DrawGigantic()
    {
        GUILayout.Label("先按 F8 开启巨恶，再到这里报名。这里可查看阶段和连锁。");
        GUILayout.Label(giantStatus);
        GUI.enabled = !busy;
        if (GUILayout.Button("报名巨恶测试场")) Send("giganticRaidBoss/entryGiganticRaidBoss",new Hashtable(),false);
        if (GUILayout.Button("刷新巨恶状态")) Send("giganticRaidBoss/getGiganticRaidBossInformation",new Hashtable(),false);
        GUI.enabled = true;
        if (GUILayout.Button("关闭")) visible = false;
        GUILayout.Label(message);
        GUI.DragWindow(new Rect(0,0,window.width,20));
    }
    private void OnGiganticReply(object result)
    {
        Hashtable body = result as Hashtable;
        busy = false;
        if (ReplyFailed(body)) return;
        if (sentApi == "giganticRaidBoss/entryGiganticRaidBoss") { Send("giganticRaidBoss/getGiganticRaidBossInformation",new Hashtable(),false); return; }
        if (!body.ContainsKey("phase")) { message = "暂时没读到巨恶测试状态，请确认已开启并报名。"; return; }
        giantStatus = "阶段 " + body["phase"] + " · 连锁 " + body["chain"] + " · 首领血量 " + body["hp"];
        message = "巨恶状态已刷新。";
    }
    private void OnNationReply(object result)
    {
        Hashtable body = result as Hashtable;
        if (ReplyFailed(body)) { busy = false; return; }
        if (body.ContainsKey("brief"))
        {
            rankingScore = Convert.ToDouble(((Hashtable)body["brief"])["score"]);
            Send("common/getPlayerParams",new Hashtable(),false);
        }
        else if (body.ContainsKey("gainPoint")) Send("common/getBriefOfNationalPower",new Hashtable(),false);
        else
        {
            dedication = Convert.ToDouble(body["dedication"]);
            power = Convert.ToDouble(body["nationalPower"]);
            Send("ranking/getBriefOfNationalPower",new Hashtable(),false);
        }
    }
    private static string Friendly(string text)
    {
        if (text != null) foreach (char ch in text) if (ch >= '\u3400' && ch <= '\u9fff') return text;
        return "暂时无法完成，请确认本地游戏已进入主城，再刷新重试。";
    }

    private bool ReplyFailed(Hashtable body)
    {
        if (body != null && !System.Object.Equals(body["succeeded"], false) && !body.ContainsKey("errorReason")) return false;
        message = body == null ? "没收到回复，请刷新后再试。" : Friendly(Convert.ToString(body["message"] ?? body["errorReason"]));
        return true;
    }

    private void OnPackStatus(object result)
    {
        busy = false;
        Hashtable body = result as Hashtable;
        if (ReplyFailed(body)) { packName = ""; return; }
        packName = Convert.ToString(body["packName"]);
        packPrice = Convert.ToInt32(body["price"]);
        message = packFeedback ?? (String.IsNullOrEmpty(packName)
            ? "当前没有开放的卡包。需要测试时，返回城下町并在 F8 开启经典卡包。"
            : "卡包和价格已更新。");
        packFeedback = null;
    }

    private void OnReply(object result)
    {
        busy = false;
        Hashtable body = result as Hashtable;
        if (ReplyFailed(body)) return;
        if (body.ContainsKey("ErrorCode")) { packFeedback = "价格刚变了，这次没扣费。请确认新价格后再抽。"; RefreshPack(); return; }
        if (!buying) { Send("common/getPlayerParams", new Hashtable(), false); return; }
        Hashtable credit = body["credit"] as Hashtable;
        Hashtable cards = body["characters"] as Hashtable;
        packFeedback = cards != null && cards.Count > 0 ? "抽到一张武将。请重新打开编成查看。"
            : "武将已发放。如果武将栏已满，请到收件箱领取。";
        if (credit != null) packFeedback += " 剩余小判 " + credit["amount"] + "。";
        Send("common/getPlayerParams", new Hashtable(), false);
    }
    private void OnStatus(object result)
    {
        busy = false;
        try
        {
            Hashtable body = (Hashtable)result;
            Type status = Type("UserStatus");
            object owner = Type("Singleton`1").MakeGenericType(status).GetProperty("Instance").GetValue(null, null);
            status.GetMethod("updateResources").Invoke(owner, new object[] { body["resources"] });
            if (travel && body.ContainsKey("actionPoints")) status.GetMethod("updateActionPoint").Invoke(owner,new object[]{body["actionPoints"]});
            status.GetMethod("updateCharacterCount").Invoke(owner, new object[] { body });
            if (packFeedback != null && !travel && !daily && !national && !gigantic && !cog) { RefreshPack(); return; }
            message = travel ? "行程和主城资源已刷新。"
                : daily ? "每日任务进度和奖励已刷新。"
                : national ? "国力、排名和金钱已刷新。" : "主城资源与武将数量已刷新。";
        }
        catch (Exception error) { message = packFeedback ?? Friendly(error.GetBaseException().Message); }
    }
}
