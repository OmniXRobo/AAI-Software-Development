using System.Text.Json;
using Application.Rules;
using Row = System.Collections.Generic.Dictionary<string, object?>;

namespace Application.Core;

/// <summary>A record as the page with all its lines sends it: its values, and its lines by their table.</summary>
public sealed record Whole(long? Id, long? Version, Dictionary<string, JsonElement>? Values, Dictionary<string, List<Whole>>? Lines);

public sealed partial class Records
{
    /// <summary>While a record is saved together with its lines: what was saved, and the totals to work out at the end.</summary>
    private sealed class Later
    {
        public List<(string Entity, long Id, string Action, Row Before)> Done { get; } = [];
        public HashSet<(string Entity, long Id)> Sums { get; } = [];
        public Dictionary<(string Entity, long Id), string> Places { get; } = [];

        public void Saved(string entity, long id, string action, Row before)
        {
            if (!Done.Exists(x => x.Entity == entity && x.Id == id)) Done.Add((entity, id, action, before));
        }
    }

    private Later? _later;

    /// <summary>A record with its lines and their lines, as the page shows it.</summary>
    public object Composed(string entity, long id)
    {
        var page = Definition.All.Compose?.GetValueOrDefault(entity) ?? throw ApiError.NotFound();
        return new { record = Get(entity, id), lines = Below(page.Parts.Select(p => p.Lines).OfType<ComposeLines>(), id) };
    }

    private Dictionary<string, object> Below(IEnumerable<ComposeLines> kinds, long above) => kinds.Where(k => person.Has(Definition.Of(k.Entity).Access["read"])).ToDictionary(k => k.Entity, k => (object)
        Shown(k.Entity, db.Rows($"SELECT * FROM {k.Entity} WHERE {k.Link} = ? ORDER BY {(k.Order == "" ? "" : k.Order + ", ")}id", above))
            .Select(r => new { id = r["id"], version = r["version"], state = r["state"], values = r["values"], labels = r["labels"], lines = Below(k.Lines, (long)r["id"]!) }).ToList());

    /// <summary>Saves a record with all its lines, all or nothing, and with <paramref name="step"/> also takes a step of its workflow. Checks look at the whole when everything is written.
    /// With <paramref name="trial"/> nothing stays, and the answer says everything that is wrong, each with its place.</summary>
    public object Compose(string entity, Whole given, string step, string comment, bool trial)
    {
        var page = Definition.All.Compose?.GetValueOrDefault(entity) ?? throw ApiError.NotFound();
        if (person.Assistant && given.Id is not null) throw ApiError.ForPeople();
        if (step != "" && step != page.Step) throw new ApiError(400, "request", "The request is not valid.");
        if (!trial) return Guarded(() => Written(entity, page, given, step, comment));
        return Trial<object>(() =>
        {
            try
            {
                var item = (Row)Written(entity, page, given, step, comment, true);
                return new { problems = (List<Problem>)item["problems"]!, record = item, lines = Below(page.Parts.Select(p => p.Lines).OfType<ComposeLines>(), (long)item["id"]!) };
            }
            catch (ApiError e)
            {
                return new { problems = Told(e, ""), record = (object?)null, lines = (object?)null };
            }
        });
    }

    private static List<Problem> Told(ApiError e, string place) => e.Problems.Count > 0 ? [.. e.Problems.Select(p => p.Place == "" ? p with { Place = place } : p)]
        : [new(e.Code, e.Message, e.Arabic, [], "", place, e.Fields)];

    private Row Written(string entity, Composing page, Whole given, string step, string comment, bool trial = false)
    {
        var (later, wrong) = (new Later(), new List<Problem>());
        _later = later;
        long id = 0;
        List<Reason> warnings = [];
        try
        {
            // Without the record itself there is nothing to put lines below.
            (id, warnings) = Line(entity, given, null, null, 0, later);
            later.Places[(entity, id)] = "";
            foreach (var kind in page.Parts.Select(p => p.Lines).OfType<ComposeLines>()) Lines(kind, id, given, "", later, wrong);
            while (later.Sums.Count > 0)  // the lowest first: the stops of a leg before the legs of the trip
            {
                var next = later.Sums.FirstOrDefault(s => !later.Sums.Any(o => o.Entity != s.Entity && Definition.Of(o.Entity).Totals.Exists(t => t.Entity == s.Entity)), later.Sums.First());
                later.Sums.Remove(next);
                try
                {
                    Sum(next.Entity, next.Id);
                }
                catch (ApiError e)
                {
                    wrong.AddRange(Told(e, later.Places.GetValueOrDefault(next, "")));
                }
            }
        }
        finally
        {
            _later = null;
        }
        var complete = wrong.Count == 0;
        if (complete) wrong.AddRange(Judged(entity, id, later));
        if (complete && step != "")  // also when a check has failed already, so that the page shows everything at once
        {
            try
            {
                warnings.AddRange(db.Transaction(() =>
                {
                    var r = Plainly(entity, id, true)!;
                    if (Definition.Of(entity).Workflow!.Transitions[step] is var way && person.Has(way.Roles) && !Mine(entity, r, way)) throw ApiError.Forbidden("Only the person who created this record can do this.");
                    return Step(entity, r, step, new StepInput(comment));
                }));
            }
            catch (ApiError e)
            {
                wrong.AddRange(Told(e, "").Select(p => p with { Place = p.Place != "" ? p.Place : later.Places.GetValueOrDefault(p.About, "") }));
            }
        }
        // A check that compares the lines of this record with each other names this record; a link to it would lead nowhere.
        wrong = [.. wrong.Select(p => p with { Records = [.. p.Records.Where(r => r.Entity != entity || r.Id != id)] })];
        wrong = [.. wrong.DistinctBy(p => (p.Place, p.Message, string.Join(",", p.Fields?.Keys.ToList() ?? [])))];
        if (wrong.Count > 0 && !trial)
        {
            throw new ApiError(wrong.All(p => p.Code == "confirm") ? 409 : 422, wrong.All(p => p.Code == "confirm") ? "confirm" : "compose", string.Join("\n", wrong.Select(p => p.Message).Distinct()),
                wrong.Where(p => p.Place == "").SelectMany(p => p.Fields ?? []).DistinctBy(x => x.Key).ToDictionary(x => x.Key, x => x.Value)) { Arabic = string.Join("\n", wrong.Select(p => p.MessageAr == "" ? p.Message : p.MessageAr).Distinct()), Problems = wrong };
        }
        var item = After(entity, id, warnings);
        item["problems"] = wrong;
        return item;
    }

    /// <summary>The checks and bookings of everything that was saved, when it is complete.</summary>
    private List<Problem> Judged(string entity, long id, Later later)
    {
        var (wrong, overridden) = (new List<Problem>(), new List<(string, long, string)>());
        var saved = later.Done.Where(x => Plainly(x.Entity, x.Id) is not null).ToList();
        if (!saved.Exists(x => x.Entity == entity && x.Id == id)) saved.Insert(0, (entity, id, "update", Values(entity, Plainly(entity, id)!)));
        // A new record has lines already, and their checks look at it.
        foreach (var (table, one, action, before) in saved)
        {
            var checks = new Checks(db, _access, Name);
            var after = Values(table, Plainly(table, one)!);
            wrong.AddRange(checks.Collect(table, one, action, before, after));
            overridden.AddRange(checks.Overridden);
            Overridden(checks);
        }
        try
        {
            var first = saved.First(x => x.Entity == entity && x.Id == id).Action;
            var below = new Bookings(db).Check(entity, id, first, true, Confirmed, Name, (n, i) => May(n, i, "read"));
            foreach (var (over, table, one) in below) Notify(new Note("", over.Roles, over.Text, over.TextAr, over.People), table, one);
        }
        catch (ApiError e)
        {
            wrong.AddRange(Told(e, ""));
        }
        return [.. wrong.Select(p => p with { Place = p.Place != "" ? p.Place : later.Places.GetValueOrDefault(p.About, "") })];
    }

    private void Lines(ComposeLines kind, long above, Whole given, string place, Later later, List<Problem> wrong)
    {
        if (given.Lines?.GetValueOrDefault(kind.Entity) is not { } lines) return;  // not sent: nothing changes
        if (lines.Count > 200) throw new ApiError(422, "too_many", "There are too many lines.");
        var e = Definition.Of(kind.Entity);
        var there = db.Rows($"SELECT * FROM {kind.Entity} WHERE {kind.Link} = ? ORDER BY id", above).ToDictionary(r => (long)r["id"]!);
        string At(int i) => $"{(place == "" ? "" : place + ".")}{kind.Entity}.{i}";
        if (lines.Count < kind.Minimum) wrong.Add(new("lines", $"{e.Plural}: at least {kind.Minimum}.", $"{e.PluralAr}: {kind.Minimum} على الأقل.", [], "", $"{(place == "" ? "" : place + ".")}{kind.Entity}"));
        // What somebody else changed is found before anything moves: removing a line gives the others new numbers.
        var changed = lines.Where(l => l.Id is long known && l.Version is long seen && there.TryGetValue(known, out var r) && seen != (long)r["sys_version"]!).Select(l => (long)l.Id!).ToHashSet();
        foreach (var gone in there.Keys.Except(lines.Select(l => l.Id).OfType<long>()).ToList())
        {
            Deleted(kind.Entity, gone, (long)there[gone]["sys_version"]!);
            there.Remove(gone);
        }
        var before = there.ToDictionary(r => r.Key, r => Values(kind.Entity, db.Row($"SELECT * FROM {kind.Entity} WHERE id = ?", r.Key)!));
        if (kind.Order != "")  // numbers change places, and two lines never have the same one: they step aside first
        {
            foreach (var (line, i) in lines.Select((l, i) => (l, i)))
            {
                if (line.Id is long known && before.TryGetValue(known, out var was) && !Equals(was[kind.Order], i + 1L)) db.Run($"UPDATE {kind.Entity} SET {kind.Order} = ? WHERE id = ?", 1000000 + known, known);
            }
        }
        foreach (var (line, i) in lines.Select((l, i) => (l, i)))
        {
            try
            {
                if (line.Id is long known && !there.ContainsKey(known)) throw ApiError.NotFound();
                if (line.Id is long old && changed.Contains(old)) throw Conflict(there[old]);
                var id = db.Transaction(() => Line(kind.Entity, line, kind, before.GetValueOrDefault(line.Id ?? 0), above, later, i + 1).Id);
                later.Places[(kind.Entity, id)] = At(i);
                foreach (var under in kind.Lines) Lines(under, id, line, At(i), later, wrong);
            }
            catch (ApiError x)
            {
                wrong.AddRange(Told(x, At(i)));
            }
        }
    }

    private (long Id, List<Reason> Warnings) Line(string entity, Whole given, ComposeLines? kind, Row? before, long above, Later later, int place = 0)
    {
        var e = Definition.Of(entity);
        var values = new Dictionary<string, JsonElement>(given.Values ?? []);
        if (kind is { Order: not "" }) values[kind.Order] = JsonSerializer.SerializeToElement(place);
        if (given.Id is not long id)
        {
            _access.Require(e.Access["create"]);
            if (kind is not null) values[kind.Link] = JsonSerializer.SerializeToElement(above);
            return Insert(entity, values);
        }
        if (kind is not null) values.Remove(kind.Link);
        var r = Find(entity, id, "update", true);
        if (kind is null && given.Version is long version && version != (long)r["sys_version"]!) throw Conflict(r);
        if (ClosedAbove(entity, r, "update") || Locked(entity, r)) throw Closed();
        before ??= Values(entity, r);
        var (row, warnings) = Checked(entity, before, values, id, "update");
        if (e.Fields.Keys.All(n => Equals(row[n], before[n])))
        {
            if (kind is { Order: not "" }) db.Run($"UPDATE {entity} SET {kind.Order} = ? WHERE id = ?", place, id);
            return (id, warnings);
        }
        Store(entity, id, row, (long)r["sys_version"]!);
        Done(entity, id, "update", before, row);
        return (id, warnings);
    }
}
