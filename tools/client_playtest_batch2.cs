using System;
using System.Collections;
using System.Reflection;
using UnityEngine;

public static class OniPlaytest65
{
    public delegate void Signal();
    public delegate void DailySubmit(int index, bool exchange);
    public delegate void DailySend(string api, Hashtable parameters, bool purchase);
    private static Font dailyFont;
    private static string dailyAction;
    private static string dailyFeedback = "正在读取每日任务…";
    private static readonly FieldInfo loadGroup = typeof(Loader).GetNestedType("LoadQueue", BindingFlags.NonPublic)
        .GetField("groupName_", BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance);
    private static readonly FieldInfo layoutText = typeof(Script.Layouter).GetField("effectiveText_", BindingFlags.NonPublic | BindingFlags.Instance);
    private static readonly FieldInfo effectiveSprite = typeof(EffectiveText).GetField("text_", BindingFlags.NonPublic | BindingFlags.Instance);

    // Retain Tier 3's transport, cache and null completion. Only the global
    // presentation wait ignores network work for optional navigator dialogue.
    public static bool CriticalDownloads(Queue pending, Hashtable active)
    {
        foreach (object request in pending)
            if (!IsNavigatorVoice(request)) return true;
        foreach (object request in active.Values)
            if (!IsNavigatorVoice(request)) return true;
        return false;
    }

    private static bool IsNavigatorVoice(object request)
    {
        return request != null && (string)loadGroup.GetValue(request) == "navigatorVoice";
    }

    public static void NormalText(SpriteText text)
    {
        if (text != null) text.streamingDelaySec_ = 0.0332f;
    }

    public static Script.Interpreter.Callback SharedTextCallback(string script, Script.Layouter layout, Script.Interpreter.Callback done)
    {
        if (String.IsNullOrEmpty(script) || layout == null) return done;
        EffectiveText effective = (EffectiveText)layoutText.GetValue(layout);
        SpriteText text = effective == null ? null : (SpriteText)effectiveSprite.GetValue(effective);
        if (text == null) return done;
        float previous = text.streamingDelaySec_;
        NormalText(text);
        return delegate {
            if (text != null) text.streamingDelaySec_ = previous;
            if (done != null) done();
        };
    }

    public static GameObject ModalCamera(string name)
    {
        GameObject camera = GameObject.Find(name);
        if (camera == null && name == "UICamera" && Application.loadedLevelName == "raidBoss")
            return GameObject.Find("MainCamera");
        return camera;
    }

    public static void RaidInputMask(WindowMaskPanel mask)
    {
        if (Application.loadedLevelName != "raidBoss" || mask.panelObject == null) return;
        foreach (Renderer renderer in mask.panelObject.GetComponentsInChildren<Renderer>(true))
            renderer.enabled = false;
    }

    public static void RaidMaskColor(WindowMaskColor mask)
    {
        if (Application.loadedLevelName == "raidBoss")
            mask.maskColor_ = new Color(0f, 0f, 0f, 0.549f);
    }

    public static Rect DailyWindow(int id, Rect rect, GUI.WindowFunction draw, string title)
    {
        if (title != "每日任务") return GUI.Window(id, rect, draw, title);
        if (dailyFont == null)
        {
            dailyFont = new Font("Microsoft YaHei");
            dailyFont.fontNames = new[] { "Microsoft YaHei", "SimSun", "Microsoft JhengHei" };
        }
        GUISkin skin = GUI.skin;
        Font oldFont = skin.font;
        try
        {
            skin.font = dailyFont;
            return GUI.Window(id, rect, draw, title);
        }
        finally { skin.font = oldFont; }
    }

    private static Hashtable DailyRow(Hashtable daily, int index, bool exchange)
    {
        if (daily == null) return null;
        Hashtable section = daily[exchange ? "exchange" : "reward"] as Hashtable;
        return section == null ? null : section[index.ToString()] as Hashtable;
    }

    public static bool DailyBlocked(Hashtable daily, int index, bool exchange, bool busy)
    {
        if (busy) return true;
        Hashtable row = DailyRow(daily, index, exchange);
        if (row == null) dailyFeedback = "正在读取奖励，请稍后再试。";
        else if (Convert.ToBoolean(row["state"])) dailyFeedback = exchange ? "今日已兑换。" : "今日已领取。";
        else if (Convert.ToDouble(daily["point"]) < Convert.ToDouble(row["point"]))
            dailyFeedback = "活跃点数不足。";
        else return false;
        return true;
    }

    public static void BeginDailyRequest(string api)
    {
        if (!api.StartsWith("dailymission/", StringComparison.Ordinal)) return;
        if (api == "dailymission/getDailyMission" && dailyAction == "refreshAfterClaim") return;
        dailyAction = api;
        dailyFeedback = api == "dailymission/getDailyMission" ? "正在读取每日任务…" : "正在提交…";
    }

    public static void DailyReply(object result, ref Hashtable daily, ref bool busy, DailySend send)
    {
        busy = false;
        Hashtable body = result as Hashtable;
        Hashtable snapshot = body == null ? null : body["daily"] as Hashtable;
        if (snapshot != null)
        {
            daily = snapshot;
            if (dailyAction != "refreshAfterClaim") dailyFeedback = "每日任务已更新。";
            dailyAction = null;
            send("common/getPlayerParams", new Hashtable(), false);
        }
        else if (dailyAction == "dailymission/getDailyMission" || dailyAction == "refreshAfterClaim")
        {
            dailyFeedback = "每日任务读取失败，请刷新重试。";
            dailyAction = null;
        }
        else if (body != null && body.ContainsKey("Result") && !System.Object.Equals(body["succeeded"], false))
        {
            dailyFeedback = dailyAction == "dailymission/exchangeDailyMissionItem" ? "兑换成功。" : "奖励已领取。";
            dailyAction = "refreshAfterClaim";
            send("dailymission/getDailyMission", new Hashtable(), false);
        }
        else
        {
            dailyFeedback = "领取或兑换未完成，请确认活跃点数和物品栏空间。";
            dailyAction = null;
        }
    }

    public static void DrawDaily(Hashtable daily, bool busy, DailySubmit submit, DailySend send, Signal close, Rect window)
    {
        GUILayout.Label("本服每日任务 · 每日 00:00（北京时间）重置");
        GUILayout.Label("1–4 领取奖励，5–6 兑换药品，R 刷新，Esc 返回主城");
        if (daily != null)
        {
            GUILayout.Label("可用活跃点数  " + daily["point"]);
            Hashtable goals = daily["mission"] as Hashtable;
            string[] ids = { "daily_mission_9", "daily_mission_21", "daily_mission_28", "daily_mission_41" };
            string[] names = { "抽一次鬼签", "完成一场普通合战", "购买一张建筑图纸", "收获一次林业、田地或炼铁产物" };
            for (int i = 0; i < ids.Length; i++)
            {
                Hashtable row = goals == null ? null : goals[ids[i]] as Hashtable;
                if (row != null) GUILayout.Label(names[i] + "   " + row["curCount"] + " / " + row["totalCount"] + "   +" + row["getPoint"] + " 点");
            }
            DrawRewards(daily, busy, false, submit, new[] { "金币", "木材", "粮食", "铁矿" });
            DrawRewards(daily, busy, true, submit, new[] { "内政点回复药", "物语点回复药" });
        }
        GUI.enabled = !busy;
        if (GUILayout.Button("刷新进度")) send("dailymission/getDailyMission", new Hashtable(), false);
        GUI.enabled = true;
        if (GUILayout.Button("返回主城")) close();
        GUILayout.Label(dailyFeedback);
        GUI.DragWindow(new Rect(0, 0, window.width, 20));
    }

    private static void DrawRewards(Hashtable daily, bool busy, bool exchange,
                                    DailySubmit submit, string[] names)
    {
        for (int i = 0; i < names.Length; i++)
        {
            Hashtable row = DailyRow(daily, i, exchange);
            if (row == null) continue;
            bool claimed = Convert.ToBoolean(row["state"]);
            bool enough = Convert.ToDouble(daily["point"]) >= Convert.ToDouble(row["point"]);
            string status = claimed ? (exchange ? " · 已兑换" : " · 已领取") : enough ? "" : " · 点数不足";
            GUI.enabled = !busy && !claimed && enough;
            if (GUILayout.Button((exchange ? "兑换 " : "领取 ") + names[i] + " ×" + row["amount"] +
                "  ·  " + row["point"] + " 点" + status)) submit(i, exchange);
        }
        GUI.enabled = true;
    }
}
