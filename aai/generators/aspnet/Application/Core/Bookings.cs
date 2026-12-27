using Row = System.Collections.Generic.Dictionary<string, object?>;

namespace Application.Core;

/// <summary>A resource that one record uses for a time, such as the vehicle of a trip, is not given to a second one for the same time.</summary>
public sealed class Bookings(Database db)
{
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
    private Sql Overlapping(string entity, Booking b, object? from, object? to)
    {
        var part = Owner(entity, b).Part;
        return Uses(entity, b, false).Add($" AND {part}.{b.From} < ? AND {part}.{b.To} > ?", Definition.Moved(to, Gap(b)), Definition.Moved(from, -Gap(b)));
    }

    /// <summary>After a change of this record: refuses it when it, or a record below it, uses something that is taken. Call it inside the transaction of the change.</summary>
    public void Check(string entity, long id, Func<string, long, string> named, Func<string, long, bool> visible)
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
        string To(Use u) => Definition.Of(u.Entity).Fields[u.Booking.Resource].To;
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
                    var q = Overlapping(name, b, u.From, u.To).Add(" AND u.id <> ?", name == u.Entity ? u.Id : 0L).Add($" AND u.{b.Resource} = ?", u.Resource);
                    if (db.Rows(q.Add($" ORDER BY u.id{db.Page(1)}")).FirstOrDefault() is not { } other) continue;
                    var owner = Owner(name, b).Entity;
                    var by = visible(owner, (long)other["owner"]!) ? $" by {Definition.Of(owner).Label} {named(owner, (long)other["owner"]!)}" : "";
                    throw new ApiError(409, "booked", $"{named(To(u), u.Resource)} is already used{by} from {Definition.Clock(other["starts"])} to {Definition.Clock(other["ends"])}.",
                        new() { [u.Booking.Resource] = "booked" });
                }
            }
        }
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

    /// <summary>The part of a query for choices that leaves out what is taken in the period of the form. Nothing when the form has no period yet.</summary>
    public Sql Free(string entity, string field, Func<string, string?> given, long? self)
    {
        var free = new Sql("");
        var to = Definition.Of(entity).Fields[field].To;
        foreach (var mine in (Definition.Of(entity).Bookings ?? []).Where(b => b.Resource == field))
        {
            object? from = given(mine.From), until = given(mine.To);
            if (mine.PeriodOf != "")
            {
                var (above, _, _) = Owner(entity, mine);
                var r = long.TryParse(given(mine.PeriodOf), out var id) ? db.Row($"SELECT {mine.From} AS starts, {mine.To} AS ends FROM {above} WHERE id = ?", id) : null;
                (from, until) = (r?["starts"], r?["ends"]);
            }
            if (from is null or "" || until is null or "") continue;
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
