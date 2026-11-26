using System;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

// Extend the already installed local story adapter. Never rebuild from an old
// app baseline: retain all other client fixes and its original endpoints.
public static class PatchPatrolClient
{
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
        asm.Write(output);
    }
}
