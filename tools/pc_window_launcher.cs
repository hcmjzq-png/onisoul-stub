// Launch only on an explicit operator action AFTER approval/installation.
// Patched shell stays offline; original Qt DLLs/data/config are reused read-only.
using System;
using System.Diagnostics;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

public static class OniSoulWindow
{
    [StructLayout(LayoutKind.Sequential)] struct Rect { public int left, top, right, bottom; }
    [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern int GetWindowLong(IntPtr window, int index);
    [DllImport("user32.dll")] static extern int SetWindowLong(IntPtr window, int index, int value);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr window, out Rect rect);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr window, IntPtr after, int x, int y, int width, int height, uint flags);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr window, out Rect rect);
    [DllImport("user32.dll")] static extern IntPtr MonitorFromWindow(IntPtr window, uint flags);
    [StructLayout(LayoutKind.Sequential)] struct MonitorInfo { public int size; public Rect monitor, work; public uint flags; }
    [DllImport("user32.dll", CharSet=CharSet.Auto)] static extern bool GetMonitorInfo(IntPtr monitor, ref MonitorInfo info);
    delegate bool MonitorEnum(IntPtr monitor,IntPtr dc,IntPtr rect,IntPtr data);
    [DllImport("user32.dll")] static extern bool EnumDisplayMonitors(IntPtr dc,IntPtr clip,MonitorEnum callback,IntPtr data);
    const int Style = -16, Decoration = 0x00c00000 | 0x00040000 | 0x00800000;
    public static bool IsGameViewport(int width,int height,int targetWidth,int targetHeight) { return width>=targetWidth-64 && height>=targetHeight-96; }
    public static int BorderlessStyle(int style) { return style & ~Decoration; }
    public static int BorderlessExtendedStyle(int style) { return style & ~(0x00000100 | 0x00000200 | 0x00020000 | 0x00000001); }
    public static int Center(int start,int end,int extent) {
        if(extent>end-start) throw new ArgumentException("Window does not fit physical work area");
        return start+(end-start-extent)/2;
    }
    public static int SelectMonitor(int[] widths,int[] heights,int fallback) {
        if(widths.Length!=heights.Length || widths.Length==0) throw new ArgumentException("No physical monitors");
        if(fallback<0 || fallback>=widths.Length) fallback=0;
        if(widths[fallback]==1920 && heights[fallback]==1080) return fallback;
        for(int i=0;i<widths.Length;i++) if(widths[i]==1920 && heights[i]==1080) return i;
        return fallback;
    }
    static MonitorInfo TargetMonitor(IntPtr window) {
        var rows=new List<MonitorInfo>();int fallback=0;IntPtr nearest=MonitorFromWindow(window,2);
        MonitorEnum visit=delegate(IntPtr handle,IntPtr dc,IntPtr rect,IntPtr data) {
            var info=new MonitorInfo();info.size=Marshal.SizeOf(typeof(MonitorInfo));
            if(GetMonitorInfo(handle,ref info)){if(handle==nearest) fallback=rows.Count;rows.Add(info);}return true;
        };
        if(!EnumDisplayMonitors(IntPtr.Zero,IntPtr.Zero,visit,IntPtr.Zero) || rows.Count==0) throw new InvalidOperationException("Cannot query physical monitors");
        var widths=new int[rows.Count];var heights=new int[rows.Count];
        for(int i=0;i<rows.Count;i++){widths[i]=rows[i].monitor.right-rows[i].monitor.left;heights[i]=rows[i].monitor.bottom-rows[i].monitor.top;}
        return rows[SelectMonitor(widths,heights,fallback)];
    }
    public static int Main(string[] args)
    {
        try {
            if (args.Length < 1 || args.Length > 2) throw new ArgumentException("OniSoulWindow <client-root> [borderless1080|window900|legacy720|original]");
            string root = Path.GetFullPath(args[0]), mode = args.Length == 1 ? "borderless1080" : args[1];
            int width=mode=="borderless1080"?1920:mode=="window900"?1600:1280;
            int height=mode=="borderless1080"?1080:mode=="window900"?900:720;
            if (mode!="borderless1080" && mode!="window900" && mode!="legacy720" && mode!="original") throw new ArgumentException("Unknown mode");
            try { SetProcessDpiAwarenessContext(new IntPtr(-4)); } catch (EntryPointNotFoundException) { SetProcessDPIAware(); }
            string exe=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,mode+".exe");
            var start=new ProcessStartInfo(exe) { WorkingDirectory=root, UseShellExecute=false };
            start.EnvironmentVariables["PATH"]=root+";"+Environment.GetEnvironmentVariable("PATH");
            // The embedded manifest is authoritative; the original rollback
            // keeps its original Windows DPI behavior, byte for byte.
            using(var process=Process.Start(start)) {
                if(mode=="original") return 0;
                bool applied=false;
                while(!process.HasExited) {
                    process.Refresh(); var window=process.MainWindowHandle; Rect client;
                    // Do not turn the smaller login page into the game window.
                    if(window!=IntPtr.Zero && GetClientRect(window,out client) && IsGameViewport(client.right,client.bottom,width,height) && !applied) {
                        var monitor=TargetMonitor(window);
                        if(mode=="borderless1080") {
                            if(monitor.monitor.right-monitor.monitor.left!=width || monitor.monitor.bottom-monitor.monitor.top!=height) throw new InvalidOperationException("borderless1080 requires a physical 1920x1080 monitor");
                            SetWindowLong(window,Style,BorderlessStyle(GetWindowLong(window,Style)));
                            SetWindowLong(window,-20,BorderlessExtendedStyle(GetWindowLong(window,-20)));
                            if(!SetWindowPos(window,IntPtr.Zero,monitor.monitor.left,monitor.monitor.top,width,height,0x0020|0x0010|0x0004)) throw new InvalidOperationException("Cannot apply borderless geometry");
                            Rect actual;
                            if(!GetClientRect(window,out actual) || actual.right!=width || actual.bottom!=height) throw new InvalidOperationException("Borderless client area differs from physical target");
                        } else {
                            Rect outer;GetWindowRect(window,out outer);
                            int w=outer.right-outer.left,h=outer.bottom-outer.top;
                            if(w>monitor.work.right-monitor.work.left || h>monitor.work.bottom-monitor.work.top) throw new InvalidOperationException("Window does not fit physical work area");
                            SetWindowPos(window,IntPtr.Zero,Center(monitor.work.left,monitor.work.right,w),Center(monitor.work.top,monitor.work.bottom,h),w,h,0x0010|0x0004);
                        }
                        applied=true;
                    }
                    Thread.Sleep(250);
                }
            }
            return 0;
        } catch(Exception error) {
            // No dialogs, focus changes or elevated launch. Operator can read it.
            File.WriteAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"launcher-error.log"),error.ToString());return 1;
        }
    }
}
