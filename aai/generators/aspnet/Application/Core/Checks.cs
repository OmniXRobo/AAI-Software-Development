using System.Text.RegularExpressions;
using Row = System.Collections.Generic.Dictionary<string, object?>;

namespace Application.Core;

/// <summary>Checks that look into other tables: a record needs a fitting one there, such as a licence that is valid on every day of a trip.</summary>
public sealed partial class Checks(Database db, Access access, Func<string, long, string> named)
{
    [GeneratedRegex(@"\{([a-z0-9_.]+)\}")]
    private static partial Regex Place();

    private readonly List<Problem> _failed = [];

    /// <summary>Checks that did not hold but that an authorised person set aside with a reason.</summary>
    public List<(string Entity, long Id, string Key)> Overridden { get; } = [];

    /// <summary>Records of a form that are not saved yet; their id is -1.</summary>
    public Dictionary<string, Row> Unsaved { get; init; } = [];

    /// <summary>After a change of a record: its own checks, and those of the lines below it that look at it. All that fail are named together.</summary>
    public void Run(string entity, long id, string action, Row before, Row after)
    {
        var said = Collect(entity, id, action, before, after).DistinctBy(x => x.Message).ToList();
        if (said.Count > 0) throw new ApiError(422, "check", string.Join("\n", said.Select(x => x.Message)), null, said.Select(x => x.Message)) { Arabic = string.Join("\n", said.Select(x => x.MessageAr)), Problems = said };
    }

    /// <summary>The same without refusing: everything that does not hold.</summary>
    public List<Problem> Collect(string entity, long id, string action, Row before, Row after)
    {
        _failed.Clear();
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
        foreach (var (name, e) in Definition.All.Entities)
        {
            foreach (var h in e.Hours ?? [])
            {
                // What really happened is always written down; only a new plan can be refused.
                if (action == "update" ? !new[] { h.Resource, h.PeriodOf, h.From, h.To }.Any(n => !Equals(before.GetValueOrDefault(n), after.GetValueOrDefault(n))) : action != "create" && !h.Steps.Contains(action)) continue;
                if (name == entity) Worked(name, id, h);
                else if (h.PeriodOf != "" && e.Fields[h.PeriodOf].To == entity) foreach (var line in db.Rows($"SELECT id FROM {name} WHERE {h.PeriodOf} = ? ORDER BY id", id)) Worked(name, (long)line["id"]!, h);
            }
        }
        if (Definition.Of(entity).PersonDays is { } days && action is not ("delete" or "total")) Apart(entity, id, days, before);
        return [.. _failed];
    }

    /// <summary>What a path such as trip.vehicle.category leads to: the kind of value, and the value.</summary>
    public (Field? Field, object? Value) Reach(string entity, Row row, string path)
    {
        var parts = path.Split('.');
        Row? at = row;
        for (var i = 0; i < parts.Length - 1 && at is not null; i++)
        {
            var to = Definition.Of(entity).Fields[parts[i]].To;
            at = at[parts[i]] is { } next ? next is -1L && Unsaved.TryGetValue(to, out var made) ? made : db.Row($"SELECT * FROM {to} WHERE id = ?", next) : null;
            entity = to;
        }
        return (Definition.Of(entity).Fields.GetValueOrDefault(parts[^1]), at?[parts[^1]]);
    }

    private void One(string entity, long id, Check c)
    {
        var row = db.Row($"SELECT * FROM {entity} WHERE id = ?", id)!;
        var there = Definition.Of(c.Table);
        if (c.When is { Count: > 0 } when && db.Count(new Sql($"FROM {entity} WHERE id = ? AND ", id).Add(access.Where(entity, when, path => Reach(entity, row, path)))) == 0) return;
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
        if (c.Override != "" && Reach(entity, row, c.Override).Value is not null)
        {
            Overridden.Add((entity, id, c.Key));
            return;
        }
        // What is there too often can be opened: the other trip, or the record that the other line belongs to.
        var links = c.AtMost is { } most && count > most ? db.Rows(new Sql($"SELECT * FROM {c.Table} WHERE ").Add(fits).Add($" ORDER BY id DESC{db.Page(5)}")).Select(r => LinkTo(c.Table, r)).OfType<Link>().Distinct().ToList() : [];
        _failed.Add(new("check", Said(entity, row, c.Message), Said(entity, row, c.MessageAr, "", true), links, c.Override) { About = (entity, id) });
    }

    /// <summary>The record to open for a row of a table: itself, or the one above it when the table has no page of its own. Null when this person may not see it.</summary>
    public Link? LinkTo(string table, Row r)
    {
        var e = Definition.Of(table);
        if (e.Screen.Hidden && e.Fields.FirstOrDefault(f => f.Value.Cascade && r[f.Key] is long) is { Key: { } up, Value: { } f })
        {
            return db.Row($"SELECT * FROM {f.To} WHERE id = ?", r[up]) is { } above ? LinkTo(f.To, above) : null;
        }
        var id = (long)r["id"]!;
        var seen = e.Access["read"].Count > 0 && db.Count(new Sql($"FROM {table} WHERE id = ? AND ", id).Add(access.Limit(table, "read"))) > 0;
        return seen ? new(table, id, named(table, id)) : null;
    }

    /// <summary>The work of a resource together with this record: never more than the setting, in whatever period that touches this record.</summary>
    private void Worked(string entity, long id, Hours h)
    {
        var row = db.Row($"SELECT * FROM {entity} WHERE id = ?", id)!;
        if (row[h.Resource] is not long resource) return;
        // Two people who plan the same person at the same moment wait for each other here.
        db.Rows($"SELECT id FROM {db.Locked(Definition.Of(entity).Fields[h.Resource].To)} WHERE id = ?{db.Lock}", resource);
        var (owner, join, part) = h.PeriodOf == "" ? (entity, "", "u") : (Definition.Of(entity).Fields[h.PeriodOf].To, $" JOIN {Definition.Of(entity).Fields[h.PeriodOf].To} p ON p.id = u.{h.PeriodOf}", "p");
        // What really happened counts as soon as it is known; until then the plan.
        string Time(string real, string planned) => real == "" ? $"{part}.{planned}" : $"COALESCE({part}.{real}, {part}.{planned})";
        var (from, to) = (Time(h.RealFrom, h.From), Time(h.RealTo, h.To));
        var q = new Sql($"SELECT u.id, {from} AS starts, {to} AS ends, {(h.Less == "" ? "0" : $"{part}.{h.Less}")} AS less FROM {entity} u{join} WHERE u.{h.Resource} = ? AND {from} IS NOT NULL AND {to} IS NOT NULL", resource);
        if (h.FreeStates.Count > 0) q.Add($" AND ({part}.sys_state IS NULL OR NOT (").Add(Access.In($"{part}.sys_state", [.. h.FreeStates])).Add("))");
        if (db.Rows(new Sql($"SELECT y.* FROM (").Add(q).Add(") y WHERE y.id = ?", id)).FirstOrDefault() is not { } mine) return;
        var (start, end) = (Definition.Moment(mine["starts"]), Definition.Moment(mine["ends"]));
        var reach = h.Days > 0 ? (h.Days + 1) * 1440 : h.Minutes;
        q.Add($" AND {from} < ? AND {to} > ?", Definition.Moved(mine["ends"], reach), Definition.Moved(mine["starts"], -reach));
        var all = db.Rows(q).Select(r => (From: Definition.Moment(r["starts"]), To: Definition.Moment(r["ends"]), Less: Convert.ToInt32(r["less"] ?? 0),
            Day: DateOnly.ParseExact(Definition.Clock(r["starts"])[..10], "yyyy-MM-dd"))).ToList();
        double most;
        if (h.Days > 0)
        {
            var day = DateOnly.ParseExact(Definition.Clock(mine["starts"])[..10], "yyyy-MM-dd");
            most = Enumerable.Range(0, h.Days).Max(i => all.Where(u => u.Day <= day.AddDays(i) && u.Day > day.AddDays(i - h.Days)).Sum(u => Math.Max(0, (u.To - u.From).TotalMinutes - u.Less)));
        }
        else
        {
            // The largest sum is always in a period that ends with some work or begins with some work.
            var span = TimeSpan.FromMinutes(h.Minutes);
            most = all.SelectMany(u => new[] { u.To, u.From + span }).Where(x => x > start && x - span < end)
                .Select(x => all.Sum(u => Math.Max(0, ((u.To < x ? u.To : x) - (u.From > x - span ? u.From : x - span)).TotalMinutes))).DefaultIfEmpty(0).Max();
        }
        var limit = Preferences.Of(db, h.Setting, 0);
        if (most <= limit) return;
        static string Long(double minutes) => $"{(int)minutes / 60}:{(int)minutes % 60:00}";
        string Filled(string text) => text.Replace("{worked}", Long(most)).Replace("{limit}", Long(limit));
        _failed.Add(new("check", Said(entity, row, Filled(h.Message)), Said(entity, row, Filled(h.MessageAr), "", true), []) { About = (entity, id) });
    }

    /// <summary>The days of the person to whom this record belongs: no day twice, and no more in a year than the limits say. Days that are still waiting for a decision count as well.</summary>
    private void Apart(string entity, long id, PersonDays d, Row before)
    {
        var (row, e) = (db.Row($"SELECT * FROM {entity} WHERE id = ?", id)!, Definition.Of(entity));
        bool Free(object? state) => state is string s && d.FreeStates.Contains(s);
        if (row[d.From] is not string from || row[d.To] is not string to || Free(row["sys_state"])) return;
        // Who only decides about a record is not stopped by it; what counts is new days, another kind, or a record that counts again.
        var same = new[] { d.From, d.To, d.Kind }.All(n => n == "" || Equals(before.GetValueOrDefault(n), row[n]));
        if (same && !Free(before.GetValueOrDefault("sys_state"))) return;
        // Two requests of one person at the same moment wait for each other here.
        db.Rows($"SELECT id FROM {db.Locked("sys_users")} WHERE id = ?{db.Lock}", row["sys_owner"]);
        var mine = new Sql($"SELECT * FROM {entity} WHERE sys_owner = ? AND id <> ?", row["sys_owner"], id).Add(DaysOf.Counting(d));
        if (d.Apart)
        {
            var twice = db.Rows(new Sql("").Add(mine).Add($" AND {d.From} <= ? AND {d.To} >= ? ORDER BY id{db.Page(5)}", to, from));
            if (twice.Count > 0)
            {
                string Periods() => string.Join(", ", twice.Select(r => $"{r[d.From]} – {r[d.To]}"));
                _failed.Add(new("check", $"{e.Label}: these days are already taken by {Periods()}.", $"{e.LabelAr}: هذه الأيام مأخوذة بالفعل: {Periods()}.", [.. twice.Select(r => LinkTo(entity, r)).OfType<Link>()]) { About = (entity, id) });
            }
        }
        var (first, last) = (DaysOf.Date(from), DaysOf.Date(to));
        foreach (var limit in d.Limits.Where(x => x.Value == "" || Equals(row[d.Kind], x.Value)))
        {
            var most = Preferences.Of(db, limit.Setting, 0);
            for (var year = first.Year; year <= last.Year; year++)
            {
                var others = new Sql("").Add(mine).Add($" AND {d.From} <= ? AND {d.To} >= ?", $"{year:0000}-12-31", $"{year:0000}-01-01");
                if (limit.Value != "") others.Add($" AND {d.Kind} = ?", limit.Value);
                var (used, asked) = (db.Rows(others).Sum(r => DaysOf.In(year, r[d.From], r[d.To])), DaysOf.In(year, from, to));
                if (used + asked <= most) continue;
                var (what, whatAr) = DaysOf.Named(e, d, limit.Value);
                var left = Math.Max(0, most - used);
                _failed.Add(new("check", $"{what}: {asked} days are asked for in {year}, and {left} of {most} are left.", $"{whatAr}: المطلوب {asked} يوماً في {year}، والمتبقي {left} من {most}.", []) { About = (entity, id) });
            }
        }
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
