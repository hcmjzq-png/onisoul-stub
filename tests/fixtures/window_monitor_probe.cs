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
            Console.WriteLine("{\"left\":"+get("left")+",\"top\":"+get("top")+",\"width\":"+(get("right")-get("left"))+",\"height\":"+(get("bottom")-get("top"))+",\"game_started\":false,\"window_created\":false}");return 0;
        } catch(Exception error){Console.Error.WriteLine(error.Message);return 1;}
    }
}
