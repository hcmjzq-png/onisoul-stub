using System;
using System.Collections;
using System.IO;
using System.Reflection;
using System.Xml;

// Runs the original managed parser components without a Unity player or a service.
public static class CheckStoryCh35Native
{
    public static int Main(string[] args)
    {
        try
        {
            return Check(args);
        }
        catch (Exception error)
        {
            for (; error != null; error = error.InnerException)
                Console.Error.WriteLine(error.GetType().FullName + ": " + error.Message);
            return 1;
        }
    }

    private static int Check(string[] args)
    {
        string assemblyPath = Path.GetFullPath(args[0]);
        string managed = Path.GetFullPath(args[1]);
        AppDomain.CurrentDomain.AssemblyResolve += delegate(object sender, ResolveEventArgs evt)
        {
            string name = new AssemblyName(evt.Name).Name + ".dll";
            string path = Path.Combine(managed, name);
            return File.Exists(path) ? Assembly.LoadFrom(path) : null;
        };
        Assembly app = Assembly.LoadFrom(assemblyPath);
        Type vmType = app.GetType("Script.Interpreter", true);
        Type envType = app.GetType("Script.Environment", true);
        Type messagesType = app.GetType("Script.Messages", true);
        Type jsonType = app.GetType("MiniJSON") ??
            Assembly.LoadFrom(Path.Combine(managed, "Assembly-CSharp-firstpass.dll")).GetType("MiniJSON", true);
        MethodInfo decode = jsonType.GetMethod("JsonDecode", new[] { typeof(string) });
        const BindingFlags Fields = BindingFlags.Instance | BindingFlags.Static | BindingFlags.NonPublic;
        MethodInfo reset = vmType.GetMethod("resetState", Fields);
        Type nativeXmlType = reset.GetParameters()[0].ParameterType.Assembly.GetType("System.Xml.XmlDocument", true);
        MethodInfo getMessage = messagesType.GetMethod("getMessage");
        int scripts = 0, pages = 0;

        foreach (string filename in Directory.GetFiles(args[2], "*.xml"))
        {
            string name = Path.GetFileNameWithoutExtension(filename);
            XmlDocument xml = new XmlDocument { PreserveWhitespace = false, XmlResolver = null };
            string script = File.ReadAllText(filename);
            xml.LoadXml(script);
            XmlElement entry = (XmlElement)xml.DocumentElement.FirstChild;
            if (entry.Name != name)
                throw new InvalidDataException("Unexpected script entry " + name);
            object vm = Activator.CreateInstance(vmType, Activator.CreateInstance(envType));
            object messages = vmType.GetField("messages_", Fields).GetValue(vm);
            string json = File.ReadAllText(Path.ChangeExtension(filename, ".json"));
            Hashtable table = (Hashtable)decode.Invoke(null, new object[] { json });
            messagesType.GetMethod("load").Invoke(messages, new object[] { table });
            object nativeXml = Activator.CreateInstance(nativeXmlType);
            nativeXmlType.GetMethod("LoadXml").Invoke(nativeXml, new object[] { script });
            object nativeRoot = nativeXmlType.GetProperty("DocumentElement").GetValue(nativeXml, null);
            object nativeEntry = nativeRoot.GetType().GetProperty("FirstChild").GetValue(nativeRoot, null);
            if (!(bool)reset.Invoke(vm, new[] { nativeEntry }))
                throw new InvalidDataException("Script.Interpreter.resetState rejected " + name);
            object state = vmType.GetProperty("CurrentState").GetValue(vm, null);
            IDictionary statements = (IDictionary)vmType.GetField("statementCollections_", Fields).GetValue(vm);
            IDictionary expressions = (IDictionary)vmType.GetField("exprCollections_", Fields).GetValue(vm);
            foreach (XmlElement node in xml.SelectNodes("/root/*//*"))
            {
                if (!statements.Contains(node.Name) && !expressions.Contains(node.Name) && node.Name != "value_list")
                    throw new InvalidDataException("Unregistered VM node " + node.Name + " in " + name);
                if (node.Name != "message")
                    continue;
                string id = node.GetAttribute("id");
                string native = (string)getMessage.Invoke(messages, new[] { id, state });
                string expected = (string)((Hashtable)((Hashtable)table["message"])[id])["JP"];
                if (native != expected || !native.EndsWith("@", StringComparison.Ordinal))
                    throw new InvalidDataException("Script.Messages text mismatch " + id);
                pages++;
            }
            scripts++;
        }
        if (scripts != 30 || pages != 300)
            throw new InvalidDataException("Expected 30 scripts and 300 messages");
        Console.WriteLine("{\"scripts\":" + scripts + ",\"messages\":" + pages + "}");
        return 0;
    }
}
