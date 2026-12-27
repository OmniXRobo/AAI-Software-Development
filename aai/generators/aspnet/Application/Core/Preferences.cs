using System.Text.Json;
using Row = System.Collections.Generic.Dictionary<string, object?>;

namespace Application.Core;

/// <summary>Settings of the business. A new value counts from the next request. A setting that needs a second person keeps its old value until somebody else confirms the new one.</summary>
public sealed class Preferences(Database db, Person person)
{
    /// <summary>The value that counts now, or <paramref name="other"/> when the application has no such setting.</summary>
    public static int Of(Database db, string? name, int other)
    {
        if (string.IsNullOrEmpty(name) || Definition.All.Settings?.GetValueOrDefault(name) is not { } s) return other;
        return db.Row("SELECT chosen FROM sys_settings WHERE name = ?", name)?["chosen"] is { } chosen ? Convert.ToInt32(chosen) : s.Default;
    }

    /// <summary>Administrators may do everything here; the blueprint can name roles that see, change or confirm.</summary>
    public static bool May(Person person, string what) => person.Admin || (Definition.All.SettingsAccess is { } a && person.Has(what switch
    {
        "read" => a.Read.Concat(a.Change).Concat(a.Confirm),
        "change" => a.Change,
        _ => a.Confirm,
    }));

    private void Require(string what)
    {
        if (!May(person, what)) throw ApiError.Forbidden();
    }

    private static Setting Known(string name) => Definition.All.Settings?.GetValueOrDefault(name) ?? throw ApiError.NotFound();

    private void Audited(string name, string action, object changes) =>
        db.Run("INSERT INTO sys_audit (at, username, entity, action, changes) VALUES (?, ?, ?, ?, ?)", Definition.Stored(Definition.Now()), person.Username, "sys_settings", action,
            JsonSerializer.Serialize(new Dictionary<string, object> { [name] = changes }, Definition.Json));

    public List<object> All()
    {
        Require("read");
        var rows = db.Rows("SELECT * FROM sys_settings").ToDictionary(r => (string)r["name"]!);
        return (Definition.All.Settings ?? []).Select(s =>
        {
            var r = rows.GetValueOrDefault(s.Key) ?? [];
            return (object)new
            {
                name = s.Key, s.Value.Label, s.Value.LabelAr, s.Value.Help, s.Value.HelpAr, s.Value.Minimum, s.Value.Maximum, s.Value.SecondPerson,
                value = r.GetValueOrDefault("chosen") ?? s.Value.Default, source = r.GetValueOrDefault("source") ?? "",
                wanted = r.GetValueOrDefault("wanted"), wanted_source = r.GetValueOrDefault("wanted_source") ?? "", wanted_by = r.GetValueOrDefault("wanted_by") ?? "",
                can_change = May(person, "change"), can_confirm = May(person, "confirm"),
            };
        }).ToList();
    }

    public List<object> Save(string name, string text, string source) => db.Transaction(() =>
    {
        Require("change");
        var s = Known(name);
        if (!int.TryParse(text, out var value) || value < s.Minimum || value > s.Maximum)
        {
            throw new ApiError(422, "setting", $"The value must be between {s.Minimum} and {s.Maximum}.", new() { ["value"] = "invalid" });
        }
        if (s.SecondPerson && source.Trim().Length is < 5 or > 400) throw new ApiError(422, "setting_source", "Name the source of this value, for example the policy and its date.", new() { ["source"] = "required" });
        db.InsertNew("sys_settings", new() { ["name"] = name }, "name");
        var old = Of(db, name, 0);
        if (s.SecondPerson)
        {
            db.Run("UPDATE sys_settings SET wanted = ?, wanted_source = ?, wanted_by = ? WHERE name = ?", (long)value, source.Trim(), person.Username, name);
            Audited(name, "ask_setting", new object?[] { old, value });
        }
        else
        {
            db.Run("UPDATE sys_settings SET chosen = ?, source = ? WHERE name = ?", (long)value, source.Trim() == "" ? null : source.Trim(), name);
            Audited(name, "setting", new object?[] { old, value });
        }
        return All();
    });

    /// <summary>A second person confirms or refuses the value that waits.</summary>
    public List<object> Decide(string name, bool yes) => db.Transaction(() =>
    {
        if (!May(person, "confirm") && (yes || !May(person, "change"))) throw ApiError.Forbidden();
        Known(name);
        var r = db.Row($"SELECT * FROM {db.Locked("sys_settings")} WHERE name = ?{db.Lock}", name);
        if (r?["wanted"] is not { } wanted) throw new ApiError(409, "nothing_pending", "Nothing waits for an approval.");
        if (yes && (string?)r["wanted_by"] == person.Username) throw new ApiError(403, "same_person", "Another person must do this.");
        var old = Of(db, name, 0);
        if (yes) db.Run("UPDATE sys_settings SET chosen = wanted, source = wanted_source WHERE name = ?", name);
        db.Run("UPDATE sys_settings SET wanted = NULL, wanted_source = NULL, wanted_by = NULL WHERE name = ?", name);
        Audited(name, yes ? "setting" : "refuse_setting", new[] { old, wanted });
        return All();
    });
}
