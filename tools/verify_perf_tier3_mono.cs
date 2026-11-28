// x86 offline loader/JIT probe. Does not start Unity, execute game code or
// register Unity internal calls. Supply the existing PC's Mono DLL read-only.
using System;
using System.IO;
using System.Runtime.InteropServices;

public static class VerifyPerfTier3Mono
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
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate IntPtr ParseType([MarshalAs(UnmanagedType.LPStr)] string name, IntPtr image);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate IntPtr Next(IntPtr klass, ref IntPtr iterator);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate IntPtr Invoke(IntPtr method, IntPtr instance, IntPtr parameters, out IntPtr exception);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate IntPtr ToStringMethod(IntPtr instance, out IntPtr exception);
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
                if (args[index].StartsWith("run:")) {
                    uint entryToken = Convert.ToUInt32(args[index].Substring(4),16);
                    var entry = Bind<Method>(library,"mono_get_method")(image,entryToken,IntPtr.Zero);
                    if(entry==IntPtr.Zero) throw new Exception("fixture entry not found");
                    IntPtr exception;
                    Bind<Invoke>(library,"mono_runtime_invoke")(entry,IntPtr.Zero,IntPtr.Zero,out exception);
                    if(exception!=IntPtr.Zero) {
                        IntPtr ignored;var message=Bind<ToStringMethod>(library,"mono_object_to_string")(exception,out ignored);
                        throw new Exception("Mono fixture: "+Marshal.PtrToStringAnsi(Bind<Unary>(library,"mono_string_to_utf8")(message)));
                    }
                    Console.WriteLine("original_mono_runtime_fixture=passed; Unity_engine_started=false");
                    continue;
                }
                if (args[index].StartsWith("type:")) {
                    var type = Bind<ParseType>(library, "mono_reflection_type_from_name")(args[index].Substring(5), image);
                    if (type == IntPtr.Zero) throw new Exception("generic type not found: " + args[index]);
                    var klass = Bind<Unary>(library, "mono_class_from_mono_type")(type);
                    IntPtr iterator = IntPtr.Zero; int count = 0; IntPtr target;
                    while ((target = Bind<Next>(library, "mono_class_get_methods")(klass, ref iterator)) != IntPtr.Zero) {
                        if (Bind<Unary>(library, "mono_compile_method")(target) == IntPtr.Zero) throw new Exception("inflated generic JIT failed");
                        count++;
                    }
                    if (count == 0) throw new Exception("generic type has no methods");
                    Console.WriteLine("original_mono_jit inflated=" + args[index] + "; methods=" + count + " ok");
                    continue;
                }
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
