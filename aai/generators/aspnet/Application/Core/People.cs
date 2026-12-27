using System.Text.Json;
using System.Text.RegularExpressions;
using Application.Rules;
using Row = System.Collections.Generic.Dictionary<string, object?>;

namespace Application.Core;

/// <summary>Accounts, roles and units. Only an administrator; and nobody changes the own rights.</summary>
public sealed partial class People(Database db, Person person)
{
    [GeneratedRegex(@"\A[a-z0-9][a-z0-9._-]{1,59}\z")]
    private static partial Regex Name();

    [GeneratedRegex(@"\A[A-Z0-9][A-Z0-9-]{0,19}\z")]
    private static partial Regex EmployeeNo();

    private void Admin()
    {
        if (!person.Admin) throw ApiError.Forbidden();
    }

    private static string Text(Dictionary<string, JsonElement> body, string name) => (body.TryGetValue(name, out var v) ? Definition.Plain(v)?.ToString() ?? "" : "").Trim();

    private static long? Id(Dictionary<string, JsonElement> body, string name) => long.TryParse(Text(body, name), out var id) ? id : null;

    private static bool Flag(Dictionary<string, JsonElement> body, string name, bool other) => body.TryGetValue(name, out var v) && Definition.Plain(v) is bool b ? b : other;

    private void Audited(string what, long id, string action, object changes) =>
        db.Run("INSERT INTO sys_audit (at, username, entity, record_id, action, changes) VALUES (?, ?, ?, ?, ?, ?)", Definition.Stored(Definition.Now()), person.Username, what, id, action,
            JsonSerializer.Serialize(changes, Definition.Json));

    /// <summary>The time, null for none and "" for a wrong one.</summary>
    private static string? Until(string text)
    {
        try
        {
            return RuleRuntime.Canonical("datetime", text);
        }
        catch (FormatException)
        {
            return "";
        }
    }

    public List<object> Users()
    {
        Admin();
        var roles = db.Rows("SELECT * FROM sys_user_roles ORDER BY id").ToLookup(r => (long)r["member"]!);
        var limits = (Definition.All.DataLimits is null ? [] : db.Rows("SELECT * FROM sys_limits ORDER BY record_id")).ToLookup(r => (long)r["member"]!);
        var codes = (Definition.All.Codes == true ? db.Rows("SELECT * FROM sys_codes") : []).ToDictionary(r => (long)r["member"]!);
        return db.Rows("SELECT * FROM sys_users ORDER BY username").Select(u => (object)new
        {
            id = u["id"], username = u["username"], name = u["name"], active = Person.Yes(u["active"]), admin = Person.Yes(u["admin"]), org = u["org"],
            locked = Definition.Iso(u["locked_until"]) is { } until && string.CompareOrdinal(until, Definition.Now()) > 0,
            roles = roles[(long)u["id"]!].Select(r => new { role = r["role"], until = Definition.Iso(r["valid_until"]), granted_by = r["granted_by"] }).ToList(),
            employee_no = codes.GetValueOrDefault((long)u["id"]!)?["employee_no"] ?? "", code = codes.GetValueOrDefault((long)u["id"]!)?["code"] is not null,
            limits = limits[(long)u["id"]!].GroupBy(r => (string)r["entity"]!).ToDictionary(g => g.Key, g => g.Select(r => r["record_id"]).ToList()),
        }).ToList();
    }

    /// <summary>The records to which a person can be limited, with those above them, such as the city of an area.</summary>
    public List<object> Limits()
    {
        Admin();
        var kinds = Definition.All.DataLimits ?? [];
        return kinds.Select(k =>
        {
            var e = Definition.Of(k.Entity);
            var above = Above(k.Entity);
            return (object)new
            {
                k.Entity, e.Plural, e.PluralAr, k.Required, above = above.Values.ToList(),
                items = db.Rows(new Sql($"SELECT * FROM {k.Entity} ORDER BY {e.Title[0]}, id").Add(db.Page(5000))).Select(r => new
                {
                    id = r["id"], label = string.Join(" ", e.Title.Where(n => e.Fields[n].Type != "reference").Select(n => r[n]?.ToString()).Where(x => !string.IsNullOrEmpty(x))),
                    above = above.ToDictionary(a => a.Value, a => r[a.Key]),
                }).ToList(),
            };
        }).ToList();
    }

    /// <summary>The fields of a limited entity that refer to another limited one.</summary>
    private static Dictionary<string, string> Above(string entity) => Definition.Of(entity).Fields
        .Where(f => f.Value.Type == "reference" && f.Value.To != entity && Definition.All.DataLimits!.Any(k => k.Entity == f.Value.To))
        .DistinctBy(f => f.Value.To).ToDictionary(f => f.Key, f => f.Value.To);

    /// <summary>The chosen limits of a request; 0 alone means all. Every choice must exist and lie below a choice of the kind above it.</summary>
    private Dictionary<string, List<long>> Chosen(Dictionary<string, JsonElement> body, bool working, Dictionary<string, string> errors)
    {
        var given = body.TryGetValue("limits", out var all) && all.ValueKind == JsonValueKind.Object ? all.EnumerateObject().ToDictionary(x => x.Name, x => x.Value) : [];
        var chosen = new Dictionary<string, List<long>>();
        foreach (var (kind, list) in given)
        {
            var ids = list.ValueKind == JsonValueKind.Array ? list.EnumerateArray().Select(x => x.ValueKind == JsonValueKind.Number && x.TryGetInt64(out var i) ? i : -1).Distinct().ToList() : [-1];
            if (!Definition.All.DataLimits!.Any(k => k.Entity == kind) || ids.Any(i => i < 0) || ids.Count > 1000) errors[$"limits.{kind}"] = "invalid";
            else if (ids.Count > 0) chosen[kind] = ids.Contains(0) ? [0] : ids;
        }
        foreach (var k in Definition.All.DataLimits!.Where(k => k.Required && working && !chosen.ContainsKey(k.Entity))) errors.TryAdd($"limits.{k.Entity}", "required");
        foreach (var (kind, ids) in chosen.Where(c => c.Value[0] != 0))
        {
            var found = db.Rows(new Sql($"SELECT * FROM {kind} WHERE ").Add(Access.In("id", ids.Cast<object?>().ToList())));
            if (found.Count != ids.Count) errors[$"limits.{kind}"] = "not_found";
            else if (Above(kind).Any(a => chosen.TryGetValue(a.Value, out var above) && above[0] != 0 && found.Any(r => r[a.Key] is long up && !above.Contains(up)))) errors[$"limits.{kind}"] = "dependent";
        }
        return chosen;
    }

    public List<object> Save(long? id, Dictionary<string, JsonElement> body)
    {
        Admin();
        if (id == person.Id) throw ApiError.Forbidden("Another administrator must change your account.");
        var username = Text(body, "username").ToLowerInvariant();
        var name = Text(body, "name");
        var org = Id(body, "org");
        var errors = new Dictionary<string, string>();
        if (id is null && (!Name().IsMatch(username) || db.Row("SELECT id FROM sys_users WHERE username = ?", username) is not null)) errors["username"] = "invalid";
        if (name.Length is 0 or > 120) errors["name"] = "required";
        if (Text(body, "org") != "" && (org is null || db.Row("SELECT id FROM sys_org WHERE id = ?", org) is null)) errors["org"] = "not_found";
        var roles = new Dictionary<string, string?>();
        foreach (var r in body.TryGetValue("roles", out var list) && list.ValueKind == JsonValueKind.Array ? list.EnumerateArray().ToList() : [])
        {
            var one = r.ValueKind == JsonValueKind.Object ? r.EnumerateObject().ToDictionary(x => x.Name, x => x.Value) : [];
            var until = Until(Text(one, "until"));
            if (!Definition.All.Roles.TryGetValue(Text(one, "role"), out var known) || known.Closed && !(id is { } who && db.Count(new Sql("FROM sys_user_roles WHERE member = ? AND role = ?", who, Text(one, "role"))) > 0)) errors["roles"] = "unknown";
            else if (until == "") errors["roles"] = "invalid";
            else roles[Text(one, "role")] = until;
        }
        var limits = Definition.All.DataLimits is null ? null : Chosen(body, roles.Count > 0, errors);
        var number = Definition.All.Codes == true ? Text(body, "employee_no").ToUpperInvariant() : "";
        if (number != "" && !EmployeeNo().IsMatch(number)) errors["employee_no"] = "invalid";
        else if (number != "" && db.Row("SELECT id FROM sys_codes WHERE employee_no = ? AND member <> ?", number, id ?? 0) is not null) errors["employee_no"] = "duplicate";
        if (errors.Count > 0) throw ApiError.Invalid(errors);
        var row = new Row { ["name"] = name, ["org"] = org, ["active"] = Flag(body, "active", true), ["admin"] = Flag(body, "admin", false) };
        var told = new Row(row) { ["roles"] = roles };
        if (limits is not null) told["limits"] = limits;
        if (Definition.All.Codes == true) told["employee_no"] = number;
        if (Flag(body, "clear_code", false)) told["clear_code"] = true;
        var password = body.TryGetValue("password", out var p) && p.ValueKind == JsonValueKind.String ? p.GetString()! : "";
        if (id is null || password != "")
        {
            var of = id is null ? username : (string?)db.Row("SELECT username FROM sys_users WHERE id = ?", id)?["username"] ?? throw ApiError.NotFound();
            Auth.Good(password, of);
            row["password"] = Auth.Hash(password);
            row["must_change"] = Flag(body, "must_change", true);
        }
        if (id is not null && (password != "" || Flag(body, "unlock", false))) (row["failures"], row["locked_until"], told["unlock"]) = (0L, null, true);
        db.Transaction(() =>
        {
            var member = id ?? 0;
            if (id is null)
            {
                row["username"] = username;
                member = db.Insert("sys_users", row);
            }
            else
            {
                if (db.Run(new Sql($"UPDATE sys_users SET {string.Join(", ", row.Keys.Select(n => n + " = ?"))}", [.. row.Values]).Add(" WHERE id = ?", id)) != 1) throw ApiError.NotFound();
                db.Run("DELETE FROM sys_user_roles WHERE member = ?", id);
                if (row.ContainsKey("password") || row["active"] is false) db.Run("DELETE FROM sys_sessions WHERE member = ?", id);
            }
            foreach (var (role, until) in roles) Grant(member, role, until);
            if (Definition.All.Codes == true)
            {
                // Without an employee number, or on request, the old code no longer counts.
                if (number == "") db.Run("DELETE FROM sys_codes WHERE member = ?", member);
                else if (db.Run("UPDATE sys_codes SET employee_no = ? WHERE member = ?", number, member) != 1) db.Insert("sys_codes", new() { ["member"] = member, ["employee_no"] = number, ["failures"] = 0L });
                if (Flag(body, "clear_code", false)) db.Run("UPDATE sys_codes SET code = NULL, failures = 0, locked_until = NULL WHERE member = ?", member);
            }
            if (limits is not null) db.Run("DELETE FROM sys_limits WHERE member = ?", member);
            foreach (var (kind, ids) in limits ?? [])
            {
                foreach (var one in ids) db.Run("INSERT INTO sys_limits (member, entity, record_id) VALUES (?, ?, ?)", member, kind, one);
            }
            Audited("sys_users", member, id is null ? "create" : "update", told);
            return 0;
        });
        return Users();
    }

    private void Grant(long member, string role, string? until) =>
        db.Run("INSERT INTO sys_user_roles (member, role, valid_until, granted_by) VALUES (?, ?, ?, ?)", member, role, Definition.Stored(until), person.Username);

    /// <summary>While somebody is away, another person has the same roles until a given time.</summary>
    public object Substitute(string username, string given)
    {
        var other = db.Row("SELECT id FROM sys_users WHERE username = ? AND active = ?", username, true);
        var until = Until(given) ?? "";
        if (other is null || (long)other["id"]! == person.Id || string.CompareOrdinal(until, Definition.Now()) <= 0 || string.CompareOrdinal(until, Definition.Now(90 * 86400)) > 0)
        {
            throw new ApiError(422, "validation", "Name another person and a time within the next 90 days.", new() { [other is null ? "username" : "until"] = "invalid" });
        }
        var told = new { roles = person.Own, until };
        db.Transaction(() =>
        {
            foreach (var role in person.Own) Grant((long)other["id"]!, role, until);
            Audited("sys_users", (long)other["id"]!, "substitute", told);
            return 0;
        });
        return told;
    }

    public List<object> Units() => db.Rows("SELECT * FROM sys_org ORDER BY code").Select(o => (object)new
    {
        id = o["id"], kind = o["kind"], code = o["code"], name = o["name"], name_ar = o["name_ar"] ?? "", parent = o["parent"],
    }).ToList();

    public List<object> SaveUnit(long? id, Dictionary<string, JsonElement> body)
    {
        Admin();
        var (kind, code, name, arabic, parent) = (Text(body, "kind"), Text(body, "code"), Text(body, "name"), Text(body, "name_ar"), Id(body, "parent"));
        string[] above = kind switch { "company" => [""], "branch" => ["company"], "department" => ["company", "branch"], _ => [] };
        var errors = new Dictionary<string, string>();
        if (above.Length == 0) errors["kind"] = "invalid";
        else if (!above.Contains(Text(body, "parent") == "" ? "" : db.Row("SELECT kind FROM sys_org WHERE id = ?", parent)?["kind"] ?? "?")) errors["parent"] = "invalid";
        if (code.Length is 0 or > 30 || db.Row("SELECT id FROM sys_org WHERE code = ? AND id <> ?", code, id ?? 0) is not null) errors["code"] = "invalid";
        if (name.Length is 0 or > 120) errors["name"] = "invalid";
        if (errors.Count > 0) throw ApiError.Invalid(errors);
        var row = new Row { ["kind"] = kind, ["code"] = code, ["name"] = name, ["name_ar"] = arabic == "" ? null : arabic, ["parent"] = parent };
        if (id is null) id = db.Insert("sys_org", row);
        else if (db.Run("UPDATE sys_org SET code = ?, name = ?, name_ar = ?, parent = ? WHERE id = ? AND kind = ?", code, name, row["name_ar"], parent, id, kind) != 1)
        {
            throw new ApiError(422, "validation", "The kind of a unit stays.", new() { ["kind"] = "invalid" });
        }
        Audited("sys_org", id.Value, "save", row);
        return Units();
    }

    public object Audit(int page, string username = "", string action = "", string from = "", string to = "")
    {
        Admin();
        var asked = Asked(username, action, from, to);
        return new { total = db.Count(asked), items = Lines(asked, 100, (Math.Max(1, page) - 1) * 100L) };
    }

    /// <summary>The same lines as a table for a file.</summary>
    public Table AuditTable(bool arabic, string username, string action, string from, string to)
    {
        Admin();
        string Label(string english, string other) => arabic ? other : english;
        var rows = Lines(Asked(username, action, from, to), 50000, 0).Select(r => new object?[]
        {
            TimeZoneInfo.ConvertTimeFromUtc(Definition.Moment(r["at"]), TimeZoneInfo.FindSystemTimeZoneById(Definition.All.Timezone)), r["username"], r["action"],
            (Definition.All.Entities.TryGetValue((string)r["entity"]!, out var e) ? Label(e.Label, e.LabelAr) : r["entity"]) + (r["record_id"] is { } id ? $" {id}" : ""), r["request"],
        }).ToList();
        Audited("sys_audit", 0, "export", new { rows = rows.Count });
        var about = new[] { username, action, from, to }.Where(x => x != "").ToList();
        return new Table(Label("User activity", "نشاط المستخدمين"), [Label("Made: ", "أُنشئ: ") + $"{Definition.Clock(Definition.Now())} · {person.Name}", .. about.Count > 0 ? [Label("Filter: ", "التصفية: ") + string.Join("; ", about)] : Array.Empty<string>()],
            [new Column(Label("Time", "الوقت"), "datetime"), new Column(Label("User", "المستخدم"), "text"), new Column(Label("Action", "الإجراء"), "text"), new Column(Label("Record", "السجل"), "text"), new Column(Label("Details", "التفاصيل"), "text")], rows, arabic);
    }

    private Sql Asked(string username, string action, string from, string to)
    {
        var q = new Sql("FROM sys_audit WHERE 1 = 1");
        if (username != "") q.Add(" AND username = ?", username.Trim().ToLowerInvariant());
        if (action != "") q.Add(" AND action = ?", action);
        foreach (var (day, later, sign) in new[] { (from, 0, ">="), (to, 1, "<") })
        {
            if (day == "") continue;
            if (!DateOnly.TryParseExact(day, "yyyy-MM-dd", out var d)) throw new ApiError(400, "filter", "The value of this filter is not valid.");
            q.Add($" AND at {sign} ?", Definition.FromClock(d.AddDays(later).ToString("yyyy-MM-dd", System.Globalization.CultureInfo.InvariantCulture) + " 00:00"));
        }
        return q;
    }

    private List<Row> Lines(Sql asked, int size, long skip)
    {
        var rows = db.Rows(new Sql("SELECT id, at, username, entity, record_id, action, changes ").Add(asked).Add(" ORDER BY id DESC" + db.Page(size, skip)));
        foreach (var r in rows)
        {
            r["at"] = Definition.Iso(r["at"]);
            r["request"] = (string)r["action"]! switch
            {
                "refused" => JsonSerializer.Deserialize<JsonElement>((string)r["changes"]!).GetProperty("request").GetString(),
                "rights" => string.Join(", ", JsonSerializer.Deserialize<JsonElement>((string)r["changes"]!).EnumerateObject().Select(x => (x.Name, After: x.Value[1])).Select(x => x.After.ValueKind == JsonValueKind.String ? $"{x.Name}: {x.After.GetString()}" : (x.After.GetBoolean() ? "+" : "-") + x.Name)),
                _ => "",
            };
            r.Remove("changes");  // the values stand with their record, where the rights to its fields count
        }
        return rows;
    }

    /// <summary>Somebody asked for what the own role or data does not permit. Only the address is kept, never what was sent.</summary>
    public static void Refused(Database db, Person person, string method, string path, string entity, long? id) =>
        db.Run("INSERT INTO sys_audit (at, username, entity, record_id, action, changes) VALUES (?, ?, ?, ?, 'refused', ?)", Definition.Stored(Definition.Now()), person.Username, entity, id,
            JsonSerializer.Serialize(new { request = $"{method} {(path.Length > 200 ? path[..200] : path)}" }));
}
