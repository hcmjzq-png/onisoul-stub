using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Globalization;
using System.Collections.Generic;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchMutationClient
{
    private static IEnumerable<TypeDefinition> All(TypeDefinition t)
    {
        yield return t;
        foreach(var c in t.NestedTypes) foreach(var v in All(c)) yield return v;
    }
    private static string Fingerprint(MethodDefinition m)
    {
        if(!m.HasBody) return "none";
        var b=m.Body;var s=new StringBuilder();s.Append(b.InitLocals);
        foreach(var v in b.Variables)s.Append('|').Append(v.VariableType.FullName);
        foreach(var h in b.ExceptionHandlers)
        {
            s.Append('|').Append(h.HandlerType).Append(':').Append(h.CatchType==null?"":h.CatchType.FullName);
            foreach(var i in new[]{h.TryStart,h.TryEnd,h.HandlerStart,h.HandlerEnd,h.FilterStart})s.Append(':').Append(i==null?-1:b.Instructions.IndexOf(i));
        }
        foreach(var i in b.Instructions)
        {
            s.Append('|').Append(i.OpCode.Name).Append(':');var o=i.Operand;
            if(o is Instruction)s.Append(b.Instructions.IndexOf((Instruction)o));
            else if(o is Instruction[])foreach(var a in (Instruction[])o)s.Append(b.Instructions.IndexOf(a)).Append(',');
            else if(o is MemberReference)s.Append(((MemberReference)o).FullName);
            else if(o is VariableDefinition)s.Append(((VariableDefinition)o).Index);
            else if(o is ParameterDefinition)s.Append(((ParameterDefinition)o).Index);
            else if(o is float)s.Append(((float)o).ToString("R",CultureInfo.InvariantCulture));
            else if(o is double)s.Append(((double)o).ToString("R",CultureInfo.InvariantCulture));
            else s.Append(Convert.ToString(o,CultureInfo.InvariantCulture));
        }
        return s.ToString();
    }
    public static string Run(string original,string output)
    {
        if(File.Exists(output))throw new IOException("Choose a new output");
        var resolver=new DefaultAssemblyResolver();resolver.AddSearchDirectory(Path.GetDirectoryName(original));
        var reader=new ReaderParameters{AssemblyResolver=resolver};
        using(var a=AssemblyDefinition.ReadAssembly(original,reader))
        {
            var types=a.MainModule.Types.SelectMany(All).ToDictionary(t=>t.FullName);
            var http=types["WebApiClient"].Methods.Single(m=>m.Name=="httpCall");
            var travel=types["UserStatus/TravelCommerce"].Methods.Single(m=>m.Name=="updateTravel");
            var helper=types["OniPaidPackCompat"];
            if(http.Parameters.Count!=4 || http.Parameters[0].ParameterType.FullName!="System.String"
                || http.Parameters[1].ParameterType.FullName!="System.Collections.Hashtable"
                || travel.Parameters.Count!=2 || travel.Parameters[0].ParameterType.FullName!="System.Collections.Hashtable")
                throw new InvalidDataException("Unexpected original wrapper signature");
            if(http.Body.Instructions.Any(i=>(i.Operand as MethodReference)?.Name=="PrepareMutation"))
                throw new InvalidDataException("Mutation identity already installed");
            var unchanged=types.Values.SelectMany(t=>t.Methods).Where(m=>m!=http && m!=travel)
                .ToDictionary(m=>m.FullName,Fingerprint);
            var il=http.Body.GetILProcessor();var first=http.Body.Instructions[0];
            il.InsertBefore(first,il.Create(OpCodes.Ldarg_1));
            il.InsertBefore(first,il.Create(OpCodes.Ldarg_2));
            il.InsertBefore(first,il.Create(OpCodes.Call,helper.Methods.Single(m=>m.Name=="PrepareMutation")));
            il=travel.Body.GetILProcessor();first=travel.Body.Instructions[0];
            il.InsertBefore(first,il.Create(OpCodes.Ldarg_1));
            il.InsertBefore(first,il.Create(OpCodes.Call,helper.Methods.Single(m=>m.Name=="TrackTravel")));
            a.Write(output);
            using(var read=AssemblyDefinition.ReadAssembly(output,reader))
            {
                var methods=read.MainModule.Types.SelectMany(All).SelectMany(t=>t.Methods).ToDictionary(m=>m.FullName);
                foreach(var pair in unchanged)if(!methods.ContainsKey(pair.Key)||Fingerprint(methods[pair.Key])!=pair.Value)
                    throw new InvalidDataException("Unrelated method changed: "+pair.Key);
            }
            return "Installed pre-retry operation identity and journey tracking; preserved "+unchanged.Count+" methods";
        }
    }
}
