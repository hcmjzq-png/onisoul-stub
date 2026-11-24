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
        if (!Allowed()) visible = false;
        else if (Input.GetKeyDown(KeyCode.F9)) { visible = national || gigantic || cog || !visible; national = gigantic = cog = false; }
        else if (Input.GetKeyDown(KeyCode.F10)) { visible = !national || !visible; national = true; gigantic = cog = false; }
        else if (Input.GetKeyDown(KeyCode.F11)) { visible = !gigantic || !visible; gigantic = true; national = cog = false; }
        else if (Input.GetKeyDown(KeyCode.F12)) { visible = !cog || !visible; cog = true; national = gigantic = false; }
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
        window = GUI.Window(7909, window, Draw, "Local | F9 pack / F10 nation / F11 gigantic / F12 Cog");
        GUI.depth = prior;
    }
    private void Draw(int id)
    {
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
            status.GetMethod("updateCharacterCount").Invoke(owner, new object[] { body });
            message = national ? "Read back shared national power, ranking and gold balance."
                : "Server readback synchronized HUD and character count. Range " + range
                  + ". Close and reopen native Formation to read inventory.";
        }
        catch (Exception error) { message = error.GetBaseException().Message; }
    }
}
