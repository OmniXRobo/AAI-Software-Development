using System.Text.RegularExpressions;
using Row = System.Collections.Generic.Dictionary<string, object?>;

namespace Application.Core;

/// <summary>Checks that look into other tables: a record needs a fitting one there, such as a licence that is valid on every day of a trip.</summary>
public sealed partial class Checks(Database db, Access access, Func<string, long, string> named)
{
    [GeneratedRegex(@"\{([a-z0-9_.]+)\}")]
    private static partial Regex Place();

    private readonly List<(string Text, string Arabic)> _failed = [];

    /// <summary>After a change of a record: its own checks, and those of the lines below it that look at it. All that fail are named together.</summary>
    public void Run(string entity, long id, string action, Row before, Row after)
    {
        bool Changed(Check c) => c.Changed is not { Count: > 0 } names || names.Any(n => !Equals(before.GetValueOrDefault(n), after.GetValueOrDefault(n)));
        foreach (var c in Definition.Of(entity).Checks ?? [])
        {
            if ((action is "create" or "update" && !c.OnlySteps && Changed(c)) || c.Steps.Contains(action)) One(entity, id, c);
        }
        foreach (var (name, e) in Definition.All.Entities)
        {
            foreach (var c in e.Checks ?? [])
            {
                if (c.Above != entity || name == entity || !((action == "update" && !c.OnlySteps) || c.AboveSteps.Contains(action))) continue;
                foreach (var line in db.Rows($"SELECT id FROM {name} WHERE {c.Link} = ? ORDER BY id", id)) One(name, (long)line["id"]!, c);
            }
        }
        var said = _failed.Distinct().ToList();
        if (said.Count > 0) throw new ApiError(422, "check", string.Join("\n", said.Select(x => x.Text)), null, said.Select(x => x.Text)) { Arabic = string.Join("\n", said.Select(x => x.Arabic)) };
    }

    /// <summary>What a path such as trip.vehicle.category leads to: the kind of value, and the value.</summary>
    public (Field? Field, object? Value) Reach(string entity, Row row, string path)
    {
        var parts = path.Split('.');
        Row? at = row;
        for (var i = 0; i < parts.Length - 1 && at is not null; i++)
        {
            var to = Definition.Of(entity).Fields[parts[i]].To;
            at = at[parts[i]] is { } next ? db.Row($"SELECT * FROM {to} WHERE id = ?", next) : null;
            entity = to;
        }
        return (Definition.Of(entity).Fields.GetValueOrDefault(parts[^1]), at?[parts[^1]]);
    }

    private void One(string entity, long id, Check c)
    {
        var row = db.Row($"SELECT * FROM {entity} WHERE id = ?", id)!;
        var there = Definition.Of(c.Table);
        if (c.When is { Count: > 0 } when && db.Count(new Sql($"FROM {entity} WHERE id = ? AND ", id).Add(access.Where(entity, when))) == 0) return;
        if (c.UnlessNone is { Count: > 0 } some)  // nothing is said about this one at all, so nothing is limited
        {
            var said = new Sql($"FROM {c.Table} WHERE 1 = 1");
            foreach (var field in some) said.Add($" AND {field} = ?", Reach(entity, row, c.Match[field]).Value);
            if (db.Count(said) == 0) return;
        }
        var fits = new Sql("1 = 1");
        foreach (var (field, path) in c.Match)
        {
            if (Reach(entity, row, path).Value is not { } value) return;  // nothing is chosen yet
            fits.Add($" AND {field} = ?", value);
        }
        if (c.Others && c.Table == entity) fits.Add(" AND id <> ?", id);
        if (c.Latest != "")
        {
            var newest = db.Rows(new Sql($"SELECT id FROM {c.Table} WHERE ").Add(fits).Add($" ORDER BY {c.Latest} DESC, id DESC{db.Page(1)}")).FirstOrDefault();
            fits = new Sql("id = ?", newest?["id"] ?? 0L);
        }
        if (c.Where.Count > 0) fits.Add(" AND ").Add(access.Where(c.Table, c.Where, path => Reach(entity, row, path)));
        if (c.ValidFrom != "") fits.Add($" AND ({c.ValidFrom} IS NULL OR {c.ValidFrom} <= ?)", Access.Fitting(there.Fields[c.ValidFrom], Reach(entity, row, c.From)));
        if (c.ValidTo != "") fits.Add($" AND ({c.ValidTo} IS NULL OR {c.ValidTo} >= ?)", Access.Fitting(there.Fields[c.ValidTo], Reach(entity, row, c.To)));
        var count = db.Count(new Sql($"FROM {c.Table} WHERE ").Add(fits));
        if (count >= c.AtLeast && (c.AtMost is null || count <= c.AtMost)) return;
        _failed.Add((Said(entity, row, c.Message), Said(entity, row, c.MessageAr, "", true)));
    }

    /// <summary>A text with the values of the record in its places, such as {vehicle.code}.</summary>
    public string Said(string entity, Row row, string text, string comment = "", bool arabic = false) => Place().Replace(text, m => m.Groups[1].Value switch
    {
        "number" => row.GetValueOrDefault("sys_number") as string ?? $"#{row["id"]}",
        "comment" => comment,
        var place => Reach(entity, row, place) switch
        {
            (_, null) => "–",
            ({ Type: "reference" } f, long to) => named(f.To, to),
            ({ Type: "datetime" }, var v) => Definition.Clock(v),
            ({ Values.Count: > 0 } f, var v) => f.Values.FirstOrDefault(x => Definition.Plain(x.Value)?.ToString() == v.ToString()) is { } known ? arabic ? known.LabelAr : known.Label : v.ToString()!,
            (_, var v) => v.ToString()!,
        },
    });
}
