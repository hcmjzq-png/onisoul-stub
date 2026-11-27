// Offline IL patch: no client assemblies are loaded or executed by this tool.
using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Collections.Generic;
using System.Globalization;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchItem25Client
{
    const string Dispatch = "oniDispatchRecoverable25";
    const string Overflow = "oniMissionOverflow25";

    static IEnumerable<TypeDefinition> All(TypeDefinition t)
    {
        yield return t;
        foreach (var child in t.NestedTypes) foreach (var row in All(child)) yield return row;
    }

    static string Fingerprint(MethodDefinition m)
    {
        if (!m.HasBody) return "none";
        var b = m.Body;
        var s = new StringBuilder().Append(b.InitLocals);
        foreach (var v in b.Variables) s.Append('|').Append(v.VariableType.FullName);
        foreach (var h in b.ExceptionHandlers)
        {
            s.Append('|').Append(h.HandlerType).Append(':').Append(h.CatchType == null ? "" : h.CatchType.FullName);
            foreach (var i in new[] { h.TryStart, h.TryEnd, h.HandlerStart, h.HandlerEnd, h.FilterStart })
                s.Append(':').Append(i == null ? -1 : b.Instructions.IndexOf(i));
        }
        foreach (var i in b.Instructions)
        {
            s.Append('|').Append(i.OpCode.Name).Append(':');
            var o = i.Operand;
            if (o is Instruction) s.Append(b.Instructions.IndexOf((Instruction)o));
            else if (o is Instruction[]) foreach (var a in (Instruction[])o) s.Append(b.Instructions.IndexOf(a)).Append(',');
            else if (o is MemberReference) s.Append(((MemberReference)o).FullName);
            else if (o is VariableDefinition) s.Append(((VariableDefinition)o).Index);
            else if (o is ParameterDefinition) s.Append(((ParameterDefinition)o).Index);
            else if (o is float) s.Append(((float)o).ToString("R", CultureInfo.InvariantCulture));
            else if (o is double) s.Append(((double)o).ToString("R", CultureInfo.InvariantCulture));
            else s.Append(Convert.ToString(o, CultureInfo.InvariantCulture));
        }
        return s.ToString();
    }

    static bool Calls(Instruction i, string name)
    {
        var m = i.Operand as MethodReference;
        return m != null && m.Name == name;
    }

    static MethodReference Ref(TypeReference owner, string name, TypeReference result, bool instance, params TypeReference[] args)
    {
        var m = new MethodReference(name, result, owner) { HasThis = instance };
        foreach (var arg in args) m.Parameters.Add(new ParameterDefinition(arg));
        return m;
    }

    static Instruction LoadLocal(MethodDefinition m, Instruction i)
    {
        VariableDefinition v;
        switch (i.OpCode.Code)
        {
            case Code.Ldloc_0: v = m.Body.Variables[0]; break;
            case Code.Ldloc_1: v = m.Body.Variables[1]; break;
            case Code.Ldloc_2: v = m.Body.Variables[2]; break;
            case Code.Ldloc_3: v = m.Body.Variables[3]; break;
            case Code.Ldloc: case Code.Ldloc_S: v = (VariableDefinition)i.Operand; break;
            default: throw new InvalidDataException("Expected mission Hashtable local");
        }
        if (v.VariableType.FullName != "System.Collections.Hashtable") throw new InvalidDataException("Unexpected mission local type");
        return Instruction.Create(OpCodes.Ldloc, v);
    }

    static MethodDefinition AddDispatch(ModuleDefinition module, TypeDefinition client, MethodReference invoke, MethodReference window, MethodReference singleton, int size, int kind)
    {
        var ts = module.TypeSystem;
        var hash = new TypeReference("System.Collections", "Hashtable", module, ts.CoreLibrary);
        var exception = new TypeReference("System", "Exception", module, ts.CoreLibrary);
        var debug = new TypeReference("UnityEngine", "Debug", module, module.AssemblyReferences.Single(r => r.Name == "UnityEngine"));
        var contains = Ref(hash, "ContainsKey", ts.Boolean, true, ts.Object);
        var get = Ref(hash, "get_Item", ts.Object, true, ts.Object);
        var set = Ref(hash, "set_Item", ts.Void, true, ts.Object, ts.Object);
        var warning = Ref(debug, "LogWarning", ts.Void, false, ts.Object);
        var method = new MethodDefinition(Dispatch, MethodAttributes.Assembly | MethodAttributes.Static, ts.Void);
        method.Parameters.Add(new ParameterDefinition(invoke.DeclaringType));
        method.Parameters.Add(new ParameterDefinition(ts.Object));
        client.Methods.Add(method);
        method.Body.InitLocals = true;
        var root = new VariableDefinition(hash); var local = new VariableDefinition(hash);
        var message = new VariableDefinition(ts.String); var dialog = new VariableDefinition(hash);
        foreach (var v in new[] { root, local, message, dialog }) method.Body.Variables.Add(v);
        var il = method.Body.GetILProcessor();
        var normal = il.Create(OpCodes.Ldarg_0);
        il.Emit(OpCodes.Ldarg_1); il.Emit(OpCodes.Isinst, hash); il.Emit(OpCodes.Stloc, root);
        il.Emit(OpCodes.Ldloc, root); il.Emit(OpCodes.Brfalse, normal);
        il.Emit(OpCodes.Ldloc, root); il.Emit(OpCodes.Ldstr, "errorReason"); il.Emit(OpCodes.Callvirt, contains); il.Emit(OpCodes.Brtrue, normal);
        foreach (var key in new[] { "succeeded", "recoverable" })
        {
            il.Emit(OpCodes.Ldloc, root); il.Emit(OpCodes.Ldstr, key); il.Emit(OpCodes.Callvirt, get);
            il.Emit(OpCodes.Isinst, ts.Boolean); il.Emit(OpCodes.Brfalse, normal);
            il.Emit(OpCodes.Ldloc, root); il.Emit(OpCodes.Ldstr, key); il.Emit(OpCodes.Callvirt, get); il.Emit(OpCodes.Unbox_Any, ts.Boolean);
            il.Emit(key == "succeeded" ? OpCodes.Brtrue : OpCodes.Brfalse, normal);
        }
        il.Emit(OpCodes.Ldloc, root); il.Emit(OpCodes.Ldstr, "message"); il.Emit(OpCodes.Callvirt, get);
        il.Emit(OpCodes.Isinst, ts.String); il.Emit(OpCodes.Stloc, message);
        var haveMessage = il.Create(OpCodes.Ldloc, message);
        il.Emit(OpCodes.Ldloc, message); il.Emit(OpCodes.Call, Ref(ts.String, "IsNullOrEmpty", ts.Boolean, false, ts.String)); il.Emit(OpCodes.Brfalse, haveMessage);
        il.Emit(OpCodes.Ldstr, "操作未完成，请刷新后重试。"); il.Emit(OpCodes.Stloc, message);
        il.Append(haveMessage); il.Emit(OpCodes.Call, warning);
        il.Emit(OpCodes.Ldloc, root); il.Emit(OpCodes.Callvirt, Ref(hash, "Clone", ts.Object, true)); il.Emit(OpCodes.Castclass, hash); il.Emit(OpCodes.Stloc, local);
        il.Emit(OpCodes.Ldloc, local); il.Emit(OpCodes.Ldstr, "errorReason"); il.Emit(OpCodes.Ldloc, message); il.Emit(OpCodes.Callvirt, set);
        // Each recoverable callback/dialog gets its own catch; native success
        // exceptions still propagate to the coroutine's existing fatal catch.
        var callbackStart = il.Create(OpCodes.Ldarg_0);
        var callbackCatch = il.Create(OpCodes.Pop);
        var dialogStart = il.Create(OpCodes.Newobj, Ref(hash, ".ctor", ts.Void, true));
        var dialogCatch = il.Create(OpCodes.Pop);
        var done = il.Create(OpCodes.Ret);
        il.Append(callbackStart); il.Emit(OpCodes.Ldloc, local); il.Emit(OpCodes.Callvirt, invoke); il.Emit(OpCodes.Leave, dialogStart);
        il.Append(callbackCatch); il.Emit(OpCodes.Ldstr, "Recoverable callback failed; native global error suppressed."); il.Emit(OpCodes.Call, warning); il.Emit(OpCodes.Leave, dialogStart);
        il.Append(dialogStart); il.Emit(OpCodes.Stloc, dialog);
        il.Emit(OpCodes.Ldloc, dialog); il.Emit(OpCodes.Ldstr, "DirectMessage"); il.Emit(OpCodes.Ldloc, message); il.Emit(OpCodes.Callvirt, set);
        il.Emit(OpCodes.Call, singleton); il.Emit(OpCodes.Ldc_I4, size); il.Emit(OpCodes.Ldc_I4, kind); il.Emit(OpCodes.Ldloc, dialog);
        il.Emit(OpCodes.Ldc_I4_1); il.Emit(OpCodes.Ldc_I4_0); il.Emit(OpCodes.Ldc_I4_0); il.Emit(OpCodes.Ldnull); il.Emit(OpCodes.Callvirt, window); il.Emit(OpCodes.Pop);
        il.Emit(OpCodes.Leave, done);
        il.Append(dialogCatch); il.Emit(OpCodes.Ldstr, "Recoverable dialog failed; native global error suppressed."); il.Emit(OpCodes.Call, warning); il.Emit(OpCodes.Leave, done);
        il.Append(done);
        il.Append(normal); il.Emit(OpCodes.Ldarg_1); il.Emit(OpCodes.Callvirt, invoke); il.Emit(OpCodes.Ret);
        method.Body.ExceptionHandlers.Add(new ExceptionHandler(ExceptionHandlerType.Catch) { CatchType = exception, TryStart = callbackStart, TryEnd = callbackCatch, HandlerStart = callbackCatch, HandlerEnd = dialogStart });
        method.Body.ExceptionHandlers.Add(new ExceptionHandler(ExceptionHandlerType.Catch) { CatchType = exception, TryStart = dialogStart, TryEnd = dialogCatch, HandlerStart = dialogCatch, HandlerEnd = done });
        return method;
    }

    static void Check(ModuleDefinition before, ModuleDefinition expected, ModuleDefinition after, string httpName, string missionName, Dictionary<string, string> unchanged)
    {
        var methods = after.Types.SelectMany(All).SelectMany(t => t.Methods).ToDictionary(m => m.FullName);
        foreach (var row in unchanged)
            if (!methods.ContainsKey(row.Key) || Fingerprint(methods[row.Key]) != row.Value) throw new InvalidDataException("Unrelated method changed: " + row.Key);
        var helpers = methods.Values.Where(m => m.Name == Dispatch || m.Name == Overflow).ToArray();
        if (helpers.Length != 2 || methods.Count != unchanged.Count + 4) throw new InvalidDataException("Unexpected added/removed methods");
        foreach (var m in expected.Types.SelectMany(All).SelectMany(t => t.Methods))
            if (!methods.ContainsKey(m.FullName) || Fingerprint(m) != Fingerprint(methods[m.FullName]))
                throw new InvalidDataException("Patched IL differs from expected: " + m.FullName);
        if (methods[httpName].Body.Instructions.Count(i => Calls(i, Dispatch)) != 1 || methods[missionName].Body.Instructions.Count(i => Calls(i, Overflow)) != 1)
            throw new InvalidDataException("Missing client hooks");
        if (!before.AssemblyReferences.Select(r => r.FullName).SequenceEqual(after.AssemblyReferences.Select(r => r.FullName)) || before.RuntimeVersion != after.RuntimeVersion)
            throw new InvalidDataException("Runtime or assembly references changed");
        // Patch only two call sites. The rest of each caller, including native
        // error filter, catch/finally and coroutine teardown, must be identical.
        var original = before.Types.SelectMany(All).SelectMany(t => t.Methods).ToDictionary(m => m.FullName);
        var http = methods[httpName];
        var hook = http.Body.Instructions.Single(i => Calls(i, Dispatch));
        hook.OpCode = OpCodes.Callvirt;
        hook.Operand = original[httpName].Body.Instructions.Single(i => Calls(i, "Invoke") && ((MethodReference)i.Operand).DeclaringType.FullName == "WebApiClient/Responder").Operand;
        if (Fingerprint(http) != Fingerprint(original[httpName])) throw new InvalidDataException("Coroutine changed beyond dispatch");
        var mission = methods[missionName]; var choose = mission.Body.Instructions.Single(i => Calls(i, Overflow));
        mission.Body.GetILProcessor().Remove(choose.Previous.Previous); mission.Body.GetILProcessor().Remove(choose);
        if (Fingerprint(mission) != Fingerprint(original[missionName])) throw new InvalidDataException("Mission callback changed beyond overflow selection");
    }

    public static string Run(string input, string output, bool verify)
    {
        if (!verify && File.Exists(output)) throw new IOException("Choose a new output");
        var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(Path.GetDirectoryName(input));
        var options = new ReaderParameters { AssemblyResolver = resolver };
        using (var a = AssemblyDefinition.ReadAssembly(input, options))
        {
            var module = a.MainModule;
            if (a.Name.HasPublicKey || (module.Attributes & ModuleAttributes.StrongNameSigned) != 0) throw new InvalidDataException("Signed assembly unsupported");
            var types = module.Types.SelectMany(All).ToArray();
            if (types.SelectMany(t => t.Methods).Any(m => m.Name == Dispatch || m.Name == Overflow)) throw new InvalidDataException("Item25 patch already installed");
            var client = types.Single(t => t.FullName == "WebApiClient");
            var http = types.Where(t => t.FullName.StartsWith("WebApiClient/<_httpCall>"))
                .SelectMany(t => t.Methods).Single(m => m.Name == "MoveNext");
            var invoke = http.Body.Instructions.Single(i => Calls(i, "Invoke") && ((MethodReference)i.Operand).DeclaringType.FullName == "WebApiClient/Responder");
            var list = types.Single(t => t.FullName == "PoliticMissionProgressList");
            var mission = All(list).SelectMany(t => t.Methods).Single(m => m.HasBody && m.Body.Instructions.Any(i => Calls(i, "getProgressStatus")) && m.Body.Instructions.Any(i => Calls(i, "callbackChangeStatus")));
            var callback = mission.Body.Instructions.Single(i => Calls(i, "callbackChangeStatus"));
            if (((MethodReference)callback.Operand).Parameters.Count != 3) throw new InvalidDataException("Unexpected mission callback signature");
            var unchanged = types.SelectMany(t => t.Methods).Where(m => m != http && m != mission).ToDictionary(m => m.FullName, Fingerprint);
            {
                var calls = types.SelectMany(t => t.Methods).Where(m => m.HasBody).SelectMany(m => m.Body.Instructions).Select(i => i.Operand as MethodReference).Where(m => m != null).ToArray();
                var window = calls.First(m => m.DeclaringType.FullName == "WindowController" && m.Name == "createMessageWindow" && m.Parameters.Count == 7);
                if (window.ReturnType.FullName == "System.Void") throw new InvalidDataException("Unexpected message window return type");
                var singleton = calls.First(m => m.Name == "get_Instance" && m.DeclaringType.FullName == "ServiceLocator`1<WindowController>");
                var size = Convert.ToInt32(types.Single(t => t.FullName == "MessageWindow/MessageWindowSize").Fields.Single(f => f.Name == "s").Constant);
                var kind = Convert.ToInt32(types.Single(t => t.FullName == "MessageWindow/MessageWindowType").Fields.Single(f => f.Name == "c").Constant);
                var dispatch = AddDispatch(module, client, (MethodReference)invoke.Operand, window, singleton, size, kind);
                invoke.OpCode = OpCodes.Call; invoke.Operand = dispatch;
                var hash = ((MethodReference)callback.Operand).Parameters[0].ParameterType;
                var choose = new MethodDefinition(Overflow, MethodAttributes.Assembly | MethodAttributes.Static, hash);
                choose.Parameters.Add(new ParameterDefinition(hash)); choose.Parameters.Add(new ParameterDefinition(hash)); list.Methods.Add(choose);
                var il = choose.Body.GetILProcessor(); var fallback = il.Create(OpCodes.Ldarg_1);
                il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldstr, "toInbox"); il.Emit(OpCodes.Callvirt, Ref(hash, "ContainsKey", module.TypeSystem.Boolean, true, module.TypeSystem.Object)); il.Emit(OpCodes.Brfalse, fallback);
                il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldstr, "toInbox"); il.Emit(OpCodes.Callvirt, Ref(hash, "get_Item", module.TypeSystem.Object, true, module.TypeSystem.Object)); il.Emit(OpCodes.Castclass, hash); il.Emit(OpCodes.Ret);
                il.Append(fallback); il.Emit(OpCodes.Ret);
                // Native stack already holds status, mission row, reward. Add
                // row before the original overflow local, then choose one map.
                var fallbackLoad = callback.Previous;
                il = mission.Body.GetILProcessor();
                il.InsertBefore(fallbackLoad, LoadLocal(mission, callback.Previous.Previous.Previous));
                il.InsertAfter(fallbackLoad, il.Create(OpCodes.Call, choose));
                if (!verify) a.Write(output);
            }
            // Re-read the source because the in-memory version has been patched.
            using (var before = AssemblyDefinition.ReadAssembly(input, options))
            using (var after = AssemblyDefinition.ReadAssembly(output, options))
                Check(before.MainModule, module, after.MainModule, http.FullName, mission.FullName, unchanged);
            return "WebApiClient: verified; PoliticMissionProgressList: verified; preserved_methods=" + unchanged.Count + "; added_methods=2; changed_original_methods=2; runtime_and_references=unchanged; callers=exact_except_hooks";
        }
    }
}
