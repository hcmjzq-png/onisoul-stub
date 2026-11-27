using System;
using System.Collections;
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
        // coroutine. Required for repeatable skill-coin/credit purchases and
        // inheritance whose protective potion can leave the donor alive.
        if (api != "politic/lottery/lot" && api != "politic/errantry/send3" && api != "politic/errantry/receive3" && api != "politic/errantry/call3"
            && api != "deck/powerUpCharacter" && api != "deck/powerUpEquip"
            && api != "deck/gradeUpCharacter" && api != "deck/gradeUpEquip"
            && api != "deck/inheritCharacterSkill" && api != "deck/setSkillcoins" && api != "deck/setSkillSlot") return;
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
    private string giantStatus = "Join the test event first.";
    private double dedication;
    private double power;
    private double rankingScore;
    private Hashtable lastDonation;
    private string range = "rangeA";
    private string message = "Refresh the server price before buying.";
    private Hashtable lastPurchase;
    private Component input;
    private FieldInfo inputField;
    private bool heldInput;
    private bool previousInput;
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
    private void Update()
    {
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
        if (Input.GetKeyDown(KeyCode.F9) || Input.GetKeyDown(KeyCode.F10) || Input.GetKeyDown(KeyCode.F11) || Input.GetKeyDown(KeyCode.F12))
        { travel = daily = false; window = new Rect(620, 40, 580, 310); }
        if (!Allowed()) visible = false;
        else if (Input.GetKeyDown(KeyCode.F9)) { visible = national || gigantic || cog || !visible; national = gigantic = cog = false; }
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
            if (heldInput && input != null) inputField.SetValue(input, previousInput);
            heldInput = false; return;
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
    private int Price() { return range == "rangeA" ? 25 : range == "rangeB" ? 35 : 50; }
    private void OnGUI()
    {
        if (!visible || !Allowed()) return;
        int prior = GUI.depth;
        GUI.depth = -10001;
        window = GUI.Window(7909, window, Draw, daily ? "Daily Missions" : "Local | F9 pack / F10 nation / F11 gigantic / F12 Cog");
        GUI.depth = prior;
    }
    private void Draw(int id)
    {
        if (travel) { DrawTravel(); return; }
        if (daily) { DrawDaily(); return; }
        if (cog) { DrawCog(); return; }
        if (gigantic) { DrawGigantic(); return; }
        if (national) { DrawNation(); return; }
        GUILayout.Label("Local test pool pack10001 / one character / no real payment");
        GUILayout.Label("Original table prices; one purchase per range is local test policy.");
        GUILayout.Label("Current range: " + range + "   Price: " + Price());
        GUI.enabled = !busy;
        if (GUILayout.Button("Refresh server price")) Send("politic/boosterPack/getRemains", new Hashtable(), false);
        if (GUILayout.Button("Buy one test pack (" + Price() + ")"))
        {
            lastPurchase = new Hashtable();
            lastPurchase["boosterPackId"] = "pack10001";
            lastPurchase["quantity"] = 1;
            lastPurchase["cost"] = Price();
            lastPurchase["operationId"] = Guid.NewGuid().ToString("N");
            Send("politic/boosterPack/buy", lastPurchase, true);
        }
        GUI.enabled = !busy && lastPurchase != null;
        if (GUILayout.Button("Retry same purchase (same intent ID)")) Send("politic/boosterPack/buy", lastPurchase, true);
        GUI.enabled = true;
        if (GUILayout.Button("Close")) visible = false;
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
        GUILayout.Label("Daily missions | local rules | 1-4 claim, 5-6 exchange, R refresh, Esc town");
        if (dailyData != null)
        {
            GUILayout.Label("Active points: " + dailyData["point"] + " | Reset 00:00 UTC+8");
            Hashtable missions = dailyData["mission"] as Hashtable;
            string[] ids = { "daily_mission_9", "daily_mission_21", "daily_mission_28", "daily_mission_41" };
            string[] names = { "Draw a soul lottery", "Finish an ordinary PVP battle", "Buy a building draft", "Harvest forestry / farm / refinery" };
            for (int i = 0; i < ids.Length; i++)
            {
                Hashtable row = missions[ids[i]] as Hashtable;
                GUILayout.Label(names[i] + "   " + row["curCount"] + " / " + row["totalCount"] + "   +" + row["getPoint"]);
            }
            DrawDailyRewards("reward", "getDailyMissionReward", false);
            DrawDailyRewards("exchange", "exchangeDailyMissionItem", true);
        }
        GUI.enabled = !busy;
        if (GUILayout.Button("Refresh progress from server")) Send("dailymission/getDailyMission", new Hashtable(), false);
        GUI.enabled = true;
        if (GUILayout.Button("Return to town"))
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
            string name = item == "item11_0000101" ? "Gold" : item == "item11_0000201" ? "Wood" :
                item == "item11_0000301" ? "Food" : item == "item11_0000401" ? "Iron" :
                item == "item07_0010001" ? "Domestic point potion" : "Story point potion";
            if (GUILayout.Button((exchange ? "Exchange " : "Claim ") + name + " x" + row["amount"]
                + " | " + row["point"] + " points" + (claimed ? " | Received" : "")))
            {
                DailySubmit(i,exchange);
            }
        }
        GUI.enabled = true;
    }
    private void OnDailyReply(object result)
    {
        Hashtable body = result as Hashtable;
        if (body == null) { busy = false; message = "Missing daily response"; return; }
        if (body.ContainsKey("daily"))
        {
            dailyData = body["daily"] as Hashtable;
            Send("common/getPlayerParams", new Hashtable(), false);
        }
        else Send("dailymission/getDailyMission", new Hashtable(), false);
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
        GUILayout.Label("Local gold-only / no-war test period. Desktop tool opens the period.");
        GUILayout.Label("Dedication " + dedication + "   National power " + power + "   Ranking score " + rankingScore);
        GUI.enabled = !busy;
        if (GUILayout.Button("Read national power and ranking")) Send("common/getBriefOfNationalPower",new Hashtable(),false);
        if (GUILayout.Button("Donate 1000 gold through normal API"))
        {
            lastDonation = new Hashtable();
            Hashtable article = new Hashtable(); article["item11_0000101"] = 1000;
            lastDonation["category"] = "gold"; lastDonation["article"] = article;
            lastDonation["operationId"] = Guid.NewGuid().ToString("N");
            Send("common/dedicate",lastDonation,false);
        }
        GUI.enabled = !busy && lastDonation != null;
        if (GUILayout.Button("Retry same donation")) Send("common/dedicate",lastDonation,false);
        GUI.enabled = true;
        if (GUILayout.Button("Close")) visible = false;
        GUILayout.Label(message);
        GUI.DragWindow(new Rect(0,0,window.width,20));
    }
    private void DrawTravel()
    {
        GUILayout.Label("Travel commerce | original costs / durations / rewards | local sampling rule v1");
        GUILayout.Label("1-6 depart | C claim | R read back | T retry same intent | Esc return to town");
        if (travelData != null)
        {
            Hashtable trip = travelData["errantry"] as Hashtable;
            GUILayout.Label("Total intelligence: " + travelData["totalIntelligence"]);
            if (trip != null && trip.ContainsKey("journeyId"))
            {
                double due = Convert.ToDouble(trip["dueTime"]);
                double now = (DateTime.UtcNow-new DateTime(1970,1,1)).TotalSeconds;
                GUILayout.Label("Active: " + trip["isActive"] + " | Return in " + Math.Max(0,(int)(due-now)) + " seconds");
            }
            Hashtable options = travelData["options"] as Hashtable;
            if (options != null) for(int i=0;i<6;i++)
            {
                Hashtable row = options["errantry_"+(i+1).ToString("00000")] as Hashtable;
                if (row != null) GUILayout.Label((i+1)+". "+row["nameId"]+" | INT "+row["leastTotalIntelligence"]
                    +" | PP "+((ArrayList)row["costAmounts"])[0]+" + gold "+((ArrayList)row["costAmounts"])[1]+" | "+row["dueInterval"]+"s");
            }
        }
        GUILayout.Label(message);
        GUILayout.Label("Compatibility controls use normal APIs. No timer shortcut or test reward here.");
        if (GUILayout.Button("Read server status")) Send("politic/errantry/getStatus3",new Hashtable(),false);
        if (GUILayout.Button("Close")) travel = visible = false;
        GUI.DragWindow(new Rect(0,0,window.width,20));
    }
    private void TravelSubmit(int route)
    {
        if (travelData == null) return;
        Hashtable args = new Hashtable(); args["mapId"] = 0; args["operationId"] = Guid.NewGuid().ToString("N");
        if (route >= 0)
        {
            Hashtable trip = travelData["errantry"] as Hashtable;
            if (trip != null && trip.ContainsKey("isActive") && (bool)trip["isActive"]) { message="Claim the current journey before departing again.";return; }
            object building = travelData["availableBuildingId"];
            if (building == null || Convert.ToString(building)=="") { message="No idle trade building on the main map.";return; }
            args["buildingId"] = Convert.ToString(building); args["errantryId"] = "errantry_"+(route+1).ToString("00000");
        }
        else
        {
            Hashtable trip = travelData["errantry"] as Hashtable;
            if (trip == null || !trip.ContainsKey("journeyId") || !(bool)trip["isActive"]) {message="No active journey.";return;}
            if ((DateTime.UtcNow-new DateTime(1970,1,1)).TotalSeconds < Convert.ToDouble(trip["dueTime"])) {message="Journey has not returned yet.";return;}
            args["journeyId"] = trip["journeyId"];
        }
        travelRequest = args;
        Send(route>=0?"politic/errantry/send3":"politic/errantry/receive3",args,false);
    }
    private void OnTravelReply(object result)
    {
        busy=false;
        Hashtable body=result as Hashtable;
        if(body == null) {message="Missing travel response";return;}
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
                message="Claimed "+slots+" member results; saved receipt. Refreshing authoritative balances.";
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
                  api.StartsWith("politic/errantry/") ? "OnTravelReply" :
                  api.StartsWith("dailymission/") ? "OnDailyReply" :
                api == "debug/localCogTicket" ? "OnCogTicket" :
                api.StartsWith("giganticRaidBoss/") ? "OnGiganticReply" :
                (api == "common/dedicate" || api == "common/getBriefOfNationalPower" || api == "ranking/getBriefOfNationalPower")
                ? "OnNationReply" : "OnReply");
            object format = Enum.Parse(web.GetNestedType("ResponseFormat"), "Json");
            busy = true; buying = purchase; message = "Waiting for normal HTTP response...";
            web.GetMethod("httpCall", BindingFlags.NonPublic | BindingFlags.Instance).Invoke(client,
                new object[] { api, parameters, callback, format });
        }
        catch (Exception error) { busy = false; message = error.GetBaseException().Message; }
    }
    private void DrawCog()
    {
        GUILayout.Label("Local ticket adapter only. No external Cog password is used.");
        GUI.enabled = !busy && originalToken == null;
        if (GUILayout.Button("Get local ticket and use original Cog login wrapper")) Send("debug/localCogTicket",new Hashtable(),false);
        GUI.enabled = !busy;
        if (GUILayout.Button("Read current role through normal API")) Send("common/getPlayerParams",new Hashtable(),false);
        GUI.enabled = !busy && originalToken != null;
        if (GUILayout.Button("Restore previous client session after desktop rollback"))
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
        if (GUILayout.Button("Close")) visible = false;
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
            message = "Waiting for original Cog wrapper session exchange...";
        }
        catch (Exception error) { busy = false; message = error.GetBaseException().Message; }
    }
    private void OnCogLogged(bool existing)
    {
        message = "Original Cog wrapper logged into existing role: " + existing;
        Send("common/getPlayerParams",new Hashtable(),false);
    }
    private void DrawGigantic()
    {
        GUILayout.Label("Local phase/chain event. No battle, damage or settlement reward.");
        GUILayout.Label(giantStatus);
        GUI.enabled = !busy;
        if (GUILayout.Button("Join through normal gigantic raid API")) Send("giganticRaidBoss/entryGiganticRaidBoss",new Hashtable(),false);
        if (GUILayout.Button("Read normal gigantic raid information")) Send("giganticRaidBoss/getGiganticRaidBossInformation",new Hashtable(),false);
        GUI.enabled = true;
        if (GUILayout.Button("Close")) visible = false;
        GUILayout.Label(message);
        GUI.DragWindow(new Rect(0,0,window.width,20));
    }
    private void OnGiganticReply(object result)
    {
        Hashtable body = result as Hashtable;
        if (body == null) { busy = false; message = "Missing gigantic raid response"; return; }
        if (!body.ContainsKey("phase")) { Send("giganticRaidBoss/getGiganticRaidBossInformation",new Hashtable(),false); return; }
        busy = false;
        giantStatus = "Phase " + body["phase"] + " | Chain " + body["chain"] + " | HP " + body["hp"];
        message = "Read persisted event: " + body["monsterId"] + "; chain seconds " + body["chainTimeLeft"];
    }
    private void OnNationReply(object result)
    {
        Hashtable body = result as Hashtable;
        if (body == null) { busy = false; message = "Missing national power response"; return; }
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
    private void OnReply(object result)
    {
        busy = false;
        Hashtable body = result as Hashtable;
        if (body == null) { message = "Missing response"; return; }
        Hashtable steps = body["creditStepCount"] as Hashtable;
        if (steps != null) range = Convert.ToString(steps["singleRange"]);
        if (body.ContainsKey("ErrorCode")) { message = "Price changed; refreshed without purchase."; return; }
        if (!buying) { Send("common/getPlayerParams", new Hashtable(), false); return; }
        Hashtable credit = body["credit"] as Hashtable;
        Hashtable cards = body["characters"] as Hashtable;
        message = "Purchase acknowledged. Credit " + (credit == null ? "?" : Convert.ToString(credit["amount"]))
            + "; cards in this receipt " + (cards == null ? 0 : cards.Count)
            + ". Close and reopen native Formation to read inventory.";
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
            message = travel ? "Journey and balances read back; town HUD synchronized."
                : daily ? "Progress and rewards read back; town HUD synchronized."
                : national ? "Read back shared national power, ranking and gold balance."
                : "Server readback synchronized HUD and character count. Range " + range
                  + ". Close and reopen native Formation to read inventory.";
        }
        catch (Exception error) { message = error.GetBaseException().Message; }
    }
}
