// Read-only native smoke probe: no client, window, input or display changes.
using System;
using System.Reflection;
public static class MonitorProbe {
    public static int Main() {
        try {
            var type=typeof(OniSoulWindow);var flags=BindingFlags.NonPublic|BindingFlags.Static;
            type.GetMethod("SetProcessDpiAwarenessContext",flags).Invoke(null,new object[]{new IntPtr(-4)});
            var info=type.GetMethod("TargetMonitor",flags).Invoke(null,new object[]{IntPtr.Zero});
            var rect=info.GetType().GetField("monitor").GetValue(info);
            Func<string,int> get=name=>(int)rect.GetType().GetField(name).GetValue(rect);
            var work=info.GetType().GetField("work").GetValue(info);Func<string,int> getWork=name=>(int)work.GetType().GetField(name).GetValue(work);
            object[] margins={info,1600,900,0,0};type.GetMethod("FrameMargins",flags).Invoke(null,margins);
            OniSoulWindow.Preflight("window900",get("right")-get("left"),get("bottom")-get("top"),getWork("right")-getWork("left"),getWork("bottom")-getWork("top"),(int)margins[3],(int)margins[4]);
            Console.WriteLine("{\"left\":"+get("left")+",\"top\":"+get("top")+",\"width\":"+(get("right")-get("left"))+",\"height\":"+(get("bottom")-get("top"))+",\"frameWidth\":"+margins[3]+",\"frameHeight\":"+margins[4]+",\"window900_preflight\":true,\"game_started\":false,\"window_created\":false}");return 0;
        } catch(Exception error){Console.Error.WriteLine(error.Message);return 1;}
    }
}
