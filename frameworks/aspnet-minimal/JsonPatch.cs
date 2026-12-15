using System.Text.Json.Nodes;

// The json profile's patch: RFC 6902's add, remove and replace, applied to the
// document in order, each path a JSON Pointer (RFC 6901) read on the document
// the operations before it left. An operation that doesn't apply throws
// JsonPatch.Failed, which the route answers with a 400.
static class JsonPatch
{
    public sealed class Failed(string message) : Exception(message);

    public static void Apply(JsonNode doc, JsonArray ops)
    {
        foreach (var item in ops)
        {
            if (item is not JsonObject op)
            {
                throw new Failed("an operation is not an object");
            }
            var name = op["op"]?.GetValue<string>();
            var path = op["path"]?.GetValue<string>();
            if (path is null || path.Length == 0 || path[0] != '/')
            {
                throw new Failed($"the path {path} is the root's or not a JSON Pointer");
            }
            var tokens = path[1..].Split('/');
            var parent = doc;
            for (var i = 0; i < tokens.Length - 1; i++)
            {
                parent = Child(parent, Unescape(tokens[i]));
            }
            var last = Unescape(tokens[^1]);

            JsonNode? value = null;
            if (name is "add" or "replace")
            {
                if (!op.TryGetPropertyValue("value", out value))
                {
                    throw new Failed($"{name} {path} has no value");
                }
                // A node belongs to one parent at a time: taken out of the patch
                op.Remove("value");
            }
            else if (name != "remove")
            {
                throw new Failed($"the operation {name} is not add, remove or replace");
            }

            switch (parent)
            {
                case JsonObject obj:
                    if (name == "add")
                    {
                        obj[last] = value;
                    }
                    else if (!obj.ContainsKey(last))
                    {
                        throw new Failed($"no member {path} to {name}");
                    }
                    else if (name == "remove")
                    {
                        obj.Remove(last);
                    }
                    else
                    {
                        obj[last] = value;
                    }
                    break;
                case JsonArray array:
                    if (name == "add")
                    {
                        array.Insert(last == "-" ? array.Count : Index(last, array.Count + 1), value);
                    }
                    else if (name == "remove")
                    {
                        array.RemoveAt(Index(last, array.Count));
                    }
                    else
                    {
                        array[Index(last, array.Count)] = value;
                    }
                    break;
                default:
                    throw new Failed($"{path} goes into a value that is not an object or an array");
            }
        }
    }

    // "~1" is "/" and "~0" is "~", read in that order: "~01" is "~1"
    static string Unescape(string token) =>
        token.Contains('~') ? token.Replace("~1", "/").Replace("~0", "~") : token;

    static JsonNode Child(JsonNode node, string token) => node switch
    {
        JsonObject obj when obj.TryGetPropertyValue(token, out var child) && child is not null => child,
        JsonArray array when array[Index(token, array.Count)] is { } child => child,
        _ => throw new Failed($"nothing to go into at {token}"),
    };

    // An array index: digits, without a leading zero, below count
    static int Index(string token, int count)
    {
        if (token.Length is 0 or > 9 || (token[0] == '0' && token.Length > 1))
        {
            throw new Failed($"{token} is not an array index");
        }
        var i = 0;
        foreach (var c in token)
        {
            if (c is < '0' or > '9')
            {
                throw new Failed($"{token} is not an array index");
            }
            i = i * 10 + (c - '0');
        }
        if (i >= count)
        {
            throw new Failed($"{token} is past the end of an array of {count}");
        }
        return i;
    }
}
