using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Security.Cryptography;
using System.Text;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchPerfTier3
{
    static IEnumerable<TypeDefinition> All(TypeDefinition t) {
        yield return t; foreach (var c in t.NestedTypes) foreach (var row in All(c)) yield return row;
    }
    static string Hash(string value) {
        using (var hash = SHA256.Create()) return BitConverter.ToString(hash.ComputeHash(Encoding.UTF8.GetBytes(value))).Replace("-", "").ToLowerInvariant();
    }
    static string Json(string value) { return "\"" + value.Replace("\\", "\\\\").Replace("\"", "\\\"") + "\""; }
    static MethodDefinition AddStateBridge(ModuleDefinition module) {
        var loader = module.Types.Single(t => t.FullName == "Loader");
        if (loader.Methods.Any(m => m.Name == "oniPerfRequestValid")) throw new InvalidDataException("Loader state bridge already exists");
        var queue = loader.NestedTypes.Single(t => t.Name == "LoadQueue");
        var bridge = new MethodDefinition("oniPerfRequestValid", MethodAttributes.Public | MethodAttributes.Static | MethodAttributes.HideBySig, module.TypeSystem.Boolean);
        bridge.Parameters.Add(new ParameterDefinition("owner", ParameterAttributes.None, loader));
        bridge.Parameters.Add(new ParameterDefinition("queue", ParameterAttributes.None, module.TypeSystem.Object));
        loader.Methods.Add(bridge);
        var il = bridge.Body.GetILProcessor(); var disposed = il.Create(OpCodes.Ldc_I4_0);
        il.Append(il.Create(OpCodes.Ldarg_0)); il.Append(il.Create(OpCodes.Ldfld, loader.Fields.Single(f => f.Name == "isDispose_")));
        il.Append(il.Create(OpCodes.Brtrue, disposed)); il.Append(il.Create(OpCodes.Ldarg_1)); il.Append(il.Create(OpCodes.Castclass, queue));
        il.Append(il.Create(OpCodes.Ldfld, queue.Fields.Single(f => f.Name == "isValid_"))); il.Append(il.Create(OpCodes.Ret));
        il.Append(disposed); il.Append(il.Create(OpCodes.Ret)); return bridge;
    }
    public static void PrepareReference(string input, string output) {
        if (File.Exists(output)) throw new IOException("Reference output must be new");
        var resolver=new DefaultAssemblyResolver();resolver.AddSearchDirectory(Path.GetDirectoryName(input));
        using (var a = AssemblyDefinition.ReadAssembly(input,new ReaderParameters {AssemblyResolver=resolver})) { AddStateBridge(a.MainModule); a.Write(output); }
    }
    static bool Whitelisted(MethodDefinition m) {
        var owner = m.DeclaringType.FullName; var name = m.Name;
        return owner == "CallbackQueue" && name == "Update" || owner == "Loader" && (name == "process" || name == "cancelAllRequest") ||
            owner == "AssetCache/Cache" && name == "clear" || owner == "AssetCache" && (name == "getCache" || name == "load") ||
            owner == "RpcQueue" && name == "dropAllRequests" || owner.StartsWith("StreamingSceneChanger/<_process>") && name == "MoveNext" ||
            owner.StartsWith("AsyncLoadAsset`1/<load>") && m.Parameters.Count == 2 && m.Parameters[1].ParameterType.FullName == "UnityEngine.AssetBundle" ||
            owner == "WebApiClient" && new[] {"getDecks","getDeckBonus","getProtectCharacters","getProtectEquips","getCharacterStorageInfo","httpCall","clear"}.Contains(name);
    }
    static string Op(Instruction i) {
        var name = i.OpCode.Name;
        return i.OpCode.OperandType == OperandType.ShortInlineBrTarget ? name.Substring(0, name.Length - 2) : name;
    }
    static string Shape(MethodDefinition method, Instruction i) {
        string value = Op(i);
        var member = i.Operand as MemberReference;
        if (member is TypeReference) return value + "@" + member.FullName;
        if (member != null) return value + "@" + member.DeclaringType.FullName + "::" + member.Name;
        if (i.Operand is Instruction) return value + "@" + method.Body.Instructions.IndexOf((Instruction)i.Operand);
        if (i.Operand is ParameterDefinition) return value + "@" + (((ParameterDefinition)i.Operand).Index + (method.HasThis ? 1 : 0));
        if (i.Operand is string) return value + "@" + i.Operand;
        return value;
    }
    static void Require(MethodDefinition m, int offset, params string[] expected) {
        if (m.Body.Instructions.Count < offset + expected.Length) throw new InvalidDataException("IL sequence too short: " + m.FullName);
        for (int n = 0; n < expected.Length; n++) {
            string actual = Shape(m, m.Body.Instructions[offset + n]); int star = expected[n].IndexOf('*');
            bool matches = star < 0 ? actual == expected[n] : actual.StartsWith(expected[n].Substring(0, star)) && actual.EndsWith(expected[n].Substring(star + 1));
            if (!matches) throw new InvalidDataException("Expected IL sequence changed: " + m.FullName + " at " + (offset + n) + "; expected " + expected[n] + "; actual " + actual);
        }
    }
    // Normalize token references and short branches, but preserve every native
    // instruction, parameter slot and jump target in bodies with inserted hooks.
    static string[] Tape(MethodDefinition m, IList<Instruction> instructions, ISet<Instruction> returns) {
        var indexes = instructions.Select((i,n) => new {i,n}).ToDictionary(x => x.i, x => x.n);
        return instructions.Select(i => {
            if (returns != null && returns.Contains(i)) return "ret:";
            string value = Op(i); object operand = i.Operand;
            if (operand is Instruction) return value + ":" + indexes[(Instruction)operand];
            if (operand is Instruction[]) return value + ":" + String.Join(",", ((Instruction[])operand).Select(t => indexes[t]));
            if (operand is MemberReference) return value + ":" + ((MemberReference)operand).FullName;
            if (operand is VariableDefinition) return value + ":local" + ((VariableDefinition)operand).Index;
            if (operand is ParameterDefinition) return value + ":arg" + (((ParameterDefinition)operand).Index + (m.HasThis ? 1 : 0));
            return value + ":" + Convert.ToString(operand, System.Globalization.CultureInfo.InvariantCulture);
        }).ToArray();
    }
    static void NativeTail(MethodDefinition m, int prefix, string[] expected) {
        if (!Tape(m, m.Body.Instructions.Skip(prefix).ToList(), null).SequenceEqual(expected)) throw new InvalidDataException("Native tail changed: " + m.FullName);
    }
    static void VerifyShapes(Dictionary<string, MethodDefinition> methods, Dictionary<string, string[]> originals) {
        foreach (var pair in originals) {
            var m = methods[pair.Key]; string owner = m.DeclaringType.FullName, name = m.Name;
            if (owner == "CallbackQueue") {
                Require(m, 0, "ldarg.0","ldfld@CallbackQueue::requests_","ldarg.0","ldfld@CallbackQueue::isRunning_","ldarg.0","ldfld@CallbackQueue::maxRequestPerFrame_","call@OniPerfTier3::Consume","ret");
                if (m.Body.Instructions.Count != 8) throw new InvalidDataException("Callback Update shape changed");
            } else if (owner == "Loader" && name == "process") {
                Require(m,0,"ldarg.0","ldarg.1","call@OniPerfTier3::Download","ret");
                if (m.Body.Instructions.Count != 4) throw new InvalidDataException("Loader process shape changed");
            } else if (owner == "AssetCache/Cache") {
                Require(m,0,"ldarg.0","call@OniPerfTier3::Release","ret");
                if (m.Body.Instructions.Count != 3) throw new InvalidDataException("Cache clear shape changed");
            } else if (owner == "AssetCache" && name == "getCache") {
                var native = new List<Instruction>(); var ret = new HashSet<Instruction>();
                for (int n=0;n<m.Body.Instructions.Count;n++) {
                    var i=m.Body.Instructions[n];
                    if (n+1<m.Body.Instructions.Count && Shape(m,m.Body.Instructions[n+1])=="call@OniPerfTier3::Reuse") {
                        Require(m,n,"ldarg.2","call@OniPerfTier3::Reuse","ret");native.Add(i);ret.Add(i);n+=2;
                    } else native.Add(i);
                }
                if (ret.Count==0 || !Tape(m,native,ret).SequenceEqual(pair.Value)) throw new InvalidDataException("Cache get/Take suffix shape changed");
            } else if (owner.StartsWith("AsyncLoadAsset`1/")) {
                Require(m,0,"ldarg.2","brtrue@7","ldarg.0","ldfld@*::callback","ldnull","callvirt@AsyncLoadAssetHolder/Callback::Invoke","ret");
                NativeTail(m,7,pair.Value);
            } else if (owner.StartsWith("StreamingSceneChanger/")) {
                var rows=m.Body.Instructions;var collect=rows.Where(i=>Shape(m,i)=="call@OniPerfTier3::CollectPressure").ToArray();
                if (collect.Length!=1 || rows.Any(i => (i.Operand as MethodReference)!=null && ((MethodReference)i.Operand).DeclaringType.FullName=="System.GC")) throw new InvalidDataException("Scene GC expected sequence changed");
                var async=rows.Single(i=>Shape(m,i)=="call@UnityEngine.Application::LoadLevelAsync");
                var sync=rows.Single(i=>Shape(m,i)=="call@UnityEngine.Application::LoadLevel");
                int syncIndex=rows.IndexOf(sync);bool found=false;
                for(int n=0;n+2<syncIndex;n++) if(Op(rows[n])=="pop" && Op(rows[n+1])=="ldc.i4.1" && Op(rows[n+2])=="brtrue") {
                    var target=rows[n+2].Operand as Instruction;int start=rows.IndexOf(target);
                    if(start>syncIndex && start<=rows.IndexOf(async)) found=true;
                }
                if(!found || rows.Count!=pair.Value.Length+1 || rows.Count(i=>Shape(m,i)=="call@UnityEngine.Resources::UnloadUnusedAssets")!=1) throw new InvalidDataException("Scene async expected sequence changed");
            } else if(owner=="WebApiClient" && name!="httpCall" && name!="clear") {
                var api=new Dictionary<string,string>{{"getDecks","deck/getDecks"},{"getDeckBonus","deck/getDeckBonus"},{"getProtectCharacters","deck/getProtectedCharacterIds"},{"getProtectEquips","deck/getProtectedEquipIds"},{"getCharacterStorageInfo","deck/getCharacterStoreInfo"}}[name];
                Require(m,0,"ldarg.0","ldstr@"+api,"ldarg.1","call@OniPerfTier3::Read","starg@1","ldarg.1","brtrue@8","ret");NativeTail(m,8,pair.Value);
            } else {
                string hook=owner=="Loader" ? "CancelDownloads" : owner=="AssetCache" ? "Acquire" : owner=="WebApiClient" && name=="httpCall" ? "RpcBoundary" : "CancelReads";
                int prefix=hook=="CancelReads" ? 1:2;
                if(prefix==1) Require(m,0,"call@OniPerfTier3::"+hook);
                else Require(m,0,hook=="CancelDownloads" ? "ldarg.0":hook=="Acquire" ? "ldarg.3":"ldarg.1","call@OniPerfTier3::"+hook);
                NativeTail(m,prefix,pair.Value);
            }
        }
        var bridge=methods.Values.Single(m=>m.DeclaringType.FullName=="Loader" && m.Name=="oniPerfRequestValid");
        Require(bridge,0,"ldarg.0","ldfld@Loader::isDispose_","brtrue@7","ldarg.1","castclass@Loader/LoadQueue","ldfld@Loader/LoadQueue::isValid_","ret","ldc.i4.0","ret");
        if(bridge.Body.Instructions.Count!=9) throw new InvalidDataException("Loader field bridge shape changed");
    }
    public static void Audit(string beforePath, string afterPath, string proofPath) {
        if (File.Exists(proofPath)) throw new IOException("Proof output must be new");
        using (var before = AssemblyDefinition.ReadAssembly(beforePath)) using (var after = AssemblyDefinition.ReadAssembly(afterPath)) {
            var old = before.MainModule.Types.SelectMany(All).SelectMany(t => t.Methods).ToDictionary(m => m.FullName, ClientIlSupport.Fingerprint);
            var current = after.MainModule.Types.SelectMany(All).SelectMany(t => t.Methods).ToDictionary(m => m.FullName, ClientIlSupport.Fingerprint);
            var changes = old.Where(p => !current.ContainsKey(p.Key) || current[p.Key] != p.Value).OrderBy(p => p.Key).ToArray();
            if (changes.Any(p => !current.ContainsKey(p.Key))) throw new InvalidDataException("Prior method disappeared");
            var proof = new StringBuilder("{\"preserved_methods\":").Append(old.Count - changes.Length).Append(",\"changes\":[");
            bool comma = false;
            foreach (var p in changes) {
                if (comma) proof.Append(','); comma = true;
                proof.Append("{\"method\":").Append(Json(p.Key)).Append(",\"before\":").Append(Json(Hash(p.Value))).Append(",\"after\":").Append(Json(Hash(current[p.Key]))).Append('}');
            }
            proof.Append("],\"added\":["); comma = false;
            foreach (var name in current.Keys.Where(k => !old.ContainsKey(k)).OrderBy(k => k)) {
                if (comma) proof.Append(','); comma = true; proof.Append(Json(name));
            }
            proof.Append("]}"); File.WriteAllText(proofPath, proof.ToString());
        }
    }
    public static string Run(string input, string output, string helperPath, string proofPath)
    {
        if (File.Exists(output) || File.Exists(proofPath)) throw new IOException("Output must be new");
        var resolver = new DefaultAssemblyResolver(); resolver.AddSearchDirectory(Path.GetDirectoryName(input));
        var options = new ReaderParameters { AssemblyResolver = resolver };
        using (var a = AssemblyDefinition.ReadAssembly(input, options)) {
            var module = a.MainModule;
            var types = module.Types.SelectMany(All).ToDictionary(t => t.FullName);
            if (!types.ContainsKey("OniWidescreen52") || types.ContainsKey("OniPerfTier3")) throw new InvalidDataException("Require Item52 input without Tier3");
            foreach (var name in new[] { "oniDispatchRecoverable25", "oniMissionOverflow25" })
                if (!types.Values.SelectMany(t => t.Methods).Any(m => m.Name == name)) throw new InvalidDataException("Missing Wave4 helper");
            var before = types.Values.SelectMany(t => t.Methods).ToDictionary(m => m.FullName, ClientIlSupport.Fingerprint);
            var originals = types.Values.SelectMany(t => t.Methods).Where(Whitelisted).ToDictionary(m=>m.FullName,m=>Tape(m,m.Body.Instructions.ToList(),null));
            if(originals.Count!=16) throw new InvalidDataException("Require exactly sixteen original whitelist methods");
            var references = module.AssemblyReferences.Select(r => r.FullName).ToArray();
            var fields = types.Values.SelectMany(t => t.Fields).Select(f => f.FullName).ToArray();
            var changed = new HashSet<string>();
            AddStateBridge(module);
            var helper = ClientIlSupport.ImportHelper(module, AssemblyDefinition.ReadAssembly(helperPath, options), "OniPerfTier3");
            Func<string, MethodDefinition> h = name => helper.Methods.Single(m => m.Name == name);
            Action<MethodDefinition> mark = m => changed.Add(m.FullName);
            Func<string,string,MethodDefinition> native = (type,name) => types[type].Methods.Single(m => m.Name == name);

            var update = native("CallbackQueue", "Update");
            update.Body = new MethodBody(update); var il = update.Body.GetILProcessor();
            foreach (var name in new[] { "requests_", "isRunning_", "maxRequestPerFrame_" }) {
                il.Append(il.Create(OpCodes.Ldarg_0)); il.Append(il.Create(OpCodes.Ldfld, types["CallbackQueue"].Fields.Single(f => f.Name == name)));
            }
            il.Append(il.Create(OpCodes.Call, h("Consume"))); il.Append(il.Create(OpCodes.Ret)); mark(update);

            var process = native("Loader", "process"); process.Body = new MethodBody(process); il = process.Body.GetILProcessor();
            il.Append(il.Create(OpCodes.Ldarg_0)); il.Append(il.Create(OpCodes.Ldarg_1));
            il.Append(il.Create(OpCodes.Call, h("Download"))); il.Append(il.Create(OpCodes.Ret)); mark(process);
            var cancelDownloads = native("Loader", "cancelAllRequest"); Prefix(cancelDownloads, h("CancelDownloads"), OpCodes.Ldarg_0); mark(cancelDownloads);

            var release = native("AssetCache/Cache", "clear"); release.Body = new MethodBody(release); il = release.Body.GetILProcessor();
            il.Append(il.Create(OpCodes.Ldarg_0)); il.Append(il.Create(OpCodes.Call, h("Release"))); il.Append(il.Create(OpCodes.Ret)); mark(release);
            var get = native("AssetCache", "getCache");
            foreach (var ret in get.Body.Instructions.Where(i => i.OpCode == OpCodes.Ret).ToArray()) {
                ret.OpCode = OpCodes.Ldarg_2; il = get.Body.GetILProcessor(); var call = il.Create(OpCodes.Call, h("Reuse"));
                il.InsertAfter(ret, call); il.InsertAfter(call, il.Create(OpCodes.Ret));
            }
            mark(get);
            var load = native("AssetCache", "load"); Prefix(load, h("Acquire"), OpCodes.Ldarg_3); mark(load);

            // Null Loader results must reach AsyncAssetLoader's terminal callback.
            var closure = types.Values.Single(t => t.FullName.StartsWith("AsyncLoadAsset`1/<load>") && t.Fields.Any(f => f.Name == "callback"));
            var bundleCallback = closure.Methods.Single(m => m.Parameters.Count == 2 && m.Parameters[1].ParameterType.FullName == "UnityEngine.AssetBundle");
            var callbackField = closure.Fields.Single(f => f.Name == "callback");
            var invoke = types["AsyncLoadAssetHolder/Callback"].Methods.Single(m => m.Name == "Invoke");
            il = bundleCallback.Body.GetILProcessor(); var first = bundleCallback.Body.Instructions[0];
            il.InsertBefore(first, il.Create(OpCodes.Ldarg_2)); il.InsertBefore(first, il.Create(OpCodes.Brtrue, first));
            il.InsertBefore(first, il.Create(OpCodes.Ldarg_0));
            // Preserve the instantiated generic owner from the native field use.
            var fieldRef = bundleCallback.Body.Instructions.Select(i => i.Operand as FieldReference).First(f => f != null && f.Name == "callback");
            il.InsertBefore(first, il.Create(OpCodes.Ldfld, fieldRef)); il.InsertBefore(first, il.Create(OpCodes.Ldnull));
            il.InsertBefore(first, il.Create(OpCodes.Callvirt, invoke)); il.InsertBefore(first, il.Create(OpCodes.Ret)); mark(bundleCallback);

            var apis = new Dictionary<string,string> {
                {"getDecks","deck/getDecks"}, {"getDeckBonus","deck/getDeckBonus"},
                {"getProtectCharacters","deck/getProtectedCharacterIds"}, {"getProtectEquips","deck/getProtectedEquipIds"},
                {"getCharacterStorageInfo","deck/getCharacterStoreInfo"}
            };
            foreach (var pair in apis) {
                var method = native("WebApiClient", pair.Key);
                // Fail closed on future parameter changes; the only wire field
                // in each original getter must be token and the exact API literal.
                var strings = method.Body.Instructions.Where(i => i.OpCode == OpCodes.Ldstr).Select(i => (string)i.Operand).ToArray();
                if (method.Parameters.Count != 1 || !strings.SequenceEqual(new[] { "token", pair.Value })) throw new InvalidDataException("Getter parameter shape changed: " + pair.Key);
                il = method.Body.GetILProcessor(); first = method.Body.Instructions[0];
                il.InsertBefore(first, il.Create(OpCodes.Ldarg_0)); il.InsertBefore(first, il.Create(OpCodes.Ldstr, pair.Value));
                il.InsertBefore(first, il.Create(OpCodes.Ldarg_1)); il.InsertBefore(first, il.Create(OpCodes.Call, h("Read")));
                il.InsertBefore(first, il.Create(OpCodes.Starg, method.Parameters[0])); il.InsertBefore(first, il.Create(OpCodes.Ldarg_1));
                il.InsertBefore(first, il.Create(OpCodes.Brtrue, first)); il.InsertBefore(first, il.Create(OpCodes.Ret)); mark(method);
            }
            var boundary = native("WebApiClient", "httpCall"); Prefix(boundary, h("RpcBoundary"), OpCodes.Ldarg_1); mark(boundary);
            foreach (var method in new[] {native("RpcQueue", "dropAllRequests"), native("WebApiClient", "clear")}) {
                Prefix(method, h("CancelReads"), null); mark(method);
            }

            var scene = types["StreamingSceneChanger"].NestedTypes.Single(t => t.Name.StartsWith("<_process>")) .Methods.Single(m => m.Name == "MoveNext");
            var instructions = scene.Body.Instructions;
            var sync = instructions.Single(i => (i.Operand as MethodReference) != null && ((MethodReference)i.Operand).FullName == "System.Void UnityEngine.Application::LoadLevel(System.String)");
            // Only the selector immediately governing LoadLevel; leave the
            // unrelated sound/fade predicates untouched.
            var selector = instructions.Take(instructions.IndexOf(sync)).Last(i => (i.Operand as MethodReference) != null && ((MethodReference)i.Operand).Name == "get_IsBGMPlaying");
            if (selector.Next.OpCode != OpCodes.Brtrue && selector.Next.OpCode != OpCodes.Brtrue_S) throw new InvalidDataException("Scene async branch shape changed");
            il = scene.Body.GetILProcessor(); selector.OpCode = OpCodes.Pop; selector.Operand = null;
            il.InsertAfter(selector, il.Create(OpCodes.Ldc_I4_1));
            int collect = 0, finalizers = 0;
            foreach (var i in instructions.ToArray()) {
                var call = i.Operand as MethodReference;
                if (call == null || call.DeclaringType.FullName != "System.GC") continue;
                if (call.Name == "Collect") {
                    collect++;
                    if (collect == 1) { i.OpCode = OpCodes.Call; i.Operand = h("CollectPressure"); }
                    else { i.OpCode = OpCodes.Nop; i.Operand = null; }
                } else if (call.Name == "WaitForPendingFinalizers") { finalizers++; i.OpCode = OpCodes.Nop; i.Operand = null; }
            }
            if (collect != 2 || finalizers != 1) throw new InvalidDataException("Scene GC shape changed"); mark(scene);
            foreach (var m in module.Types.SelectMany(All).SelectMany(t => t.Methods).Where(m => m.HasBody && changed.Contains(m.FullName)))
                foreach (var i in m.Body.Instructions) if (i.OpCode.OperandType == OperandType.ShortInlineBrTarget)
                    i.OpCode = (OpCode)typeof(OpCodes).GetFields().Single(f => f.FieldType == typeof(OpCode) && ((OpCode)f.GetValue(null)).Name == i.OpCode.Name.Substring(0, i.OpCode.Name.Length - 2)).GetValue(null);
            a.Write(output);
            using (var read = AssemblyDefinition.ReadAssembly(output, options)) {
                var methods = read.MainModule.Types.SelectMany(All).SelectMany(t => t.Methods).ToDictionary(m => m.FullName);
                if(!changed.SetEquals(originals.Keys)) throw new InvalidDataException("Whitelist differs from sixteen expected methods");
                VerifyShapes(methods,originals);
                int rejected=0;
                foreach(var name in originals.Keys) {
                    var method=methods[name];var instruction=method.DeclaringType.FullName.StartsWith("StreamingSceneChanger/")
                        ? method.Body.Instructions.Single(i=>Shape(method,i)=="call@OniPerfTier3::CollectPressure") : method.Body.Instructions[0];
                    var opcode=instruction.OpCode;var operand=instruction.Operand;
                    try {
                        instruction.OpCode=OpCodes.Nop;instruction.Operand=null;
                        try { VerifyShapes(methods,originals); }
                        catch(InvalidDataException) { rejected++; }
                    } finally { instruction.OpCode=opcode;instruction.Operand=operand; }
                }
                if(rejected!=16) throw new InvalidDataException("Expected IL assertions failed to reject all sixteen mutations");
                foreach (var pair in before) if (!changed.Contains(pair.Key) && (!methods.ContainsKey(pair.Key) || ClientIlSupport.Fingerprint(methods[pair.Key]) != pair.Value))
                    throw new InvalidDataException("Non-whitelisted method changed: " + pair.Key);
                if (!references.SequenceEqual(read.MainModule.AssemblyReferences.Select(r => r.FullName))) throw new InvalidDataException("Assembly references changed");
                if (!fields.SequenceEqual(read.MainModule.Types.SelectMany(All).Where(t => types.ContainsKey(t.FullName)).SelectMany(t => t.Fields).Select(f => f.FullName))) throw new InvalidDataException("Original fields changed");
                foreach (var m in read.MainModule.Types.Where(t => t.Name == "OniPerfTier3").SelectMany(All).SelectMany(t => t.Methods).Where(m => m.HasBody))
                    foreach (var i in m.Body.Instructions) {
                        if (i.Operand is MethodReference && ((MethodReference)i.Operand).Resolve() == null) throw new InvalidDataException("Unresolved method: " + i.Operand);
                        if (i.Operand is FieldReference && ((FieldReference)i.Operand).Resolve() == null) throw new InvalidDataException("Unresolved field: " + i.Operand);
                    }
                var proof = new StringBuilder("{\"preserved_methods\":").Append(before.Count - changed.Count).Append(",\"shape_checked_methods\":16,\"shape_mutation_rejections\":16,\"added_state_bridge\":\"Loader.oniPerfRequestValid\",\"wave4_preserved\":true,\"item52_preserved\":true,\"changes\":[");
                bool comma = false;
                foreach (var name in changed.OrderBy(s => s)) {
                    if (comma) proof.Append(','); comma = true;
                    proof.Append("{\"method\":").Append(Json(name)).Append(",\"before\":").Append(Json(Hash(before[name]))).Append(",\"after\":").Append(Json(Hash(ClientIlSupport.Fingerprint(methods[name])))).Append('}');
                }
                proof.Append("],\"preserved\":{"); comma = false;
                foreach (var pair in before.Where(p => !changed.Contains(p.Key)).OrderBy(p => p.Key)) {
                    if (comma) proof.Append(','); comma = true; proof.Append(Json(pair.Key)).Append(':').Append(Json(Hash(pair.Value)));
                }
                proof.Append("}}"); File.WriteAllText(proofPath, proof.ToString());
            }
            return "Tier3 changed=" + changed.Count + "; all other bodies preserved; Wave4/Item52 preserved";
        }
    }
    static void Prefix(MethodDefinition method, MethodDefinition helper, OpCode? argument) {
        var il = method.Body.GetILProcessor(); var first = method.Body.Instructions[0];
        if (argument.HasValue) il.InsertBefore(first, il.Create(argument.Value));
        il.InsertBefore(first, il.Create(OpCodes.Call, helper));
    }
}
