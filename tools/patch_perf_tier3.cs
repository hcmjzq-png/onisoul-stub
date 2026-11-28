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
            var references = module.AssemblyReferences.Select(r => r.FullName).ToArray();
            var fields = types.Values.SelectMany(t => t.Fields).Select(f => f.FullName).ToArray();
            var changed = new HashSet<string>();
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
                foreach (var pair in before) if (!changed.Contains(pair.Key) && (!methods.ContainsKey(pair.Key) || ClientIlSupport.Fingerprint(methods[pair.Key]) != pair.Value))
                    throw new InvalidDataException("Non-whitelisted method changed: " + pair.Key);
                if (!references.SequenceEqual(read.MainModule.AssemblyReferences.Select(r => r.FullName))) throw new InvalidDataException("Assembly references changed");
                if (!fields.SequenceEqual(read.MainModule.Types.SelectMany(All).Where(t => types.ContainsKey(t.FullName)).SelectMany(t => t.Fields).Select(f => f.FullName))) throw new InvalidDataException("Original fields changed");
                foreach (var m in read.MainModule.Types.Where(t => t.Name == "OniPerfTier3").SelectMany(All).SelectMany(t => t.Methods).Where(m => m.HasBody))
                    foreach (var i in m.Body.Instructions) {
                        if (i.Operand is MethodReference && ((MethodReference)i.Operand).Resolve() == null) throw new InvalidDataException("Unresolved method: " + i.Operand);
                        if (i.Operand is FieldReference && ((FieldReference)i.Operand).Resolve() == null) throw new InvalidDataException("Unresolved field: " + i.Operand);
                    }
                var proof = new StringBuilder("{\"preserved_methods\":").Append(before.Count - changed.Count).Append(",\"wave4_preserved\":true,\"item52_preserved\":true,\"changes\":[");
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
