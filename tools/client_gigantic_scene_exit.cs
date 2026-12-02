using System;
using System.Collections;

public static class OniGiganticSceneExit
{
    private static giganticRaidBossScene exiting;

    public static string RefusalMessage(object result, bool statusProbe)
    {
        var reply = result as Hashtable;
        if (reply != null && (Equals(reply["sceneExit"], "politic") || Equals(reply["succeeded"], false)))
            return reply["message"] as string ?? "巨恶来袭：当前无法进入讨伐。";
        if (statusProbe)
        {
            var status = reply == null ? null : reply["giganticRaidBoss"] as Hashtable;
            if (status == null)
                return "巨恶来袭：当前无可进入的讨伐。";
            if (Equals(status["status"], "pause"))
                return "巨恶来袭：当前为休战时段。";
            if (!Equals(status["status"], "open"))
                return "巨恶来袭：本场讨伐已结束。";
        }
        return null;
    }

    public static bool Consume(giganticRaidBossScene scene, object result, bool statusProbe)
    {
        if (scene == null || exiting == scene)
            return true;
        string message = RefusalMessage(result, statusProbe);
        if (message == null)
            return false;

        exiting = scene;
        scene.StopAllCoroutines();
        scene.StartCoroutine(ReturnToTown(message));
        return true;
    }

    private static IEnumerator ReturnToTown(string message)
    {
        var changer = ServiceLocator<StreamingSceneChanger>.Instance;
        do { yield return null; } while (changer.IsRunning);

        Singleton<GiganticRaidBossDataCache>.clear();
        Singleton<BattleGiganticRaidBossCache>.clear();
        ServiceLocator<WebApiClient>.Instance.BuildingTypeId = string.Empty;
        ServiceLocator<SoundPlayer>.Instance.bgmStopWWW(1f);
        HTMLRanking.close();
        HTMLReward.close();
        changer.process("politic", 0.5f, delegate
        {
            ServiceLocator<WindowController>.Instance.createInstantWindowDirect(message, null);
            return true;
        });
    }
}
