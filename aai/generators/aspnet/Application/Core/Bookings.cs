using Row = System.Collections.Generic.Dictionary<string, object?>;

namespace Application.Core;

/// <summary>A resource that one record uses for a time, such as the vehicle of a trip, is not given to a second one for the same time.</summary>
public sealed class Bookings(Database db)
{
    /// <summary>Periods of records of a form that are not saved yet; their id is -1.</summary>
    public Dictionary<string, Row> Unsaved { get; init; } = [];

    private sealed record Use(string Entity, Booking Booking, long Id, long Resource, object? From, object? To);

    /// <summary>The record that holds the period and the state: the record itself or the one above it.</summary>
    private static (string Entity, string Join, string Part) Owner(string entity, Booking b)
    {
        if (b.PeriodOf == "") return (entity, "", "u");
        var above = Definition.Of(entity).Fields[b.PeriodOf].To;
        return (above, $" JOIN {above} p ON p.id = u.{b.PeriodOf}", "p");
    }

    /// <summary>The uses that count. A free state, such as cancelled, uses nothing; a draft state is checked but blocks nobody.</summary>
    private static Sql Uses(string entity, Booking b, bool drafts)
    {
        var (owner, join, part) = Owner(entity, b);
        var q = new Sql($"SELECT u.id, u.{b.Resource} AS resource, {part}.id AS owner, {part}.{b.From} AS starts, {part}.{b.To} AS ends FROM {entity} u{join} WHERE u.{b.Resource} IS NOT NULL");
        var out_ = drafts ? b.FreeStates : [.. b.FreeStates, .. b.DraftStates];
        if (out_.Count > 0 && Definition.Of(owner).Workflow is not null)
        {
            q.Add($" AND ({part}.sys_state IS NULL OR NOT (").Add(Access.In($"{part}.sys_state", [.. out_])).Add("))");
        }
        return q;
    }

    /// <summary>Others that use the resource in this time. A use that starts in the minute in which another one ends does not overlap.</summary>
    private Sql Overlapping(string entity, Booking b, object? from, object? to, bool near = true)
    {
        var part = Owner(entity, b).Part;
        var gap = near ? Gap(b) : 0;
        return Uses(entity, b, false).Add($" AND {part}.{b.From} < ? AND {part}.{b.To} > ?", Definition.Moved(to, gap), Definition.Moved(from, -gap));
    }

    /// <summary>What this record and those below it use.</summary>
    private List<Use> Mine(string entity, long id)
    {
        var mine = new List<Use>();
        foreach (var (name, e) in Definition.All.Entities)
        {
            foreach (var b in e.Bookings ?? [])
            {
                var column = name == entity ? "u.id" : b.PeriodOf != "" && e.Fields[b.PeriodOf].To == entity ? "p.id" : "";
                if (column == "") continue;
                mine.AddRange(db.Rows(Uses(name, b, true).Add($" AND {column} = ?", id)).Where(r => r["starts"] is not null && r["ends"] is not null)
                    .Select(r => new Use(name, b, (long)r["id"]!, (long)r["resource"]!, r["starts"], r["ends"])));
            }
        }
        return mine;
    }

    private static string To(Use u) => Definition.Of(u.Entity).Fields[u.Booking.Resource].To;

    /// <summary>What was laid over this record, such as the leave of its driver.</summary>
    public List<(Over Over, string Table, long Resource, object From, object To)> Laid(string entity, long id)
    {
        if (!Definition.All.Entities.Values.Any(e => (e.Bookings ?? []).Any(b => b.Over is not null))) return [];
        var found = new List<(Over, string, long, object, object)>();
        foreach (var u in Mine(entity, id).Where(u => u.Booking.Over is null))
        {
            foreach (var (name, e) in Definition.All.Entities)
            {
                foreach (var b in (e.Bookings ?? []).Where(b => b.Over is not null && e.Fields[b.Resource].To == To(u)))
                {
                    found.AddRange(db.Rows(Overlapping(name, b, u.From, u.To).Add($" AND u.{b.Resource} = ? ORDER BY u.id", u.Resource)).Select(r => (b.Over!, To(u), u.Resource, r["starts"]!, r["ends"]!)));
                }
            }
        }
        return found;
    }

    /// <summary>After a change of this record: refuses it when it, or a record below it, uses something that is taken. Call it inside the transaction of the change.
    /// What may lie over others only asks, and gives the records below it. A step of a record that something lies over is left to the checks of the blueprint.</summary>
    public List<(Over Over, string Entity, long Id)> Check(string entity, long id, string action, bool moved, bool confirmed, Func<string, long, string> named, Func<string, long, bool> visible)
    {
        var mine = Mine(entity, id);
        var below = new List<(Over Over, string Entity, long Id, string Text, string Arabic)>();
        var taken = new List<(Problem Problem, string Field)>();
        // Whoever wants the same resource waits here for the one before. Always in the same order, so that two people never wait for each other.
        foreach (var (table, resource) in mine.Select(u => (To(u), u.Resource)).Distinct().OrderBy(x => x.Item1, StringComparer.Ordinal).ThenBy(x => x.Resource))
        {
            db.Rows($"SELECT id FROM {db.Locked(table)} WHERE id = ?{db.Lock}", resource);
        }
        foreach (var u in mine)
        {
            foreach (var (name, e) in Definition.All.Entities)  // another table can use the same resource, such as the maintenance of a vehicle
            {
                foreach (var b in (e.Bookings ?? []).Where(b => e.Fields[b.Resource].To == To(u)))
                {
                    if (u.Booking.Over is null && b.Over is not null && action is not ("create" or "update")) continue;
                    var q = Overlapping(name, b, u.From, u.To, u.Booking.Over is null).Add(" AND u.id <> ?", name == u.Entity ? u.Id : 0L).Add($" AND u.{b.Resource} = ?", u.Resource);
                    if (u.Booking.Over is { } over && b.Over is null)
                    {
                        if (!moved) continue;
                        foreach (var r in db.Rows(q.Add(" ORDER BY u.id")))
                        {
                            var (above, at) = (Owner(name, b).Entity, (long)r["owner"]!);
                            var (what, period) = (Definition.Of(above), $"{Definition.Clock(r["starts"])} – {Definition.Clock(r["ends"])}");
                            var title = visible(above, at) ? $" {named(above, at)}" : "";
                            below.Add((over, above, at, $"{what.Label}{title}: {period}", $"{what.LabelAr}{title}: {period}"));
                        }
                        continue;
                    }
                    if (db.Rows(q.Add($" ORDER BY u.id{db.Page(1)}")).FirstOrDefault() is not { } other) continue;
                    var (owner, at_) = (Owner(name, b).Entity, (long)other["owner"]!);
                    var seen = visible(owner, at_);
                    var (title_, from, to) = (seen ? named(owner, at_) : "", Definition.Clock(other["starts"]), Definition.Clock(other["ends"]));
                    taken.Add((new("booked", $"{named(To(u), u.Resource)} is already used{(seen ? $" by {Definition.Of(owner).Label} {title_}" : "")} from {from} to {to}.",
                        $"{named(To(u), u.Resource)} مستخدم بالفعل{(seen ? $" في {Definition.Of(owner).LabelAr} {title_}" : "")} من {from} إلى {to}.", seen ? [new(owner, at_, title_)] : []) { About = (u.Entity, u.Id) }, u.Booking.Resource));
                }
            }
        }
        if (taken.Count > 0)
        {
            var said = taken.Select(x => x.Problem).DistinctBy(x => x.Message).ToList();
            throw new ApiError(409, "booked", string.Join("\n", said.Select(x => x.Message)), taken.Select(x => x.Field).Distinct().ToDictionary(x => x, _ => "booked")) { Arabic = string.Join("\n", said.Select(x => x.MessageAr)), Problems = said };
        }
        if (below.Count > 0 && !confirmed)
        {
            throw new ApiError(409, "confirm", $"In this time there is already:\n{string.Join("\n", below.Select(x => x.Text))}\nSave anyway?")
            {
                Arabic = $"يوجد في هذا الوقت بالفعل:\n{string.Join("\n", below.Select(x => x.Arabic))}\nهل تريد الحفظ رغم ذلك؟",
            };
        }
        return [.. below.Select(x => (x.Over, x.Entity, x.Id)).Distinct()];
    }

    /// <summary>The uses of one resource in a time, the earliest first: the record that holds the period, and its first and last minute. <paramref name="gap"/>: also those that end or start
    /// so near that the time between two uses is missing.</summary>
    public List<(string Entity, long Id, object From, object To)> Of(string resource, long id, string from, string to, bool gap)
    {
        var found = new List<(string Entity, long Id, object From, object To)>();
        foreach (var (name, e) in Definition.All.Entities)
        {
            foreach (var b in (e.Bookings ?? []).Where(b => e.Fields[b.Resource].To == resource))
            {
                var near = gap ? Gap(b) : 0;
                var q = Overlapping(name, b, Definition.Moved(from, Gap(b) - near), Definition.Moved(to, near - Gap(b))).Add($" AND u.{b.Resource} = ?", id);
                found.AddRange(db.Rows(q).Select(r => (Owner(name, b).Entity, (long)r["owner"]!, r["starts"]!, r["ends"]!)));
            }
        }
        return [.. found.Distinct().OrderBy(x => x.From.ToString(), StringComparer.Ordinal)];
    }

    /// <summary>The time for which a form needs a resource, or null when it has none yet.</summary>
    public (object From, object To)? Period(string entity, Booking mine, Func<string, string?> given)
    {
        object? from = given(mine.From), until = given(mine.To);
        if (mine.PeriodOf != "")
        {
            var r = given(mine.PeriodOf) == "-1" && Unsaved.TryGetValue(Owner(entity, mine).Entity, out var made) ? new Row { ["starts"] = made[mine.From], ["ends"] = made[mine.To] } : long.TryParse(given(mine.PeriodOf), out var id) ? db.Row($"SELECT {mine.From} AS starts, {mine.To} AS ends FROM {Owner(entity, mine).Entity} WHERE id = ?", id) : null;
            (from, until) = (r?["starts"], r?["ends"]);
        }
        return from is null or "" || until is null or "" ? null : (from, until);
    }

    /// <summary>The part of a query for choices that leaves out what is taken in the period of the form. Nothing when the form has no period yet.</summary>
    public Sql Free(string entity, string field, Func<string, string?> given, long? self)
    {
        var free = new Sql("");
        var to = Definition.Of(entity).Fields[field].To;
        foreach (var mine in (Definition.Of(entity).Bookings ?? []).Where(b => b.Resource == field))
        {
            if (Period(entity, mine, given) is not var (from, until)) continue;
            foreach (var (name, e) in Definition.All.Entities)
            {
                foreach (var b in (e.Bookings ?? []).Where(b => e.Fields[b.Resource].To == to))
                {
                    free.Add($" AND {to}.id NOT IN (SELECT x.resource FROM (").Add(Overlapping(name, b, from, until)).Add(" AND u.id <> ?) x)", name == entity ? self ?? 0L : 0L);
                }
            }
        }
        return free;
    }

    /// <summary>The minutes between two uses: a setting of the business, or the value of the blueprint.</summary>
    private int Gap(Booking b) => Preferences.Of(db, b.GapSetting, b.GapMinutes);
}
