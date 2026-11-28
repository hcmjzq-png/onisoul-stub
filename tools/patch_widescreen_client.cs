using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchWidescreenClient
{
    static IEnumerable<TypeDefinition> All(TypeDefinition type) {
        yield return type; foreach (var child in type.NestedTypes) foreach (var row in All(child)) yield return row;
    }
    public static string Run(string input, string output, string helperPath)
    {
        if (File.Exists(output)) throw new IOException("Output must be new");
        var resolver = new DefaultAssemblyResolver(); resolver.AddSearchDirectory(Path.GetDirectoryName(input));
        var options = new ReaderParameters { AssemblyResolver = resolver };
        using (var a = AssemblyDefinition.ReadAssembly(input, options)) {
            var module = a.MainModule;
            var types = module.Types.SelectMany(All).ToDictionary(t => t.FullName);
            if (types.ContainsKey("OniWidescreen52")) throw new InvalidDataException("Item52 already installed");
            // Fail closed: require both existing Wave4 Item25 hooks in the input.
            foreach (var name in new[] { "oniDispatchRecoverable25", "oniMissionOverflow25" })
                if (!types.Values.SelectMany(t => t.Methods).Any(m => m.Name == name)) throw new InvalidDataException("Missing prior patch: " + name);
            var before = types.Values.SelectMany(t => t.Methods).ToDictionary(m => m.FullName, ClientIlSupport.Fingerprint);
            var references = module.AssemblyReferences.Select(r => r.FullName).ToArray();
            var fields = types.Values.SelectMany(t => t.Fields).Select(f => f.FullName).ToArray();
            var changed = new HashSet<string>();
            var helper = ClientIlSupport.ImportHelper(module, AssemblyDefinition.ReadAssembly(helperPath, options), "OniWidescreen52");
            Func<string, MethodDefinition> h = name => helper.Methods.Single(m => m.Name == name);
            Action<MethodDefinition> mark = m => changed.Add(m.FullName);
            var full = types["FullScreenChanger"];
            var awake = full.Methods.Single(m => m.Name == "Awake");
            foreach (var ret in awake.Body.Instructions.Where(i => i.OpCode == OpCodes.Ret).ToArray()) {
                var il = awake.Body.GetILProcessor(); ret.OpCode = OpCodes.Ldarg_0;
                var call = il.Create(OpCodes.Call, h("Install")); il.InsertAfter(ret, call); il.InsertAfter(call, il.Create(OpCodes.Ret));
            }
            mark(awake);
            int setters = 0;
            foreach (var m in full.Methods.Where(m => m.HasBody)) foreach (var i in m.Body.Instructions) {
                var called = i.Operand as MethodReference;
                if (called != null && called.DeclaringType.FullName == "UnityEngine.Camera" && called.Name == "set_orthographicSize") {
                    i.OpCode = OpCodes.Call; i.Operand = h("SetCamera"); mark(m); setters++;
                }
            }
            if (setters != 3) throw new InvalidDataException("Expected three native camera setters");
            var sceneCameras = full.Methods.Single(m => m.Name == "getSceneCamera");
            Prefix(sceneCameras, h("Dirty"), false); mark(sceneCameras);
            var switchMode = full.Methods.Single(m => m.Name == "fullScreen");
            var switchIl = switchMode.Body.GetILProcessor(); var switchFirst = switchMode.Body.Instructions[0];
            switchIl.InsertBefore(switchFirst, switchIl.Create(OpCodes.Ldarg_1));
            switchIl.InsertBefore(switchFirst, switchIl.Create(OpCodes.Call, h("SkipFullscreen")));
            switchIl.InsertBefore(switchFirst, switchIl.Create(OpCodes.Brfalse, switchFirst));
            switchIl.InsertBefore(switchFirst, switchIl.Create(OpCodes.Ret)); mark(switchMode);
            var ortho = full.Methods.Single(m => m.Name == "get_OrthoSize");
            foreach (var ret in ortho.Body.Instructions.Where(i => i.OpCode == OpCodes.Ret).ToArray()) {
                ret.OpCode = OpCodes.Call; ret.Operand = h("Ortho"); ortho.Body.GetILProcessor().InsertAfter(ret, Instruction.Create(OpCodes.Ret));
            }
            mark(ortho);
            foreach (var name in new[] { "setup", "setupWindowCamera" }) {
                var setup = types["GloabalObjectRead"].Methods.Single(m => m.Name == name);
                foreach (var ret in setup.Body.Instructions.Where(i => i.OpCode == OpCodes.Ret).ToArray()) {
                    ret.OpCode = OpCodes.Call; ret.Operand = h(name == "setup" ? "GlobalsRegistered" : "Dirty");
                    setup.Body.GetILProcessor().InsertAfter(ret, Instruction.Create(OpCodes.Ret));
                }
                mark(setup);
            }
            var map = types["PoliticMapCamera"].Methods.Single(m => m.Name == "execute");
            Prefix(map, h("Map"), true); mark(map);
            foreach (var name in new[] { "WindowMaskColor", "WindowMaskPanel" }) {
                var init = types[name].Methods.Single(m => m.Name == "init");
                foreach (var ret in init.Body.Instructions.Where(i => i.OpCode == OpCodes.Ret).ToArray()) {
                    var il = init.Body.GetILProcessor(); ret.OpCode = OpCodes.Ldarg_0;
                    var call = il.Create(OpCodes.Call, h("Mask")); il.InsertAfter(ret, call); il.InsertAfter(call, il.Create(OpCodes.Ret));
                }
                mark(init);
            }
            var browser = types["BrowserProxy"].NestedTypes.Single(t => t.Name.StartsWith("<openProcess>"))
                .Methods.Single(m => m.Name == "MoveNext");
            var exit = browser.Body.Instructions.Single(i => (i.Operand as MethodReference) != null && ((MethodReference)i.Operand).FullName == "System.Boolean FullScreenChanger::get_isFullScreen()");
            exit.OpCode = OpCodes.Call; exit.Operand = h("ExitForBrowser"); mark(browser);
            foreach (var name in new[] { "updateFullScreenMask", "sceneChangeFullScreenMask" }) {
                var m = types["Option"].Methods.Single(method => method.Name == name);
                var il = m.Body.GetILProcessor(); var first = m.Body.Instructions[0];
                il.InsertBefore(first, il.Create(OpCodes.Ldarg_0)); il.InsertBefore(first, il.Create(OpCodes.Call, h("SuppressMask")));
                il.InsertBefore(first, il.Create(OpCodes.Brfalse, first)); il.InsertBefore(first, il.Create(OpCodes.Ret)); mark(m);
            }
            foreach (var name in new[] { "Chat", "mypageCastleTownRename", "mypageSelfIntroduction", "mypageSerialCodeWindow", "FriendSearchWindow", "vsSettingMacroProvisionWindow" }) {
                var type = types[name]; var native = type.Methods.Single(m => m.Name == "OnGUI");
                var originalName = native.FullName;
                foreach (var i in native.Body.Instructions.ToArray()) {
                    var call = i.Operand as MethodReference;
                    if (call != null && call.DeclaringType.FullName == "UnityEngine.Screen" && (call.Name == "get_width" || call.Name == "get_height")) {
                        i.OpCode = OpCodes.Call; i.Operand = h(call.Name == "get_width" ? "Width" : "Height");
                    }
                    if (name == "FriendSearchWindow" && (i.Operand as FieldReference) != null && ((FieldReference)i.Operand).Name == "nameInputRect_" && i.OpCode == OpCodes.Ldfld)
                        native.Body.GetILProcessor().InsertAfter(i, Instruction.Create(OpCodes.Call, h("FriendRect")));
                }
                native.Name = "OniOnGUI52"; changed.Add(originalName);
                var wrapper = new MethodDefinition("OnGUI", MethodAttributes.Private | MethodAttributes.HideBySig, module.TypeSystem.Void);
                type.Methods.Add(wrapper); var il = wrapper.Body.GetILProcessor();
                if (name == "Chat") {
                    var begin = il.Create(OpCodes.Nop); il.Append(il.Create(OpCodes.Call, h("ChatVisible")));
                    il.Append(il.Create(OpCodes.Brtrue, begin)); il.Append(il.Create(OpCodes.Ret)); il.Append(begin);
                }
                var old = new VariableDefinition(h("BeginGUI").ReturnType); wrapper.Body.Variables.Add(old); wrapper.Body.InitLocals = true;
                il.Append(il.Create(OpCodes.Call, h("BeginGUI"))); il.Append(il.Create(OpCodes.Stloc, old));
                var start = il.Create(OpCodes.Ldarg_0); il.Append(start); il.Append(il.Create(OpCodes.Call, native));
                var end = il.Create(OpCodes.Ret); il.Append(il.Create(OpCodes.Leave, end));
                var final = il.Create(OpCodes.Ldloc, old); il.Append(final); il.Append(il.Create(OpCodes.Call, h("EndGUI"))); il.Append(il.Create(OpCodes.Endfinally)); il.Append(end);
                wrapper.Body.ExceptionHandlers.Add(new ExceptionHandler(ExceptionHandlerType.Finally) { TryStart = start, TryEnd = final, HandlerStart = final, HandlerEnd = end });
            }
            // Long branch encoding prevents short jumps overflowing after insertions.
            foreach (var m in module.Types.SelectMany(All).SelectMany(t => t.Methods).Where(m => m.HasBody && (changed.Contains(m.FullName) || m.Name == "OniOnGUI52")))
                foreach (var i in m.Body.Instructions) {
                    if (i.OpCode.OperandType == OperandType.ShortInlineBrTarget)
                        i.OpCode = (OpCode)typeof(OpCodes).GetFields().Single(f => f.FieldType == typeof(OpCode) && ((OpCode)f.GetValue(null)).Name == i.OpCode.Name.Substring(0, i.OpCode.Name.Length - 2)).GetValue(null);
                }
            a.Write(output);
            using (var read = AssemblyDefinition.ReadAssembly(output, options)) {
                var methods = read.MainModule.Types.SelectMany(All).SelectMany(t => t.Methods).ToDictionary(m => m.FullName);
                foreach (var pair in before) if (!changed.Contains(pair.Key) && (!methods.ContainsKey(pair.Key) || ClientIlSupport.Fingerprint(methods[pair.Key]) != pair.Value))
                    throw new InvalidDataException("Prior method changed: " + pair.Key);
                if (!references.SequenceEqual(read.MainModule.AssemblyReferences.Select(r => r.FullName))) throw new InvalidDataException("Assembly references changed");
                var originalTypes = read.MainModule.Types.SelectMany(All).Where(t => types.ContainsKey(t.FullName));
                if (!fields.SequenceEqual(originalTypes.SelectMany(t => t.Fields).Select(f => f.FullName))) throw new InvalidDataException("Original fields changed");
                // Resolve EVERY new helper reference against shipped libraries, not stubs.
                var inserted = read.MainModule.Types.Single(t => t.Name == "OniWidescreen52");
                foreach (var m in All(inserted).SelectMany(t => t.Methods).Where(m => m.HasBody)) foreach (var i in m.Body.Instructions) {
                    if (i.Operand is MethodReference && ((MethodReference)i.Operand).Resolve() == null) throw new InvalidDataException("Missing method " + i.Operand);
                    if (i.Operand is FieldReference && ((FieldReference)i.Operand).Resolve() == null) throw new InvalidDataException("Missing field " + i.Operand);
                }
            }
            return "preserved_methods=" + (before.Count - changed.Count) + "; changed_original_methods=" + changed.Count + "; prior_Wave4=preserved; references=resolved; gui_wrappers=6";
        }
    }
    static void Prefix(MethodDefinition m, MethodDefinition call, bool owner) {
        var il = m.Body.GetILProcessor(); var first = m.Body.Instructions[0];
        if (owner) il.InsertBefore(first, il.Create(OpCodes.Ldarg_0)); il.InsertBefore(first, il.Create(OpCodes.Call, call));
    }
}
