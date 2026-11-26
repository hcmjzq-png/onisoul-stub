using System;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

// Extend the already installed local story adapter. Never rebuild from an old
// app baseline: retain all other client fixes and its original endpoints.
public static class PatchPatrolClient
{
    private static System.Collections.Generic.IEnumerable<TypeDefinition> All(TypeDefinition t)
    {
        yield return t;
        foreach (var child in t.NestedTypes)
            foreach (var nested in All(child)) yield return nested;
    }
    public static void Run(string input, string output)
    {
        if (File.Exists(output)) throw new IOException("Output already exists");
        var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(Path.GetDirectoryName(input));
        var asm = AssemblyDefinition.ReadAssembly(input, new ReaderParameters { AssemblyResolver = resolver });
        var module = asm.MainModule;
        var helper = module.Types.Single(t => t.Name == "OniNativeStory");
        // Installed S22/S24 clients already contain these adapters. Append to
        // their latest assembly instead of duplicating or replacing old fixes.
        if (helper.Methods.Any(m => m.Name == "CanPatrolStep"))
        {
            AddPresentation(module, helper);
            Write(asm, output);
            return;
        }
        var current = helper.Methods.Single(m => m.Name == "CurrentStep");
        var old = current.Body.Instructions.Select(i => i.Operand).OfType<MethodReference>().ToArray();
        var instance = old.Single(m => m.Name == "get_Instance");
        var parameter = old.Single(m => m.Name == "get_QuestParameter");
        var getType = old.Single(m => m.Name == "getType");
        var fields = current.Body.Instructions.Select(i => i.Operand).OfType<FieldReference>()
            .GroupBy(f => f.Name).ToDictionary(g => g.Key, g => g.First());
        var key = helper.Methods.Single(m => m.Name == "PreviewDialogueChapter");
        foreach (var f in key.Body.Instructions.Select(i => i.Operand).OfType<FieldReference>())
            fields[f.Name] = f;
        // CurrentStep already references step_, chapterId_, areaId_ and questId_.
        foreach (var method in new [] { current, key })
        {
            method.Body = new MethodBody(method);
            method.Body.InitLocals = true;
            var p = new VariableDefinition(parameter.ReturnType);
            method.Body.Variables.Add(p);
            var il = method.Body.GetILProcessor();
            var missing = il.Create(OpCodes.Ldc_I4, method == current ? int.MaxValue : -1);
            il.Emit(OpCodes.Call, instance); il.Emit(OpCodes.Callvirt, parameter); il.Emit(OpCodes.Stloc, p);
            il.Emit(OpCodes.Ldloc, p); il.Emit(OpCodes.Brfalse, missing);
            il.Emit(OpCodes.Ldloc, p); il.Emit(OpCodes.Callvirt, getType); il.Emit(OpCodes.Ldstr, "story");
            var equal = old.Single(m => m.Name == "op_Equality");
            il.Emit(OpCodes.Call, equal); il.Emit(OpCodes.Brfalse, missing);
            if (method == current)
            {
                il.Emit(OpCodes.Ldloc, p); il.Emit(OpCodes.Ldfld, fields["questId_"]);
                il.Emit(OpCodes.Ldc_I4_1); il.Emit(OpCodes.Bgt, missing);
                il.Emit(OpCodes.Ldloc, p); il.Emit(OpCodes.Ldfld, fields["step_"]); il.Emit(OpCodes.Ret);
            }
            else
            {
                var original = il.Create(OpCodes.Ldloc, p);
                il.Emit(OpCodes.Ldloc, p); il.Emit(OpCodes.Ldfld, fields["questId_"]);
                il.Emit(OpCodes.Ldc_I4_1); il.Emit(OpCodes.Bne_Un, original);
                il.Emit(OpCodes.Ldloc, p); il.Emit(OpCodes.Ldfld, fields["chapterId_"]);
                il.Emit(OpCodes.Ldc_I4_2); il.Emit(OpCodes.Bgt, original);
                il.Emit(OpCodes.Ldloc, p); il.Emit(OpCodes.Ldfld, fields["chapterId_"]);
                il.Emit(OpCodes.Ldc_I4, 100); il.Emit(OpCodes.Mul);
                il.Emit(OpCodes.Ldloc, p); il.Emit(OpCodes.Ldfld, fields["areaId_"]);
                il.Emit(OpCodes.Add); il.Emit(OpCodes.Ret);
                il.Append(original); il.Emit(OpCodes.Ldfld, fields["questId_"]);
                il.Emit(OpCodes.Ldc_I4, 10); il.Emit(OpCodes.Mul);
                il.Emit(OpCodes.Ldloc, p); il.Emit(OpCodes.Ldfld, fields["chapterId_"]);
                il.Emit(OpCodes.Add); il.Emit(OpCodes.Ret);
            }
            il.Append(missing); il.Emit(OpCodes.Ret);
        }
        var disable = helper.Methods.Single(m => m.Name == "DisablePreviewActions");
        var writer = disable.Body.GetILProcessor();
        var start = disable.Body.Instructions[0];
        var ret = writer.Create(OpCodes.Ret);
        var prefix = new [] {
            writer.Create(OpCodes.Call, instance), writer.Create(OpCodes.Callvirt, parameter),
            writer.Create(OpCodes.Ldfld, fields["questId_"]), writer.Create(OpCodes.Ldc_I4_1),
            writer.Create(OpCodes.Bne_Un, start),
            writer.Create(OpCodes.Call, instance), writer.Create(OpCodes.Callvirt, parameter),
            writer.Create(OpCodes.Ldfld, fields["chapterId_"]), writer.Create(OpCodes.Ldc_I4_2),
            writer.Create(OpCodes.Bgt, start), ret
        };
        foreach (var i in prefix) writer.InsertBefore(start, i);
        var all = module.Types.SelectMany(All).ToArray();
        var refs = all.SelectMany(t => t.Methods).Where(m => m.HasBody)
            .SelectMany(m => m.Body.Instructions).Select(i => i.Operand).OfType<MethodReference>().ToArray();
        var layouter = all.Single(t => t.FullName == "Script.Layouter");
        var simple = layouter.Fields.Single(f => f.Name == "isAutoSkip_");
        var full = layouter.Fields.Single(f => f.Name == "isFullAutoSkip_");
        var hudType = module.Types.Single(t => t.Name == "QuestHUDController");
        var hud = new FieldDefinition("PatrolHud", FieldAttributes.Public | FieldAttributes.Static, hudType);
        helper.Fields.Add(hud);
        writer.InsertBefore(ret, writer.Create(OpCodes.Ldarg_0));
        writer.InsertBefore(ret, writer.Create(OpCodes.Stsfld, hud));
        var stop = new MethodDefinition("StopPatrolAuto", MethodAttributes.Public | MethodAttributes.Static, module.TypeSystem.Int32);
        helper.Methods.Add(stop);
        var si = stop.Body.GetILProcessor();
        var reset = si.Create(OpCodes.Ldc_I4_0);
        si.Emit(OpCodes.Ldsfld, hud); si.Emit(OpCodes.Brfalse, reset);
        var state = all.Single(t => t.Name == "ToggleButton").Methods.Single(m => m.Name == "set_State");
        foreach (var button in new [] {"autoSkip_", "fullAutoSkip_"})
        {
            si.Emit(OpCodes.Ldsfld, hud); si.Emit(OpCodes.Ldfld, hudType.Fields.Single(f => f.Name == button));
            si.Emit(OpCodes.Ldc_I4_0); si.Emit(OpCodes.Callvirt, state);
        }
        si.Append(reset); si.Emit(OpCodes.Stsfld, simple);
        si.Emit(OpCodes.Ldc_I4_0); si.Emit(OpCodes.Stsfld, full); si.Emit(OpCodes.Ldc_I4_0); si.Emit(OpCodes.Ret);
        var can = new MethodDefinition("CanPatrolStep", MethodAttributes.Public | MethodAttributes.Static, module.TypeSystem.Int32);
        helper.Methods.Add(can); can.Body.InitLocals = true;
        var param = new VariableDefinition(parameter.ReturnType); can.Body.Variables.Add(param);
        var ci = can.Body.GetILProcessor();
        var yes = ci.Create(OpCodes.Ldc_I4_1);
        ci.Emit(OpCodes.Call, instance); ci.Emit(OpCodes.Callvirt, parameter); ci.Emit(OpCodes.Stloc, param);
        var user = refs.First(m => m.Name == "get_Instance" && m.DeclaringType is GenericInstanceType &&
            ((GenericInstanceType)m.DeclaringType).GenericArguments.Any(t => t.Name == "UserStatus"));
        var area = refs.First(m => m.Name == "get_Instance" && m.DeclaringType is GenericInstanceType &&
            ((GenericInstanceType)m.DeclaringType).GenericArguments.Any(t => t.Name == "QuestAreaTableAccessor"));
        var status = module.Types.Single(t => t.Name == "UserStatus");
        ci.Emit(OpCodes.Call, user);
        ci.Emit(OpCodes.Ldsfld, status.Fields.Single(f => f.Name == "missionActionPointkeyName_g"));
        ci.Emit(OpCodes.Callvirt, status.Methods.Single(m => m.Name == "getActionPointValue"));
        ci.Emit(OpCodes.Call, area); ci.Emit(OpCodes.Ldc_I4_1); ci.Emit(OpCodes.Ldc_I4_1);
        ci.Emit(OpCodes.Ldloc, param); ci.Emit(OpCodes.Ldfld, fields["chapterId_"]);
        ci.Emit(OpCodes.Ldloc, param); ci.Emit(OpCodes.Ldfld, fields["areaId_"]);
        ci.Emit(OpCodes.Callvirt, module.Types.Single(t => t.Name == "QuestAreaTableAccessor").Methods.Single(m => m.Name == "getCost" && m.Parameters.Count == 4));
        ci.Emit(OpCodes.Bge, yes); ci.Emit(OpCodes.Call, stop); ci.Emit(OpCodes.Ret); ci.Append(yes); ci.Emit(OpCodes.Ret);
        var bind = module.Types.Single(t => t.Name == "QuestScriptCommand").Methods.Single(m => m.Name == "bindFunctions");
        var template = bind.Body.Instructions.Single(i => (i.Operand as string) == "quest_localCurrentStep");
        var bi = bind.Body.GetILProcessor();
        foreach (var pair in new [] { new { Name="quest_localCanStep", Method=can }, new { Name="quest_localStopAuto", Method=stop } })
        {
            var at = template.Previous.Previous.Previous;
            var end = template.Next.Next.Next.Next.Next.Next;
            for (var instruction = at; instruction != end; instruction = instruction.Next)
            {
                Instruction copy;
                if (instruction == template) copy = bi.Create(OpCodes.Ldstr, pair.Name);
                else if (instruction.OpCode == OpCodes.Ldftn) copy = bi.Create(OpCodes.Ldftn, pair.Method);
                else if (instruction.Operand is MethodReference) copy = bi.Create(instruction.OpCode, (MethodReference)instruction.Operand);
                else if (instruction.Operand is FieldReference) copy = bi.Create(instruction.OpCode, (FieldReference)instruction.Operand);
                else copy = bi.Create(instruction.OpCode);
                bi.InsertBefore(bind.Body.Instructions.Last(), copy);
            }
        }
        var annotate = helper.Methods.Single(m => m.Name == "Annotate");
        var ai = annotate.Body.GetILProcessor();
        var finish = annotate.Body.Instructions.Last();
        var setter = annotate.Body.Instructions.Select(i => i.Operand).OfType<MethodReference>().First(m => m.Name == "set_Item");
        var simpleTest = ai.Create(OpCodes.Ldsfld, simple);
        var writeFull = ai.Create(OpCodes.Ldarg_0);
        ai.InsertBefore(finish, ai.Create(OpCodes.Ldsfld, full)); ai.InsertBefore(finish, ai.Create(OpCodes.Brfalse, simpleTest));
        ai.InsertBefore(finish, writeFull); ai.InsertBefore(finish, ai.Create(OpCodes.Ldstr, "autoMode"));
        ai.InsertBefore(finish, ai.Create(OpCodes.Ldstr, "full")); ai.InsertBefore(finish, ai.Create(OpCodes.Callvirt, setter));
        ai.InsertBefore(finish, ai.Create(OpCodes.Br, finish)); ai.InsertBefore(finish, simpleTest);
        ai.InsertBefore(finish, ai.Create(OpCodes.Brfalse, finish)); ai.InsertBefore(finish, ai.Create(OpCodes.Ldarg_0));
        ai.InsertBefore(finish, ai.Create(OpCodes.Ldstr, "autoMode")); ai.InsertBefore(finish, ai.Create(OpCodes.Ldstr, "simple"));
        ai.InsertBefore(finish, ai.Create(OpCodes.Callvirt, setter));
        AddPresentation(module, helper);
        Write(asm, output);
    }

    private static void Write(AssemblyDefinition assembly, string output)
    {
        using (var stream = new MemoryStream())
        {
            assembly.Write(stream);
            File.WriteAllBytes(output, stream.ToArray());
        }
    }

    private static void AddPresentation(ModuleDefinition module, TypeDefinition helper)
    {
        if (helper.Methods.Any(m => m.Name == "SetPatrolBattlePresentation"))
            throw new InvalidOperationException("Presentation bridge already patched");
        var all = module.Types.SelectMany(All).ToArray();
        var refs = all.SelectMany(t => t.Methods).Where(m => m.HasBody)
            .SelectMany(m => m.Body.Instructions).Select(i => i.Operand).OfType<MethodReference>().ToArray();
        var cache = all.Single(t => t.Name == "QuestDataCache");
        var instance = refs.First(m => m.Name == "get_Instance" && m.DeclaringType is GenericInstanceType &&
            ((GenericInstanceType)m.DeclaringType).GenericArguments.Any(t => t.Name == "QuestDataCache"));
        var encounter = cache.Methods.Single(m => m.Name == "get_EncountId");
        var parameter = cache.Methods.Single(m => m.Name == "get_QuestParameter");
        var progress = parameter.ReturnType.Resolve();
        var getType = progress.Methods.Single(m => m.Name == "getType");
        var equal = refs.First(m => m.DeclaringType.FullName == "System.String" && m.Name == "op_Equality");
        var replay = all.Single(t => t.Name == "BattleReplayData");
        var replayInstance = refs.First(m => m.Name == "get_Instance" && m.DeclaringType is GenericInstanceType &&
            ((GenericInstanceType)m.DeclaringType).GenericArguments.Any(t => t.Name == "BattleReplayData"));
        var replayMode = replay.Methods.Single(m => m.Name == "isInnerReplayMode");
        var pending = new FieldDefinition("PatrolBattleChoice", FieldAttributes.Public | FieldAttributes.Static, module.TypeSystem.Int32);
        var pendingId = new FieldDefinition("PatrolBattleEncounter", FieldAttributes.Public | FieldAttributes.Static, module.TypeSystem.Int32);
        var reportId = new FieldDefinition("PatrolBattleReport", FieldAttributes.Public | FieldAttributes.Static, module.TypeSystem.Int32);
        helper.Fields.Add(pending); helper.Fields.Add(pendingId); helper.Fields.Add(reportId);
        var set = new MethodDefinition("SetPatrolBattlePresentation", MethodAttributes.Public | MethodAttributes.Static, module.TypeSystem.Int32);
        set.Parameters.Add(new ParameterDefinition("choice", ParameterAttributes.None, module.TypeSystem.Int32));
        helper.Methods.Add(set);
        var il = set.Body.GetILProcessor(); var done = il.Create(OpCodes.Ldc_I4_0);
        // Clear stale state even for a bad choice, a new encounter, or a replay.
        foreach (var f in new [] {pending, pendingId, reportId}) { il.Emit(OpCodes.Ldc_I4_0); il.Emit(OpCodes.Stsfld, f); }
        il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldc_I4_1); il.Emit(OpCodes.Bgt_Un, done);
        il.Emit(OpCodes.Call, replayInstance); il.Emit(OpCodes.Callvirt, replayMode); il.Emit(OpCodes.Brtrue, done);
        il.Emit(OpCodes.Call, instance); il.Emit(OpCodes.Callvirt, parameter); il.Emit(OpCodes.Callvirt, getType);
        il.Emit(OpCodes.Ldstr, "story"); il.Emit(OpCodes.Call, equal); il.Emit(OpCodes.Brfalse, done);
        il.Emit(OpCodes.Call, instance); il.Emit(OpCodes.Callvirt, cache.Methods.Single(m => m.Name == "get_lastEventId_"));
        il.Emit(OpCodes.Ldc_I4_6); il.Emit(OpCodes.Bne_Un, done);
        il.Emit(OpCodes.Call, instance); il.Emit(OpCodes.Callvirt, encounter); il.Emit(OpCodes.Ldc_I4_0); il.Emit(OpCodes.Ble, done);
        il.Emit(OpCodes.Call, instance); il.Emit(OpCodes.Callvirt, encounter); il.Emit(OpCodes.Stsfld, pendingId);
        il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldc_I4_1); il.Emit(OpCodes.Add); il.Emit(OpCodes.Stsfld, pending);
        il.Append(done); il.Emit(OpCodes.Ret);

        var mark = new MethodDefinition("MarkPatrolBattleReport", MethodAttributes.Public | MethodAttributes.Static, module.TypeSystem.Void);
        helper.Methods.Add(mark); il = mark.Body.GetILProcessor(); done = il.Create(OpCodes.Ret);
        il.Emit(OpCodes.Ldsfld, pending); il.Emit(OpCodes.Brfalse, done);
        il.Emit(OpCodes.Call, instance); il.Emit(OpCodes.Callvirt, encounter); il.Emit(OpCodes.Stsfld, reportId);
        il.Append(done);
        // Only the authoritative quest execute callback can arm the bridge;
        // setParametersFromHash must have parsed the COMPLETE report first.
        int hooks = 0;
        foreach (var method in all.SelectMany(t => t.Methods).Where(m => m.HasBody &&
            (m.DeclaringType.FullName.Contains("setParameter_as_Quest") || m.Name.Contains("setParameter_as_Quest"))))
        {
            foreach (var instruction in method.Body.Instructions.ToArray())
            {
                var target = instruction.Operand as MethodReference;
                if (target != null && target.Name == "setParametersFromHash")
                { method.Body.GetILProcessor().InsertAfter(instruction, Instruction.Create(OpCodes.Call, mark)); hooks++; }
            }
        }
        if (hooks == 0) throw new InvalidOperationException("Authoritative quest report callback not found");
        var flow = all.Single(t => t.Name == "BattleFlowManager");
        var consume = new MethodDefinition("ConsumePatrolBattlePresentation", MethodAttributes.Public | MethodAttributes.Static, module.TypeSystem.Void);
        consume.Parameters.Add(new ParameterDefinition("flow", ParameterAttributes.None, flow));
        helper.Methods.Add(consume); consume.Body.InitLocals = true;
        var choice = new VariableDefinition(module.TypeSystem.Int32); consume.Body.Variables.Add(choice);
        il = consume.Body.GetILProcessor(); done = il.Create(OpCodes.Ret); var clear = il.Create(OpCodes.Ldc_I4_0);
        il.Emit(OpCodes.Ldsfld, pending); il.Emit(OpCodes.Brfalse, done);
        il.Emit(OpCodes.Ldsfld, pendingId); il.Emit(OpCodes.Call, instance); il.Emit(OpCodes.Callvirt, encounter); il.Emit(OpCodes.Bne_Un, clear);
        il.Emit(OpCodes.Call, replayInstance); il.Emit(OpCodes.Callvirt, replayMode); il.Emit(OpCodes.Brtrue, clear);
        il.Emit(OpCodes.Ldsfld, reportId); il.Emit(OpCodes.Ldsfld, pendingId); il.Emit(OpCodes.Bne_Un, done);
        il.Emit(OpCodes.Ldsfld, pending); il.Emit(OpCodes.Stloc, choice);
        il.Append(clear); il.Emit(OpCodes.Stsfld, pending);
        foreach (var f in new [] {pendingId, reportId}) { il.Emit(OpCodes.Ldc_I4_0); il.Emit(OpCodes.Stsfld, f); }
        // Consumption precedes skipToResult, so replay/next battle cannot inherit it.
        il.Emit(OpCodes.Ldloc, choice); il.Emit(OpCodes.Ldc_I4_1); il.Emit(OpCodes.Bne_Un, done);
        il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Callvirt, flow.Methods.Single(m => m.Name == "skipToResult")); il.Append(done);
        // Update runs after Start and the first native sequence initialization.
        // Waiting here also avoids setReady being overwritten by FlowManager.Start.
        var update = flow.Methods.Single(m => m.Name == "Update");
        var ui = update.Body.GetILProcessor(); var end = CheckedUpdateReturn(update);
        ui.InsertBefore(end, ui.Create(OpCodes.Ldarg_0));
        ui.InsertBefore(end, ui.Create(OpCodes.Ldfld, flow.Fields.Single(f => f.Name == "bReady")));
        ui.InsertBefore(end, ui.Create(OpCodes.Brfalse, end));
        ui.InsertBefore(end, ui.Create(OpCodes.Ldarg_0));
        ui.InsertBefore(end, ui.Create(OpCodes.Ldfld, flow.Fields.Single(f => f.Name == "bFirstUpdate")));
        ui.InsertBefore(end, ui.Create(OpCodes.Brtrue, end));
        ui.InsertBefore(end, ui.Create(OpCodes.Ldarg_0)); ui.InsertBefore(end, ui.Create(OpCodes.Call, consume));

        // Instantiate the same Func<int,int> script proxy as an original binding.
        var bind = all.Single(t => t.Name == "QuestScriptCommand").Methods.Single(m => m.Name == "bindFunctions");
        var template = bind.Body.Instructions.Single(i => (i.Operand as string) == "quest_localCurrentStep");
        var bi = bind.Body.GetILProcessor();
        // Proxy10<TReturn> -> Proxy11<TReturn,TArg> from the native function system.
        var proxy = all.Single(t => t.FullName == "Script.Functions").NestedTypes.Single(t => t.Name == "Proxy11`2");
        var delegateType = new GenericInstanceType(proxy.NestedTypes.Single(t => t.Name.StartsWith("Function")));
        delegateType.GenericArguments.Add(module.TypeSystem.Int32); delegateType.GenericArguments.Add(module.TypeSystem.Int32);
        var ctorDef = delegateType.ElementType.Resolve().Methods.Single(m => m.IsConstructor);
        var ctor = new MethodReference(".ctor", module.TypeSystem.Void, delegateType) { HasThis = true };
        foreach (var p in ctorDef.Parameters) ctor.Parameters.Add(new ParameterDefinition(p.ParameterType));
        var functions = all.Single(t => t.FullName == "Script.Functions");
        var nativeBind = functions.Methods.Single(m => m.Name == "bind" && m.GenericParameters.Count == 2 &&
            m.Parameters.Count == 2 && m.Parameters[1].ParameterType.FullName.Contains("Proxy11"));
        var genericBind = new GenericInstanceMethod(nativeBind);
        genericBind.GenericArguments.Add(module.TypeSystem.Int32); genericBind.GenericArguments.Add(module.TypeSystem.Int32);
        var at = template.Previous.Previous.Previous; var until = template.Next.Next.Next.Next.Next.Next;
        foreach (var instruction in Instructions(at, until))
        {
            Instruction copy;
            if (instruction == template) copy = bi.Create(OpCodes.Ldstr, "quest_localSetBattlePresentation");
            else if (instruction.OpCode == OpCodes.Ldftn) copy = bi.Create(OpCodes.Ldftn, set);
            else if (instruction.OpCode == OpCodes.Newobj) copy = bi.Create(OpCodes.Newobj, ctor);
            else if (instruction.Operand is MethodReference && ((MethodReference)instruction.Operand).Name == "bind") copy = bi.Create(instruction.OpCode, genericBind);
            else if (instruction.Operand is MethodReference) copy = bi.Create(instruction.OpCode, (MethodReference)instruction.Operand);
            else if (instruction.Operand is FieldReference) copy = bi.Create(instruction.OpCode, (FieldReference)instruction.Operand);
            else if (instruction.Operand is VariableDefinition) copy = bi.Create(instruction.OpCode, (VariableDefinition)instruction.Operand);
            else copy = bi.Create(instruction.OpCode);
            bi.InsertBefore(bind.Body.Instructions.Last(), copy);
        }
    }

    private static System.Collections.Generic.IEnumerable<Instruction> Instructions(Instruction start, Instruction end)
    { for (var i = start; i != end; i = i.Next) yield return i; }

    private static bool InRegion(MethodBody body, Instruction point, Instruction start, Instruction end)
    {
        if (start == null) return false;
        int index = body.Instructions.IndexOf(point);
        return index >= body.Instructions.IndexOf(start) &&
            (end == null || index < body.Instructions.IndexOf(end));
    }

    private static Instruction CheckedUpdateReturn(MethodDefinition update)
    {
        var end = update.Body.Instructions.LastOrDefault();
        if (end == null || end.OpCode != OpCodes.Ret || update.Body.ExceptionHandlers.Any(handler =>
            InRegion(update.Body, end, handler.TryStart, handler.TryEnd) ||
            InRegion(update.Body, end, handler.HandlerStart, handler.HandlerEnd) ||
            InRegion(update.Body, end, handler.FilterStart, handler.HandlerStart)))
            throw new InvalidOperationException("BattleFlowManager.Update injection requires an unprotected terminal ret");
        return end;
    }
}
