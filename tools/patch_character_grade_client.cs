using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchCharacterGradeClient
{
    private static IEnumerable<TypeDefinition> Types(TypeDefinition type)
    {
        yield return type;
        foreach (var nested in type.NestedTypes.SelectMany(Types)) yield return nested;
    }

    private static void SetButtonCount(MethodDefinition method)
    {
        var limit = method.Body.Instructions.Single(i => i.Operand is MethodReference &&
            ((MethodReference)i.Operand).FullName == "System.Int32 DefinesTableAccessor::getCharacterGradeLimit()");
        var setup = method.Body.Instructions.Take(3).ToArray();
        var singleton = setup[0];
        var getter = singleton.Operand as MethodReference;
        if (singleton.OpCode != OpCodes.Call || getter == null || getter.Name != "get_Instance" ||
            !getter.DeclaringType.FullName.Contains("<DefinesTableAccessor>") || setup[2].Next != limit ||
            !((setup[1].OpCode == OpCodes.Stloc_0 && setup[2].OpCode == OpCodes.Ldloc_0) ||
              (setup[1].OpCode == OpCodes.Stloc_S && setup[2].OpCode == OpCodes.Ldloc_S &&
               setup[1].Operand == setup[2].Operand)))
            throw new InvalidDataException("Unexpected grade limit receiver in " + method.Name);

        foreach (var instruction in setup)
        {
            instruction.OpCode = OpCodes.Nop;
            instruction.Operand = null;
        }
        limit.OpCode = OpCodes.Ldc_I4_S;
        limit.Operand = (sbyte)10;
    }

    private static void SetWildcardPreview(MethodDefinition method, MethodDefinition characterCode)
    {
        var check = method.Body.Instructions.Single(i => i.Operand is MethodReference &&
            ((MethodReference)i.Operand).FullName == "System.Boolean DeckScene::checkWildCard(CharacterStatus)");
        var loadFood = check.Next.Next;
        var readGrade = loadFood.Next;
        var getter = readGrade.Operand as MethodReference;
        if (check.Next.OpCode != OpCodes.Brfalse || loadFood.OpCode != OpCodes.Ldarg_2 ||
            readGrade.OpCode != OpCodes.Callvirt || getter == null ||
            getter.FullName != "System.Int32 CharacterStatus::get_Grade()" || readGrade.Next.OpCode != OpCodes.Stloc_0)
            throw new InvalidDataException("Unexpected wildcard preview branch");

        // The stub uses the numbered offering's tier even if the old save
        // stores the offering itself as G1. Use the same tier for the preview.
        var il = method.Body.GetILProcessor();
        il.InsertBefore(loadFood, il.Create(OpCodes.Ldc_I4, 65537));
        readGrade.Operand = characterCode;
        il.InsertAfter(readGrade, il.Create(OpCodes.Sub));
    }

    public static string[] Run(string original, string output, int openGrade)
    {
        if (File.Exists(output)) throw new IOException("Refusing to overwrite output");
        var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(Path.GetDirectoryName(original));
        var parameters = new ReaderParameters {AssemblyResolver = resolver};
        using (var assembly = AssemblyDefinition.ReadAssembly(original, parameters))
        {
            var library = assembly.MainModule.GetType("mypageLibrary");
            var create = library.Methods.Single(m => m.Name == "createGradeButtons");
            var settings = library.Methods.Single(m => m.Name == "setGradeButtonSetting");
            var check = library.Methods.Single(m => m.Name == "checkGrade" && m.Parameters.Count == 2);
            var click = library.Methods.Single(m => m.Name == "onPushGrade" && m.Parameters.Count == 1);
            var selected = library.Fields.Single(f => f.Name == "charaId_");
            var odds = assembly.MainModule.GetType("DeckConflate_Evo").Methods.Single(m => m.Name == "getSuccessOdds");
            var characterCode = assembly.MainModule.GetType("CharacterStatus").Methods.Single(m => m.Name == "get_CharacterCode");
            var changed = new[] {create, settings, check, click, odds};
            var preserved = assembly.MainModule.Types.SelectMany(Types).SelectMany(t => t.Methods)
                .Where(m => !changed.Contains(m)).ToDictionary(m => m.FullName, ClientIlSupport.Fingerprint);

            // Retain the original five-column grid and its independent row spacing.
            var spacing = create.Body.Instructions.Where(i => i.OpCode == OpCodes.Ldc_R4)
                .Select(i => (float)i.Operand);
            if (!spacing.SequenceEqual(new[] {12f, 52f, -436f, 24f, -0.1f}) ||
                !Enumerable.Range(1, 10).All(grade => library.Methods.Any(m => m.Name == "onGrade" + grade)))
                throw new InvalidDataException("Unexpected original grade button layout or callbacks");
            SetButtonCount(create);
            SetButtonCount(settings);
            SetWildcardPreview(odds, characterCode);

            // Keep the original history predicate for available grades. Old
            // saves can legitimately contain grades above the current opening.
            var il = check.Body.GetILProcessor();
            var history = check.Body.Instructions[0];
            var unavailable = il.Create(OpCodes.Ldc_I4_0);
            foreach (var instruction in new[] {il.Create(OpCodes.Ldarg_2), il.Create(OpCodes.Ldc_I4_1),
                il.Create(OpCodes.Blt_S, unavailable), il.Create(OpCodes.Ldarg_2), il.Create(OpCodes.Ldc_I4, openGrade),
                il.Create(OpCodes.Ble_S, history), unavailable, il.Create(OpCodes.Ret)})
                il.InsertBefore(history, instruction);

            il = click.Body.GetILProcessor();
            var loadArt = click.Body.Instructions[0];
            foreach (var instruction in new[] {il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldarg_0),
                il.Create(OpCodes.Ldfld, selected), il.Create(OpCodes.Ldarg_1), il.Create(OpCodes.Call, check),
                il.Create(OpCodes.Brtrue_S, loadArt), il.Create(OpCodes.Ret)})
                il.InsertBefore(loadArt, instruction);

            assembly.Write(output);
            using (var verified = AssemblyDefinition.ReadAssembly(output, parameters))
            {
                var methods = verified.MainModule.Types.SelectMany(Types).SelectMany(t => t.Methods)
                    .ToDictionary(m => m.FullName);
                foreach (var entry in preserved)
                    if (ClientIlSupport.Fingerprint(methods[entry.Key]) != entry.Value)
                        throw new InvalidDataException("Unrelated method changed: " + entry.Key);
                return changed.Select(m => methods[m.FullName].MetadataToken.ToUInt32().ToString("X8")).ToArray();
            }
        }
    }
}
