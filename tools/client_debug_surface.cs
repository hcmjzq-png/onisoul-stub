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
    private Rect window = new Rect(24, 32, 650, 510);
    private Vector2 scroll;
    private string message = "正在检查本地测试服，请稍等。";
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
    private string confirmAction;
    private string confirmText;
    private string pendingAction;
    private float actionDeadline;

    public static bool PlayerPanelOpen()
    {
        return (instance != null && instance.visible) || Input.GetKeyDown(KeyCode.F8);
    }

    public static bool ChatToggleKey(KeyCode key)
    {
        return Input.GetKeyDown(key) && (Input.GetKey(KeyCode.LeftShift) || Input.GetKey(KeyCode.RightShift));
    }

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
            if (wasAuthorized && !authorized) { pendingAction = null; confirmAction = null; ResetTools(); }
            if (!authorized) message = "没有连上本地测试服。先确认本地游戏已启动。";
            else if (!wasAuthorized) message = "本地测试服已连接。进入主城后就能使用常用操作。";
        }
        if (Input.GetKeyDown(KeyCode.F8))
        {
            if (visible) ClosePanel();
            else
            {
                Type paid = ClientType("OniPaidPackCompat");
                MethodInfo close = paid != null ? paid.GetMethod("CloseForPlayerTools") : null;
                if (close != null) close.Invoke(null, null);
                visible = true;
            }
        }
        else if (visible && Input.GetKeyDown(KeyCode.Escape))
        {
            if (confirmAction != null) confirmAction = null;
            else ClosePanel();
        }
        if (pendingAction != null && Time.realtimeSinceStartup >= actionDeadline)
        {
            pendingAction = null;
            message = "还没收到本地测试服回复。先回游戏查看是否到账，再决定要不要重试。";
        }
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
        window.width = Mathf.Min(650, Screen.width - 16);
        window.height = Mathf.Min(510, Screen.height - 16);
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
        window = GUI.Window(7808, window, Draw, "鬼武者魂 · 本地测试工具", windowStyle);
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
        bool enabled = GUI.enabled;
        bool asking = confirmAction != null;
        GUILayout.BeginHorizontal();
        GUILayout.Label(authorized ? "本地测试服在线" : "本地测试服未连接");
        GUI.enabled = enabled && !asking;
        if (GUILayout.Button("还原游戏内设置", GUILayout.Width(140))) Ask("restoreTools", "还原战斗与窗口设置？已发到存档里的补给和卡牌会保留。");
        GUI.enabled = enabled;
        if (GUILayout.Button("关闭（F8）", GUILayout.Width(105))) ClosePanel();
        GUILayout.EndHorizontal();
        GUI.enabled = enabled && !asking;
        int selected = GUILayout.Toolbar(tab, new string[] { "常用操作", "战斗", "主城", "细项工具", "故障记录" });
        if (selected != tab) { tab = selected; scroll = Vector2.zero; }
        GUI.enabled = enabled && authorized && !asking;
        scroll = GUILayout.BeginScrollView(scroll, GUILayout.Height(window.height - 125));
        try
        {
            if (tab == 0) DrawPlayerTools();
            if (tab == 1) DrawBattle();
            if (tab == 2) DrawCity();
            if (tab == 3) DrawTests();
            if (tab == 4) DrawLogs();
        }
        catch (Exception error) { Report(error); }
        GUILayout.EndScrollView();
        GUI.enabled = enabled;
        if (!asking) GUILayout.Label(message);
        else
        {
            GUILayout.Label(confirmText);
            GUILayout.BeginHorizontal();
            if (GUILayout.Button("取消")) confirmAction = null;
            if (GUILayout.Button("确认执行") && confirmAction != null)
            {
                string action = confirmAction;
                confirmAction = null;
                if (action == "restoreTools") ResetTools();
                else SendPlayerAction(action, true);
            }
            GUILayout.EndHorizontal();
        }
        GUI.DragWindow(new Rect(0, 0, window.width, 18));
    }

    private void ClosePanel()
    {
        visible = false;
        confirmAction = null;
    }

    private void Ask(string action, string text)
    {
        confirmAction = action;
        confirmText = text;
    }

    private void DrawPlayerTools()
    {
        GUILayout.Label("F8 或 Esc 关闭 · 主城 F9 单抽 · F7 每日任务 · F11 巨恶报名");
        GUILayout.Label("Shift + F9 显隐聊天。聊天默认收起。");
        bool inTown = InTown();
        if (!inTown) GUILayout.Label("进入主城后就能操作。正在战斗时可切到「战斗」页。");
        bool enabled = GUI.enabled;
        GUI.enabled = enabled && inTown && pendingAction == null;
        if (GUILayout.Button("一键补给：补满资源、七色魂和三种行动点")) SendPlayerAction("refill", false);
        GUILayout.Label("回主城看资源和点数，小判补到至少一万，打开鬼签看各色魂。");
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("开启经典卡包「天下布武‧壹」")) SendPlayerAction("classicOpen", false);
        if (GUILayout.Button("关闭经典卡包")) SendPlayerAction("classicClose", false);
        GUILayout.EndHorizontal();
        GUILayout.Label("开启后关掉本工具，回主城按 F9 即可单抽。");
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("准备恶鬼罗刹")) SendPlayerAction("raidOpen", false);
        if (GUILayout.Button("重开恶鬼罗刹")) Ask("raidRestart", "这会撤回本轮战果和奖励。确定重开？");
        if (GUILayout.Button("开启巨恶测试")) SendPlayerAction("giantOpen", false);
        if (GUILayout.Button("重开巨恶测试")) Ask("giantRestart", "会清除这场巨恶的报名、阶段和连锁。确定重开？");
        GUILayout.EndHorizontal();
        GUILayout.Label("回主城重进恶鬼罗刹，或按 F11 去巨恶测试场报名。");
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("开放巡检前两话")) SendPlayerAction("storyOpen", false);
        if (GUILayout.Button("清空巡检进度")) Ask("storyReset", "会清除巡检进度和临时解锁。确定清空？");
        GUILayout.EndHorizontal();
        GUILayout.Label("回主城重开物语查看。搜武将、撤回存档改动请用桌面工具。");
        GUI.enabled = enabled;
    }

    private static bool InTown()
    {
        Component scene = Find("StreamingSceneChanger");
        return scene != null && Convert.ToString(scene.GetType().GetProperty("SceneName").GetValue(scene, null)) == "politic";
    }

    private void SendPlayerAction(string action, bool confirmed)
    {
        if (!authorized || !InTown() || pendingAction != null) return;
        Hashtable args = new Hashtable();
        args["action"] = action;
        args["confirmed"] = confirmed;
        string nonce = Guid.NewGuid().ToString("N");
        args["requestId"] = nonce;
        pendingAction = nonce;
        actionDeadline = Time.realtimeSinceStartup + 12;
        message = "正在处理，请稍等。";
        try { CallLocal("debug/localPlayerTools", args, "PlayerActionReply"); }
        catch (Exception error) { pendingAction = null; Report(error); }
    }

    private void CallLocal(string api, Hashtable args, string callback)
    {
        Type web = ClientType("WebApiClient");
        Component client = Find("WebApiClient");
        string token = client == null ? null : (string)web.GetProperty("Token").GetValue(client, null);
        if (String.IsNullOrEmpty(token)) throw new InvalidOperationException("请先登录本地游戏并进入主城。");
        args["token"] = token;
        Delegate responder = Delegate.CreateDelegate(web.GetNestedType("Responder"), this, callback);
        object format = Enum.Parse(web.GetNestedType("ResponseFormat"), "Json");
        web.GetMethod("httpCall", BindingFlags.NonPublic | BindingFlags.Instance).Invoke(client,
            new object[] { api, args, responder, format });
    }

    public void PlayerActionReply(object result)
    {
        Hashtable body = result as Hashtable;
        if (!authorized || pendingAction == null || body == null) return;
        if (!Equals(body["requestId"], pendingAction)) return;
        pendingAction = null;
        message = Convert.ToString(body["message"]);
        if (String.IsNullOrEmpty(message)) message = "本地测试服没说明结果，请回主城看看后再试。";
    }

    private void DrawBattle()
    {
        GUILayout.Label("进入战斗后可按 D 打开原战斗按钮；回放不会重新结算。");
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("打开战斗按钮")) ToggleBattleButtons();
        if (GUILayout.Button("极慢播放")) SetSpeed(0.005f);
        if (GUILayout.Button("恢复一倍速")) SetSpeed(1);
        if (GUILayout.Button("查看战斗记录")) DumpBattleLog();
        GUILayout.EndHorizontal();
        battleTarget = GUILayout.Toolbar(battleTarget, new string[] { "战斗设置", "首领设置", "练习对手" });
        string name = new string[] { "BattleEnvironment", "BattleDebugBossInfo", "BattleDebugBotInfo" }[battleTarget];
        Component component = Find(name);
        if (battleTarget == 0)
        {
            keepForNextBattle = GUILayout.Toggle(keepForNextBattle, "下场战斗继续用这些设置");
            GUILayout.Label("离线模拟要在进战斗前开启。这种战斗只在本机演练，没有结算奖励。");
            if (GUILayout.Button("清除下场战斗设置")) { nextBattle.Clear(); inputs.Clear(); message = "已清除下场战斗的临时设置。"; }
        }
        GUILayout.Label(component == null ? "当前场景没有实时设置。" : "正在查看当前场景的设置。");
        if (component != null || battleTarget == 0) EditFields(ClientType(name), component);
        fullTestBoss = GUILayout.Toggle(fullTestBoss, "用首领模式演练");
        if (GUILayout.Button("生成离线演练结果")) CreateFullTestFeed();
        if (GUILayout.Button("生成首领设置")) InvokeOn("BattleDebugBossInfo", "create");
        if (!String.IsNullOrEmpty(output)) GUILayout.TextArea(output, GUILayout.MinHeight(60));
    }

    private static string FieldLabel(string name)
    {
        switch (name)
        {
            case "debugBattleMode": return "演练模式";
            case "useFullDebug": return "离线模拟战斗";
            case "dataFromFile": return "从文件读入演练数据";
            case "dumpEvents": return "保存事件记录";
            case "useBossSkillDebug": return "测试首领技能";
            case "useFriendDebug": return "测试好友参战";
            case "onDebugButtons": return "显示战斗按钮";
            case "allDebugOutput": return "显示所有调试记录";
            case "useDummyDebugData": return "使用示例数据";
            case "useFileDirectly": return "直接使用文件数据";
            case "useOldVersion0": return "使用旧版演练设置";
            case "onlyWarningAndError": return "只记录警告和错误";
            case "showName": return "显示名称";
            case "soundOff": return "关闭战斗音效";
            case "debug_flow": return "记录战斗流程";
            case "debug_Result": return "记录战果";
            case "debug_TextureLoad": return "记录画面素材加载";
            case "debug_Process": return "记录战斗过程";
            case "debug_ProcessDump": return "保存完整战斗过程";
            case "debug_Process2": return "记录第二类战斗过程";
            case "bNotUseVoice": return "关闭语音";
            case "bSkipModeEnable": return "允许跳过演出";
            case "useAtk": return "自定首领攻击";
            case "atk": return "首领攻击";
            case "useDef": return "自定首领防御";
            case "def": return "首领防御";
            case "useIntel": return "自定首领知略";
            case "intel": return "首领知略";
            case "useBoss": return "指定首领";
            case "monsterId": return "首领编号";
            case "useReward": return "指定演练奖品";
            case "rewardId": return "演练奖品编号";
            case "useBot": return "使用练习对手";
            case "botId": return "练习对手编号";
            default: return name.StartsWith("debugOut_") ? "附加记录第 " + name.Substring(9) + " 项" : "客户端附加设置";
        }
    }

    private static string EnumLabel(object value)
    {
        string name = Convert.ToString(value);
        if (name == "None") return "默认";
        if (name == "VS") return "对战";
        if (name == "Boss") return "首领";
        return "选项 " + ((Enum)value).ToString("D");
    }

    private void EditFields(Type type, Component component)
    {
        if (type == null) { GUILayout.Label("当前客户端没有这项工具。"); return; }
        foreach (FieldInfo field in type.GetFields(BindingFlags.Public | BindingFlags.Instance))
        {
            Type valueType = field.FieldType;
            if (valueType != typeof(bool) && valueType != typeof(int) && valueType != typeof(float)
                && valueType != typeof(string) && !valueType.IsEnum) continue;
            object current = component != null ? field.GetValue(component)
                : nextBattle.Contains(field.Name) ? nextBattle[field.Name]
                : valueType == typeof(string) ? "" : Activator.CreateInstance(valueType);
            GUILayout.BeginHorizontal();
            GUILayout.Label(FieldLabel(field.Name), GUILayout.Width(210));
            object updated = current;
            if (valueType == typeof(bool)) updated = GUILayout.Toggle((bool)current, "");
            else if (valueType.IsEnum)
            {
                string[] names = Enum.GetNames(valueType);
                int index = Array.IndexOf(names, current.ToString());
                if (GUILayout.Button(EnumLabel(current))) updated = Enum.Parse(valueType, names[(index + 1) % names.Length]);
            }
            else
            {
                string key = (component != null ? component.GetInstanceID().ToString() : "next") + field.Name;
                string value = inputs.Contains(key) ? (string)inputs[key] : Convert.ToString(current, System.Globalization.CultureInfo.InvariantCulture);
                value = GUILayout.TextField(value);
                inputs[key] = value;
                if (GUILayout.Button("应用", GUILayout.Width(55)))
                {
                    try { updated = Convert.ChangeType(value, valueType, System.Globalization.CultureInfo.InvariantCulture); }
                    catch (Exception error) { Report(error); }
                }
            }
            if (!System.Object.Equals(current, updated))
            {
                if (component != null) Write(component, field, updated);
                if (battleTarget == 0 && (keepForNextBattle || component == null)) nextBattle[field.Name] = updated;
                message = "已应用：" + FieldLabel(field.Name) + "。";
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
            GUILayout.Label(FieldLabel(property.Name), GUILayout.Width(210));
            if (GUILayout.Button(EnumLabel(current)))
            {
                string[] names = Enum.GetNames(property.PropertyType);
                object value = Enum.Parse(property.PropertyType, names[(Array.IndexOf(names, current.ToString()) + 1) % names.Length]);
                string key = component.GetInstanceID() + ":property:" + property.Name;
                if (!originals.Contains(key)) originals[key] = new object[] { component, property, current };
                property.SetValue(component, value, null);
                message = "已应用：" + FieldLabel(property.Name) + "。";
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
        if (buttons == null) throw new InvalidOperationException("请先进入一场战斗。");
        FieldInfo show = buttons.GetType().GetField("bShowDebugButton", BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance);
        if (show == null) throw new MissingFieldException("BattleTestButtons.bShowDebugButton");
        Write(buttons, show, !(bool)show.GetValue(buttons));
        ClosePanel();
    }

    private void SetSpeed(float speed)
    {
        if (Find("BattleEnvironment") == null) throw new InvalidOperationException("请先进入一场战斗。");
        if (!ownsTimeScale) { originalTimeScale = Time.timeScale; ownsTimeScale = true; }
        Time.timeScale = speed;
        message = speed == 1 ? "已恢复一倍速。" : "已开启极慢播放，关闭工具后可继续观看。";
    }

    private void DumpBattleLog()
    {
        Component environment = Find("BattleEnvironment");
        if (environment == null) throw new InvalidOperationException("请先进入一场战斗。");
        object manager = environment.GetType().GetMethod("getLogManager").Invoke(environment, null);
        if (manager == null) throw new InvalidOperationException("这场战斗暂时还没有记录。");
        output = Convert.ToString(manager.GetType().GetMethod("getBattleLogs").Invoke(manager, null));
        message = "已读到战斗记录。要看回放，请打开战斗按钮。";
    }

    private void DrawCity()
    {
        GUILayout.Label("回到主城后可打开这些原游戏窗口。用完一项再打开下一项。");
        string[] types = { "PoliticDebugConstructionMenu", "PoliticDebugProductMenu", "PoliticDebugFarmMenu",
            "PoliticDebugInventoryMenu", "PoliticDebugCardSetMenu", "PoliticDebugErrorMenu",
            "DebugMakeEquip", "DebugFindItemInfo", "DebugMakeCharacter" };
        string[] names = { "建筑", "生产", "农田", "背包", "编成", "错误提示", "生成装备", "找物品", "生成武将" };
        for (int i = 0; i < types.Length; i++) MountRow(types[i], names[i], "PoliticMap");
    }

    private void DrawTests()
    {
        GUILayout.Label("这些是原游戏的细项工具。暂时打不开时，请先进入对应场景。");
        string[] types = { "ScriptDebugPlayer", "NavigatorTestWindow", "SETestWindow", "BGMTestWindow",
            "SoundTestMenu", "AssetTest", "BoardTest", "mypageTestWindow", "testInputText", "BattleFullTestScene" };
        string[] names = { "剧情演出", "军师", "效果音", "背景音乐", "音效菜单", "资源查看", "棋盘", "我的资料", "文字输入", "选择演练队伍" };
        for (int i = 0; i < types.Length; i++) MountRow(types[i], names[i], null);
        GUILayout.BeginHorizontal();
        for (int i = 1; i <= 3; i++)
            if (GUILayout.Button("战斗演练 " + i)) InvokeOn("BattleSandbox", "test0" + i);
        GUILayout.EndHorizontal();
    }

    private void MountRow(string typeName, string title, string hostName)
    {
        Type type = ClientType(typeName);
        Component active = Find(typeName);
        GUILayout.BeginHorizontal();
        GUILayout.Label(title, GUILayout.Width(290));
        bool enabled = GUI.enabled;
        GUI.enabled = enabled && type != null && typeof(Component).IsAssignableFrom(type)
            && (hostName == null || Find(hostName) != null);
        if (GUILayout.Button(active != null ? "关闭" : "打开"))
        {
            if (active != null)
            {
                if (!mounted.Contains(active.gameObject)) throw new InvalidOperationException("请从游戏自己的窗口关闭此项。");
                // Awake of the three maker hosts creates an additional GUI component.
                GameObject child = active.gameObject;
                mounted.Remove(child);
                Destroy(child);
                message = "已关闭「" + title + "」。";
            }
            else { Open(type, hostName); message = "已打开「" + title + "」，按 F8 可隐藏本工具。"; }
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
    }

    private void InvokeOn(string type, string method)
    {
        Component target = Find(type);
        if (target == null) throw new InvalidOperationException("请先进入这项演练对应的场景。");
        MethodInfo call = target.GetType().GetMethod(method, BindingFlags.Public | BindingFlags.Instance, null, Type.EmptyTypes, null);
        if (call == null) throw new MissingMethodException(type + "." + method);
        object result = call.Invoke(target, null);
        output = Describe(result, 0);
        message = "演练已运行。";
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
            message = "先按 F8 隐藏工具，再在选将窗口里选择演练双方。";
            return;
        }
        Type type = ClientType("BattleFullTest");
        MethodInfo create = type != null ? type.GetMethod("createFeed", BindingFlags.Public | BindingFlags.Instance, null, new Type[] { typeof(bool) }, null) : null;
        if (create == null) throw new MissingMethodException("BattleFullTest.createFeed");
        output = Describe(create.Invoke(Activator.CreateInstance(type), new object[] { fullTestBoss }), 0);
        message = "已在本机生成演练结果。";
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
        if (value == null) return "（无返回内容）";
        IDictionary table = value as IDictionary;
        if (table == null || depth > 2) return value.ToString();
        string text = "";
        foreach (DictionaryEntry pair in table)
        {
            if (text.Length > 12000) return text + "\n……还有更多内容";
            text += pair.Key + ": " + Describe(pair.Value, depth + 1) + "\n";
        }
        return text;
    }

    private void DrawLogs()
    {
        GUILayout.BeginHorizontal();
        if (GUILayout.Button(combinedLog == null ? "开始记录" : "停止记录")) ToggleLogCapture();
        if (GUILayout.Button("清空显示")) logs.Clear();
        errorsOnly = GUILayout.Toggle(errorsOnly, "只看警告和错误");
        GUILayout.EndHorizontal();
        GUILayout.Label("输入几个字筛选故障记录。最多保留最近 128 条。");
        filter = GUILayout.TextField(filter);
        foreach (object row in logs)
        {
            object[] entry = (object[])row;
            string text = (string)entry[1];
            if (errorsOnly && (LogType)entry[0] == LogType.Log) continue;
            if (filter.Length > 0 && text.IndexOf(filter, StringComparison.OrdinalIgnoreCase) < 0) continue;
            GUILayout.Label(text);
        }
        if (logs.Count == 0) GUILayout.Label("还没有记录。");
    }

    private void ToggleLogCapture()
    {
        if (combinedLog != null)
        {
            Application.RegisterLogCallback(null);
            combinedLog = null;
            return;
        }
        if (!originalLogCallbackAbsent) throw new InvalidOperationException("游戏已经在记录日志，请查看游戏自己的故障记录。");
        combinedLog = new Application.LogCallback(Capture);
        Application.RegisterLogCallback(combinedLog);
        Debug.Log("已开始记录本地客户端日志。");
    }

    private void Capture(string text, string stack, LogType kind)
    {
        if (logs.Count >= 128) logs.RemoveAt(0);
        logs.Add(new object[] { kind, kind + ": " + text + (kind == LogType.Log ? "" : "\n" + stack) });
    }

    private void Report(Exception error)
    {
        if (error is TargetInvocationException && error.InnerException != null) error = error.InnerException;
        foreach (char ch in error.Message)
            if (ch >= '\u3400' && ch <= '\u9fff') { message = error.Message; return; }
        message = error is FormatException || error is OverflowException ? "请输入有效的数值，再点应用。" : "这项操作没完成。请确认游戏已进入对应页面，再试一次。";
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
        keepForNextBattle = fullTestBoss = false;
        message = "已还原游戏内临时设置。";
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
