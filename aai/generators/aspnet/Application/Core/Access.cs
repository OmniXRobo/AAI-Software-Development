namespace Application.Core;

/// <summary>Which records and fields a person may use. Whatever is not permitted is refused.</summary>
public sealed class Access(Database db, Person person)
{
    private static readonly string[] Signs = ["=", "<>", "<", "<=", ">", ">="];

    public void Require(IEnumerable<string> roles)
    {
        if (!person.Has(roles)) throw ApiError.Forbidden();
    }

    public bool Readable(Field f) => person.Has(f.ReadRoles);

    public bool Writable(Field f) => !f.Given && person.Has(f.WriteRoles) && Readable(f);

    public static Sql Contains(string column, string text) =>
        new($"lower({column}) LIKE ? ESCAPE '!'", "%" + text.ToLowerInvariant().Replace("!", "!!").Replace("%", "!%").Replace("_", "!_").Replace("[", "![") + "%");

    public static Sql In(string column, List<object?> values) =>
        values.Count == 0 ? new Sql("1 = 0") : new Sql($"{column} IN ({string.Join(", ", values.Select(_ => "?"))})", [.. values]);

    /// <summary>One condition of a blueprint or of a person's own filter. The caller has checked the name of the field.</summary>
    public static Sql Where(string field, string op, object? value)
    {
        switch (op)
        {
            case "is_empty": return new Sql($"{field} IS NULL");
            case "is_not_empty": return new Sql($"{field} IS NOT NULL");
            case "in": return In(field, value as List<object?> ?? []);
        }
        var sign = op == "!=" ? "<>" : op;
        if (!Signs.Contains(sign)) throw new InvalidOperationException(sign);
        return value is null ? new Sql("1 = 0") : new Sql($"{field} {sign} ?", value);
    }

    /// <summary>A condition of the blueprint on records of an entity, or on records they refer to or that refer to them.</summary>
    public Sql Where(string entity, Condition c)
    {
        if (!string.IsNullOrEmpty(c.Via))
        {
            var (child, link) = (c.Via.Split('.')[0], c.Via.Split('.')[1]);
            return new Sql($"id IN (SELECT {link} FROM {child} WHERE ").Add(Where(child, c with { Via = null })).Add(")");
        }
        if (c.Field.IndexOf('.') is var dot and > 0)
        {
            var to = Definition.Of(entity).Fields[c.Field[..dot]].To;
            return new Sql($"{c.Field[..dot]} IN (SELECT id FROM {to} WHERE ").Add(Where(to, c with { Field = c.Field[(dot + 1)..] })).Add(")");
        }
        return Where(c);
    }

    private Sql Where(Condition c) => Where(c.Field, c.Op, c.User switch
    {
        null => Number(Definition.Plain(c.Value), c),
        "id" => person.Id,
        "org" => person.Org,
        _ => person.Username,
    });

    /// <summary>SQLite compares a number and a text as different things, so a number of the blueprint stays a number.</summary>
    private static object? Number(object? v, Condition c) =>
        v is string s && c.Value?.ValueKind == System.Text.Json.JsonValueKind.Number ? decimal.Parse(s, System.Globalization.CultureInfo.InvariantCulture) is var d && d == decimal.Truncate(d) ? (long)d : d : v;

    /// <summary>Only the records this person may use for the operation. Each role gives its own part: its scope and its filter together.</summary>
    public Sql Limit(string entity, string operation)
    {
        var e = Definition.Of(entity);
        var roles = e.Access[operation].Where(r => r == "*" || person.Roles.Contains(r)).ToList();
        if (operation == "read")  // a role that inherits the right to read can have a wider scope of its own
        {
            roles.AddRange(person.Roles.Where(r => e.Scopes.ContainsKey(r) && !roles.Contains(r) && Definition.All.Roles[r].Includes.Any(e.Access["read"].Contains)).ToList());
        }
        var any = new Sql("(1 = 0");
        foreach (var role in roles)
        {
            any.Add(" OR (1 = 1");
            var scope = e.Scopes.GetValueOrDefault(role, "all");
            if (scope == "own") any.Add(" AND sys_owner = ?", person.Id);
            else if (scope != "all") any.Add(" AND ").Add(In("sys_org", person.Units(db, scope)));
            foreach (var c in e.Filters.GetValueOrDefault(role, [])) any.Add(" AND ").Add(Where(entity, c));
            any.Add(")");
        }
        if (operation == "read" && e.Workflow is not null)  // whoever decides for somebody else must see what about
        {
            any.Add(" OR ").Add(Contains("sys_waiting", $"|user:{person.Username}|"));
        }
        return any.Add(")").Add(Inside(entity));
    }

    /// <summary>The data limits of this person. They count for every operation and every role, also for a delegated decision.</summary>
    public Sql Inside(string entity)
    {
        var all = new Sql("");
        foreach (var (kind, places) in Definition.Of(entity).Limits ?? [])
        {
            if (!person.Limited.Contains(kind)) continue;
            all.Add(" AND (1 = 0");
            foreach (var place in places)
            {
                var chosen = new Sql("IN (SELECT record_id FROM sys_limits WHERE member = ? AND entity = ?)", person.Id, kind);
                if (place.Split('.') is [var link, var field]) all.Add($" OR {link} IN (SELECT id FROM {Definition.Of(entity).Fields[link].To} WHERE {field} ").Add(chosen).Add(")");
                else all.Add($" OR {place} ").Add(chosen);
            }
            all.Add(")");
        }
        return all;
    }

    /// <summary>Records that wait for a decision of this person.</summary>
    public Sql Waiting()
    {
        var any = new Sql("(1 = 0");
        foreach (var n in person.Roles.Select(r => $"role:{r}").Prepend($"user:{person.Username}")) any.Add(" OR ").Add(Contains("sys_waiting", $"|{n}|"));
        return any.Add(")");
    }
}
