// x86 offline loader/JIT probe. Does not start Unity, execute game code or
// register Unity internal calls. Supply the existing PC's Mono DLL read-only.
using System;
using System.IO;
using System.Runtime.InteropServices;

public static class VerifyItem25Mono
{
    [DllImport("kernel32", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern IntPtr LoadLibrary(string filename);
    [DllImport("kernel32", CharSet = CharSet.Ansi, SetLastError = true)]
    static extern IntPtr GetProcAddress(IntPtr library, string name);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate void SetPath([MarshalAs(UnmanagedType.LPStr)] string path);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate IntPtr Init([MarshalAs(UnmanagedType.LPStr)] string name, [MarshalAs(UnmanagedType.LPStr)] string version);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate IntPtr Open(IntPtr domain, [MarshalAs(UnmanagedType.LPStr)] string filename);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate IntPtr Unary(IntPtr value);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate IntPtr Method(IntPtr image, uint token, IntPtr klass);
    static T Bind<T>(IntPtr library, string name) where T : class
    {
        var pointer = GetProcAddress(library, name);
        if (pointer == IntPtr.Zero) throw new Exception("missing native export: " + name);
        return (T)(object)Marshal.GetDelegateForFunctionPointer(pointer, typeof(T));
    }
    public static int Main(string[] args)
    {
        try
        {
            if (args.Length < 4) throw new ArgumentException("mono-dll reference-directory assembly method-token...");
            if (IntPtr.Size != 4) throw new Exception("compile probe with /platform:x86 for the original WebPlayer Mono");
            var library = LoadLibrary(Path.GetFullPath(args[0]));
            if (library == IntPtr.Zero) throw new Exception("Mono DLL load failed, win32=" + Marshal.GetLastWin32Error());
            Bind<SetPath>(library, "mono_set_assemblies_path")(Path.GetFullPath(args[1]));
            var domain = Bind<Init>(library, "mono_jit_init_version")("item25-offline-jit", "v2.0.50727");
            if (domain == IntPtr.Zero) throw new Exception("original Mono init failed");
            var assembly = Bind<Open>(library, "mono_domain_assembly_open")(domain, Path.GetFullPath(args[2]));
            if (assembly == IntPtr.Zero) throw new Exception("candidate assembly load failed");
            var image = Bind<Unary>(library, "mono_assembly_get_image")(assembly);
            for (int index = 3; index < args.Length; index++)
            {
                uint token = Convert.ToUInt32(args[index], 16);
                var method = Bind<Method>(library, "mono_get_method")(image, token, IntPtr.Zero);
                if (method == IntPtr.Zero || Bind<Unary>(library, "mono_compile_method")(method) == IntPtr.Zero)
                    throw new Exception("original Mono JIT failed for token " + args[index]);
                Console.WriteLine("original_mono_jit token=" + args[index] + " ok");
            }
            Console.WriteLine("assembly_loaded=true; game_code_executed=false; Unity_scene_playtest=pending");
            return 0;
        }
        catch (Exception error) { Console.Error.WriteLine(error); return 1; }
    }
}
