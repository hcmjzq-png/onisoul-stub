// Run via PowerShell Add-Type with the locally supplied Mono.Cecil dependency.
using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Security.Cryptography;
using Mono.Cecil;
using Mono.Cecil.Cil;
using System.Text;
using System.Globalization;

public static class PatchDebugSurface
{
    private static ModuleDefinition target;
    private static Dictionary<string, TypeDefinition> types;
    public static TypeDefinition ImportHelper(ModuleDefinition destination, AssemblyDefinition addition, string name, bool compilerData = false)
    {
        target=destination;
        var inserted=addition.MainModule.Types.Where(t=>t.Name!="<Module>").ToArray();
        var helper=inserted.SingleOrDefault(t=>t.Name==name);
        if(helper==null || inserted.Any(t=>t!=helper && !(compilerData && t.Name.StartsWith("<PrivateImplementationDetails>")))
            || target.Types.Any(t=>inserted.Any(add=>t.Name==add.Name)))throw new InvalidDataException("Unexpected standalone helper");
        foreach(var t in inserted.SelectMany(All))
        {
            foreach(var f in t.Fields){var force=f.FieldType.FullName;if(f.HasConstant){var value=f.Constant;}if(f.RVA!=0){var data=f.InitialValue;}}
            foreach(var m in t.Methods){var signature=m.FullName;if(m.HasBody){var force=m.Body.Instructions.ToArray();}}
        }
        foreach(var t in inserted){addition.MainModule.Types.Remove(t);target.Types.Add(t);}
        var owner=typeof(TypeReference).GetField("module",System.Reflection.BindingFlags.Instance|System.Reflection.BindingFlags.NonPublic);
        if(owner==null)throw new InvalidDataException("Unsupported Cecil ownership layout");
        foreach(var t in inserted.SelectMany(All))owner.SetValue(t,target);
        types=target.Types.SelectMany(All).ToDictionary(t=>t.FullName);
        foreach(var t in inserted.SelectMany(All))
        {
            t.BaseType=Type(t.BaseType);
            foreach(var f in t.Fields)f.FieldType=Type(f.FieldType);
            foreach(var m in t.Methods)
            {
                m.ReturnType=Type(m.ReturnType);foreach(var p in m.Parameters)p.ParameterType=Type(p.ParameterType);
                if(!m.HasBody)continue;
                foreach(var v in m.Body.Variables)v.VariableType=Type(v.VariableType);
                foreach(var e in m.Body.ExceptionHandlers)if(e.CatchType!=null)e.CatchType=Type(e.CatchType);
                foreach(var i in m.Body.Instructions)
                {
                    if(i.Operand is MethodReference)i.Operand=Method((MethodReference)i.Operand);
                    else if(i.Operand is FieldReference)i.Operand=Field((FieldReference)i.Operand);
                    else if(i.Operand is TypeReference)i.Operand=Type((TypeReference)i.Operand);
                }
            }
        }
        target.AssemblyReferences.Where(r=>r.Name==addition.Name.Name).ToList().ForEach(r=>target.AssemblyReferences.Remove(r));
        return helper;
    }
    private static readonly HashSet<string> NativeWindows = new HashSet<string> {
        "PoliticDebugConstructionMenu", "PoliticDebugProductMenu", "PoliticDebugFarmMenu",
        "PoliticDebugInventoryMenu", "PoliticDebugCardSetMenu", "PoliticDebugErrorMenu",
        "DebugMakeEquip", "DebugMakeEquipMenu", "DebugFindItemInfo", "DebugFindItemInfoMenu",
        "DebugMakeCharacter", "DebugMakeCharacterMenu", "ScriptDebugPlayer", "NavigatorTestWindow",
        "SETestWindow", "BGMTestWindow", "SoundTestMenu", "AssetTest", "BoardTest", "mypageTestWindow",
        "testInputText", "BattleFullTestScene"
    };
    private static IEnumerable<TypeDefinition> All(TypeDefinition t)
    {
        yield return t;
        foreach (var child in t.NestedTypes)
            foreach (var nested in All(child)) yield return nested;
    }
    private static TypeReference Type(TypeReference source)
    {
        if (source == null || source is GenericParameter) return source;
        // Preserve ECMA primitive element types. A new TypeReference for Boolean
        // or Single becomes CLASS/VALUETYPE and the old Mono verifier rejects it.
        switch (source.MetadataType)
        {
            case MetadataType.Void: return target.TypeSystem.Void;
            case MetadataType.Boolean: return target.TypeSystem.Boolean;
            case MetadataType.Char: return target.TypeSystem.Char;
            case MetadataType.SByte: return target.TypeSystem.SByte;
            case MetadataType.Byte: return target.TypeSystem.Byte;
            case MetadataType.Int16: return target.TypeSystem.Int16;
            case MetadataType.UInt16: return target.TypeSystem.UInt16;
            case MetadataType.Int32: return target.TypeSystem.Int32;
            case MetadataType.UInt32: return target.TypeSystem.UInt32;
            case MetadataType.Int64: return target.TypeSystem.Int64;
            case MetadataType.UInt64: return target.TypeSystem.UInt64;
            case MetadataType.Single: return target.TypeSystem.Single;
            case MetadataType.Double: return target.TypeSystem.Double;
            case MetadataType.String: return target.TypeSystem.String;
            case MetadataType.Object: return target.TypeSystem.Object;
            case MetadataType.IntPtr: return target.TypeSystem.IntPtr;
            case MetadataType.UIntPtr: return target.TypeSystem.UIntPtr;
            case MetadataType.TypedByReference: return target.TypeSystem.TypedReference;
        }
        if (source is ByReferenceType) return new ByReferenceType(Type(((ByReferenceType)source).ElementType));
        if (source is ArrayType) return new ArrayType(Type(((ArrayType)source).ElementType), ((ArrayType)source).Rank);
        if (source is GenericInstanceType)
        {
            var generic = (GenericInstanceType)source;
            var result = new GenericInstanceType(Type(generic.ElementType));
            foreach (var arg in generic.GenericArguments) result.GenericArguments.Add(Type(arg));
            return result;
        }
        TypeDefinition definition;
        if (types.TryGetValue(source.FullName, out definition)) return definition;
        if (source.Scope is AssemblyNameReference && source.Scope.Name == "mscorlib")
            return new TypeReference(source.Namespace, source.Name, target, target.TypeSystem.CoreLibrary, source.IsValueType);
        return target.ImportReference(source);
    }
    private static MethodReference Method(MethodReference source)
    {
        if (source is GenericInstanceMethod)
        {
            var old = (GenericInstanceMethod)source;
            var result = new GenericInstanceMethod(Method(old.ElementMethod));
            foreach (var arg in old.GenericArguments) result.GenericArguments.Add(Type(arg));
            return result;
        }
        TypeDefinition local;
        if (types.TryGetValue(source.DeclaringType.FullName, out local))
        {
            var found = local.Methods.SingleOrDefault(m => m.Name == source.Name &&
                m.GenericParameters.Count == source.GenericParameters.Count &&
                m.Parameters.Select(p => p.ParameterType.FullName).SequenceEqual(source.Parameters.Select(p => p.ParameterType.FullName)));
            if (found == null) throw new InvalidDataException("Cannot bind " + source.FullName);
            return found;
        }
        var mapped = new MethodReference(source.Name, Type(source.ReturnType), Type(source.DeclaringType));
        mapped.HasThis = source.HasThis;
        mapped.ExplicitThis = source.ExplicitThis;
        mapped.CallingConvention = source.CallingConvention;
        foreach (var generic in source.GenericParameters) mapped.GenericParameters.Add(new GenericParameter(generic.Name, mapped));
        foreach (var parameter in source.Parameters) mapped.Parameters.Add(new ParameterDefinition(Type(parameter.ParameterType)));
        return mapped;
    }
    private static FieldReference Field(FieldReference source)
    {
        TypeDefinition local;
        if (types.TryGetValue(source.DeclaringType.FullName, out local)) return local.Fields.Single(f => f.Name == source.Name);
        return new FieldReference(source.Name, Type(source.FieldType), Type(source.DeclaringType));
    }
    private static string Fingerprint(MethodDefinition method)
    {
        return Fingerprint(method, true);
    }

    private static string CalledName(Instruction instruction)
    {
        var called = instruction.Operand as MethodReference;
        return called == null ? null : called.Name;
    }

    internal static string Fingerprint(MethodDefinition method, bool stripOwnershipWrappers)
    {
        if (!method.HasBody) return "no body";
        var body = method.Body;
        var rows = body.Instructions.ToList();
        if (stripOwnershipWrappers && method.DeclaringType.Name == "BattleFullTestScene" && method.Name == "load" && rows.Count > 5
            && CalledName(rows[2]) == "NativeEnabled") rows.RemoveRange(0, 5);
        if (stripOwnershipWrappers && NativeWindows.Contains(method.DeclaringType.Name))
        {
            // Only the two-instruction local ownership wrapper is intentional.
            // Strip it for an exact comparison of all original instructions.
            for (int i = rows.Count - 1; i > 0; i--)
            {
                var call = rows[i].Operand as MethodReference;
                if (rows[i].OpCode == OpCodes.Call && call != null
                    && call.DeclaringType.Name == "OniDebugSurface" && call.Name == "NativeEnabled"
                    && rows[i - 1].OpCode == OpCodes.Ldarg_0)
                { rows.RemoveAt(i); rows.RemoveAt(i - 1); i--; }
                else if (rows[i].OpCode == OpCodes.Call && call != null
                    && call.DeclaringType.Name == "OniDebugSurface" && call.Name == "SaveFullTestFile"
                    && rows[i - 1].OpCode == OpCodes.Ldarg_0)
                { rows.RemoveAt(i - 1); i--; }
            }
        }
        var text = new StringBuilder();
        text.Append(body.InitLocals).Append('|');
        foreach (var local in body.Variables) text.Append(local.VariableType.FullName).Append('|');
        foreach (var handler in body.ExceptionHandlers)
        {
            text.Append(handler.HandlerType).Append(':').Append(handler.CatchType == null ? "" : handler.CatchType.FullName);
            foreach (var anchor in new[] {handler.TryStart, handler.TryEnd, handler.HandlerStart, handler.HandlerEnd, handler.FilterStart})
                text.Append(':').Append(anchor == null ? -1 : rows.IndexOf(anchor));
            text.Append('|');
        }
        foreach (var row in rows)
        {
            text.Append(row.OpCode.Name).Append(':');
            var value = row.Operand;
            if (value is Instruction) text.Append(rows.IndexOf((Instruction)value));
            else if (value is Instruction[]) foreach (var anchor in (Instruction[])value) text.Append(rows.IndexOf(anchor)).Append(',');
            else if (stripOwnershipWrappers && value is MethodReference && ((MethodReference)value).DeclaringType.Name == "OniDebugSurface"
                && ((MethodReference)value).Name == "SaveFullTestFile")
                text.Append("System.Boolean BattleFullTestFileInfo::save(System.String,System.String,System.String)");
            else if (value is MemberReference) text.Append(((MemberReference)value).FullName);
            else if (value is VariableDefinition) text.Append(((VariableDefinition)value).Index);
            else if (value is ParameterDefinition) text.Append(((ParameterDefinition)value).Index);
            else if (value is float) text.Append(((float)value).ToString("R", CultureInfo.InvariantCulture));
            else if (value is double) text.Append(((double)value).ToString("R", CultureInfo.InvariantCulture));
            else text.Append(Convert.ToString(value, CultureInfo.InvariantCulture));
            text.Append('|');
        }
        return text.ToString();
    }

    private static void HookCastlePerk(MethodDefinition button)
    {
        var rows = button.Body.Instructions;
        var state = rows.Single(i => CalledName(i) == "ChangeState");
        var native = state.Previous.Previous;
        var swipe = rows.Single(i => CalledName(i) == "get_IsSwipe").Next;
        var open = types["OniPaidPackCompat"].Methods.Single(m => m.Name == "TryOpenCastlePerk");
        if (button.ReturnType.MetadataType != MetadataType.Void || button.Parameters.Count != 0
            || native.OpCode != OpCodes.Ldarg_0 || swipe.OpCode != OpCodes.Brfalse || swipe.Next.OpCode != OpCodes.Ret)
            throw new InvalidDataException("Unexpected castle perk button guards");
        if (swipe.Operand != native)
        {
            var existing = swipe.Operand as Instruction;
            if (existing == null || existing.OpCode != OpCodes.Call || existing.Next == null
                || existing.Operand != open || existing.Next.OpCode != OpCodes.Brfalse
                || existing.Next.Operand != native || existing.Next.Next == null
                || existing.Next.Next.OpCode != OpCodes.Ret || existing.Next.Next.Next != native)
                throw new InvalidDataException("Unexpected existing castle perk hook");
            return;
        }
        var il = button.Body.GetILProcessor();
        var call = il.Create(OpCodes.Call, open);
        il.InsertBefore(native, call);
        il.InsertBefore(native, il.Create(OpCodes.Brfalse, native));
        il.InsertBefore(native, il.Create(OpCodes.Ret));
        swipe.Operand = call;
    }

    private static MethodDefinition BoosterMethod(string type, string name)
    {
        return types[type].Methods.Single(m => m.Name == name);
    }

    private static MethodDefinition BoosterHelper(string name)
    {
        return BoosterMethod("OniPaidPackCompat", name);
    }

    private static Instruction BoosterCall(MethodDefinition method, string owner, string name)
    {
        var calls = method.Body.Instructions.Where(i => Calls(i, owner, name)).ToArray();
        if (calls.Length != 1)
            throw new InvalidDataException(method.FullName + " must call " + owner + "." + name + " once");
        return calls[0];
    }

    private static bool Calls(Instruction instruction, string owner, string name)
    {
        var reference = instruction.Operand as MethodReference;
        return reference != null && reference.DeclaringType.Name == owner && reference.Name == name;
    }

    private static void ReplaceBoosterCall(Instruction call, string helper)
    {
        call.OpCode = OpCodes.Call;
        call.Operand = BoosterHelper(helper);
    }

    private static void InsertBefore(MethodDefinition method, Instruction anchor, params Instruction[] instructions)
    {
        var il = method.Body.GetILProcessor();
        foreach (var instruction in instructions) il.InsertBefore(anchor, instruction);
    }

    private static IEnumerable<MethodDefinition> HookNativeBooster()
    {
        var scene = types["BoosterPackScene"];
        var pack = types["BoosterPackObject"];
        var objectId = pack.Fields.Single(f => f.Name == "nowBoosterPackId_");
        var selected = pack.Fields.Single(f => f.Name == "nowIdIndex_");
        var ids = pack.Fields.Single(f => f.Name == "ids_");
        var receive = scene.Methods.Single(m => m.HasBody && m.Body.Instructions.Any(i =>
            Calls(i, pack.Name, "setUpBooster")));
        InsertBefore(receive, receive.Body.Instructions[0], Instruction.Create(OpCodes.Ldarg_1),
            Instruction.Create(OpCodes.Call, BoosterHelper("ReadNativeBooster")));
        yield return receive;

        var dates = BoosterMethod(pack.Name, "setIds");
        var end = BoosterCall(dates, "BoosterPackTableAccessor", "getEndPeriod");
        var id = new VariableDefinition(target.TypeSystem.String);
        dates.Body.Variables.Add(id);
        InsertBefore(dates, end, Instruction.Create(OpCodes.Dup), Instruction.Create(OpCodes.Stloc, id));
        InsertBefore(dates, end.Next, Instruction.Create(OpCodes.Ldloc, id),
            Instruction.Create(OpCodes.Call, BoosterHelper("NativeBoosterEnd")));
        ReplaceBoosterCall(BoosterCall(dates, "AsyncLoadSprite", "load"), "LoadBoosterCover");
        yield return dates;

        var setup = BoosterMethod(pack.Name, "setUp");
        InsertBefore(setup, setup.Body.Instructions.Last(), Instruction.Create(OpCodes.Ldarg_0),
            Instruction.Create(OpCodes.Ldfld, pack.Fields.Single(f => f.Name == "buttonTicket_")),
            Instruction.Create(OpCodes.Ldarg_0), Instruction.Create(OpCodes.Ldfld, objectId),
            Instruction.Create(OpCodes.Call, BoosterHelper("HideNativeBoosterTicket")));
        foreach (string name in new[] { "setUp", "prevPack", "nextPack" })
        {
            var method = BoosterMethod(pack.Name, name);
            var first = method.Body.Instructions[0];
            InsertBefore(method, first, Instruction.Create(OpCodes.Ldarg_0), Instruction.Create(OpCodes.Ldfld, ids),
                Instruction.Create(OpCodes.Ldarg_0), Instruction.Create(OpCodes.Ldfld, selected),
                Instruction.Create(OpCodes.Call, BoosterHelper("HasBoosterSelection")),
                Instruction.Create(OpCodes.Brtrue, first), Instruction.Create(OpCodes.Ret));
            yield return method;
        }

        var refresh = BoosterMethod(scene.Name, "setCreditAndCharacterNum");
        ReplaceBoosterCall(BoosterCall(refresh, pack.Name, "setUp"), "RefreshBoosterSelection");
        yield return refresh;

        var mask = BoosterMethod("WindowController", "createUIMask");
        var lookup = mask.Body.Instructions.Single(i => Calls(i, "GameObject", "Find") || Calls(i, "OniPlaytest65", "ModalCamera"));
        InsertBefore(mask, lookup.Next, Instruction.Create(OpCodes.Call, BoosterHelper("BindBoosterMaskCamera")));
        yield return mask;

        var recharge = BoosterMethod(scene.Name, "buyCredit");
        recharge.Body.Instructions.Clear();
        recharge.Body.Variables.Clear();
        recharge.Body.ExceptionHandlers.Clear();
        recharge.Body.Instructions.Add(Instruction.Create(OpCodes.Call, BoosterHelper("LocalBoosterRecharge")));
        recharge.Body.Instructions.Add(Instruction.Create(OpCodes.Ret));
        yield return recharge;

        var details = BoosterMethod(pack.Name, "viewHTML");
        var originalDetails = details.Body.Instructions[0];
        InsertBefore(details, originalDetails, Instruction.Create(OpCodes.Ldarg_0), Instruction.Create(OpCodes.Ldfld, objectId),
            Instruction.Create(OpCodes.Call, BoosterHelper("LocalBoosterDetails")),
            Instruction.Create(OpCodes.Brfalse, originalDetails), Instruction.Create(OpCodes.Ret));
        yield return details;

        var button = BoosterMethod("BoosterPack_BuyButton", "setButton");
        var capacity = BoosterCall(button, "UserStatus", "get_MaxCharacterCount");
        InsertBefore(button, capacity.Next, Instruction.Create(OpCodes.Ldarg_3),
            Instruction.Create(OpCodes.Ldarg, button.Parameters.Single(p => p.Name == "useItem")),
            Instruction.Create(OpCodes.Call, BoosterHelper("NativeBoosterCapacity")));
        yield return button;

        var worker = types["BoosterPack_Work"];
        var buy = BoosterMethod(worker.Name, "buyCallBack");
        InsertBefore(buy, buy.Body.Instructions[0], Instruction.Create(OpCodes.Ldarg_1),
            Instruction.Create(OpCodes.Call, BoosterHelper("PrepareNativeBoosterReply")),
            Instruction.Create(OpCodes.Starg, buy.Parameters[0]));
        yield return buy;

        var list = BoosterMethod(worker.Name, "createItemList");
        var enumerators = list.Body.Instructions.Where(i => Calls(i, "Hashtable", "GetEnumerator")).ToArray();
        if (enumerators.Length != 2) throw new InvalidDataException("Unexpected native prize list enumeration");
        foreach (var call in enumerators) ReplaceBoosterCall(call, "OrderedBoosterPrizes");
        yield return list;

        var thumbnail = types["BoosterPackResultObj"].Methods.Single(m => m.Name == "setPrize"
            && m.Body.Instructions.Any(i => Calls(i, "CharacterTableAccessor", "getImageName")));
        var variant = thumbnail.Body.Instructions.Single(i => i.OpCode == OpCodes.Ldstr && Equals(i.Operand, "_1_01"));
        InsertBefore(thumbnail, variant.Next, Instruction.Create(OpCodes.Call, BoosterHelper("NativeBoosterThumbnail")));
        yield return thumbnail;

        var effect = BoosterMethod(worker.Name, "startEffect");
        var originalEffect = effect.Body.Instructions[0];
        InsertBefore(effect, originalEffect, Instruction.Create(OpCodes.Ldarg_0),
            Instruction.Create(OpCodes.Ldfld, worker.Fields.Single(f => f.Name == "itemsList_")),
            Instruction.Create(OpCodes.Ldarg_0), Instruction.Create(OpCodes.Ldfld, worker.Fields.Single(f => f.Name == "boosterPack_")),
            Instruction.Create(OpCodes.Call, BoosterHelper("ShowNativeBoosterInbox")),
            Instruction.Create(OpCodes.Brfalse, originalEffect), Instruction.Create(OpCodes.Ret));
        yield return effect;
    }

    public static string Upgrade(string original, string debugHelper, string paidHelper, string output)
    {
        if (File.Exists(output)) throw new IOException("Refusing to overwrite output");
        var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(Path.GetDirectoryName(original));
        var options = new ReaderParameters { AssemblyResolver = resolver };
        var replacements = new Dictionary<string, string> {
            { "OniDebugSurface", debugHelper }, { "OniPaidPackCompat", paidHelper }
        };
        using (var assembly = AssemblyDefinition.ReadAssembly(original, options))
        {
            if (assembly.Name.HasPublicKey) throw new InvalidDataException("Signed assembly is unsupported");
            var module = assembly.MainModule;
            var others = module.Types.SelectMany(All).SelectMany(t => t.Methods)
                .Where(m => !replacements.ContainsKey(m.DeclaringType.FullName)).ToArray();
            var unchanged = others.ToDictionary(m => m.FullName, m => Fingerprint(m, false));
            var castlePerk = others.Single(m => m.DeclaringType.Name == "PoliticButton" && m.Name == "gotoBooster");
            int changed = 1;
            // Keep both helper assemblies open until Cecil has written the imported types.
            using (var debug = AssemblyDefinition.ReadAssembly(debugHelper, options))
            using (var paid = AssemblyDefinition.ReadAssembly(paidHelper, options))
            {
                foreach (var helper in new[] { debug, paid })
                {
                    string name = helper.Name.Name;
                    var prior = module.Types.Single(t => t.FullName == name);
                    module.Types.Remove(prior);
                    ImportHelper(module, helper, name, true);
                }
                foreach (var method in others.Where(m => m.HasBody))
                foreach (var instruction in method.Body.Instructions)
                {
                    var call = instruction.Operand as MethodReference;
                    var field = instruction.Operand as FieldReference;
                    var type = instruction.Operand as TypeReference;
                    if (call != null && replacements.ContainsKey(call.DeclaringType.FullName)) instruction.Operand = Method(call);
                    else if (field != null && replacements.ContainsKey(field.DeclaringType.FullName)) instruction.Operand = Field(field);
                    else if (type != null && replacements.ContainsKey(type.FullName)) instruction.Operand = Type(type);
                }
                HookCastlePerk(castlePerk);
                unchanged[castlePerk.FullName] = Fingerprint(castlePerk, false);
                if (types["OniPaidPackCompat"].Methods.Any(m => m.Name == "ReadNativeBooster"))
                {
                    var httpCall = BoosterMethod("WebApiClient", "httpCall");
                    BoosterCall(httpCall, "OniPaidPackCompat", "PrepareMutation");
                    foreach (var method in HookNativeBooster())
                    {
                        unchanged[method.FullName] = Fingerprint(method, false);
                        changed++;
                    }
                }
                var chat = others.SingleOrDefault(m => m.DeclaringType.Name == "OniWidescreen52" && m.Name == "LateUpdate");
                if (chat != null)
                {
                    var calls = chat.Body.Instructions.Select(i => i.Operand as MethodReference).Where(m => m != null).ToArray();
                    if (!calls.Any(m => m.Name == "ChatToggleKey" || (m.DeclaringType.FullName == "UnityEngine.Input" && m.Name == "GetKey")))
                    {
                        var key = chat.Body.Instructions.Single(i => i.Operand is MethodReference
                            && ((MethodReference)i.Operand).FullName == "System.Boolean UnityEngine.Input::GetKeyDown(UnityEngine.KeyCode)");
                        if (key.Previous.OpCode != OpCodes.Ldc_I4 || !Equals(key.Previous.Operand, 290))
                            throw new InvalidDataException("Unexpected widescreen chat key");
                        key.Operand = types["OniDebugSurface"].Methods.Single(m => m.Name == "ChatToggleKey");
                        unchanged[chat.FullName] = Fingerprint(chat, false);
                        changed++;
                    }
                }
                assembly.Write(output);
            }
            using (var verified = AssemblyDefinition.ReadAssembly(output, options))
            {
                var methods = verified.MainModule.Types.SelectMany(All).SelectMany(t => t.Methods).ToDictionary(m => m.FullName);
                foreach (var pair in unchanged)
                    if (!methods.ContainsKey(pair.Key) || Fingerprint(methods[pair.Key], false) != pair.Value)
                        throw new InvalidDataException("Unrelated client method changed: " + pair.Key);
            }
            return "Upgraded F8/F9; changed " + changed + " original methods and preserved "
                + (unchanged.Count - changed) + " other client methods";
        }
    }
    public static string Run(string original, string helper, string output, bool paidPack = false, bool replace = false, bool daily = false)
    {
        if (File.Exists(output)) throw new IOException("Refusing to overwrite output");
        var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(Path.GetDirectoryName(original));
        resolver.AddSearchDirectory(Path.GetDirectoryName(helper));
        var assembly = AssemblyDefinition.ReadAssembly(original, new ReaderParameters { AssemblyResolver = resolver });
        target = assembly.MainModule;
        var unchanged = target.Types.SelectMany(All).SelectMany(t => t.Methods)
            .Where(m => !(m.DeclaringType.Name == "ClockTimer" && m.Name == "OnGUI")
                     && !(!paidPack && m.DeclaringType.Name == "BattleEnvironment" && m.Name == "Start")
                     && !(replace && m.DeclaringType.Name == "OniPaidPackCompat"))
            .Where(m => !(daily && m.DeclaringType.Name == "StreamingSceneChanger" && m.Name == "processForce"))
            .Where(m => !(daily && m.DeclaringType.Name == "TitleTransition" && m.Name == "isClick"))
            .ToDictionary(m => m.FullName, Fingerprint);
        if (assembly.Name.HasPublicKey) throw new InvalidDataException("Signed assembly is unsupported");
        if (replace)
        {
            if (!paidPack) throw new InvalidDataException("Replacement requires local compatibility mode");
            var prior = target.Types.Single(t => t.Name == "OniPaidPackCompat");
            var calls = target.Types.SelectMany(All).Where(t => t != prior).SelectMany(t => t.Methods).Where(m => m.HasBody)
                .SelectMany(m => m.Body.Instructions.Where(i => i.Operand is MethodReference
                    && ((MethodReference)i.Operand).DeclaringType.FullName == prior.FullName)
                    .Select(i => new { Method = m, Instruction = i })).ToArray();
            var installCalls = calls.Where(c => c.Method.DeclaringType.Name == "ClockTimer" && c.Method.Name == "OnGUI"
                && ((MethodReference)c.Instruction.Operand).Name == "Install").ToArray();
            var sceneCalls = calls.Where(c => c.Method.DeclaringType.Name == "StreamingSceneChanger" && c.Method.Name == "processForce"
                && ((MethodReference)c.Instruction.Operand).Name == "TryOpenDaily").ToArray();
            if (installCalls.Length != 1 || calls.Length != 1 + sceneCalls.Length || sceneCalls.Length > 1 || sceneCalls.Length == 1 && !daily)
                throw new InvalidDataException("Unexpected compatibility helper callers");
            installCalls[0].Method.Body.GetILProcessor().Remove(installCalls[0].Instruction);
            if (sceneCalls.Length == 1)
            {
                var scene = sceneCalls[0].Method; var rows = scene.Body.Instructions.Take(4).ToArray();
                if (rows.Length != 4 || rows[0].OpCode != OpCodes.Ldarg_1 || rows[1] != sceneCalls[0].Instruction
                    || rows[2].OpCode != OpCodes.Brfalse || rows[2].Operand != scene.Body.Instructions[4] || rows[3].OpCode != OpCodes.Ret)
                    throw new InvalidDataException("Unexpected existing daily hook");
                foreach(var row in rows) scene.Body.GetILProcessor().Remove(row);
                var click = target.Types.Single(t=>t.Name=="TitleTransition").Methods.Single(m=>m.Name=="isClick");
                var titleRows=click.Body.Instructions.Take(8).ToArray();
                if(titleRows.Length!=8 || titleRows[0].OpCode!=OpCodes.Ldarg_0 || !(titleRows[1].Operand is FieldReference)
                    || ((FieldReference)titleRows[1].Operand).Name!="isSkippable_"
                    || CalledName(titleRows[4])!="GetKeyDown" || titleRows[7].OpCode!=OpCodes.Ret
                    || titleRows[2].Operand!=click.Body.Instructions[8] || titleRows[5].Operand!=click.Body.Instructions[8])
                    throw new InvalidDataException("Unexpected existing keyboard title hook");
                foreach(var row in titleRows) click.Body.GetILProcessor().Remove(row);
            }
            target.Types.Remove(prior);
        }
        if (target.Types.Any(t => t.Name == (paidPack ? "OniPaidPackCompat" : "OniDebugSurface")))
            throw new InvalidDataException("Selected local client helper is already installed");
        if (paidPack && !target.Types.Any(t => t.Name == "OniDebugSurface"))
            throw new InvalidDataException("Paid compatibility UI requires the existing local F8 gate");
        var addition = AssemblyDefinition.ReadAssembly(helper, new ReaderParameters { AssemblyResolver = resolver });
        var inserted = addition.MainModule.Types.Where(t => t.Name != "<Module>").ToArray();
        foreach (var t in inserted.SelectMany(All))
        {
            foreach (var f in t.Fields) { var force = f.FieldType.FullName; if (f.HasConstant) { var value = f.Constant; } }
            foreach (var m in t.Methods) { var signature = m.FullName; if (m.HasBody) { var force = m.Body.Instructions.ToArray(); } }
        }
        foreach (var t in inserted) { addition.MainModule.Types.Remove(t); target.Types.Add(t); }
        var owner = typeof(TypeReference).GetField("module", System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic);
        if (owner == null) throw new InvalidDataException("Unsupported Cecil ownership layout");
        foreach (var t in inserted.SelectMany(All)) owner.SetValue(t, target);
        types = target.Types.SelectMany(All).ToDictionary(t => t.FullName);
        foreach (var t in inserted.SelectMany(All))
        {
            t.BaseType = Type(t.BaseType);
            foreach (var f in t.Fields) f.FieldType = Type(f.FieldType);
            foreach (var m in t.Methods)
            {
                m.ReturnType = Type(m.ReturnType);
                foreach (var p in m.Parameters) p.ParameterType = Type(p.ParameterType);
                if (!m.HasBody) continue;
                foreach (var v in m.Body.Variables) v.VariableType = Type(v.VariableType);
                foreach (var e in m.Body.ExceptionHandlers) if (e.CatchType != null) e.CatchType = Type(e.CatchType);
                foreach (var i in m.Body.Instructions)
                {
                    if (i.Operand is MethodReference) i.Operand = Method((MethodReference)i.Operand);
                    else if (i.Operand is FieldReference) i.Operand = Field((FieldReference)i.Operand);
                    else if (i.Operand is TypeReference) i.Operand = Type((TypeReference)i.Operand);
                }
            }
        }
        var global = types["ClockTimer"].Methods.Single(m => m.Name == "OnGUI");
        var globalIl = global.Body.GetILProcessor();
        globalIl.InsertBefore(global.Body.Instructions[0], globalIl.Create(OpCodes.Call,
            types[paidPack ? "OniPaidPackCompat" : "OniDebugSurface"].Methods.Single(m => m.Name == "Install")));
        if (paidPack)
        {
            if (daily)
            {
                var method = types["StreamingSceneChanger"].Methods.Single(m => m.Name == "processForce");
                if (method.ReturnType.FullName != "System.Void" || method.Parameters.Count != 3
                    || method.Parameters[0].ParameterType.FullName != "System.String")
                    throw new InvalidDataException("Unexpected scene-change signature");
                var open = types["OniPaidPackCompat"].Methods.Single(m => m.Name == "TryOpenDaily");
                var il = method.Body.GetILProcessor(); var dailyFirst = method.Body.Instructions[0];
                il.InsertBefore(dailyFirst, il.Create(OpCodes.Ldarg_1));
                il.InsertBefore(dailyFirst, il.Create(OpCodes.Call, open));
                il.InsertBefore(dailyFirst, il.Create(OpCodes.Brfalse, dailyFirst));
                il.InsertBefore(dailyFirst, il.Create(OpCodes.Ret));
                // The local compatibility client also supports Enter on the
                // existing skippable title screens. No session/restore bypass.
                var transition = types["TitleTransition"];
                var click = transition.Methods.Single(m => m.Name == "isClick");
                var key = (MethodReference)types["OniPaidPackCompat"].Methods.Single(m => m.Name == "Update").Body.Instructions
                    .First(i => i.Operand is MethodReference && ((MethodReference)i.Operand).Name == "GetKeyDown").Operand;
                var titleIl=click.Body.GetILProcessor();var titleFirst=click.Body.Instructions[0];
                titleIl.InsertBefore(titleFirst,titleIl.Create(OpCodes.Ldarg_0));
                titleIl.InsertBefore(titleFirst,titleIl.Create(OpCodes.Ldfld,transition.Fields.Single(f=>f.Name=="isSkippable_")));
                titleIl.InsertBefore(titleFirst,titleIl.Create(OpCodes.Brfalse,titleFirst));
                titleIl.InsertBefore(titleFirst,titleIl.Create(OpCodes.Ldc_I4,13));
                titleIl.InsertBefore(titleFirst,titleIl.Create(OpCodes.Call,key));
                titleIl.InsertBefore(titleFirst,titleIl.Create(OpCodes.Brfalse,titleFirst));
                titleIl.InsertBefore(titleFirst,titleIl.Create(OpCodes.Ldc_I4_1));
                titleIl.InsertBefore(titleFirst,titleIl.Create(OpCodes.Ret));
            }
            target.AssemblyReferences.Where(r => r.Name == addition.Name.Name).ToList()
                .ForEach(r => target.AssemblyReferences.Remove(r));
            assembly.Write(output);
            using (var verified = AssemblyDefinition.ReadAssembly(output, new ReaderParameters { AssemblyResolver = resolver }))
            {
                var methods = verified.MainModule.Types.SelectMany(All).SelectMany(t => t.Methods).ToDictionary(m => m.FullName);
                foreach (var pair in unchanged)
                    if (!methods.ContainsKey(pair.Key) || Fingerprint(methods[pair.Key]) != pair.Value)
                        throw new InvalidDataException("Unrelated client method changed: " + pair.Key);
            }
            return "Inserted local paid-pack compatibility UI; preserved " + unchanged.Count + " other methods";
        }
        var battle = types["BattleEnvironment"].Methods.Single(m => m.Name == "Start");
        var battleIl = battle.Body.GetILProcessor();
        var first = battle.Body.Instructions[0];
        battleIl.InsertBefore(first, battleIl.Create(OpCodes.Ldarg_0));
        battleIl.InsertBefore(first, battleIl.Create(OpCodes.Call,
            types["OniDebugSurface"].Methods.Single(m => m.Name == "BeforeBattle")));
        int guards = 0;
        foreach (var native in target.Types.Where(t => NativeWindows.Contains(t.Name)))
        foreach (var method in native.Methods.Where(m => !m.IsStatic && m.HasBody))
        {
            var il = method.Body.GetILProcessor();
            foreach (var instruction in method.Body.Instructions.ToArray())
            {
                var called = instruction.Operand as MethodReference;
                if (called == null || !(instruction.OpCode == OpCodes.Call || instruction.OpCode == OpCodes.Callvirt)) continue;
                if (!((called.DeclaringType.Name == "Configs" && called.Name == "get_IsDebugMode")
                    || (called.DeclaringType.Name == "GlobalDebugMenu" && called.Name == "get_IsEnableDebug"))) continue;
                var self = il.Create(OpCodes.Ldarg_0);
                il.InsertAfter(instruction, self);
                il.InsertAfter(self, il.Create(OpCodes.Call, types["OniDebugSurface"].Methods.Single(m => m.Name == "NativeEnabled")));
                guards++;
            }
        }
        // The WebPlayer denies FullTest's local file access. Keep its in-memory
        // selector data, and only bypass disk operations for our owned window.
        var selector = types["BattleFullTestScene"];
        var load = selector.Methods.Single(m => m.Name == "load");
        if (load.ReturnType.MetadataType != MetadataType.Void) throw new InvalidDataException("Unexpected FullTest load signature");
        var loadIl = load.Body.GetILProcessor();
        var loadFirst = load.Body.Instructions[0];
        loadIl.InsertBefore(loadFirst, loadIl.Create(OpCodes.Ldc_I4_0));
        loadIl.InsertBefore(loadFirst, loadIl.Create(OpCodes.Ldarg_0));
        loadIl.InsertBefore(loadFirst, loadIl.Create(OpCodes.Call, types["OniDebugSurface"].Methods.Single(m => m.Name == "NativeEnabled")));
        loadIl.InsertBefore(loadFirst, loadIl.Create(OpCodes.Brfalse, loadFirst));
        loadIl.InsertBefore(loadFirst, loadIl.Create(OpCodes.Ret));
        var save = selector.Methods.Single(m => m.Name == "save");
        var fileSave = save.Body.Instructions.Single(i => i.Operand is MethodReference
            && ((MethodReference)i.Operand).DeclaringType.Name == "BattleFullTestFileInfo"
            && ((MethodReference)i.Operand).Name == "save");
        if (((MethodReference)fileSave.Operand).FullName != "System.Boolean BattleFullTestFileInfo::save(System.String,System.String,System.String)")
            throw new InvalidDataException("Unexpected FullTest file save signature");
        save.Body.GetILProcessor().InsertBefore(fileSave, Instruction.Create(OpCodes.Ldarg_0));
        fileSave.Operand = types["OniDebugSurface"].Methods.Single(m => m.Name == "SaveFullTestFile");
        target.AssemblyReferences.Where(r => r.Name == addition.Name.Name).ToList()
            .ForEach(r => target.AssemblyReferences.Remove(r));
        assembly.Write(output);
        using (var verified = AssemblyDefinition.ReadAssembly(output, new ReaderParameters { AssemblyResolver = resolver }))
        {
            var methods = verified.MainModule.Types.SelectMany(All).SelectMany(t => t.Methods).ToDictionary(m => m.FullName);
            foreach (var pair in unchanged)
                if (!methods.ContainsKey(pair.Key) || Fingerprint(methods[pair.Key]) != pair.Value)
                    throw new InvalidDataException("Unrelated original method changed: " + pair.Key);
        }
        return "Inserted F8 debug surface; hooked ClockTimer.OnGUI and BattleEnvironment.Start; local ownership checks: " + guards;
    }
}
