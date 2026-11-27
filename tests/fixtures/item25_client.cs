// Synthetic callback fixture only; contains no original client code or assets.
using System;
using System.Collections;
using System.Collections.Generic;

public class MessageWindow
{
    public enum MessageWindowSize { s = 2 }
    public enum MessageWindowType { c = 3 }
}
public class WindowController
{
    public static int Count;
    public object createMessageWindow(MessageWindow.MessageWindowSize size, MessageWindow.MessageWindowType kind,
        Hashtable args, bool a, bool b, bool c, object callback)
    {
        if (size != MessageWindow.MessageWindowSize.s || kind != MessageWindow.MessageWindowType.c || !args.ContainsKey("DirectMessage")) throw new Exception("bad dialog");
        Count++;
        return null;
    }
}
public class ServiceLocator<T> where T : new()
{
    static T instance = new T();
    public static T Instance { get { return instance; } }
}
public class WebApiClient
{
    public delegate void Responder(object result);
    public static int Fatal, Cleanup, Calls;
    public static bool ThrowCallback;
    public static object Reply;
    static void Callback(object reply) { Reply = reply; Calls++; if (ThrowCallback) throw new Exception("parser"); }
    static void onError() { Fatal++; }
    public IEnumerator _httpCall(object result)
    {
        yield return null;
        // Same filter -> try/catch callback -> teardown order as native client.
        if (((Hashtable)result).ContainsKey("errorReason")) onError();
        else
        {
            try { Responder responder = Callback; responder(result); }
            catch { onError(); }
        }
        Cleanup++;
    }
    public static void NativeDialogReference()
    {
        UnityEngine.Debug.LogWarning("reference");
        ServiceLocator<WindowController>.Instance.createMessageWindow(MessageWindow.MessageWindowSize.s,
            MessageWindow.MessageWindowType.c, new Hashtable(), true, false, false, null);
    }
}
public class PoliticMissionProgressStatus
{
    public Hashtable Received;
    public void callbackChangeStatus(Hashtable row, Hashtable reward, Hashtable toInbox) { Received = toInbox; }
}
public class PoliticMissionProgressList
{
    public Dictionary<string, PoliticMissionProgressStatus> Status = new Dictionary<string, PoliticMissionProgressStatus>();
    public PoliticMissionProgressStatus getProgressStatus(string key) { return Status[key]; }
    public void Callback(Hashtable result)
    {
        Hashtable rows = (Hashtable)result["mission"];
        Hashtable toInbox = (Hashtable)result["toInbox"];
        foreach (string key in rows.Keys)
        {
            Hashtable row = (Hashtable)rows[key];
            Hashtable reward = (Hashtable)row["reward"];
            getProgressStatus(key).callbackChangeStatus(row, reward, toInbox);
        }
    }
}
public static class ClientProbe
{
    static void Send(Hashtable reply, bool throws)
    {
        WebApiClient.ThrowCallback = throws;
        var routine = new WebApiClient()._httpCall(reply);
        while (routine.MoveNext()) { }
    }
    static void Check(bool condition, string reason) { if (!condition) throw new Exception(reason); }
    public static string Run()
    {
        var refusal = new Hashtable { { "succeeded", false }, { "recoverable", true }, { "message", "refused" } };
        Send(refusal, false);
        Check(WebApiClient.Fatal == 0 && WebApiClient.Cleanup == 1 && WebApiClient.Calls == 1, "recoverable teardown");
        Check(!Object.ReferenceEquals(WebApiClient.Reply, refusal) && !refusal.ContainsKey("errorReason"), "wire cloned");
        Check((string)((Hashtable)WebApiClient.Reply)["errorReason"] == "refused", "callback alias");
        Send(refusal, true);
        Check(WebApiClient.Fatal == 0 && WebApiClient.Cleanup == 2 && WindowController.Count == 2, "recoverable exception");
        Send(new Hashtable { { "succeeded", true } }, true);
        Check(WebApiClient.Fatal == 1 && WebApiClient.Cleanup == 3, "native callback exception preserved");
        Send(new Hashtable { { "errorReason", "authentication required" } }, false);
        Check(WebApiClient.Fatal == 2 && WebApiClient.Calls == 3 && WebApiClient.Cleanup == 4, "native filter preserved");
        // Wrong/missing boolean markers must use the original callback path.
        foreach (var value in new object[] { "true", 1, null })
        {
            var invalid = new Hashtable { { "succeeded", false }, { "recoverable", value } };
            Send(invalid, false);
            Check(Object.ReferenceEquals(invalid, WebApiClient.Reply), "strict marker");
        }
        Send(new Hashtable { { "succeeded", false }, { "recoverable", true } }, false);
        Check(WindowController.Count == 3, "missing message fallback");
        var first = new Hashtable { { "gold", 9.0 } }; var second = new Hashtable { { "gold", 3.0 } };
        var aggregate = new Hashtable { { "gold", 12.0 } };
        var list = new PoliticMissionProgressList();
        list.Status["a"] = new PoliticMissionProgressStatus(); list.Status["b"] = new PoliticMissionProgressStatus();
        var a = new Hashtable { { "reward", new Hashtable() }, { "toInbox", first } };
        var b = new Hashtable { { "reward", new Hashtable() }, { "toInbox", second } };
        list.Callback(new Hashtable { { "mission", new Hashtable { { "a", a }, { "b", b } } }, { "toInbox", aggregate } });
        Check(Object.ReferenceEquals(list.Status["a"].Received, first) && Object.ReferenceEquals(list.Status["b"].Received, second), "per-mission overflow");
        b.Remove("toInbox");
        list.Callback(new Hashtable { { "mission", new Hashtable { { "b", b } } }, { "toInbox", aggregate } });
        Check(Object.ReferenceEquals(list.Status["b"].Received, aggregate), "legacy fallback");
        return "verified: recoverable/fatal/cleanup/clone/strict-markers/dialog/per-mission/fallback";
    }
}
