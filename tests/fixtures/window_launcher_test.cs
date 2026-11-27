using System;
using System.Diagnostics;
public static class LauncherTest {
    static void Check(bool value){if(!value)throw new Exception("launcher geometry test failed");}
    public static int Main(){
        Check(!OniSoulWindow.IsGameViewport(960,563,1920,1080));
        Check(OniSoulWindow.IsGameViewport(1904,1010,1920,1080));
        Check(OniSoulWindow.IsGameViewport(1600,900,1600,900));
        Check(OniSoulWindow.IsGameViewport(1280,720,1280,720));
        Check((OniSoulWindow.BorderlessStyle(unchecked((int)0x16cf0000))&0x00c40000)==0);
        Check(OniSoulWindow.BorderlessExtendedStyle(0x00020301)==0);
        Check(OniSoulWindow.Center(0,1920,1616)==152);
        Check(OniSoulWindow.Center(0,1040,939)==50);
        Check(OniSoulWindow.Center(-1920,0,1920)==-1920);
        Check(OniSoulWindow.SelectMonitor(new[]{3440,1920},new[]{1440,1080},0)==1);
        Check(OniSoulWindow.SelectMonitor(new[]{1920,1920},new[]{1080,1080},1)==1);
        Check(OniSoulWindow.SelectMonitor(new[]{3440},new[]{1440},0)==0);
        bool rejected=false;try{OniSoulWindow.Center(0,1040,1119);}catch(ArgumentException){rejected=true;}Check(rejected);
        int starts=0;Func<Process> start=delegate{starts++;return null;};
        foreach(string mode in new[]{"borderless1080","window900","legacy720"}){
            rejected=false;
            try{OniSoulWindow.StartChecked(mode,1366,768,1280,720,16,39,start);}catch(InvalidOperationException){rejected=true;}
            Check(rejected);Check(starts==0); // No actual or orphan game on missing 1080P/small work areas.
        }
        OniSoulWindow.StartChecked("borderless1080",1920,1080,1920,1040,0,0,start);Check(starts==1);
        OniSoulWindow.StartChecked("window900",1920,1080,1920,1040,16,39,start);Check(starts==2);
        OniSoulWindow.StartChecked("legacy720",1366,768,1366,768,16,39,start);Check(starts==3);
        rejected=false;try{OniSoulWindow.StartChecked("window900",1920,1080,1920,938,16,39,start);}catch(InvalidOperationException){rejected=true;}Check(rejected);Check(starts==3);
        Console.WriteLine("launcher: preflight rejection/start-order assertions passed; no GUI/window/child process started");return 0;
    }
}
