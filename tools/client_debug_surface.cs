using System;
using System.Collections;
using System.Reflection;
using UnityEngine;

// Local PC tooling. This type is transplanted into Assembly-CSharp by the builder.
// No change to Configs.IsDebugMode, authentication, rewards, or server responses.
public class OniDebugSurface : MonoBehaviour
{
    private static OniDebugSurface instance;
    private static Hashtable nextBattle = new Hashtable();
    private static Hashtable originals = new Hashtable();
    private static string expectedInstance = "__ONI_LOCAL_INSTANCE__";
    private WWW health;
    private bool authorized;
    private bool visible;
    private int tab;
    private int battleTarget;
    private float retryAt;
    private Rect window = new Rect(18, 32, 590, 440);
    private Vector2 scroll;
    private string message = "Checking local-test server...";
    private string output = "";
    private string filter = "";
    private bool errorsOnly;
    private bool keepForNextBattle;
    private Hashtable inputs = new Hashtable();
    private ArrayList mounted = new ArrayList();
    private ArrayList logs = new ArrayList();
    private Application.LogCallback combinedLog;
    private static bool originalLogCallbackAbsent = __ONI_NO_LOG_CALLBACK__;
    private bool ownsTimeScale;
    private float originalTimeScale;
    private Component inputManager;
    private FieldInfo inputField;
    private bool heldInput;
    private bool previousInput;
    private Texture2D windowBackground;
    private GUIStyle windowStyle;
    private GameObject pendingMount;
    private bool fullTestBoss;

    public static bool NativeEnabled(bool original, Component component)
    {
        if (original) return true;
        if (instance == null || !instance.authorized || component == null) return false;
        Transform parent = component.transform;
        while (parent != null)
        {
            if (instance.mounted.Contains(parent.gameObject) || parent.gameObject == instance.pendingMount) return true;
            parent = parent.parent;
        }
        return false;
    }

    public static bool SaveFullTestFile(string path, string extension, string data, Component owner)
    {
        if (NativeEnabled(false, owner)) return false;
        MethodInfo save = ClientType("BattleFullTestFileInfo").GetMethod("save", BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static);
        return (bool)save.Invoke(null, new object[] { path, extension, data });
    }

    public static void Install()
    {
        if (instance != null) return;
        GameObject root = new GameObject("OniDebugSurface.LocalOnly");
        DontDestroyOnLoad(root);
        instance = (OniDebugSurface)root.AddComponent(typeof(OniDebugSurface));
    }

    public static void BeforeBattle(Component environment)
    {
        Install();
        if (!instance.authorized) return;
        foreach (DictionaryEntry pair in nextBattle)
            instance.Write(environment, environment.GetType().GetField((string)pair.Key), pair.Value);
    }

    private static Type ClientType(string name)
    {
        Type found = typeof(OniDebugSurface).Assembly.GetType(name, false);
        if (found != null) return found;
        foreach (Assembly assembly in AppDomain.CurrentDomain.GetAssemblies())
        {
            found = assembly.GetType(name, false);
            if (found != null) return found;
        }
        return null;
    }

    private static Component Find(string name)
    {
        Type type = ClientType(name);
        return type != null && typeof(Component).IsAssignableFrom(type)
            ? UnityEngine.Object.FindObjectOfType(type) as Component : null;
    }

    private void Update()
    {
        if (health == null && Time.realtimeSinceStartup >= retryAt)
        {
            health = new WWW("http://127.0.0.1:18082/client/status");
            retryAt = Time.realtimeSinceStartup + 5;
        }
        if (health != null && (health.isDone || Time.realtimeSinceStartup > retryAt))
        {
            bool wasAuthorized = authorized;
            try { authorized = health.isDone && String.IsNullOrEmpty(health.error) && IsLocalHealth(health.text); }
            catch (Exception error) { authorized = false; Report(error); }
            health.Dispose();
            health = null;
            if (wasAuthorized && !authorized) ResetTools();
            if (!authorized) message = "Local-test identity unavailable. Controls are locked.";
            else if (!wasAuthorized) message = "Ready. Select a tab; F8 hides this window.";
        }
        if (Input.GetKeyDown(KeyCode.F8)) visible = !visible;
        SyncInputBlock();
        if (ownsTimeScale && Find("BattleEnvironment") == null)
        {
            Time.timeScale = originalTimeScale; ownsTimeScale = false;
        }
    }

    private bool IsLocalHealth(string text)
    {
        // Parse the small health object using the game's existing JSON decoder.
        Type json = ClientType("MiniJSON2.Json");
        if (json == null) json = ClientType("MiniJSON");
        if (json == null) json = ClientType("MiniJSON.Json");
        if (json == null) return false;
        MethodInfo decode = json.GetMethod("jsonDecode", BindingFlags.Public | BindingFlags.Static);
        if (decode == null) decode = json.GetMethod("Deserialize", BindingFlags.Public | BindingFlags.Static);
        if (decode == null) return false;
        IDictionary body = decode.Invoke(null, new object[] { text }) as IDictionary;
        return body != null && (string)body["service"] == "onisoul-stub"
            && (string)body["status"] == "up" && (string)body["environment"] == "local-test"
            && (string)body["instance_id"] == expectedInstance;
    }

    private void OnGUI()
    {
        if (!visible) return;
        window.width = Mathf.Min(590, Screen.width - 16);
        window.height = Mathf.Min(440, Screen.height - 16);
        window.x = Mathf.Clamp(window.x, 0, Screen.width - window.width);
        window.y = Mathf.Clamp(window.y, 0, Screen.height - window.height);
        int oldDepth = GUI.depth;
        GUISkin oldSkin = GUI.skin;
        GUI.depth = -10000;
        GUI.skin = null;
        if (windowStyle == null)
        {
            windowBackground = new Texture2D(1, 1, TextureFormat.ARGB32, false);
            windowBackground.SetPixel(0, 0, new Color(0.055f, 0.075f, 0.11f, 1));
            windowBackground.Apply();
            windowStyle = new GUIStyle(GUI.skin.window);
            windowStyle.normal.background = windowBackground;
            windowStyle.onNormal.background = windowBackground;
        }
        window = GUI.Window(7808, window, Draw, "OniSoul local debug  |  F8 show / hide", windowStyle);
        GUI.skin = oldSkin;
        GUI.depth = oldDepth;
    }

    private void SyncInputBlock()
    {
        for (int i = mounted.Count - 1; i >= 0; i--)
            if ((GameObject)mounted[i] == null) mounted.RemoveAt(i);
        if (!visible && mounted.Count == 0) { ReleaseInput(); return; }
        if (inputManager == null)
        {
            inputManager = Find("UIManager");
            inputField = inputManager != null ? inputManager.GetType().GetField("blockInput") : null;
            heldInput = false;
        }
        if (inputField == null) return;
        if (!heldInput) { previousInput = (bool)inputField.GetValue(inputManager); heldInput = true; }
        else if (!(bool)inputField.GetValue(inputManager)) previousInput = false;
        inputField.SetValue(inputManager, true);
    }

    private void ReleaseInput()
    {
        if (heldInput && inputManager != null && (bool)inputField.GetValue(inputManager))
            inputField.SetValue(inputManager, previousInput);
        heldInput = false;
        inputManager = null; inputField = null;
    }

    private void Draw(int id)
    {
        GUILayout.BeginHorizontal();
        GUILayout.Label(authorized ? "LOCAL TEST / verified" : "LOCAL TEST / locked");
        if (GUILayout.Button("Restore tools", GUILayout.Width(105))) ResetTools();
        if (GUILayout.Button("Close", GUILayout.Width(55))) visible = false;
        GUILayout.EndHorizontal();
        int selected = GUILayout.Toolbar(tab, new string[] { "Battle", "City", "Test windows", "Logs" });
        if (selected != tab) { tab = selected; scroll = Vector2.zero; }
        bool enabled = GUI.enabled;
        GUI.enabled = authorized;
        scroll = GUILayout.BeginScrollView(scroll, GUILayout.Height(window.height - 105));
        try
        {
            if (tab == 0) DrawBattle();
            if (tab == 1) DrawCity();
            if (tab == 2) DrawTests();
            if (tab == 3) DrawLogs();
        }
        catch (Exception error) { Report(error); }
        GUILayout.EndScrollView();
        GUI.enabled = enabled;
        GUILayout.Label(message);
        GUI.DragWindow(new Rect(0, 0, window.width, 18));
    }

    private void DrawBattle()
    {
        GUILayout.Label("D = native battle log / slow motion / replay buttons");
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("Battle buttons")) ToggleBattleButtons();
        if (GUILayout.Button("Slow x0.005")) SetSpeed(0.005f);
        if (GUILayout.Button("Normal x1")) SetSpeed(1);
        if (GUILayout.Button("Dump battle log")) DumpBattleLog();
        GUILayout.EndHorizontal();
        battleTarget = GUILayout.Toolbar(battleTarget, new string[] { "Environment", "Boss", "Bot" });
        string name = new string[] { "BattleEnvironment", "BattleDebugBossInfo", "BattleDebugBotInfo" }[battleTarget];
        Component component = Find(name);
        if (battleTarget == 0)
        {
            keepForNextBattle = GUILayout.Toggle(keepForNextBattle, "Keep edited fields for next battle");
            GUILayout.Label("useFullDebug bypasses battle HTTP and rewards. Set before entering a battle.");
            if (GUILayout.Button("Clear next-battle overrides")) { nextBattle.Clear(); inputs.Clear(); }
        }
        GUILayout.Label(component == null ? name + " / no active scene object" : name + " / active");
        if (component != null || battleTarget == 0) EditFields(ClientType(name), component);
        GUILayout.Label("PC DataCreator exposes getDebugLogManager; create / setupRound are absent.");
        fullTestBoss = GUILayout.Toggle(fullTestBoss, "FullTest isBoss");
        if (GUILayout.Button("Generate FullTest feed")) CreateFullTestFeed();
        if (GUILayout.Button("Create boss info")) InvokeOn("BattleDebugBossInfo", "create");
        if (!String.IsNullOrEmpty(output)) GUILayout.TextArea(output, GUILayout.MinHeight(60));
    }

    private void EditFields(Type type, Component component)
    {
        if (type == null) { GUILayout.Label("Type missing from this PC build"); return; }
        foreach (FieldInfo field in type.GetFields(BindingFlags.Public | BindingFlags.Instance))
        {
            Type valueType = field.FieldType;
            if (valueType != typeof(bool) && valueType != typeof(int) && valueType != typeof(float)
                && valueType != typeof(string) && !valueType.IsEnum) continue;
            object current = component != null ? field.GetValue(component)
                : nextBattle.Contains(field.Name) ? nextBattle[field.Name]
                : valueType == typeof(string) ? "" : Activator.CreateInstance(valueType);
            GUILayout.BeginHorizontal();
            GUILayout.Label(field.Name, GUILayout.Width(210));
            object updated = current;
            if (valueType == typeof(bool)) updated = GUILayout.Toggle((bool)current, "");
            else if (valueType.IsEnum)
            {
                string[] names = Enum.GetNames(valueType);
                int index = Array.IndexOf(names, current.ToString());
                if (GUILayout.Button(current.ToString())) updated = Enum.Parse(valueType, names[(index + 1) % names.Length]);
            }
            else
            {
                string key = (component != null ? component.GetInstanceID().ToString() : "next") + field.Name;
                string value = inputs.Contains(key) ? (string)inputs[key] : Convert.ToString(current, System.Globalization.CultureInfo.InvariantCulture);
                value = GUILayout.TextField(value);
                inputs[key] = value;
                if (GUILayout.Button("Set", GUILayout.Width(40)))
                {
                    try { updated = Convert.ChangeType(value, valueType, System.Globalization.CultureInfo.InvariantCulture); }
                    catch (Exception error) { Report(error); }
                }
            }
            if (!System.Object.Equals(current, updated))
            {
                if (component != null) Write(component, field, updated);
                if (battleTarget == 0 && (keepForNextBattle || component == null)) nextBattle[field.Name] = updated;
                message = field.Name + " = " + updated;
            }
            GUILayout.EndHorizontal();
        }
        if (component == null) return;
        foreach (PropertyInfo property in type.GetProperties(BindingFlags.Public | BindingFlags.Instance | BindingFlags.DeclaredOnly))
        {
            if (!property.PropertyType.IsEnum || property.GetGetMethod() == null || property.GetSetMethod() == null
                || property.GetIndexParameters().Length != 0) continue;
            object current = property.GetValue(component, null);
            GUILayout.BeginHorizontal();
            GUILayout.Label(property.Name, GUILayout.Width(210));
            if (GUILayout.Button(current.ToString()))
            {
                string[] names = Enum.GetNames(property.PropertyType);
                object value = Enum.Parse(property.PropertyType, names[(Array.IndexOf(names, current.ToString()) + 1) % names.Length]);
                string key = component.GetInstanceID() + ":property:" + property.Name;
                if (!originals.Contains(key)) originals[key] = new object[] { component, property, current };
                property.SetValue(component, value, null);
                message = property.Name + " = " + value;
            }
            GUILayout.EndHorizontal();
        }
    }

    private void Write(Component target, FieldInfo field, object value)
    {
        string key = target.GetInstanceID() + ":" + field.Name;
        if (!originals.Contains(key)) originals[key] = new object[] { target, field, field.GetValue(target) };
        field.SetValue(target, value);
    }

    private void ToggleBattleButtons()
    {
        Component buttons = Find("BattleTestButtons");
        if (buttons == null) throw new InvalidOperationException("Enter a battle first.");
        FieldInfo show = buttons.GetType().GetField("bShowDebugButton", BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance);
        if (show == null) throw new MissingFieldException("BattleTestButtons.bShowDebugButton");
        Write(buttons, show, !(bool)show.GetValue(buttons));
        visible = false;
    }

    private void SetSpeed(float speed)
    {
        if (Find("BattleEnvironment") == null) throw new InvalidOperationException("Enter a battle first.");
        if (!ownsTimeScale) { originalTimeScale = Time.timeScale; ownsTimeScale = true; }
        Time.timeScale = speed;
        message = "Time scale = " + speed;
    }

    private void DumpBattleLog()
    {
        Component environment = Find("BattleEnvironment");
        if (environment == null) throw new InvalidOperationException("Enter a battle first.");
        object manager = environment.GetType().GetMethod("getLogManager").Invoke(environment, null);
        if (manager == null) throw new InvalidOperationException("No battle log yet.");
        output = Convert.ToString(manager.GetType().GetMethod("getBattleLogs").Invoke(manager, null));
        message = "Read native executeBattle log. Replay is in the native battle buttons.";
    }

    private void DrawCity()
    {
        GUILayout.Label("Original client editors. Writes use normal session / local debug guards.");
        GUILayout.Label("Close an editor here before opening another one.");
        string[] types = { "PoliticDebugConstructionMenu", "PoliticDebugProductMenu", "PoliticDebugFarmMenu",
            "PoliticDebugInventoryMenu", "PoliticDebugCardSetMenu", "PoliticDebugErrorMenu",
            "DebugMakeEquip", "DebugFindItemInfo", "DebugMakeCharacter" };
        foreach (string type in types) MountRow(type, "PoliticMap");
    }

    private void DrawTests()
    {
        GUILayout.Label("Original test windows; missing scene dependencies are reported below.");
        string[] types = { "ScriptDebugPlayer", "NavigatorTestWindow", "SETestWindow", "BGMTestWindow",
            "SoundTestMenu", "AssetTest", "BoardTest", "mypageTestWindow", "testInputText", "BattleFullTestScene" };
        foreach (string type in types) MountRow(type, null);
        GUILayout.BeginHorizontal();
        foreach (string method in new string[] { "test01", "test02", "test03" })
            if (GUILayout.Button("BattleSandbox." + method)) InvokeOn("BattleSandbox", method);
        GUILayout.EndHorizontal();
    }

    private void MountRow(string typeName, string hostName)
    {
        Type type = ClientType(typeName);
        Component active = Find(typeName);
        GUILayout.BeginHorizontal();
        GUILayout.Label(typeName, GUILayout.Width(290));
        bool enabled = GUI.enabled;
        GUI.enabled = enabled && type != null && typeof(Component).IsAssignableFrom(type)
            && (hostName == null || Find(hostName) != null);
        if (GUILayout.Button(active != null ? "Close" : "Open"))
        {
            if (active != null)
            {
                if (!mounted.Contains(active.gameObject)) throw new InvalidOperationException("Scene-owned component; kept intact.");
                // Awake of the three maker hosts creates an additional GUI component.
                GameObject child = active.gameObject;
                mounted.Remove(child);
                Destroy(child);
            }
            else Open(type, hostName);
        }
        GUI.enabled = enabled;
        GUILayout.EndHorizontal();
    }

    private void Open(Type type, string hostName)
    {
        Component host = hostName != null ? Find(hostName) : null;
        GameObject child = new GameObject("OniDebugTool." + type.Name);
        if (host != null) child.transform.parent = host.transform;
        Component component;
        pendingMount = child;
        try { component = child.AddComponent(type); }
        finally { pendingMount = null; }
        mounted.Add(child);
        if (type.Name == "BattleFullTestScene")
        {
            MethodInfo setCallback = type.GetMethod("setDecideCallback");
            Type callbackType = setCallback.GetParameters()[0].ParameterType;
            setCallback.Invoke(component, new object[] { Delegate.CreateDelegate(callbackType, this, "FullTestSelected") });
        }
        // Maker Awake creates a separate Menu GameObject. Own that object too,
        // so Close/Restore removes both halves of the original tool.
        if (type.Name == "DebugMakeEquip" || type.Name == "DebugFindItemInfo" || type.Name == "DebugMakeCharacter")
        {
            foreach (FieldInfo field in type.GetFields(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance))
            {
                Component menu = field.GetValue(component) as Component;
                if (menu != null && menu.GetType().Name == type.Name + "Menu") menu.transform.parent = child.transform;
            }
        }
        if (host != null)
        {
            foreach (MethodInfo method in type.GetMethods(BindingFlags.Public | BindingFlags.Instance))
            {
                ParameterInfo[] args = method.GetParameters();
                if (method.Name == "setup" && args.Length == 1 && args[0].ParameterType.IsInstanceOfType(host))
                    method.Invoke(component, new object[] { host });
            }
        }
        message = "Opened " + type.Name + ". Close it here when finished.";
    }

    private void InvokeOn(string type, string method)
    {
        Component target = Find(type);
        if (target == null) throw new InvalidOperationException(type + " requires its original scene.");
        MethodInfo call = target.GetType().GetMethod(method, BindingFlags.Public | BindingFlags.Instance, null, Type.EmptyTypes, null);
        if (call == null) throw new MissingMethodException(type + "." + method);
        object result = call.Invoke(target, null);
        output = Describe(result, 0);
        message = "Called " + type + "." + method;
    }

    private void CreateFullTestFeed()
    {
        Type selector = ClientType("BattleFullTestScene");
        MethodInfo get = selector != null ? selector.GetMethod("getDataHash", BindingFlags.Public | BindingFlags.Static) : null;
        IDictionary selected = get != null ? get.Invoke(null, null) as IDictionary : null;
        if (selected == null || selected.Count == 0)
        {
            if (selector == null) throw new MissingMemberException("BattleFullTestScene");
            if (Find("BattleFullTestScene") == null) Open(selector, null);
            message = "Choose FullTest participants in the native window first. F8 hides this console.";
            return;
        }
        Type type = ClientType("BattleFullTest");
        MethodInfo create = type != null ? type.GetMethod("createFeed", BindingFlags.Public | BindingFlags.Instance, null, new Type[] { typeof(bool) }, null) : null;
        if (create == null) throw new MissingMethodException("BattleFullTest.createFeed");
        output = Describe(create.Invoke(Activator.CreateInstance(type), new object[] { fullTestBoss }), 0);
        message = "Generated local BattleFullTest feed; no battle HTTP was sent.";
    }

    public void FullTestSelected()
    {
        try { CreateFullTestFeed(); }
        catch (Exception error) { Report(error); }
        Component selector = Find("BattleFullTestScene");
        if (selector != null && mounted.Contains(selector.gameObject))
        {
            mounted.Remove(selector.gameObject);
            Destroy(selector.gameObject);
        }
        visible = true;
    }

    private static string Describe(object value, int depth)
    {
        if (value == null) return "(no return value)";
        IDictionary table = value as IDictionary;
        if (table == null || depth > 2) return value.ToString();
        string text = "";
        foreach (DictionaryEntry pair in table)
        {
            if (text.Length > 12000) return text + "\n... truncated";
            text += pair.Key + ": " + Describe(pair.Value, depth + 1) + "\n";
        }
        return text;
    }

    private void DrawLogs()
    {
        GUILayout.BeginHorizontal();
        if (GUILayout.Button(combinedLog == null ? "Capture Unity logs" : "Stop capture")) ToggleLogCapture();
        if (GUILayout.Button("Clear view")) logs.Clear();
        errorsOnly = GUILayout.Toggle(errorsOnly, "Warnings / errors only");
        GUILayout.EndHorizontal();
        filter = GUILayout.TextField(filter);
        foreach (object row in logs)
        {
            object[] entry = (object[])row;
            string text = (string)entry[1];
            if (errorsOnly && (LogType)entry[0] == LogType.Log) continue;
            if (filter.Length > 0 && text.IndexOf(filter, StringComparison.OrdinalIgnoreCase) < 0) continue;
            GUILayout.Label(text);
        }
        if (logs.Count == 0) GUILayout.Label("128-entry ring buffer. Waiting for Unity log messages.");
    }

    private void ToggleLogCapture()
    {
        if (combinedLog != null)
        {
            Application.RegisterLogCallback(null);
            combinedLog = null;
            return;
        }
        if (!originalLogCallbackAbsent) throw new InvalidOperationException("Original bundle uses a log callback; kept intact.");
        combinedLog = new Application.LogCallback(Capture);
        Application.RegisterLogCallback(combinedLog);
        Debug.Log("OniDebugSurface log capture started.");
    }

    private void Capture(string text, string stack, LogType kind)
    {
        if (logs.Count >= 128) logs.RemoveAt(0);
        logs.Add(new object[] { kind, kind + ": " + text + (kind == LogType.Log ? "" : "\n" + stack) });
    }

    private void Report(Exception error)
    {
        if (error is TargetInvocationException && error.InnerException != null) error = error.InnerException;
        message = error.GetType().Name + ": " + error.Message;
    }

    private void ResetTools()
    {
        nextBattle.Clear(); inputs.Clear();
        foreach (object value in originals.Values)
        {
            object[] entry = (object[])value;
            Component target = (Component)entry[0];
            if (target != null)
            {
                FieldInfo field = entry[1] as FieldInfo;
                if (field != null) field.SetValue(target, entry[2]);
                else ((PropertyInfo)entry[1]).SetValue(target, entry[2], null);
            }
        }
        originals.Clear();
        foreach (GameObject child in mounted) if (child != null) Destroy(child);
        mounted.Clear();
        if (ownsTimeScale) { Time.timeScale = originalTimeScale; ownsTimeScale = false; }
        if (combinedLog != null) ToggleLogCapture();
        message = "Tool fields, mounted components, time scale and log callback restored.";
    }

    private void OnDestroy()
    {
        ResetTools();
        ReleaseInput();
        if (windowBackground != null) Destroy(windowBackground);
        if (health != null) health.Dispose();
        instance = null;
    }
}
