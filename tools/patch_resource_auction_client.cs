using System;
using System.IO;
using System.Linq;
using System.Collections;
using System.Collections.Generic;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchResourceAuctionClient
{
    private static IEnumerable<TypeDefinition> All(TypeDefinition type)
    {
        yield return type;
        foreach(var child in type.NestedTypes)foreach(var row in All(child))yield return row;
    }
    private static void VerifyIdentity(MethodDefinition source)
    {
        using(var probe=AssemblyDefinition.CreateAssembly(new AssemblyNameDefinition("AuctionIdentityProbe",new Version(1,0)),"AuctionIdentityProbe",ModuleKind.Dll))
        {
            var module=probe.MainModule;
            var owner=new TypeDefinition("","AuctionIdentity",TypeAttributes.Public|TypeAttributes.Class,module.TypeSystem.Object);module.Types.Add(owner);
            var method=new MethodDefinition("Prepare",MethodAttributes.Public|MethodAttributes.Static,module.TypeSystem.Void);owner.Methods.Add(method);
            foreach(var p in source.Parameters)method.Parameters.Add(new ParameterDefinition(p.Name,p.Attributes,module.ImportReference(p.ParameterType)));
            method.Body.InitLocals=true;
            foreach(var v in source.Body.Variables)method.Body.Variables.Add(new VariableDefinition(module.ImportReference(v.VariableType)));
            var instructions=source.Body.Instructions.ToDictionary(i=>i,i=>Instruction.Create(OpCodes.Nop));
            foreach(var row in source.Body.Instructions)
            {
                var target=instructions[row];target.OpCode=row.OpCode;var operand=row.Operand;
                if(operand is Instruction)operand=instructions[(Instruction)operand];
                else if(operand is MethodReference)operand=module.ImportReference((MethodReference)operand);
                else if(operand is TypeReference)operand=module.ImportReference((TypeReference)operand);
                else if(operand is VariableDefinition)operand=method.Body.Variables[((VariableDefinition)operand).Index];
                target.Operand=operand;method.Body.Instructions.Add(target);
            }
            using(var memory=new MemoryStream())
            {
                probe.Write(memory);
                var run=System.Reflection.Assembly.Load(memory.ToArray()).GetType("AuctionIdentity",true).GetMethod("Prepare");
                foreach(var name in new[]{"OnShelf","Buy","OffShelf"})
                {
                    var args=new Hashtable();run.Invoke(null,new object[]{"auction/auctionResource"+name,args});
                    var id=args["operationId"] as string;
                    if(id==null||id.Length!=32||!id.All(c=>"0123456789abcdef".Contains(c)))throw new InvalidDataException("Invalid auction operation ID");
                    run.Invoke(null,new object[]{"auction/auctionResource"+name,args});
                    if((string)args["operationId"]!=id)throw new InvalidDataException("Retry operation changed");
                    var next=new Hashtable();run.Invoke(null,new object[]{"auction/auctionResource"+name,next});
                    if((string)next["operationId"]==id)throw new InvalidDataException("New click reused operation");
                }
                foreach(var name in new[]{"auction/auctionResourceBrowse","auction/auctionCardBuy","politic/errantry/send3"})
                {
                    var args=new Hashtable();run.Invoke(null,new object[]{name,args});
                    if(args.Count!=0)throw new InvalidDataException("Unrelated RPC changed");
                }
            }
        }
    }
    public static string Run(string input,string output,string references,string helperPath)
    {
        if(File.Exists(output))throw new IOException("Choose a new output");
        var resolver=new DefaultAssemblyResolver();resolver.AddSearchDirectory(Path.GetDirectoryName(input));resolver.AddSearchDirectory(references);
        var options=new ReaderParameters{AssemblyResolver=resolver};
        using(var a=AssemblyDefinition.ReadAssembly(input,options))
        {
            var module=a.MainModule;var types=module.Types.SelectMany(All).ToDictionary(t=>t.FullName);
            var client=types["WebApiClient"];var http=client.Methods.Single(m=>m.Name=="httpCall");
            var manager=types["AuctionDataManager"];
            var callbacks=new[]{"OnPostResourceToAuction","OnRemoveResourceFromAuction"}.Select(n=>manager.Methods.Single(m=>m.Name==n)).ToArray();
            var global=types["ClockTimer"].Methods.Single(m=>m.Name=="OnGUI");
            if(http.Parameters.Count!=4||http.Parameters[1].ParameterType.FullName!="System.Collections.Hashtable"||
                client.Methods.Any(m=>m.Name=="oniPrepareResourceAuction")||callbacks.Any(m=>m.Parameters.Count!=1||m.Parameters[0].ParameterType.FullName!="System.Object"))throw new InvalidDataException("Unexpected auction baseline");
            var changed=new[]{http,global}.Concat(callbacks).ToArray();
            var unchanged=types.Values.SelectMany(t=>t.Methods).Except(changed).ToDictionary(m=>m.FullName,PatchMutationClient.Fingerprint);
            var hash=http.Parameters[1].ParameterType;
            var get=new MethodReference("get_Item",module.TypeSystem.Object,hash){HasThis=true};get.Parameters.Add(new ParameterDefinition(module.TypeSystem.Object));
            var set=new MethodReference("set_Item",module.TypeSystem.Void,hash){HasThis=true};set.Parameters.Add(new ParameterDefinition(module.TypeSystem.Object));set.Parameters.Add(new ParameterDefinition(module.TypeSystem.Object));
            var contains=new MethodReference("ContainsKey",module.TypeSystem.Boolean,hash){HasThis=true};contains.Parameters.Add(new ParameterDefinition(module.TypeSystem.Object));
            var eq=new MethodReference("op_Equality",module.TypeSystem.Boolean,module.TypeSystem.String){HasThis=false};eq.Parameters.Add(new ParameterDefinition(module.TypeSystem.String));eq.Parameters.Add(new ParameterDefinition(module.TypeSystem.String));
            var guid=new TypeReference("System","Guid",module,module.TypeSystem.CoreLibrary,true);
            var newGuid=new MethodReference("NewGuid",guid,guid){HasThis=false};
            var format=new MethodReference("ToString",module.TypeSystem.String,guid){HasThis=true};format.Parameters.Add(new ParameterDefinition(module.TypeSystem.String));
            var prepare=new MethodDefinition("oniPrepareResourceAuction",MethodAttributes.Private|MethodAttributes.Static,module.TypeSystem.Void);client.Methods.Add(prepare);
            prepare.Parameters.Add(new ParameterDefinition("api",ParameterAttributes.None,module.TypeSystem.String));prepare.Parameters.Add(new ParameterDefinition("args",ParameterAttributes.None,hash));
            prepare.Body.InitLocals=true;var value=new VariableDefinition(guid);prepare.Body.Variables.Add(value);
            var il=prepare.Body.GetILProcessor();var done=il.Create(OpCodes.Ret);var match=il.Create(OpCodes.Ldarg_1);
            foreach(var name in new[]{"OnShelf","Buy","OffShelf"}){il.Emit(OpCodes.Ldarg_0);il.Emit(OpCodes.Ldstr,"auction/auctionResource"+name);il.Emit(OpCodes.Call,eq);il.Emit(OpCodes.Brtrue,match);}
            il.Emit(OpCodes.Br,done);il.Append(match);il.Emit(OpCodes.Ldstr,"operationId");il.Emit(OpCodes.Callvirt,contains);il.Emit(OpCodes.Brtrue,done);
            il.Emit(OpCodes.Call,newGuid);il.Emit(OpCodes.Stloc,value);il.Emit(OpCodes.Ldarg_1);il.Emit(OpCodes.Ldstr,"operationId");il.Emit(OpCodes.Ldloca,value);il.Emit(OpCodes.Ldstr,"N");il.Emit(OpCodes.Call,format);il.Emit(OpCodes.Callvirt,set);il.Append(done);
            VerifyIdentity(prepare);
            il=http.Body.GetILProcessor();var first=http.Body.Instructions[0];
            foreach(var row in new[]{il.Create(OpCodes.Ldarg_1),il.Create(OpCodes.Ldarg_2),il.Create(OpCodes.Call,prepare)})il.InsertBefore(first,row);
            var sync=new MethodDefinition("oniSyncResourceSelling",MethodAttributes.Private,module.TypeSystem.Void);manager.Methods.Add(sync);
            sync.Parameters.Add(new ParameterDefinition("response",ParameterAttributes.None,module.TypeSystem.Object));sync.Body.InitLocals=true;
            var payload=new VariableDefinition(hash);sync.Body.Variables.Add(payload);il=sync.Body.GetILProcessor();done=il.Create(OpCodes.Ret);
            il.Emit(OpCodes.Ldarg_1);il.Emit(OpCodes.Isinst,hash);il.Emit(OpCodes.Stloc,payload);il.Emit(OpCodes.Ldloc,payload);il.Emit(OpCodes.Brfalse,done);
            il.Emit(OpCodes.Ldloc,payload);il.Emit(OpCodes.Ldstr,"selling");il.Emit(OpCodes.Callvirt,contains);il.Emit(OpCodes.Brfalse,done);
            il.Emit(OpCodes.Ldarg_0);il.Emit(OpCodes.Ldloc,payload);il.Emit(OpCodes.Ldstr,"selling");il.Emit(OpCodes.Callvirt,get);
            il.Emit(OpCodes.Call,manager.Methods.Single(m=>m.Name=="OnGetMySellingResources"));il.Append(done);
            foreach(var callback in callbacks)
            {
                il=callback.Body.GetILProcessor();
                // Rebuild current selling slots after the native success delta.
                var ret=callback.Body.Instructions.Last(i=>i.OpCode==OpCodes.Ret);
                foreach(var row in new[]{il.Create(OpCodes.Ldarg_0),il.Create(OpCodes.Ldarg_1),il.Create(OpCodes.Call,sync)})il.InsertBefore(ret,row);
            }
            using(var addition=AssemblyDefinition.ReadAssembly(helperPath,options))
            {
                var helper=PatchDebugSurface.ImportHelper(module,addition,"OniResourceAuctionCompat");
                il=global.Body.GetILProcessor();il.InsertBefore(global.Body.Instructions[0],il.Create(OpCodes.Call,helper.Methods.Single(m=>m.Name=="Install")));
            }
            a.Write(output);
            using(var verified=AssemblyDefinition.ReadAssembly(output,options))
            {
                var methods=verified.MainModule.Types.SelectMany(All).SelectMany(t=>t.Methods).ToDictionary(m=>m.FullName);
                foreach(var pair in unchanged)if(!methods.ContainsKey(pair.Key)||PatchMutationClient.Fingerprint(methods[pair.Key])!=pair.Value)throw new InvalidDataException("Unrelated method changed: "+pair.Key);
                var rows=methods[http.FullName].Body.Instructions;
                if(rows[0].OpCode!=OpCodes.Ldarg_1||rows[1].OpCode!=OpCodes.Ldarg_2||(rows[2].Operand as MethodReference)?.FullName!=prepare.FullName)throw new InvalidDataException("Identity must precede retries");
            }
            return "Executed auction identity bytecode probes; reconciled two selling callbacks; F5 opens COMPAT resource market using normal HTTP; preserved "+unchanged.Count+" unrelated methods";
        }
    }
}
