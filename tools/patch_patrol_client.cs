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
        asm.Write(output);
    }
}
