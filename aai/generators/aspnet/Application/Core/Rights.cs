using System.Text.Json;
using Row = System.Collections.Generic.Dictionary<string, object?>;

namespace Application.Core;

/// <summary>What administrators changed in the rights of the roles. The blueprint gives the first rights; a change counts from the next request, without a new sign-in.
/// Rights: report:KEY, dashboard:KEY, TABLE:read, TABLE:create, TABLE:update, TABLE:delete, and TABLE:step:STEP.</summary>
public sealed class Rights(Database db, Person person)
{
    /// <summary>The roles that hold a right in this definition, or null when there is no such right.</summary>
    private static List<string>? Holders(Definition d, string right)
    {
        var parts = right.Split(':');
        if (parts is ["report", var report]) return d.Reports.GetValueOrDefault(report)?.Roles;
        if (parts is ["dashboard", var board]) return d.Dashboards?.FirstOrDefault(x => x.Key == board)?.Roles;
        if (parts is [var table, var operation]) return d.Entities.GetValueOrDefault(table)?.Access.GetValueOrDefault(operation);
        if (parts is [var of, "step", var step]) return Definition.Automatic(of, step) ? null : d.Entities.GetValueOrDefault(of)?.Workflow?.Transitions.GetValueOrDefault(step)?.Roles;
        return null;
    }

    private static bool Holds(Definition d, string right, string role) => Holders(d, right) is { } all && (all.Contains("*") || d.Roles[role].Includes.Any(all.Contains));

    /// <summary>The definition with all changes takes the place of the one before in one step, so a request sees either the old or the new rights.</summary>
    public static void Load(Database db)
    {
        if (Definition.All.Rights is null) return;
        var d = Definition.Read();
        foreach (var r in db.Rows("SELECT * FROM sys_rights ORDER BY id"))
        {
            var (role, right, yes) = ((string)r["role"]!, (string)r["name"]!, Person.Yes(r["allowed"]));
            if (!d.Roles.TryGetValue(role, out var known)) continue;
            if (right == "active") d.Roles[role] = known with { Closed = !yes };
            else if (Holders(d, right) is { } all) Set(d, all, role, yes);
        }
        Definition.Replace(d);
    }

    private static void Set(Definition d, List<string> all, string role, bool yes)
    {
        if (yes && !all.Contains(role) && !all.Contains("*")) all.Add(role);
        if (yes) return;
        if (all.Remove("*")) all.AddRange(d.Roles.Keys);
        all.Remove(role);
    }

    /// <summary>Every right that a role can have, in the order of the page.</summary>
    private static List<(string Key, string Group, string GroupAr, string Label, string LabelAr)> Known(Definition d)
    {
        var rights = new List<(string Key, string Group, string GroupAr, string Label, string LabelAr)>();
        foreach (var (n, e) in d.Entities)
        {
            foreach (var (operation, label, arabic) in new[] { ("read", "See", "عرض"), ("create", "Create", "إضافة"), ("update", "Change", "تعديل"), ("delete", "Delete", "حذف") })
            {
                if (e.Access.ContainsKey(operation)) rights.Add(($"{n}:{operation}", e.Plural, e.PluralAr, label, arabic));
            }
            foreach (var (step, t) in e.Workflow?.Transitions ?? []) if (!Definition.Automatic(n, step)) rights.Add(($"{n}:step:{step}", e.Plural, e.PluralAr, t.Label, t.LabelAr));
        }
        rights.AddRange((d.Dashboards ?? []).Select(x => ($"dashboard:{x.Key}", "Dashboards", "لوحات المعلومات", x.Label, x.LabelAr)));
        rights.AddRange(d.Reports.Where(r => !r.Value.Dashboard).Select(r => ($"report:{r.Key}", "Reports", "التقارير", r.Value.Label, r.Value.LabelAr)));
        return rights;
    }

    private void Admin()
    {
        if (!person.Admin || Definition.All.Rights is null) throw ApiError.Forbidden();
    }

    /// <summary>All roles and rights, and who holds what.</summary>
    public object All()
    {
        Admin();
        var (d, first) = (Definition.All, Definition.Read());
        var rights = Known(d);
        return new
        {
            roles = d.Roles.Select(r => new
            {
                key = r.Key, r.Value.Label, r.Value.LabelAr, active = !r.Value.Closed, people = Holding(r.Key),
                rights = rights.Where(x => Holds(d, x.Key, r.Key)).Select(x => x.Key).ToList(), changed = rights.Where(x => Holds(d, x.Key, r.Key) != Holds(first, x.Key, r.Key)).Select(x => x.Key).ToList(),
            }).ToList(),
            rights = rights.Select(x => new { x.Key, x.Group, x.GroupAr, x.Label, x.LabelAr }).ToList(),
            d.Rights!.Conflicts,
        };
    }

    private long Holding(string role) => db.Count(new Sql("FROM sys_user_roles WHERE role = ? AND (valid_until IS NULL OR valid_until > ?)", role, Definition.Stored(Definition.Now())));

    /// <summary>Changes rights of a role. Two duties that one person should not have together need a reason, which stays in the log.</summary>
    public object Save(string role, Dictionary<string, bool> changes, bool? active, string reason)
    {
        Admin();
        var d = Definition.All;
        if (!d.Roles.TryGetValue(role, out var known)) throw ApiError.NotFound();
        if (changes.Keys.Any(k => Holders(d, k) is null) || reason.Length > 500) throw new ApiError(422, "validation", "This right is not known.", new() { ["rights"] = "unknown" });
        var after = Definition.Read();
        foreach (var (right, _, _, _, _) in Known(d)) Set(after, Holders(after, right)!, role, changes.TryGetValue(right, out var wanted) ? wanted : Holds(d, right, role));
        if (changes.Any(x => !x.Value && Holds(after, x.Key, role))) throw new ApiError(422, "included", "This right comes from a role that this role includes. Remove it there.", new() { ["rights"] = "included" }) { Arabic = "هذه الصلاحية تأتي من دور يتضمنه هذا الدور. أزلها هناك." };
        var conflicts = d.Rights!.Conflicts.Where(c => c.Rights.All(r => Holds(after, r, role)) && c.Rights.Any(r => changes.GetValueOrDefault(r) && !Holds(d, r, role))).ToList();
        if (conflicts.Count > 0 && reason.Trim().Length < 5)
        {
            throw new ApiError(409, "conflicting_duties", string.Join(" ", conflicts.Select(c => c.Message)) + " Enter a reason.", new() { ["reason"] = "required" }) { Arabic = string.Join(" ", conflicts.Select(c => c.MessageAr)) + " أدخل السبب." };
        }
        var told = new Row { ["role"] = new object?[] { role, role } };
        if (reason.Trim() != "") told["reason"] = new object?[] { null, reason.Trim() };
        db.Transaction(() =>
        {
            foreach (var (right, yes) in active is { } on && on == known.Closed ? changes.Append(new("active", on)) : changes)
            {
                var was = right == "active" ? !known.Closed : Holds(d, right, role);
                if (was == yes) continue;
                told[right] = new object?[] { was, yes };
                db.Run("DELETE FROM sys_rights WHERE role = ? AND name = ?", role, right);
                db.Insert("sys_rights", new Row { ["role"] = role, ["name"] = right, ["allowed"] = yes });
            }
            Audited(told);
            return 0;
        });
        Load(db);
        return All();
    }

    /// <summary>A role that somebody holds stays. Any other one is closed: its name must stay in the log, and it can be opened again.</summary>
    public object Delete(string role)
    {
        Admin();
        if (!Definition.All.Roles.ContainsKey(role)) throw ApiError.NotFound();
        var people = Holding(role);
        if (people > 0)
        {
            throw new ApiError(409, "role_in_use", people == 1 ? "1 user holds this role. Deactivate it instead." : $"{people} users hold this role. Deactivate it instead.") { Arabic = $"عدد المستخدمين الذين لديهم هذا الدور: {people}. أوقفه بدلاً من حذفه." };
        }
        return Save(role, [], false, "");
    }

    private void Audited(Row changes) => db.Run("INSERT INTO sys_audit (at, username, entity, action, changes) VALUES (?, ?, 'sys_rights', 'rights', ?)", Definition.Stored(Definition.Now()), person.Username,
        JsonSerializer.Serialize(changes, Definition.Json));
}
