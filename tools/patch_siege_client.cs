using System;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchSiegeClient
{
    private static MethodDefinition Method(ModuleDefinition module, string type, string name)
    {
        return module.GetType(type).Methods.Single(m => m.Name == name);
    }

    private static bool Calls(Instruction row, string name)
    {
        var method = row.Operand as MethodReference;
        return method != null && method.Name == name;
    }

    private static Instruction LoadString(MethodDefinition method, string value)
    {
        return method.Body.Instructions.Single(i => i.OpCode == OpCodes.Ldstr && (string)i.Operand == value);
    }

    private static void OmitRange(MethodDefinition method, Instruction start, Instruction stop)
    {
        var rows = method.Body.Instructions;
        int first = rows.IndexOf(start), last = rows.IndexOf(stop);
        if (first < 0 || last <= first)
            throw new InvalidDataException("Unexpected Siege IL block in " + method.FullName);
        var omitted = rows.Skip(first).Take(last - first).ToArray();
        if (method.Body.ExceptionHandlers.Any(handler => new[] {
            handler.TryStart, handler.TryEnd, handler.HandlerStart, handler.HandlerEnd, handler.FilterStart
        }.Any(omitted.Contains)))
            throw new InvalidDataException("Unexpected exception boundary inside omitted Siege IL block");
        foreach (var row in rows.Except(omitted))
        {
            var branch = row.Operand as Instruction;
            var branches = row.Operand as Instruction[];
            if (omitted.Contains(branch) || (branches != null && branches.Any(omitted.Contains)))
                throw new InvalidDataException("Unexpected branch into omitted Siege IL block");
        }
        foreach (var row in omitted)
        {
            row.OpCode = OpCodes.Nop;
            row.Operand = null;
        }
    }

    private static void BypassFirstEntry(ModuleDefinition module)
    {
        var entry = Method(module, "PoliticButton", "goSiegeBrief");
        var firstTest = entry.Body.Instructions.Single(i => Calls(i, "get_IsFirstTime"));
        var openTest = LoadString(entry, "open").Previous.Previous;
        if (firstTest.Previous.OpCode != OpCodes.Ldloc_0 || openTest.OpCode != OpCodes.Ldloc_0)
            throw new InvalidDataException("Unexpected Siege entry layout");
        OmitRange(entry, firstTest.Previous, openTest);

        var boot = Method(module, "PoliticFSMStartup", "loginWait");
        var announcement = boot.Body.Instructions.Single(i => i.OpCode == OpCodes.Ldsfld &&
            ((FieldReference)i.Operand).Name == "siegeFileName_");
        var normal = boot.Body.Instructions.Single(i => i.OpCode == OpCodes.Ldsfld &&
            ((FieldReference)i.Operand).Name == "defaultFileName_");
        announcement.Operand = normal.Operand;
    }

    private static void BindRival(ModuleDefinition module, FieldDefinition ticket)
    {
        var target = Method(module, "vsSetting_Siege", "enemySet");
        var battle = Method(module, "BattleLogManager", "setParameter_as_Siege");
        var getCache = (MethodReference)battle.Body.Instructions.Single(i =>
            Calls(i, "get_Instance") && ((MethodReference)i.Operand).DeclaringType.FullName.Contains("vsSettingCache")).Operand;
        var writeEnemy = Method(module, "vsSettingCache", "set_EnemyToken");
        var empty = target.DeclaringType.Fields.Single(f => f.Name == "enemyEmpty");
        var table = target.Parameters[0].ParameterType;
        var get = new MethodReference("get_Item", module.TypeSystem.Object, table) { HasThis = true };
        get.Parameters.Add(new ParameterDefinition(module.TypeSystem.Object));
        var il = target.Body.GetILProcessor();
        var first = target.Body.Instructions[0];
        var noRival = il.Create(OpCodes.Ldstr, "");
        var save = il.Create(OpCodes.Stsfld, ticket);
        foreach (var row in new[] {
            il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldc_I4_0), il.Create(OpCodes.Stfld, empty),
            il.Create(OpCodes.Ldarg_1), il.Create(OpCodes.Brfalse, noRival),
            il.Create(OpCodes.Ldarg_1), il.Create(OpCodes.Ldstr, "playerId"),
            il.Create(OpCodes.Callvirt, get), il.Create(OpCodes.Isinst, module.TypeSystem.String),
            il.Create(OpCodes.Br, save), noRival, save, il.Create(OpCodes.Call, getCache),
            il.Create(OpCodes.Ldsfld, ticket), il.Create(OpCodes.Callvirt, writeEnemy)
        }) il.InsertBefore(first, row);

        var change = Method(module, "vsSetting_Siege", "changeMode");
        var assignment = change.Body.Instructions.First(i => i.OpCode == OpCodes.Stfld);
        var old = change.Body.Instructions[0];
        if (old.OpCode != OpCodes.Ldarg_0 || assignment.Previous.Previous.OpCode != OpCodes.Ldarg_0)
            throw new InvalidDataException("Unexpected Siege state switch");
        OmitRange(change, old, assignment.Previous.Previous);
    }

    private static void AddTicket(ModuleDefinition module, FieldDefinition ticket, string name, string api)
    {
        var method = Method(module, "WebApiClient", name);
        var load = LoadString(method, api).Next;
        var at = load.Next;
        var table = module.GetType("WebApiClient").Methods.Single(m => m.Name == "siegeDischarge")
            .Body.Variables.First(v => v.VariableType.FullName == "System.Collections.Hashtable").VariableType;
        var add = new MethodReference("Add", module.TypeSystem.Void, table) { HasThis = true };
        add.Parameters.Add(new ParameterDefinition(module.TypeSystem.Object));
        add.Parameters.Add(new ParameterDefinition(module.TypeSystem.Object));
        var il = method.Body.GetILProcessor();
        foreach (var row in new[] { il.Create(OpCodes.Dup), il.Create(OpCodes.Ldstr, "siegeTicket"),
                                    il.Create(OpCodes.Ldsfld, ticket), il.Create(OpCodes.Callvirt, add) })
            il.InsertBefore(at, row);
    }

    private static void TrophyOperation(ModuleDefinition module)
    {
        var method = Method(module, "WebApiClient", "receiveEventsTrophy");
        var il = method.Body.GetILProcessor();
        var before = LoadString(method, "trophy/completeTrophy").Next.Next;
        var table = method.Body.Variables.First(v => v.VariableType.FullName == "System.Collections.Hashtable").VariableType;
        var guid = new TypeReference("System", "Guid", module, module.TypeSystem.Object.Scope, true);
        var add = new MethodReference("Add", module.TypeSystem.Void, table) { HasThis = true };
        add.Parameters.Add(new ParameterDefinition(module.TypeSystem.Object));
        add.Parameters.Add(new ParameterDefinition(module.TypeSystem.Object));
        var equals = new MethodReference("op_Equality", module.TypeSystem.Boolean, module.TypeSystem.String);
        equals.Parameters.Add(new ParameterDefinition(module.TypeSystem.String));
        equals.Parameters.Add(new ParameterDefinition(module.TypeSystem.String));
        var value = new VariableDefinition(guid);
        method.Body.Variables.Add(value);
        var create = new MethodReference("NewGuid", guid, guid);
        var toString = new MethodReference("ToString", module.TypeSystem.String, guid) { HasThis = true };
        foreach (var row in new[] {
            il.Create(OpCodes.Ldarg_1), il.Create(OpCodes.Ldstr, "siegeBattle"),
            il.Create(OpCodes.Call, equals), il.Create(OpCodes.Brfalse, before),
            il.Create(OpCodes.Dup), il.Create(OpCodes.Ldstr, "operationId"),
            il.Create(OpCodes.Call, create), il.Create(OpCodes.Stloc, value), il.Create(OpCodes.Ldloca, value),
            il.Create(OpCodes.Call, toString), il.Create(OpCodes.Callvirt, add)
        }) il.InsertBefore(before, row);
    }

    public static void Run(string source, string output, string references)
    {
        var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(references);
        using (var assembly = AssemblyDefinition.ReadAssembly(source, new ReaderParameters { AssemblyResolver = resolver }))
        {
            var module = assembly.MainModule;
            var ticket = new FieldDefinition("localSiegeTicket", FieldAttributes.Assembly | FieldAttributes.Static, module.TypeSystem.String);
            module.GetType("WebApiClient").Fields.Add(ticket);
            BypassFirstEntry(module);
            BindRival(module, ticket);
            AddTicket(module, ticket, "siegeOpeningBet", "siege/openingBet");
            AddTicket(module, ticket, "siegeDischarge", "siege/discharge");
            TrophyOperation(module);
            assembly.Write(output);
        }
    }
}
