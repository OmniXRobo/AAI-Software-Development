namespace Application.Core;

/// <summary>Which records and fields a person may use. Whatever is not permitted is refused.</summary>
public sealed class Access(Database db, Person person)
{
    private static readonly string[] Signs = ["=", "<>", "<", "<=", ">", ">="];

    /// <summary>The moment that conditions with the present time look at; null: now.</summary>
    public string? At { get; set; }

    public void Require(IEnumerable<string> roles)
    {
        if (!person.Has(roles)) throw ApiError.Forbidden();
    }

    public bool Readable(Field f) => person.Has(f.ReadRoles);

    public bool Writable(Field f) => !f.Given && person.Has(f.WriteRoles) && Readable(f);

    public Sql Contains(string column, string text) => new($"{db.Lowered(column)} LIKE ? ESCAPE '!'", "%" + Literally(text.ToLowerInvariant()) + "%");

    public static string Literally(string text) => text.Replace("!", "!!").Replace("%", "!%").Replace("_", "!_").Replace("[", "![");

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
        if (c.Of is { } of)
        {
            return new Sql($"{of} {(c.None ? "NOT " : "")}IN (SELECT id FROM {Definition.Of(entity).Fields[of].To} WHERE ").Add(Where(Definition.Of(entity).Fields[of].To, c with { Of = null, None = false })).Add(")");
        }
        if (!string.IsNullOrEmpty(c.Via))
        {
            var (child, link) = (c.Via.Split('.')[0], c.Via.Split('.')[1]);
            var lines = new Sql($"id {(c.None ? "NOT " : "")}IN (SELECT {link} FROM {child} WHERE {link} IS NOT NULL");
            foreach (var one in c.All ?? [c with { Via = null, None = false }]) lines.Add(" AND ").Add(Where(child, one));
            return lines.Add(")");
        }
        if (c.Field.IndexOf('.') is var dot and > 0)
        {
            var to = Definition.Of(entity).Fields[c.Field[..dot]].To;
            return new Sql($"{c.Field[..dot]} IN (SELECT id FROM {to} WHERE ").Add(Where(to, c with { Field = c.Field[(dot + 1)..] })).Add(")");
        }
        if (c.Now is { } now) return Where(c.Field, c.Op, Moment(Definition.Of(entity).Fields[c.Field], now));
        if (c.Setting is { } setting) return Where(c.Field, c.Op, (long)Preferences.Of(db, setting, 0));
        if (c.Path is not null) return Where(c.Field, c.Op, Fitting(Definition.Of(entity).Fields.GetValueOrDefault(c.Field), c.Bound));
        return Where(c);
    }

    /// <summary>All conditions together, with the values of the record that is checked in the places of their paths.</summary>
    public Sql Where(string entity, IEnumerable<Condition> conditions, Func<string, (Field?, object?)>? reach = null)
    {
        Condition Filled(Condition c) => reach is null ? c : c with { Bound = c.Path is { } p ? Shifted(reach(p), c.Plus, reach) : default, All = c.All?.Select(Filled).ToList() };
        var all = new Sql("(1 = 1");
        foreach (var c in conditions) all.Add(" AND ").Add(Where(entity, Filled(c)));
        return all.Add(")");
    }

    /// <summary>Now, moved by some minutes; for a date the day of today, moved by some days.</summary>
    private object Moment(Field f, Relative now)
    {
        var add = now.Add + (now.Before ? -1 : 1) * Preferences.Of(db, now.Setting, 0);
        return f.Type == "date"
            ? DateOnly.ParseExact(At is null ? Definition.Today() : Definition.Clock(At)[..10], "yyyy-MM-dd").AddDays(add).ToString("yyyy-MM-dd", System.Globalization.CultureInfo.InvariantCulture)
            : Definition.Moved(At ?? Definition.Now(), add);
    }

    /// <summary>A date or a time, moved as the blueprint says. A number that is not filled in moves nothing.</summary>
    private (Field?, object?) Shifted((Field? Field, object? Value) given, Shift? by, Func<string, (Field?, object?)> reach)
    {
        if (by is null || given.Value is null) return given;
        var n = (by.Before ? -1 : 1) * (by.Add + Preferences.Of(db, by.Setting, 0) + (by.Path is { } p && reach(p).Item2 is { } more ? Convert.ToInt32(more) : 0));
        if (given.Field?.Type == "integer") return (given.Field, Convert.ToInt64(given.Value) + n);
        if (given.Field?.Type == "date")
        {
            var day = DateOnly.ParseExact(given.Value.ToString()![..10], "yyyy-MM-dd");
            return (given.Field, (by.Unit == "months" ? day.AddMonths(n) : day.AddDays(by.Unit == "days" ? n : n / 1440)).ToString("yyyy-MM-dd", System.Globalization.CultureInfo.InvariantCulture));
        }
        if (by.Unit != "months") return (given.Field, Definition.Moved(given.Value, by.Unit == "days" ? n * 1440 : n));
        var at = Definition.Moment(given.Value);
        return (given.Field, Definition.Moved(given.Value, (int)(at.AddMonths(n) - at).TotalMinutes));
    }

    /// <summary>A time as the other table keeps it: the day in the time zone of the application, or the time itself.</summary>
    public static object? Fitting(Field? there, (Field? Field, object? Value) given) =>
        given.Value is not null && there?.Type == "date" && given.Field?.Type == "datetime" ? Definition.Clock(given.Value)[..10] : given.Value;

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
        if (roles.Any(r => e.Scopes.GetValueOrDefault(r, "all") == "all" && e.Filters.GetValueOrDefault(r, []).Count == 0 && !(operation is "update" or "delete" && e.OwnChanges?.Contains(r) == true)))
        {
            return new Sql("(1 = 1)").Add(Inside(entity)); // one role with every record is enough, and the database need not look at the others
        }
        var any = new Sql("(1 = 0");
        foreach (var role in roles)
        {
            any.Add(" OR (1 = 1");
            var scope = e.Scopes.GetValueOrDefault(role, "all");
            if (scope == "own") any.Add(" AND sys_owner = ?", person.Id);
            else if (scope != "all") any.Add(" AND ").Add(In("sys_org", person.Units(db, scope)));
            if (operation is "update" or "delete" && e.OwnChanges?.Contains(role) == true) any.Add(" AND sys_owner = ?", person.Id);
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
                all.Add(" OR ").Add(Up(entity, place, field => new Sql($"{field} ").Add(chosen)));
            }
            all.Add(")");
        }
        return all;
    }

    /// <summary>A condition about a field of the record itself, or of a record above it: leg.trip.vehicle_group.</summary>
    public static Sql Up(string entity, string path, Func<string, Sql> condition)
    {
        var dot = path.IndexOf('.');
        if (dot < 0) return condition(path);
        var (link, rest) = (path[..dot], path[(dot + 1)..]);
        var above = Definition.Of(entity).Fields[link].To;
        return new Sql($"{link} IN (SELECT id FROM {above} WHERE ").Add(Up(above, rest, condition)).Add(")");
    }

    /// <summary>Records that wait for a decision of this person.</summary>
    public Sql Waiting()
    {
        var any = new Sql("(1 = 0");
        foreach (var n in person.Roles.Select(r => $"role:{r}").Prepend($"user:{person.Username}")) any.Add(" OR ").Add(Contains("sys_waiting", $"|{n}|"));
        return any.Add(")");
    }
}
