namespace Application.Core;

/// <summary>Who is signed in, with every role that counts now. Own: roles without a time limit.</summary>
public sealed record Person(long Id, string Username, string Name, bool Admin, bool MustChange, long? Org, List<string> Roles, List<string> Own, HashSet<string> Limited)
{
    /// <summary>Whether this person reads Arabic now; then records have their Arabic names.</summary>
    public bool Arabic { get; init; }

    /// <summary>Whether the assistant acts for this person now. It can do less than the person.</summary>
    public bool Assistant { get; init; }

    /// <summary>The kind of browser and device of this request, such as "Chrome, Windows". The full text of the browser and the network address are not kept.</summary>
    public string Device { get; init; } = "";

    public static string DeviceOf(string agent)
    {
        string First(params (string Mark, string Name)[] known) => known.FirstOrDefault(k => agent.Contains(k.Mark, StringComparison.OrdinalIgnoreCase)).Name ?? "";
        var browser = First(("Edg", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung Internet"), ("Firefox", "Firefox"), ("Chrome", "Chrome"), ("CriOS", "Chrome"), ("Safari", "Safari"));
        var system = First(("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"), ("Mac OS", "Mac"), ("Linux", "Linux"));
        return string.Join(", ", new[] { browser, system }.Where(x => x != "")) is { Length: > 0 } both ? both : "Other";
    }

    public static bool Yes(object? v) => v is bool b ? b : v is not null && Convert.ToInt64(v) != 0;

    public static Person? Load(Database db, long id)
    {
        var u = db.Row("SELECT * FROM sys_users WHERE id = ? AND active = ?", id, true);
        if (u is null) return null;
        var all = new List<string>();
        var own = new List<string>();
        foreach (var r in db.Rows("SELECT * FROM sys_user_roles WHERE member = ? ORDER BY id", id))
        {
            var role = (string)r["role"]!;
            var until = Definition.Iso(r["valid_until"]);
            if (!Definition.All.Roles.TryGetValue(role, out var known) || known.Closed || (until is not null && string.CompareOrdinal(until, Definition.Now()) <= 0)) continue;
            all.AddRange(known.Includes);
            if (until is null) own.Add(role);
        }
        return new Person(id, (string)u["username"]!, (string)u["name"]!, Yes(u["admin"]), Yes(u["must_change"]), (long?)u["org"], all.Distinct().ToList(), own, Limits(db, id));
    }

    /// <summary>The kinds of records to which this person is limited. A kind with the choice "all" (0) does not limit.</summary>
    private static HashSet<string> Limits(Database db, long id)
    {
        if (Definition.All.DataLimits is not { } kinds) return [];
        var chosen = db.Rows("SELECT entity, MIN(record_id) AS lowest FROM sys_limits WHERE member = ? GROUP BY entity", id).ToDictionary(r => (string)r["entity"]!, r => Convert.ToInt64(r["lowest"]));
        return kinds.Where(k => chosen.TryGetValue(k.Entity, out var lowest) ? lowest != 0 : k.Required).Select(k => k.Entity).ToHashSet();
    }

    public bool Has(IEnumerable<string> permitted) => permitted.Any(p => p == "*" || Roles.Contains(p));

    /// <summary>The units of the given kind to which this person belongs, with everything below.</summary>
    public List<object?> Units(Database db, string kind)
    {
        var rows = db.Rows("SELECT id, kind, parent FROM sys_org");
        var at = rows.FirstOrDefault(r => Org is not null && (long)r["id"]! == Org);
        for (var i = 0; at is not null && (string)at["kind"]! != kind; i++) at = i < 20 ? rows.FirstOrDefault(r => at["parent"] is long p && (long)r["id"]! == p) : null;
        var found = new List<object?>();
        if (at is not null) found.Add(at["id"]);
        for (var i = 0; i < found.Count; i++) found.AddRange(rows.Where(r => Equals(r["parent"], found[i]) && !found.Contains(r["id"])).Select(r => r["id"]).ToList());
        return found;
    }
}
