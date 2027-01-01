using System.Text.Json;
using Row = System.Collections.Generic.Dictionary<string, object?>;

namespace Application.Core;

public sealed partial class Records
{
    /// <summary>Does something with every check and rule, looks at the result, and takes all of it back.</summary>
    public T Trial<T>(Func<T> job)
    {
        T? result = default;
        try
        {
            db.Transaction<int>(() =>
            {
                result = job();
                throw new Undo();
            });
        }
        catch (Undo)
        {
            // This is how a trial ends.
        }
        return result!;
    }

    /// <summary>What still stands in the way of a step, without doing it.</summary>
    public void Ready(string entity, long id, string step) => new Checks(db, _access, Name).Run(entity, id, step, [], Plainly(entity, id)!);

    /// <summary>The records that this person may read, with some values fixed.</summary>
    public List<Row> All(string entity, IEnumerable<KeyValuePair<string, object?>> with, int most)
    {
        var q = new Sql("SELECT *").Add(Visible(entity, "read"));
        foreach (var (field, value) in with) q.Add($" AND {field} = ?", value);
        return db.Rows(q.Add($" ORDER BY {Definition.Of(entity).Title[0]}, id{db.Page(most)}"));
    }

    /// <summary>The records of a large table of which one of these texts is the name or the code.</summary>
    public List<Row> Called(string entity, IReadOnlyCollection<string> names, List<string> texts)
    {
        var q = new Sql("SELECT *").Add(Visible(entity, "read")).Add(" AND (1 = 0");
        foreach (var n in names) q.Add(" OR ").Add(Access.In(db.Lowered(n), [.. texts]));
        return db.Rows(q.Add($") ORDER BY id{db.Page(20)}"));
    }

    public long HowMany(string entity) => db.Count(Visible(entity, "read"));

    public string TitleOf(string entity, Row r) => Named(entity, r);

    /// <summary>The fields whose text names a record: its title, and a code that only it has.</summary>
    public List<string> Names(string entity)
    {
        var e = Definition.Of(entity);
        return e.Title.Concat(e.TitleAr ?? []).Concat(e.Fields.Where(f => f.Value.Unique).Select(f => f.Key)).Concat(e.Unique.Where(u => u.Count == 1).Select(u => u[0]))
            .Distinct().Where(n => e.Fields[n].Type == "text" && _access.Readable(e.Fields[n])).ToList();
    }

    /// <summary>The record with this number, whatever table it is in.</summary>
    public (string Entity, long Id)? Numbered(string number)
    {
        foreach (var (name, e) in Definition.All.Entities)
        {
            if (e.Number == "" || !person.Has(e.Access["read"])) continue;
            if (db.Rows(new Sql("SELECT id").Add(Visible(name, "read")).Add(" AND sys_number = ?", number)).FirstOrDefault() is { } r) return (name, (long)r["id"]!);
        }
        return null;
    }

    /// <summary>A new record with its lines, all or nothing. The history says that the assistant prepared it.</summary>
    /// <summary>Marks in the log that the assistant prepared this record and a person confirmed it.</summary>
    public void ByAssistant(string entity, long id) => Audited(entity, id, "assistant", []);

    public Row Prepared(string entity, Dictionary<string, JsonElement> values, List<(string Entity, string Link, Dictionary<string, JsonElement> Values)> lines)
    {
        var made = Create(entity, values);
        var id = (long)made["id"]!;
        foreach (var line in lines) Create(line.Entity, new(line.Values) { [line.Link] = JsonSerializer.SerializeToElement(id) });
        Audited(entity, id, "assistant", []);
        return Get(entity, id);
    }
}
