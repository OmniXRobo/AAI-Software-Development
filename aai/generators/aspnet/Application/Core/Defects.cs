using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using Row = System.Collections.Generic.Dictionary<string, object?>;

namespace Application.Core;

/// <summary>Errors of this application. The same error counts in its open defect; only after that one was confirmed as solved a new one starts.
/// Values that people entered never come into a defect: texts in quotes, long numbers, addresses and keys are taken out before it is stored.</summary>
public sealed partial class Defects(Database db, Person person)
{
    private static readonly Dictionary<string, string[]> Next = new() { ["new"] = ["in_work"], ["in_work"] = ["solved"], ["solved"] = ["confirmed", "in_work"], ["confirmed"] = [] };
    private static readonly string[] Severities = ["critical", "high", "medium", "low"];

    [GeneratedRegex("'[^']*'|\"[^\"]*\"|“[^”]*”")]
    private static partial Regex Quoted();

    [GeneratedRegex(@"[^\s@]+@[^\s@]+|\b[A-Za-z0-9+/_\-=]{24,}|\d{4,}")]
    private static partial Regex Telling();

    [GeneratedRegex(@"(?i)\b(password|passwort|code|token|secret|key|pin|authorization)\b\s*[:=]?\s*\S+")]
    private static partial Regex Named();

    public static string Clean(string text)
    {
        var clean = Telling().Replace(Named().Replace(Quoted().Replace(text, "'…'"), "$1 …"), "…").Trim();
        return clean.Length > 400 ? clean[..400] : clean;
    }

    public static bool May(Person person, string what) => Definition.All.Defects is { } d && (person.Admin || person.Has(what == "see" ? d.See.Concat(d.Work) : d.Work));

    /// <summary>Records an error of the server and gives the number of its defect, or 0 when that was not possible. It uses its own connection, because the other one may be the problem.</summary>
    public static long Of(Settings settings, ILogger log, Exception e, string place)
    {
        var frames = new StackTrace(e).GetFrames().Select(f => f.GetMethod()).Where(m => m?.DeclaringType?.Namespace?.StartsWith("Application", StringComparison.Ordinal) == true)
            .Select(m => $"{m!.DeclaringType!.Name}.{m.Name}").Take(8).ToList();
        var detail = $"{e.GetType().Name}: {Clean(e.Message)}\n{string.Join("\n", frames)}";
        log.LogError("{Place} {Detail}", place, detail);
        try
        {
            using var db = new Database(settings);
            return Record(db, "server", "high", place, $"{e.GetType().Name} {string.Join(' ', frames)}", $"{e.GetType().Name}: {place}", detail, "");
        }
        catch (Exception x) when (x is System.Data.Common.DbException or InvalidOperationException)
        {
            log.LogError("The defect could not be stored: {Reason}", x.GetType().Name);
            return 0;
        }
    }

    /// <summary>An error in the page, or a problem that a person describes.</summary>
    public object Told(string kind, string text, string place)
    {
        if (Definition.All.Defects is null) throw ApiError.NotFound();
        if (kind is not ("page" or "report")) throw new ApiError(400, "request", "The request is not valid.");
        var clean = Clean(text);
        if (clean.Length < 5) throw ApiError.Invalid(new() { ["text"] = "required" });
        var where = Clean(Regex.Replace(place, @"\?.*$|\d+", ""));
        if (kind == "page" && db.Count(new Sql("FROM sys_defects WHERE kind = ? AND first_at > ?", "page", Definition.Stored(Definition.Now(-3600)))) >= 50) return new { number = 0L };  // no one can fill the list
        return new { number = Record(db, kind, kind == "page" ? "medium" : "low", where, kind == "page" ? clean : Guid.NewGuid().ToString(), clean.Length > 150 ? clean[..150] : clean, clean, person.Username) };
    }

    private static long Record(Database db, string kind, string severity, string place, string same, string title, string detail, string by)
    {
        var print = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes($"{kind}|{place}|{same}"))).ToLowerInvariant();
        return db.Transaction(() =>
        {
            var now = Definition.Stored(Definition.Now());
            var fresh = db.InsertNew("sys_defects", new()
            {
                ["open_print"] = print, ["kind"] = kind, ["severity"] = severity, ["state"] = "new", ["place"] = place.Length > 200 ? place[..200] : place, ["title"] = title.Length > 200 ? title[..200] : title,
                ["detail"] = detail, ["times"] = 1L, ["first_at"] = now, ["last_at"] = now, ["told_by"] = by, ["program"] = Definition.All.Blueprint[..12],
            }, "open_print");
            if (!fresh) db.Run("UPDATE sys_defects SET times = times + 1, last_at = ? WHERE open_print = ?", now, print);
            var id = (long)db.Row("SELECT id FROM sys_defects WHERE open_print = ?", print)!["id"]!;
            if (fresh) Tell(db, id, severity, title);
            return id;
        });
    }

    /// <summary>Whoever works on defects gets one message for a new one, however often it happens.</summary>
    private static void Tell(Database db, long id, string severity, string title)
    {
        foreach (var u in db.Rows("SELECT id FROM sys_users WHERE active = ?", true))
        {
            if (Person.Load(db, (long)u["id"]!) is not { } to || !May(to, "work")) continue;
            db.Run("INSERT INTO sys_notes (member, at, entity, record_id, message, message_ar, seen) VALUES (?, ?, 'sys_defects', ?, ?, ?, ?)", to.Id, Definition.Stored(Definition.Now()), id,
                $"New defect DEF-{id} ({severity}): {title}", $"عطل جديد DEF-{id}: {title}", false);
        }
    }

    public object All(string state, int page)
    {
        if (!May(person, "see")) throw ApiError.Forbidden();
        var from = new Sql("FROM sys_defects WHERE 1 = 1");
        if (state == "open") from.Add(" AND state <> ?", "confirmed");
        else if (state != "") from.Add(" AND state = ?", state);
        var rows = db.Rows(new Sql("SELECT * ").Add(from).Add(" ORDER BY last_at DESC, id DESC").Add(db.Page(25, 25L * (Math.Max(1, page) - 1))));
        return new { items = rows.Select(Shown).ToList(), total = db.Count(from), can_work = May(person, "work") };
    }

    public object One(long id)
    {
        if (!May(person, "see")) throw ApiError.Forbidden();
        return Shown(db.Row("SELECT * FROM sys_defects WHERE id = ?", id) ?? throw ApiError.NotFound());
    }

    private object Shown(Row r) => new
    {
        id = r["id"], number = $"DEF-{r["id"]}", kind = r["kind"], severity = r["severity"], state = r["state"], place = r["place"], title = r["title"], detail = r["detail"], times = r["times"],
        first_at = Definition.Iso(r["first_at"]), last_at = Definition.Iso(r["last_at"]), told_by = r["told_by"], program = r["program"], solved_in = r["solved_in"], solved_by = r["solved_by"], note = r["note"],
        next = May(person, "work") ? Next[(string)r["state"]!].Where(s => s != "confirmed" || (string?)r["solved_by"] != person.Username).ToList() : [],
    };

    /// <summary>The next state of a defect. Solved names the version, and another person confirms it.</summary>
    public object Move(long id, string state, string severity, string version, string note) => db.Transaction(() =>
    {
        if (!May(person, "work")) throw ApiError.Forbidden();
        var r = db.Row($"SELECT * FROM {db.Locked("sys_defects")} WHERE id = ?{db.Lock}", id) ?? throw ApiError.NotFound();
        var (now, words) = ((string)r["state"]!, Clean(note));
        var changes = new Row();
        if (severity != "" && severity != (string)r["severity"]!)
        {
            if (!Severities.Contains(severity)) throw ApiError.Invalid(new() { ["severity"] = "invalid" });
            if (words.Length < 5) throw ApiError.Invalid(new() { ["note"] = "required" });
            db.Run("UPDATE sys_defects SET severity = ? WHERE id = ?", severity, id);
            changes["severity"] = new[] { r["severity"], severity };
        }
        if (state != "" && state != now)
        {
            if (!Next[now].Contains(state)) throw new ApiError(409, "wrong_state", $"A defect goes from {now} to {(Next[now].Length == 0 ? "no other state" : string.Join(" or ", Next[now]))}.");
            if (state == "confirmed" && (string?)r["solved_by"] == person.Username) throw new ApiError(409, "same_person", "Another person must do this.");
            if (state == "solved" && version.Trim().Length is 0 or > 60) throw ApiError.Invalid(new() { ["version"] = "required" });
            db.Run("UPDATE sys_defects SET state = ? WHERE id = ?", state, id);
            if (state == "solved") db.Run("UPDATE sys_defects SET solved_in = ?, solved_by = ? WHERE id = ?", version.Trim(), person.Username, id);
            if (state == "confirmed") db.Run("UPDATE sys_defects SET open_print = NULL WHERE id = ?", id);
            changes["state"] = new object?[] { now, state };
        }
        if (words != "") db.Run("UPDATE sys_defects SET note = ? WHERE id = ?", words, id);
        if (changes.Count > 0)
        {
            db.Run("INSERT INTO sys_audit (at, username, entity, record_id, action, changes) VALUES (?, ?, 'sys_defects', ?, 'update', ?)", Definition.Stored(Definition.Now()), person.Username, id,
                JsonSerializer.Serialize(changes, Definition.Json));
        }
        return One(id);
    });
}
