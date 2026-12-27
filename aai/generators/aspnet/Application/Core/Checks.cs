using System.Text.RegularExpressions;
using Row = System.Collections.Generic.Dictionary<string, object?>;

namespace Application.Core;

/// <summary>Checks that look into other tables: a record needs a fitting one there, such as a licence that is valid on every day of a trip.</summary>
public sealed partial class Checks(Database db, Access access, Func<string, long, string> named)
{
    [GeneratedRegex(@"\{([a-z0-9_.]+)\}")]
    private static partial Regex Place();

    /// <summary>After a change of a record: its own checks, and those of the lines below it that look at it.</summary>
    public void Run(string entity, long id, string action)
    {
        foreach (var c in Definition.Of(entity).Checks ?? [])
        {
            if (action is "create" or "update" || c.Steps.Contains(action)) One(entity, id, c);
        }
        foreach (var (name, e) in Definition.All.Entities)
        {
            foreach (var c in e.Checks ?? [])
            {
                if (c.Above != entity || name == entity || !(action == "update" || c.AboveSteps.Contains(action))) continue;
                foreach (var line in db.Rows($"SELECT id FROM {name} WHERE {c.Link} = ? ORDER BY id", id)) One(name, (long)line["id"]!, c);
            }
        }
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
        var fits = new Sql("1 = 1");
        foreach (var (field, path) in c.Match)
        {
            if (Reach(entity, row, path).Value is not { } value) return;  // nothing is chosen yet
            fits.Add($" AND {field} = ?", value);
        }
        if (c.Latest != "")
        {
            var newest = db.Rows(new Sql($"SELECT id FROM {c.Table} WHERE ").Add(fits).Add($" ORDER BY {c.Latest} DESC, id DESC{db.Page(1)}")).FirstOrDefault();
            fits = new Sql("id = ?", newest?["id"] ?? 0L);
        }
        foreach (var x in c.Where) fits.Add(" AND ").Add(access.Where(c.Table, x));
        if (c.ValidFrom != "") fits.Add($" AND ({c.ValidFrom} IS NULL OR {c.ValidFrom} <= ?)", Time(there.Fields[c.ValidFrom], Reach(entity, row, c.From)));
        if (c.ValidTo != "") fits.Add($" AND ({c.ValidTo} IS NULL OR {c.ValidTo} >= ?)", Time(there.Fields[c.ValidTo], Reach(entity, row, c.To)));
        if (db.Count(new Sql($"FROM {c.Table} WHERE ").Add(fits)) > 0) return;
        string Said(string text) => Place().Replace(text, m => Reach(entity, row, m.Groups[1].Value) switch
        {
            (_, null) => "–",
            ({ Type: "reference" } f, long to) => named(f.To, to),
            ({ Type: "datetime" }, var v) => Definition.Clock(v),
            (_, var v) => v.ToString()!,
        });
        throw new ApiError(422, "check", Said(c.Message)) { Arabic = Said(c.MessageAr) };
    }

    /// <summary>A time as the other table keeps it: the day in the time zone of the application, or the time itself.</summary>
    private static object? Time(Field there, (Field? Field, object? Value) given) =>
        given.Value is not null && there.Type == "date" && given.Field?.Type == "datetime" ? Definition.Clock(given.Value)[..10] : given.Value;
}
