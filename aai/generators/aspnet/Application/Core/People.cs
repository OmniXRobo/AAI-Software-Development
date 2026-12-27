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
        return db.Rows("SELECT * FROM sys_users ORDER BY username").Select(u => (object)new
        {
            id = u["id"], username = u["username"], name = u["name"], active = Person.Yes(u["active"]), admin = Person.Yes(u["admin"]), org = u["org"],
            roles = roles[(long)u["id"]!].Select(r => new { role = r["role"], until = Definition.Iso(r["valid_until"]), granted_by = r["granted_by"] }).ToList(),
        }).ToList();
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
            if (!Definition.All.Roles.ContainsKey(Text(one, "role"))) errors["roles"] = "unknown";
            else if (until == "") errors["roles"] = "invalid";
            else roles[Text(one, "role")] = until;
        }
        if (errors.Count > 0) throw ApiError.Invalid(errors);
        var row = new Row { ["name"] = name, ["org"] = org, ["active"] = Flag(body, "active", true), ["admin"] = Flag(body, "admin", false) };
        var told = new Row(row) { ["roles"] = roles };
        var password = body.TryGetValue("password", out var p) && p.ValueKind == JsonValueKind.String ? p.GetString()! : "";
        if (id is null || password != "")
        {
            var of = id is null ? username : (string?)db.Row("SELECT username FROM sys_users WHERE id = ?", id)?["username"] ?? throw ApiError.NotFound();
            Auth.Good(password, of);
            row["password"] = Auth.Hash(password);
            row["must_change"] = Flag(body, "must_change", true);
        }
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

    public object Audit(int page)
    {
        Admin();
        var rows = db.Rows(new Sql("SELECT id, at, username, entity, record_id, action FROM sys_audit ORDER BY id DESC").Add(db.Page(100, (Math.Max(1, page) - 1) * 100L)));
        foreach (var r in rows) r["at"] = Definition.Iso(r["at"]);
        return new { total = db.Count(new Sql("FROM sys_audit")), items = rows };
    }
}
